"""关注列表 / ETF 元信息：改关注标的不用改代码、不用重启进程。"""
from __future__ import annotations

from datetime import date as _date

from fastapi import APIRouter, Depends, HTTPException, Query

from monitor import database as db
from web.schemas import WatchlistIn
from monitor import snapshot_service
from monitor.database.orm_models import UserOrm
from web import deps

router = APIRouter(tags=["watchlist"])


@router.get("/watchlist")
def list_watchlist() -> list[dict]:
    return [_enrich(item) for item in db.get_watchlist()]


@router.post("/watchlist")
def add_watchlist(body: WatchlistIn, user: UserOrm = Depends(deps.current_user)) -> dict:
    db.upsert_watchlist_item(body.code, body.name, body.region, body.qdii)
    db.upsert_etf_info(body.code, body.name, body.market, body.type,
                       body.index_name, body.currency, body.qdii)
    snapshot_service.invalidate_dashboard(user.id)
    return _enrich(db.get_watch_item(body.code))


@router.post("/watchlist/{code}/initialize")
def initialize_watchlist_data(
    code: str, days: int = Query(default=365, ge=30, le=365)
) -> dict:
    """Initialize history and today's market facts for one newly watched ETF.

    This deliberately does not create an investment plan or target allocation:
    those are user decisions, not market-data initialization.
    """
    if code not in db.watchlist_codes():
        raise HTTPException(404, f"{code} 不在关注列表中")
    item = db.get_watch_item(code)
    steps: dict[str, dict] = {}

    try:
        from monitor.premium_backfill import (
            backfill_nav_history, backfill_premium_history,
        )
        steps["history"] = (
            backfill_premium_history(code, days)
            if item.get("qdii") else backfill_nav_history(code, days)
        )
    except Exception as exc:  # noqa: BLE001 - return partial initialization details
        steps["history"] = {"ok": False, "error": str(exc)}

    try:
        from monitor.scan import run_scan
        result = run_scan(codes=[code], record=True, notify=False)
        scan_item = next(
            (row for row in result.get("items", []) if row.get("code") == code), None
        )
        steps["market_scan"] = {
            "ok": scan_item is not None,
            "as_of": result.get("as_of"),
            "item": scan_item,
        }
    except Exception as exc:  # noqa: BLE001
        steps["market_scan"] = {"ok": False, "error": str(exc)}

    history_ok = "error" not in steps["history"]
    scan_ok = bool(steps["market_scan"].get("ok"))
    return {
        "code": code,
        "status": "completed" if history_ok and scan_ok else "partial",
        "steps": steps,
        "note": "市场数据已初始化；定投计划和目标仓位仍需用户自行配置。",
    }


@router.delete("/watchlist/{code}")
def remove_watchlist(code: str, user: UserOrm = Depends(deps.current_user)) -> dict:
    """只从关注列表移除，**不删除**该标的的历史数据（持仓/交易/信号都保留）——
    取关是"以后不再监控"，不是"这段投资历史没发生过"。"""
    if code not in db.watchlist_codes():
        raise HTTPException(404, f"{code} 不在关注列表中")
    db.remove_watchlist_item(code)
    snapshot_service.invalidate_dashboard(user.id)
    return {"removed": code, "note": "历史数据已保留，仅停止日常监控"}


@router.get("/etf-info")
def list_etf_info() -> list[dict]:
    from dataclasses import asdict
    return [asdict(e) for e in db.all_etf_info()]


def _enrich(item: dict) -> dict:
    """把“配置了什么”扩充为“这个标的现在怎么样”，供监控管理页直接展示。"""
    from monitor.strategy.action import classify_drawdown_status

    code = item["code"]
    today = _date.today().strftime("%Y-%m-%d")
    info = db.get_etf_info(code)
    position = db.get_position(code)
    plan = db.get_investment_plan(code)
    reports = db.get_daily_reports(days=365, code=code)
    report = reports[0] if reports else None
    price = db.get_price_on_or_before(code, today)
    ranges = db.get_range_metrics(code, range_type="52w", limit=1)
    metric = ranges[0] if ranges else None
    ranges_60d = db.get_range_metrics(code, range_type="60d", limit=1)
    metric_60d = ranges_60d[0] if ranges_60d else None
    pct_from_high = metric.get("pct_from_high") if metric else None
    premiums = db.get_premium_history(code, days=365) if item.get("qdii") else []
    premium = premiums[-1] if premiums else None

    return {
        **item,
        "market": info.market if info else "",
        "type": info.type if info else "",
        "index_name": info.index_name if info else "",
        "currency": info.currency if info else "CNY",
        "latest_price": price,
        "price_date": report["date"] if report else None,
        "position_zone": report.get("position_zone") if report else None,
        "position_52w_pct": metric.get("position_pct") if metric else None,
        "pct_from_high": pct_from_high,
        "drawdown_52w_status": classify_drawdown_status(pct_from_high),
        "position_60d_pct": metric_60d.get("position_pct") if metric_60d else None,
        "pct_from_60d_high": metric_60d.get("pct_from_high") if metric_60d else None,
        "position": {
            "shares": position.shares,
            "market_value": round(position.shares * (price or position.avg_cost), 2),
        } if position and position.shares > 0 else None,
        "plan": plan,
        "premium": {
            "premium_pct": premium.get("premium_pct"),
            "level": premium.get("level"),
            "date": premium.get("date"),
        } if premium else None,
        "latest_signal": db.get_latest_signal(code),
    }
