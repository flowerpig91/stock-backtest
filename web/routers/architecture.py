"""v1.2 domain APIs: ETF Catalog, Portfolio and onboarding."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from monitor import architecture_service as service
from monitor import snapshot_service
from monitor.database.orm_models import UserOrm
from web import deps
from web.schemas import InvestmentCapacityIn

router = APIRouter(tags=["architecture-v1.2"])


class PortfolioAllocationIn(BaseModel):
    target_type: str = Field(pattern="^(etf|benchmark|cash)$")
    target_key: str = Field(min_length=1, max_length=64)
    target_weight: float = Field(ge=0, le=1)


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
    result = service.get_etf(user.id, code)
    if result is None:
        raise HTTPException(404, "ETF 不存在")
    return result


@router.post("/user-watchlist/{code}")
def add_user_watchlist(
    code: str,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    result = service.add_user_watchlist(user.id, code)
    if result is None:
        raise HTTPException(404, "ETF Catalog 中不存在该标的")
    snapshot_service.invalidate_dashboard(user.id)
    return result


@router.delete("/user-watchlist/{code}")
def remove_user_watchlist(
    code: str,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    if not service.remove_user_watchlist(user.id, code):
        raise HTTPException(404, "该 ETF 尚未关注")
    snapshot_service.invalidate_dashboard(user.id)
    return {"removed": code, "note": "计划、交易和持仓均已保留"}


@router.get("/portfolio")
def get_portfolio(user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.portfolio_detail(user.id)


@router.put("/portfolio/allocation")
def set_portfolio_allocation(
    body: PortfolioAllocationIn,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    result = service.set_portfolio_allocation(
        user.id, body.target_type, body.target_key, body.target_weight)
    snapshot_service.invalidate_dashboard(user.id)
    return result


@router.get("/onboarding/steps")
def onboarding_steps(user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.onboarding_steps(user.id)


@router.get("/onboarding/status")
def onboarding_status(user: UserOrm = Depends(deps.current_user)) -> dict:
    result = service.onboarding_steps(user.id)
    states = {row["key"]: row["completed"] for row in result["steps"]}
    return {
        "has_watchlist": states["watchlist"], "has_plan": states["plan"],
        "has_cash_plan": states["cash"], "next_step": result["next_step"],
    }


@router.get("/cash-allocation")
def cash_allocation(user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.cash_allocation(user.id)


@router.put("/investment-capacity")
def set_investment_capacity(
    body: InvestmentCapacityIn,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    result = service.set_investment_capacity(
        user.id, body.monthly_amount, body.source)
    snapshot_service.invalidate_dashboard(user.id)
    return result


@router.get("/user/status")
def user_status(user: UserOrm = Depends(deps.current_user)) -> dict:
    return service.user_status(user.id)


@router.get("/opportunities")
def opportunities(
    limit: int = Query(default=100, ge=1, le=100),
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    result = snapshot_service.opportunities(user.id, limit)
    if result["as_of"] is None:
        # Build from stored facts only. This never fetches external market data.
        from web.routers.dashboard import _build_dashboard
        snapshot_service.attach_snapshot_chain(user.id, _build_dashboard())
        result = snapshot_service.opportunities(user.id, limit)
    return result


@router.get("/opportunities/history")
def opportunity_history(
    code: str = Query(min_length=1, max_length=32),
    start: str | None = None,
    end: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    return snapshot_service.opportunity_history(user.id, code, start, end, limit)


@router.get("/observations/{code}")
def observation_detail(
    code: str,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    result = snapshot_service.observation_detail(user.id, code)
    if result is None:
        raise HTTPException(404, "该 ETF 暂无已保存的市场观察")
    return result


@router.get("/opportunities/history/{code}/{snapshot_date}")
def opportunity_history_detail(
    code: str,
    snapshot_date: str,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    result = snapshot_service.opportunity_history(
        user.id, code, snapshot_date, snapshot_date, 1)
    if not result["items"]:
        raise HTTPException(404, "该日期没有已保存的机会判断")
    return result["items"][0]
