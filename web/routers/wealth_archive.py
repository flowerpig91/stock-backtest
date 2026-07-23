"""长期投资档案：聚合已经发生的资产、投入、执行和现金事实。"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Query

router = APIRouter(tags=["wealth-archive"])


@router.get("/wealth-archive")
def wealth_archive(
    as_of: date | None = Query(default=None),
    history_months: int = Query(default=12, ge=1, le=120),
) -> dict:
    from monitor.wealth_archive import build_wealth_archive

    return build_wealth_archive(
        as_of=as_of,
        history_months=history_months,
    )
