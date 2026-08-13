"""
定投计划配置 + 打卡。

计划的 status（active/paused/ended）是**用户手动的生命周期**，
和仪表盘上"本次建议暂停（溢价过高）"是两回事：后者是当天的临时提示，
任何自动逻辑都不会替用户改动这个字段。
"""
from __future__ import annotations

from datetime import date as _date, timedelta


from monitor import database as db
from web.schemas import PlanIn, PlanStatusIn
from monitor.services.errors import NotFoundError, ValidationError
from monitor.database.orm_base import transactional
from monitor import snapshot_service


def _with_plan_name(plan: dict) -> dict:
    item = db.get_etf_info(plan["code"])
    plan["name"] = item.name if item else plan["code"]
    return plan


def _shift_month(value: _date, offset: int) -> _date:
    """Return the first day of the month ``offset`` months from value."""
    index = value.year * 12 + value.month - 1 + offset
    return _date(index // 12, index % 12 + 1, 1)


def get_plan_overview(months: int, user_id: int) -> dict:
    """计划页的服务端权威汇总。

    执行率只统计已经结算且需要用户执行的周期；规则等待和未来实例不进入
    分母。客户端不应再通过下载全部执行实例自行推导这些口径。
    """
    from monitor import plan_execution_service as execution_service

    today = _date.today()
    first_month = _shift_month(today.replace(day=1), -(months - 1))
    trend_end = today.isoformat()
    execution_service.generate_execution_instances(
        user_id, first_month.isoformat(), trend_end)
    execution_service.refresh_execution_statuses(
        user_id, start=first_month.isoformat(), end=trend_end)
    executions = execution_service.list_execution_instances(
        user_id, start=first_month.isoformat(), end=trend_end)

    plans = db.get_investment_plans(user_id=user_id)
    active = [row for row in plans if row.get("status") == "active"]
    paused = [row for row in plans if row.get("status") == "paused"]
    ended = [row for row in plans if row.get("status") in {"ended", "disabled"}]
    weekly_amount = sum(
        float(row.get("amount") or 0) for row in active
        if row.get("frequency") == "weekly")
    monthly_amount = sum(
        float(row.get("amount") or 0) for row in active
        if row.get("frequency") == "monthly")

    accountable_statuses = {"completed", "missed", "skipped"}
    settled = [row for row in executions
               if row.get("status") in accountable_statuses]
    completed = [row for row in settled if row.get("status") == "completed"]
    execution_rate = (
        round(len(completed) / len(settled), 4) if settled else None)

    current_prefix = today.strftime("%Y-%m")
    current_rows = [row for row in executions
                    if str(row.get("scheduled_date", "")).startswith(current_prefix)
                    and row.get("status") != "not_started"]
    current_settled = [row for row in current_rows
                       if row.get("status") in accountable_statuses]

    trend = []
    for offset in range(months):
        month_start = _shift_month(first_month, offset)
        period = month_start.strftime("%Y-%m")
        rows = [row for row in executions
                if str(row.get("scheduled_date", "")).startswith(period)]
        month_settled = [row for row in rows
                         if row.get("status") in accountable_statuses]
        trend.append({
            "period": period,
            "planned_amount": round(sum(
                float(row.get("planned_amount") or 0) for row in rows), 2),
            "actual_amount": round(sum(
                float(row.get("actual_amount") or 0) for row in rows), 2),
            "scheduled_count": len(rows),
            "completed_count": sum(
                row.get("status") == "completed" for row in rows),
            "execution_rate": (
                round(sum(row.get("status") == "completed" for row in month_settled)
                      / len(month_settled), 4)
                if month_settled else None
            ),
        })

    missed_count = sum(row.get("status") == "missed" for row in executions)
    health = ("attention" if missed_count else
              "normal" if active else
              "paused" if paused else "empty")
    return {
        "as_of": today.isoformat(),
        "plan_counts": {
            "total": len(plans),
            "active": len(active),
            "paused": len(paused),
            "ended": len(ended),
            # 兼容旧版客户端一个发布周期；新客户端只读取 ended。
            "disabled": len(ended),
        },
        "contribution": {
            "weekly_base_amount": round(weekly_amount, 2),
            "monthly_base_amount": round(monthly_amount, 2),
            "estimated_monthly_amount": round(
                weekly_amount * 52 / 12 + monthly_amount, 2),
        },
        "current_month": {
            "period": current_prefix,
            "scheduled_count": len(current_rows),
            "settled_count": len(current_settled),
            "completed_count": sum(
                row.get("status") == "completed" for row in current_rows),
            "pending_count": sum(
                row.get("status") == "pending" for row in current_rows),
        },
        "execution": {
            "settled_count": len(settled),
            "completed_count": len(completed),
            "missed_count": missed_count,
            "skipped_count": sum(
                row.get("status") == "skipped" for row in settled),
            "waited_count": sum(
                row.get("status") == "waited" for row in executions),
            "execution_rate": execution_rate,
        },
        "health_status": health,
        "monthly_trend": trend,
        "data_status": "ready" if plans else "empty",
    }


def list_plans(user_id: int) -> dict:
    from monitor.strategy import cash_defense
    from monitor.discipline import is_plan_due_on
    from monitor import plan_execution_service as execution_service

    today = _date.today()
    plans = db.get_investment_plans(user_id=user_id)
    names = {item.code: item.name for item in db.all_etf_info()}
    first_dates = execution_service.first_execution_dates(user_id)
    for plan in plans:
        plan["name"] = names.get(plan["code"], plan["code"])
        plan["can_checkin_today"] = is_plan_due_on(plan, today)
        if plan.get("status") == "active":
            dates = execution_service.scheduled_dates(
                plan, today, today + timedelta(days=370))
            next_date = next((value for value in dates if value >= today), None)
        else:
            next_date = None
        plan["next_investment_date"] = (
            next_date.isoformat() if next_date else None)
        plan["next_investment_weekday_label"] = (
            f"周{'一二三四五六日'[next_date.weekday()]}" if next_date else None)
        first_date = first_dates.get(plan["code"])
        plan["first_execution_date"] = first_date.isoformat() if first_date else None
    return {
        "plans": plans,
        "suggested_monthly": cash_defense.suggested_monthly_invest(),
    }


@transactional
def _set_plan_core(body: PlanIn, user_id: int) -> dict:
    db.set_investment_plan(body.code, body.frequency, body.amount,
                           body.boost_ratio, body.weekday, body.status,
                           body.start_date, user_id)
    from monitor.instrument_service import instrument_id_for_code
    from monitor.watchlist_repository import ensure_active
    instrument_id = instrument_id_for_code(body.code)
    relation = ensure_active(user_id, instrument_id)
    result = _with_plan_name(db.get_investment_plan(body.code, user_id))
    result["watchlist"] = {
        "status": "active", "created": relation["created"],
        "restored": relation["restored"],
    }
    return result


def set_plan(body: PlanIn, user_id: int) -> dict:
    """提交计划核心事务后再调度行情，外围失败不会回滚用户计划。"""
    result = _set_plan_core(body, user_id)
    snapshot_service.invalidate_dashboard(user_id)
    if body.status == "active":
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


def create_plan(body: PlanIn, user_id: int) -> dict:
    """只创建新计划；已有相同 ETF 计划时禁止由新增入口静默覆盖。"""
    existing = db.get_investment_plan(body.code, user_id)
    if existing is not None:
        status = existing.get("status") or "active"
        labels = {"active": "执行中", "paused": "已暂停", "ended": "已结束"}
        raise ValidationError(
            f"该 ETF 已有{labels.get(status, status)}计划，请前往原计划修改或恢复"
        )
    return set_plan(body, user_id)


def update_plan(plan_id: int, body: PlanIn, user_id: int) -> dict:
    """从详情页修改现有计划，不允许借此更换 ETF 标的。"""
    existing = db.get_investment_plan_by_id(plan_id, user_id)
    if existing is None:
        raise NotFoundError("投资计划不存在")
    if existing.get("code") != body.code:
        raise ValidationError("不能修改投资计划的 ETF 标的")
    return set_plan(body, user_id)


@transactional
def set_plan_status_by_id(plan_id: int, body: PlanStatusIn,
                          user_id: int) -> dict:
    row = db.set_investment_plan_status_by_id(user_id, plan_id, body.status)
    if row is None:
        raise NotFoundError("投资计划不存在")
    snapshot_service.invalidate_dashboard(user_id)
    return _with_plan_name(row)


@transactional
def end_plan_by_id(plan_id: int, user_id: int) -> dict:
    row = db.set_investment_plan_status_by_id(user_id, plan_id, "ended")
    if row is None:
        raise NotFoundError("投资计划不存在")
    snapshot_service.invalidate_dashboard(user_id)
    return {
        "id": plan_id, "status": "ended",
        "note": "计划已结束，计划身份、执行记录、交易和持仓历史已保留",
    }


def list_plan_executions(
    user_id: int,
    start: str | None = None,
    end: str | None = None,
    code: str | None = None,
    status: str | None = None,
) -> list[dict]:
    """执行实例展示接口；默认返回年初至今，并附带每个实例的关联交易。"""
    from dataclasses import asdict
    from monitor import plan_execution_service as execution_service

    today = _date.today()
    start = start or f"{today.year}-01-01"
    end = end or today.strftime("%Y-%m-%d")
    execution_service.generate_execution_instances(user_id, start, end)
    execution_service.refresh_execution_statuses(user_id, start=start, end=end)
    executions = execution_service.list_execution_instances(
        user_id, start=start, end=end, code=code, status=status)
    trades_by_execution: dict[int, list[dict]] = {}
    for trade in db.get_trades(user_id, code=code):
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
