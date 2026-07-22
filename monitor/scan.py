"""
每日扫描编排（Daily Scan）

两种扫描流程，职责分开：

  run_scan()          完整扫描（10:00 / 14:30）：
      1. 拉实时快照（场内价 + IOPV），关注列表 ∪ 已持仓
      2. 每只 ETF 只加载一次历史日线，算 52周/60d/120d/250d 位置 + RSI；QDII 再算溢价
      3. 纪律检查（追高 / 恐慌机会）
      4. 资产计算（市值/盈亏/仓位）→ 现金防线 + 目标配置偏离
      5. 定投计划（正常 / 加码）
      6. 落库每日结论（daily_position_report / range_metrics / premium_history）
         + 市场整体状态（market_state_daily）
      7. 信号降噪后经 Telegram 推送

  run_overnight_scan() 隔夜外盘参考（23:30）：
      只抓 QQQ/SPY 隔夜涨跌，落 overnight_reference，不重复写当天的场内价结论
      （A股已收盘，场内价不会变，抓了也没意义）。

被 monitor.py（手动/cron 单次）与 scheduler.py（定时）复用。
"""
from __future__ import annotations

import logging
from datetime import date

from monitor import config, database as db, daily_report, premium_monitor
from monitor.fetch import get_realtime_snapshot
from monitor.strategy.premium import evaluate_premium
from monitor.strategy.drawdown import evaluate_drawdown
from monitor.strategy import discipline as disc
from monitor.strategy import cash_defense, allocation, dca_plan

logger = logging.getLogger(__name__)

# 各类信号的通知级别（只有 WARNING/CRITICAL 会实际推送）
_NOTIFY_LEVEL = {
    ("premium", "strong"): "CRITICAL",
    ("premium", "red"): "WARNING",
    ("drawdown", "opportunity"): "WARNING",
    ("drawdown", "extreme"): "WARNING",
    ("discipline", "chase_high"): "WARNING",
    ("discipline", "panic_opportunity"): "WARNING",
    ("cash", "red"): "CRITICAL",
    ("cash_plan", "insufficient"): "WARNING",
    ("allocation", "over"): "WARNING",
}


def run_scan(codes: list[str] | None = None, record: bool = True,
             notify: bool = True) -> dict:
    """执行一次完整扫描，返回结构化结果（见模块文档）。"""
    # 关注列表/策略参数/定投计划现在都在 DB 里，即使 --no-record 也要先确保表存在，
    # 建表是幂等的 CREATE TABLE IF NOT EXISTS + 种子数据，不等于"写交易数据"。
    db.init_db()

    watch_codes = codes or db.watchlist_codes()
    today = date.today().strftime("%Y-%m-%d")

    # 已持仓但不在关注列表里的代码也要取价，才能算对总资产
    held = [p.code for p in db.get_positions(nonzero=True)]
    all_codes = list(dict.fromkeys(watch_codes + held))

    logger.info("%s 开始扫描 %d 只关注 + %d 只持仓", today, len(watch_codes), len(held))
    snapshots = get_realtime_snapshot(all_codes)
    prices = {c: v["price"] for c, v in snapshots.items() if v.get("price") is not None}

    name_by_code = {e.code: e.name for e in db.all_etf_info()}
    for c in watch_codes:
        name_by_code.setdefault(c, db.get_watch_item(c)["name"])

    items: list[dict] = []
    signals: list[dict] = []
    zone_by_code: dict[str, str] = {}          # 回撤 zone（dca_plan 加码用，与 position_zone 是两回事）
    opportunity_codes: set[str] = set()
    daily_rows: list[dict] = []                 # 本轮所有 daily_position_report 行，供市场整体状态统计

    # ── 逐只：回撤 / 位置 / RSI / 纪律 / 溢价 / 每日结论 ──
    for code in watch_codes:
        watch = db.get_watch_item(code)
        name = name_by_code.get(code, code)
        snap = snapshots.get(code, {})
        rt_price = snap.get("price")

        df = _load_history(code)
        drawdown = evaluate_drawdown(code, current_price=rt_price, df=df)
        rsi = disc.compute_rsi(df) if df is not None else None
        discipline = disc.check_discipline(drawdown.get("pct_from_high"), rsi)

        premium = None
        if watch["qdii"]:
            premium = evaluate_premium(snap) if snap else \
                {"level": "unknown", "emoji": "⚪", "label": "无数据",
                 "action": "未取到实时快照", "premium_pct": None,
                 "price": None, "iopv": None}

        if not drawdown.get("error"):
            zone_by_code[code] = drawdown["zone"]
            if drawdown["zone"] in ("opportunity", "extreme"):
                opportunity_codes.add(code)

        # 每日结论（position_zone / attention_level / 估值），price_status 内部处理缺价
        report_row = daily_report.build_row(today, code, name, rt_price, drawdown, premium)
        range_rows = daily_report.build_range_metric_rows(today, code, df)
        status_card = daily_report.build_status_card(report_row, premium, rsi)

        item = {"code": code, "name": name, "region": watch["region"],
                "qdii": watch["qdii"], "snapshot": snap, "rsi": rsi,
                "premium": premium, "drawdown": drawdown, "discipline": discipline,
                "report_row": report_row, "status_card": status_card}
        items.append(item)
        daily_rows.append(report_row)

        if record:
            db.record_price(today, code, snap.get("price"), drawdown.get("pct_from_high"))
            daily_report.persist(report_row, range_rows)
            if premium is not None:
                premium_monitor.record(today, code, premium)

        signals.extend(_item_signals(item, premium, record))

    if record:
        market_state = daily_report.compute_market_state(daily_rows, today)
        db.upsert_market_state(**market_state)

    # ── 组合层：资产 / 现金防线 / 目标配置偏离 ──
    from monitor.portfolio import asset_calculator as ac
    asset = ac.calculate(prices)
    if record and asset["total_asset"] > 0:
        ac.snapshot(prices, date=today)

    cash = cash_defense.evaluate_cash(asset["cash"], asset["total_asset"])
    if cash.get("level") == "red":
        signals.append(_mk_signal("cash", "red", "现金", cash["cash_ratio"],
                                  f"现金比例 {cash['cash_ratio']}% — {cash['action']}",
                                  record, value=cash["cash_ratio"]))

    # 现金流计划：看未来 N 个月的定投能不能守住安全垫（与上面的当下比例互补）
    cash_plan = cash_defense.evaluate_cash_plan(asset["cash"])
    if cash_plan["status"] == "insufficient":
        signals.append(_mk_signal("cash_plan", "insufficient", "现金流计划", "cash_plan",
                                  f"现金流计划不足 — {cash_plan['action']}",
                                  record, value=cash_plan["remaining_after"]))

    targets = db.all_asset_allocation()
    alloc = allocation.evaluate_allocation(asset, targets, name_by_code, opportunity_codes)
    for a in alloc:
        if a["state"] == "over":
            signals.append(_mk_signal("allocation", "over", a["name"], a["code"],
                                      f"{a['name']} 当前市值 {a['current_market_value']:,.0f} 已超过"
                                      f"最终目标 {a['target_total_amount']:,.0f} — {a['action']}",
                                      record, value=a["target_completion_ratio"]))

    # ── 定投计划 + 投资纪律 ──
    plan = dca_plan.build_plan(zone_by_code, name_by_code)

    from monitor import discipline as disc_stats
    discipline_stats = disc_stats.compute_discipline(period="ytd")

    result = {"as_of": today, "items": items, "asset": asset, "cash": cash,
              "cash_plan": cash_plan, "allocation": alloc, "dca_plan": plan,
              "discipline": discipline_stats, "signals": signals}

    logger.info("扫描完成，触发 %d 条信号", len(signals))
    if notify:
        _push(result)
    return result


def run_overnight_scan(codes: tuple[str, ...] = ("QQQ", "SPY")) -> dict:
    """隔夜外盘参考：抓美股基准指数当天涨跌，落 overnight_reference，供次日早盘参考。"""
    from datetime import timedelta
    from src.data_loader import get_data

    today = date.today().strftime("%Y-%m-%d")
    start = (date.today() - timedelta(days=14)).strftime("%Y-%m-%d")

    out = {}
    for benchmark in codes:
        try:
            df = get_data(benchmark, start, today)
            if df is None or len(df) < 2:
                continue
            prev_close, last_close = float(df["Close"].iloc[-2]), float(df["Close"].iloc[-1])
            change_pct = round((last_close / prev_close - 1) * 100, 2)
        except Exception as e:  # noqa: BLE001
            logger.exception("隔夜参考 %s 获取失败", benchmark)
            continue
        db.upsert_overnight_reference(today, benchmark, change_pct)
        out[benchmark] = change_pct
        logger.info("隔夜参考 %s %+.2f%%", benchmark, change_pct)

    return {"date": today, "changes": out}


# ─────────────────────────── 信号 ──────────────────────────────────

def _item_signals(item: dict, premium: dict | None, record: bool) -> list[dict]:
    """逐只标的的溢价 / 回撤 / 纪律信号。"""
    out = []
    code, name = item["code"], item["name"]

    prem = item["premium"]
    if prem and prem["level"] in ("red", "strong"):
        anomaly = premium_monitor.premium_anomaly(code, prem["premium_pct"])
        extra = f"（近一年均值 {anomaly['avg_pct']}%，异常程度：{anomaly['anomaly']}）" \
            if anomaly["avg_pct"] is not None else ""
        out.append(_mk_signal("premium", prem["level"], name, code,
                              f"{name} 溢价 {prem['premium_pct']:+.2f}%（{prem['label']}）"
                              f"{extra} — {prem['action']}",
                              record, value=prem["premium_pct"]))

    dd = item["drawdown"]
    if not dd.get("error") and dd.get("zone") in config.DRAWDOWN_ALERT_KEYS:
        out.append(_mk_signal("drawdown", dd["zone"], name, code,
                              f"{name} 距 52 周高点 {dd['pct_from_high']:+.1f}%（{dd['label']}）— {dd['action']}",
                              record, value=dd["pct_from_high"]))

    d = item["discipline"]
    if d["state"] in ("chase_high", "panic_opportunity"):
        out.append(_mk_signal("discipline", d["state"], name, code,
                              f"{name} {d['label']}（RSI {d['rsi']}）— {d['action']}",
                              record, value=d["rsi"]))
    return out


def _mk_signal(stype: str, level: str, name: str, code, reason: str,
               record: bool, value: float | None = None) -> dict:
    notify_level = _NOTIFY_LEVEL.get((stype, level), "INFO")
    if record:
        db.record_signal(str(code), stype, level, reason, signal_value=value)
    return {"type": stype, "level": level, "name": name, "code": code,
            "reason": reason, "notify_level": notify_level}


def _push(result: dict) -> None:
    """把需要推送的信号汇总成一条消息，经统一通知接口发出（只发 WARNING+，24小时内已推过的会被降噪掉）。"""
    from monitor.notification import send_notification
    from monitor.notification import service as notif_service

    order = {"CRITICAL": 2, "WARNING": 1, "INFO": 0}
    pushable = [s for s in result["signals"] if order.get(s["notify_level"], 0) >= 1]
    pushable = notif_service.filter_notifiable(pushable)
    if not pushable:
        return

    top = "CRITICAL" if any(s["notify_level"] == "CRITICAL" for s in pushable) else "WARNING"
    lines = [f"🛡️ ETF 监控提醒  {result['as_of']}", ""]
    lines += [f"• {s['reason']}" for s in pushable]
    ok = send_notification("\n".join(lines), level=top)
    if ok:
        notif_service.mark_sent(pushable)


def _load_history(code: str):
    """加载历史日线（带缓存/重试）；失败返回 None，让回撤/RSI 优雅降级。"""
    from datetime import date as _date
    from src.data_loader import get_data
    try:
        return get_data(code, config.DEFAULT_START, _date.today().strftime("%Y-%m-%d"))
    except SystemExit:
        return None
    except Exception:  # noqa: BLE001
        return None
