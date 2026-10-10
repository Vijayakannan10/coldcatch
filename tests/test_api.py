import os
import sys

HERE = os.path.dirname(__file__)
sys.path.append(os.path.join(HERE, "..", "backend"))
TEST_DB = os.path.abspath(os.path.join(HERE, "test_login.db"))
if os.path.exists(TEST_DB):
    os.remove(TEST_DB)
os.environ["DATABASE_URL"] = "sqlite:///" + TEST_DB.replace("\\", "/")
os.environ["SECRET_KEY"] = "test-secret"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)
KEY = {"X-Device-Key": "fish-sensor-key"}


def test_login_flow_and_alerts():
    assert client.get("/api/auth/status").json()["has_users"] is False

    # no login = no data
    assert client.get("/api/batches").status_code == 401

    # first account becomes admin and gets a token
    r = client.post("/api/auth/register", json={"username": "Admin", "password": "secret1"})
    assert r.status_code == 200 and r.json()["role"] == "admin"
    token = r.json()["token"]
    auth = {"Authorization": f"Bearer {token}"}

    # later accounts need an admin
    assert client.post("/api/auth/register", json={"username": "bob", "password": "secret2"}).status_code == 401

    # wrong password fails, right password works
    assert client.post("/api/auth/login", json={"username": "admin", "password": "bad"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": "secret1"}).status_code == 200

    # logged-in user can use the app
    b = client.post("/api/batches", json={"species": "Salmon", "weight_kg": 100}, headers=auth)
    assert b.status_code == 200 and b.json()["batch_code"].startswith("FISH-")

    # sensor needs the device key
    body = {"room": "T", "temperature": 9.0, "humidity": 85}
    assert client.post("/api/readings", json=body).status_code == 401
    assert client.post("/api/readings", json=body, headers=KEY).status_code == 200
    alerts = client.get("/api/alerts", headers=auth).json()
    assert any(a["level"] == "critical" for a in alerts)
