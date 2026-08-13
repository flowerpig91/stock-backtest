"""
投资纪律统计（模块5）

长期投资失败大多不是策略问题，而是"跌了不敢买 / 涨了追高 / 中途放弃"——这是行为
风险，比收益数字更值得追踪，也是券商完全不提供的东西。

Phase 1 计算口径：
  计划事实 = plan_execution（一行代表一个计划周期，不是一笔交易）
  完成次数 = status='completed' 的实例数
  实际金额 = 实例 actual_amount 之和

trade_logs 只通过 plan_execution_id 汇总进实例，不再直接按 buy 行数计算纪律。
旧 API 字段继续保留，供现有前端兼容；新增字段表达真实实例数和金额。
"""
from __future__ import annotations

import calendar
from datetime import date as _date, datetime, timedelta

_RATING_BANDS = [(0.9, "优秀"), (0.7, "良好"), (0.5, "一般")]  # 低于最后一档 → "需改进"
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def is_plan_due_on(plan: dict, target: _date) -> bool:
    """判断某计划在指定日期是否应执行，供仪表盘和打卡校验共用。

    周计划按 weekday；月计划以 start_date 的日号为执行日。遇到短月份时，
    29/30/31 日计划顺延规则采用该月最后一天，避免某个月完全无法执行。
    """
    if plan.get("status") != "active":
        return False
    start_text = plan.get("start_date")
    if start_text:
        try:
            start = datetime.strptime(start_text, "%Y-%m-%d").date()
        except ValueError:
            return False
        if target < start:
            return False
    else:
        start = target

    if plan.get("frequency") == "monthly":
        due_day = min(start.day, calendar.monthrange(target.year, target.month)[1])
        return target.day == due_day
    return _WEEKDAYS[target.weekday()] == (plan.get("weekday") or "mon")


def compute_discipline(code: str | None = None, period: str = "ytd",
                       start: str | None = None, end: str | None = None) -> dict:
    """
    Args:
        code:   指定标的；None 表示汇总全部有计划的标的
        period: "ytd"（年初至今）/ "3m"（近3个月）/ "custom"（用 start/end）
        start, end: period="custom" 时的自定义区间（YYYY-MM-DD）

    Returns:
        {period, start, end, items: [...], total: {...}}
        item 保留旧字段 planned / done / skipped / unknown / completion_rate /
        rating，同时增加实例数、金额和状态计数。
    """
    from monitor import plan_execution_service as execution_service

    start, end = _resolve_period(period, start, end)
    # 幂等补齐区间实例，再按当前日期结算已经超过执行窗口的 pending。
    # 这里不会读取 trade_logs 行数；交易金额只由 execution_service 按关联 ID 汇总。
    execution_service.generate_execution_instances(start, end)
    execution_service.refresh_execution_statuses(start=start, end=end)
    executions = execution_service.list_execution_instances(
        start=start, end=end, code=code)
    # 计划创建不等于正式开始投资。首次有效计划投入之前的实例只用于保留日历，
    # 不进入执行率、错过次数、金额完成率或连续周期。
    executions = [
        row for row in executions
        if row.get("lifecycle_status") != "not_started"
    ]

    grouped: dict[str, list[dict]] = {}
    for execution in executions:
        grouped.setdefault(execution["code"], []).append(execution)
    items = [_compute_one(code_key, rows) for code_key, rows in sorted(grouped.items())]

    total = _summarize(items)

    habit_start, habit_end = _habit_period()
    execution_service.generate_execution_instances(habit_start, habit_end)
    execution_service.refresh_execution_statuses(
        start=habit_start, end=habit_end)
    habit_executions = execution_service.list_execution_instances(
        start=habit_start, end=habit_end, code=code)
    lifetime_executions = execution_service.list_execution_instances(code=code)

    return {
        "period": period, "start": start, "end": end,
        "items": items,
        "total": total,
        "lifetime_completed_count": sum(
            row.get("status") == "completed"
            and row.get("lifecycle_status") != "not_started"
            for row in lifetime_executions
        ),
        "habit_weeks": build_habit_weeks(habit_executions),
    }


def build_habit_weeks(executions: list[dict], today: _date | None = None,
                      weeks: int = 52) -> list[dict]:
    """按周汇总计划纪律，固定返回从旧到新的最近 ``weeks`` 周。

    一周只有在存在已生效的计划实例，且这些实例全部 completed 时点亮。
    not_started 实例仅保留计划日历，不代表用户当时已有应执行计划。
    """
    today = today or _date.today()
    current_week_start = today - timedelta(days=today.weekday())
    first_week_start = current_week_start - timedelta(weeks=weeks - 1)
    statuses_by_week: dict[_date, list[str]] = {}
    for execution in executions:
        if execution.get("lifecycle_status") == "not_started":
            continue
        scheduled = _date.fromisoformat(str(execution["scheduled_date"])[:10])
        week_start = scheduled - timedelta(days=scheduled.weekday())
        if first_week_start <= week_start <= current_week_start:
            statuses_by_week.setdefault(week_start, []).append(
                str(execution.get("status") or "pending"))

    result = []
    for offset in range(weeks):
        week_start = first_week_start + timedelta(weeks=offset)
        statuses = statuses_by_week.get(week_start, [])
        result.append({
            "week_start": week_start.isoformat(),
            "completed": bool(statuses) and all(
                status == "completed" for status in statuses),
        })
    return result


def _habit_period(today: _date | None = None, weeks: int = 52) -> tuple[str, str]:
    today = today or _date.today()
    current_week_start = today - timedelta(days=today.weekday())
    return (
        (current_week_start - timedelta(weeks=weeks - 1)).isoformat(),
        (current_week_start + timedelta(days=6)).isoformat(),
    )


def _compute_one(code: str, executions: list[dict]) -> dict:
    from monitor import plan_execution_service as execution_service

    first_execution = execution_service.first_execution_dates(code).get(code)
    scheduled_count = len(executions)
    completed_count = _count_status(executions, "completed")
    pending = _count_status(executions, "pending")
    waited = _count_status(executions, "waited")
    missed = _count_status(executions, "missed")
    skipped = _count_status(executions, "skipped")

    # pending 尚未到结算时点，waited 是正确等待；二者均不进入执行率分母。
    # skipped 是用户明确跳过的计划事实，进入分母但不算完成。
    planned = completed_count + missed + skipped
    rate = round(completed_count / planned, 4) if planned > 0 else None
    accountable = [
        row for row in executions
        if row["status"] in {"completed", "missed", "skipped"}
    ]
    planned_amount = round(
        sum(float(row["suggested_amount"] or 0.0) for row in accountable), 2)
    actual_amount = round(
        sum(float(row["actual_amount"] or 0.0) for row in accountable), 2)
    amount_rate = (
        round(actual_amount / planned_amount, 4) if planned_amount > 0 else None
    )

    return {
        "code": code,
        "frequency": None,
        "effective_start": first_execution.isoformat() if first_execution else None,
        "first_execution_date": first_execution.isoformat() if first_execution else None,
        # 旧字段兼容
        "planned": planned,
        "done": completed_count,
        "skipped": skipped,
        "unknown": pending,
        "completion_rate": rate,
        "source": "plan_execution",
        "rating": _rate(rate),
        # V2 Phase 1 字段
        "scheduled_count": scheduled_count,
        "completed_count": completed_count,
        "planned_amount": planned_amount,
        "actual_amount": actual_amount,
        "amount_completion_rate": amount_rate,
        "pending": pending,
        "waited": waited,
        "missed": missed,
    }


def _summarize(items: list[dict]) -> dict:
    scheduled_count = sum(item["scheduled_count"] for item in items)
    completed_count = sum(item["completed_count"] for item in items)
    skipped = sum(item["skipped"] for item in items)
    pending = sum(item["pending"] for item in items)
    waited = sum(item["waited"] for item in items)
    missed = sum(item["missed"] for item in items)
    planned = sum(item["planned"] for item in items)
    planned_amount = round(sum(item["planned_amount"] for item in items), 2)
    actual_amount = round(sum(item["actual_amount"] for item in items), 2)
    completion_rate = (
        round(completed_count / planned, 4) if planned > 0 else None
    )
    amount_completion_rate = (
        round(actual_amount / planned_amount, 4) if planned_amount > 0 else None
    )
    return {
        # 旧字段兼容
        "planned": planned,
        "done": completed_count,
        "skipped": skipped,
        "unknown": pending,
        "completion_rate": completion_rate,
        "rating": _rate(completion_rate),
        # V2 Phase 1 字段
        "scheduled_count": scheduled_count,
        "completed_count": completed_count,
        "planned_amount": planned_amount,
        "actual_amount": actual_amount,
        "amount_completion_rate": amount_completion_rate,
        "pending": pending,
        "waited": waited,
        "missed": missed,
    }


def _count_status(executions: list[dict], status: str) -> int:
    return sum(1 for execution in executions if execution["status"] == status)


# ─────────────────────────── 区间与次数 ────────────────────────────

def _resolve_period(period: str, start: str | None, end: str | None) -> tuple[str, str]:
    today = _date.today()
    if period == "custom" and start and end:
        return start, end
    if period == "3m":
        return (today - timedelta(days=90)).strftime("%Y-%m-%d"), today.strftime("%Y-%m-%d")
    # 默认 ytd
    return f"{today.year}-01-01", today.strftime("%Y-%m-%d")


def _rate(rate: float | None) -> str:
    if rate is None:
        return "数据不足"
    for threshold, label in _RATING_BANDS:
        if rate >= threshold:
            return label
    return "需改进"


# ─────────────────────────── 文本输出 ──────────────────────────────

def format_discipline(d: dict) -> str:
    """把纪律统计渲染成摘要文本块。"""
    t = d["total"]
    if t.get("scheduled_count", 0) == 0:
        return "• 暂无有效定投计划，纪律统计跳过。"

    rate_txt = f"{t['completion_rate']*100:.0f}%" if t["completion_rate"] is not None else "待结算"
    # 各计划生效日可能晚于统计区间起点，展示实际起算日，避免"分母怎么算出来的"看不懂
    starts = {i["effective_start"] for i in d["items"] if i["effective_start"]}
    shown_start = min(starts) if starts else d["start"]
    lines = [f"• 定投执行率（{shown_start} ~ {d['end']}）："
             f"{t['done']}/{t['planned']} = {rate_txt}（{t['rating']}）"]
    if shown_start > d["start"]:
        lines.append(f"  （统计区间自 {d['start']} 起，但计划生效日更晚，分母只算生效后的周次）")
    if t["skipped"]:
        lines.append(f"  其中 {t['skipped']} 次主动跳过，已作为计划事实记录")
    if t.get("waited"):
        lines.append(f"  另有 {t['waited']} 次规则等待，不进入执行率分母")
    if t["unknown"]:
        lines.append(f"  另有 {t['unknown']} 次仍在执行窗口内，尚未结算")
    if t.get("planned_amount", 0) > 0:
        amount_rate = t.get("amount_completion_rate")
        amount_text = f"{amount_rate * 100:.0f}%" if amount_rate is not None else "—"
        lines.append(
            f"  资金投入：{t['actual_amount']:,.0f}/{t['planned_amount']:,.0f}"
            f" = {amount_text}"
        )
    return "\n".join(lines)
