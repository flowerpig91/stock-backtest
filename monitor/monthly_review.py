"""
月度投资总结（模块7 复盘中心）

回答四个问题：这个月投了多少、资产变了多少、买了什么、哪只贡献最大/拖累最大，
再附上当月的定投纪律完成度。

数据来源全部是已有事实表，不建表、不预聚合（预测和汇总都不入库）：
  投入   = trade_logs 当月 buy 的实际支出之和（含手续费）
  资产   = portfolio_snapshots 月初/月末对照
  操作   = trade_logs 当月按 code 分组
  贡献   = 月初持仓 + 当月逐笔现金流的持仓损益，见 _attribution()
  纪律   = discipline.compute_discipline(period="custom")

收益归因按资产现金流恒等式计算：月末市值 + 当月卖出净额 - 月初市值 - 当月买入净额。
这样月中买入不会被错误地当成持有了整月，手续费也包含在收益里。
"""
from __future__ import annotations

import calendar
from datetime import date as _date


def build_monthly_review(year: int, month: int) -> dict:
    """
    Returns:
        {year, month, start, end,
         invested, asset_start, asset_end, asset_change, profit,
         trades: [{code, name, buy_amount, buy_shares, sell_amount}, ...],
         attribution: [{code, name, contribution, change_pct}, ...],
         best, worst, discipline}
    """
    from monitor import database as db
    from monitor import discipline as disc

    start = f"{year}-{month:02d}-01"
    end = f"{year}-{month:02d}-{calendar.monthrange(year, month)[1]:02d}"
    data_end = min(end, _date.today().isoformat())

    name_by_code = {e.code: e.name for e in db.all_etf_info()}

    # ── 本月操作 / 实际投入 ──
    # 复盘页的“投入”表达投进 ETF 的金额，不是账户充值金额。
    trades = _month_trades(db, start, data_end, name_by_code)
    invested = round(sum(t["buy_amount"] for t in trades), 2)

    # ── 资产：月初取"月首日或之前最近一条"（月初可能不是交易日）──
    snap_start = db.get_snapshot_on_or_before(start)
    snaps = db.get_snapshots_range(start, data_end)
    snap_end = snaps[-1] if snaps else None

    asset_start = snap_start.total_asset if snap_start else None
    today = _date.today()
    if year == today.year and month == today.month:
        # 当前月必须和首页使用相同的即时口径，不能读取可能已经过期的月内快照。
        from monitor.portfolio import asset_calculator as ac
        current_asset = ac.calculate_from_stored_prices(today.strftime("%Y-%m-%d"))
        asset_end = current_asset["total_asset"]
        asset_end_date = today.strftime("%Y-%m-%d")
    else:
        asset_end = snap_end.total_asset if snap_end else None
        asset_end_date = snap_end.date if snap_end else None
    asset_change = (round(asset_end - asset_start, 2)
                    if asset_start is not None and asset_end is not None else None)
    # ── 贡献归因 ──
    attribution = _attribution(db, start, data_end, name_by_code)
    ranked = [a for a in attribution if a["contribution"] is not None]
    ranked.sort(key=lambda x: x["contribution"], reverse=True)
    best = ranked[0] if ranked else None
    worst = ranked[-1] if len(ranked) > 1 else None

    # 投资收益优先使用逐标的现金流归因，避免资产快照与初始入金不在同一口径时，
    # 把账户初始化金额误认为收益。没有足够行情时不展示一个误导性的数字。
    complete = bool(attribution) and all(a["contribution"] is not None for a in attribution)
    profit = round(sum(a["contribution"] for a in attribution), 2) if complete else None
    profit_note = ("按月初持仓及当月逐笔买卖计算，已包含交易手续费"
                   if complete else "缺少该月持仓或价格记录，暂无法准确计算")

    # ── 纪律 ──
    discipline = disc.compute_discipline(period="custom", start=start, end=data_end)
    cash_flow = _cash_flow(db, start, data_end)
    recommendation_feedback = _recommendation_feedback(db, start, data_end)
    from monitor import funding_capacity
    funding_status = funding_capacity.build_funding_status(
        period=f"{year}-{month:02d}",
        as_of=_date.fromisoformat(data_end),
        history_months=12,
    )
    investment_capacity = _legacy_investment_capacity(funding_status)

    return {
        "year": year, "month": month, "start": start, "end": end,
        "invested": invested,
        "asset_start": asset_start, "asset_end": asset_end,
        "asset_end_date": asset_end_date,
        "asset_change": asset_change, "profit": profit,
        "profit_note": profit_note,
        "trades": trades, "attribution": attribution,
        "best": best, "worst": worst, "discipline": discipline,
        "cash_flow": cash_flow,
        "funding_status": funding_status,
        "investment_capacity": investment_capacity,
        "recommendation_feedback": recommendation_feedback,
        "investment_budget": funding_status["monthly_budget"],
        "investment_capacity_trend": (
            funding_status["historical_reference"]["trend"]),
    }


def _recommendation_feedback(db, start: str, end: str) -> dict:
    from monitor import plan_execution_service as execution_service

    rows = execution_service.list_execution_instances(start=start, end=end)
    advised = [
        row for row in rows
        if row.get("advice_generated_at")
        and row.get("lifecycle_status") != "not_started"
    ]
    executed = [
        row for row in rows
        if row.get("lifecycle_status") != "not_started"
    ]
    planned = round(sum(
        float(row.get("planned_amount") or 0.0) for row in advised), 2)
    rule = round(sum(
        float(row.get("rule_suggested_amount") or 0.0) for row in advised), 2)
    suggested = round(sum(
        float(row.get("suggested_amount") or 0.0) for row in advised), 2)
    advised_actual = round(sum(
        float(row.get("actual_amount") or 0.0) for row in advised), 2)
    actual = round(sum(
        float(row.get("actual_amount") or 0.0) for row in executed), 2)
    manual = round(sum(
        float(trade.net_amount or 0.0)
        for trade in db.get_trades()
        if start <= trade.date <= end
        and trade.action == "buy"
        and trade.execution_type == "manual_buy"
    ), 2)
    return {
        "planned_amount": planned,
        "rule_suggested_amount": rule,
        "suggested_amount": suggested,
        "actual_amount": actual,
        "advised_actual_amount": advised_actual,
        "extra_amount": round(max(0.0, advised_actual - suggested), 2),
        "extra_manual_amount": manual,
        "base_execution_rate": (
            round(advised_actual / planned, 4) if planned > 0 else None
        ),
        "suggested_execution_rate": (
            round(advised_actual / suggested, 4) if suggested > 0 else None
        ),
        "execution_count": len(advised),
        "snapshot_available": bool(advised),
    }


def _cash_flow(db, start: str, end: str) -> dict:
    """用现有现金台账和交易流水还原当月资金流，不新增资金事实。

    balance 是按录入顺序形成的缓存；历史补录可能改变日期顺序，因此期初和期末
    统一按 amount 累计。投资支出从 trade_logs 读取，只展示一次。
    """
    all_funds = db.get_account_funds()
    month_funds = [
        row for row in all_funds if start <= row["date"] <= end
    ]
    opening_rows = [
        row for row in month_funds
        if _is_opening_cash(row)
    ]
    begin_cash = round(sum(
        _number(row.get("amount"))
        for row in all_funds if row["date"] < start
    ) + sum(_number(row.get("amount")) for row in opening_rows), 2)
    end_cash = round(sum(
        _number(row.get("amount"))
        for row in all_funds if row["date"] <= end
    ), 2)

    income_types = {"deposit", "income", "transfer_in"}
    income_rows = [
        row for row in month_funds
        if row.get("change_type") in income_types
        and _number(row.get("amount")) > 0
        and not _is_opening_cash(row)
    ]
    income = round(sum(_number(row["amount"]) for row in income_rows), 2)
    month_trades = [
        trade for trade in db.get_trades()
        if start <= trade.date <= end
    ]
    investment_outflow = round(sum(
        _number(trade.net_amount)
        for trade in month_trades if trade.action == "buy"
    ), 2)
    sale_proceeds = round(sum(
        _number(trade.net_amount)
        for trade in month_trades if trade.action == "sell"
    ), 2)
    other_outflow = round(-sum(
        min(0.0, _number(row.get("amount")))
        for row in month_funds
        if row.get("change_type") not in {"buy"}
    ), 2)
    other_inflow = round(sum(
        max(0.0, _number(row.get("amount")))
        for row in month_funds
        if row.get("change_type") not in income_types | {"sell"}
        and not _is_opening_cash(row)
    ), 2)
    sources: dict[tuple[str, str], float] = {}
    if begin_cash:
        sources[("historical_cash", "历史现金")] = begin_cash
    type_labels = {
        "deposit": "其他入金",
        "income": "收入",
        "transfer_in": "账户转入",
    }
    for row in income_rows:
        source_type = row.get("change_type") or "deposit"
        # 用户填写的备注是目前唯一可用的来源说明；没有备注时不强行猜测。
        note = (row.get("note") or "").strip()
        source_name = (
            type_labels.get(source_type, "其他入金")
            if note in {"", "入金"} else note
        )
        key = (source_type, source_name)
        sources[key] = sources.get(key, 0.0) + _number(row["amount"])

    change = round(end_cash - begin_cash, 2)
    explained_change = round(
        income + sale_proceeds + other_inflow
        - investment_outflow - other_outflow, 2)
    return {
        "begin_cash": begin_cash,
        "income": income,
        "investment_outflow": investment_outflow,
        "sale_proceeds": sale_proceeds,
        "other_inflow": other_inflow,
        "other_outflow": other_outflow,
        "end_cash": end_cash,
        "change": change,
        # 卖出、出金、分红等也会改变现金；单列差额可避免把它们误称为收入或投入。
        "other_change": round(change - explained_change, 2),
        "reconciliation_difference": round(change - explained_change, 2),
        "sources": [
            {
                "type": source_type,
                "name": name,
                "amount": round(amount, 2),
            }
            for (source_type, name), amount in sorted(
                sources.items(), key=lambda item: item[1], reverse=True
            )
        ],
        "start": start,
        "end": end,
    }


def _investment_capacity(db, horizon_months: int = 6) -> dict:
    """旧调用兼容；资金口径由 funding_capacity 统一生成。"""
    from monitor import funding_capacity

    status = funding_capacity.build_funding_status()
    return _legacy_investment_capacity(status)


def _legacy_investment_capacity(status: dict) -> dict:
    """将统一结构映射为旧月报字段，不重新计算任何资金指标。"""
    reserve = status["cash_reserve"]
    demand = status["plan_demand"]
    return {
        "cash": reserve["current_cash"],
        "min_cash": reserve["min_cash"],
        "available_cash": reserve["available_cash"],
        "future_plan": demand["monthly_amount"],
        "horizon_months": reserve["horizon_months"],
        "monthly_average_plan": demand["monthly_amount"],
        "coverage_month": reserve["static_coverage_months"],
        "status": reserve["cash_reserve_status"],
        "label": reserve["label"],
    }


def _number(value) -> float:
    """兼容早期 SQLite 中以带千分位字符串保存的金额。"""
    if value in (None, ""):
        return 0.0
    if isinstance(value, str):
        value = value.replace(",", "").strip()
    return float(value or 0.0)


def _is_opening_cash(row: dict) -> bool:
    note = (row.get("note") or "").strip()
    return "初始" in note or note == "历史现金"


def _month_trades(db, start: str, end: str, name_by_code: dict) -> list[dict]:
    """当月交易按标的汇总。"""
    agg: dict[str, dict] = {}
    for t in db.get_trades():
        if not (start <= t.date <= end):
            continue
        a = agg.setdefault(t.code, {
            "code": t.code, "name": name_by_code.get(t.code, t.code),
            "buy_amount": 0.0, "buy_shares": 0.0, "sell_amount": 0.0})
        if t.action == "buy":
            a["buy_amount"] += t.net_amount
            a["buy_shares"] += t.shares
        else:
            a["sell_amount"] += t.net_amount
    for a in agg.values():
        a["buy_amount"] = round(a["buy_amount"], 2)
        a["sell_amount"] = round(a["sell_amount"], 2)
    return sorted(agg.values(), key=lambda x: x["buy_amount"], reverse=True)


def _attribution(db, start: str, end: str, name_by_code: dict) -> list[dict]:
    """
    按逐笔现金流计算每只标的当月贡献：
    月末市值 + 卖出净额 - 月初市值 - 买入净额。
    """
    all_trades = db.get_trades()
    codes = sorted({t.code for t in all_trades if t.date <= end})
    out: list[dict] = []
    for code in codes:
        before = [t for t in all_trades if t.code == code and t.date < start]
        current = [t for t in all_trades if t.code == code and start <= t.date <= end]
        opening_shares = sum(t.shares if t.action == "buy" else -t.shares for t in before)
        ending_shares = opening_shares + sum(
            t.shares if t.action == "buy" else -t.shares for t in current)
        if opening_shares <= 0 and not current:
            continue

        p_start = db.get_price_on_or_before(code, start) if opening_shares > 0 else None
        p_end = db.get_price_on_or_before(code, end) if ending_shares > 0 else None
        if (opening_shares > 0 and (p_start is None or p_start <= 0)) or \
                (ending_shares > 0 and (p_end is None or p_end <= 0)):
            out.append({"code": code, "name": name_by_code.get(code, code),
                        "contribution": None, "change_pct": None,
                        "note": "缺少月初/月末价格记录"})
            continue

        buys = sum(t.net_amount for t in current if t.action == "buy")
        sells = sum(t.net_amount for t in current if t.action == "sell")
        opening_value = opening_shares * (p_start or 0)
        ending_value = ending_shares * (p_end or 0)
        contribution = round(ending_value + sells - opening_value - buys, 2)

        if opening_shares > 0 and p_start:
            change_pct = round(((p_end or 0) / p_start - 1) * 100, 2)
        else:
            bought_shares = sum(t.shares for t in current if t.action == "buy")
            avg_buy = (sum(t.gross_amount for t in current if t.action == "buy") /
                       bought_shares) if bought_shares > 0 else None
            change_pct = round(((p_end or 0) / avg_buy - 1) * 100, 2) if avg_buy else None

        out.append({"code": code, "name": name_by_code.get(code, code),
                    "contribution": contribution, "change_pct": change_pct})
    return out


# ─────────────────────────── 文本输出 ──────────────────────────────

def format_monthly_review(r: dict) -> str:
    """渲染成终端/通知可用的文本块。"""
    L = ["=" * 40, f"{r['year']}年{r['month']}月 投资总结", ""]

    L.append(f"本月投入：{_fmt(r['invested'])}")
    if r["asset_end"] is not None:
        L.append(f"月末资产：{_fmt(r['asset_end'])}"
                 + (f"（月初 {_fmt(r['asset_start'])}）" if r["asset_start"] is not None else ""))
    if r["profit"] is not None:
        L.append(f"本月收益：{r['profit']:+,.2f}（已剔除本月新投入）")
    else:
        L.append("本月收益：快照数据不足，无法计算")
    L.append("")

    cash_flow = r.get("cash_flow") or {}
    funding = r.get("funding_status") or {}
    reserve = funding.get("cash_reserve") or {}
    capacity = r.get("investment_capacity") or {}
    L.append("资金流：")
    L.append(
        f"  期初现金 {_fmt(cash_flow.get('begin_cash'))} + "
        f"现金流入 {_fmt(cash_flow.get('income'))} - "
        f"投资投入 {_fmt(cash_flow.get('investment_outflow'))}"
    )
    L.append(
        f"  现金变化 {cash_flow.get('change', 0):+,.2f}，"
        f"期末现金 {_fmt(cash_flow.get('end_cash'))}"
    )
    coverage = reserve.get(
        "static_coverage_months", capacity.get("coverage_month"))
    if coverage is not None:
        L.append(
            f"  静态现金覆盖约 {coverage:g} 个月"
            f"（{reserve.get('label', capacity.get('label', '—'))}，"
            "按active投资计划月需求计算，未计未来入金）"
        )
    L.append("")

    L.append("本月操作：")
    if r["trades"]:
        for t in r["trades"]:
            seg = []
            if t["buy_amount"]:
                seg.append(f"买入 {t['buy_amount']:,.0f}")
            if t["sell_amount"]:
                seg.append(f"卖出 {t['sell_amount']:,.0f}")
            L.append(f"  {t['name']}({t['code']}) {' / '.join(seg)}")
    else:
        L.append("  （无交易记录）")
    L.append("")

    if r["best"]:
        L.append(f"最大贡献：{r['best']['name']} {r['best']['contribution']:+,.0f}"
                 f"（{r['best']['change_pct']:+.1f}%）")
    if r["worst"] and r["worst"] is not r["best"]:
        L.append(f"最大拖累：{r['worst']['name']} {r['worst']['contribution']:+,.0f}"
                 f"（{r['worst']['change_pct']:+.1f}%）")
    L.append("")

    from monitor.discipline import format_discipline
    L.append("纪律：")
    L.append(format_discipline(r["discipline"]))
    L.append("=" * 40)
    return "\n".join(L)


def _fmt(v) -> str:
    return "—" if v is None else f"{v:,.2f}"


def last_month() -> tuple[int, int]:
    """上一个自然月的 (year, month)，供"月初生成上月总结"这类调用。"""
    today = _date.today()
    return (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
