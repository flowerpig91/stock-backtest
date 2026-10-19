"""MySQL repository entry point backed by SQLAlchemy ORM schema metadata."""
from __future__ import annotations

import logging
from datetime import date as _date, datetime

from sqlalchemy import select

from monitor.database import mysql_queries as _queries
from monitor.database.models import PortfolioSnapshot, Position, TradeLog
from monitor.database.orm_base import create_schema, session_scope
from monitor.database.orm_models import (
    AccountFundOrm, DailyPositionReportOrm, InstrumentOrm, MarketDailyBarOrm,
    PortfolioOrm, PortfolioSnapshotOrm, TradeLogOrm, UserOrm,
)
from monitor.database.sqlalchemy_compat import get_compat_connection

logger = logging.getLogger(__name__)


get_conn = get_compat_connection


def migrate() -> None:
    create_schema()


def init_db() -> None:
    create_schema()
    from monitor.database.auth_migration import migrate_password_auth
    migrate_password_auth()
    _queries.get_conn = get_conn
    _queries.seed_strategy_config()
    _queries.seed_premium_thresholds()
    from monitor.notification.message_service import seed_templates
    seed_templates()
    _queries.backfill_premium_statistics()


def backup_db(backup_dir=None):
    logger.info("MySQL backup is managed externally; backup_db skipped")
    return None


# Query functions are database-neutral after get_conn is routed through the
# SQLAlchemy adapter. Export them under the established repository contract.
_queries.get_conn = get_conn
for _name in dir(_queries):
    if _name.startswith("_") or _name in {"get_conn", "init_db", "migrate", "backup_db"}:
        continue
    _value = getattr(_queries, _name)
    if callable(_value):
        globals()[_name] = _value


def _row_dict(row) -> dict:
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}


# Core financial facts use ORM sessions directly. Less critical configuration
# queries continue through the compatibility adapter during the staged rewrite.
def insert_trade(t: TradeLog, user_id: int) -> int:
    with session_scope() as session:
        row = TradeLogOrm(
            user_id=user_id, instrument_id=t.instrument_id,
            date=t.date, code=t.code, action=t.action, shares=t.shares,
            price=t.price, gross_amount=t.gross_amount, fee=t.fee,
            net_amount=t.net_amount, note=t.note,
            plan_execution_id=t.plan_execution_id,
            execution_type=t.execution_type,
            source=t.source, source_reference=t.source_reference,
        )
        session.add(row)
        session.flush()
        return int(row.id)


def get_trades(user_id: int | None = None, code: str | None = None,
               since: str | None = None) -> list[TradeLog]:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    statement = select(TradeLogOrm).where(TradeLogOrm.user_id == user_id)
    if code:
        statement = statement.where(TradeLogOrm.code == code)
    if since:
        statement = statement.where(TradeLogOrm.date > since)
    statement = statement.order_by(TradeLogOrm.id)
    with session_scope() as session:
        rows = session.scalars(statement).all()
        return [TradeLog(**_row_dict(row)) for row in rows]


def get_trades_by_instrument(user_id: int, instrument_id: int,
                             since: str | None = None) -> list[TradeLog]:
    statement = select(TradeLogOrm).where(
        TradeLogOrm.user_id == user_id,
        TradeLogOrm.instrument_id == instrument_id,
    )
    if since:
        statement = statement.where(TradeLogOrm.date > since)
    with session_scope() as session:
        rows = session.scalars(statement.order_by(TradeLogOrm.id)).all()
        return [TradeLog(**_row_dict(row)) for row in rows]


def get_price_on_or_before(code: str, date: str) -> float | None:
    """Return the newest stored price, preferring the daily report on a tie.

    使用 ORM 查询，确保 MySQL 上的排序和空值行为明确。
    """
    with session_scope() as session:
        bar = session.scalar(
            select(MarketDailyBarOrm)
            .join(InstrumentOrm,
                  InstrumentOrm.instrument_id == MarketDailyBarOrm.instrument_id)
            .where(InstrumentOrm.symbol == code,
                   MarketDailyBarOrm.trade_date <= date)
            .order_by(
                MarketDailyBarOrm.trade_date.desc(),
                MarketDailyBarOrm.id.desc(),
            ).limit(1)
        )
        report = session.scalar(
            select(DailyPositionReportOrm).where(
                DailyPositionReportOrm.code == code,
                DailyPositionReportOrm.date <= date,
                DailyPositionReportOrm.current_price.is_not(None),
            ).order_by(
                DailyPositionReportOrm.date.desc(), DailyPositionReportOrm.id.desc()
            ).limit(1)
        )
        candidates = []
        if bar is not None:
            candidates.append((bar.trade_date, 1, bar.id, bar.close))
        if report is not None:
            candidates.append((report.date, 2, report.id, report.current_price))
        if not candidates:
            return None
        return float(max(candidates, key=lambda item: item[:3])[3])


def insert_cash(user_id: int, change_type: str, amount: float, source_type: str,
                date: str | None = None, note: str = "") -> float:
    with session_scope() as session:
        session.scalar(select(UserOrm.id).where(
            UserOrm.id == user_id).with_for_update())
        previous = session.scalar(
            select(AccountFundOrm).where(AccountFundOrm.user_id == user_id)
            .order_by(AccountFundOrm.id.desc())
            .limit(1).with_for_update()
        )
        balance = float(previous.balance if previous else 0) + float(amount)
        session.add(AccountFundOrm(
            user_id=user_id, date=date or _date.today().isoformat(), change_type=change_type,
            amount=amount, balance=balance, source_type=source_type, note=note,
        ))
        return balance


def get_cash(user_id: int | None = None) -> float:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    with session_scope() as session:
        row = session.scalar(
            select(AccountFundOrm).where(AccountFundOrm.user_id == user_id)
            .order_by(AccountFundOrm.id.desc()).limit(1)
        )
        return float(row.balance) if row else 0.0


def get_account_funds(user_id: int | None = None, start: str | None = None,
                      end: str | None = None,
                      change_type: str | None = None) -> list[dict]:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    statement = select(AccountFundOrm).where(AccountFundOrm.user_id == user_id)
    if start:
        statement = statement.where(AccountFundOrm.date >= start)
    if end:
        statement = statement.where(AccountFundOrm.date <= end)
    if change_type:
        statement = statement.where(AccountFundOrm.change_type == change_type)
    statement = statement.order_by(AccountFundOrm.date, AccountFundOrm.id)
    with session_scope() as session:
        return [_row_dict(row) for row in session.scalars(statement).all()]


def upsert_position(p: Position, user_id: int) -> None:
    with session_scope() as session:
        row = session.scalar(select(PortfolioOrm).where(
            PortfolioOrm.user_id == user_id,
            PortfolioOrm.instrument_id == p.instrument_id,
        )) if p.instrument_id is not None else None
        if row is None:
            row = session.scalar(select(PortfolioOrm).where(
                PortfolioOrm.user_id == user_id,
                PortfolioOrm.code == p.code,
            ))
        if row is None:
            row = PortfolioOrm(
                code=p.code, user_id=user_id, instrument_id=p.instrument_id)
            session.add(row)
        row.instrument_id = p.instrument_id
        row.shares = p.shares
        row.avg_cost = p.avg_cost
        row.cost_method = p.cost_method
        row.updated_at = p.updated_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        row.position_source = p.position_source
        row.source_as_of = p.source_as_of
        row.source_reference = p.source_reference


def get_position(user_id: int | None, code: str) -> Position | None:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    with session_scope() as session:
        row = session.scalar(select(PortfolioOrm).where(
            PortfolioOrm.user_id == user_id,
            PortfolioOrm.code == code,
        ))
        return Position(**_row_dict(row)) if row else None


def get_position_by_instrument(user_id: int, instrument_id: int) -> Position | None:
    with session_scope() as session:
        row = session.scalar(select(PortfolioOrm).where(
            PortfolioOrm.user_id == user_id,
            PortfolioOrm.instrument_id == instrument_id,
        ))
        return Position(**_row_dict(row)) if row else None


def get_positions(user_id: int | None = None,
                  nonzero: bool = True) -> list[Position]:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    statement = select(PortfolioOrm).where(PortfolioOrm.user_id == user_id)
    if nonzero:
        statement = statement.where(PortfolioOrm.shares > 0)
    statement = statement.order_by(PortfolioOrm.code)
    with session_scope() as session:
        return [Position(**_row_dict(row)) for row in session.scalars(statement).all()]


def insert_snapshot(snapshot: PortfolioSnapshot, user_id: int) -> None:
    with session_scope() as session:
        row = session.scalar(select(PortfolioSnapshotOrm).where(
            PortfolioSnapshotOrm.user_id == user_id,
            PortfolioSnapshotOrm.date == snapshot.date
        ))
        if row is None:
            row = PortfolioSnapshotOrm(date=snapshot.date, user_id=user_id)
            session.add(row)
        for name in (
            "total_asset", "stock_value", "stock_cost", "cash", "position_ratio",
            "profit_loss", "profit_rate", "max_drawdown",
        ):
            setattr(row, name, getattr(snapshot, name))


def _snapshot(row) -> PortfolioSnapshot:
    return PortfolioSnapshot(**_row_dict(row))


def get_snapshots(user_id: int | None = None,
                  limit: int = 365) -> list[PortfolioSnapshot]:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    with session_scope() as session:
        rows = session.scalars(
            select(PortfolioSnapshotOrm).where(
                PortfolioSnapshotOrm.user_id == user_id).order_by(
                PortfolioSnapshotOrm.date.desc()).limit(limit)
        ).all()
        return [_snapshot(row) for row in rows]


def get_latest_snapshot(user_id: int | None = None) -> PortfolioSnapshot | None:
    rows = get_snapshots(user_id, 1)
    return rows[0] if rows else None


def get_snapshots_range(user_id: int | str, start: str,
                        end: str | None = None) -> list[PortfolioSnapshot]:
    if end is None:
        user_id, start, end = None, user_id, start
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id if isinstance(user_id, int) else None)
    with session_scope() as session:
        rows = session.scalars(select(PortfolioSnapshotOrm).where(
            PortfolioSnapshotOrm.user_id == user_id,
            PortfolioSnapshotOrm.date >= start,
            PortfolioSnapshotOrm.date <= end,
        ).order_by(PortfolioSnapshotOrm.date)).all()
        return [_snapshot(row) for row in rows]


def get_snapshot_on_or_before(user_id: int | str,
                              date: str | None = None) -> PortfolioSnapshot | None:
    if date is None:
        user_id, date = None, user_id
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id if isinstance(user_id, int) else None)
    with session_scope() as session:
        row = session.scalar(select(PortfolioSnapshotOrm).where(
            PortfolioSnapshotOrm.user_id == user_id,
            PortfolioSnapshotOrm.date <= date
        ).order_by(PortfolioSnapshotOrm.date.desc()).limit(1))
        return _snapshot(row) if row else None


def max_total_asset_before(user_id: int | str, date: str | None = None) -> float:
    if date is None:
        user_id, date = None, user_id
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id if isinstance(user_id, int) else None)
    with session_scope() as session:
        values = session.scalars(select(PortfolioSnapshotOrm.total_asset).where(
            PortfolioSnapshotOrm.user_id == user_id,
            PortfolioSnapshotOrm.date <= date
        )).all()
        return max((float(value) for value in values if value is not None), default=0.0)
