"""v1.2 domain APIs: ETF Catalog, Portfolio and onboarding."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from monitor.database.orm_base import transactional
from pydantic import BaseModel, Field

from monitor import architecture_service as service
from monitor.database.orm_models import UserOrm
from web import deps
from monitor.services.errors import NotFoundError, ValidationError

router = APIRouter(tags=["architecture-v1.2"])


class PortfolioAllocationIn(BaseModel):
    asset_type: str = Field(pattern="^(etf|cash)$")
    asset_key: str = Field(min_length=1, max_length=64)
    target_weight: float = Field(ge=0, le=1)
    min_weight: float | None = Field(default=None, ge=0, le=1)
    max_weight: float | None = Field(default=None, ge=0, le=1)


class PortfolioAllocationsReplaceIn(BaseModel):
    allocations: list[PortfolioAllocationIn] = Field(min_length=1)


@router.get("/etfs/search")
def search_etfs(
    q: str = Query(default="", max_length=128),
    category: str | None = Query(default=None, pattern="^(china|overseas|industry|commodity)$"),
    limit: int = Query(default=20, ge=1, le=100),
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    return {"items": service.search_etfs(user.id, q, limit, category), "next_cursor": None}


@router.get("/etfs/popular")
def popular_etfs(
    category: str | None = Query(default=None, pattern="^(china|overseas|industry|commodity)$"),
    limit: int = Query(default=10, ge=1, le=50),
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    return {"items": service.search_etfs(user.id, "", limit, category)}


@router.get("/etfs/{code}")
def etf_detail(code: str, user: UserOrm = Depends(deps.current_user)) -> dict:
    """查询 ETF 基础资料；优先公共本地目录，未命中时由 BaoStock 等数据源补录。"""
    result = service.get_etf(user.id, code)
    if result is None:
        raise HTTPException(404, "ETF 不存在")
    return result


@router.get("/user-watchlist")
def list_user_watchlist(user: UserOrm = Depends(deps.current_user)) -> list[dict]:
    from monitor.services.watchlist_service import list_watchlist
    return list_watchlist(user.id)


@router.post("/user-watchlist/{instrument_id}")
def add_user_watchlist(
    instrument_id: int,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    result = service.add_user_watchlist(user.id, instrument_id)
    if result is None:
        raise HTTPException(404, "ETF Catalog 中不存在该标的")
    return result


@router.delete("/user-watchlist/{instrument_id}")
def remove_user_watchlist(
    instrument_id: int,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    if not service.remove_user_watchlist(user.id, instrument_id):
        raise HTTPException(404, "该 ETF 尚未关注")
    return {"removed_instrument_id": instrument_id,
            "note": "计划、交易和持仓均已保留"}


@router.post("/user-watchlist/{instrument_id}/sync")
def sync_user_watchlist(
    instrument_id: int,
    days: int = Query(default=365, ge=30, le=365),
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    from monitor.instrument_service import code_for_instrument_id
    from monitor.services.watchlist_service import initialize_watchlist_data
    code = code_for_instrument_id(instrument_id)
    if code is None:
        raise HTTPException(404, "ETF 不存在")
    try:
        return initialize_watchlist_data(user.id, code, days)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/portfolio")
def get_portfolio(user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.portfolio_detail(user.id)


@router.put("/portfolio/allocations")
@transactional
def replace_portfolio_allocations(
    body: PortfolioAllocationsReplaceIn,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    try:
        return service.replace_portfolio_allocations(
            user.id, [item.model_dump() for item in body.allocations])
    except ValidationError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/onboarding/steps")
def onboarding_steps(user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.onboarding_steps(user.id)


@router.get("/onboarding/status")
def onboarding_status(user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.onboarding_status(user.id)


@router.get("/cash-allocation")
def cash_allocation(user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.cash_allocation(user.id)


@router.get("/user/status")
def user_status(user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.user_status(user.id)


@router.get("/opportunities")
def opportunities(
    limit: int = Query(default=100, ge=1, le=100),
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    return service.opportunities(user.id, limit)


@router.get("/opportunities/history")
def opportunity_history(
    code: str = Query(min_length=1, max_length=32),
    start: str | None = None,
    end: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    return service.opportunity_history(user.id, code, start, end, limit)


@router.get("/observations/{code}")
def observation_detail(
    code: str,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    try:
        return service.observation_detail(user.id, code)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/opportunities/history/{code}/{snapshot_date}")
def opportunity_history_detail(
    code: str,
    snapshot_date: str,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    try:
        return service.opportunity_history_detail(user.id, code, snapshot_date)
    except NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
