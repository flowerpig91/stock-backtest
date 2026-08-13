"""
仪表盘：资产总览 + 今日计划 + 今日状态卡 + 投资状态四维星级 + 市场整体状态。

读的是**已落库的当日结论**，不是每次请求都重新扫描——扫描要发外部请求、耗时几十秒，
挂在 HTTP 请求里既慢又会被反复触发。想要最新数据请显式 POST /api/scan。
"""
from __future__ import annotations

from datetime import date as _date, timedelta


from monitor import database as db
from monitor import snapshot_service

DASHBOARD_USER_SCOPE_VERSION = "user-scope-v2"


def get_dashboard(user_id: int) -> dict:
    today = _date.today().isoformat()
    cached = snapshot_service.latest_dashboard(user_id, today)
    if (cached is not None
            and cached.get("user_scope_version") == DASHBOARD_USER_SCOPE_VERSION):
        return _attach_homepage_runtime(cached, user_id)
    result = build_dashboard(user_id)
    return _attach_homepage_runtime(
        snapshot_service.attach_snapshot_chain(user_id, result), user_id)


def build_dashboard(user_id: int | None = None) -> dict:
    from monitor import discipline as disc
    from monitor.portfolio import asset_calculator as ac
    from monitor.strategy import allocation as alloc_mod
    from monitor.strategy import cash_defense
    from monitor import investment_budget
    from monitor.services.allocation_service import portfolio_targets

    today = _date.today().strftime("%Y-%m-%d")
    relevant_codes = _user_instrument_codes(user_id)

    # 资产：用最近一次落库的价格估值，不发实时请求。财富规划也复用此口径。
    asset = ac.calculate_from_stored_prices(today)

    cash = cash_defense.evaluate_cash(asset["cash"], asset["total_asset"])
    cash_plan = cash_defense.evaluate_cash_plan(asset["cash"])
    current_budget = investment_budget.budget_summary(today[:7])

    name_by_code = {e.code: e.name for e in db.all_etf_info()}
    recent_reports = db.get_daily_reports(days=30)
    reports = [
        r for r in recent_reports
        if r["date"] == today and r["code"] in relevant_codes
    ]
    guide_reports = [
        r for r in _latest_report_per_code(recent_reports)
        if r["code"] in relevant_codes
    ]
    opportunity = {r["code"] for r in guide_reports
                   if r["position_zone"] in ("low", "extreme")}
    allocation_targets, cash_target = portfolio_targets(user_id)
    allocation = alloc_mod.evaluate_allocation(
        asset, allocation_targets, name_by_code, opportunity, {
            **db.get_strategy_params("allocation"),
            "cash_target_weight": cash_target * 100.0,
        })

    discipline_stats = disc.compute_discipline(period="ytd")
    # 定时扫描通常在交易时段执行。扫描前也应能展示今日计划与规则，因此规则指南
    # 回退到每只标的最近一次落库报告；状态卡仍只展示当天扫描结果。
    guide = _investment_guide(
        guide_reports, asset, cash, cash_plan, name_by_code,
        user_id=user_id, allowed_codes=relevant_codes)
    _freeze_today_advice(guide, cash_plan, current_budget)
    today_plan = _today_plan(reports, name_by_code, guide, user_id=user_id)
    weekly_plan = _weekly_plan(name_by_code, user_id=user_id)
    _sync_guide_execution_summary(guide, today_plan)
    _attach_short_action_labels(guide)
    current_budget = investment_budget.budget_summary(today[:7])

    return {
        "as_of": today,
        "user_scope_version": DASHBOARD_USER_SCOPE_VERSION,
        "asset": asset,
        "cash": cash,
        "cash_plan": cash_plan,
        "allocation": allocation,
        "market_state": db.get_market_state(today),
        "overnight": db.get_overnight_reference(today),
        "today_plan": today_plan,
        "weekly_plan": weekly_plan,
        "investment_guide": guide,
        "status_cards": _status_cards(reports),
        "signals": db.recent_signals(10),
        "investment_status": _investment_status(
            asset, cash, cash_plan, discipline_stats, allocation, guide),
        "funding_status": _funding_status(
            period=today[:7], as_of=_date.fromisoformat(today)),
        "investment_budget": current_budget,
        "wealth_glance": _wealth_glance(),
        "market_overview": _market_overview(guide, user_id),
    }


def _market_overview(guide: dict, user_id: int | None = None) -> dict:
    items = guide.get("items") or []
    opportunity_count = sum(
        1 for item in items
        if item.get("zone") in {"opportunity", "extreme"}
    )
    waiting_actions = {
        "wait_for_premium", "pause_extra_purchase", "pause_purchase", "wait",
    }
    waiting_count = sum(
        1 for item in items if item.get("action") in waiting_actions
    )
    grouped = {"china": [], "overseas": []}
    for item in items:
        code = item.get("code") or ""
        watched = (
            db.get_watch_item(code, user_id) if user_id is not None
            else db.get_watch_item(code)
        ) or {}
        region = str(watched.get("region") or "cn").lower()
        key = "overseas" if region in {"us", "overseas", "global"} else "china"
        grouped[key].append(item)

    regions = []
    for key, name in (("china", "中国资产"), ("overseas", "海外资产")):
        rows = grouped[key]
        waiting = sum(1 for item in rows if item.get("action") in waiting_actions)
        opportunities = sum(
            1 for item in rows
            if item.get("zone") in {"opportunity", "extreme"}
        )
        if not rows:
            temperature, level, label, reason = (
                "unknown", 0, "尚无关注标的", "添加关注后生成区域市场状态",
            )
        elif waiting:
            temperature, level, label, reason = (
                "warm", 3, "存在等待条件", f"{waiting} 个标的需要等待限制解除",
            )
        elif opportunities:
            temperature, level, label, reason = (
                "cool", 2, "进入观察区域", f"{opportunities} 个标的出现回撤观察事实",
            )
        else:
            temperature, level, label, reason = (
                "neutral", 1, "正常观察", "关注标的暂未发生重要状态变化",
            )
        regions.append({
            "id": key, "name": name, "temperature": temperature,
            "level": level, "label": label, "reason": reason,
        })
    summary = (
        "存在需要等待的限制条件" if waiting_count
        else "市场出现新的观察事实" if opportunity_count
        else "计划正常，市场保持观察"
    )
    return {
        "as_of": guide.get("date") or _date.today().isoformat(),
        "summary": summary, "opportunity_count": opportunity_count,
        "waiting_count": waiting_count, "regions": regions,
    }


def _attach_homepage_runtime(dashboard: dict, user_id: int) -> dict:
    """在快照上覆盖会随调度器变化的时间事实。"""
    from copy import deepcopy
    from monitor import scheduler_status

    result = deepcopy(dashboard)
    relevant_codes = _user_instrument_codes(user_id)
    guide = result.setdefault("investment_guide", {})
    guide["items"] = [
        item for item in (guide.get("items") or [])
        if item.get("code") in relevant_codes
    ]
    for key in ("status_cards",):
        if key in result:
            result[key] = [
                item for item in (result.get(key) or [])
                if item.get("code") in relevant_codes
            ]
    schedule = scheduler_status.homepage_schedule()
    result["schedule"] = schedule
    # 计划是用户私有的实时事实，不能复用旧快照中仅凭 code 留下的数据。
    names = {item.code: item.name for item in db.all_etf_info()}
    result["today_plan"] = _today_plan([], names, guide, user_id=user_id)
    result["weekly_plan"] = _weekly_plan(names, user_id=user_id)
    market = _market_overview(guide, user_id)
    result["market_overview"] = market
    market["updated_at"] = schedule["last_scan_completed_at"]
    market["next_check_at"] = schedule["next_check_at"]
    market["data_status"] = (
        "fresh" if schedule["last_scan_completed_at"] else "waiting_for_first_scan"
    )
    _attach_short_action_labels(guide)
    return result


def _user_instrument_codes(user_id: int | None) -> set[str]:
    """首页只展示当前用户明确建立关系的标的。"""
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    watched = set(db.watchlist_codes(user_id))
    plans = {
        row["code"] for row in db.get_investment_plans(user_id=user_id)
    }
    positions = {
        row.code for row in db.get_positions(user_id, nonzero=True)
    }
    return watched | plans | positions


def _short_action_label(action: str | None) -> str:
    """列表短标签；完整理由继续由 action_label/explanation 承载。"""
    return {
        "enhance": "条件增强",
        "enhanced_dca": "条件增强",
        "boost": "条件增强",
        "increase_dca": "条件增强",
        "base": "按计划",
        "base_purchase": "按计划",
        "keep_base_dca": "按计划",
        "no_action": "暂不操作",
        "observe": "正常观察",
        "observe_opportunity": "重点观察",
        "wait": "等待条件",
        "wait_for_premium": "等待溢价",
        "pause_extra_purchase": "暂停增强",
        "pause_purchase": "暂停买入",
        "reduce_dca": "降低投入",
        "reduce_priority": "降低优先级",
        "rebalance_needed": "检查配置",
        "target_reached": "目标已达成",
        "data_pending": "数据待更新",
    }.get(str(action or ""), "保持计划")


def _attach_short_action_labels(guide: dict) -> None:
    for item in guide.get("items") or []:
        item["action_short_label"] = _short_action_label(item.get("action"))


def _weekly_plan(name_by_code: dict[str, str],
                 user_id: int | None = None) -> list[dict]:
    """返回从明天开始未来 7 天的执行实例，避免与今日行动重复。"""
    from monitor import plan_execution_service as execution_service

    # plan_execution 是历史执行事实，计划结束后不能删除；但首页未来计划只能投影
    # 当前 active 计划，不能继续展示已暂停/结束计划预先生成的实例。
    active_plan_ids = {
        int(plan["id"])
        for plan in db.get_investment_plans(user_id=user_id)
        if plan.get("status") == "active"
    }
    today = _date.today()
    start = today + timedelta(days=1)
    end = today + timedelta(days=7)
    execution_service.generate_execution_instances(user_id, start, end)
    rows = execution_service.refresh_execution_statuses(
        user_id=user_id, start=start, end=end, as_of=today)
    rows = [
        row for row in rows
        if row.get("plan_id") is not None
        and int(row["plan_id"]) in active_plan_ids
    ]
    status_labels = {
        "not_started": "尚未开始", "pending": "待执行", "completed": "已执行",
        "waited": "按规则等待", "skipped": "已跳过", "missed": "未完成",
    }
    weekday_labels = "一二三四五六日"
    return [{
        "plan_execution_id": row["id"],
        "code": row["code"],
        "name": name_by_code.get(row["code"], row["code"]),
        "scheduled_date": row["scheduled_date"],
        "weekday": _date.fromisoformat(row["scheduled_date"]).weekday() + 1,
        "weekday_label": "周" + weekday_labels[
            _date.fromisoformat(row["scheduled_date"]).weekday()
        ],
        "planned_amount": row.get("planned_amount") or 0.0,
        "suggested_amount": row.get("suggested_amount") or 0.0,
        "actual_amount": row.get("actual_amount") or 0.0,
        "status": row.get("status"),
        "status_label": status_labels.get(row.get("status"), "状态未知"),
    } for row in rows]


def _latest_report_per_code(reports: list[dict]) -> list[dict]:
    """从按任意顺序传入的报告中，为每只标的保留日期最新的一条。"""
    latest: dict[str, dict] = {}
    for report in reports:
        code = report["code"]
        if code not in latest or report.get("date", "") > latest[code].get("date", ""):
            latest[code] = report
    return [latest[code] for code in sorted(latest)]


def _investment_guide(
    reports: list[dict], asset: dict, cash: dict, cash_plan: dict,
    name_by_code: dict[str, str], user_id: int | None = None,
    allowed_codes: set[str] | None = None,
) -> dict:
    """准备事实输入，最终判断全部委托给 portfolio_advice 规则引擎。"""
    from monitor.discipline import is_plan_due_on
    from monitor.strategy import allocation as alloc_mod
    from monitor.strategy.drawdown import classify_drawdown
    from monitor.strategy.portfolio_advice import config_from_params, generate_advice
    from monitor.strategy.premium_analysis import analyze_code
    from monitor.services.allocation_service import portfolio_targets

    advice_config = config_from_params(
        db.get_strategy_params("investment_rule"), db.get_strategy_params("premium"))
    raw_plans = {
        p["code"]: p for p in db.get_investment_plans(user_id=user_id)
    }
    due_codes = {code for code, plan in raw_plans.items()
                 if is_plan_due_on(plan, _date.today())}
    target_rows, cash_target = portfolio_targets(user_id)
    targets = {t["code"]: t for t in target_rows}
    report_by_code = {r["code"]: r for r in reports}
    # 规则匹配的对象来自当前配置，而不是依赖“今天是否已经生成报告”。这样新的一天
    # 在定时扫描前、以及新建计划暂时没有日报时，都不会得到一块空白区域。
    configured_codes = (
        set(report_by_code) | set(raw_plans) | set(targets)
        | set(db.watchlist_codes(user_id))
    )
    if allowed_codes is not None:
        configured_codes &= allowed_codes
        targets = {code: row for code, row in targets.items()
                   if code in allowed_codes}
    opportunity_codes = {
        r["code"] for r in reports if r.get("position_zone") in ("low", "extreme")
    }
    allocation_by_code = {
        row["code"]: row for row in alloc_mod.evaluate_allocation(
            asset, list(targets.values()), name_by_code, opportunity_codes, {
                **db.get_strategy_params("allocation"),
                "cash_target_weight": cash_target * 100.0,
            })
    }
    mv_by_code = {p["code"]: p["market_value"] for p in asset.get("positions", [])}
    band = db.get_strategy_params("allocation").get("over_band", 5.0) / 100.0
    min_cash = cash_plan.get("min_cash") or 0.0
    available_cash = cash_plan.get("available_cash")
    if available_cash is None:
        available_cash = max(0.0, (asset.get("cash") or 0.0) - min_cash)
    # 是否还能投入只采用统一资金口径：当前现金减安全垫。现金占总资产比例仍用于
    # 风险状态展示，但不能成为另一套隐含的建议金额限制。
    cash_status = "insufficient" if available_cash <= 0 else "sufficient"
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
            "base_dca_amount": plan.get("amount", 0.0) if plan else 0.0,
            "available_cash": available_cash, "cash_status": cash_status,
            "is_qdii": is_qdii,
            "premium_rate": prem.get("premium_pct") if prem else None,
            "premium_analysis": premium_analysis,
            "is_execution_day": code in due_codes,
            # 这里只计算规则需求；账户级现金池在全部标的算完后统一分配。
            "defer_cash_allocation": True,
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


def _freeze_today_advice(
    guide: dict,
    capacity: dict,
    budget: dict | None = None,
) -> None:
    """把今日全部计划作为一个批次分配现金，并首次固化到执行实例。"""
    from monitor import plan_execution_service as execution_service

    today = _date.today().isoformat()
    executions = execution_service.generate_execution_instances(today, today)
    execution_by_code = {
        row["code"]: row for row in executions
        if row["scheduled_date"] == today
    }
    item_by_code = {
        item["code"]: item for item in guide.get("items", [])
        if item.get("is_execution_day")
    }
    decisions = []
    for code, execution in execution_by_code.items():
        item = item_by_code.get(code)
        if item is None:
            continue
        decisions.append({
            "execution_id": execution["id"],
            "rule_suggested_amount": item.get("rule_suggested_amount")
            if item.get("rule_suggested_amount") is not None
            else item.get("suggested_amount", 0.0),
            "action": item.get("action") or "base",
            "advice_reason": item.get("explanation") or "",
        })
    frozen = execution_service.freeze_advice_batch(decisions, {
        "available_cash": capacity.get("available_cash") or 0.0,
        "min_cash": capacity.get("min_cash") or 0.0,
        "coverage_month": capacity.get("coverage_month"),
        "capacity_status": capacity.get("capacity_status") or "unconfigured",
    }, budget_context=None)
    frozen_by_code = {row["code"]: row for row in frozen}
    boosted_count = 0
    for item in guide.get("items", []):
        row = frozen_by_code.get(item["code"])
        if row is None or not row.get("advice_generated_at"):
            continue
        base = float(row.get("planned_amount") or 0.0)
        item["rule_suggested_amount"] = row.get("rule_suggested_amount") or 0.0
        item["funding_budget_amount"] = row.get("funding_budget_amount") or 0.0
        item["suggested_amount"] = row.get("suggested_amount") or 0.0
        item["final_amount"] = item["suggested_amount"]
        item["action"] = row.get("action") or item["action"]
        item["explanation"] = row.get("advice_reason") or item["explanation"]
        item["execution"] = item["explanation"]
        item["final_multiplier"] = round(
            item["suggested_amount"] / base, 2) if base > 0 else 0.0
        if item["final_multiplier"] > 1:
            boosted_count += 1
    guide["extra_action"] = (
        f"{boosted_count}只标的触发增强" if boosted_count else "不触发"
    )


def trigger_scan(user_id: int, codes: list[str] | None = None, notify: bool = False) -> dict:
    """手动触发一次完整扫描。默认 notify=False——手动点按钮不该顺带发 TG 推送，
    那是定时任务的职责，不然调试时会把自己刷屏。"""
    from monitor.scan import run_scan
    from monitor.market_data.observation_worker import prepare_market_data_for_scan

    prepared = prepare_market_data_for_scan(codes)
    result = run_scan(
        codes=codes, record=True, notify=notify,
        snapshots=prepared["quotes"]["data"])
    snapshot_service.invalidate_dashboard(user_id)
    return {"as_of": result["as_of"], "signal_count": len(result["signals"]),
            "signals": result["signals"]}


# ─────────────────────────── 组装 ──────────────────────────────────

def _today_plan(reports: list[dict], name_by_code: dict,
                guide: dict | None = None,
                user_id: int | None = None) -> list[dict]:
    """今日该投哪些：只列当天是执行日、且计划为 active 的标的。
    status='建议暂停' 只是当天的**建议**（溢价过高等），不会改动用户的计划开关。

    金额一律走 dca_plan.build_plan()，和 CLI 哨兵报告是同一个函数——Web 不重新
    实现一套加码规则。（曾经在这里按 position_zone 自己算过一遍，结果同一天
    同一只标的，网页显示 1000、命令行显示 1500：position_zone 是"52周区间位置"，
    dca_plan 用的是"距52周高点回撤"，两套枚举里都有个叫 extreme 的值，很容易
    看串。加码依据只有回撤这一个口径，别的地方不要另算。）
    """
    from monitor.discipline import is_plan_due_on
    from monitor import plan_execution_service as execution_service
    advice_by_code = {a["code"]: a for a in (guide or {}).get("items", [])}
    today = _date.today().isoformat()
    execution_service.generate_execution_instances(user_id, today, today)
    executions = execution_service.refresh_execution_statuses(
        user_id=user_id, start=today, end=today, as_of=today)
    execution_by_code = {
        row["code"]: row for row in executions
        if row.get("scheduled_date") == today
    }

    out = []
    for plan in db.get_investment_plans(user_id=user_id):
        if not is_plan_due_on(plan, _date.today()):
            continue

        code = plan["code"]
        advice = advice_by_code.get(code)
        execution = execution_by_code.get(code)
        amount = plan.get("amount") or 0
        if amount <= 0:
            continue

        # 行情/规则数据缺失不能改变“今天是执行日”这个事实。保留基础计划并明确提示
        # 数据待更新，避免页面误报“今天不是任何计划的执行日”。
        if advice is None:
            completed = execution and execution.get("status") == "completed"
            out.append({
                "code": code, "name": name_by_code.get(code, code),
                "plan_execution_id": execution.get("id") if execution else None,
                "amount": amount, "amount": amount,
                "actual_amount": execution.get("actual_amount", 0.0) if execution else 0.0,
                "boosted": False, "status": "已执行" if completed else "待执行",
                "reason": (
                    "本次投入已记录，继续保持长期节奏。" if completed else
                    "今天是计划执行日；按基础投入金额保持计划。"
                ),
                "action": "data_pending", "reason_codes": ["market_data_pending"],
            })
            continue

        blocked = advice["action"] in {
            "no_action", "pause_purchase", "wait_for_premium", "rebalance_needed",
            "target_reached"}
        execution_amount = float(
            (execution or {}).get("suggested_amount") or amount
        )
        advised_amount = float(advice.get("suggested_amount") or 0.0)
        display_amount = advised_amount if advised_amount > 0 else execution_amount
        if execution and execution.get("status") == "completed":
            status = "已执行"
        elif execution and execution.get("status") == "waited":
            status = "按规则等待"
        else:
            status = "建议暂停" if blocked else "待执行"

        out.append({"code": code, "name": name_by_code.get(code, code),
                    "plan_execution_id": execution.get("id") if execution else None,
                    "amount": display_amount,
                    "suggested_amount": display_amount,
                    "actual_amount": (
                        execution.get("actual_amount", 0.0) if execution else 0.0
                    ),
                    "boosted": advice["final_multiplier"] > 1.0,
                    "status": status, "reason": advice["explanation"],
                    "action": advice["action"], "reason_codes": advice["reason_codes"]})
    return out


def _sync_guide_execution_summary(
    guide: dict,
    today_plan: list[dict],
) -> None:
    """用真实执行实例更新指南，执行日并不等于仍待执行。"""
    if not today_plan:
        guide["regular_action"] = "今天不是定投日"
        return

    plan_by_code = {row["code"]: row for row in today_plan}
    for item in guide.get("items", []):
        execution = plan_by_code.get(item["code"])
        if execution is None:
            continue
        item["execution_status"] = execution["status"]
        item["actual_amount"] = execution.get("actual_amount") or 0.0

    completed = sum(row["status"] == "已执行" for row in today_plan)
    waited = sum(row["status"] == "按规则等待" for row in today_plan)
    pending = len(today_plan) - completed - waited
    segments = []
    if completed:
        segments.append(f"{completed}项已完成")
    if waited:
        segments.append(f"{waited}项按规则等待")
    if pending:
        segments.append(f"{pending}项待执行")
    guide["regular_action"] = "今日" + "，".join(segments)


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


def _investment_status(asset: dict, cash: dict, cash_plan: dict,
                       discipline_stats: dict, allocation: list[dict],
                       guide: dict) -> dict:
    """首页首屏的长期投资状态摘要。

    这里只汇总已存在的资产、现金流和计划事实，不给行情做预测，也不把信号阅读
    情况当成用户行为。投资阶段是当前资金结构的解释标签，不是评分。
    """
    from monitor import plan_execution_service as execution_service

    first_execution_dates = execution_service.first_execution_dates()
    investment_started_at = min(first_execution_dates.values(), default=None)
    investment_days = (
        max(0, (_date.today() - investment_started_at).days + 1)
        if investment_started_at else 0
    )

    cash_ratio = float(asset.get("cash_ratio") or 0.0)
    target_equity = sum(float(row.get("target_total_asset_ratio") or 0.0)
                        for row in allocation)
    cash_target = max(0.0, 1.0 - target_equity) if allocation else 0.0
    if (cash_plan.get("available_cash") or 0.0) <= 0 or cash.get("level") == "red":
        stage, stage_code = "防守期", "defensive"
    elif cash_ratio > cash_target + 0.10:
        stage, stage_code = "建仓期", "building"
    else:
        stage, stage_code = "稳定期", "steady"

    executions = execution_service.list_execution_instances(
        end=_date.today().isoformat())
    settled = [
        row for row in executions if row.get("status") in {"completed", "waited"}
    ]
    latest = max(
        settled, key=lambda row: (row.get("scheduled_date", ""), row.get("id", 0)),
        default=None,
    )
    names = {item.code: item.name for item in db.all_etf_info()}
    if latest:
        latest_execution = {
            "date": latest["scheduled_date"],
            "code": latest["code"],
            "name": names.get(latest["code"], latest["code"]),
            "status": latest["status"],
            "status_label": "已完成" if latest["status"] == "completed" else "按规则等待",
            "actual_amount": latest.get("actual_amount") or 0.0,
        }
    else:
        latest_execution = None

    horizon = cash_plan.get("horizon_months")
    if cash_plan.get("status") == "sufficient":
        plan_sustainability = f"未来{horizon:g}个月可持续" if horizon else "现金流可持续"
    elif cash_plan.get("status") == "tight":
        plan_sustainability = "现金流偏紧，建议检查投入节奏"
    elif cash_plan.get("status") == "insufficient":
        plan_sustainability = (
            f"按当前计划约覆盖{horizon:g}个月，建议关注后续入金"
            if horizon else "未来投入覆盖期较短，建议关注后续入金"
        )
    else:
        plan_sustainability = "尚未配置现金流计划"

    due_items = [
        row for row in guide.get("items", [])
        if row.get("is_execution_day")
    ]
    pending_due_count = sum(
        row.get("execution_status") not in {"已执行", "按规则等待"}
        for row in due_items
    )
    completed_due_count = sum(
        row.get("execution_status") == "已执行" for row in due_items
    )
    paused = [
        row for row in guide.get("items", [])
        if row.get("premium_paused")
    ]
    over_target = [
        row for row in allocation
        if row.get("target_progress_status") == "above_target_amount"
    ]
    if (cash_plan.get("available_cash") or 0.0) <= 0:
        current_action = "可投资现金不足，先保留安全垫"
        action_level = "danger"
    elif completed_due_count and not pending_due_count:
        current_action = f"今日{completed_due_count}项计划已完成，无需调整"
        action_level = "success"
    elif paused:
        current_action = "保持基础计划，暂停高溢价标的增强"
        action_level = "warning"
    elif over_target:
        current_action = "继续执行计划，优先补足低配资产"
        action_level = "warning"
    elif pending_due_count:
        current_action = f"今日有{pending_due_count}项计划待执行"
        action_level = "primary"
    else:
        current_action = "继续执行计划，无需调整"
        action_level = "success"

    return {
        "stage": stage,
        "stage_code": stage_code,
        "cash_ratio": cash_ratio,
        "cash_label": cash.get("label", "—"),
        "plan_sustainability": plan_sustainability,
        "latest_execution": latest_execution,
        "current_action": current_action,
        "action_level": action_level,
        "scheduled_count": discipline_stats["total"].get("scheduled_count", 0),
        "completed_count": discipline_stats["total"].get("completed_count", 0),
        "investment_started_at": (
            investment_started_at.isoformat() if investment_started_at else None
        ),
        "investment_days": investment_days,
    }


def _funding_status(
    period: str | None = None,
    as_of: _date | None = None,
) -> dict:
    """资金状态唯一入口；不在 Dashboard 重复计算覆盖、预算和历史投入。"""
    from monitor import funding_capacity

    return funding_capacity.build_funding_status(
        period=period, as_of=as_of, history_months=6)


def _risk_exposure_star(signals: list[dict], cash: dict, cash_plan: dict,
                        allocation: list[dict]) -> int:
    """根据最新一次市场事实、现金和仓位计算风险暴露。

    viewed_at / handled_at 只是阅读状态，不能改变风险本身。信号列表可能包含多天历史，
    因此只取最新有信号日期，避免旧风险永久压低当前状态。机会等级不等于风险等级，
    这里只识别明确的溢价/极端波动/现金不足类风险枚举。
    """
    dated_signals = [s for s in signals if s.get("ts")]
    latest_date = max((s["ts"][:10] for s in dated_signals), default=None)
    latest_signals = [
        s for s in dated_signals if latest_date and s["ts"].startswith(latest_date)
    ]
    levels = {s.get("level") for s in latest_signals}

    market_penalty = 2 if levels & {"strong", "extreme"} else 1 if "red" in levels else 0
    cash_penalty = int(
        cash.get("level") == "red"
        or cash_plan.get("status") == "insufficient"
    )
    position_penalty = int(any(
        row.get("target_progress_status") == "above_target_amount"
        for row in allocation
    ))
    return max(1, 5 - min(4, market_penalty + cash_penalty + position_penalty))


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
