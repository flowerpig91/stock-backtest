"""月度预算分配：基础计划按月度需求比例缩放，剩余预算才允许市场增强。"""
from __future__ import annotations

import calendar
from datetime import date

from monitor import database as db
from monitor import plan_execution_service


def monthly_base_demand(period: str) -> dict:
    year, month = (int(part) for part in period.split("-"))
    start = date(year, month, 1)
    end = date(year, month, calendar.monthrange(year, month)[1])
    items = []
    total = 0.0
    for plan in db.get_investment_plans():
        if plan.get("status") != "active":
            continue
        dates = plan_execution_service.scheduled_dates(plan, start, end)
        amount = float(plan.get("normal_amount") or 0.0)
        demand = round(amount * len(dates), 2)
        if demand <= 0:
            continue
        items.append({
            "code": plan["code"],
            "execution_count": len(dates),
            "amount_per_execution": amount,
            "monthly_demand": demand,
        })
        total += demand
    return {"period": period, "total": round(total, 2), "items": items}


def plan_demand_status(
    period: str,
    monthly_budget: dict,
    available_cash: float | None = None,
) -> dict:
    """描述 active 投资计划需求及现有现金覆盖，不拿入金计划充当投资上限。"""
    demand = monthly_base_demand(period)
    monthly_amount = float(demand["total"] or 0.0)
    funding_plan_configured = bool(monthly_budget.get("configured"))
    planned_inflow = (
        float(monthly_budget.get("planned_amount") or 0.0)
        if funding_plan_configured else None
    )
    available = max(0.0, float(available_cash or 0.0))
    execution_count = sum(
        int(item.get("execution_count") or 0) for item in demand["items"])

    if monthly_amount <= 0:
        status, allocation_mode = "no_active_plan", "no_active_plan"
    elif available >= monthly_amount:
        status, allocation_mode = "cash_supported", "cash_capacity_only"
    else:
        status, allocation_mode = "cash_attention", "cash_capacity_only"

    return {
        "period": period,
        "monthly_amount": round(monthly_amount, 2),
        "active_plan_count": len(demand["items"]),
        "execution_count": execution_count,
        "budget_amount": (  # Deprecated: now means planned external inflow.
            round(planned_inflow, 2) if planned_inflow is not None else None
        ),
        "planned_inflow_amount": (
            round(planned_inflow, 2) if planned_inflow is not None else None),
        "available_cash": round(available, 2),
        "budget_gap": None,
        "funding_ratio": (
            round(available / monthly_amount, 4)
            if monthly_amount > 0 else None
        ),
        "plan_funding_status": status,
        "allocation_mode": allocation_mode,
        "items": demand["items"],
    }


def build_context(period: str, budget: dict | None) -> dict | None:
    """兼容旧调用；入金计划不再生成 ETF 建议金额上限。"""
    return None


def cap_decisions(decisions: list[dict], context: dict | None) -> list[dict]:
    if context is None:
        return [dict(item) for item in decisions]
    capped = []
    budget_below_base = context["planned_amount"] < context["base_demand"]
    for decision in decisions:
        item = dict(decision)
        planned = max(0.0, float(item.get("planned_amount") or 0.0))
        rule = max(0.0, float(item.get("rule_suggested_amount") or 0.0))
        if budget_below_base:
            item["max_budget_amount"] = round(
                min(rule, planned * context["base_ratio"]), 2)
        else:
            item["max_budget_amount"] = rule
        capped.append(item)
    return capped
