"""信号历史（含确认状态）+ 每日位置报表 + 多周期指标。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from monitor.database.orm_base import transactional

from monitor import database as db
from web.schemas import SignalAckIn

router = APIRouter(tags=["signals"])


@router.get("/signals")
def list_signals(limit: int = Query(default=50, le=500)) -> list[dict]:
    return db.recent_signals(limit=limit)


@router.patch("/signals/{signal_id}/ack")
@transactional
def ack_signal(signal_id: int, body: SignalAckIn) -> dict:
    """标记已查看/已处理。复盘时能回答"这条提醒我到底有没有处理"，
    而不是只有系统单方面知道自己发过通知。"""
    db.ack_signal(signal_id, handled=body.handled)
    row = next((s for s in db.recent_signals(500) if s["id"] == signal_id), None)
    if row is None:
        raise HTTPException(404, f"信号 {signal_id} 不存在")
    return row


@router.get("/daily-report")
def daily_report(days: int = Query(default=30, le=365),
                 code: str | None = None) -> list[dict]:
    rows = db.get_daily_reports(days=days, code=code)
    # 保留原字段，并补充四个周期的“距高点”值供每日报告直接比较。
    metric_cache: dict[str, dict[tuple[str, str], float | None]] = {}
    for row in rows:
        item_code = row["code"]
        if item_code not in metric_cache:
            metrics = db.get_range_metrics(item_code, limit=2000)
            metric_cache[item_code] = {
                (m["date"], m["range_type"]): m.get("pct_from_high") for m in metrics
            }
        values = metric_cache[item_code]
        for range_type in ("60d", "120d", "250d", "52w"):
            row[f"pct_from_high_{range_type}"] = values.get((row["date"], range_type))
    return rows


@router.get("/range-metrics")
def range_metrics(code: str, range_type: str | None = None,
                  limit: int = Query(default=400, le=2000)) -> list[dict]:
    """多周期窗口指标。range_type 省略时返回该标的全部周期（60d/120d/250d/52w）。"""
    return db.get_range_metrics(code, range_type=range_type, limit=limit)


@router.get("/market-state")
def market_state(date: str | None = None) -> dict | None:
    return db.get_market_state(date)
