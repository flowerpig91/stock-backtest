"""Create and execute idempotent daily-bar synchronization jobs."""
from __future__ import annotations

import uuid
from datetime import date, timedelta

from monitor.infrastructure import get_distributed_lock, get_job_queue
from monitor.database.orm_base import session_scope
from monitor.market_data import repository
from monitor.market_data.domain import Adjustment, DailyBarRequest
from monitor.market_data.fetch_gateway import create_default_fetch_gateway

QUEUE_NAME = "market-data-sync"


def normalize_market(value: str | None) -> str:
    raw = (value or "CN").strip().upper()
    if raw in {"CN", "A股", "中国", "CHINA"}:
        return "CN"
    if raw in {"HK", "港股", "HONGKONG", "HONG KONG"}:
        return "HK"
    if raw in {"US", "美股", "USA"}:
        return "US"
    return raw


def _exchange_for(market: str, symbol: str) -> str:
    market = market.upper()
    if market == "CN":
        return "SH" if symbol.startswith(("5", "6")) else "SZ"
    if market == "HK":
        return "HKEX"
    return "US"


def ensure_legacy_instrument(symbol: str, market: str, *, name: str = "",
                             currency: str | None = None):
    """Bridge current code-based catalog to the new immutable instrument model."""
    market = normalize_market(market)
    exchange = _exchange_for(market, symbol)
    instrument = repository.ensure_instrument(
        market, exchange, symbol, name=name, currency=currency)
    if market.upper() == "CN":
        repository.set_provider_symbol(instrument.instrument_id, "akshare", symbol)
        prefix = "sh" if exchange == "SH" else "sz"
        repository.set_provider_symbol(
            instrument.instrument_id, "baostock", f"{prefix}.{symbol}")
    elif market.upper() == "HK":
        repository.set_provider_symbol(instrument.instrument_id, "yfinance", symbol)
    else:
        repository.set_provider_symbol(instrument.instrument_id, "yfinance", symbol)
    return instrument


def submit_code_daily_sync(code: str, *, trigger_type: str,
                           requested_by_user_id: int | None = None,
                           priority: int = 50, lookback_days: int | None = None,
                           end_date: date | None = None, enqueue: bool = True) -> dict:
    """Submit using the current catalog, shared by watch/plan/position triggers."""
    from monitor import config, database as db
    info = db.get_etf_info(code)
    watch = db.get_watch_item(code)
    market = normalize_market(
        info.market if info else "CN")
    end = end_date or date.today()
    days = lookback_days or config.MARKET_DATA_INITIAL_LOOKBACK_DAYS
    return submit_daily_bar_sync(
        symbol=code, market=market, start_date=end - timedelta(days=days),
        end_date=end, adjustment=Adjustment.FORWARD,
        trigger_type=trigger_type, priority=priority,
        name=info.name if info else (watch.get("name", "") if watch else ""),
        currency=info.currency if info else None,
        requested_by_user_id=requested_by_user_id, enqueue=enqueue,
    )


def submit_daily_bar_sync(*, symbol: str, market: str, start_date: date,
                          end_date: date, adjustment: Adjustment,
                          trigger_type: str = "scheduled", priority: int = 50,
                          name: str = "", currency: str | None = None,
                          requested_by_user_id: int | None = None,
                          enqueue: bool = True) -> dict:
    instrument = ensure_legacy_instrument(
        symbol, market, name=name, currency=currency)
    key = ":".join((
        str(instrument.instrument_id), "daily_bar", start_date.isoformat(),
        end_date.isoformat(), adjustment.value, "v1",
    ))
    job = repository.create_sync_job(
        instrument_id=instrument.instrument_id, data_type="daily_bar",
        adjustment=adjustment, start_date=start_date.isoformat(),
        end_date=end_date.isoformat(), trigger_type=trigger_type,
        priority=priority, idempotency_key=key,
        requested_by_user_id=requested_by_user_id,
    )
    if job["status"] in {"failed", "partial"}:
        job = repository.retry_sync_job(int(job["id"]))
    if enqueue and job["status"] == "pending":
        get_job_queue().enqueue(QUEUE_NAME, {"job_id": int(job["id"])})
    return job


def submit_initial_market_data(
    code: str, *, requested_by_user_id: int, qdii: bool,
    history_days: int = 365,
) -> dict[str, list[dict]]:
    """Submit one public, idempotent initialization bundle for a user relation."""
    from monitor.market_data.observation_worker import submit_observation_jobs

    end = date.today()
    jobs: dict[str, list[dict]] = {
        "daily_bar": [submit_code_daily_sync(
            code, trigger_type="user_added",
            requested_by_user_id=requested_by_user_id, priority=100,
            lookback_days=history_days)],
    }
    if qdii:
        jobs["daily_bar"].append(submit_daily_bar_sync(
            symbol=code, market="CN",
            start_date=end - timedelta(days=history_days), end_date=end,
            adjustment=Adjustment.NONE, trigger_type="user_added", priority=90,
            requested_by_user_id=requested_by_user_id))
    observations = submit_observation_jobs(
        [code], include_persistent=True, enqueue=True,
        trigger_type="user_added", requested_by_user_id=requested_by_user_id,
        history_days=history_days, include_premium=qdii)
    jobs.update(observations)
    return jobs


def run_daily_bar_job(job_id: int, gateway=None) -> dict:
    lock_service = get_distributed_lock()
    with lock_service.acquire(f"market-data-job:{job_id}", ttl_seconds=600) as acquired:
        if not acquired:
            return {"job_id": job_id, "status": "already_running"}
        job = repository.get_sync_job(job_id)
        if job is None:
            raise KeyError(f"同步任务不存在：{job_id}")
        if job["status"] == "succeeded":
            return {"job_id": job_id, "status": "succeeded", "written": 0}
        if job["status"] != "pending":
            return {"job_id": job_id, "status": job["status"], "written": 0,
                    "error": job.get("error_message")}
        if job["data_type"] != "daily_bar":
            raise ValueError(f"Worker暂不支持数据类型：{job['data_type']}")
        repository.mark_job_running(job_id)
        try:
            result = _execute_daily_bar_job(job, gateway or create_default_fetch_gateway())
            return {"job_id": job_id, "status": "succeeded", **result}
        except Exception as exc:  # noqa: BLE001
            from monitor import config
            # 持久化失败可能已在“批次失败 + 任务退避”事务中记录，
            # 只为仍处于 running 的外部请求失败补记一次。
            current = repository.get_sync_job(job_id)
            if current is not None and current["status"] == "running":
                repository.fail_or_retry_job(
                    job_id, error_code=exc.__class__.__name__,
                    error_message=str(exc),
                    max_attempts=config.MARKET_DATA_MAX_ATTEMPTS,
                    base_delay_seconds=config.MARKET_DATA_RETRY_BASE_SECONDS)
            raise


def _execute_daily_bar_job(job: dict, gateway) -> dict:
    instrument = repository.get_instrument(int(job["instrument_id"]))
    if instrument is None:
        raise KeyError(f"标的不存在：{job['instrument_id']}")
    adjustment = Adjustment(job["adjustment"])
    requested_start = date.fromisoformat(job["start_date"])
    end = date.fromisoformat(job["end_date"])
    latest = repository.latest_trade_date(instrument.instrument_id, adjustment)
    start = max(requested_start, date.fromisoformat(latest) + timedelta(days=1)) \
        if latest else requested_start
    if start > end:
        with session_scope():
            from monitor.market_data.derived_metrics import persist_range_metrics
            persist_range_metrics(instrument, as_of=end.isoformat())
            repository.finish_job(int(job["id"]), "succeeded")
        return {"written": 0, "start_date": start.isoformat(),
                "end_date": end.isoformat(), "provider": None}

    request = DailyBarRequest(
        instrument=instrument, provider_symbol=instrument.symbol,
        start_date=start, end_date=end, adjustment=adjustment)
    result = gateway.fetch_daily_bars(request)
    batch_id = uuid.uuid4().hex
    provider_symbol = repository.get_provider_symbol(
        instrument.instrument_id, result.provider) or instrument.symbol
    repository.start_fetch_batch(
        batch_id=batch_id, job_id=int(job["id"]),
        instrument_id=instrument.instrument_id, data_type="daily_bar",
        provider=result.provider, provider_symbol=provider_symbol,
        requested_start=start.isoformat(), requested_end=end.isoformat())
    try:
        # 外部请求已经结束；事实、批次完成和任务完成在同一MySQL事务提交。
        with session_scope():
            written = repository.upsert_daily_bars(result.bars, batch_id)
            from monitor.market_data.derived_metrics import persist_range_metrics
            metric_count = persist_range_metrics(instrument, as_of=end.isoformat())
            repository.finish_fetch_batch(
                batch_id, "succeeded", received_count=len(result.bars),
                accepted_count=written)
            repository.finish_job(int(job["id"]), "succeeded")
    except Exception as exc:  # noqa: BLE001
        from monitor import config
        with session_scope():
            repository.finish_fetch_batch(
                batch_id, "failed", received_count=len(result.bars),
                error_message=str(exc))
            repository.fail_or_retry_job(
                int(job["id"]), error_code=exc.__class__.__name__,
                error_message=str(exc), max_attempts=config.MARKET_DATA_MAX_ATTEMPTS,
                base_delay_seconds=config.MARKET_DATA_RETRY_BASE_SECONDS)
        raise
    return {
        "written": written, "start_date": start.isoformat(),
        "end_date": end.isoformat(), "provider": result.provider,
        "batch_id": batch_id, "warnings": result.warnings,
        "metric_count": metric_count,
    }


def run_one_queued_job(timeout_seconds: int = 0) -> dict | None:
    payload = get_job_queue().dequeue(QUEUE_NAME, timeout_seconds)
    if payload is None:
        return None
    return run_daily_bar_job(int(payload["job_id"]))


def run_pending_jobs(limit: int | None = None) -> list[dict]:
    """MySQL is the reliable queue; Redis notification loss cannot lose jobs."""
    from monitor import config
    from monitor.market_data.observation_worker import (
        execute_observation_job, execute_quote_jobs,
    )
    repository.recover_stale_running_jobs(
        timeout_seconds=config.MARKET_DATA_RUNNING_TIMEOUT_SECONDS)
    pending = repository.list_pending_sync_jobs(
        limit=limit or config.MARKET_DATA_WORKER_BATCH_SIZE)
    results: list[dict] = []
    quote_jobs = []
    other_jobs = []
    for job in pending:
        if job["data_type"] == "realtime_quote":
            instrument = repository.get_instrument(int(job["instrument_id"]))
            if instrument:
                job["symbol"] = instrument.symbol
                quote_jobs.append(job)
            else:
                other_jobs.append(job)
        else:
            other_jobs.append(job)
    if quote_jobs:
        quote_result = execute_quote_jobs(quote_jobs)
        results.extend(quote_result.get("jobs", []))
    for job in other_jobs:
        try:
            if job["data_type"] == "daily_bar":
                results.append(run_daily_bar_job(int(job["id"])))
            elif job["data_type"] in {"unit_nav", "valuation", "premium_history"}:
                results.append(execute_observation_job(job))
            else:
                raise ValueError(f"Worker不支持数据类型：{job['data_type']}")
        except Exception as exc:  # noqa: BLE001
            results.append({"job_id": int(job["id"]), "status": "failed",
                            "error": str(exc)})
    if any(result.get("status") == "succeeded" for result in results):
        # 公共行情事实变化后，所有用户的观察/首页决策快照都需要在下次读取时重建。
        from monitor import snapshot_service
        snapshot_service.invalidate_all_dashboards()
    return results


def retry_job(job_id: int) -> dict:
    job = repository.retry_sync_job(job_id)
    get_job_queue().enqueue(QUEUE_NAME, {"job_id": job_id})
    return job
