"""SQLAlchemy engine/session lifecycle shared by MySQL and migration tools."""
from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from monitor.config import DATABASE_URL


class Base(DeclarativeBase):
    pass


_engine = None
_engine_url: str | None = None
_session_factory = None


def get_engine(url: str | None = None):
    global _engine, _engine_url, _session_factory
    target = url or DATABASE_URL
    if _engine is None or _engine_url != target:
        kwargs = {"pool_pre_ping": True, "future": True}
        if target.startswith("sqlite"):
            kwargs["connect_args"] = {"check_same_thread": False}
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
    get_engine()
    session = _session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def create_schema(url: str | None = None) -> None:
    from monitor.database import orm_models  # noqa: F401
    Base.metadata.create_all(get_engine(url))
