from datetime import datetime, timedelta, timezone
from uuid import UUID

import bcrypt
import jwt

from app.config import get_settings


def _bcrypt_input(password: str) -> bytes:
    # bcrypt only uses the first 72 bytes; bcrypt >= 5 raises instead of truncating,
    # so truncate here exactly as older versions did (existing hashes still match)
    return password.encode("utf-8")[:72]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_bcrypt_input(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(_bcrypt_input(password), hashed.encode("utf-8"))


def create_access_token(user_id: UUID) -> str:
    settings = get_settings()
    expire = datetime.now(timezone.utc) + timedelta(days=settings.jwt_expire_days)
    now = datetime.now(timezone.utc)
    # iat_ms: a token made in the same second as a password change, but before it, must still die
    payload = {"sub": str(user_id), "exp": expire, "iat": int(now.timestamp()),
               "iat_ms": int(now.timestamp() * 1000)}
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> tuple[str, int]:
    """(user id, issued-at in milliseconds; 0 for tokens made before iat was added)."""
    settings = get_settings()
    payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    sub = payload.get("sub")
    if not sub:
        raise jwt.InvalidTokenError("missing sub")
    ms, iat = payload.get("iat_ms"), payload.get("iat")
    if isinstance(ms, int):
        return str(sub), ms
    return str(sub), iat * 1000 if isinstance(iat, int) else 0
