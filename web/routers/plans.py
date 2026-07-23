"""
定投计划配置 + 打卡。

计划的 status（active/paused/disabled）是**用户手动的长期开关**，
和仪表盘上"本次建议暂停（溢价过高）"是两回事：后者是当天的临时提示，
任何自动逻辑都不会替用户改动这个字段。
"""
from __future__ import annotations

from datetime import date as _date

from fastapi import APIRouter, HTTPException, Query

from monitor import database as db
from web.schemas import CheckinIn, PlanIn

router = APIRouter(tags=["plans"])


@router.get("/plans")
def list_plans() -> dict:
    from monitor.strategy import cash_defense
    from monitor.discipline import is_plan_due_on
    from monitor import plan_execution_service as execution_service

    today = _date.today()
    plans = db.get_investment_plans()
    first_dates = execution_service.first_execution_dates()
    for plan in plans:
        plan["can_checkin_today"] = is_plan_due_on(plan, today)
        first_date = first_dates.get(plan["code"])
        plan["first_execution_date"] = first_date.isoformat() if first_date else None
    return {
        "plans": plans,
        "suggested_monthly": cash_defense.suggested_monthly_invest(),
    }


@router.put("/plans")
def set_plan(body: PlanIn) -> dict:
    db.set_investment_plan(body.code, body.frequency, body.normal_amount,
                           body.boost_ratio, body.weekday, body.status,
                           body.start_date)
    return db.get_investment_plan(body.code)


@router.get("/plan-executions")
def list_plan_executions(
    start: str | None = None,
    end: str | None = None,
    code: str | None = None,
    status: str | None = Query(default=None),
) -> list[dict]:
    """执行实例展示接口；默认返回年初至今，并附带每个实例的关联交易。"""
    from dataclasses import asdict
    from monitor import plan_execution_service as execution_service

    today = _date.today()
    start = start or f"{today.year}-01-01"
    end = end or today.strftime("%Y-%m-%d")
    execution_service.generate_execution_instances(start, end)
    execution_service.refresh_execution_statuses(start=start, end=end)
    executions = execution_service.list_execution_instances(
        start=start, end=end, code=code, status=status)
    trades_by_execution: dict[int, list[dict]] = {}
    for trade in db.get_trades(code=code):
        if trade.plan_execution_id is not None:
            trades_by_execution.setdefault(trade.plan_execution_id, []).append(
                asdict(trade))
    names = {item.code: item.name for item in db.all_etf_info()}
    for execution in executions:
        execution["name"] = names.get(execution["code"], execution["code"])
        execution["trades"] = sorted(
            trades_by_execution.get(execution["id"], []),
            key=lambda row: (row["date"], row["id"] or 0),
        )
        actual = float(execution["actual_amount"] or 0)
        suggested = float(execution["suggested_amount"] or 0)
        planned = float(execution["planned_amount"] or 0)
        execution["plan_investment_amount"] = min(actual, suggested)
        manual_amount = sum(
            float(trade.get("net_amount") or 0)
            for trade in execution["trades"]
            if trade.get("action") == "buy"
            and trade.get("execution_type") == "manual_buy"
        )
        execution["extra_amount"] = round(max(0.0, actual - suggested), 2)
        execution["extra_manual_amount"] = round(manual_amount, 2)
        execution["total_extra_amount"] = round(
            execution["extra_amount"] + execution["extra_manual_amount"], 2)
        target = suggested
        execution["completion_ratio"] = (
            min(1.0, round(actual / target, 4))
            if target > 0 else None
        )
        execution["base_execution_rate"] = (
            round(actual / planned, 4) if planned > 0 else None)
        execution["suggested_execution_rate"] = (
            round(actual / suggested, 4) if suggested > 0 else None)
        rule_amount = float(
            execution.get("rule_suggested_amount")
            if execution.get("rule_suggested_amount") is not None
            else suggested
        )
        execution["rule_adjustment_amount"] = round(rule_amount - planned, 2)
        execution["funding_limit_amount"] = round(suggested - rule_amount, 2)
    return executions


@router.get("/dca-checkin")
def list_checkins(code: str | None = None, since: str | None = None) -> list[dict]:
    return db.get_checkins(code=code, since=since)


@router.post("/dca-checkin")
def create_checkin(body: CheckinIn) -> dict:
    """打卡。三态区分"已完成/按建议主动跳过/未标记"，
    避免把"忘了记录"直接判成"没执行"影响纪律评分。"""
    from monitor.discipline import is_plan_due_on

    today = _date.today()
    date_text = body.date or today.strftime("%Y-%m-%d")
    if date_text != today.strftime("%Y-%m-%d"):
        raise HTTPException(status_code=400, detail="只能在当天的定投执行日打卡")

    plan = db.get_investment_plan(body.code)
    if not plan:
        raise HTTPException(status_code=404, detail="该标的没有定投计划")
    if not is_plan_due_on(plan, today):
        raise HTTPException(status_code=400, detail="今天不是该标的的定投执行日，不能打卡")

    cid = db.insert_checkin(date_text, body.code, body.status, body.note)
    return {"id": cid, "date": date_text, "code": body.code, "status": body.status}
