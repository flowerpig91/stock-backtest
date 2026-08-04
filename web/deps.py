"""FastAPI authentication dependencies."""
from __future__ import annotations

from fastapi import Depends, Header, HTTPException, status
from monitor import auth
from monitor.database.orm_models import UserOrm


def current_user(authorization: str | None = Header(default=None)) -> UserOrm:
    """Resolve and validate the current Bearer access token."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="请先登录",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = auth.decode_access_token(authorization.split(" ", 1)[1].strip())
        user = auth.get_user(int(claims["sub"]))
    except (RuntimeError, ValueError, TypeError):
        user = None
    if not user or user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录已过期，请重新登录",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def token_required(user: UserOrm = Depends(current_user)) -> UserOrm:
    """Compatibility dependency name retained for existing router registration."""
    return user
