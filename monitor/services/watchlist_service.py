from __future__ import annotations

from dataclasses import asdict
from datetime import date

from monitor import database as db, snapshot_service
from monitor.services.errors import NotFoundError
from monitor.database.orm_base import transactional


def list_watchlist() -> list[dict]:
    return [_enrich(item) for item in db.get_watchlist()]


@transactional
def add_watchlist(user_id: int, data: dict) -> dict:
    db.upsert_watchlist_item(
        data["code"], data["name"], data["region"], data["qdii"])
    db.upsert_etf_info(
        data["code"], data["name"], data["market"], data["type"],
        data["index_name"], data["currency"], data["qdii"])
    snapshot_service.invalidate_dashboard(user_id)
    result = _enrich(db.get_watch_item(data["code"]))
    try:
        from monitor.market_data.sync_service import submit_code_daily_sync
        job = submit_code_daily_sync(
            data["code"], trigger_type="user_added", priority=100,
            requested_by_user_id=user_id)
        result["market_data_sync"] = {
            "job_id": job["id"], "status": job["status"]}
    except Exception as exc:  # relationship creation must not fail with scheduling
        result["market_data_sync"] = {"status": "schedule_failed", "error": str(exc)}
    return result


def initialize_watchlist_data(code: str, days: int) -> dict:
    if code not in db.watchlist_codes():
        raise NotFoundError(f"{code} 不在关注列表中")
    item = db.get_watch_item(code)
    steps: dict[str, dict] = {}

    try:
        from monitor.premium_backfill import backfill_nav_history, backfill_premium_history
        steps["history"] = (
            backfill_premium_history(code, days)
            if item.get("qdii") else backfill_nav_history(code, days)
        )
    except Exception as exc:  # return partial initialization details
        steps["history"] = {"ok": False, "error": str(exc)}

    try:
        from monitor.scan import run_scan
        from monitor.market_data.observation_worker import prepare_market_data_for_scan
        prepared = prepare_market_data_for_scan([code])
        result = run_scan(
            codes=[code], record=True, notify=False,
            snapshots=prepared["quotes"]["data"])
        scan_item = next(
            (row for row in result.get("items", []) if row.get("code") == code), None)
        steps["market_scan"] = {
            "ok": scan_item is not None,
            "as_of": result.get("as_of"),
            "item": scan_item,
        }
    except Exception as exc:
        steps["market_scan"] = {"ok": False, "error": str(exc)}

    history_ok = "error" not in steps["history"]
    scan_ok = bool(steps["market_scan"].get("ok"))
    return {
        "code": code,
        "status": "completed" if history_ok and scan_ok else "partial",
        "steps": steps,
        "note": "市场数据已初始化；定投计划和目标仓位仍需用户自行配置。",
    }


@transactional
def remove_watchlist(user_id: int, code: str) -> dict:
    if code not in db.watchlist_codes():
        raise NotFoundError(f"{code} 不在关注列表中")
    db.remove_watchlist_item(code)
    snapshot_service.invalidate_dashboard(user_id)
    return {"removed": code, "note": "历史数据已保留，仅停止日常监控"}


def list_etf_info() -> list[dict]:
    return [asdict(item) for item in db.all_etf_info()]


def _enrich(item: dict) -> dict:
    from monitor.strategy.action import classify_drawdown_status

    code = item["code"]
    today = date.today().isoformat()
    info = db.get_etf_info(code)
    position = db.get_position(code)
    plan = db.get_investment_plan(code)
    reports = db.get_daily_reports(days=365, code=code)
    report = reports[0] if reports else None
    from monitor.market_data import market_data_query
    price = market_data_query.get_price_on_or_before(code, today)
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
