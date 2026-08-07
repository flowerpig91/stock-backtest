from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query

from monitor.database.orm_models import UserOrm
from monitor.market_data import repository
from monitor.market_data.domain import Adjustment
from monitor.market_data.sync_service import retry_job, submit_daily_bar_sync
from web import deps
from web.schemas import (
    MarketDataBackfillIn, MarketDataJobActionOut, MarketDataJobOut,
)

router = APIRouter(prefix="/market-data", tags=["market-data"])


def _admin(user: UserOrm) -> None:
    if user.role != "admin":
        raise HTTPException(403, "仅管理员可以执行市场数据回补或重试")


@router.get("/jobs", response_model=list[MarketDataJobOut])
def list_jobs(
    status: str | None = Query(default=None),
    data_type: str | None = Query(default=None),
    instrument_id: int | None = Query(default=None, gt=0),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[dict]:
    return repository.list_sync_jobs(
        status=status, instrument_id=instrument_id,
        data_type=data_type, limit=limit)


@router.get("/jobs/{job_id}", response_model=MarketDataJobOut)
def get_job(job_id: int) -> dict:
    job = repository.get_sync_job(job_id)
    if job is None:
        raise HTTPException(404, "市场数据同步任务不存在")
    return job


@router.post("/backfill", response_model=MarketDataJobActionOut)
def create_backfill(
    body: MarketDataBackfillIn,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    _admin(user)
    start, end = date.fromisoformat(body.start_date), date.fromisoformat(body.end_date)
    if start > end:
        raise HTTPException(400, "start_date不能晚于end_date")
    job = submit_daily_bar_sync(
        symbol=body.symbol, market=body.market, start_date=start, end_date=end,
        adjustment=Adjustment(body.adjustment), trigger_type="admin_backfill",
        priority=30, requested_by_user_id=user.id,
    )
    return {"job_id": job["id"], "status": job["status"]}


@router.post("/jobs/{job_id}/retry", response_model=MarketDataJobActionOut)
def retry_failed_job(
    job_id: int, user: UserOrm = Depends(deps.current_user),
) -> dict:
    _admin(user)
    try:
        job = retry_job(job_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"job_id": job["id"], "status": job["status"]}
