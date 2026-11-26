import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime, timezone
from typing import Any

import bcrypt
from fastapi import Request
from sqlalchemy.orm import Session

from .config import DATA_DIR, SECRET_KEY, SESSION_DAYS
from .models import User

COOKIE_NAME = "fuelora_session"


def hash_password(password: str) -> str:
    digest = hashlib.sha256(password.encode("utf-8")).digest()
    return bcrypt.hashpw(digest, bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        digest = hashlib.sha256(password.encode("utf-8")).digest()
        return bcrypt.checkpw(digest, password_hash.encode("ascii"))
    except (ValueError, TypeError):
        return False


def _sign(payload: str) -> str:
    return hmac.new(SECRET_KEY.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def create_session(username: str) -> str:
    exp = int(time.time()) + SESSION_DAYS * 24 * 60 * 60
    payload = base64.urlsafe_b64encode(
        json.dumps({"u": username, "e": exp}, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    return f"{payload}.{_sign(payload)}"


def read_session(token: str | None) -> str | None:
    if not token or "." not in token:
        return None
    payload, signature = token.rsplit(".", 1)
    if not hmac.compare_digest(_sign(payload), signature):
        return None
    try:
        data: dict[str, Any] = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")))
        if int(data["e"]) < int(time.time()):
            return None
        username = str(data["u"])
        return username or None
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        return None


def user_from_request(request: Request) -> str | None:
    return read_session(request.cookies.get(COOKIE_NAME))


def set_session_cookie(response: Any, username: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        create_session(username),
        httponly=True,
        samesite="lax",
        secure=os.getenv("FUELORA_COOKIE_SECURE", "").lower() in {"1", "true", "yes"},
        max_age=SESSION_DAYS * 24 * 60 * 60,
        path="/",
    )


def clear_session_cookie(response: Any) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")


def ensure_initial_user(db: Session) -> None:
    if db.query(User).count() > 0:
        return
    username = os.getenv("FUELORA_USERNAME") or "admin"
    password = os.getenv("FUELORA_PASSWORD")
    generated = not password
    if generated:
        password = secrets.token_urlsafe(12)
    db.add(User(username=username, password_hash=hash_password(password)))
    db.commit()
    credential_file = DATA_DIR / "initial_credentials.txt"
    credential_file.write_text(
        f"username: {username}\npassword: {password}\n", encoding="utf-8"
    )
    try:
        credential_file.chmod(0o600)
    except OSError:
        pass
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    print(f"[{stamp}] Created initial user '{username}' with password '{password}'")
    if generated:
        print(f"[{stamp}] Credentials also written to {credential_file}")
