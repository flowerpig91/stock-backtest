"""投资纪律统计：定投执行率 + 行为评价。"""
from __future__ import annotations

from fastapi import APIRouter, Query

router = APIRouter(tags=["discipline"])


@router.get("/discipline")
def get_discipline(period: str = Query(default="ytd", pattern="^(ytd|3m|custom)$"),
                   code: str | None = None,
                   start: str | None = None, end: str | None = None) -> dict:
    """执行率分母只统计计划生效之后（investment_plan.start_date）的周次，
    SKIP 从分母扣除，UNKNOWN 单独展示不算失败——见 monitor/discipline.py。"""
    from monitor import discipline as disc
    return disc.compute_discipline(code=code, period=period, start=start, end=end)
