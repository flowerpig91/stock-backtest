"""
定投计划配置 + 打卡。

计划的 status（active/paused/disabled）是**用户手动的长期开关**，
和仪表盘上"本次建议暂停（溢价过高）"是两回事：后者是当天的临时提示，
任何自动逻辑都不会替用户改动这个字段。
"""
from __future__ import annotations

from datetime import date as _date

from fastapi import APIRouter, HTTPException

from monitor import database as db
from web.schemas import CheckinIn, PlanIn

router = APIRouter(tags=["plans"])


@router.get("/plans")
def list_plans() -> dict:
    from monitor.strategy import cash_defense
    from monitor.discipline import is_plan_due_on

    today = _date.today()
    plans = db.get_investment_plans()
    for plan in plans:
        plan["can_checkin_today"] = is_plan_due_on(plan, today)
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
