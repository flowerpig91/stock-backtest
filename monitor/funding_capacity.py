"""资金能力：现金事实、安全垫与长期实际投入趋势。

不识别工资、不连接银行，也不替用户决定预算；历史能力只提供事实参考。
"""
from __future__ import annotations

import calendar
from datetime import date

from monitor import database as db


def evaluate(months: int = 6, as_of: date | None = None) -> dict:
    """旧扁平接口兼容；新代码应使用 build_funding_status()。"""
    status = build_funding_status(as_of=as_of, history_months=months)
    reserve = status["cash_reserve"]
    historical = status["historical_reference"]
    return {
        "current_cash": reserve["current_cash"],
        "min_cash": reserve["min_cash"],
        "available_cash": reserve["available_cash"],
        "horizon_months": reserve["horizon_months"],
        "coverage_month": reserve["static_coverage_months"],
        "capacity_status": reserve["cash_reserve_status"],
        "label": reserve["label"],
        "action": reserve["description"],
        "history_months": months,
        "average_monthly_capacity": historical["average_actual_investment"],
        "average_actual_investment": historical["average_actual_investment"],
        "suggested_budget_min": historical["min_actual_investment"],
        "suggested_budget_max": historical["max_actual_investment"],
        "investment_trend": historical["trend"],
    }


def build_funding_status(
    period: str | None = None,
    as_of: date | None = None,
    history_months: int = 6,
) -> dict:
    """统一资金语义入口，供 Dashboard 和月度复盘共同使用。"""
    from monitor import budget_allocator, investment_budget

    target_date = as_of or date.today()
    period = period or target_date.strftime("%Y-%m")
    cash_plan = db.get_cash_plan() or {}
    current_cash = _cash_on_or_before(target_date)
    monthly_budget = investment_budget.monthly_budget_status(period)
    cash_reserve = build_cash_reserve(
        current_cash=current_cash,
        min_cash=float(cash_plan.get("min_cash") or 0.0),
        confirmed_monthly_budget=(
            monthly_budget["planned_amount"]
            if monthly_budget["configured"] else None
        ),
        horizon_months=max(1, int(cash_plan.get("emergency_months") or 6)),
    )
    current_stock_value = _current_stock_value(target_date)
    cash_reserve["asset_allocation_projection"] = (
        build_asset_allocation_projection(
        cash_reserve=cash_reserve,
        monthly_budget=monthly_budget,
        current_stock_value=current_stock_value,
        )
    )
    plan_demand = budget_allocator.plan_demand_status(period, monthly_budget)
    historical = build_historical_reference(
        months=history_months, as_of=target_date)
    return {
        "period": period,
        "as_of": target_date.isoformat(),
        "cash_reserve": cash_reserve,
        "monthly_budget": monthly_budget,
        "plan_demand": plan_demand,
        "historical_reference": historical,
        # Deprecated compatibility fields.
        # New code should use cash_reserve.static_coverage_months
        # and cash_reserve.cash_reserve_status.
        "coverage_month": cash_reserve["static_coverage_months"],
        "capacity_status": cash_reserve["cash_reserve_status"],
    }


def build_cash_reserve(
    current_cash: float,
    min_cash: float,
    confirmed_monthly_budget: float | None,
    horizon_months: int,
) -> dict:
    available = round(max(0.0, current_cash - min_cash), 2)
    valid_budget = (
        confirmed_monthly_budget is not None
        and float(confirmed_monthly_budget) > 0
    )
    coverage = (
        round(available / float(confirmed_monthly_budget), 1)
        if valid_budget else None
    )
    if not valid_budget:
        status, label = "unconfigured", "尚未配置有效月度预算"
        description = "配置月度预算后可计算静态现金覆盖期。"
    elif available <= 0:
        status, label = "protected", "已达到现金安全垫"
        description = "当前没有可用于投资的安全垫以上现金。"
    elif coverage >= horizon_months:
        status, label = "healthy", "当前现金储备充足"
        description = (
            f"当前可投资现金 {available:,.0f} 元，若未来没有新增入金，"
            f"仅按已确认预算每月 {confirmed_monthly_budget:,.0f} 元投入，"
            f"可维持约 {coverage:g} 个月。"
        )
    elif coverage >= horizon_months / 2:
        status, label = "attention", "静态覆盖期需要关注"
        description = (
            f"当前可投资现金 {available:,.0f} 元，若未来没有新增入金，"
            f"仅按已确认预算每月 {confirmed_monthly_budget:,.0f} 元投入，"
            f"可维持约 {coverage:g} 个月。"
        )
    else:
        status, label = "tight", "可投资现金偏紧"
        description = (
            f"当前可投资现金 {available:,.0f} 元，若未来没有新增入金，"
            f"仅按已确认预算每月 {confirmed_monthly_budget:,.0f} 元投入，"
            f"可维持约 {coverage:g} 个月。"
        )
    return {
        "current_cash": round(float(current_cash), 2),
        "min_cash": round(float(min_cash), 2),
        "available_cash": available,
        "static_coverage_months": coverage,
        "coverage_basis": "investment_budget",
        "future_income_included": False,
        "horizon_months": horizon_months,
        "cash_reserve_status": status,
        "label": label,
        "description": description,
        "projection_assumption": {
            "future_income_included": False,
            "assumption_type": "current_cash_only",
            "description": (
                "假设未来无新增入金，仅使用当前可投资现金覆盖投资预算"
            ),
        },
    }


def build_asset_allocation_projection(
    cash_reserve: dict,
    monthly_budget: dict,
    current_stock_value: float,
) -> dict | None:
    """模拟现金向投资资产转换后的配置结构，不预测财富增长。"""
    months = cash_reserve.get("static_coverage_months")
    budget = monthly_budget.get("planned_amount")
    if (
        months is None
        or not monthly_budget.get("configured")
        or budget is None
        or float(budget) <= 0
    ):
        return None

    additional = round(float(budget) * float(months), 2)
    current_cash = round(float(cash_reserve.get("current_cash") or 0.0), 2)
    min_cash = round(float(cash_reserve.get("min_cash") or 0.0), 2)
    current_investment = round(float(current_stock_value), 2)
    cash_only_cash = round(max(min_cash, current_cash - additional), 2)
    investment_after = round(current_investment + additional, 2)
    cash_only_total = round(cash_only_cash + investment_after, 2)
    continuous_total = round(current_cash + investment_after, 2)
    return {
        "current_assets": {
            "cash": current_cash,
            "investment": current_investment,
            "total": round(current_cash + current_investment, 2),
        },
        "cash_only_simulation": {
            "enabled": True,
            "months": float(months),
            "monthly_budget": round(float(budget), 2),
            "additional_investment": additional,
            "cash_after_period": cash_only_cash,
            "investment_after_period": investment_after,
            "total_assets": cash_only_total,
            "market_return_included": False,
            "future_income_included": False,
            "assumption": "仅使用当前现金投入，未考虑未来新增资金",
        },
        "continuous_investment_simulation": {
            "enabled": True,
            "months": float(months),
            "monthly_budget": round(float(budget), 2),
            "additional_investment": additional,
            "cash_after_period": current_cash,
            "investment_after_period": investment_after,
            "total_assets": continuous_total,
            "market_return_included": False,
            "future_income_included": False,
            "assumption": (
                "假设未来每月投入资金持续可获得，未考虑市场收益"
            ),
        },
        "description": "按当前预算模拟资产配置变化，不代表未来收益",
    }


def build_historical_reference(
    months: int = 6,
    as_of: date | None = None,
) -> dict:
    trend = investment_trend(months=months, as_of=as_of)
    values = [float(row["actual_investment"] or 0.0) for row in trend]
    return {
        "months": months,
        "average_actual_investment": (
            round(sum(values) / len(values), 2) if values else 0.0
        ),
        "min_actual_investment": round(min(values), 2) if values else 0.0,
        "max_actual_investment": round(max(values), 2) if values else 0.0,
        "trend": trend,
    }


def investment_trend(months: int = 12, as_of: date | None = None) -> list[dict]:
    end = as_of or date.today()
    periods = [_shift_month(end, offset).strftime("%Y-%m")
               for offset in range(months - 1, -1, -1)]
    result = []
    trades = db.get_trades()
    funds = db.get_account_funds()
    for period in periods:
        actual = sum(
            float(trade.net_amount or 0.0)
            for trade in trades
            if trade.date.startswith(period)
            and trade.action == "buy"
            and trade.execution_type in {"scheduled_dca", "enhanced_dca"}
        )
        external_in = sum(
            _number(row.get("amount"))
            for row in funds
            if row["date"].startswith(period)
            and row.get("change_type") in {"deposit", "income", "transfer_in"}
            and _number(row.get("amount")) > 0
        )
        other_out = -sum(
            min(0.0, _number(row.get("amount")))
            for row in funds
            if row["date"].startswith(period)
            and row.get("change_type") == "withdraw"
        )
        result.append({
            "period": period,
            "actual_investment": round(actual, 2),
            "external_inflow": round(external_in, 2),
            "other_outflow": round(other_out, 2),
        })
    return result


def _cash_on_or_before(as_of: date) -> float:
    end = as_of.isoformat()
    return round(sum(
        _number(row.get("amount"))
        for row in db.get_account_funds()
        if row["date"] <= end
    ), 2)


def _current_stock_value(as_of: date) -> float:
    """复用资产计算口径，仅获取当前持仓按截至日期最近价格计算的市值。"""
    from monitor.portfolio import asset_calculator

    asset = asset_calculator.calculate_from_stored_prices(as_of.isoformat())
    return round(float(asset.get("stock_value") or 0.0), 2)


def _number(value) -> float:
    if value in (None, ""):
        return 0.0
    if isinstance(value, str):
        value = value.replace(",", "").strip()
    return float(value or 0.0)


def _shift_month(value: date, offset: int) -> date:
    index = value.year * 12 + value.month - 1 - offset
    year, month0 = divmod(index, 12)
    return date(year, month0 + 1, min(value.day, calendar.monthrange(year, month0 + 1)[1]))
