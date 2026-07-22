"""QDII 溢价历史 + 异常程度（当前溢价放进"近一年均值"的语境里看）。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from monitor import database as db, premium_monitor

router = APIRouter(tags=["premium"])


@router.get("/premium-history")
def premium_history(code: str, days: int = Query(default=365, le=1825)) -> dict:
    """纳指/标普这类标的长期存在场内溢价，5% 可能是常态也可能是异常，
    只看单次快照判断不出来——所以一并返回均值和异常程度。"""
    rows = db.get_premium_history(code, days=days)
    current = rows[-1]["premium_pct"] if rows else None
    from monitor.strategy.premium_analysis import analyze_code
    analyses = {str(window): analyze_code(code, current, window)
                for window in (30, 90, 180, 365)}
    nav_rows = [row for row in rows if row.get("unit_nav") is not None]
    return {
        "code": code,
        "history": rows,
        "avg_pct": db.avg_premium(code, days=days),
        "anomaly": premium_monitor.premium_anomaly(code, current, days=days),
        "analysis": analyses["180"],
        "analysis_windows": analyses,
        "nav_history_count": len(nav_rows),
        "latest_unit_nav": nav_rows[-1]["unit_nav"] if nav_rows else None,
        "source_note": "溢价数据来源记录在每行的 source 字段，"
                       "异常时可先排查是否为数据源口径差异",
    }


@router.post("/premium-history/backfill")
def backfill_premium(code: str, days: int = Query(default=183, ge=30, le=365)) -> dict:
    """QDII 回补溢价和净值；普通 ETF 只回补单位净值。"""
    watch = db.get_watch_item(code)
    if not watch:
        raise HTTPException(404, "标的不在关注列表中")
    try:
        from monitor.premium_backfill import backfill_nav_history, backfill_premium_history
        return (backfill_premium_history(code, days) if watch.get("qdii")
                else backfill_nav_history(code, days))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"历史溢价获取失败：{exc}") from exc


@router.get("/overnight-reference")
def overnight_reference(date: str | None = None) -> list[dict]:
    return db.get_overnight_reference(date)
