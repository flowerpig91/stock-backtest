"""用户关注关系仓储；公共标的信息始终从 instrument/catalog 读取。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from monitor.database.orm_base import session_scope
from monitor.database.orm_models import (
    EtfCatalogOrm, EtfInfoOrm, InstrumentOrm, UserWatchlistOrm,
)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure_active(user_id: int, instrument_id: int) -> dict:
    """创建或恢复关注；可安全地在计划核心事务中嵌套调用。"""
    with session_scope() as session:
        row = session.scalar(select(UserWatchlistOrm).where(
            UserWatchlistOrm.user_id == int(user_id),
            UserWatchlistOrm.instrument_id == int(instrument_id),
        ))
        created = row is None
        restored = bool(row is not None and row.status != "active")
        now = _now()
        if row is None:
            row = UserWatchlistOrm(
                user_id=int(user_id), instrument_id=int(instrument_id),
                status="active", created_at=now, updated_at=now)
            session.add(row)
        elif restored:
            row.status = "active"
            row.updated_at = now
        session.flush()
        return {"id": row.id, "created": created, "restored": restored}


def mark_removed(user_id: int, instrument_id: int) -> bool:
    with session_scope() as session:
        row = session.scalar(select(UserWatchlistOrm).where(
            UserWatchlistOrm.user_id == int(user_id),
            UserWatchlistOrm.instrument_id == int(instrument_id),
            UserWatchlistOrm.status == "active",
        ))
        if row is None:
            return False
        row.status = "removed"
        row.updated_at = _now()
        return True


def list_active(user_id: int | None = None) -> list[dict]:
    with session_scope() as session:
        stmt = (
            select(UserWatchlistOrm, InstrumentOrm, EtfCatalogOrm, EtfInfoOrm)
            .join(InstrumentOrm,
                  InstrumentOrm.instrument_id == UserWatchlistOrm.instrument_id)
            .outerjoin(EtfCatalogOrm,
                       EtfCatalogOrm.instrument_id == UserWatchlistOrm.instrument_id)
            .outerjoin(EtfInfoOrm,
                       EtfInfoOrm.instrument_id == UserWatchlistOrm.instrument_id)
            .where(UserWatchlistOrm.status == "active")
        )
        if user_id is not None:
            stmt = stmt.where(UserWatchlistOrm.user_id == int(user_id))
        rows = session.execute(stmt.order_by(InstrumentOrm.symbol)).all()
        result = []
        for relation, instrument, catalog, info in rows:
            source = catalog or info
            result.append({
                "id": relation.id, "user_id": relation.user_id,
                "instrument_id": relation.instrument_id,
                "status": relation.status, "code": instrument.symbol,
                "name": getattr(source, "name", None) or instrument.name or instrument.symbol,
                "region": getattr(source, "region", None) or "cn",
                "qdii": bool(getattr(source, "is_qdii", 0)),
            })
        return result


def get_active(user_id: int, code: str) -> dict | None:
    return next((row for row in list_active(user_id) if row["code"] == code), None)

