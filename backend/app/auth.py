"""Login system: password hashing + JWT tokens."""
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer
from sqlalchemy.orm import Session

from . import models
from .database import get_db

_KEY_FILE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".secret_key"))


def _load_secret() -> str:
    env = os.getenv("SECRET_KEY")
    if env:
        return env
    if os.path.exists(_KEY_FILE):
        with open(_KEY_FILE) as f:
            return f.read().strip()
    key = secrets.token_hex(32)           # created once, then reused
    with open(_KEY_FILE, "w") as f:
        f.write(key)
    return key


SECRET_KEY = _load_secret()
ALGORITHM = "HS256"
TOKEN_HOURS = 12
# The sensor must send this key. Change it with the DEVICE_KEY environment variable.
DEVICE_KEY = os.getenv("DEVICE_KEY", "fish-sensor-key")


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return salt.hex() + "$" + digest.hex()


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 200_000)
    except ValueError:
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


def create_token(username: str, role: str) -> str:
    expires = datetime.now(timezone.utc) + timedelta(hours=TOKEN_HOURS)
    return jwt.encode({"sub": username, "role": role, "exp": expires}, SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None


bearer = HTTPBearer(auto_error=False)


def get_current_user(creds=Depends(bearer), db: Session = Depends(get_db)):
    if not creds:
        raise HTTPException(401, "Please log in.")
    data = decode_token(creds.credentials)
    if not data:
        raise HTTPException(401, "Your login has expired. Please log in again.")
    user = db.query(models.User).filter(models.User.username == data["sub"]).first()
    if not user:
        raise HTTPException(401, "This account no longer exists.")
    return user
