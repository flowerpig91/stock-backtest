"""长期投资档案：只聚合已经发生的资产、投入、计划和现金事实。"""
from __future__ import annotations

import calendar
from datetime import date

from monitor import database as db

CYCLE_MILESTONES = (10, 25, 50, 100)
INVESTMENT_MILESTONES = (50_000, 100_000, 200_000, 500_000)
PLAN_TYPES = {"scheduled_dca", "enhanced_dca"}
INFLOW_TYPES = {"deposit", "income", "transfer_in"}


def build_wealth_archive(
    as_of: date | None = None,
    history_months: int = 12,
    user_id: int | None = None,
) -> dict:
    """构建长期投资档案；不预测、不插值，也不写数据库。"""
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    target = as_of or date.today()
    months = max(1, int(history_months))
    trades = [
        trade for trade in db.get_trades(user_id)
        if trade.date <= target.isoformat()
    ]
    executions = _execution_rows(user_id, target)
    assets = _current_assets(target)
    accumulation = _build_investment_accumulation(
        trades, executions, target, months)
    cash_management = _build_cash_management(target)
    return {
        "as_of": target.isoformat(),
        "history_months": months,
        "summary": _build_summary(
            trades, executions, assets, accumulation, target),
        "asset_history": _build_asset_history(user_id, target, months),
        "asset_history_note": (
            "数据基于已有资产快照，缺失月份不会自动推算。"
        ),
        "investment_accumulation": accumulation,
        "cash_management": cash_management,
        "cash_flow_history": _build_cash_flow_history(target, months),
        "cash_flow_note": (
            "仅记录投资账户资金变化，不代表家庭完整收支。"
        ),
        "milestones": _build_fact_milestones(
            trades, executions, accumulation),
        "disclaimer": (
            "记录已经发生的投资事实，不预测未来收益或资产增长。"
        ),
    }


def _build_summary(
    trades: list,
    executions: list[dict],
    assets: dict,
    accumulation: dict,
    as_of: date,
) -> dict:
    plan_trades = [
        trade for trade in trades
        if trade.action == "buy" and trade.execution_type in PLAN_TYPES
    ]
    start_date = min((trade.date for trade in plan_trades), default=None)
    duration = (
        _month_difference(date.fromisoformat(start_date), as_of)
        if start_date else 0
    )
    completed = sum(1 for row in executions if row["status"] == "completed")
    return {
        "start_date": start_date,
        "investment_duration_months": duration,
        "completed_plan_cycles": completed,
        "cumulative_planned_investment": round(
            accumulation["scheduled_dca_amount"]
            + accumulation["enhanced_dca_amount"], 2),
        "current_investment_asset": assets["stock_value"],
        "current_cash": assets["cash"],
        "current_total_asset": assets["total_asset"],
        "cash_ratio": assets["cash_ratio"],
        "investment_ratio": assets["investment_ratio"],
    }


def _build_asset_history(user_id: int, as_of: date,
                         history_months: int) -> list[dict]:
    start = _month_start(_shift_month(as_of, history_months - 1)).isoformat()
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT date,total_asset,stock_value,cash"
            " FROM portfolio_snapshots"
            " WHERE user_id=? AND date>=? AND date<=? ORDER BY date",
            (user_id, start, as_of.isoformat()),
        ).fetchall()
    monthly: dict[str, dict] = {}
    for row in rows:
        period = row["date"][:7]
        monthly[period] = {
            "period": period,
            "snapshot_date": row["date"],
            "total_asset": _round(row["total_asset"]),
            "stock_value": _round(row["stock_value"]),
            "cash": _round(row["cash"]),
        }
    return list(monthly.values())


def _build_investment_accumulation(
    trades: list,
    executions: list[dict],
    as_of: date,
    history_months: int,
) -> dict:
    buy_trades = [trade for trade in trades if trade.action == "buy"]
    totals = {
        "scheduled_dca_amount": _sum_trade_type(
            buy_trades, "scheduled_dca"),
        "enhanced_dca_amount": _sum_trade_type(
            buy_trades, "enhanced_dca"),
        "manual_buy_amount": _sum_trade_type(buy_trades, "manual_buy"),
    }
    periods = _periods(as_of, history_months)
    monthly = []
    for period in periods:
        rows = [trade for trade in buy_trades if trade.date.startswith(period)]
        monthly.append({
            "period": period,
            "scheduled_dca": _sum_trade_type(rows, "scheduled_dca"),
            "enhanced_dca": _sum_trade_type(rows, "enhanced_dca"),
            "manual_buy": _sum_trade_type(rows, "manual_buy"),
        })
    return {
        **totals,
        "completed_cycles": sum(
            1 for row in executions if row["status"] == "completed"),
        "continuous_months": _continuous_completed_months(
            executions, as_of),
        "monthly_trend": monthly,
    }


def _build_cash_management(as_of: date) -> dict:
    from monitor import funding_capacity

    status = funding_capacity.build_funding_status(
        period=as_of.strftime("%Y-%m"),
        as_of=as_of,
        history_months=1,
    )
    reserve = status["cash_reserve"]
    return {
        "current_cash": reserve["current_cash"],
        "min_cash": reserve["min_cash"],
        "available_cash": reserve["available_cash"],
        "static_coverage_months": reserve["static_coverage_months"],
        "monthly_budget": status["monthly_budget"]["planned_amount"],
        "cash_reserve_status": reserve["cash_reserve_status"],
        "description": (
            "仅表示投资账户资金情况，不代表家庭完整收支。"
        ),
    }


def _build_cash_flow_history(
    as_of: date,
    history_months: int,
) -> list[dict]:
    rows = [
        row for row in db.get_account_funds()
        if row["date"] <= as_of.isoformat()
    ]
    result = []
    for period in _periods(as_of, history_months):
        month_rows = [row for row in rows if row["date"].startswith(period)]
        external = sum(
            _number(row["amount"]) for row in month_rows
            if row.get("change_type") in INFLOW_TYPES
            and _number(row["amount"]) > 0
        )
        investment = -sum(
            min(0.0, _number(row["amount"])) for row in month_rows
            if row.get("change_type") == "buy"
        )
        sell_return = sum(
            max(0.0, _number(row["amount"])) for row in month_rows
            if row.get("change_type") == "sell"
        )
        result.append({
            "period": period,
            "external_inflow": round(external, 2),
            "investment_outflow": round(investment, 2),
            "sell_return": round(sell_return, 2),
            "cash_change": round(sum(
                _number(row["amount"]) for row in month_rows), 2),
        })
    return result


def _build_fact_milestones(
    trades: list,
    executions: list[dict],
    accumulation: dict,
) -> list[dict]:
    completed = sorted(
        (row for row in executions if row["status"] == "completed"),
        key=lambda row: (row["scheduled_date"], row["id"]),
    )
    plan_trades = sorted(
        (
            trade for trade in trades
            if trade.action == "buy" and trade.execution_type in PLAN_TYPES
        ),
        key=lambda trade: (trade.date, trade.id or 0),
    )
    current_cycles = len(completed)
    current_amount = round(
        accumulation["scheduled_dca_amount"]
        + accumulation["enhanced_dca_amount"], 2)
    milestones = []
    for target in CYCLE_MILESTONES:
        milestones.append({
            "type": "investment_cycle",
            "target_value": target,
            "current_value": current_cycles,
            "completed": current_cycles >= target,
            "completed_date": (
                completed[target - 1]["scheduled_date"]
                if current_cycles >= target else None
            ),
        })
    for target in INVESTMENT_MILESTONES:
        cumulative = 0.0
        completed_date = None
        for trade in plan_trades:
            cumulative += float(trade.net_amount or 0.0)
            if cumulative >= target:
                completed_date = trade.date
                break
        milestones.append({
            "type": "planned_investment",
            "target_value": target,
            "current_value": current_amount,
            "completed": current_amount >= target,
            "completed_date": completed_date,
        })
    return milestones


def _execution_rows(user_id: int, as_of: date) -> list[dict]:
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM plan_execution"
            " WHERE user_id=? AND scheduled_date<=?"
            " AND lifecycle_status!='not_started'"
            " ORDER BY scheduled_date,id",
            (user_id, as_of.isoformat()),
        ).fetchall()
    return [dict(row) for row in rows]


def _current_assets(as_of: date) -> dict:
    today = date.today()
    if as_of >= today:
        from monitor.portfolio.asset_calculator import (
            calculate_from_stored_prices,
        )
        asset = calculate_from_stored_prices(as_of.isoformat())
        stock = float(asset["stock_value"] or 0.0)
        cash = float(asset["cash"] or 0.0)
        total = float(asset["total_asset"] or 0.0)
    else:
        snapshot = db.get_snapshot_on_or_before(as_of.isoformat())
        stock = float(snapshot.stock_value or 0.0) if snapshot else 0.0
        cash = float(snapshot.cash or 0.0) if snapshot else 0.0
        total = float(snapshot.total_asset or 0.0) if snapshot else 0.0
    return {
        "stock_value": round(stock, 2),
        "cash": round(cash, 2),
        "total_asset": round(total, 2),
        "cash_ratio": round(cash / total, 4) if total > 0 else 0.0,
        "investment_ratio": round(stock / total, 4) if total > 0 else 0.0,
    }


def _continuous_completed_months(
    executions: list[dict],
    as_of: date,
) -> int:
    completed_periods = {
        row["scheduled_date"][:7]
        for row in executions if row["status"] == "completed"
    }
    cursor = _shift_month(_month_start(as_of), 1)
    count = 0
    while cursor.strftime("%Y-%m") in completed_periods:
        count += 1
        cursor = _shift_month(cursor, 1)
    return count


def _sum_trade_type(trades: list, execution_type: str) -> float:
    return round(sum(
        float(trade.net_amount or 0.0)
        for trade in trades if trade.execution_type == execution_type
    ), 2)


def _periods(as_of: date, months: int) -> list[str]:
    return [
        _shift_month(as_of, offset).strftime("%Y-%m")
        for offset in range(months - 1, -1, -1)
    ]


def _shift_month(value: date, offset: int) -> date:
    index = value.year * 12 + value.month - 1 - offset
    year, month0 = divmod(index, 12)
    day = min(value.day, calendar.monthrange(year, month0 + 1)[1])
    return date(year, month0 + 1, day)


def _month_start(value: date) -> date:
    return value.replace(day=1)


def _month_difference(start: date, end: date) -> int:
    return max(0, (end.year - start.year) * 12 + end.month - start.month)


def _number(value) -> float:
    if value in (None, ""):
        return 0.0
    if isinstance(value, str):
        value = value.replace(",", "").strip()
    return float(value or 0.0)


def _round(value) -> float:
    return round(float(value or 0.0), 2)
