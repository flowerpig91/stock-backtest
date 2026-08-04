"""ETF Keep account authentication.

Passwords use PBKDF2-HMAC-SHA256. Access tokens are short-lived signed JWTs;
refresh tokens are opaque random values and only their SHA-256 digest is stored.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from monitor import config
from monitor.database.orm_base import session_scope
from monitor.database.orm_models import UserOrm, UserSessionOrm

UTC = timezone.utc
PBKDF2_ITERATIONS = 310_000
ACCESS_MINUTES = int(os.getenv("ETF_ACCESS_TOKEN_MINUTES", "15"))
REFRESH_DAYS = int(os.getenv("ETF_REFRESH_TOKEN_DAYS", "30"))


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        PBKDF2_ITERATIONS,
        base64.urlsafe_b64encode(salt).decode().rstrip("="),
        base64.urlsafe_b64encode(digest).decode().rstrip("="),
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt_text, expected_text = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        salt = _b64decode(salt_text)
        expected = _b64decode(expected_text)
        actual = hashlib.pbkdf2_hmac(
            "sha256", password.encode(), salt, int(iterations))
        return hmac.compare_digest(actual, expected)
    except (TypeError, ValueError):
        return False


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _jwt_secret() -> bytes:
    secret = os.getenv("ETF_JWT_SECRET", "").strip()
    if not secret:
        secret = config.WEB_ACCESS_TOKEN.strip()
    if not secret:
        raise RuntimeError("请配置 ETF_JWT_SECRET 后再启用账号登录")
    return secret.encode()


def create_access_token(user: UserOrm, session_id: int | None = None) -> tuple[str, int]:
    now = _now()
    expires = now + timedelta(minutes=ACCESS_MINUTES)
    header = _b64encode(json.dumps(
        {"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64encode(json.dumps({
        "sub": str(user.id), "sid": session_id,
        "username": user.username, "role": user.role,
        "iat": int(now.timestamp()), "exp": int(expires.timestamp()),
    }, separators=(",", ":")).encode())
    signature = _b64encode(hmac.new(
        _jwt_secret(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
    return f"{header}.{payload}.{signature}", ACCESS_MINUTES * 60


def decode_access_token(token: str) -> dict:
    try:
        header, payload, signature = token.split(".")
        expected = _b64encode(hmac.new(
            _jwt_secret(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            raise ValueError("invalid signature")
        claims = json.loads(_b64decode(payload))
        if int(claims["exp"]) <= int(_now().timestamp()):
            raise ValueError("expired")
        return claims
    except (KeyError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("invalid access token") from exc


def authenticate(username: str, password: str) -> UserOrm | None:
    with session_scope() as session:
        user = session.scalar(select(UserOrm).where(UserOrm.username == username))
        if not user or user.status != "active" or not verify_password(password, user.password_hash):
            return None
        session.expunge(user)
        return user


def get_user(user_id: int) -> UserOrm | None:
    with session_scope() as session:
        user = session.get(UserOrm, user_id)
        if user:
            session.expunge(user)
        return user


def issue_tokens(user: UserOrm, device_id: str | None = None) -> dict:
    refresh_token = secrets.token_urlsafe(48)
    token_hash = hashlib.sha256(refresh_token.encode()).hexdigest()
    with session_scope() as session:
        record = UserSessionOrm(
            user_id=user.id, refresh_token_hash=token_hash,
            device_id=device_id,
            expires_at=_iso(_now() + timedelta(days=REFRESH_DAYS)),
            created_at=_iso(_now()),
        )
        session.add(record)
        session.flush()
        session_id = int(record.id)
    access_token, expires_in = create_access_token(user, session_id)
    return {
        "access_token": access_token, "refresh_token": refresh_token,
        "token_type": "bearer", "expires_in": expires_in,
    }


def refresh_tokens(refresh_token: str) -> tuple[UserOrm, dict] | None:
    token_hash = hashlib.sha256(refresh_token.encode()).hexdigest()
    with session_scope() as session:
        record = session.scalar(select(UserSessionOrm).where(
            UserSessionOrm.refresh_token_hash == token_hash,
            UserSessionOrm.revoked_at.is_(None),
        ))
        if not record or datetime.fromisoformat(record.expires_at) <= _now():
            return None
        user = session.get(UserOrm, record.user_id)
        if not user or user.status != "active":
            return None
        record.revoked_at = _iso(_now())
        session.expunge(user)
    return user, issue_tokens(user, record.device_id)


def revoke_refresh_token(refresh_token: str, user_id: int | None = None) -> None:
    token_hash = hashlib.sha256(refresh_token.encode()).hexdigest()
    with session_scope() as session:
        statement = select(UserSessionOrm).where(
            UserSessionOrm.refresh_token_hash == token_hash)
        if user_id is not None:
            statement = statement.where(UserSessionOrm.user_id == user_id)
        record = session.scalar(statement)
        if record and not record.revoked_at:
            record.revoked_at = _iso(_now())


def change_password(user_id: int, current_password: str, new_password: str) -> bool:
    with session_scope() as session:
        user = session.get(UserOrm, user_id)
        if not user or not verify_password(current_password, user.password_hash):
            return False
        user.password_hash = hash_password(new_password)
        user.updated_at = _iso(_now())
        now = _iso(_now())
        for record in session.scalars(select(UserSessionOrm).where(
            UserSessionOrm.user_id == user_id,
            UserSessionOrm.revoked_at.is_(None),
        )).all():
            record.revoked_at = now
        return True


def public_user(user: UserOrm) -> dict:
    return {
        "id": user.id, "username": user.username,
        "display_name": user.display_name, "role": user.role,
    }
