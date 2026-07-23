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


def plan_demand_status(period: str, monthly_budget: dict) -> dict:
    """描述预算与 active 计划理论需求的关系，不参与预算分配计算。"""
    demand = monthly_base_demand(period)
    monthly_amount = float(demand["total"] or 0.0)
    configured = bool(monthly_budget.get("configured"))
    budget_amount = (
        float(monthly_budget.get("planned_amount") or 0.0)
        if configured else None
    )
    execution_count = sum(
        int(item.get("execution_count") or 0) for item in demand["items"])

    if not configured:
        status, allocation_mode = "unconfigured", "unconfigured"
    elif monthly_amount <= 0:
        status, allocation_mode = "no_active_plan", "no_active_plan"
    elif budget_amount < monthly_amount:
        status, allocation_mode = "scaled", "proportional_reduction"
    elif abs(budget_amount - monthly_amount) < 0.01:
        status, allocation_mode = "fully_funded", "base_fully_funded"
    else:
        status, allocation_mode = "surplus", "base_plus_enhancement"

    return {
        "period": period,
        "monthly_amount": round(monthly_amount, 2),
        "active_plan_count": len(demand["items"]),
        "execution_count": execution_count,
        "budget_amount": (
            round(budget_amount, 2) if budget_amount is not None else None
        ),
        "budget_gap": (
            round(budget_amount - monthly_amount, 2)
            if budget_amount is not None else None
        ),
        "funding_ratio": (
            round(budget_amount / monthly_amount, 4)
            if budget_amount is not None and monthly_amount > 0 else None
        ),
        "plan_funding_status": status,
        "allocation_mode": allocation_mode,
        "items": demand["items"],
    }


def build_context(period: str, budget: dict | None) -> dict | None:
    if budget is None or budget.get("status") != "active":
        return None
    demand = monthly_base_demand(period)
    planned = max(0.0, float(budget.get("planned_amount") or 0.0))
    actual = max(0.0, float(budget.get("actual_amount") or 0.0))
    base_total = float(demand["total"] or 0.0)
    base_ratio = min(1.0, planned / base_total) if base_total > 0 else 0.0
    with db.get_conn() as conn:
        committed = float(conn.execute(
            "SELECT COALESCE(SUM(suggested_amount),0) FROM plan_execution"
            " WHERE budget_id=? AND advice_generated_at IS NOT NULL",
            (budget["id"],),
        ).fetchone()[0] or 0.0)
    return {
        "budget_id": budget["id"],
        "period": period,
        "planned_amount": planned,
        "base_demand": base_total,
        "base_ratio": round(base_ratio, 8),
        "enhance_budget": round(max(0.0, planned - base_total), 2),
        "committed_amount": round(committed, 2),
        "actual_amount": round(actual, 2),
        "remaining_budget": round(
            max(0.0, planned - max(committed, actual)), 2),
    }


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
