"""投资账户月度入金计划与历史资金参考。"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from monitor.database.orm_base import transactional

from monitor import funding_capacity, investment_budget
from web.schemas import InvestmentBudgetIn
from web import deps
from monitor.database.orm_models import UserOrm

router = APIRouter(tags=["investment-budget"])


@router.get("/investment-budgets")
def list_investment_budgets(
    limit: int = Query(default=24, ge=1, le=120),
    user: UserOrm = Depends(deps.current_user),
) -> list[dict]:
    return [
        investment_budget.budget_summary(row["period"])
        for row in investment_budget.list_budgets(limit=limit, user_id=user.id)
    ]


@router.get("/investment-budget")
def get_investment_budget(period: str | None = None,
                          user: UserOrm = Depends(deps.current_user)) -> dict:
    period = period or date.today().strftime("%Y-%m")
    try:
        budget = investment_budget.budget_summary(period, user_id=user.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "period": period,
        "budget": budget,
        "funding_capacity": funding_capacity.evaluate(),
    }


@router.put("/investment-budget")
@transactional
def set_investment_budget(body: InvestmentBudgetIn,
                          user: UserOrm = Depends(deps.current_user)) -> dict:
    try:
        investment_budget.set_budget(
            body.period, body.planned_amount, body.status, body.note,
            user_id=user.id)
        return get_investment_budget(body.period, user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
