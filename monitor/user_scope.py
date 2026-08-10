"""Request user scope used as defense-in-depth by legacy service call paths."""
from __future__ import annotations

from contextvars import ContextVar

_USER_ID: ContextVar[int | None] = ContextVar("etf_keep_user_id", default=None)


def bind_user_id(user_id: int):
    return _USER_ID.set(int(user_id))


def reset_user_id(token) -> None:
    _USER_ID.reset(token)


def scoped_user_id(explicit: int | None = None) -> int:
    value = explicit if explicit is not None else _USER_ID.get()
    if value is None:
        raise RuntimeError("用户私有数据操作缺少 user_id")
    return int(value)


def current_user_id() -> int | None:
    """返回当前请求用户；系统级 Scheduler 上下文中返回 None。"""
    value = _USER_ID.get()
    return int(value) if value is not None else None
