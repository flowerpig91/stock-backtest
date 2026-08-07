"""SQLAlchemy engine/session lifecycle for MySQL."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from monitor.config import DATABASE_URL


class Base(DeclarativeBase):
    pass


_engine = None
_engine_url: str | None = None
_session_factory = None
_current_session: ContextVar[object | None] = ContextVar(
    "etf_keep_current_session", default=None)


def get_engine(url: str | None = None):
    global _engine, _engine_url, _session_factory
    target = url or DATABASE_URL
    if not target.startswith("mysql"):
        raise RuntimeError("ETF Keep 仅支持 MySQL DATABASE_URL")
    if _engine is None or _engine_url != target:
        kwargs = {"pool_pre_ping": True, "future": True}
        _engine = create_engine(target, **kwargs)
        _engine_url = target
        _session_factory = sessionmaker(
            bind=_engine, autoflush=False, expire_on_commit=False, future=True)
    return _engine


def configure_engine(url: str) -> None:
    """Test/CLI hook: replace the process-wide engine."""
    get_engine(url)


@contextmanager
def session_scope():
    existing = _current_session.get()
    if existing is not None:
        yield existing
        return
    get_engine()
    session = _session_factory()
    token = _current_session.set(session)
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        _current_session.reset(token)
        session.close()


transaction_scope = session_scope


def current_session():
    return _current_session.get()


def transactional(func):
    """Run one service command in a single, nestable MySQL transaction."""
    @wraps(func)
    def wrapped(*args, **kwargs):
        with transaction_scope():
            return func(*args, **kwargs)
    return wrapped


def create_schema(url: str | None = None) -> None:
    from monitor.database import orm_models  # noqa: F401
    Base.metadata.create_all(get_engine(url))
