"""
仪表盘：资产总览 + 今日计划 + 今日状态卡 + 投资状态四维星级 + 市场整体状态。

读的是**已落库的当日结论**，不是每次请求都重新扫描——扫描要发外部请求、耗时几十秒，
挂在 HTTP 请求里既慢又会被反复触发。想要最新数据请显式 POST /api/scan。
"""
from __future__ import annotations

from datetime import date as _date

from fastapi import APIRouter, Query

from monitor import database as db

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard")
def get_dashboard() -> dict:
    from monitor import discipline as disc
    from monitor.portfolio import asset_calculator as ac
    from monitor.strategy import allocation as alloc_mod
    from monitor.strategy import cash_defense

    today = _date.today().strftime("%Y-%m-%d")

    # 资产：用最近一次落库的价格估值，不发实时请求。财富规划也复用此口径。
    asset = ac.calculate_from_stored_prices(today)

    cash = cash_defense.evaluate_cash(asset["cash"], asset["total_asset"])
    cash_plan = cash_defense.evaluate_cash_plan(asset["cash"])

    name_by_code = {e.code: e.name for e in db.all_etf_info()}
    recent_reports = db.get_daily_reports(days=30)
    reports = [r for r in recent_reports if r["date"] == today]
    guide_reports = _latest_report_per_code(recent_reports)
    opportunity = {r["code"] for r in guide_reports
                   if r["position_zone"] in ("low", "extreme")}
    allocation = alloc_mod.evaluate_allocation(
        asset, db.all_asset_allocation(), name_by_code, opportunity)

    discipline_stats = disc.compute_discipline(period="ytd")
    # 定时扫描通常在交易时段执行。扫描前也应能展示今日计划与规则，因此规则指南
    # 回退到每只标的最近一次落库报告；状态卡仍只展示当天扫描结果。
    guide = _investment_guide(guide_reports, asset, cash, cash_plan, name_by_code)

    return {
        "as_of": today,
        "asset": asset,
        "cash": cash,
        "cash_plan": cash_plan,
        "allocation": allocation,
        "market_state": db.get_market_state(today),
        "overnight": db.get_overnight_reference(today),
        "today_plan": _today_plan(reports, name_by_code, guide),
        "investment_guide": guide,
        "status_cards": _status_cards(reports),
        "signals": db.recent_signals(10),
        "investment_status": _investment_status(
            cash, cash_plan, discipline_stats, allocation),
        "wealth_glance": _wealth_glance(),
    }


def _latest_report_per_code(reports: list[dict]) -> list[dict]:
    """从按任意顺序传入的报告中，为每只标的保留日期最新的一条。"""
    latest: dict[str, dict] = {}
    for report in reports:
        code = report["code"]
        if code not in latest or report.get("date", "") > latest[code].get("date", ""):
            latest[code] = report
    return [latest[code] for code in sorted(latest)]


def _investment_guide(reports: list[dict], asset: dict, cash: dict, cash_plan: dict,
                      name_by_code: dict[str, str]) -> dict:
    """准备事实输入，最终判断全部委托给 portfolio_advice 规则引擎。"""
    from monitor.discipline import is_plan_due_on
    from monitor.strategy import allocation as alloc_mod
    from monitor.strategy.drawdown import classify_drawdown
    from monitor.strategy.portfolio_advice import config_from_params, generate_advice
    from monitor.strategy.premium_analysis import analyze_code

    advice_config = config_from_params(
        db.get_strategy_params("investment_rule"), db.get_strategy_params("premium"))
    raw_plans = {p["code"]: p for p in db.get_investment_plans()}
    due_codes = {code for code, plan in raw_plans.items()
                 if is_plan_due_on(plan, _date.today())}
    targets = {t["code"]: t for t in db.all_asset_allocation()}
    report_by_code = {r["code"]: r for r in reports}
    # 规则匹配的对象来自当前配置，而不是依赖“今天是否已经生成报告”。这样新的一天
    # 在定时扫描前、以及新建计划暂时没有日报时，都不会得到一块空白区域。
    configured_codes = (
        set(report_by_code) | set(raw_plans) | set(targets) | set(db.watchlist_codes())
    )
    opportunity_codes = {
        r["code"] for r in reports if r.get("position_zone") in ("low", "extreme")
    }
    allocation_by_code = {
        row["code"]: row for row in alloc_mod.evaluate_allocation(
            asset, list(targets.values()), name_by_code, opportunity_codes)
    }
    mv_by_code = {p["code"]: p["market_value"] for p in asset.get("positions", [])}
    band = db.get_strategy_params("allocation").get("over_band", 5.0) / 100.0
    cash_status = {"red": "insufficient", "yellow": "tight", "normal": "sufficient",
                   "green": "abundant"}.get(cash.get("level"), "unknown")
    if cash_plan.get("status") == "insufficient":
        cash_status = "insufficient"
    elif cash_plan.get("status") == "tight" and cash_status not in ("insufficient",):
        cash_status = "tight"
    min_cash = cash_plan.get("min_cash") or 0.0
    available_cash = max(0.0, (asset.get("cash") or 0.0) - min_cash)
    items = []
    premium_risks = []
    boosted_count = 0

    for code in sorted(configured_codes):
        report = report_by_code.get(code)
        metric_rows = db.get_range_metrics(code, range_type="52w", limit=1)
        metric = metric_rows[0] if metric_rows else {}
        pct = metric.get("pct_from_high")
        decision = classify_drawdown(pct) if pct is not None else {"zone": "unknown", "label": "数据不足"}
        plan = raw_plans.get(code)
        prem_rows = db.get_premium_history(code, days=3)
        prem = prem_rows[-1] if prem_rows else None
        watch = db.get_watch_item(code)
        is_qdii = bool(watch.get("qdii"))
        premium_analysis = (
            analyze_code(code, prem.get("premium_pct") if prem else None)
            if is_qdii else None
        )
        target = targets.get(code)
        allocation_fact = allocation_by_code.get(code, {})
        if target:
            target_min = (target.get("min_weight") if target.get("min_weight") is not None
                          else max(0.0, target["target_weight"] - band))
            target_max = (target.get("max_weight") if target.get("max_weight") is not None
                          else min(1.0, target["target_weight"] + band))
        else:
            target_min = target_max = None

        advice = generate_advice({
            "code": code, "name": name_by_code.get(code, code),
            "market_zone": decision["zone"], "market_data_available": pct is not None,
            "target_position_min": target_min, "target_position_max": target_max,
            "current_market_value": mv_by_code.get(code, 0.0),
            "equity_market_value": asset.get("stock_value", 0.0),
            "total_asset": asset.get("total_asset", 0.0),
            "current_equity_ratio": allocation_fact.get("current_equity_ratio"),
            "target_total_amount": allocation_fact.get("target_total_amount"),
            "target_amount_gap": allocation_fact.get("target_amount_gap"),
            "target_completion_ratio": allocation_fact.get("target_completion_ratio"),
            "target_progress_status": allocation_fact.get("target_progress_status"),
            "structure_status": allocation_fact.get("structure_status"),
            "allocation_priority": allocation_fact.get("allocation_priority"),
            "allocation_priority_rank": allocation_fact.get("allocation_priority_rank"),
            "allocation_reason_codes": allocation_fact.get("reason_codes"),
            "base_dca_amount": plan.get("normal_amount", 0.0) if plan else 0.0,
            "available_cash": available_cash, "cash_status": cash_status,
            "is_qdii": is_qdii,
            "premium_rate": prem.get("premium_pct") if prem else None,
            "premium_analysis": premium_analysis,
            "is_execution_day": code in due_codes,
        }, advice_config)
        advice.update({"zone": decision["zone"], "zone_label": decision["label"],
                       "pct_from_high": pct, "execution": advice["explanation"],
                       "final_amount": advice["suggested_amount"],
                       "report_date": report.get("date") if report else None,
                       "using_previous_report": bool(
                           report and report.get("date") != _date.today().strftime("%Y-%m-%d")
                       ),
                       "premium_paused": advice["action"] in (
                           "wait_for_premium", "pause_extra_purchase"
                       )})
        if advice["premium_status"] in (
            "elevated", "historical_high", "extreme", "premium_data_invalid"
        ):
            premium_risks.append(name_by_code.get(code, code))
        if advice["calculated_multiplier_before_schedule"] > 1.0 \
                and advice["action"] not in (
                    "wait_for_premium", "rebalance_needed", "pause_purchase",
                    "pause_extra_purchase", "reduce_priority", "target_reached",
                ):
            boosted_count += 1

        next_trigger = {
            "normal": "回撤达到 -10% 进入关注区",
            "watch": "回撤达到 -15% 进入机会区",
            "opportunity": "回撤达到 -25% 进入极端区",
            "extreme": "已进入极端区，优先分批并保留现金安全垫",
        }.get(decision["zone"], "等待数据恢复后重新判断")
        advice["next_trigger"] = next_trigger
        items.append(advice)

    market = db.get_market_state(_date.today().strftime("%Y-%m-%d"))
    market_label = {"normal": "正常波动", "cheap": "机会增多", "panic": "极端波动",
                    "expensive": "偏高区域"}.get(
        market.get("market_state") if market else "normal", "正常波动")
    return {
        "date": _date.today().strftime("%Y-%m-%d"),
        "market_label": market_label,
        "equity_ratio": asset["equity_ratio"],
        "cash_ratio": asset["cash_ratio"],
        "cash_status": cash.get("label", "—"),
        "regular_action": (f"今日 {len(due_codes)} 项待执行" if due_codes
                           else "今天不是定投日" if raw_plans else "暂无有效计划"),
        "extra_action": f"{boosted_count}只标的触发增强" if boosted_count else "不触发",
        "premium_action": ("、".join(premium_risks) + "需关注") if premium_risks else "未发现风险",
        "items": items,
    }


@router.post("/scan")
def trigger_scan(codes: list[str] | None = None,
                 notify: bool = Query(default=False)) -> dict:
    """手动触发一次完整扫描。默认 notify=False——手动点按钮不该顺带发 TG 推送，
    那是定时任务的职责，不然调试时会把自己刷屏。"""
    from monitor.scan import run_scan

    result = run_scan(codes=codes, record=True, notify=notify)
    return {"as_of": result["as_of"], "signal_count": len(result["signals"]),
            "signals": result["signals"]}


# ─────────────────────────── 组装 ──────────────────────────────────

def _today_plan(reports: list[dict], name_by_code: dict,
                guide: dict | None = None) -> list[dict]:
    """今日该投哪些：只列当天是执行日、且计划为 active 的标的。
    status='建议暂停' 只是当天的**建议**（溢价过高等），不会改动用户的计划开关。

    金额一律走 dca_plan.build_plan()，和 CLI 哨兵报告是同一个函数——Web 不重新
    实现一套加码规则。（曾经在这里按 position_zone 自己算过一遍，结果同一天
    同一只标的，网页显示 1000、命令行显示 1500：position_zone 是"52周区间位置"，
    dca_plan 用的是"距52周高点回撤"，两套枚举里都有个叫 extreme 的值，很容易
    看串。加码依据只有回撤这一个口径，别的地方不要另算。）
    """
    from monitor.discipline import is_plan_due_on
    advice_by_code = {a["code"]: a for a in (guide or {}).get("items", [])}

    out = []
    for plan in db.get_investment_plans():
        if not is_plan_due_on(plan, _date.today()):
            continue

        code = plan["code"]
        advice = advice_by_code.get(code)
        normal_amount = plan.get("normal_amount") or 0
        if normal_amount <= 0:
            continue

        # 行情/规则数据缺失不能改变“今天是执行日”这个事实。保留基础计划并明确提示
        # 数据待更新，避免页面误报“今天不是任何计划的执行日”。
        if advice is None:
            out.append({
                "code": code, "name": name_by_code.get(code, code),
                "normal_amount": normal_amount, "amount": normal_amount,
                "boosted": False, "status": "数据待更新",
                "reason": "今天是计划执行日；规则数据尚未生成，暂按基础定投金额展示。",
                "action": "data_pending", "reason_codes": ["market_data_pending"],
            })
            continue

        blocked = advice["action"] in {
            "no_action", "pause_purchase", "wait_for_premium", "rebalance_needed",
            "target_reached"}
        status = "建议暂停" if blocked else "待执行"

        out.append({"code": code, "name": name_by_code.get(code, code),
                    "normal_amount": normal_amount,
                    "amount": advice["suggested_amount"],
                    "boosted": advice["final_multiplier"] > 1.0,
                    "status": status, "reason": advice["explanation"],
                    "action": advice["action"], "reason_codes": advice["reason_codes"]})
    return out


def _status_cards(reports: list[dict]) -> list[dict]:
    """今日状态卡：描述"当前环境是什么"，不给"该做什么"。"""
    from monitor.config import PREMIUM_RULES
    from monitor.daily_report import build_status_card

    out = []
    for r in reports:
        prem_rows = db.get_premium_history(r["code"], days=3)
        premium = None
        if prem_rows:
            last = prem_rows[-1]
            # label 用中文（PREMIUM_RULES 里的"正常/注意/高风险/强提醒"），
            # 不要把 green/red 这类内部枚举直接透给界面
            level = last["level"]
            premium = {"premium_pct": last["premium_pct"], "level": level,
                       "label": PREMIUM_RULES.get(level, {}).get("label", level)}
        card = build_status_card(r, premium)
        card.update({"code": r["code"], "name": r["name"],
                     "position_zone": r["position_zone"],
                     "attention_level": r["attention_level"],
                     "valuation_status": r["valuation_status"],
                     "valuation_note": r["valuation_note"]})
        out.append(card)
    return out


def _investment_status(cash: dict, cash_plan: dict, discipline_stats: dict,
                       allocation: list[dict]) -> dict:
    """四个独立维度的星级，**刻意不返回加权总分**——投资不是考试，
    一个笼统的高分容易掩盖具体问题（比如资产涨得好但仓位已经过高）。"""
    cash_star = {"green": 5, "normal": 4, "yellow": 3, "red": 1}.get(cash.get("level"), 3)
    if cash_plan.get("status") == "insufficient":
        cash_star = min(cash_star, 2)
    elif cash_plan.get("status") == "tight":
        cash_star = min(cash_star, 3)

    rate = discipline_stats["total"].get("completion_rate")
    if rate is None:
        disc_star = 3
    else:
        disc_star = 5 if rate >= 0.9 else 4 if rate >= 0.7 else 3 if rate >= 0.5 else 2

    active_warnings = sum(1 for s in db.recent_signals(50)
                          if s.get("handled_at") is None
                          and s.get("level") in ("red", "strong", "extreme",
                                                 "opportunity", "insufficient"))
    risk_star = 5 - min(4, active_warnings)

    over = sum(1 for a in allocation if a["target_progress_status"] == "above_target_amount")
    alloc_star = 5 if not allocation else max(1, 5 - over * 2)

    return {
        "cash_safety": cash_star,
        "discipline": disc_star,
        "risk_exposure": risk_star,
        "allocation_fit": alloc_star,
        "note": "四个维度各自独立展示，不做加权总分",
    }


def _wealth_glance() -> dict:
    from monitor import wealth_projection as wp

    current, monthly = wp.current_asset(), wp.monthly_invest()
    rate = wp.return_scenarios()["normal"]
    nxt = next((m for m in wp.find_milestone_years(current, monthly, rate)
                if not m["reached"] and m["year"]), None)
    return {
        "current_asset": current, "monthly_invest": monthly,
        "ten_year": wp.future_value(current, monthly, rate, 10),
        "next_milestone": nxt, "disclaimer": wp.DISCLAIMER,
    }
