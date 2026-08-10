"""MySQL facts and instrument mappings for the new market-data layer."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from sqlalchemy import or_, select

from monitor.database.orm_base import session_scope
from monitor.database.orm_models import (
    FundNavFactOrm, InstrumentOrm, InstrumentProviderSymbolOrm, MarketDailyBarOrm,
    MarketDataFetchBatchOrm, MarketDataSyncJobOrm,
    MarketValuationFactOrm,
)
from monitor.market_data.domain import Adjustment, DailyBar, InstrumentRef


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def get_instrument(instrument_id: int) -> InstrumentRef | None:
    with session_scope() as session:
        row = session.get(InstrumentOrm, instrument_id)
        if row is None:
            return None
        return InstrumentRef(
            instrument_id=int(row.instrument_id), market=row.market,
            exchange=row.exchange, symbol=row.symbol, name=row.name or "",
        )


def find_instrument(market: str, exchange: str, symbol: str) -> InstrumentRef | None:
    with session_scope() as session:
        row = session.scalar(select(InstrumentOrm).where(
            InstrumentOrm.market == market.upper(),
            InstrumentOrm.exchange == exchange.upper(),
            InstrumentOrm.symbol == symbol.upper(),
        ))
        if row is None:
            return None
        return InstrumentRef(int(row.instrument_id), row.market, row.exchange,
                             row.symbol, row.name or "")


def ensure_instrument(market: str, exchange: str, symbol: str, *, name: str = "",
                      currency: str | None = None, timezone: str | None = None,
                      instrument_type: str = "etf") -> InstrumentRef:
    market, exchange, symbol = market.upper(), exchange.upper(), symbol.upper()
    timezone = timezone or {
        "CN": "Asia/Shanghai", "HK": "Asia/Hong_Kong", "US": "America/New_York",
    }.get(market, "UTC")
    now = _now()
    with session_scope() as session:
        row = session.scalar(select(InstrumentOrm).where(
            InstrumentOrm.market == market,
            InstrumentOrm.exchange == exchange,
            InstrumentOrm.symbol == symbol,
        ))
        if row is None:
            row = InstrumentOrm(
                market=market, exchange=exchange, symbol=symbol, name=name or None,
                instrument_type=instrument_type, currency=currency, timezone=timezone,
                status="active", created_at=now,
            )
            session.add(row)
            session.flush()
        return InstrumentRef(int(row.instrument_id), row.market, row.exchange,
                             row.symbol, row.name or "")


def set_provider_symbol(instrument_id: int, provider: str,
                        provider_symbol: str) -> None:
    now = _now()
    with session_scope() as session:
        row = session.scalar(select(InstrumentProviderSymbolOrm).where(
            InstrumentProviderSymbolOrm.instrument_id == instrument_id,
            InstrumentProviderSymbolOrm.provider == provider,
        ))
        if row is None:
            session.add(InstrumentProviderSymbolOrm(
                instrument_id=instrument_id, provider=provider,
                provider_symbol=provider_symbol, created_at=now,
            ))
        else:
            row.provider_symbol = provider_symbol
            row.updated_at = now


def get_provider_symbol(instrument_id: int, provider: str) -> str | None:
    with session_scope() as session:
        row = session.scalar(select(InstrumentProviderSymbolOrm).where(
            InstrumentProviderSymbolOrm.instrument_id == instrument_id,
            InstrumentProviderSymbolOrm.provider == provider,
        ))
        return row.provider_symbol if row else None


def latest_trade_date(instrument_id: int, adjustment: Adjustment) -> str | None:
    with session_scope() as session:
        return session.scalar(
            select(MarketDailyBarOrm.trade_date).where(
                MarketDailyBarOrm.instrument_id == instrument_id,
                MarketDailyBarOrm.adjustment == adjustment.value,
                MarketDailyBarOrm.quality_status != "rejected",
            ).order_by(MarketDailyBarOrm.trade_date.desc()).limit(1)
        )


def upsert_daily_bars(bars: list[DailyBar], batch_id: str,
                      fetched_at: str | None = None) -> int:
    """Portable ORM upsert; unique key prevents duplicate facts."""
    if not bars:
        return 0
    now = fetched_at or _now()
    written = 0
    with session_scope() as session:
        for bar in bars:
            trade_date = bar.trade_date.isoformat()
            row = session.scalar(select(MarketDailyBarOrm).where(
                MarketDailyBarOrm.instrument_id == bar.instrument_id,
                MarketDailyBarOrm.trade_date == trade_date,
                MarketDailyBarOrm.adjustment == bar.adjustment.value,
            ))
            values = {
                "open": bar.open, "high": bar.high, "low": bar.low,
                "close": bar.close, "volume": bar.volume,
                "provider": bar.provider, "provider_symbol": bar.provider_symbol,
                "provider_time": bar.provider_time, "fetched_at": now,
                "batch_id": batch_id, "quality_status": bar.quality_status.value,
                "quality_message": bar.quality_message,
                "data_version": bar.data_version, "updated_at": now,
            }
            if row is None:
                session.add(MarketDailyBarOrm(
                    instrument_id=bar.instrument_id, trade_date=trade_date,
                    adjustment=bar.adjustment.value, created_at=now, **values,
                ))
            else:
                for key, value in values.items():
                    setattr(row, key, value)
            written += 1
    return written


def get_daily_bars(instrument_id: int, start_date: str, end_date: str,
                   adjustment: Adjustment) -> list[DailyBar]:
    with session_scope() as session:
        rows = session.scalars(select(MarketDailyBarOrm).where(
            MarketDailyBarOrm.instrument_id == instrument_id,
            MarketDailyBarOrm.trade_date >= start_date,
            MarketDailyBarOrm.trade_date <= end_date,
            MarketDailyBarOrm.adjustment == adjustment.value,
            MarketDailyBarOrm.quality_status != "rejected",
        ).order_by(MarketDailyBarOrm.trade_date)).all()
        from datetime import date
        from monitor.market_data.domain import QualityStatus
        return [DailyBar(
            instrument_id=row.instrument_id, trade_date=date.fromisoformat(row.trade_date),
            adjustment=Adjustment(row.adjustment), open=float(row.open),
            high=float(row.high), low=float(row.low), close=float(row.close),
            volume=float(row.volume), provider=row.provider,
            provider_symbol=row.provider_symbol, provider_time=row.provider_time,
            quality_status=QualityStatus(row.quality_status),
            quality_message=row.quality_message, data_version=row.data_version,
        ) for row in rows]


def latest_daily_bar(instrument_id: int, as_of: str,
                     adjustment: Adjustment = Adjustment.FORWARD) -> dict | None:
    """Return the newest canonical daily close on or before the requested date."""
    with session_scope() as session:
        row = session.scalar(select(MarketDailyBarOrm).where(
            MarketDailyBarOrm.instrument_id == instrument_id,
            MarketDailyBarOrm.trade_date <= as_of,
            MarketDailyBarOrm.adjustment == adjustment.value,
            MarketDailyBarOrm.quality_status != "rejected",
        ).order_by(MarketDailyBarOrm.trade_date.desc()).limit(1))
        if row is None:
            return None
        return {"trade_date": row.trade_date, "close": float(row.close),
                "provider": row.provider, "quality_status": row.quality_status}


def upsert_fund_navs(instrument_id: int, rows: list[dict], *, provider: str,
                     batch_id: str) -> int:
    now = _now()
    written = 0
    with session_scope() as session:
        for item in rows:
            nav_date = str(item["date"])
            row = session.scalar(select(FundNavFactOrm).where(
                FundNavFactOrm.instrument_id == instrument_id,
                FundNavFactOrm.nav_date == nav_date,
            ))
            values = {
                "unit_nav": float(item["unit_nav"]), "provider": provider,
                "fetched_at": now, "batch_id": batch_id,
                "quality_status": item.get("quality_status", "valid"),
                "quality_message": item.get("quality_message"),
                "updated_at": now,
            }
            if row is None:
                session.add(FundNavFactOrm(
                    instrument_id=instrument_id, nav_date=nav_date,
                    created_at=now, **values))
            else:
                for key, value in values.items():
                    setattr(row, key, value)
            written += 1
    return written


def latest_fund_nav(instrument_id: int) -> dict | None:
    with session_scope() as session:
        row = session.scalar(select(FundNavFactOrm).where(
            FundNavFactOrm.instrument_id == instrument_id,
            FundNavFactOrm.quality_status != "rejected",
        ).order_by(FundNavFactOrm.nav_date.desc()).limit(1))
        return _orm_dict(row) if row else None


def get_fund_navs(instrument_id: int, start_date: str,
                  end_date: str) -> list[dict]:
    with session_scope() as session:
        rows = session.scalars(select(FundNavFactOrm).where(
            FundNavFactOrm.instrument_id == instrument_id,
            FundNavFactOrm.nav_date >= start_date,
            FundNavFactOrm.nav_date <= end_date,
            FundNavFactOrm.quality_status != "rejected",
        ).order_by(FundNavFactOrm.nav_date)).all()
        return [_orm_dict(row) for row in rows]


def upsert_valuation(instrument_id: int, valuation_date: str, payload: dict,
                     *, provider: str, batch_id: str,
                     quality_status: str = "valid",
                     quality_message: str | None = None) -> None:
    now = _now()
    with session_scope() as session:
        row = session.scalar(select(MarketValuationFactOrm).where(
            MarketValuationFactOrm.instrument_id == instrument_id,
            MarketValuationFactOrm.valuation_date == valuation_date,
            MarketValuationFactOrm.provider == provider,
        ))
        values = {
            "payload_json": json.dumps(payload, ensure_ascii=False),
            "fetched_at": now, "batch_id": batch_id,
            "quality_status": quality_status,
            "quality_message": quality_message, "updated_at": now,
        }
        if row is None:
            session.add(MarketValuationFactOrm(
                instrument_id=instrument_id, valuation_date=valuation_date,
                provider=provider, created_at=now, **values))
        else:
            for key, value in values.items():
                setattr(row, key, value)


def latest_valuation(instrument_id: int, as_of: str | None = None) -> dict | None:
    statement = select(MarketValuationFactOrm).where(
        MarketValuationFactOrm.instrument_id == instrument_id,
        MarketValuationFactOrm.quality_status != "rejected",
    )
    if as_of:
        statement = statement.where(MarketValuationFactOrm.valuation_date <= as_of)
    with session_scope() as session:
        row = session.scalar(statement.order_by(
            MarketValuationFactOrm.valuation_date.desc(),
            MarketValuationFactOrm.id.desc()).limit(1))
        if row is None:
            return None
        payload = json.loads(row.payload_json)
        payload.update({
            "valuation_date": row.valuation_date,
            "provider": row.provider,
            "quality_status": row.quality_status,
        })
        return payload


def has_daily_bar_coverage(instrument_id: int, start_date: str, end_date: str,
                           adjustment: Adjustment) -> bool:
    """Only claim coverage after a successful job spans the requested range."""
    with session_scope() as session:
        job_id = session.scalar(select(MarketDataSyncJobOrm.id).where(
            MarketDataSyncJobOrm.instrument_id == instrument_id,
            MarketDataSyncJobOrm.data_type == "daily_bar",
            MarketDataSyncJobOrm.adjustment == adjustment.value,
            MarketDataSyncJobOrm.status == "succeeded",
            MarketDataSyncJobOrm.start_date <= start_date,
            MarketDataSyncJobOrm.end_date >= end_date,
        ).limit(1))
        return job_id is not None


def create_sync_job(*, instrument_id: int, data_type: str,
                    adjustment: Adjustment | None, start_date: str | None,
                    end_date: str | None, trigger_type: str, priority: int,
                    idempotency_key: str,
                    requested_by_user_id: int | None = None) -> dict:
    now = _now()
    with session_scope() as session:
        row = session.scalar(select(MarketDataSyncJobOrm).where(
            MarketDataSyncJobOrm.idempotency_key == idempotency_key))
        if row is None:
            row = MarketDataSyncJobOrm(
                instrument_id=instrument_id, data_type=data_type,
                adjustment=adjustment.value if adjustment else None,
                start_date=start_date, end_date=end_date,
                trigger_type=trigger_type, priority=priority, status="pending",
                idempotency_key=idempotency_key,
                requested_by_user_id=requested_by_user_id,
                attempt_count=0, created_at=now,
            )
            session.add(row)
            session.flush()
        return _orm_dict(row)


def get_sync_job(job_id: int) -> dict | None:
    with session_scope() as session:
        row = session.get(MarketDataSyncJobOrm, job_id)
        return _orm_dict(row) if row else None


def list_sync_jobs(*, status: str | None = None, instrument_id: int | None = None,
                   data_type: str | None = None, limit: int = 100) -> list[dict]:
    statement = select(MarketDataSyncJobOrm)
    if status:
        statement = statement.where(MarketDataSyncJobOrm.status == status)
    if instrument_id:
        statement = statement.where(
            MarketDataSyncJobOrm.instrument_id == instrument_id)
    if data_type:
        statement = statement.where(MarketDataSyncJobOrm.data_type == data_type)
    statement = statement.order_by(
        MarketDataSyncJobOrm.priority.desc(),
        MarketDataSyncJobOrm.created_at,
    ).limit(limit)
    with session_scope() as session:
        return [_orm_dict(row) for row in session.scalars(statement).all()]


def list_pending_sync_jobs(limit: int = 10, data_type: str | None = None) -> list[dict]:
    now = _now()
    statement = select(MarketDataSyncJobOrm).where(
        MarketDataSyncJobOrm.status == "pending",
        or_(MarketDataSyncJobOrm.next_retry_at.is_(None),
            MarketDataSyncJobOrm.next_retry_at <= now),
    )
    if data_type:
        statement = statement.where(MarketDataSyncJobOrm.data_type == data_type)
    statement = statement.order_by(
        MarketDataSyncJobOrm.priority.desc(),
        MarketDataSyncJobOrm.created_at,
    ).limit(limit)
    with session_scope() as session:
        return [_orm_dict(row) for row in session.scalars(statement).all()]


def recover_stale_running_jobs(timeout_seconds: int) -> int:
    """Single-worker crash recovery; this is not a multi-instance lease."""
    cutoff = (
        datetime.now().astimezone() - timedelta(seconds=max(timeout_seconds, 1))
    ).isoformat(timespec="seconds")
    now = _now()
    with session_scope() as session:
        rows = session.scalars(select(MarketDataSyncJobOrm).where(
            MarketDataSyncJobOrm.status == "running",
            MarketDataSyncJobOrm.started_at <= cutoff,
        )).all()
        job_ids = [int(row.id) for row in rows]
        batches = session.scalars(select(MarketDataFetchBatchOrm).where(
            MarketDataFetchBatchOrm.job_id.in_(job_ids),
            MarketDataFetchBatchOrm.status == "running",
        )).all() if job_ids else []
        for batch in batches:
            batch.status = "failed"
            batch.error_message = "单实例 Worker 中断，批次已超时"
            batch.finished_at = now
        for row in rows:
            row.status = "pending"
            row.next_retry_at = now
            row.finished_at = now
            row.error_code = "WorkerInterrupted"
            row.error_message = "单实例 Worker 中断，超时后自动恢复"
        return len(rows)


def retry_sync_job(job_id: int) -> dict:
    with session_scope() as session:
        row = session.get(MarketDataSyncJobOrm, job_id)
        if row is None:
            raise KeyError(f"同步任务不存在：{job_id}")
        if row.status not in {"failed", "partial"}:
            raise ValueError("只有failed或partial任务可以重试")
        row.status = "pending"
        row.next_retry_at = None
        row.error_code = None
        row.error_message = None
        row.started_at = None
        row.finished_at = None
        session.flush()
        return _orm_dict(row)


def mark_job_running(job_id: int) -> None:
    with session_scope() as session:
        row = session.get(MarketDataSyncJobOrm, job_id)
        if row is None:
            raise KeyError(f"同步任务不存在：{job_id}")
        row.status = "running"
        row.attempt_count = int(row.attempt_count or 0) + 1
        row.started_at = _now()
        row.error_code = None
        row.error_message = None


def finish_job(job_id: int, status: str, *, error_code: str | None = None,
               error_message: str | None = None) -> None:
    with session_scope() as session:
        row = session.get(MarketDataSyncJobOrm, job_id)
        if row is None:
            raise KeyError(f"同步任务不存在：{job_id}")
        row.status = status
        row.error_code = error_code
        row.error_message = error_message
        row.finished_at = _now()


def fail_or_retry_job(job_id: int, *, error_code: str, error_message: str,
                      max_attempts: int, base_delay_seconds: int) -> dict:
    """Schedule transient retries with exponential backoff, then fail terminally."""
    with session_scope() as session:
        row = session.get(MarketDataSyncJobOrm, job_id)
        if row is None:
            raise KeyError(f"同步任务不存在：{job_id}")
        attempts = int(row.attempt_count or 0)
        row.error_code = error_code
        row.error_message = error_message
        row.finished_at = _now()
        if attempts < max_attempts:
            delay = base_delay_seconds * (2 ** max(0, attempts - 1))
            row.status = "pending"
            row.next_retry_at = (
                datetime.now().astimezone() + timedelta(seconds=delay)
            ).isoformat(timespec="seconds")
        else:
            row.status = "failed"
            row.next_retry_at = None
        session.flush()
        return _orm_dict(row)


def start_fetch_batch(*, batch_id: str, job_id: int, instrument_id: int,
                      data_type: str, provider: str, provider_symbol: str,
                      requested_start: str | None,
                      requested_end: str | None) -> None:
    with session_scope() as session:
        session.add(MarketDataFetchBatchOrm(
            batch_id=batch_id, job_id=job_id, instrument_id=instrument_id,
            data_type=data_type, provider=provider,
            provider_symbol=provider_symbol, requested_start=requested_start,
            requested_end=requested_end, status="running", started_at=_now(),
        ))


def finish_fetch_batch(batch_id: str, status: str, *, received_count: int = 0,
                       accepted_count: int = 0, rejected_count: int = 0,
                       error_message: str | None = None) -> None:
    with session_scope() as session:
        row = session.get(MarketDataFetchBatchOrm, batch_id)
        if row is None:
            return
        row.status = status
        row.received_count = received_count
        row.accepted_count = accepted_count
        row.rejected_count = rejected_count
        row.error_message = error_message
        row.finished_at = _now()


def _orm_dict(row) -> dict:
    return {column.name: getattr(row, column.name) for column in row.__table__.columns}
