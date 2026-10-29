import asyncio
import base64
import csv
import hmac
import io
import json
import os
import random
import sys
import time as _time
import urllib.parse
import urllib.request
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import (FastAPI, Depends, WebSocket, WebSocketDisconnect, UploadFile, File,
                     HTTPException, Header)
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
import qrcode
from PIL import Image
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from . import models, alerts, auth
from .database import engine, get_db, Base, SessionLocal

# make the "ai" folder importable
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.append(ROOT)
from ai.freshness.predict import predict_freshness  # noqa: E402

Base.metadata.create_all(bind=engine)


TG_MODES = {0: "off", 1: "viewing", 2: "always"}
SWITCH = {"tg_mode": 1, "sim_on": True}   # Telegram: 0 off, 1 only while a screen is open, 2 always


def load_switches():
    db = SessionLocal()
    try:
        Setting = getattr(models, "Setting", None)
        if Setting is not None:
            for key in ("tg_mode", "sim_on"):
                row = db.get(Setting, key)
                if row is not None:
                    SWITCH[key] = int(row.value) if key == "tg_mode" else bool(row.value)
    except Exception as e:
        print("switch error:", repr(e))
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app):
    load_switches()
    # SIMULATE=1 makes the server create its own fake sensor data (used in the cloud demo)
    task = asyncio.create_task(simulate()) if os.getenv("SIMULATE") == "1" else None
    yield
    if task:
        task.cancel()


app = FastAPI(title="Fish Quality and Cold Storage API", lifespan=lifespan)


# ---------- live updates (WebSocket, needs a login token) ----------
class Hub:
    def __init__(self):
        self.clients: List[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.clients.append(ws)

    def drop(self, ws: WebSocket):
        if ws in self.clients:
            self.clients.remove(ws)

    async def send_all(self, message: dict):
        for ws in list(self.clients):
            try:
                await ws.send_text(json.dumps(message))
            except Exception:
                self.drop(ws)


hub = Hub()


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    if not auth.decode_token(ws.query_params.get("token", "")):
        await ws.close(code=1008)
        return
    await hub.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        hub.drop(ws)


# ---------- schemas ----------
class ReadingIn(BaseModel):
    room: str = "Room-1"
    temperature: float
    humidity: float
    gas: Optional[float] = None      # optional gas sensor: percent above the clean-air level


class BatchIn(BaseModel):
    species: str
    weight_kg: float
    location: str = "Room-1"


class Credentials(BaseModel):
    username: str
    password: str


# ---------- login ----------
@app.get("/api/auth/status")
def auth_status(db: Session = Depends(get_db)):
    return {"has_users": db.query(models.User).count() > 0}


@app.post("/api/auth/register")
def register(data: Credentials, db: Session = Depends(get_db), creds=Depends(auth.bearer)):
    """The very first account becomes the admin. After that, only an admin can add accounts."""
    first = db.query(models.User).count() == 0
    if not first:
        admin = auth.get_current_user(creds, db)
        if admin.role != "admin":
            raise HTTPException(403, "Only an admin can add accounts.")
    username = data.username.strip().lower()
    if len(username) < 3:
        raise HTTPException(400, "Username must have at least 3 letters.")
    if len(data.password) < 6:
        raise HTTPException(400, "Password must have at least 6 characters.")
    if db.query(models.User).filter(models.User.username == username).first():
        raise HTTPException(400, "This username is already taken.")
    role = "admin" if first else "operator"
    db.add(models.User(username=username, password_hash=auth.hash_password(data.password), role=role))
    db.commit()
    token = auth.create_token(username, role) if first else None
    return {"username": username, "role": role, "token": token}


@app.post("/api/auth/login")
def login(data: Credentials, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.username == data.username.strip().lower()).first()
    if not user or not auth.verify_password(data.password, user.password_hash):
        raise HTTPException(401, "Wrong username or password.")
    return {"token": auth.create_token(user.username, user.role), "username": user.username,
            "role": user.role}


@app.get("/api/auth/me")
def me(user: models.User = Depends(auth.get_current_user)):
    return {"username": user.username, "role": user.role}


# ---------- alert rules (kept here so alerts always work) ----------
DEFAULT_LIMITS = {"warn_temp": 4.0, "crit_temp": 7.0, "max_hum": 95.0, "min_hum": 70.0}


def check_reading(room: str, temperature: float, humidity: float, lim: dict):
    """Returns a list of (level, message)."""
    found = []
    if temperature >= lim["crit_temp"]:
        found.append(("critical", f"{room}: temperature {temperature:.1f}°C is far too high. Check the refrigeration now."))
    elif temperature >= lim["warn_temp"]:
        found.append(("warning", f"{room}: temperature {temperature:.1f}°C is above the safe limit of {lim['warn_temp']:g}°C."))
    if humidity > lim["max_hum"]:
        found.append(("warning", f"{room}: humidity {humidity:.0f}% is too high."))
    elif humidity < lim["min_hum"]:
        found.append(("warning", f"{room}: humidity {humidity:.0f}% is too low."))
    return found


def get_limits(db: Session) -> dict:
    limits = dict(DEFAULT_LIMITS)
    Setting = getattr(models, "Setting", None)
    if Setting is None:
        return limits
    try:
        for row in db.query(Setting).all():
            if row.key in limits:
                limits[row.key] = row.value
    except Exception as e:
        db.rollback()
        print("limits error:", repr(e))
    return limits


# ---------- sensor readings (sent by the sensor with a device key) ----------
# ---------- Telegram phone alerts (optional) ----------
TG_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TG_CHAT = os.getenv("TELEGRAM_CHAT_ID", "")
TG_LEVELS = [x.strip() for x in os.getenv("TELEGRAM_LEVELS", "critical").split(",")]
TG_COOLDOWN = int(os.getenv("TELEGRAM_COOLDOWN", "600"))   # seconds between messages for one room
_tg_last = {}


def telegram_ready() -> bool:
    return bool(TG_TOKEN and TG_CHAT)


def _tg_send(text: str):
    data = urllib.parse.urlencode({"chat_id": TG_CHAT, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", data=data)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status == 200


async def notify_telegram(room: str, level: str, text: str):
    if not telegram_ready() or level not in TG_LEVELS or SWITCH["tg_mode"] == 0:
        return
    if SWITCH["tg_mode"] == 1 and not hub.clients:      # "only while the website is open"
        return
    now = _time.time()
    if now - _tg_last.get(room, 0) < TG_COOLDOWN:      # do not flood the phone
        return
    _tg_last[room] = now
    try:
        await asyncio.to_thread(_tg_send, "KARE ColdCare alert\n" + text)
    except Exception as e:
        print("telegram error:", repr(e))


async def store_reading(db: Session, room: str, temperature: float, humidity: float, gas: Optional[float] = None):
    global _store_count
    r = models.Reading(room=room, temperature=temperature, humidity=humidity)
    db.add(r)
    db.commit()
    _store_count += 1
    if _store_count % 500 == 0:          # keep the database small
        try:
            prune(db)
        except Exception as e:
            db.rollback()
            print("prune error:", repr(e))
    db.refresh(r)
    await hub.send_all({"type": "reading", "room": r.room, "temperature": r.temperature,
                        "humidity": r.humidity, "gas": gas, "time": r.created_at.isoformat()})
    try:
        for level, text in check_reading(room, temperature, humidity, get_limits(db)):
            a = models.Alert(room=room, level=level, message=text)
            db.add(a)
            db.commit()
            db.refresh(a)
            await hub.send_all({"type": "alert", "level": a.level, "message": a.message,
                                "time": a.created_at.isoformat()})
            await notify_telegram(room, level, text)
    except Exception as e:
        db.rollback()
        print("alert error:", repr(e))
    if gas is not None and abs(gas) < 10000:
        await handle_gas(db, room, gas)


# ---------- experimental gas sensor ----------
GAS_WARN = float(os.getenv("GAS_WARN", "30"))    # percent above clean air (starting values, calibrate them)
GAS_CRIT = float(os.getenv("GAS_CRIT", "60"))


async def handle_gas(db: Session, room: str, gas: float):
    try:
        Gas = getattr(models, "GasReading", None)
        if Gas is not None:
            db.add(Gas(room=room, value=gas))
            db.commit()
        if gas < GAS_WARN:
            return
        since = datetime.utcnow() - timedelta(minutes=10)
        if (db.query(models.Alert).filter(models.Alert.room == room, models.Alert.message.like("%gas level%"),
                                          models.Alert.created_at >= since).first()):
            return                      # one gas alert per room every 10 minutes
        level = "critical" if gas >= GAS_CRIT else "warning"
        text = f"{room}: gas level {gas:.0f}% above normal. Fish may be spoiling. Check the fish."
        a = models.Alert(room=room, level=level, message=text)
        db.add(a)
        db.commit()
        db.refresh(a)
        await hub.send_all({"type": "alert", "level": a.level, "message": a.message,
                            "time": a.created_at.isoformat()})
        await notify_telegram(room, level, text)
    except Exception as e:
        db.rollback()
        print("gas error:", repr(e))


@app.post("/api/readings")
async def add_reading(data: ReadingIn, db: Session = Depends(get_db),
                      x_device_key: Optional[str] = Header(None)):
    if not x_device_key or not hmac.compare_digest(x_device_key, auth.DEVICE_KEY):
        raise HTTPException(401, "Wrong or missing device key.")
    await store_reading(db, data.room, data.temperature, data.humidity, data.gas)
    return {"ok": True}


# ---------- built-in fake sensors (only when SIMULATE=1) ----------
SIM_ROOMS = {
    "Room-1": {"base": 1.5, "cycle": 20, "spike": (15, 16, 17)},
    "Room-2": {"base": 2.3, "cycle": 1, "spike": ()},
    "Room-3": {"base": 3.0, "cycle": 26, "spike": (9, 10, 11)},
}


_only = [x.strip() for x in os.getenv("SIMULATE_ROOMS", "").split(",") if x.strip()]
SIM_ACTIVE = [r for r in SIM_ROOMS if not _only or r in _only]   # rooms that get pretend readings
_store_count = 0


def prune(db: Session):
    """Keep the database small: delete old readings and alerts."""
    db.query(models.Reading).filter(models.Reading.created_at < datetime.utcnow() - timedelta(hours=24)).delete()
    db.query(models.Alert).filter(models.Alert.created_at < datetime.utcnow() - timedelta(hours=48)).delete()
    Gas = getattr(models, "GasReading", None)
    if Gas is not None:
        db.query(Gas).filter(Gas.created_at < datetime.utcnow() - timedelta(hours=24)).delete()
    db.commit()


async def simulate():
    temps = {n: c["base"] for n, c in SIM_ROOMS.items()}
    step = 0
    while True:
        step += 1
        if not SWITCH["sim_on"]:
            await asyncio.sleep(5)       # pretend sensors are switched off
            continue
        for name, cfg in SIM_ROOMS.items():
            if name not in SIM_ACTIVE:
                continue            # this room has a real sensor
            db = SessionLocal()
            try:
                spike = (step % cfg["cycle"]) in cfg["spike"]
                target = 8.0 if spike else cfg["base"]
                temps[name] += (target - temps[name]) * 0.5 + random.uniform(-0.2, 0.2)
                await store_reading(db, name, round(temps[name], 2), round(random.uniform(80, 91), 1))
            except Exception as e:      # one room failing must not stop the other rooms
                db.rollback()
                print("simulator error in", name, ":", repr(e))
            finally:
                db.close()
        if step % 60 == 0:
            db = SessionLocal()
            try:
                prune(db)
            except Exception as e:
                db.rollback()
                print("prune error:", repr(e))
            finally:
                db.close()
        await asyncio.sleep(5)


@app.get("/api/readings")
def list_readings(room: str = "Room-1", limit: int = 60, db: Session = Depends(get_db),
                  _user=Depends(auth.get_current_user)):
    rows = (db.query(models.Reading).filter(models.Reading.room == room)
            .order_by(models.Reading.id.desc()).limit(limit).all())
    rows.reverse()
    return [{"temperature": r.temperature, "humidity": r.humidity,
             "time": r.created_at.isoformat()} for r in rows]


@app.get("/api/alerts")
def list_alerts(limit: int = 20, db: Session = Depends(get_db), _user=Depends(auth.get_current_user)):
    rows = db.query(models.Alert).order_by(models.Alert.id.desc()).limit(limit).all()
    return [{"level": a.level, "message": a.message, "time": a.created_at.isoformat()} for a in rows]


# ---------- fish batches ----------
def batch_dict(b: models.Batch, photo: Optional[str] = None):
    return {"id": b.id, "batch_code": b.batch_code, "species": b.species, "weight_kg": b.weight_kg,
            "location": b.location, "arrived_at": b.arrived_at.isoformat(),
            "freshness_label": b.freshness_label, "freshness_confidence": b.freshness_confidence,
            "photo": ("data:image/jpeg;base64," + photo) if photo else None}


def make_thumb(content: bytes) -> str:
    im = Image.open(io.BytesIO(content)).convert("RGB")
    im.thumbnail((320, 320))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=70)
    return base64.b64encode(buf.getvalue()).decode()


@app.post("/api/batches")
def create_batch(data: BatchIn, db: Session = Depends(get_db), _user=Depends(auth.get_current_user)):
    year = datetime.utcnow().year
    n = (db.query(func.max(models.Batch.id)).scalar() or 0) + 1
    while db.query(models.Batch).filter(models.Batch.batch_code == f"FISH-{year}-{n:03d}").first():
        n += 1
    b = models.Batch(batch_code=f"FISH-{year}-{n:03d}", species=data.species, weight_kg=data.weight_kg,
                     location=data.location)
    db.add(b)
    db.commit()
    db.refresh(b)
    return batch_dict(b)


@app.get("/api/batches")
def list_batches(db: Session = Depends(get_db), _user=Depends(auth.get_current_user)):
    photos = {p.batch_id: p.data for p in db.query(models.BatchPhoto).all()}
    return [batch_dict(b, photos.get(b.id))
            for b in db.query(models.Batch).order_by(models.Batch.id.desc()).all()]


@app.delete("/api/batches/{batch_id}/photo")
def delete_photo(batch_id: int, db: Session = Depends(get_db), _user=Depends(auth.get_current_user)):
    b = db.get(models.Batch, batch_id)
    if not b:
        raise HTTPException(404, "Batch not found")
    db.query(models.BatchPhoto).filter(models.BatchPhoto.batch_id == batch_id).delete()
    b.freshness_label = None
    b.freshness_confidence = None
    db.commit()
    return {"ok": True}


@app.delete("/api/batches/{batch_id}")
def delete_batch(batch_id: int, db: Session = Depends(get_db), _user=Depends(auth.get_current_user)):
    b = db.get(models.Batch, batch_id)
    if not b:
        raise HTTPException(404, "Batch not found")
    db.query(models.BatchPhoto).filter(models.BatchPhoto.batch_id == batch_id).delete()
    db.delete(b)
    db.commit()
    return {"ok": True}


@app.get("/api/batches/{batch_id}/shelf-life")
def shelf_life(batch_id: int, db: Session = Depends(get_db), _user=Depends(auth.get_current_user)):
    """PLACEHOLDER estimate (simple rule). Replace with your trained XGBoost model."""
    b = db.get(models.Batch, batch_id)
    if not b:
        raise HTTPException(404, "Batch not found")
    rows = (db.query(models.Reading).filter(models.Reading.room == b.location,
                                            models.Reading.created_at >= b.arrived_at).all())
    avg_temp = sum(r.temperature for r in rows) / len(rows) if rows else 2.0
    elapsed_h = (datetime.utcnow() - b.arrived_at).total_seconds() / 3600
    speed = 2 ** ((avg_temp - 2.0) / 5.0)  # warmer storage = faster spoilage
    remaining = max(0.0, 144 - elapsed_h * speed)
    return {"batch_code": b.batch_code, "average_temp": round(avg_temp, 2),
            "remaining_hours": round(remaining, 1), "placeholder": True,
            "note": "Rule-based placeholder. Train the XGBoost model on real data to replace this."}


# ---------- fish image ----------
@app.post("/api/predict/freshness")
async def freshness(file: UploadFile = File(...), batch_id: Optional[int] = None,
                    db: Session = Depends(get_db), _user=Depends(auth.get_current_user)):
    content = await file.read()
    try:
        result = predict_freshness(content)
    except Exception:
        raise HTTPException(400, "Could not read this image. Upload a JPG or PNG photo.")
    if batch_id:
        b = db.get(models.Batch, batch_id)
        if b:
            b.freshness_label = result["label"]
            b.freshness_confidence = result["confidence"]
            thumb = make_thumb(content)
            photo = db.query(models.BatchPhoto).filter(models.BatchPhoto.batch_id == batch_id).first()
            if photo:
                photo.data = thumb          # a new photo replaces the old one
            else:
                db.add(models.BatchPhoto(batch_id=batch_id, data=thumb))
            db.commit()
    return result


# ---------- settings, QR, history, reports, accounts ----------
def require_admin(user: models.User = Depends(auth.get_current_user)):
    if user.role != "admin":
        raise HTTPException(403, "Only an admin can do this.")
    return user


class LimitsIn(BaseModel):
    warn_temp: float
    crit_temp: float
    max_hum: float
    min_hum: float


@app.get("/api/settings")
def read_settings(db: Session = Depends(get_db), _user=Depends(auth.get_current_user)):
    return get_limits(db)


@app.put("/api/settings")
def save_settings(data: LimitsIn, db: Session = Depends(get_db), _admin=Depends(require_admin)):
    if not hasattr(models, "Setting"):
        raise HTTPException(500, "backend/app/models.py is old. Please replace it with the new models.py.")
    if data.warn_temp >= data.crit_temp:
        raise HTTPException(400, "The warning temperature must be lower than the critical temperature.")
    if data.min_hum >= data.max_hum:
        raise HTTPException(400, "The lowest humidity must be lower than the highest humidity.")
    for key, value in data.dict().items():
        row = db.get(models.Setting, key)
        if row:
            row.value = value
        else:
            db.add(models.Setting(key=key, value=value))
    db.commit()
    return get_limits(db)


class BatchMove(BaseModel):
    location: str


@app.patch("/api/batches/{batch_id}")
def move_batch(batch_id: int, data: BatchMove, db: Session = Depends(get_db),
               _user=Depends(auth.get_current_user)):
    if data.location not in SIM_ROOMS:
        raise HTTPException(400, "Unknown room.")
    b = db.get(models.Batch, batch_id)
    if not b:
        raise HTTPException(404, "Batch not found")
    b.location = data.location
    db.commit()
    return batch_dict(b)


@app.post("/api/alerts/test")
async def test_alert(db: Session = Depends(get_db), _admin=Depends(require_admin)):
    """Admin only: creates one red test alert so you can check that alerts and pop-ups work."""
    a = models.Alert(room="Room-1", level="critical",
                     message="Room-1: TEST ALERT. This only checks that alerts work.")
    db.add(a)
    db.commit()
    db.refresh(a)
    await hub.send_all({"type": "alert", "level": a.level, "message": a.message,
                        "time": a.created_at.isoformat()})
    return {"ok": True}


class RestoreIn(BaseModel):
    app: str
    version: int
    limits: Optional[dict] = None
    batches: List[dict] = []


@app.get("/api/backup")
def backup(db: Session = Depends(get_db), _admin=Depends(require_admin)):
    """Admin only: one file with fish batches, their photos and the alert limits. Accounts are not included."""
    photos = {p.batch_id: p.data for p in db.query(models.BatchPhoto).all()}
    items = []
    for b in db.query(models.Batch).order_by(models.Batch.id):
        items.append({"batch_code": b.batch_code, "species": b.species, "weight_kg": b.weight_kg,
                      "location": b.location, "arrived_at": b.arrived_at.isoformat(),
                      "freshness_label": b.freshness_label, "freshness_confidence": b.freshness_confidence,
                      "photo": photos.get(b.id)})
    return {"app": "KARE ColdCare", "version": 1, "created_utc": datetime.utcnow().isoformat(),
            "limits": get_limits(db), "batches": items}


@app.post("/api/restore")
def restore(data: RestoreIn, db: Session = Depends(get_db), _admin=Depends(require_admin)):
    """Admin only: puts batches, photos and alert limits from a backup file into this database."""
    if data.app != "KARE ColdCare" or data.version != 1:
        raise HTTPException(400, "This is not a KARE ColdCare backup file.")
    added = skipped = 0
    for item in data.batches:
        try:
            code = str(item["batch_code"])
            if db.query(models.Batch).filter(models.Batch.batch_code == code).first():
                skipped += 1
                continue
            room = item.get("location")
            conf = item.get("freshness_confidence")
            b = models.Batch(batch_code=code, species=str(item.get("species", "")),
                             weight_kg=float(item.get("weight_kg") or 0),
                             location=room if room in SIM_ROOMS else "Room-1",
                             arrived_at=datetime.fromisoformat(str(item["arrived_at"])),
                             freshness_label=item.get("freshness_label"),
                             freshness_confidence=float(conf) if conf is not None else None)
        except Exception:
            skipped += 1
            continue
        db.add(b)
        db.flush()
        photo = item.get("photo")
        if isinstance(photo, str) and 0 < len(photo) < 400000:
            try:
                base64.b64decode(photo, validate=True)
                db.add(models.BatchPhoto(batch_id=b.id, data=photo))
            except Exception:
                pass
        added += 1
    if data.limits and hasattr(models, "Setting"):
        for key, value in data.limits.items():
            if key in DEFAULT_LIMITS:
                try:
                    value = float(value)
                except Exception:
                    continue
                row = db.get(models.Setting, key)
                if row:
                    row.value = value
                else:
                    db.add(models.Setting(key=key, value=value))
    db.commit()
    return {"added": added, "skipped": skipped}


@app.get("/healthz")
def healthz():
    """Tiny page for the keep-awake pinger. It does not touch the database."""
    return {"ok": True}


@app.get("/api/report.pdf")
def report_pdf(db: Session = Depends(get_db), _user=Depends(auth.get_current_user)):
    """One-click PDF report with the college logo."""
    from .report import build_pdf
    now = datetime.utcnow()
    lim = get_limits(db)
    since = now - timedelta(hours=24)
    rooms, series = [], {}
    for name in SIM_ROOMS:
        rows = (db.query(models.Reading).filter(models.Reading.room == name)
                .order_by(models.Reading.id.desc()).limit(60).all())
        rows.reverse()
        series[name] = [round(r.temperature, 1) for r in rows if r.created_at >= now - timedelta(hours=1)]
        last = rows[-1] if rows else None
        hi, lo, avg = db.query(func.max(models.Reading.temperature), func.min(models.Reading.temperature),
                               func.avg(models.Reading.temperature)).filter(
            models.Reading.room == name, models.Reading.created_at >= since).first()
        if last is None or (now - last.created_at).total_seconds() > 60:
            status = "No signal"
        elif last.temperature >= lim["crit_temp"]:
            status = "Critical"
        elif last.temperature >= lim["warn_temp"]:
            status = "Warning"
        else:
            status = "Normal"
        rooms.append({"room": name, "status": status, "temp": last.temperature if last else None,
                      "hum": last.humidity if last else None, "max24": hi, "avg24": avg, "min24": lo,
                      "batches": db.query(models.Batch).filter(models.Batch.location == name).count()})
    summary = {n: {"critical": 0, "warning": 0} for n in SIM_ROOMS}
    day_alerts = db.query(models.Alert).filter(models.Alert.created_at >= since).order_by(models.Alert.id.desc()).all()
    for a in day_alerts:
        if a.room in summary and a.level in summary[a.room]:
            summary[a.room][a.level] += 1
    batches = db.query(models.Batch).order_by(models.Batch.id.desc()).limit(15).all()
    data = {"generated": now, "limits": lim, "rooms": rooms, "series": series, "alert_summary": summary,
            "recent_alerts": [{"time": a.created_at, "level": a.level, "message": a.message} for a in day_alerts[:6]],
            "batches": [{"code": b.batch_code, "species": b.species, "weight": b.weight_kg, "room": b.location,
                         "label": b.freshness_label, "confidence": b.freshness_confidence,
                         "arrived": b.arrived_at} for b in batches],
            "batch_total": db.query(models.Batch).count()}
    return Response(build_pdf(data), media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="KARE_ColdCare_report.pdf"'})


class SwitchIn(BaseModel):
    tg_mode: Optional[str] = None      # "off", "viewing" or "always"
    sim_on: Optional[bool] = None


def switch_state():
    return {"tg_mode": TG_MODES[SWITCH["tg_mode"]], "sim_on": SWITCH["sim_on"],
            "telegram_ready": telegram_ready(), "simulate_env": os.getenv("SIMULATE") == "1",
            "viewers": len(hub.clients)}


@app.get("/api/switches")
def read_switches(_user=Depends(auth.get_current_user)):
    return switch_state()


@app.put("/api/switches")
def save_switches(data: SwitchIn, db: Session = Depends(get_db), _admin=Depends(require_admin)):
    """Admin only: when Telegram messages are sent, and the pretend sensors on or off."""
    changes = {}
    if data.tg_mode is not None:
        modes = {v: k for k, v in TG_MODES.items()}
        if data.tg_mode not in modes:
            raise HTTPException(400, "Unknown Telegram mode.")
        SWITCH["tg_mode"] = modes[data.tg_mode]
        changes["tg_mode"] = float(modes[data.tg_mode])
    if data.sim_on is not None:
        SWITCH["sim_on"] = bool(data.sim_on)
        changes["sim_on"] = 1.0 if data.sim_on else 0.0
    Setting = getattr(models, "Setting", None)
    if Setting is not None:
        for key, value in changes.items():
            row = db.get(Setting, key)
            if row:
                row.value = value
            else:
                db.add(Setting(key=key, value=value))
        db.commit()
    return switch_state()


@app.get("/api/telegram/status")
def telegram_status(_user=Depends(auth.get_current_user)):
    return {"configured": telegram_ready()}


@app.post("/api/telegram/test")
async def telegram_test(_admin=Depends(require_admin)):
    if not telegram_ready():
        raise HTTPException(400, "Telegram is not set up yet. Add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID.")
    try:
        await asyncio.to_thread(_tg_send, "KARE ColdCare: this is a test message. Phone alerts work.")
    except Exception as e:
        raise HTTPException(502, "Telegram did not accept the message. Check the token and the chat id. " + str(e)[:80])
    return {"ok": True}


@app.get("/api/qr")
def qr_png(data: str, _user=Depends(auth.get_current_user)):
    if len(data) > 300:
        raise HTTPException(400, "Text is too long for a QR code.")
    buf = io.BytesIO()
    qrcode.make(data).save(buf, format="PNG")
    return Response(buf.getvalue(), media_type="image/png")


@app.get("/api/batches/{batch_id}/history")
def batch_history(batch_id: int, db: Session = Depends(get_db), _user=Depends(auth.get_current_user)):
    b = db.get(models.Batch, batch_id)
    if not b:
        raise HTTPException(404, "Batch not found")
    photo = db.query(models.BatchPhoto).filter(models.BatchPhoto.batch_id == batch_id).first()
    rows = (db.query(models.Reading).filter(models.Reading.room == b.location,
                                            models.Reading.created_at >= b.arrived_at)
            .order_by(models.Reading.id).all())
    temps = [r.temperature for r in rows]
    alert_q = db.query(models.Alert).filter(models.Alert.room == b.location,
                                            models.Alert.created_at >= b.arrived_at)
    recent = alert_q.order_by(models.Alert.id.desc()).limit(8).all()
    return {"batch": batch_dict(b, photo.data if photo else None), "readings": len(temps),
            "min": min(temps) if temps else None, "max": max(temps) if temps else None,
            "avg": round(sum(temps) / len(temps), 2) if temps else None,
            "alert_count": alert_q.count(), "series": [round(t, 1) for t in temps[-60:]],
            "alerts": [{"level": a.level, "message": a.message, "time": a.created_at.isoformat()}
                       for a in recent]}


@app.get("/api/report/{kind}")
def report(kind: str, db: Session = Depends(get_db), _user=Depends(auth.get_current_user)):
    out = io.StringIO()
    w = csv.writer(out)
    if kind == "readings":
        w.writerow(["time_utc", "room", "temperature_c", "humidity_pct"])
        for r in db.query(models.Reading).order_by(models.Reading.id):
            w.writerow([r.created_at.isoformat(), r.room, r.temperature, r.humidity])
    elif kind == "alerts":
        w.writerow(["time_utc", "room", "level", "message"])
        for a in db.query(models.Alert).order_by(models.Alert.id):
            w.writerow([a.created_at.isoformat(), a.room, a.level, a.message])
    elif kind == "batches":
        w.writerow(["batch_code", "species", "weight_kg", "room", "arrived_utc", "freshness", "confidence"])
        for b in db.query(models.Batch).order_by(models.Batch.id):
            w.writerow([b.batch_code, b.species, b.weight_kg, b.location, b.arrived_at.isoformat(),
                        b.freshness_label or "", b.freshness_confidence if b.freshness_confidence is not None else ""])
    else:
        raise HTTPException(404, "Unknown report")
    return Response("\ufeff" + out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="coldcare_{kind}.csv"'})


@app.get("/api/users")
def list_users(db: Session = Depends(get_db), _admin=Depends(require_admin)):
    return [{"id": u.id, "username": u.username, "role": u.role}
            for u in db.query(models.User).order_by(models.User.id)]


@app.delete("/api/users/{user_id}")
def delete_user(user_id: int, db: Session = Depends(get_db), admin=Depends(require_admin)):
    u = db.get(models.User, user_id)
    if not u:
        raise HTTPException(404, "Account not found")
    if u.id == admin.id:
        raise HTTPException(400, "You cannot delete your own account.")
    db.delete(u)
    db.commit()
    return {"ok": True}


# ---------- website ----------
FRONTEND = os.path.join(ROOT, "frontend")


@app.get("/")
def home():
    return FileResponse(os.path.join(FRONTEND, "index.html"))


app.mount("/static", StaticFiles(directory=FRONTEND), name="static")