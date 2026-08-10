"""FastAPI authentication dependencies."""
from __future__ import annotations

from collections.abc import AsyncGenerator

from fastapi import Depends, Header, HTTPException, status
from monitor import auth
from monitor.database.orm_models import UserOrm


async def current_user(
    authorization: str | None = Header(default=None),
) -> AsyncGenerator[UserOrm, None]:
    """解析当前用户，并在同一个 ASGI Task 上绑定和清理用户作用域。

    必须使用 async generator。同步 yield 依赖可能由 FastAPI 在线程池的不同
    Context 中进入和退出，ContextVar Token 不能跨 Context reset。
    """
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="请先登录",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        claims = auth.decode_access_token(authorization.split(" ", 1)[1].strip())
        user = auth.get_user(int(claims["sub"]))
        session_id = claims.get("sid")
        if session_id is not None and not auth.is_session_active(
                int(session_id), int(claims["sub"])):
            user = None
    except (RuntimeError, ValueError, TypeError):
        user = None
    if not user or user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录已过期，请重新登录",
            headers={"WWW-Authenticate": "Bearer"},
        )
    from monitor.user_scope import bind_user_id, reset_user_id
    token = bind_user_id(int(user.id))
    try:
        yield user
    finally:
        reset_user_id(token)


def token_required(user: UserOrm = Depends(current_user)) -> UserOrm:
    """Compatibility dependency name retained for existing router registration."""
    return user
