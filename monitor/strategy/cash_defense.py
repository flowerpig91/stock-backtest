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
    现金流计划前瞻：按 cash_plan 里配置的月度投入和前瞻窗口，算未来 N 个月投完之后
    还剩多少现金，够不够守住 min_cash 安全垫。

    monthly_invest_amount 用的是 cash_plan 里用户自己填的数，**不是** investment_plan
    里的实时金额——后者会被溢价/回撤触发的加码倍数放大，如果安全垫判断跟着它浮动，
    会出现"系统自己加了码，又用加码后的数字说你现金不够"的自相矛盾。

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

    cash = current_cash if current_cash is not None else db.get_cash()
    monthly = plan.get("monthly_invest_amount") or 0.0
    months = plan.get("emergency_months") or 0.0
    min_cash = plan.get("min_cash") or 0.0

    projected = monthly * months
    remaining = cash - projected

    if remaining >= min_cash:
        status, emoji, label, action = (
            "sufficient", "🟢", "充足",
            f"按计划投入 {months:g} 个月后仍剩 {remaining:,.0f}，高于安全垫 {min_cash:,.0f}")
    elif remaining >= 0:
        status, emoji, label, action = (
            "tight", "🟡", "偏紧",
            f"按计划投入 {months:g} 个月后剩 {remaining:,.0f}，已低于安全垫 {min_cash:,.0f}，"
            "考虑降低月投入或补充入金")
    else:
        status, emoji, label, action = (
            "insufficient", "🔴", "不足",
            f"按计划投入 {months:g} 个月需要 {projected:,.0f}，现金仅 {cash:,.0f}，"
            "计划无法维持，需调整月投入或补充入金")

    return {"status": status, "emoji": emoji, "label": label, "action": action,
            "current_cash": round(cash, 2), "horizon_months": months,
            "monthly_invest": monthly, "projected_invest": round(projected, 2),
            "remaining_after": round(remaining, 2), "min_cash": min_cash}


def suggested_monthly_invest() -> float:
    """从 investment_plan 折算的月度投入参考值，供 UI 填表时提示用。
    只是"建议值"，不自动写进 cash_plan（理由见 evaluate_cash_plan 的说明）。"""
    from monitor import database as db

    total = 0.0
    for p in db.get_investment_plans():
        if p.get("status") == "disabled":
            continue
        amount = p.get("normal_amount") or 0.0
        total += amount * (52 / 12) if p.get("frequency") == "weekly" else amount
    return round(total, 2)
