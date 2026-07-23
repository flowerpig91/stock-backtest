"""复盘中心：月度投资总结。"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Query

router = APIRouter(tags=["review"])


@router.get("/monthly-review")
@router.get("/review/monthly")
def monthly_review(year: int | None = None,
                   month: int | None = Query(default=None, ge=1, le=12)) -> dict:
    """返回指定月份的复盘；不传参数时默认当前月。"""
    from monitor.monthly_review import build_monthly_review

    if year is None or month is None:
        today = date.today()
        year, month = today.year, today.month
    return build_monthly_review(year, month)
