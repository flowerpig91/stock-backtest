"""
长期财富规划：复利预测 / 财富里程碑 / 本金vs复利 / 熊市心理模拟。

全部现算不落库——预测会过时，存起来只会制造"过时的预测还摆在那里"的新问题。
输入取自已有事实表（portfolio_snapshots / investment_plan / strategy_config）。
"""
from __future__ import annotations

from fastapi import APIRouter, Query

router = APIRouter(tags=["wealth"])


@router.get("/wealth-planning")
def wealth_planning(years: int = Query(default=10, ge=1, le=50),
                    milestones: str | None = Query(
                        default=None,
                        description="自定义里程碑金额，逗号分隔，如 500000,1000000")) -> dict:
    from monitor.wealth_projection import build_wealth_plan

    parsed = None
    if milestones:
        parsed = [float(m) for m in milestones.split(",") if m.strip()]
    return build_wealth_plan(years=years, milestones=parsed)
