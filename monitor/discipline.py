"""
投资纪律统计（模块5）

长期投资失败大多不是策略问题，而是"跌了不敢买 / 涨了追高 / 中途放弃"——这是行为
风险，比收益数字更值得追踪，也是券商完全不提供的东西。

计算口径：
  计划次数 = investment_plan 的 frequency 在统计区间内应发生的次数
             （weekly → 区间内周数，monthly → 区间内月数）。
             status='disabled' 的标的不计入分母（用户已经明确停掉这只，不是纪律问题）。
  实际次数 = 优先数 trade_logs 里 action='buy' 的次数（模式A 用户可精确计数）；
             该区间内该标的没有任何 trade_logs 时，退回数 dca_checkin 的打卡记录
             （模式B 用户）。这是已知取舍：模式B 的低录入成本换来纪律统计精度下降，
             靠打卡弥补，而不是让统计结果失真或直接报错。

打卡三态的处理（dca_checkin.status）：
  DONE    → 计入完成
  SKIP    → 按建议主动跳过（如溢价过高），**从分母里扣掉**，不算纪律失败
  UNKNOWN → 忘了打卡，既不算完成也不算失败，单独统计成 unknown 计数展示，
             避免把"没记录"直接判成"没执行"。

不建表：单人几年的数据量，全表扫描是毫秒级，预聚合表反而有"和明细对不上账"的风险。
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
        item = {code, frequency, planned, done, skipped, unknown,
                completion_rate, source, rating}
    """
    from monitor import database as db

    start, end = _resolve_period(period, start, end)
    plans = [p for p in db.get_investment_plans() if p.get("status") != "disabled"]
    if code:
        plans = [p for p in plans if p["code"] == code]

    items = []
    for plan in plans:
        items.append(_compute_one(db, plan, start, end))

    planned = sum(i["planned"] for i in items)
    done = sum(i["done"] for i in items)
    skipped = sum(i["skipped"] for i in items)
    unknown = sum(i["unknown"] for i in items)
    rate = round(done / planned, 4) if planned > 0 else None

    return {
        "period": period, "start": start, "end": end,
        "items": items,
        "total": {"planned": planned, "done": done, "skipped": skipped,
                  "unknown": unknown, "completion_rate": rate,
                  "rating": _rate(rate)},
    }


def _compute_one(db, plan: dict, start: str, end: str) -> dict:
    code = plan["code"]
    frequency = plan.get("frequency") or "weekly"

    # 计划生效之前的周次不算进分母：6月才建的计划，不该被"1月以来漏投了20周"倒扣。
    plan_start = plan.get("start_date")
    if plan_start and plan_start > start:
        start = plan_start

    checkins = db.get_checkins(code=code, since=start)
    checkins = [c for c in checkins if c["date"] <= end]
    skipped = sum(1 for c in checkins if c["status"] == "SKIP")
    unknown = sum(1 for c in checkins if c["status"] == "UNKNOWN")

    # 计划次数：区间内应发生的次数，减去主动跳过的（那不是纪律问题）
    expected = _expected_occurrences(frequency, start, end)
    planned = max(expected - skipped, 0)

    # 实际次数：模式A（trade_logs 买入笔数）优先，为空则退回模式B（DONE 打卡数）
    buys = [t for t in db.get_trades(code=code, since=_day_before(start))
            if t.action == "buy" and start <= t.date <= end]
    if buys:
        done, source = len(buys), "trade_logs"
    else:
        done = sum(1 for c in checkins if c["status"] == "DONE")
        source = "dca_checkin" if checkins else "无记录"

    rate = round(done / planned, 4) if planned > 0 else None
    return {"code": code, "frequency": frequency, "effective_start": start,
            "planned": planned, "done": done, "skipped": skipped, "unknown": unknown,
            "completion_rate": rate, "source": source, "rating": _rate(rate)}


# ─────────────────────────── 区间与次数 ────────────────────────────

def _resolve_period(period: str, start: str | None, end: str | None) -> tuple[str, str]:
    today = _date.today()
    if period == "custom" and start and end:
        return start, end
    if period == "3m":
        return (today - timedelta(days=90)).strftime("%Y-%m-%d"), today.strftime("%Y-%m-%d")
    # 默认 ytd
    return f"{today.year}-01-01", today.strftime("%Y-%m-%d")


def _expected_occurrences(frequency: str, start: str, end: str) -> int:
    s = datetime.strptime(start, "%Y-%m-%d").date()
    e = datetime.strptime(end, "%Y-%m-%d").date()
    if e < s:
        return 0
    days = (e - s).days + 1
    if frequency == "monthly":
        return max(round(days / 30.44), 0)
    return max(days // 7, 0)   # weekly


def _day_before(date: str) -> str:
    d = datetime.strptime(date, "%Y-%m-%d").date() - timedelta(days=1)
    return d.strftime("%Y-%m-%d")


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
    if t["planned"] == 0:
        return "• 暂无有效定投计划，纪律统计跳过。"

    rate_txt = f"{t['completion_rate']*100:.0f}%" if t["completion_rate"] is not None else "—"
    # 各计划生效日可能晚于统计区间起点，展示实际起算日，避免"分母怎么算出来的"看不懂
    starts = {i["effective_start"] for i in d["items"] if i["planned"] > 0}
    shown_start = min(starts) if starts else d["start"]
    lines = [f"• 定投执行率（{shown_start} ~ {d['end']}）："
             f"{t['done']}/{t['planned']} = {rate_txt}（{t['rating']}）"]
    if shown_start > d["start"]:
        lines.append(f"  （统计区间自 {d['start']} 起，但计划生效日更晚，分母只算生效后的周次）")
    if t["skipped"]:
        lines.append(f"  其中 {t['skipped']} 次按建议主动跳过，已从计划次数中扣除")
    if t["unknown"]:
        lines.append(f"  另有 {t['unknown']} 次未标记状态（待确认，不计入失败）")
    return "\n".join(lines)
