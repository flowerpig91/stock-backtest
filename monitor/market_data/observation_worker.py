"""Collect public observation inputs before business scans.

This is the only monitor-layer entry allowed to call realtime/NAV/valuation
providers. scan.py and API services consume QueryService or stored facts only.
"""
from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta

from monitor import database as db
from monitor.database.orm_base import session_scope
from monitor.market_data import repository
from monitor.market_data.providers import (
    AkShareNavProvider, AkShareRealtimeProvider, AkShareValuationProvider,
)
from monitor.market_data.sync_service import ensure_legacy_instrument, normalize_market
from monitor.market_data.query_service import market_data_query

logger = logging.getLogger(__name__)


def active_codes() -> list[str]:
    """系统级公共采集范围，不读取任何单个用户的私有 repository。"""
    from sqlalchemy import text

    with session_scope() as session:
        rows = session.execute(text(
            "SELECT DISTINCT i.symbol FROM instrument i JOIN ("
            "SELECT instrument_id FROM user_watchlist WHERE status='active' "
            "UNION SELECT instrument_id FROM investment_plan WHERE status='active' "
            "UNION SELECT instrument_id FROM `position` WHERE shares>0"
            ") active ON active.instrument_id=i.instrument_id "
            "WHERE i.status='active' ORDER BY i.symbol"
        )).scalars().all()
    return [str(code) for code in rows if code]


def prepare_market_data_for_scan(codes: list[str] | None = None,
                                 persist: bool = True) -> dict:
    codes = codes or active_codes()
    jobs = submit_observation_jobs(codes, include_persistent=persist)
    quote_result = execute_quote_jobs(jobs["realtime_quote"])
    nav_results, valuation_results = {}, {}
    if persist:
        for job in jobs["unit_nav"]:
            nav_results[str(job["symbol"])] = execute_observation_job(job)
        for job in jobs["valuation"]:
            valuation_results[str(job["symbol"])] = execute_observation_job(job)
    return {
        "quotes": quote_result,
        "navs": nav_results,
        "valuations": valuation_results,
    }


def submit_observation_jobs(
    codes: list[str], *, include_persistent: bool = True,
    enqueue: bool = False, trigger_type: str = "scheduled",
    requested_by_user_id: int | None = None, history_days: int = 14,
    include_premium: bool = False,
) -> dict[str, list[dict]]:
    """Create per-instrument jobs; quote jobs are later executed as one provider batch."""
    from monitor.infrastructure import get_job_queue
    from monitor.market_data.sync_service import QUEUE_NAME

    now = datetime.now().astimezone()
    bucket_minute = (now.minute // 5) * 5
    quote_bucket = now.replace(minute=bucket_minute, second=0,
                               microsecond=0).isoformat(timespec="minutes")
    today = date.today()
    jobs: dict[str, list[dict]] = {
        "realtime_quote": [], "unit_nav": [], "valuation": [],
        "premium_history": []}
    for code in codes:
        instrument = _instrument_for_code(code)
        definitions = [(
            "realtime_quote", None, today.isoformat(), today.isoformat(),
            f"{instrument.instrument_id}:realtime_quote:{quote_bucket}:v1", 100,
        )]
        if include_persistent:
            definitions.extend([
                ("unit_nav", None, (today - timedelta(days=max(history_days, 1) - 1)).isoformat(),
                 today.isoformat(),
                 f"{instrument.instrument_id}:unit_nav:{history_days}:{today.isoformat()}:v1", 80),
                ("valuation", None, today.isoformat(), today.isoformat(),
                 f"{instrument.instrument_id}:valuation:{today.isoformat()}:v1", 40),
            ])
            if include_premium:
                definitions.append((
                    "premium_history", None,
                    (today - timedelta(days=max(history_days, 1) - 1)).isoformat(),
                    today.isoformat(),
                    f"{instrument.instrument_id}:premium_history:{history_days}:"
                    f"{today.isoformat()}:v1", 60,
                ))
        for data_type, adjustment, start, end, key, priority in definitions:
            job = repository.create_sync_job(
                instrument_id=instrument.instrument_id, data_type=data_type,
                adjustment=adjustment, start_date=start, end_date=end,
                trigger_type=trigger_type, priority=priority,
                idempotency_key=key,
                requested_by_user_id=requested_by_user_id)
            if job["status"] in {"failed", "partial"}:
                job = repository.retry_sync_job(int(job["id"]))
            job["symbol"] = code
            jobs[data_type].append(job)
            if enqueue and job["status"] == "pending":
                get_job_queue().enqueue(QUEUE_NAME, {"job_id": int(job["id"])})
    return jobs


def _failure(job: dict, exc: Exception) -> dict:
    from monitor import config
    updated = repository.fail_or_retry_job(
        int(job["id"]), error_code=exc.__class__.__name__,
        error_message=str(exc), max_attempts=config.MARKET_DATA_MAX_ATTEMPTS,
        base_delay_seconds=config.MARKET_DATA_RETRY_BASE_SECONDS)
    return {"job_id": int(job["id"]), "status": updated["status"],
            "next_retry_at": updated.get("next_retry_at"), "error": str(exc)}


def _finish_batch_failure(job: dict, batch_id: str, exc: Exception) -> dict:
    """批次失败和任务退避状态必须原子提交。"""
    from monitor import config
    with session_scope():
        repository.finish_fetch_batch(batch_id, "failed", error_message=str(exc))
        updated = repository.fail_or_retry_job(
            int(job["id"]), error_code=exc.__class__.__name__,
            error_message=str(exc), max_attempts=config.MARKET_DATA_MAX_ATTEMPTS,
            base_delay_seconds=config.MARKET_DATA_RETRY_BASE_SECONDS)
    return {"job_id": int(job["id"]), "status": updated["status"],
            "next_retry_at": updated.get("next_retry_at"), "error": str(exc)}


def execute_quote_jobs(jobs: list[dict]) -> dict:
    all_codes = [str(job["symbol"]) for job in jobs]
    cached_data = market_data_query.get_latest_quotes(all_codes)
    pending = [job for job in jobs if job.get("status") == "pending"]
    if not pending:
        return {"requested": len(all_codes), "received": len(cached_data),
                "cached": len(cached_data), "data": cached_data, "jobs": []}
    for job in pending:
        repository.mark_job_running(int(job["id"]))
    codes = [str(job["symbol"]) for job in pending]
    batch_by_job = {int(job["id"]): uuid.uuid4().hex for job in pending}
    for job in pending:
        repository.start_fetch_batch(
            batch_id=batch_by_job[int(job["id"])], job_id=int(job["id"]),
            instrument_id=int(job["instrument_id"]), data_type="realtime_quote",
            provider="akshare", provider_symbol=str(job["symbol"]),
            requested_start=job.get("start_date"), requested_end=job.get("end_date"))
    try:
        snapshots = AkShareRealtimeProvider().fetch_quotes(codes)
    except Exception as exc:  # noqa: BLE001
        results = []
        for job in pending:
            results.append(_finish_batch_failure(
                job, batch_by_job[int(job["id"])], exc))
        return {"requested": len(all_codes), "received": len(cached_data),
                "cached": len(cached_data), "data": cached_data, "jobs": results}
    cached = market_data_query.cache_quotes(snapshots)
    combined = {**cached_data, **snapshots}
    results = []
    for job in pending:
        code, job_id = str(job["symbol"]), int(job["id"])
        if code in snapshots:
            with session_scope():
                repository.finish_fetch_batch(
                    batch_by_job[job_id], "succeeded", received_count=1,
                    accepted_count=1)
                repository.finish_job(job_id, "succeeded")
            results.append({"job_id": job_id, "status": "succeeded"})
        else:
            exc = ValueError(f"实时行情未返回标的：{code}")
            results.append(_finish_batch_failure(
                job, batch_by_job[job_id], exc))
    return {"requested": len(all_codes), "received": len(combined),
            "cached": cached, "data": combined, "jobs": results}


def execute_observation_job(job: dict) -> dict:
    if job.get("status") == "succeeded":
        return {"job_id": int(job["id"]), "status": "succeeded", "written": 0}
    if job.get("status") != "pending":
        return {"job_id": int(job["id"]), "status": str(job.get("status")),
                "written": 0, "error": job.get("error_message")}
    job_id, instrument_id = int(job["id"]), int(job["instrument_id"])
    repository.mark_job_running(job_id)
    instrument = repository.get_instrument(instrument_id)
    if instrument is None:
        return _failure(job, KeyError(f"标的不存在：{instrument_id}"))
    batch_id = uuid.uuid4().hex
    data_type = str(job["data_type"])
    provider_name = {
        "unit_nav": "akshare_unit_nav",
        "valuation": "akshare_legulegu",
        "premium_history": "derived_daily_bar_nav",
    }.get(data_type, "unknown")
    repository.start_fetch_batch(
        batch_id=batch_id, job_id=job_id, instrument_id=instrument_id,
        data_type=data_type, provider=provider_name,
        provider_symbol=instrument.symbol, requested_start=job.get("start_date"),
        requested_end=job.get("end_date"))
    try:
        if data_type == "unit_nav":
            if instrument.market != "CN":
                rows = []
            else:
                rows = AkShareNavProvider().fetch_navs(
                    instrument.symbol, date.fromisoformat(job["start_date"]),
                    date.fromisoformat(job["end_date"]))
            written = len(rows)
        elif data_type == "valuation":
            payload = AkShareValuationProvider().fetch_valuation(instrument.symbol)
            quality = "valid" if payload.get("available") else "partial"
            written = 1
        elif data_type == "premium_history":
            premium_rows = _premium_history_rows(
                instrument, job["start_date"], job["end_date"])
            written = len(premium_rows)
        else:
            raise ValueError(f"不支持的Observation任务类型：{data_type}")
        # 外部请求已结束；事实/兼容投影、批次和任务状态同事务提交。
        with session_scope():
            if data_type == "unit_nav":
                written = repository.upsert_fund_navs(
                    instrument_id, rows, provider=provider_name,
                    batch_id=batch_id)
                for row in rows:
                    db.upsert_unit_nav(
                        row["date"], instrument.symbol, row["unit_nav"],
                        provider_name)
            elif data_type == "valuation":
                repository.upsert_valuation(
                    instrument_id, job["end_date"], payload, provider=provider_name,
                    batch_id=batch_id, quality_status=quality,
                    quality_message=(payload.get("note")
                                     if quality != "valid" else None))
            else:
                for row in premium_rows:
                    db.record_premium(**row)
            repository.finish_fetch_batch(
                batch_id, "succeeded", received_count=written,
                accepted_count=written)
            repository.finish_job(job_id, "succeeded")
        return {"job_id": job_id, "status": "succeeded", "written": written,
                "batch_id": batch_id}
    except Exception as exc:  # noqa: BLE001
        return _finish_batch_failure(job, batch_id, exc)


def _premium_history_rows(instrument, start_date: str, end_date: str) -> list[dict]:
    """Derive public premium history from already persisted canonical facts."""
    from monitor.market_data.domain import Adjustment
    from monitor.strategy.premium import classify_premium, compute_premium

    bars = repository.get_daily_bars(
        instrument.instrument_id, start_date, end_date, Adjustment.NONE)
    navs = repository.get_fund_navs(
        instrument.instrument_id, start_date, end_date)
    nav_by_date = {row["nav_date"]: float(row["unit_nav"]) for row in navs}
    result = []
    for bar in bars:
        nav = nav_by_date.get(bar.trade_date.isoformat())
        premium_pct = compute_premium(float(bar.close), nav) if nav else None
        if premium_pct is None:
            continue
        result.append({
            "date": bar.trade_date.isoformat(), "code": instrument.symbol,
            "market_price": float(bar.close), "iopv": None,
            "premium_pct": round(premium_pct, 2),
            "level": classify_premium(premium_pct)["level"],
            "source": "market_fact_close_unit_nav",
            "data_status": "invalid_outlier" if abs(premium_pct) > 30 else "ok",
            "unit_nav": nav,
        })
    return result


def refresh_realtime_quotes(codes: list[str]) -> dict:
    if not codes:
        return {"requested": 0, "received": 0, "cached": 0, "data": {}}
    snapshots = AkShareRealtimeProvider().fetch_quotes(codes)
    cached = market_data_query.cache_quotes(snapshots)
    return {"requested": len(codes), "received": len(snapshots),
            "cached": cached, "data": snapshots}


def _instrument_for_code(code: str):
    info = db.get_etf_info(code)
    market = normalize_market(
        info.market if info else "CN")
    return ensure_legacy_instrument(
        code, market, name=info.name if info else code,
        currency=info.currency if info else None)


def refresh_recent_navs(codes: list[str], days: int = 14) -> dict:
    provider = AkShareNavProvider()
    end, start = date.today(), date.today() - timedelta(days=max(days, 1) - 1)
    results = {}
    for code in codes:
        try:
            instrument = _instrument_for_code(code)
            if instrument.market != "CN":
                results[code] = {"written": 0, "status": "not_applicable"}
                continue
            rows = provider.fetch_navs(code, start, end)
            batch_id = uuid.uuid4().hex
            written = repository.upsert_fund_navs(
                instrument.instrument_id, rows, provider=provider.name,
                batch_id=batch_id)
            # Compatibility projection for existing premium/history APIs.
            for row in rows:
                db.upsert_unit_nav(row["date"], code, row["unit_nav"], provider.name)
            results[code] = {"written": written, "batch_id": batch_id}
        except Exception as exc:  # noqa: BLE001
            logger.warning("Worker同步 %s 净值失败：%s", code, exc)
            results[code] = {"written": 0, "error": str(exc)}
    return results


def refresh_valuations(codes: list[str]) -> dict:
    provider = AkShareValuationProvider()
    today = date.today().isoformat()
    results = {}
    for code in codes:
        try:
            instrument = _instrument_for_code(code)
            payload = provider.fetch_valuation(code)
            batch_id = uuid.uuid4().hex
            quality = "valid" if payload.get("available") else "partial"
            repository.upsert_valuation(
                instrument.instrument_id, today, payload,
                provider=provider.name, batch_id=batch_id,
                quality_status=quality,
                quality_message=payload.get("note") if quality != "valid" else None)
            results[code] = {"status": quality, "batch_id": batch_id}
        except Exception as exc:  # noqa: BLE001
            logger.warning("Worker同步 %s 估值失败：%s", code, exc)
            results[code] = {"status": "failed", "error": str(exc)}
    return results
