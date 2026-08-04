"""Telegram 关注标的跟踪报告。

只聚合现有市场、计划、交易和现金事实，不写库、不生成新的交易信号。
“本轮增强”以当前采用区间的最近高点日期为起点，只统计 enhanced_dca。
"""
from __future__ import annotations

from dataclasses import asdict
from math import ceil

from monitor import database as db

_RANGE_PRIORITY = ("52w", "250d", "120d", "60d")
_TYPE_LABELS = {
    "enhanced_dca": "规则增强",
    "scheduled_dca": "定投执行",
    "manual_buy": "自主买入",
    "rebalance": "调仓",
}


def build_watch_report(
    item: dict,
    *,
    dca_plan: dict | None = None,
    available_cash: float | None = None,
) -> dict:
    """为扫描结果中的单个关注标的生成只读跟踪报告。"""
    code = str(item["code"])
    snapshot = item.get("snapshot") or {}
    price = _number(snapshot.get("price"))
    opportunity = item.get("opportunity") or {}
    ranges = {
        row.get("range_type"): row
        for row in item.get("range_metrics") or []
        if row.get("range_type")
    }
    anchor = next(
        (ranges[key] for key in _RANGE_PRIORITY
         if key in ranges and ranges[key].get("high") is not None),
        {},
    )
    high_price = _number(anchor.get("high"))
    low_price = _number(anchor.get("low"))
    drawdown = _ratio_pct(price, high_price)
    rise_from_low = _ratio_pct(price, low_price)
    high_date = anchor.get("high_date")

    enhanced = [
        asdict(trade) for trade in db.get_trades(code=code)
        if trade.action == "buy"
        and trade.execution_type == "enhanced_dca"
        and (not high_date or trade.date >= high_date)
    ]
    enhanced.sort(key=lambda trade: (trade["date"], trade.get("id") or 0))
    last_add = enhanced[-1] if enhanced else None
    recent_add_amount = round(sum(
        float(trade.get("net_amount") or 0) for trade in enhanced
    ), 2)

    latest_premium = None
    premium_rows = db.get_premium_history(code, days=365) if item.get("qdii") else []
    if premium_rows:
        latest_premium = premium_rows[-1]
    premium_rate = (
        _number((item.get("premium") or {}).get("premium_pct"))
        if item.get("qdii") else None
    )
    if premium_rate is None and latest_premium:
        premium_rate = _number(latest_premium.get("premium_pct"))

    plan = dca_plan or {}
    base_amount = max(0.0, float(plan.get("normal") or 0))
    rule_total = max(base_amount, float(plan.get("amount") or base_amount))
    rule_extra = max(0.0, rule_total - base_amount)
    action = str(opportunity.get("action") or "保持观察")
    enhancement_blocked = any(text in action for text in (
        "暂停场内增强", "暂停场内买入", "不做增强", "现金安全垫不足",
    ))
    remaining_extra = 0.0 if enhancement_blocked else max(
        0.0, rule_extra - recent_add_amount)
    if available_cash is not None:
        remaining_extra = min(remaining_extra, max(0.0, float(available_cash)))
    remaining_extra = round(remaining_extra, 2)

    if enhancement_blocked:
        suggestion = action
    elif remaining_extra > 0:
        suggestion = f"继续基础定投；本轮尚可增强 {remaining_extra:,.0f} 元"
    elif rule_extra > 0 and recent_add_amount > 0:
        suggestion = "本档增强已经执行，继续基础定投并等待下一观察档"
    elif base_amount > 0:
        suggestion = "继续基础定投，本次不额外增强"
    else:
        suggestion = action

    return {
        "symbol": code,
        "name": item.get("name") or code,
        "date": item.get("report_row", {}).get("date"),
        "price": price,
        "change_pct": _number(snapshot.get("change_pct")),
        "range_type": anchor.get("range_type"),
        "high_price": high_price,
        "high_date": high_date,
        "drawdown": drawdown,
        "low_price": low_price,
        "rise_from_low": rise_from_low,
        "premium": premium_rate,
        "premium_percentile": (
            _number(latest_premium.get("percentile_180"))
            if latest_premium else None
        ),
        "recent_add_count": len(enhanced),
        "recent_add_amount": recent_add_amount,
        "last_add_trade": last_add,
        "base_amount": round(base_amount, 2),
        "rule_extra_amount": round(rule_extra, 2),
        "recommended_extra_amount": remaining_extra,
        "suggestion": suggestion,
        "status": _status_label(opportunity),
        "reasons": list(opportunity.get("reasons") or []),
        "risks": list(opportunity.get("risks") or []),
        "next_trigger": _next_trigger(drawdown),
        "range_metrics": list(item.get("range_metrics") or []),
    }


def format_watch_report(report: dict, session: str) -> str:
    """格式化单标的 Telegram 文本。"""
    premium = (
        f"{report['premium']:.2f}%"
        if report.get("premium") is not None else "非QDII / 无需监控"
    )
    percentile = (
        f"{report['premium_percentile']:.0f}%分位"
        if report.get("premium_percentile") is not None else "—"
    )
    lines = [
        "📊 ETF Keep 市场跟踪",
        f"{report.get('date') or '—'} · {session}",
        "",
        f"标的：{report['name']}（{report['symbol']}）",
        "",
        "【市场位置】",
        f"当前价格：{_fmt(report.get('price'))}",
        f"当日涨跌：{_pct(report.get('change_pct'))}",
        f"近期高点：{_fmt(report.get('high_price'))}"
        + (f"（{report['high_date']}）" if report.get("high_date") else ""),
        f"距离近期高点：{_pct(report.get('drawdown'))}",
        f"近期低点：{_fmt(report.get('low_price'))}",
        f"距离低点上涨：{_pct(report.get('rise_from_low'))}",
        f"QDII溢价：{premium}",
        f"历史位置：{percentile}",
        "",
        "【我的执行记录】",
    ]
    if report["recent_add_count"]:
        lines.extend([
            f"本轮已增强：{report['recent_add_count']}次",
            f"累计增强金额：{report['recent_add_amount']:,.0f}元",
        ])
        last = report["last_add_trade"]
        lines.extend([
            "最近一次增强：",
            f"{last['date']}｜{_TYPE_LABELS.get(last['execution_type'], last['execution_type'])}"
            f"｜{float(last['net_amount']):,.0f}元｜成交价 {_fmt(last['price'])}",
        ])
    else:
        lines.append("本轮暂无规则增强记录。")

    lines.extend([
        "",
        "【当前建议】",
        f"当前状态：{report['status']}",
        f"基础定投：{report['base_amount']:,.0f}元",
        f"建议增强：{report['recommended_extra_amount']:,.0f}元",
        f"建议：{report['suggestion']}",
        "",
        "原因：",
    ])
    for text in report["reasons"][:3]:
        lines.append(f"✓ {text}")
    for text in report["risks"][:2]:
        lines.append(f"⚠ {text}")
    if not report["reasons"] and not report["risks"]:
        lines.append("✓ 当前规则没有触发额外调整。")

    lines.extend([
        "",
        "【下一观察】",
        f"若距离高点回撤至 {report['next_trigger']:.0f}%，再重新评估增强。",
        "",
        "这是规则状态跟踪，不是买卖信号。",
    ])
    return "\n".join(lines)


def _status_label(opportunity: dict) -> str:
    level = int(opportunity.get("level") or 0)
    if opportunity.get("risks") and "暂停" in str(opportunity.get("action")):
        return "等待"
    return {3: "三级机会", 2: "二级关注", 1: "一级关注"}.get(
        level, "正常定投")


def _next_trigger(drawdown: float | None) -> float:
    if drawdown is None or drawdown > -5:
        return -5.0
    if drawdown > -10:
        return -10.0
    if drawdown > -20:
        return -20.0
    if drawdown > -30:
        return -30.0
    # 极端区以后不无限制造密集提醒：以下一档约再回撤5个百分点观察。
    return -float(ceil((abs(drawdown) + 5) / 5) * 5)


def _ratio_pct(value: float | None, base: float | None) -> float | None:
    if value is None or base in (None, 0):
        return None
    return round((value / base - 1) * 100, 2)


def _number(value) -> float | None:
    return float(value) if value is not None else None


def _fmt(value) -> str:
    if value is None:
        return "—"
    return f"{float(value):.4f}".rstrip("0").rstrip(".")


def _pct(value) -> str:
    return f"{float(value):+.2f}%" if value is not None else "—"
