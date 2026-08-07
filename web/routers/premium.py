"""QDII 溢价历史 + 异常程度（当前溢价放进"近一年均值"的语境里看）。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from monitor.database.orm_base import transactional

from monitor import database as db, premium_monitor

router = APIRouter(tags=["premium"])


def _with_nav_reference(rows: list[dict]) -> list[dict]:
    """Add a chart-ready NAV reference without changing stored facts.

    Official unit NAV is preferred.  QDII official NAV is often published with
    a delay, so a realtime scan may only have IOPV for the current trading day.
    In that case expose IOPV explicitly as a realtime reference instead of
    leaving the chart's NAV line stale.
    """
    result: list[dict] = []
    for raw in rows:
        row = dict(raw)
        unit_nav = row.get("unit_nav")
        iopv = row.get("iopv")
        if unit_nav is not None:
            row["nav_reference"] = unit_nav
            row["nav_reference_type"] = "official_unit_nav"
            row["nav_reference_label"] = "单位净值"
        elif iopv is not None:
            row["nav_reference"] = iopv
            row["nav_reference_type"] = "realtime_iopv"
            row["nav_reference_label"] = "实时IOPV参考净值"
        else:
            row["nav_reference"] = None
            row["nav_reference_type"] = None
            row["nav_reference_label"] = None
        result.append(row)
    return result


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
    history = _with_nav_reference(rows)
    reference_rows = [row for row in history if row["nav_reference"] is not None]
    return {
        "code": code,
        "history": history,
        "avg_pct": db.avg_premium(code, days=days),
        "anomaly": premium_monitor.premium_anomaly(code, current, days=days),
        "analysis": analyses["180"],
        "analysis_windows": analyses,
        "nav_history_count": len(nav_rows),
        "latest_unit_nav": nav_rows[-1]["unit_nav"] if nav_rows else None,
        "latest_nav_reference": (
            reference_rows[-1]["nav_reference"] if reference_rows else None
        ),
        "latest_nav_reference_type": (
            reference_rows[-1]["nav_reference_type"] if reference_rows else None
        ),
        "source_note": "溢价数据来源记录在每行的 source 字段，"
                       "官方单位净值未公布时，当日图表使用实时IOPV作为参考净值；"
                       "异常时可先排查是否为数据源口径差异",
    }


@router.post("/premium-history/backfill")
@transactional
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
