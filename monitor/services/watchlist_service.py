from __future__ import annotations

from dataclasses import asdict
from datetime import date

from monitor import database as db, snapshot_service
from monitor.services.errors import NotFoundError
from monitor.database.orm_base import transactional
from monitor.instrument_service import instrument_id_for_code
from monitor import watchlist_repository


def list_watchlist(user_id: int) -> list[dict]:
    return [_enrich(item) for item in db.get_watchlist(user_id)]


def initialize_watchlist_data(user_id: int, code: str, days: int) -> dict:
    if code not in db.watchlist_codes(user_id):
        raise NotFoundError(f"{code} 不在关注列表中")
    item = db.get_watch_item(code, user_id)
    from monitor.market_data.sync_service import submit_initial_market_data
    groups = submit_initial_market_data(
        code, requested_by_user_id=user_id, qdii=bool(item.get("qdii")),
        history_days=days)
    jobs = [job for group in groups.values() for job in group]
    ready = bool(jobs) and all(job["status"] == "succeeded" for job in jobs)
    return {
        "code": code,
        "status": "completed" if ready else "pending",
        "reused_public_data": ready,
        "jobs": [{"job_id": job["id"], "data_type": job["data_type"],
                  "status": job["status"]} for job in jobs],
        "note": ("公共数据已存在，已直接复用" if ready else
                 "缺失的公共数据已提交统一 Worker 异步处理"),
    }


@transactional
def remove_watchlist(user_id: int, code: str) -> dict:
    """只软删除关注关系，不查询或修改计划、持仓和交易。"""
    instrument_id = instrument_id_for_code(code, create=False)
    if instrument_id is None or not watchlist_repository.mark_removed(
            user_id, instrument_id):
        raise NotFoundError(f"{code} 不在当前用户的关注列表中")
    snapshot_service.invalidate_dashboard(user_id)
    return {
        "removed": code,
        "note": "已取消关注；定投计划、交易、持仓和公共行情均已保留",
    }


def list_etf_info() -> list[dict]:
    return [asdict(item) for item in db.all_etf_info()]


def _enrich(item: dict) -> dict:
    from monitor.strategy.action import classify_drawdown_status, classify_position_zone

    code = item["code"]
    today = date.today().isoformat()
    info = db.get_etf_info(code)
    position = db.get_position(item.get("user_id"), code)
    plan = db.get_investment_plan(code, item.get("user_id"))
    reports = db.get_daily_reports(days=365, code=code)
    report = reports[0] if reports else None
    from monitor.market_data import market_data_query
    price = market_data_query.get_price_on_or_before(code, today)
    daily_fact = market_data_query.get_daily_close_on_or_before(code, today)
    ranges = db.get_range_metrics(code, range_type="52w", limit=1)
    metric = ranges[0] if ranges else None
    ranges_60d = db.get_range_metrics(code, range_type="60d", limit=1)
    metric_60d = ranges_60d[0] if ranges_60d else None
    # Compatibility for jobs completed before derived-metric rebuilding was added.
    if metric is None or metric_60d is None:
        from monitor.market_data import repository
        from monitor.market_data.derived_metrics import calculate_range_metrics
        from monitor.market_data.sync_service import _exchange_for, normalize_market
        # region 描述跟踪资产地域；本系统标的均为沪深上市 ETF，不能拿它路由交易所。
        market = normalize_market(info.market if info else "CN")
        instrument = repository.find_instrument(
            market, _exchange_for(market, code), code)
        calculated = {
            row["range_type"]: row for row in (
                calculate_range_metrics(instrument, as_of=today)
                if instrument else [])
        }
        metric = metric or calculated.get("52w")
        metric_60d = metric_60d or calculated.get("60d")
    pct_from_high = metric.get("pct_from_high") if metric else None
    report_zone = report.get("position_zone") if report else None
    position_zone = (
        report_zone if report_zone not in {None, "unknown"} else
        classify_position_zone(metric.get("position_pct") if metric else None)
    )
    premiums = db.get_premium_history(code, days=365) if item.get("qdii") else []
    premium = premiums[-1] if premiums else None

    return {
        **item,
        "market": info.market if info else "",
        "type": info.type if info else "",
        "index_name": info.index_name if info else "",
        "currency": info.currency if info else "CNY",
        "latest_price": price,
        "price_date": (report["date"] if report else
                       (daily_fact["trade_date"] if daily_fact else None)),
        "position_zone": position_zone if position_zone != "unknown" else None,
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
