"""
计划执行实例服务（投资纪律 V2 Phase 1）。

职责严格限定为：
1. 按 investment_plan 的真实日历生成 plan_execution；
2. 为 weekly / monthly 计划计算执行窗口；
3. 汇总已关联交易金额并结算 pending / completed / missed；
4. 保留 waited / skipped 状态的存储兼容，但不在 Phase 1 推导市场等待规则。

本模块不创建交易、不修改现金、不重算持仓，也不读取市场信号。
"""
from __future__ import annotations

import calendar
import time
from datetime import date, datetime, timedelta
from threading import RLock
from typing import Iterable

from sqlalchemy.exc import OperationalError

from monitor import database as db


WEEKDAYS = {
    "mon": 0,
    "tue": 1,
    "wed": 2,
    "thu": 3,
    "fri": 4,
    "sat": 5,
    "sun": 6,
}
VALID_ACTIONS = {"base", "enhance", "wait"}
VALID_STATUSES = {
    "not_started", "pending", "completed", "waited", "missed", "skipped"
}
VALID_LIFECYCLE_STATUSES = {"not_started", "active", "finished"}
PLAN_EXECUTION_TYPES = {"scheduled_dca", "enhanced_dca"}
COMPLETION_RATIO = 0.90
_EXECUTION_GENERATION_LOCK = RLock()
_DEADLOCK_RETRY_DELAYS = (0.05, 0.15, 0.35)


def completion_target(instance: dict) -> float:
    """返回判断用户是否完成本期计划所用的金额。

    市场规则可以把建议金额降为 0（暂停/数据不完整），但用户一旦仍按长期计划
    买入，这笔纪律事实应按基础计划金额结算，不能永久停留在 pending。
    """
    suggested = max(0.0, float(instance.get("suggested_amount") or 0.0))
    if suggested > 0:
        return suggested
    return max(0.0, float(instance.get("planned_amount") or 0.0))


def allocate_funding_budgets(
    demands: list[dict],
    available_cash: float,
) -> list[dict]:
    """用一个账户级现金池分配本期预算。

    先按 planned_amount 比例保障规则允许的基础计划，剩余资金再按增强需求比例
    分配。返回新字典，不修改输入；所有预算之和保证不超过 available_cash。
    """
    rows = [dict(item) for item in demands]
    available = round(max(0.0, float(available_cash or 0.0)), 2)
    for row in rows:
        rule = max(0.0, float(row.get("rule_suggested_amount") or 0.0))
        if row.get("max_budget_amount") is not None:
            rule = min(
                rule, max(0.0, float(row.get("max_budget_amount") or 0.0)))
        planned = max(0.0, float(row.get("planned_amount") or 0.0))
        row["_rule"] = rule
        row["_base_need"] = min(rule, planned)
        row["_enhance_need"] = max(0.0, rule - row["_base_need"])
        row["funding_budget_amount"] = 0.0

    base_allocations = _proportional_allocate(
        [row["_base_need"] for row in rows], available)
    for row, amount in zip(rows, base_allocations):
        row["funding_budget_amount"] = amount
    remaining = round(available - sum(base_allocations), 2)

    enhance_allocations = _proportional_allocate(
        [row["_enhance_need"] for row in rows], remaining)
    for row, amount in zip(rows, enhance_allocations):
        budget = round(row["funding_budget_amount"] + amount, 2)
        row["funding_budget_amount"] = budget
        row["suggested_amount"] = round(min(row["_rule"], budget), 2)
        row.pop("_rule", None)
        row.pop("_base_need", None)
        row.pop("_enhance_need", None)
    return rows


def freeze_advice_batch(
    decisions: list[dict],
    capacity: dict,
    generated_at: str | None = None,
    budget_context: dict | None = None,
    user_id: int | None = None,
) -> list[dict]:
    """首次固化一批执行实例的建议；刷新和已关联交易均不能覆盖。"""
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    if not decisions:
        return []
    generated_at = generated_at or _now()
    ids = [int(item["execution_id"]) for item in decisions]
    placeholders = ",".join("?" for _ in ids)
    with db.get_conn() as conn:
        existing = {
            row["id"]: dict(row) for row in conn.execute(
                f"SELECT * FROM plan_execution WHERE user_id=? "
                f"AND id IN ({placeholders})", [user_id, *ids]
            ).fetchall()
        }
        trade_counts = {
            row["plan_execution_id"]: row["count"] for row in conn.execute(
                f"SELECT plan_execution_id,COUNT(*) AS count FROM trade_logs"
                f" WHERE user_id=? AND plan_execution_id IN ({placeholders})"
                " GROUP BY plan_execution_id",
                [user_id, *ids],
            ).fetchall()
        }
        scheduled_dates = {
            row["scheduled_date"] for row in existing.values()
            if row.get("scheduled_date")
        }
        reserved_budget = 0.0
        if scheduled_dates:
            date_placeholders = ",".join("?" for _ in scheduled_dates)
            reserved_budget = float(conn.execute(
                "SELECT COALESCE(SUM(funding_budget_amount),0)"
                " FROM plan_execution"
                f" WHERE user_id=? AND scheduled_date IN ({date_placeholders})"
                " AND advice_generated_at IS NOT NULL",
                [user_id, *scheduled_dates],
            ).fetchone()[0] or 0.0)

    pending = []
    for decision in decisions:
        execution = existing.get(int(decision["execution_id"]))
        if execution is None:
            continue
        if execution.get("advice_generated_at") or trade_counts.get(execution["id"], 0):
            continue
        pending.append({
            **decision,
            "planned_amount": float(execution["planned_amount"] or 0.0),
        })

    if budget_context is not None:
        from monitor import budget_allocator
        pending = budget_allocator.cap_decisions(pending, budget_context)
    remaining_cash = max(
        0.0, float(capacity.get("available_cash") or 0.0) - reserved_budget)
    funding_pool = remaining_cash
    if budget_context is not None:
        funding_pool = min(
            funding_pool, float(budget_context.get("remaining_budget") or 0.0))
    allocated = allocate_funding_budgets(pending, funding_pool)
    with db.get_conn() as conn:
        for item in allocated:
            reason = item.get("advice_reason") or ""
            rule_amount = float(item.get("rule_suggested_amount") or 0.0)
            budget_amount = float(item["funding_budget_amount"] or 0.0)
            if budget_amount + 1e-9 < rule_amount:
                funding_reason = (
                    f"账户可投资现金统一分配后，本期资金预算为"
                    f"{budget_amount:,.0f}元，最终建议按资金上限调整。"
                )
                reason = f"{reason.rstrip('。')}。{funding_reason}" if reason else funding_reason
            conn.execute(
                "UPDATE plan_execution SET "
                "available_cash_snapshot=?,min_cash_snapshot=?,"
                "coverage_month_snapshot=?,capacity_status=?,"
                "funding_budget_amount=?,rule_suggested_amount=?,"
                "suggested_amount=?,action=?,advice_reason=?,"
                "advice_generated_at=?,budget_id=?,updated_at=? "
                "WHERE user_id=? AND id=? AND advice_generated_at IS NULL "
                "AND NOT EXISTS(SELECT 1 FROM trade_logs"
                " WHERE user_id=plan_execution.user_id "
                "AND plan_execution_id=plan_execution.id)",
                (
                    capacity.get("available_cash"),
                    capacity.get("min_cash"),
                    capacity.get("coverage_month"),
                    capacity.get("capacity_status"),
                    item["funding_budget_amount"],
                    item.get("rule_suggested_amount") or 0.0,
                    item["suggested_amount"],
                    item.get("action") or "base",
                    reason,
                    generated_at,
                    budget_context.get("budget_id") if budget_context else None,
                    generated_at,
                    user_id,
                    item["execution_id"],
                ),
            )
    return [
        row for execution_id in ids
        if (row := get_execution_instance(user_id, execution_id)) is not None
    ]


def _proportional_allocate(needs: list[float], available: float) -> list[float]:
    needs = [round(max(0.0, float(value)), 2) for value in needs]
    total = round(sum(needs), 2)
    available = round(max(0.0, float(available)), 2)
    if total <= available:
        return needs
    if total <= 0 or available <= 0:
        return [0.0 for _ in needs]

    raw = [available * need / total for need in needs]
    allocated = [min(need, int(value * 100) / 100) for need, value in zip(needs, raw)]
    cents_left = int(round((available - sum(allocated)) * 100))
    order = sorted(
        range(len(needs)),
        key=lambda index: raw[index] - allocated[index],
        reverse=True,
    )
    for index in order:
        if cents_left <= 0:
            break
        room = int(round((needs[index] - allocated[index]) * 100))
        add = min(room, cents_left)
        allocated[index] += add / 100
        cents_left -= add
    return [round(value, 2) for value in allocated]


def scheduled_dates(plan: dict, start: str | date, end: str | date) -> list[date]:
    """返回计划在闭区间 [start, end] 内的真实执行日期。

    周计划按 weekday 逐周枚举；月计划使用 start_date 的日号，短月份自动取月末。
    计划生效日前不生成实例。缺少或无法解析 start_date 时不猜测执行日。
    """
    range_start = _as_date(start)
    range_end = _as_date(end)
    if range_end < range_start or plan.get("status") != "active":
        return []

    plan_start = _optional_date(plan.get("start_date"))
    if plan_start is None:
        return []
    effective_start = max(range_start, plan_start)
    if effective_start > range_end:
        return []

    frequency = plan.get("frequency") or "weekly"
    if frequency == "weekly":
        weekday = WEEKDAYS.get(plan.get("weekday") or "mon")
        if weekday is None:
            return []
        first = effective_start + timedelta(
            days=(weekday - effective_start.weekday()) % 7
        )
        return list(_date_steps(first, range_end, timedelta(days=7)))

    if frequency == "monthly":
        return _monthly_dates(effective_start, range_end, plan_start.day)

    return []


def execution_window_end(scheduled_date: str | date, frequency: str) -> date:
    """计算执行窗口截止日。

    weekly 是包含执行日在内的 7 个自然日，因此截止到 scheduled_date + 6 天；
    monthly 截止到执行日所在自然月的最后一天。
    """
    scheduled = _as_date(scheduled_date)
    if frequency == "weekly":
        return scheduled + timedelta(days=6)
    if frequency == "monthly":
        last_day = calendar.monthrange(scheduled.year, scheduled.month)[1]
        return scheduled.replace(day=last_day)
    raise ValueError(f"不支持的计划频率：{frequency}")


def generate_execution_instances(user_id: int | str | date,
                                 start: str | date | None = None,
                                 end: str | date | None = None) -> list[dict]:
    """为区间内所有 active 计划幂等生成执行实例并返回区间实例。

    这里故意不使用 get_investment_plans(active_only=True)，因为旧查询会包含 paused。
    Phase 1 必须严格筛选 status='active'。实例只固化基础金额，市场增强/等待属于 Phase 2。
    """
    if end is None:
        user_id, start, end = None, user_id, start
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id if isinstance(user_id, int) else None)
    range_start = _as_date(start)
    range_end = _as_date(end)
    if range_end < range_start:
        return []

    # Dashboard、计划页和后台调度都可能同时补齐同一批执行实例。MySQL 即使使用
    # INSERT IGNORE，在不同索引访问顺序下仍可能互相等待并报 1213。单进程先串行，
    # 同时保留死锁重试以应对多进程或外部维护任务。
    with _EXECUTION_GENERATION_LOCK:
        _generate_with_deadlock_retry(user_id, range_start, range_end)

    reconcile_execution_lifecycles(user_id)
    return list_execution_instances(user_id, start=range_start, end=range_end)


def _generate_with_deadlock_retry(user_id: int, range_start: date,
                                  range_end: date) -> None:
    for attempt in range(len(_DEADLOCK_RETRY_DELAYS) + 1):
        try:
            _insert_execution_instances(user_id, range_start, range_end)
            return
        except OperationalError as exc:
            if not _is_mysql_deadlock(exc) or attempt >= len(_DEADLOCK_RETRY_DELAYS):
                raise
            time.sleep(_DEADLOCK_RETRY_DELAYS[attempt])


def _insert_execution_instances(user_id: int, range_start: date,
                                range_end: date) -> None:
    plans = [
        plan for plan in db.get_investment_plans(user_id=user_id)
        if plan.get("status") == "active"
    ]
    first_dates = first_execution_dates(user_id)
    now = _now()
    with db.get_conn() as conn:
        for plan in plans:
            amount = float(plan.get("amount") or 0.0)
            if amount <= 0:
                continue
            frequency = plan.get("frequency") or "weekly"
            for scheduled in scheduled_dates(plan, range_start, range_end):
                window_end = execution_window_end(scheduled, frequency)
                first_date = first_dates.get(plan["code"])
                # 执行日到 window_end 是同一个计划周期；首次买入发生在窗口内时，
                # 该周期就是正式开始周期，不能因买入晚于 scheduled_date 而被排除。
                started = first_date is not None and window_end >= first_date
                conn.execute(
                    "INSERT OR IGNORE INTO plan_execution("
                    "plan_id,user_id,instrument_id,code,scheduled_date,window_end,"
                    "planned_amount,suggested_amount,"
                    "action,status,lifecycle_status,actual_amount,execution_note,"
                    "created_at,updated_at"
                    ") VALUES(?,?,?,?,?,?,?,?,'base',?,?,0,'',?,?)",
                    (
                        plan["id"], user_id, plan["instrument_id"], plan["code"],
                        scheduled.isoformat(), window_end.isoformat(),
                        amount, amount, "pending" if started else "not_started",
                        "active" if started else "not_started", now, now,
                    ),
                )


def _is_mysql_deadlock(exc: OperationalError) -> bool:
    original = getattr(exc, "orig", None)
    args = getattr(original, "args", ())
    return bool(args and args[0] in {1205, 1213})


def first_execution_dates(user_id: int | str | None = None,
                          code: str | None = None) -> dict[str, date]:
    """返回每只 ETF 第一次有效计划投资行为的日期。"""
    if isinstance(user_id, str) and code is None:
        user_id, code = None, user_id
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    conditions = [
        "action='buy'",
        "net_amount>0",
        "(execution_type IN ('scheduled_dca','enhanced_dca')"
        " OR plan_execution_id IS NOT NULL)",
    ]
    conditions.append("user_id=?")
    params: list[object] = [user_id]
    if code:
        conditions.append("code=?")
        params.append(code)
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT code,MIN(date) AS first_date FROM trade_logs WHERE "
            + " AND ".join(conditions)
            + " GROUP BY code",
            params,
        ).fetchall()
    return {
        row["code"]: _as_date(row["first_date"])
        for row in rows if row["first_date"]
    }


def reconcile_execution_lifecycles(user_id: int | str | None = None,
                                   code: str | None = None) -> dict[str, str]:
    """以首次有效投入为起点修正生命周期；不修改交易、现金或持仓事实。"""
    if isinstance(user_id, str) and code is None:
        user_id, code = None, user_id
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    first_dates = first_execution_dates(user_id, code)
    conditions = ["user_id=?", "lifecycle_status!='finished'"]
    params: list[object] = [user_id]
    if code:
        conditions.append("code=?")
        params.append(code)
    now = _now()
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT id,code,scheduled_date,window_end,status,lifecycle_status"
            " FROM plan_execution WHERE " + " AND ".join(conditions),
            params,
        ).fetchall()
        for row in rows:
            first_date = first_dates.get(row["code"])
            started = (
                first_date is not None
                and _as_date(row["window_end"]) >= first_date
            )
            lifecycle = "active" if started else "not_started"
            status = row["status"]
            if not started:
                status = "not_started"
            elif status == "not_started":
                status = "pending"
            if status != row["status"] or lifecycle != row["lifecycle_status"]:
                conn.execute(
                    "UPDATE plan_execution"
                    " SET status=?,lifecycle_status=?,updated_at=? WHERE id=?",
                    (status, lifecycle, now, row["id"]),
                )
    return {key: value.isoformat() for key, value in first_dates.items()}


def list_execution_instances(
    user_id: int | None = None, start: str | date | None = None,
    end: str | date | None = None,
    code: str | None = None,
    status: str | None = None,
) -> list[dict]:
    """按执行日期升序查询实例。所有过滤条件均为可选。"""
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    query = "SELECT * FROM plan_execution"
    conditions: list[str] = ["user_id=?"]
    params: list[object] = [user_id]
    if start is not None:
        conditions.append("scheduled_date>=?")
        params.append(_as_date(start).isoformat())
    if end is not None:
        conditions.append("scheduled_date<=?")
        params.append(_as_date(end).isoformat())
    if code:
        conditions.append("code=?")
        params.append(code)
    if status:
        if status not in VALID_STATUSES:
            raise ValueError(f"无效的执行状态：{status}")
        conditions.append("status=?")
        params.append(status)
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    query += " ORDER BY scheduled_date,id"

    with db.get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def get_execution_instance(user_id: int, execution_id: int | None = None) -> dict | None:
    if execution_id is None:
        user_id, execution_id = None, user_id
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM plan_execution WHERE user_id=? AND id=?",
            (user_id, execution_id)
        ).fetchone()
    return dict(row) if row else None


def refresh_execution_status(
    user_id: int,
    execution_id: int | None = None,
    as_of: str | date | None = None,
) -> dict | None:
    """按已关联的买入交易净额刷新一个实例。

    一次实例可关联多笔交易。actual_amount 只统计 scheduled_dca / enhanced_dca
    的真实金额，不封顶；完成状态最多按 100% 展示，超出建议部分单列。
    达到 suggested_amount 的 90% 即 completed；窗口结束仍不足则 missed。
    waited / skipped 是显式终态，Phase 1 不自动生成或覆盖它们。
    """
    if execution_id is None:
        user_id, execution_id = None, user_id
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    instance = get_execution_instance(user_id, execution_id)
    if instance is None:
        return None
    reconcile_execution_lifecycles(user_id, instance["code"])
    instance = get_execution_instance(user_id, execution_id)
    if instance is None:
        return None

    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(net_amount),0) AS amount"
            " FROM trade_logs WHERE user_id=? AND plan_execution_id=? AND action='buy'"
            " AND execution_type IN ('scheduled_dca','enhanced_dca')",
            (user_id, execution_id),
        ).fetchone()
        actual_amount = round(float(row["amount"] or 0.0), 2)
        target = completion_target(instance)

        current_status = instance["status"]
        if instance["lifecycle_status"] == "not_started":
            next_status = "not_started"
        elif current_status in {"waited", "skipped"}:
            next_status = current_status
        else:
            completed = target > 0 and actual_amount + 1e-9 >= target * COMPLETION_RATIO
            if completed:
                next_status = "completed"
            elif _as_date(as_of or date.today()) > _as_date(instance["window_end"]):
                next_status = "missed"
            else:
                next_status = "pending"

        conn.execute(
            "UPDATE plan_execution SET actual_amount=?,status=?,updated_at=? "
            "WHERE user_id=? AND id=?",
            (actual_amount, next_status, _now(), user_id, execution_id),
        )

    return get_execution_instance(user_id, execution_id)


def refresh_execution_statuses(
    user_id: int | None = None,
    start: str | date | None = None,
    end: str | date | None = None,
    as_of: str | date | None = None,
) -> list[dict]:
    """批量刷新指定执行日期区间内的实例。"""
    instances = list_execution_instances(user_id, start=start, end=end)
    refreshed = []
    for instance in instances:
        row = refresh_execution_status(user_id, instance["id"], as_of=as_of)
        if row is not None:
            refreshed.append(row)
    return refreshed


def associate_trade(
    user_id: int,
    trade_id: int,
    plan_execution_id: int | None,
    execution_type: str = "unclassified",
) -> dict:
    """只更新交易的计划关联元数据，不触碰任何交易、现金或持仓事实字段。"""
    if execution_type not in {
        "scheduled_dca", "enhanced_dca", "manual_buy",
        "rebalance", "sell", "unclassified",
    }:
        raise ValueError(f"无效的交易类型：{execution_type}")

    with db.get_conn() as conn:
        trade = conn.execute(
            "SELECT * FROM trade_logs WHERE user_id=? AND id=?", (user_id, trade_id)
        ).fetchone()
        if trade is None:
            raise ValueError(f"交易 {trade_id} 不存在")
        old_execution_id = trade["plan_execution_id"]
        affected_budget_ids: set[int] = set()
        if old_execution_id is not None:
            old_execution = conn.execute(
                "SELECT budget_id FROM plan_execution WHERE user_id=? AND id=?",
                (user_id, old_execution_id),
            ).fetchone()
            if old_execution and old_execution["budget_id"] is not None:
                affected_budget_ids.add(int(old_execution["budget_id"]))

        if plan_execution_id is not None:
            execution = conn.execute(
                "SELECT * FROM plan_execution WHERE user_id=? AND id=?",
                (user_id, plan_execution_id)
            ).fetchone()
            if execution is None:
                raise ValueError(f"计划实例 {plan_execution_id} 不存在")
            if trade["action"] != "buy":
                raise ValueError("只有买入交易可以关联定投计划")
            if execution["code"] != trade["code"]:
                raise ValueError("交易标的与计划实例不一致")
            if (execution.get("instrument_id") is not None
                    and trade.get("instrument_id") is not None
                    and int(execution["instrument_id"]) != int(trade["instrument_id"])):
                raise ValueError("交易 Instrument 与计划实例不一致")
            if execution["budget_id"] is not None:
                affected_budget_ids.add(int(execution["budget_id"]))

        conn.execute(
            "UPDATE trade_logs SET plan_execution_id=?,execution_type=? "
            "WHERE user_id=? AND id=?",
            (plan_execution_id, execution_type, user_id, trade_id),
        )

    for execution_id in {old_execution_id, plan_execution_id} - {None}:
        refresh_execution_status(user_id, int(execution_id))
    if affected_budget_ids:
        from monitor import investment_budget
        for budget_id in affected_budget_ids:
            investment_budget.refresh_actual(budget_id)

    with db.get_conn() as conn:
        updated = conn.execute(
            "SELECT * FROM trade_logs WHERE user_id=? AND id=?", (user_id, trade_id)
        ).fetchone()
    return dict(updated)


def _monthly_dates(start: date, end: date, due_day: int) -> list[date]:
    result: list[date] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        last_day = calendar.monthrange(year, month)[1]
        scheduled = date(year, month, min(due_day, last_day))
        if start <= scheduled <= end:
            result.append(scheduled)
        if month == 12:
            year, month = year + 1, 1
        else:
            month += 1
    return result


def _date_steps(start: date, end: date, step: timedelta) -> Iterable[date]:
    current = start
    while current <= end:
        yield current
        current += step


def _as_date(value: str | date) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.strptime(value, "%Y-%m-%d").date()


def _optional_date(value: str | date | None) -> date | None:
    if value in (None, ""):
        return None
    try:
        return _as_date(value)
    except (TypeError, ValueError):
        return None


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
