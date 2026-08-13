"""
持仓管理：持仓列表 / 记一笔（模式A）/ 快速同步（模式B）/ 出入金 / 流水查看。

**没有直接写 account_funds 的接口**——现金变动只能是"记一笔交易的副产物"或
"显式出入金"，从入口上杜绝"买入一次、现金减两次"的重复记账。
"""
from __future__ import annotations

from datetime import date as _date


from monitor import database as db
from monitor.portfolio import position_service as ps
from web.schemas import CashIn, PositionSyncIn, TradeIn, TradePlanLinkIn
from monitor.services.errors import ValidationError
from monitor.database.orm_base import transactional
from monitor import snapshot_service


def _current_assets(user_id: int) -> dict:
    from monitor.portfolio import asset_calculator as ac

    today = _date.today().strftime("%Y-%m-%d")
    positions = db.get_positions(user_id, nonzero=True)
    prices = {p.code: db.get_price_on_or_before(p.code, today) or p.avg_cost
              for p in positions}
    return ac.calculate(user_id, prices)


def list_positions(user_id: int) -> dict:
    result = _current_assets(user_id)
    # iOS 早期模型读取短字段名；保留完整字段并提供稳定兼容别名。
    result["profit_loss"] = result["total_profit_loss"]
    result["profit_rate"] = result["total_profit_rate"]
    return result


def get_asset_analytics(user_id: int, months: int = 12) -> dict:
    """资产页统一事实接口：地域、投资表现和现金比例趋势。"""
    assets = _current_assets(user_id)
    catalog = {item.code: item for item in db.all_etf_info()}
    region_values: dict[str, float] = {"china": 0.0, "overseas": 0.0}
    for position in assets["positions"]:
        item = catalog.get(position["code"])
        key = _asset_region(item)
        region_values[key] = region_values.get(key, 0.0) + float(
            position.get("market_value") or 0)
    total = float(assets.get("total_asset") or 0)
    invested_total = sum(region_values.values())
    labels = {
        "china": "中国资产", "overseas": "海外资产",
    }
    region_distribution = [
        {"key": key, "label": labels[key], "amount": round(amount, 2),
         "ratio": round(amount / invested_total, 4) if invested_total > 0 else 0.0}
        for key, amount in region_values.items()
    ]

    trades = db.get_trades(user_id)
    cumulative_buy = round(sum(
        float(row.net_amount or 0) for row in trades if row.action == "buy"), 2)
    cumulative_sell = round(sum(
        float(row.net_amount or 0) for row in trades if row.action == "sell"), 2)
    dividends = round(sum(
        float(row.get("amount") or 0) for row in db.get_account_funds(user_id)
        if row.get("change_type") == "dividend"), 2)
    current_value = float(assets.get("stock_value") or 0)
    total_profit = round(float(assets.get("total_profit") or 0), 2)
    realized_profit = round(float(assets.get("realized_profit") or 0), 2)
    unrealized_profit = round(float(assets.get("unrealized_profit") or 0), 2)
    performance = {
        "cumulative_invested": cumulative_buy,
        "cumulative_sold": cumulative_sell,
        "dividend_income": dividends,
        "current_investment_asset": round(current_value, 2),
        "cumulative_profit": total_profit,
        "total_profit": total_profit,
        "realized_profit": realized_profit,
        "return_rate": round(total_profit / cumulative_buy, 4)
        if cumulative_buy > 0 else None,
        "unrealized_profit": unrealized_profit,
        "unrealized_return_rate": assets.get("total_profit_rate", 0),
        # 当前持仓表现可由持仓成本与行情直接验证；历史持仓校准可能没有
        # 对应卖出流水，因此累计买入额不能直接充当当前持仓成本。
        "current_position_cost": round(float(assets.get("total_cost") or 0), 2),
        "current_position_profit": round(
            float(assets.get("total_profit_loss") or 0), 2),
        "current_position_return_rate": round(
            float(assets.get("total_profit_rate") or 0), 4),
        "profit_data_complete": bool(assets.get("profit_data_complete", True)),
    }

    snapshots = sorted(
        db.get_snapshots(user_id, limit=max(90, months * 35)),
        key=lambda row: row.date)
    latest_by_month = {}
    for row in snapshots:
        latest_by_month[row.date[:7]] = row
    periods = sorted(latest_by_month)[-months:]
    cash_ratio_trend = [{
        "date": latest_by_month[period].date,
        "period": period,
        "cash": round(float(latest_by_month[period].cash or 0), 2),
        "total_asset": round(float(latest_by_month[period].total_asset or 0), 2),
        "cash_ratio": round(
            float(latest_by_month[period].cash or 0)
            / float(latest_by_month[period].total_asset or 1), 4),
    } for period in periods]
    current_period = _date.today().strftime("%Y-%m")
    current_point = {
        "date": _date.today().isoformat(),
        "period": current_period,
        "cash": round(float(assets.get("cash") or 0), 2),
        "total_asset": round(total, 2),
        "cash_ratio": round(float(assets.get("cash") or 0) / total, 4)
        if total > 0 else 0.0,
    }
    cash_ratio_trend = [
        row for row in cash_ratio_trend if row["period"] != current_period]
    cash_ratio_trend.append(current_point)
    cash_ratio_trend = cash_ratio_trend[-months:]
    return {
        "as_of": _date.today().isoformat(),
        "region_distribution": region_distribution,
        "performance": performance,
        "cash_ratio_trend": cash_ratio_trend,
        "data_status": "ready",
    }


def _asset_region(item) -> str:
    """当前系统仅支持境内可买 ETF：境内资产与 QDII 海外资产二选一。"""
    region = str(getattr(item, "region", None) or "").strip().lower()
    if region in {"overseas", "global", "us", "usa", "美国资产", "海外资产"}:
        return "overseas"
    if region in {"cn", "china", "中国资产"}:
        return "china"
    market = str(getattr(item, "market", None) or "").strip().lower()
    if bool(getattr(item, "is_qdii", 0)) or market in {
        "qdii", "overseas", "global", "us", "usa", "hk",
    }:
        return "overseas"
    return "china"


def list_cash_flows(
    user_id: int, start: str | None = None,
    end: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> dict:
    labels = {
        "deposit": "入金", "withdraw": "出金", "income": "收入",
        "transfer_in": "账户转入", "buy": "买入 ETF", "sell": "卖出 ETF",
        "dividend": "分红", "manual_adjust": "余额调整",
    }
    records = db.get_account_funds(user_id, start, end)
    records.sort(key=lambda row: (row.get("date", ""), row.get("id") or 0), reverse=True)
    page = records[offset:offset + limit]
    items = [{
        **row,
        "title": labels.get(str(row.get("change_type")), row.get("note") or "资金变化"),
        "direction": "in" if float(row.get("amount") or 0) >= 0 else "out",
    } for row in page]
    has_more = offset + len(items) < len(records)
    return {
        "balance": db.get_cash(user_id), "items": items, "total": len(records),
        "limit": limit, "offset": offset, "has_more": has_more,
        "next_offset": offset + len(items) if has_more else None,
    }


@transactional
def create_trade(body: TradeIn, user_id: int) -> dict:
    """记一笔买/卖（模式A）。内部同时写 trade_logs + account_funds 并重算持仓。"""
    try:
        result = ps.record_trade(user_id, body.code, body.action, body.shares, body.price,
                                 fee=body.fee, date=body.date, note=body.note,
                                 plan_execution_id=body.plan_execution_id,
                                 execution_type=body.execution_type,
                                 source=body.source,
                                 source_reference=body.source_reference)
        snapshot_service.invalidate_dashboard(user_id)
        if body.action == "buy":
            try:
                from monitor.market_data.sync_service import submit_code_daily_sync
                job = submit_code_daily_sync(
                    body.code, trigger_type="user_added", priority=100,
                    requested_by_user_id=user_id)
                result["market_data_sync"] = {
                    "job_id": job["id"], "status": job["status"]}
            except Exception as exc:
                result["market_data_sync"] = {
                    "status": "schedule_failed", "error": str(exc)}
        return result
    except ValueError as e:
        raise ValidationError(str(e)) from e


def list_trades(user_id: int, code: str | None = None,
                limit: int = 200) -> list[dict]:
    from dataclasses import asdict
    trades = db.get_trades(user_id, code=code)
    from monitor import plan_execution_service as execution_service
    executions = {
        row["id"]: row for row in execution_service.list_execution_instances(user_id)
    }
    names = {item.code: item.name for item in db.all_etf_info()}
    # 仅接口展示按交易日期倒序；底层 get_trades 仍保持正序，供持仓重放计算使用。
    trades.sort(key=lambda t: (t.date, t.id or 0), reverse=True)
    result = []
    for trade in trades[:limit]:
        row = asdict(trade)
        row["name"] = names.get(trade.code, trade.code)
        execution = executions.get(trade.plan_execution_id)
        row["plan_execution"] = (
            {
                "id": execution["id"],
                "code": execution["code"],
                "name": names.get(execution["code"], execution["code"]),
                "scheduled_date": execution["scheduled_date"],
                "planned_amount": execution["planned_amount"],
                "status": execution["status"],
            }
            if execution else None
        )
        result.append(row)
    return result


def list_trades_paged(
    user_id: int, code: str | None = None,
    limit: int = 30,
    offset: int = 0,
) -> dict:
    """供滚动列表使用；旧 `/trades` 数组响应保持兼容。"""
    rows = list_trades(user_id, code=code, limit=1000)
    items = rows[offset:offset + limit]
    has_more = offset + len(items) < len(rows)
    return {
        "items": items, "total": len(rows), "limit": limit,
        "offset": offset, "has_more": has_more,
        "next_offset": offset + len(items) if has_more else None,
    }


@transactional
def link_trade_to_plan(user_id: int, trade_id: int, body: TradePlanLinkIn) -> dict:
    """只更新计划关联元数据；交易金额、现金和持仓均不重放、不修改。"""
    from monitor import plan_execution_service as execution_service

    try:
        return execution_service.associate_trade(
            user_id, trade_id, body.plan_execution_id, body.execution_type)
    except ValueError as e:
        raise ValidationError(str(e)) from e


@transactional
def sync_position(code: str, body: PositionSyncIn,
                  user_id: int | None = None) -> dict:
    """快速同步持仓。写 position_adjustment 校准事实作为重算起点，
    不覆盖也不删除任何 trade_logs。"""
    try:
        result = ps.sync_position(user_id, code, body.shares, body.avg_cost,
                                  date=body.date, note=body.note)
        if body.shares > 0:
            try:
                from monitor.market_data.sync_service import submit_code_daily_sync
                job = submit_code_daily_sync(
                    code, trigger_type="user_added", priority=100,
                    requested_by_user_id=user_id)
                result["market_data_sync"] = {
                    "job_id": job["id"], "status": job["status"]}
            except Exception as exc:
                result["market_data_sync"] = {
                    "status": "schedule_failed", "error": str(exc)}
        return result
    except ValueError as e:
        raise ValidationError(str(e)) from e


def list_sync_logs(user_id: int, code: str) -> list[dict]:
    latest = db.get_latest_adjustment(user_id, code)
    if not latest:
        return []
    from dataclasses import asdict
    return [asdict(latest)]


@transactional
def change_cash(user_id: int, body: CashIn) -> dict:
    try:
        if body.action == "withdraw":
            balance = ps.withdraw(
                user_id, body.amount, date=body.date, note=body.note or "出金")
        else:
            default_note = {
                "deposit": "入金",
                "income": "收入",
                "transfer_in": "账户转入",
                "dividend": "分红到账",
            }[body.action]
            balance = ps.deposit(
                user_id, body.amount, date=body.date,
                note=body.note or default_note,
                change_type=body.action,
            )
    except ValueError as e:
        raise ValidationError(str(e)) from e
    return {"action": body.action, "amount": body.amount, "balance": balance}


def get_cash(user_id: int, start: str | None = None,
             end: str | None = None) -> dict:
    return {"balance": db.get_cash(user_id),
            "records": db.get_account_funds(user_id, start, end)}


def list_snapshots(user_id: int, limit: int = 90) -> list[dict]:
    from dataclasses import asdict
    snaps = db.get_snapshots(user_id, limit=limit)
    return [asdict(s) for s in reversed(snaps)]   # 升序，方便前端直接画曲线
