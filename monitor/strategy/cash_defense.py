"""
现金防线系统 —— 两个互补视角

evaluate_cash()      看**当下**：现金占总资产的比例健不健康。
evaluate_cash_plan() 看**未来**：按现有定投节奏投下去，安全垫还能撑住计划的月数吗。

两者关注点不同，互不替代——比例正常但未来几个月的计划投入会把安全垫吃穿，
仍然是需要提前知道的事；反过来现金比例低但已经不打算继续投了，也不必报警。

evaluate_cash 按现金占总资产的比例分四档（阈值来自 strategy_config('cash')，单位 %）：

  > green(50)     🟢 现金充足，具备大跌加仓能力
  30 ~ 50         🟢 正常
  10 ~ 30         🟡 黄色提醒，注意备用资金
  < red(10)       🔴 仓位过高，暂停新增投入
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

_DEFAULTS = {"red": 10.0, "yellow": 30.0, "green": 50.0}


def _params() -> dict[str, float]:
    try:
        from monitor import database as db
        p = db.get_strategy_params("cash")
        return {**_DEFAULTS, **p} if p else dict(_DEFAULTS)
    except Exception:  # noqa: BLE001
        return dict(_DEFAULTS)


def evaluate_cash(cash: float, total_asset: float) -> dict:
    """
    返回：{level, emoji, label, action, cash_ratio}
    level ∈ {red, yellow, normal, green, unknown}
    """
    if total_asset <= 0:
        return {"level": "unknown", "emoji": "⚪", "label": "无资产数据",
                "action": "未录入资金/持仓", "cash_ratio": None}

    ratio = cash / total_asset * 100
    p = _params()

    if ratio < p["red"]:
        r = ("red", "🔴", "仓位过高", "现金不足，暂停新增投入")
    elif ratio < p["yellow"]:
        r = ("yellow", "🟡", "现金偏低", "备用资金偏少，注意控制买入节奏")
    elif ratio < p["green"]:
        r = ("normal", "🟢", "正常", "现金比例正常，按计划执行")
    else:
        r = ("green", "🟢", "现金充足", "具备大跌加仓能力")

    level, emoji, label, action = r
    return {"level": level, "emoji": emoji, "label": label,
            "action": action, "cash_ratio": round(ratio, 1)}


def evaluate_cash_plan(current_cash: float | None = None) -> dict:
    """
    现金流计划前瞻：安全垫和评估周期来自 cash_plan，未来投入需求来自 active
    investment_plan 的真实执行日历。cash_plan.monthly_invest_amount 仅保留旧接口兼容，
    不再参与正式资金能力判断。

    Returns:
        {status, emoji, label, action, current_cash, horizon_months,
         monthly_invest, projected_invest, remaining_after, min_cash}
        status ∈ {sufficient, tight, insufficient, unconfigured}
    """
    from monitor import database as db

    plan = db.get_cash_plan()
    if not plan:
        return {"status": "unconfigured", "emoji": "⚪", "label": "未配置",
                "action": "尚未设置现金流计划（安全垫/月度投入/前瞻月数）",
                "current_cash": current_cash, "horizon_months": None,
                "monthly_invest": None, "projected_invest": None,
                "remaining_after": None, "min_cash": None}

    capacity = evaluate_funding_capacity(current_cash=current_cash)
    status = {
        "healthy": "sufficient",
        "attention": "tight",
        "insufficient": "insufficient",
        "unconfigured": "unconfigured",
    }[capacity["capacity_status"]]
    emoji = {
        "sufficient": "🟢", "tight": "🟡",
        "insufficient": "🔴", "unconfigured": "⚪",
    }[status]
    return {
        "status": status,
        "emoji": emoji,
        "label": capacity["label"],
        "action": capacity["action"],
        "current_cash": capacity["current_cash"],
        "horizon_months": capacity["horizon_months"],
        # 正式口径来自 active investment_plan；保留旧键名兼容现有页面。
        "monthly_invest": capacity["monthly_average_plan"],
        "projected_invest": capacity["future_plan"],
        "remaining_after": capacity["remaining_after"],
        "min_cash": capacity["min_cash"],
        "available_cash": capacity["available_cash"],
        "coverage_month": capacity["coverage_month"],
        "capacity_status": capacity["capacity_status"],
        "configured_monthly_invest": plan.get("monthly_invest_amount") or 0.0,
    }


def evaluate_funding_capacity(
    current_cash: float | None = None,
    as_of: date | None = None,
) -> dict:
    """统一资金能力口径：现金事实 + 安全垫 + active 计划真实日历。"""
    from monitor import database as db
    from monitor import plan_execution_service as execution_service

    plan = db.get_cash_plan() or {}
    cash = float(current_cash if current_cash is not None else db.get_cash() or 0.0)
    min_cash = float(plan.get("min_cash") or 0.0)
    months = int(plan.get("emergency_months") or 6)
    months = max(1, months)
    start = as_of or date.today()
    end = _add_months(start, months) - timedelta(days=1)

    available = round(max(0.0, cash - min_cash), 2)
    # 现金消耗速度只来自 active ETF 投资计划。investment_budget 现在表示
    # 向证券账户的计划入金，不能作为投资支出或建议金额上限。
    future_plan = 0.0
    for investment_plan in db.get_investment_plans():
        if investment_plan.get("status") != "active":
            continue
        amount = float(investment_plan.get("normal_amount") or 0.0)
        if amount <= 0:
            continue
        count = len(execution_service.scheduled_dates(
            investment_plan, start, end))
        future_plan += amount * count
    future_plan = round(future_plan, 2)
    monthly_average = round(future_plan / months, 2)
    plan_source = "active_plan"

    # 安全垫不可用于未来投资，因此覆盖期只使用可投资现金。
    coverage = (
        round(available / monthly_average, 1)
        if monthly_average > 0 else None
    )
    from monitor import investment_budget as funding_plan_service
    funding_plan = funding_plan_service.get_budget(start.strftime("%Y-%m"))
    planned_monthly_inflow = (
        max(0.0, float(funding_plan.get("planned_amount") or 0.0))
        if funding_plan and funding_plan.get("status") == "active" else 0.0
    )
    net_monthly_use = max(0.0, monthly_average - planned_monthly_inflow)
    coverage_with_inflow = (
        round(available / net_monthly_use, 1)
        if net_monthly_use > 0 else None
    )
    inflow_covers_demand = (
        monthly_average > 0
        and planned_monthly_inflow > 0
        and net_monthly_use == 0
    )
    remaining = round(available - future_plan, 2)
    if coverage is None:
        capacity_status, label = "unconfigured", "暂无未来投入计划"
    elif available <= 0:
        capacity_status, label = "insufficient", "已触及现金安全垫"
    elif coverage >= months:
        capacity_status, label = "healthy", "当前投入节奏可持续"
    elif coverage >= max(1.0, months / 2):
        capacity_status, label = "attention", "资金覆盖需关注"
    else:
        capacity_status, label = "insufficient", "可投资资金偏紧"
    status_without_inflow = capacity_status
    if monthly_average > 0 and planned_monthly_inflow > 0 and available > 0:
        if inflow_covers_demand or (
            coverage_with_inflow is not None
            and coverage_with_inflow >= months
        ):
            capacity_status, label = "healthy", "计入计划入金后可覆盖"
        elif (
            coverage_with_inflow is not None
            and coverage_with_inflow >= max(1.0, months / 2)
        ):
            capacity_status, label = "attention", "计入计划入金后仍需关注"
        else:
            capacity_status, label = "insufficient", "计入计划入金后仍偏紧"

    without_inflow = (
        f"不计未来入金：当前可投资 {available:,.0f}，按active投资计划"
        f"每月约 {monthly_average:,.0f}，可覆盖约 "
        + (f"{coverage:g} 个月。" if coverage is not None else "—。")
    )
    if planned_monthly_inflow <= 0:
        with_inflow = "计入计划入金：本月尚未配置有效入金计划。"
    elif inflow_covers_demand:
        with_inflow = (
            f"计入计划入金：每月计划入金 {planned_monthly_inflow:,.0f}，"
            "可覆盖当前月度投资需求，现有可投资现金原则上不被消耗。"
        )
    else:
        with_inflow = (
            f"计入计划入金：每月计划入金 {planned_monthly_inflow:,.0f} 后，"
            f"现金月净消耗约 {net_monthly_use:,.0f}，可覆盖约 "
            f"{coverage_with_inflow:g} 个月。"
        )
    action = f"{without_inflow}\n{with_inflow}"
    return {
        "current_cash": round(cash, 2),
        "min_cash": round(min_cash, 2),
        "available_cash": available,
        "horizon_months": months,
        "future_plan": future_plan,
        "monthly_average_plan": monthly_average,
        "plan_source": plan_source,
        "coverage_month": coverage,
        "coverage_without_inflow_months": coverage,
        "planned_monthly_inflow": round(planned_monthly_inflow, 2),
        "net_monthly_cash_use": round(net_monthly_use, 2),
        "coverage_with_inflow_months": coverage_with_inflow,
        "planned_inflow_covers_demand": inflow_covers_demand,
        "capacity_status_without_inflow": status_without_inflow,
        "capacity_status_with_inflow": (
            capacity_status if planned_monthly_inflow > 0 else None),
        "capacity_status": capacity_status,
        "label": label,
        "action": action,
        "remaining_after": remaining,
    }


def suggested_monthly_invest() -> float:
    """从 active investment_plan 折算的月度基础投入参考值。"""
    from monitor import database as db

    total = 0.0
    for p in db.get_investment_plans():
        if p.get("status") != "active":
            continue
        amount = p.get("normal_amount") or 0.0
        total += amount * (52 / 12) if p.get("frequency") == "weekly" else amount
    return round(total, 2)


def _add_months(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)
