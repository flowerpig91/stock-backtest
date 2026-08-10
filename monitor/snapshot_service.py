"""Persist and read the one-way market -> user decision -> dashboard snapshot chain."""
from __future__ import annotations

import json
from datetime import date, datetime

from sqlalchemy import select

from monitor import database as db
from monitor.database.orm_base import session_scope
from monitor.database.orm_models import (
    DashboardSnapshotOrm, EtfOpportunitySnapshotOrm, UserDecisionSnapshotOrm,
)


RULE_VERSION = "portfolio-rule-2026.08.1"


def _short_action_label(action: str | None) -> str:
    # 与 Dashboard 的展示契约保持一致；不覆盖可供详情页阅读的完整 action_label。
    return {
        "enhance": "条件增强", "enhanced_dca": "条件增强", "boost": "条件增强",
        "increase_dca": "条件增强",
        "base": "按计划", "base_purchase": "按计划", "keep_base_dca": "按计划",
        "no_action": "暂不操作", "observe": "正常观察",
        "observe_opportunity": "重点观察", "wait": "等待条件",
        "wait_for_premium": "等待溢价", "pause_extra_purchase": "暂停增强",
        "pause_purchase": "暂停买入", "reduce_dca": "降低投入",
        "reduce_priority": "降低优先级", "rebalance_needed": "检查配置",
        "target_reached": "目标已达成", "data_pending": "数据待更新",
    }.get(str(action or ""), "保持计划")


def _observation_action_label(market_action: str | None, level: int) -> str:
    """市场观察页只表达市场事实，不混入定投执行日或用户计划动作。"""
    if market_action == "wait_for_premium":
        return "等待溢价回落"
    if level >= 2:
        return "进入重点观察"
    if level == 1:
        return "保持关注"
    return "继续观察"


def _next_observation_condition(market_action: str | None, level: int) -> str:
    if market_action == "wait_for_premium":
        return "等待场内溢价回落至规则阈值"
    return {
        0: "回撤达到 -10%，进入关注区",
        1: "回撤达到 -15%，进入机会区",
        2: "回撤达到 -25%，进入深度机会区",
    }.get(level, "回撤达到 -30% 或市场条件变化后重新评估")


def _opportunity_grade_label(level: int) -> str | None:
    return {1: "一级观察", 2: "二级观察", 3: "深度观察"}.get(level)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _opportunity_level(item: dict) -> int:
    explicit = item.get("opportunity_level")
    if explicit is not None:
        return max(0, min(3, int(explicit)))
    return {
        "extreme": 3, "opportunity": 2, "watch": 1, "normal": 0,
        "unknown": 0,
    }.get(str(item.get("zone") or "unknown"), 0)


def _market_action(item: dict, level: int) -> str:
    premium = str(item.get("premium_status") or "")
    if premium in {"elevated", "historical_high", "extreme"}:
        return "wait_for_premium"
    if item.get("pct_from_high") is None:
        return "data_pending"
    return "observe_opportunity" if level >= 2 else "observe"


def _public_reason(item: dict, level: int) -> str:
    if item.get("pct_from_high") is None:
        return "历史行情不足，等待市场事实更新"
    premium = item.get("premium_rate")
    if str(item.get("premium_status") or "") in {
        "elevated", "historical_high", "extreme",
    }:
        return f"当前回撤 {item['pct_from_high']:.1f}%，但场内溢价 {premium:.1f}%" \
            if premium is not None else "当前存在回撤观察事实，但场内溢价偏高"
    labels = {3: "进入深度回撤观察区", 2: "进入回撤机会观察区", 1: "接近观察条件"}
    return labels.get(level, "市场位置处于正常观察范围")


def attach_snapshot_chain(user_id: int, dashboard: dict) -> dict:
    """Attach source IDs and persist all three snapshot levels atomically enough.

    Opportunity rows contain only public market facts. User actions are stored in
    a separate user-scoped row. Dashboard persists the final read model and IDs.
    """
    snapshot_date = str(dashboard.get("as_of") or date.today().isoformat())
    generated_at = _now()
    guide = dashboard.get("investment_guide") or {}
    items = guide.get("items") or []

    with session_scope() as session:
        for item in items:
            code = str(item.get("code") or "").strip()
            if not code:
                continue
            metric_rows = db.get_range_metrics(code, range_type="52w", limit=1)
            metric = metric_rows[0] if metric_rows else {}
            level = _opportunity_level(item)
            opportunity = session.scalar(select(EtfOpportunitySnapshotOrm).where(
                EtfOpportunitySnapshotOrm.code == code,
                EtfOpportunitySnapshotOrm.date == snapshot_date,
                EtfOpportunitySnapshotOrm.rule_version == RULE_VERSION,
            ))
            if opportunity is None:
                opportunity = EtfOpportunitySnapshotOrm(
                    code=code, date=snapshot_date, rule_version=RULE_VERSION,
                    generated_at=generated_at,
                )
                session.add(opportunity)
                session.flush()
            opportunity.pct_from_high = item.get("pct_from_high")
            opportunity.position_52w_pct = (
                item.get("position_52w_pct")
                if item.get("position_52w_pct") is not None
                else metric.get("position_pct")
            )
            opportunity.premium_pct = item.get("premium_rate")
            opportunity.opportunity_level = level
            opportunity.opportunity_label = item.get("zone_label")
            opportunity.market_action = _market_action(item, level)
            opportunity.reason = _public_reason(item, level)
            opportunity.reason_codes = json.dumps(
                item.get("reason_codes") or [], ensure_ascii=False,
            )
            opportunity.data_status = (
                "fresh" if opportunity.pct_from_high is not None else "pending"
            )
            opportunity.generated_at = generated_at

            decision = session.scalar(select(UserDecisionSnapshotOrm).where(
                UserDecisionSnapshotOrm.user_id == user_id,
                UserDecisionSnapshotOrm.opportunity_snapshot_id == opportunity.id,
                UserDecisionSnapshotOrm.rule_version == RULE_VERSION,
            ))
            if decision is None:
                decision = UserDecisionSnapshotOrm(
                    user_id=user_id, opportunity_snapshot_id=opportunity.id,
                    code=code, date=snapshot_date, rule_version=RULE_VERSION,
                    final_action=str(item.get("action") or "observe"),
                    generated_at=generated_at,
                )
                session.add(decision)
                session.flush()
            decision.final_action = str(item.get("action") or "observe")
            decision.action_label = item.get("action_label") or item.get("execution")
            decision.reason = item.get("explanation") or item.get("execution")
            decision.next_trigger = item.get("next_trigger")
            decision.data_status = opportunity.data_status
            decision.generated_at = generated_at

            item["opportunity_level"] = level
            item["opportunity_snapshot_id"] = opportunity.id
            item["user_decision_snapshot_id"] = decision.id
            item["position_52w_pct"] = opportunity.position_52w_pct
            item["snapshot_date"] = snapshot_date
            item["rule_version"] = RULE_VERSION
            item["data_status"] = decision.data_status

        dashboard["snapshot_date"] = snapshot_date
        dashboard["rule_version"] = RULE_VERSION
        dashboard["data_status"] = "fresh"
        dashboard["generated_at"] = generated_at

        row = session.scalar(select(DashboardSnapshotOrm).where(
            DashboardSnapshotOrm.user_id == user_id,
            DashboardSnapshotOrm.snapshot_date == snapshot_date,
            DashboardSnapshotOrm.rule_version == RULE_VERSION,
        ))
        if row is None:
            row = DashboardSnapshotOrm(
                user_id=user_id, snapshot_date=snapshot_date,
                rule_version=RULE_VERSION, generated_at=generated_at,
                payload="{}",
            )
            session.add(row)
        row.data_status = "fresh"
        row.generated_at = generated_at
        row.payload = json.dumps(dashboard, ensure_ascii=False, separators=(",", ":"))
    return dashboard


def latest_dashboard(user_id: int, snapshot_date: str | None = None) -> dict | None:
    statement = select(DashboardSnapshotOrm).where(
        DashboardSnapshotOrm.user_id == user_id,
        DashboardSnapshotOrm.data_status == "fresh",
    )
    if snapshot_date:
        statement = statement.where(DashboardSnapshotOrm.snapshot_date == snapshot_date)
    statement = statement.order_by(
        DashboardSnapshotOrm.snapshot_date.desc(), DashboardSnapshotOrm.id.desc(),
    ).limit(1)
    with session_scope() as session:
        row = session.scalar(statement)
        return json.loads(row.payload) if row else None


def invalidate_dashboard(user_id: int) -> None:
    with session_scope() as session:
        rows = session.scalars(select(DashboardSnapshotOrm).where(
            DashboardSnapshotOrm.user_id == user_id,
            DashboardSnapshotOrm.data_status == "fresh",
        )).all()
        for row in rows:
            row.data_status = "stale"


def invalidate_all_dashboards() -> None:
    """行情扫描完成后让所有用户在下次打开首页时重建决策快照。"""
    with session_scope() as session:
        rows = session.scalars(select(DashboardSnapshotOrm).where(
            DashboardSnapshotOrm.data_status == "fresh",
        )).all()
        for row in rows:
            row.data_status = "stale"


def opportunities(user_id: int, limit: int = 100) -> dict:
    """Read latest saved public facts joined to this user's saved decisions."""
    relevant_codes = (
        set(db.watchlist_codes(user_id))
        | {row["code"] for row in db.get_investment_plans(user_id=user_id)}
        | {row.code for row in db.get_positions(user_id, nonzero=True)}
    )
    if not relevant_codes:
        return _empty_opportunities()
    with session_scope() as session:
        latest_date = session.scalar(
            select(EtfOpportunitySnapshotOrm.date).join(
                UserDecisionSnapshotOrm,
                UserDecisionSnapshotOrm.opportunity_snapshot_id
                == EtfOpportunitySnapshotOrm.id,
            ).where(UserDecisionSnapshotOrm.user_id == user_id)
            .order_by(EtfOpportunitySnapshotOrm.date.desc()).limit(1)
        )
        if latest_date is None:
            return _empty_opportunities()
        rows = session.execute(
            select(EtfOpportunitySnapshotOrm, UserDecisionSnapshotOrm).join(
                UserDecisionSnapshotOrm,
                UserDecisionSnapshotOrm.opportunity_snapshot_id
                == EtfOpportunitySnapshotOrm.id,
            ).where(
                EtfOpportunitySnapshotOrm.date == latest_date,
                UserDecisionSnapshotOrm.user_id == user_id,
            ).order_by(
                EtfOpportunitySnapshotOrm.opportunity_level.desc(),
                EtfOpportunitySnapshotOrm.code,
            ).limit(limit)
        ).all()
        watched_codes = set(db.watchlist_codes(user_id))
        items = []
        for market, decision in rows:
            if market.code not in relevant_codes:
                continue
            info = db.get_etf_info(market.code)
            position = db.get_position(user_id, market.code)
            plan = db.get_investment_plan(market.code, user_id)
            watch = db.get_watch_item(
                market.code, user_id) if market.code in watched_codes else None
            items.append({
                "code": market.code,
                "name": info.name if info else market.code,
                "opportunity_level": market.opportunity_level,
                "opportunity_label": market.opportunity_label,
                "opportunity_grade_label": _opportunity_grade_label(
                    market.opportunity_level),
                "market_action": market.market_action,
                "market_action_label": _observation_action_label(
                    market.market_action, market.opportunity_level),
                "market_reason": market.reason,
                "final_action": decision.final_action,
                "action_label": decision.action_label,
                "action_short_label": _short_action_label(decision.final_action),
                "pct_from_high": market.pct_from_high,
                "position_52w_pct": market.position_52w_pct,
                "premium_pct": market.premium_pct,
                "premium_status": (
                    "not_applicable" if not info or not info.is_qdii
                    else "waiting" if market.market_action == "wait_for_premium"
                    else "acceptable"
                ),
                "is_held": bool(position and position.shares > 0),
                "has_active_plan": bool(plan and plan.get("status") == "active"),
                "is_watched": market.code in watched_codes,
                "region": (watch or {}).get("region") or "cn",
                "reason": decision.reason or market.reason,
                "next_trigger": decision.next_trigger,
                "next_observation_condition": _next_observation_condition(
                    market.market_action, market.opportunity_level),
                "report_date": market.date,
                "data_status": decision.data_status,
                "opportunity_snapshot_id": market.id,
                "user_decision_snapshot_id": decision.id,
                "rule_version": decision.rule_version,
            })
    waiting = sum(1 for item in items if item["final_action"] in {
        "wait_for_premium", "pause_extra_purchase", "pause_purchase", "wait",
    })
    return {
        "as_of": latest_date,
        "summary": {
            "opportunity_count": sum(
                1 for item in items if item["opportunity_level"] >= 2
            ),
            "waiting_count": waiting,
            "normal_count": sum(
                1 for item in items
                if item["opportunity_level"] < 2
                and item["final_action"] not in {
                    "wait_for_premium", "pause_extra_purchase",
                    "pause_purchase", "wait",
                }
            ),
            "data_pending_count": sum(
                1 for item in items if item["data_status"] != "fresh"
            ),
        },
        "items": items,
    }


def opportunity_history(user_id: int, code: str, start: str | None = None,
                        end: str | None = None, limit: int = 100) -> dict:
    statement = select(EtfOpportunitySnapshotOrm, UserDecisionSnapshotOrm).join(
        UserDecisionSnapshotOrm,
        UserDecisionSnapshotOrm.opportunity_snapshot_id == EtfOpportunitySnapshotOrm.id,
    ).where(
        EtfOpportunitySnapshotOrm.code == code,
        UserDecisionSnapshotOrm.user_id == user_id,
    )
    if start:
        statement = statement.where(EtfOpportunitySnapshotOrm.date >= start)
    if end:
        statement = statement.where(EtfOpportunitySnapshotOrm.date <= end)
    statement = statement.order_by(
        EtfOpportunitySnapshotOrm.date.desc(), EtfOpportunitySnapshotOrm.id.desc(),
    ).limit(limit)
    with session_scope() as session:
        rows = session.execute(statement).all()
        items = [{
            "id": market.id, "code": market.code, "date": market.date,
            "pct_from_high": market.pct_from_high,
            "position_52w_pct": market.position_52w_pct,
            "premium_pct": market.premium_pct,
            "opportunity_level": market.opportunity_level,
            "opportunity_label": market.opportunity_label,
            "market_action": market.market_action,
            "final_action": decision.final_action,
            "action_label": decision.action_label,
            "action_short_label": _short_action_label(decision.final_action),
            "reason": decision.reason or market.reason,
            "next_trigger": decision.next_trigger,
            "rule_version": decision.rule_version,
            "data_status": decision.data_status,
            "opportunity_snapshot_id": market.id,
            "user_decision_snapshot_id": decision.id,
        } for market, decision in rows]
    return {"code": code, "items": items, "total": len(items)}


def observation_detail(user_id: int, code: str) -> dict | None:
    """App 市场观察详情：聚合已保存事实，不抓行情、不生成买卖信号。"""
    latest = opportunities(user_id, 500)
    current = next((row for row in latest["items"] if row["code"] == code), None)
    if current is None:
        return None

    from monitor.market_data.chart_service import observation_chart
    info = db.get_etf_info(code)
    instrument_id = getattr(info, "instrument_id", None) if info else None

    period_labels = {
        "60d": "60日", "120d": "120日", "250d": "250日", "52w": "52周",
    }
    latest_metrics: dict[str, dict] = {}
    for row in db.get_range_metrics(code, limit=400):
        key = str(row.get("range_type") or "")
        if key in period_labels and key not in latest_metrics:
            latest_metrics[key] = row
    price_positions = [{
        "period": key,
        "label": period_labels[key],
        "position_pct": latest_metrics.get(key, {}).get("position_pct"),
        "pct_from_high": latest_metrics.get(key, {}).get("pct_from_high"),
        "as_of": latest_metrics.get(key, {}).get("date"),
    } for key in ("60d", "120d", "250d", "52w")]

    watched = code in set(db.watchlist_codes())
    watch = db.get_watch_item(code) if watched else {}
    is_qdii = bool(watch.get("qdii"))
    premium = {
        "applicable": is_qdii,
        "current_pct": None,
        "historical_percentile": None,
        "status": "not_applicable",
        "status_label": "无需关注溢价",
        "description": "该 ETF 不属于 QDII，当前无需关注场内溢价。",
    }
    if is_qdii:
        rows = db.get_premium_history(code, days=365)
        latest_premium = rows[-1] if rows else None
        from monitor.strategy.premium_analysis import analyze_code
        analysis = analyze_code(
            code, latest_premium.get("premium_pct") if latest_premium else None)
        absolute_status = analysis.get("absolute_status")
        premium_status_label = {
            "discount": "场内折价", "normal": "溢价正常",
            "warning": "溢价需关注", "high": "溢价偏高",
            "extreme": "溢价偏高", "data_invalid": "数据待确认",
        }.get(absolute_status, "数据待更新")
        current_premium = (
            latest_premium.get("premium_pct") if latest_premium else None)
        if current_premium is None:
            premium_description = "溢价数据尚未更新，暂不据此形成判断。"
        elif float(current_premium) <= 0:
            premium_description = "当前场内价格未高于净值，历史位置仅作为辅助参考。"
        elif absolute_status in {"high", "extreme"}:
            premium_description = "当前场内价格明显高于净值，需要关注溢价风险。"
        else:
            premium_description = "当前场内价格略高于净值，继续观察溢价变化。"
        premium = {
            "applicable": True,
            "current_pct": current_premium,
            "historical_percentile": (
                latest_premium.get("percentile_180") if latest_premium else None),
            "status": analysis.get("final_status"),
            "status_label": premium_status_label,
            "description": premium_description,
            "as_of": latest_premium.get("date") if latest_premium else None,
        }

    from monitor import architecture_service
    from monitor.portfolio import asset_calculator
    portfolio = architecture_service.portfolio_detail(user_id)
    target = next((row for row in portfolio.get("allocations", [])
                   if row.get("target_type") == "etf"
                   and row.get("target_key") == code), None)
    today = date.today().isoformat()
    positions = db.get_positions(user_id, nonzero=True)
    prices = {
        row.code: db.get_price_on_or_before(row.code, today) or row.avg_cost
        for row in positions
    }
    assets = asset_calculator.calculate(user_id, prices)
    position = next((row for row in assets.get("positions", [])
                     if row.get("code") == code), None)
    target_amount = (
        float(assets.get("total_asset") or 0) * float(target["target_weight"])
        if target else None
    )
    current_value = float((position or {}).get("market_value") or 0)
    allocation_status = (
        "低于目标配置" if target_amount is not None and current_value < target_amount
        else "达到或高于目标配置" if target_amount is not None else "未设置"
    )
    plan = db.get_investment_plan(code)
    cash_status = architecture_service.user_status(user_id)

    reasons = []
    pct = current.get("pct_from_high")
    if pct is not None:
        reasons.append({"kind": "market", "text": f"距52周高点 {float(pct):.1f}%"})
    position_pct = current.get("position_52w_pct")
    if position_pct is not None:
        description = (
            "当前价格处于52周相对较低区域" if float(position_pct) < 40
            else "当前价格处于52周中间区域" if float(position_pct) < 70
            else "当前价格处于52周相对较高区域"
        )
        reasons.append({"kind": "market", "text": description})
    if allocation_status == "低于目标配置":
        reasons.append({"kind": "allocation", "text": "当前持仓低于目标配置"})

    return {
        **current,
        "price_positions": price_positions,
        "premium": premium,
        "attention_reasons": reasons,
        "risk_notes": ["市场仍存在波动，观察状态不代表未来涨跌。"],
        "personal": {
            "position_market_value": current_value if position else None,
            "plan_frequency": plan.get("frequency") if plan else None,
            "plan_amount": plan.get("normal_amount") if plan else None,
            "plan_status": plan.get("status") if plan else None,
            "target_weight": target.get("target_weight") if target else None,
            "allocation_status": allocation_status,
            "cash_status": cash_status.get("cash_status_label"),
        },
        "history": opportunity_history(user_id, code, limit=30)["items"],
        "market_chart": (
            observation_chart(int(instrument_id)) if instrument_id else None),
        "observation_source": "etf_opportunity_snapshot",
    }


def _empty_opportunities() -> dict:
    return {
        "as_of": None,
        "summary": {
            "opportunity_count": 0, "waiting_count": 0,
            "normal_count": 0, "data_pending_count": 0,
        },
        "items": [],
    }
