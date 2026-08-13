"""
每日扫描编排（Daily Scan）

两种扫描流程，职责分开：

  run_scan()          完整扫描（10:30 / 15:10）：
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
from monitor.strategy.premium import evaluate_premium
from monitor.strategy.drawdown import evaluate_drawdown
from monitor.strategy import discipline as disc
from monitor.strategy import cash_defense, allocation, dca_plan
from monitor.strategy.opportunity_score import evaluate_opportunity
from monitor.strategy.premium_analysis import analyze_code

logger = logging.getLogger(__name__)


def get_realtime_snapshot(codes: list[str]) -> dict[str, dict]:
    """兼容名称：实际只读Query Service，不再访问外部Provider。"""
    from monitor.market_data import market_data_query
    return market_data_query.get_latest_quotes(codes)

# 各类信号的通知级别（只有 WARNING/CRITICAL 会实际推送）
_NOTIFY_LEVEL = {
    ("asset", "opportunity_3"): "CRITICAL",
    ("asset", "opportunity_2"): "WARNING",
    ("asset", "opportunity_1"): "WARNING",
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
             notify: bool = True,
             snapshots: dict[str, dict] | None = None) -> dict:
    """执行一次完整扫描，返回结构化结果（见模块文档）。"""
    # 关注列表/策略参数/定投计划现在都在 DB 里，即使 --no-record 也要先确保表存在，
    # 建表是幂等的 CREATE TABLE IF NOT EXISTS + 种子数据，不等于"写交易数据"。
    db.init_db()

    watch_codes = codes or db.watchlist_codes()
    today = date.today().strftime("%Y-%m-%d")

    # 已持仓但不在关注列表里的代码也要取价，才能算对总资产
    held = db.all_position_codes()
    all_codes = list(dict.fromkeys(watch_codes + held))

    logger.info("%s 开始扫描 %d 只关注 + %d 只持仓", today, len(watch_codes), len(held))
    # 只读内部Query Service；外部Quote/IOPV由Worker在扫描前采集。
    snapshots = snapshots if snapshots is not None else get_realtime_snapshot(all_codes)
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
        range_rows = daily_report.build_range_metric_rows(today, code, df, rt_price)
        status_card = daily_report.build_status_card(report_row, premium, rsi)

        item = {"code": code, "name": name, "region": watch["region"],
                "qdii": watch["qdii"], "snapshot": snap, "rsi": rsi,
                "premium": premium, "drawdown": drawdown, "discipline": discipline,
                "report_row": report_row, "range_metrics": range_rows,
                "status_card": status_card}
        items.append(item)
        daily_rows.append(report_row)

        if record:
            daily_report.persist(report_row, range_rows)
            if premium is not None:
                premium_monitor.record(today, code, premium)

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

    from monitor.services.allocation_service import portfolio_targets
    targets, cash_target = portfolio_targets()
    alloc = allocation.evaluate_allocation(
        asset, targets, name_by_code, opportunity_codes, {
            **db.get_strategy_params("allocation"),
            "cash_target_weight": cash_target * 100.0,
        })
    # 每只 ETF 只形成一条资产级综合信号，合并回撤、仓位、现金与溢价。
    alloc_by_code = {row["code"]: row for row in alloc}
    cash_status = {"red": "insufficient", "yellow": "tight", "normal": "sufficient",
                   "green": "abundant"}.get(cash.get("level"), "unknown")
    for item in items:
        code = item["code"]
        ranges = {row["range_type"]: row for row in item.get("range_metrics", [])}
        allocation_row = alloc_by_code.get(code, {})
        premium_analysis = analyze_code(
            code, item["premium"].get("premium_pct") if item.get("premium") else None
        ) if item.get("qdii") else None
        composite = evaluate_opportunity(
            ranges, allocation_row.get("target_progress_status", "target_unavailable"),
            cash_status, premium_analysis)
        item["opportunity"] = composite
        if _should_record_asset_signal(composite):
            signals.append(_asset_signal(item, composite, record))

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

def _should_record_asset_signal(result: dict) -> bool:
    return (result["level"] > 0 or bool(result["risks"])
            or result["position_status"] in ("far_below_target_amount",
                                               "above_target_amount"))


def _asset_signal(item: dict, result: dict, record: bool) -> dict:
    stars = "⭐" * result["level"] if result["level"] else "—"
    reason_lines = [f"{item['name']}｜{result['market_state_label']}｜机会 {stars}",
                    *[f"✓ {text}" for text in result["reasons"]],
                    *[f"⚠ {text}" for text in result["risks"]],
                    f"建议：{result['action']}"]
    reason = "\n".join(reason_lines)
    signal = _mk_signal("asset", result["level_key"], item["name"], item["code"],
                        reason, record, value=result["score"], replace_same_day=True)
    # 机会等级和风险等级是两个独立维度。即使没有机会星级，只要综合结果要求
    # 暂停增强（例如 QDII 溢价偏高），也必须进入异常通知，不能因
    # opportunity_0 默认映射为 INFO 而被 Telegram 过滤。
    if result["risks"] and signal["notify_level"] == "INFO":
        signal["notify_level"] = "WARNING"
    signal["opportunity"] = result
    signal["snapshot"] = item.get("snapshot") or {}
    signal["range_metrics"] = item.get("range_metrics") or []
    return signal


def _mk_signal(stype: str, level: str, name: str, code, reason: str,
               record: bool, value: float | None = None,
               replace_same_day: bool = False) -> dict:
    notify_level = _NOTIFY_LEVEL.get((stype, level), "INFO")
    if record:
        db.record_signal(str(code), stype, level, reason, signal_value=value,
                         replace_same_day=replace_same_day)
    return {"type": stype, "level": level, "name": name, "code": code,
            "reason": reason, "notify_level": notify_level}


def _push(result: dict) -> None:
    """先生成持久化消息，再由独立 Delivery 阶段发送 Telegram。"""
    from monitor.notification import service as notif_service
    from monitor.notification import message_service
    from monitor.telegram_watch_report import build_watch_report, format_watch_report
    from monitor.instrument_service import instrument_id_for_code
    from monitor.user_scope import scoped_user_id

    active_codes = {
        row["code"] for row in db.get_investment_plans()
        if row.get("status") == "active"
    }
    plans = {
        row["code"]: row for row in result.get("dca_plan") or []
        if row["code"] in active_codes
    }
    available_cash = (result.get("cash_plan") or {}).get("available_cash")
    slot = notif_service.current_delivery_slot()
    session = "上午播报" if slot == "am" else "下午播报"

    user_id = scoped_user_id()
    business_date = str(result.get("as_of") or "")[:10]
    group_key = f"market_scan:{business_date}:{slot}"
    for item in result.get("items", []):
        code = str(item["code"])
        report = build_watch_report(
            item, dca_plan=plans.get(code),
            available_cash=available_cash,
        )
        summary = (
            f"距近期高点 {report['drawdown']:+.2f}%，{report['suggestion']}"
            if report.get("drawdown") is not None else report["suggestion"])
        rendered = message_service.render_template("market_watch_report", {
            "instrument_name": report["name"], "status": report["status"],
            "summary": summary, "content": format_watch_report(report, session),
        })
        message_service.create_message(
            user_id=user_id, category="market_alert",
            scene="daily_market_scan", message_type="market_watch_report",
            severity="warning", title=rendered["title"],
            summary=rendered["summary"], content=rendered["content"], payload=report,
            instrument_id=instrument_id_for_code(code, create=False),
            group_key=group_key, source_type="market_scan",
            source_id=business_date,
            idempotency_key=(
                f"market_scan:{business_date}:{slot}:{user_id}:{code}:watch_report"),
            template_code=rendered["template_code"],
            template_version=rendered["template_version"],
        )
    # 外部发送不在消息事务内；失败只留下 delivery 重试，不重新扫描。
    message_service.deliver_pending_telegram()


def _format_companion_message(result: dict, signals: list[dict]) -> str:
    """把既有信号整理成行动优先的陪伴通知，不改变任何策略结论。"""
    assets = [s for s in signals if s.get("type") == "asset" and s.get("opportunity")]
    from monitor.notification.service import current_delivery_slot

    session = "上午播报" if current_delivery_slot() == "am" else "下午播报"
    lines = [
        "🛡️ ETF Keep 投资陪伴",
        f"{result['as_of']} · {session}",
        "",
        "📌 当前行动",
        "",
    ]

    if assets:
        for signal in assets:
            opportunity = signal["opportunity"]
            icon, label = _companion_level(opportunity)
            lines.extend([
                f"{signal['name']}",
                f"{icon} {label}",
                _market_snapshot_line(signal),
                f"建议：{_companion_action(opportunity['action'])}",
                "",
            ])
    else:
        lines.extend(["今天没有需要特别调整的资产，继续按计划执行。", ""])

    lines.extend(["💡 为什么", ""])
    for signal in assets:
        opportunity = signal["opportunity"]
        lines.append(signal["name"])
        lines.extend(_companion_reasons(opportunity))
        lines.append(f"判断：{_companion_judgement(opportunity)}")
        lines.append("")

    cash_label = {
        "green": "充裕", "normal": "充足", "yellow": "偏紧", "red": "需优先保护",
    }.get((result.get("cash") or {}).get("level"), "待确认")
    plan_label = "按计划执行" if result.get("dca_plan") else "暂无启用计划"
    risk_names = [s["name"] for s in assets if s["opportunity"].get("risks")]
    risk_summary = (
        f"{'、'.join(risk_names)}溢价风险"
        if risk_names else "暂无需要特别关注的风险"
    )
    lines.extend([
        "📊 当前状态",
        "",
        f"现金储备：{cash_label}",
        f"投资计划：{plan_label}",
        f"重点关注：{risk_summary}",
        "",
        "🔎 详细依据（供复盘）",
        "",
    ])
    for signal in signals:
        if signal.get("type") == "asset" and signal.get("opportunity"):
            lines.extend(_asset_detail_lines(signal))
        else:
            lines.append(f"• {signal['reason']}")
        lines.append("")
    return "\n".join(lines).rstrip()


def _market_snapshot_line(signal: dict) -> str:
    snap = signal.get("snapshot") or {}
    price = _fmt_number(snap.get("price"))
    change = snap.get("change_pct")
    change_text = f"{float(change):+.2f}%" if change is not None else "—"
    premium = (signal.get("opportunity") or {}).get("premium_status")
    premium_rate = _premium_rate(signal)
    premium_text = f"{premium_rate:.2f}%" if premium_rate is not None else "—"
    return f"最新价 {price}｜涨跌 {change_text}｜溢价 {premium_text}"


def _asset_detail_lines(signal: dict) -> list[str]:
    from monitor import database as db

    snap = signal.get("snapshot") or {}
    history = db.get_premium_history(str(signal.get("code")), days=30)
    latest_nav = next(
        (row for row in reversed(history) if row.get("unit_nav") is not None),
        None,
    )
    nav_text = (
        f"{_fmt_number(latest_nav['unit_nav'])}（{latest_nav['date']}）"
        if latest_nav else "—"
    )
    iopv_text = _fmt_number(snap.get("iopv"))
    premium_rate = _premium_rate(signal)
    premium_text = f"{premium_rate:.2f}%" if premium_rate is not None else "—"
    lines = [
        f"• {signal['name']}",
        f"  最新价：{_fmt_number(snap.get('price'))}",
        f"  当日涨跌：{float(snap['change_pct']):+.2f}%"
        if snap.get("change_pct") is not None else "  当日涨跌：—",
        f"  单位净值：{nav_text}",
        f"  实时IOPV：{iopv_text}",
        f"  场内溢价：{premium_text}",
    ]
    labels = {"60d": "60日", "120d": "120日", "250d": "250日", "52w": "52周"}
    ranges = {
        row.get("range_type"): row for row in signal.get("range_metrics") or []
    }
    distances = (signal.get("opportunity") or {}).get("distances") or {}
    for key in ("60d", "120d", "250d", "52w"):
        row = ranges.get(key) or {}
        distance = row.get("pct_from_high")
        if distance is None:
            distance = distances.get(key)
        distance_text = f"{float(distance):+.1f}%" if distance is not None else "—"
        lines.append(
            f"  ✓ 距{labels[key]}高点 {distance_text}"
            f"｜高点价格 {_fmt_number(row.get('high'))}"
        )
    return lines


def _premium_rate(signal: dict) -> float | None:
    opportunity = signal.get("opportunity") or {}
    for text in opportunity.get("risks", []) + opportunity.get("reasons", []):
        if "QDII溢价 " not in text:
            continue
        try:
            return float(text.split("QDII溢价 ", 1)[1].split("%", 1)[0])
        except (ValueError, IndexError):
            pass
    snap = signal.get("snapshot") or {}
    price, iopv = snap.get("price"), snap.get("iopv")
    if price is None or iopv in (None, 0):
        return None
    return (float(price) / float(iopv) - 1) * 100


def _fmt_number(value) -> str:
    if value is None:
        return "—"
    return f"{float(value):.4f}".rstrip("0").rstrip(".")


def _companion_level(opportunity: dict) -> tuple[str, str]:
    level = opportunity.get("level", 0)
    if level >= 3:
        return "🔵", "三级机会"
    if level == 2:
        return "🟡", "二级关注"
    if level == 1:
        return "🟢", "一级关注"
    if opportunity.get("risks"):
        return "🟠", "风险关注"
    return "⚪", "保持观察"


def _companion_action(action: str) -> str:
    """仅缩短展示文案；原始 action 仍完整保存在信号与详细依据中。"""
    if "暂停场内增强" in action:
        return "保持基础定投，暂停增强"
    if "暂停场内买入" in action:
        return "暂停场内买入，等待溢价改善"
    if "配置已经偏高" in action:
        return "保持计划，不做增强"
    if "现金安全垫不足" in action:
        return "暂停增强，优先恢复现金储备"
    return {
        "一级机会：在基础定投上适度增强": "基础定投，可适度增强",
        "二级机会：深度回撤且明显低配，可分批增加投入": "深度回撤，可分批增加投入",
        "三级机会：极端回撤且配置不足，可分批启用备用资金":
            "极端回撤，可分批启用备用资金",
        "保持基础定投，不额外追涨或加仓": "保持基础定投，不额外加仓",
    }.get(action, action)


def _companion_reasons(opportunity: dict) -> list[str]:
    distances = opportunity.get("distances") or {}
    d52, d60 = distances.get("52w"), distances.get("60d")
    reasons = []
    if d52 is not None and d52 <= -10:
        reasons.append(f"✓ 距52周高点约 {d52:.0f}%")
    elif d60 is not None:
        reasons.append(f"✓ 距近期高点约 {d60:.0f}%")

    position = {
        "far_below_target_amount": "当前配置明显低于目标",
        "below_target_amount": "当前配置低于目标",
        "near_target_amount": "当前配置接近目标",
        "target_reached": "当前配置已达到目标",
        "above_target_amount": "当前配置高于目标",
    }.get(opportunity.get("position_status"))
    if position:
        reasons.append(f"✓ {position}")

    cash = {
        "abundant": "现金储备充裕",
        "sufficient": "现金储备充足",
        "tight": "现金储备偏紧",
        "insufficient": "现金安全垫不足",
    }.get(opportunity.get("cash_status"))
    if cash:
        reasons.append(f"✓ {cash}")

    risks = opportunity.get("risks") or []
    if risks:
        reasons.extend(f"⚠ {risk}" for risk in risks)
    return reasons


def _companion_judgement(opportunity: dict) -> str:
    if opportunity.get("risks"):
        return "价格存在机会，但需优先控制溢价风险。"
    return {
        "normal": "市场处于正常波动，继续执行长期计划。",
        "short_adjustment": "普通回撤，符合适度增强条件。",
        "medium_adjustment": "中期调整，长期配置机会有所提升。",
        "deep_drawdown": "回撤加深，可按既定规则分批投入。",
        "extreme_opportunity": "长期配置机会提升，仍应分批执行。",
    }.get(opportunity.get("market_state"), "保持计划并持续观察。")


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
