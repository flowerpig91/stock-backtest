"""P0 domain services for ETF Catalog, Benchmark and user Portfolios."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from datetime import date as _date

from sqlalchemy import or_, select, text

from monitor.database.orm_base import session_scope
from monitor.database.orm_models import (
    BenchmarkCatalogOrm, CashPlanOrm, EtfCatalogOrm,
    InvestmentPlanOrm, PortfolioAllocationV2Orm,
    UserPortfolioOrm,
)
from monitor import snapshot_service
from monitor.services import dashboard_service
from monitor.services.errors import NotFoundError, ValidationError


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _execute_rule(value: str | dict | None) -> dict:
    """将计划规则 JSON 转成查询层可用字段；坏数据按空规则处理。"""
    if isinstance(value, dict):
        return value
    if not value:
        return {}
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}


def _benchmark_code(index_name: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9]+", "_", index_name.strip()).strip("_")
    if normalized:
        return normalized.upper()
    return "INDEX_" + index_name.encode("utf-8").hex()[:24].upper()


def _region(market: str | None) -> str:
    return "overseas" if market and market.upper() in {"QDII", "US", "美股"} else "cn"


def search_etfs(user_id: int, query: str = "", limit: int = 20,
                category: str | None = None) -> list[dict]:
    with session_scope() as session:
        statement = select(EtfCatalogOrm).where(EtfCatalogOrm.enabled == 1)
        if query.strip():
            term = f"%{query.strip()}%"
            statement = statement.where(or_(
                EtfCatalogOrm.code.like(term), EtfCatalogOrm.name.like(term),
                EtfCatalogOrm.index_name.like(term),
                EtfCatalogOrm.search_keywords.like(term),
            ))
        if category == "china":
            statement = statement.where(EtfCatalogOrm.region == "cn")
        elif category == "overseas":
            statement = statement.where(EtfCatalogOrm.region != "cn")
        elif category == "industry":
            statement = statement.where(EtfCatalogOrm.type.like("%行业%"))
        elif category == "commodity":
            statement = statement.where(EtfCatalogOrm.type.like("%商品%"))
        rows = session.scalars(statement.order_by(EtfCatalogOrm.code).limit(limit)).all()
        watched = set(session.execute(text(
            "SELECT instrument_id FROM user_watchlist "
            "WHERE user_id=:user_id AND status='active'"
        ), {"user_id": user_id}).scalars().all())
        planned = set(session.execute(text(
            "SELECT instrument_id FROM investment_plan WHERE user_id=:user_id"
        ), {"user_id": user_id}).scalars().all())
        held = set(session.execute(text(
            "SELECT instrument_id FROM `position` WHERE user_id=:user_id AND shares>0"
        ), {"user_id": user_id}).scalars().all())
        return [_catalog_dict(
            row, session, row.instrument_id in watched,
            row.instrument_id in planned, row.instrument_id in held)
                for row in rows]


def add_user_watchlist(user_id: int, instrument_id: int) -> dict | None:
    """App 只提交内部标的 ID；公共资料由 Catalog 负责。"""
    with session_scope() as session:
        catalog = session.scalar(select(EtfCatalogOrm).where(
            EtfCatalogOrm.instrument_id == int(instrument_id)))
        if catalog is None or not catalog.enabled:
            return None
        code = catalog.code
    from monitor.watchlist_repository import ensure_active
    ensure_active(user_id, instrument_id)
    result = get_etf(user_id, code)
    snapshot_service.invalidate_dashboard(user_id)
    try:
        from monitor.market_data.sync_service import submit_initial_market_data
        groups = submit_initial_market_data(
            code, requested_by_user_id=user_id,
            qdii=bool(catalog.is_qdii), history_days=365)
        jobs = [job for group in groups.values() for job in group]
        result["market_data_sync"] = {
            "status": ("ready" if jobs and all(
                job["status"] == "succeeded" for job in jobs) else "pending"),
            "jobs": [{"job_id": job["id"], "data_type": job["data_type"],
                      "status": job["status"]} for job in jobs],
        }
    except Exception as exc:
        result["market_data_sync"] = {
            "status": "schedule_failed", "error": str(exc)}
    return result


def remove_user_watchlist(user_id: int, instrument_id: int) -> bool:
    from monitor.services.watchlist_service import remove_watchlist
    from monitor.instrument_service import code_for_instrument_id
    code = code_for_instrument_id(instrument_id)
    if code is None:
        return False
    try:
        remove_watchlist(user_id, code)
        return True
    except NotFoundError:
        return False


def get_etf(user_id: int, code: str) -> dict | None:
    """Read shared catalog first; fetch and persist metadata only on a miss."""
    code = str(code or "").strip()
    result = _get_local_etf(user_id, code)
    if result is not None:
        return result

    from monitor.market_data.catalog_provider import (
        create_etf_catalog_fetch_gateway, normalize_cn_etf_code,
    )
    if normalize_cn_etf_code(code) is None:
        return None
    metadata = create_etf_catalog_fetch_gateway().fetch_etf(code)
    if metadata is None:
        return None
    _persist_public_etf(metadata)
    return _get_local_etf(user_id, code)


def _get_local_etf(user_id: int, code: str) -> dict | None:
    with session_scope() as session:
        row = session.get(EtfCatalogOrm, code)
        if row is None:
            return None
        watched = session.execute(text(
            "SELECT instrument_id FROM user_watchlist "
            "WHERE user_id=:user_id AND instrument_id=:instrument_id "
            "AND status='active' LIMIT 1"
        ), {"user_id": user_id,
            "instrument_id": row.instrument_id}).scalar_one_or_none() is not None
        planned = session.execute(text(
            "SELECT instrument_id FROM investment_plan "
            "WHERE user_id=:user_id AND instrument_id=:instrument_id LIMIT 1"
        ), {"user_id": user_id,
            "instrument_id": row.instrument_id}).scalar_one_or_none() is not None
        held = session.execute(text(
            "SELECT instrument_id FROM `position` "
            "WHERE user_id=:user_id AND instrument_id=:instrument_id "
            "AND shares>0 LIMIT 1"
        ), {"user_id": user_id,
            "instrument_id": row.instrument_id}).scalar_one_or_none() is not None
        return _catalog_dict(row, session, watched, planned, held)


def _persist_public_etf(metadata) -> None:
    """Persist provider discovery as public product and instrument master data."""
    now = _now()
    with session_scope() as session:
        catalog = session.get(EtfCatalogOrm, metadata.code)
        if catalog is None:
            catalog = EtfCatalogOrm(
                code=metadata.code, name=metadata.name, created_at=now,
            )
            session.add(catalog)
        catalog.name = metadata.name
        catalog.index_name = metadata.index_name
        catalog.market = metadata.market
        catalog.region = metadata.region
        catalog.type = metadata.type
        catalog.currency = metadata.currency
        catalog.is_qdii = int(metadata.is_qdii)
        catalog.enabled = 1
        catalog.search_keywords = " ".join(filter(None, (
            metadata.code, metadata.name, metadata.index_name,
        )))
        catalog.updated_at = now
        # Nested repositories reuse this session, so catalog, instrument and
        # provider symbols either commit together or roll back together.
        from monitor.market_data.sync_service import ensure_legacy_instrument
        instrument = ensure_legacy_instrument(
            metadata.code, "CN", name=metadata.name, currency=metadata.currency)
        catalog.instrument_id = instrument.instrument_id


def _catalog_dict(row, session, watched: bool, planned: bool, held: bool) -> dict:
    benchmark = session.get(BenchmarkCatalogOrm, row.benchmark_id) if row.benchmark_id else None
    return {
        "instrument_id": row.instrument_id,
        "code": row.code, "name": row.name, "benchmark_id": row.benchmark_id,
        "benchmark_code": benchmark.benchmark_code if benchmark else None,
        "index_name": row.index_name, "market": row.market, "region": row.region,
        "type": row.type, "qdii": bool(row.is_qdii), "currency": row.currency,
        "is_watched": watched, "is_held": held, "has_plan": planned,
    }


def get_or_create_default_portfolio(user_id: int) -> UserPortfolioOrm:
    with session_scope() as session:
        row = session.scalar(select(UserPortfolioOrm).where(
            UserPortfolioOrm.user_id == user_id,
            UserPortfolioOrm.is_default == 1,
        ))
        if row is None:
            row = UserPortfolioOrm(
                user_id=user_id, name="我的长期组合", status="draft",
                is_default=1, created_at=_now(),
            )
            session.add(row)
            session.flush()
        session.expunge(row)
        return row


def portfolio_detail(user_id: int) -> dict:
    portfolio = get_or_create_default_portfolio(user_id)
    with session_scope() as session:
        allocations = session.scalars(select(PortfolioAllocationV2Orm).where(
            PortfolioAllocationV2Orm.portfolio_id == portfolio.id,
        ).order_by(PortfolioAllocationV2Orm.id)).all()
        active = [row for row in allocations if row.status == "active"]
        if active:
            items = [_portfolio_allocation_dict(row, session) for row in active]
            source = "portfolio"
        else:
            items = []
            source = "unconfigured"
        total = sum(float(row["target_weight"]) for row in items)
        cash_weight = sum(
            float(row["target_weight"]) for row in items
            if row["asset_type"] == "cash"
        )
        equity_weight = sum(
            float(row["target_weight"]) for row in items
            if row["asset_type"] != "cash"
        )
        return {
            "id": portfolio.id, "name": portfolio.name, "status": portfolio.status,
            "is_default": bool(portfolio.is_default),
            "allocations": items,
            "target_weight_total": round(total, 6),
            "equity_target_weight": round(equity_weight, 6),
            "cash_target_weight": round(cash_weight, 6),
            "is_balanced": abs(total - 1.0) < 0.000001,
            "data_status": "configured" if items else "unconfigured",
            "source": source,
        }


def _portfolio_allocation_dict(row: PortfolioAllocationV2Orm, session) -> dict:
    name = row.asset_key
    if row.asset_type == "cash":
        name = "现金"
    elif row.asset_type == "etf":
        etf = session.get(EtfCatalogOrm, row.asset_key)
        name = etf.name if etf else row.asset_key
    elif row.asset_type == "benchmark":
        benchmark = session.scalar(select(BenchmarkCatalogOrm).where(
            BenchmarkCatalogOrm.benchmark_code == row.asset_key,
        ))
        name = benchmark.name if benchmark else row.asset_key
    return {
        "id": row.id, "asset_type": row.asset_type,
        "asset_key": row.asset_key, "display_name": name,
        "target_weight": float(row.target_weight),
        "min_weight": (float(row.min_weight) if row.min_weight is not None else None),
        "max_weight": (float(row.max_weight) if row.max_weight is not None else None),
        "status": row.status,
    }


def set_portfolio_allocation(user_id: int, asset_type: str, asset_key: str,
                             target_weight: float,
                             min_weight: float | None = None,
                             max_weight: float | None = None) -> dict:
    _validate_allocation(asset_type, asset_key, target_weight, min_weight, max_weight)
    portfolio = get_or_create_default_portfolio(user_id)
    now = _now()
    with session_scope() as session:
        row = session.scalar(select(PortfolioAllocationV2Orm).where(
            PortfolioAllocationV2Orm.portfolio_id == portfolio.id,
            PortfolioAllocationV2Orm.asset_type == asset_type,
            PortfolioAllocationV2Orm.asset_key == asset_key,
        ))
        if row is None:
            row = PortfolioAllocationV2Orm(
                portfolio_id=portfolio.id, asset_type=asset_type,
                asset_key=asset_key, target_weight=target_weight,
                min_weight=min_weight, max_weight=max_weight,
                status="active", created_at=now,
            )
            session.add(row)
        else:
            row.target_weight = target_weight
            row.min_weight = min_weight
            row.max_weight = max_weight
            row.status = "active"
            row.updated_at = now
    snapshot_service.invalidate_dashboard(user_id)
    return portfolio_detail(user_id)


def replace_portfolio_allocations(user_id: int, allocations: list[dict]) -> dict:
    """Atomically replace a portfolio target after validating ETF + CASH = 100%."""
    if not allocations:
        raise ValidationError("组合至少需要一个资产目标")
    identities: set[tuple[str, str]] = set()
    total = 0.0
    normalized: list[dict] = []
    for item in allocations:
        asset_type = str(item["asset_type"]).lower()
        asset_key = "cash" if asset_type == "cash" else str(item["asset_key"])
        weight = float(item["target_weight"])
        min_weight = item.get("min_weight")
        max_weight = item.get("max_weight")
        _validate_allocation(asset_type, asset_key, weight, min_weight, max_weight)
        identity = (asset_type, asset_key)
        if identity in identities:
            raise ValidationError(f"组合中存在重复资产：{asset_type}/{asset_key}")
        identities.add(identity)
        total += weight
        normalized.append({
            "asset_type": asset_type, "asset_key": asset_key,
            "target_weight": weight, "min_weight": min_weight,
            "max_weight": max_weight,
        })
    if abs(total - 1.0) > 0.000001:
        raise ValidationError(f"ETF 与现金目标比例合计必须为 100%，当前为 {total:.2%}")

    portfolio = get_or_create_default_portfolio(user_id)
    now = _now()
    with session_scope() as session:
        rows = session.scalars(select(PortfolioAllocationV2Orm).where(
            PortfolioAllocationV2Orm.portfolio_id == portfolio.id,
        )).all()
        by_identity = {(row.asset_type, row.asset_key): row for row in rows}
        active_identities = set()
        for item in normalized:
            identity = (item["asset_type"], item["asset_key"])
            active_identities.add(identity)
            row = by_identity.get(identity)
            if row is None:
                row = PortfolioAllocationV2Orm(
                    portfolio_id=portfolio.id, created_at=now, **item)
                session.add(row)
            else:
                row.target_weight = item["target_weight"]
                row.min_weight = item["min_weight"]
                row.max_weight = item["max_weight"]
            row.status = "active"
            row.updated_at = now
        for identity, row in by_identity.items():
            if identity not in active_identities and row.status == "active":
                row.status = "inactive"
                row.updated_at = now
        stored_portfolio = session.get(UserPortfolioOrm, portfolio.id)
        stored_portfolio.status = "active"
        stored_portfolio.updated_at = now
    snapshot_service.invalidate_dashboard(user_id)
    return portfolio_detail(user_id)


def _validate_allocation(asset_type: str, asset_key: str, target_weight: float,
                         min_weight: float | None, max_weight: float | None) -> None:
    if asset_type not in {"etf", "cash"}:
        raise ValidationError("asset_type 仅支持 ETF 或 CASH")
    if asset_type == "cash" and asset_key.lower() != "cash":
        raise ValidationError("现金资产的 asset_key 必须为 cash")
    if not 0 <= float(target_weight) <= 1:
        raise ValidationError("target_weight 必须在 0 到 1 之间")
    if min_weight is not None and not 0 <= float(min_weight) <= float(target_weight):
        raise ValidationError("min_weight 必须在 0 到 target_weight 之间")
    if max_weight is not None and not float(target_weight) <= float(max_weight) <= 1:
        raise ValidationError("max_weight 必须在 target_weight 到 1 之间")


def onboarding_steps(user_id: int) -> dict:
    with session_scope() as session:
        has_watchlist = session.execute(text(
            "SELECT instrument_id FROM user_watchlist "
            "WHERE user_id=:user_id AND status='active' LIMIT 1"
        ), {"user_id": user_id}).scalar_one_or_none() is not None
        has_plan = session.execute(text(
            "SELECT code FROM investment_plan WHERE user_id=:user_id "
            "AND status IN ('active','paused') LIMIT 1"
        ), {"user_id": user_id}).scalar_one_or_none() is not None
        has_cash = session.execute(text(
            "SELECT id FROM cash_plan WHERE user_id=:user_id "
            "AND min_cash IS NOT NULL LIMIT 1"
        ), {"user_id": user_id}).scalar_one_or_none() is not None
    steps = [
        {"key": "watchlist", "completed": has_watchlist},
        {"key": "plan", "completed": has_plan},
        {"key": "cash", "completed": has_cash},
    ]
    next_step = next((row["key"] for row in steps if not row["completed"]), None)
    return {"steps": steps, "next_step": next_step, "completed": next_step is None}


def cash_allocation(user_id: int) -> dict:
    current_period = _date.today().strftime("%Y-%m")
    today = _date.today()
    planning_end = today + timedelta(days=30)
    with session_scope() as session:
        plan = session.execute(text(
            "SELECT min_cash,monthly_invest_capacity,investment_capacity_source,"
            "capacity_updated_at FROM cash_plan "
            "WHERE user_id=:user_id ORDER BY id LIMIT 1"
        ), {"user_id": user_id}).mappings().first()
        balance = session.execute(text(
            "SELECT balance FROM account_funds WHERE user_id=:user_id "
            "ORDER BY date DESC,id DESC LIMIT 1"
        ), {"user_id": user_id}).scalar_one_or_none()
        pending = session.execute(text(
            "SELECT COALESCE(SUM(e.suggested_amount-e.actual_amount),0) "
            "FROM plan_execution e "
            "JOIN investment_plan p ON p.id=e.plan_id AND p.user_id=e.user_id "
            "WHERE e.user_id=:user_id AND p.status='active' "
            "AND e.status='pending' AND e.suggested_amount>e.actual_amount"
        ), {"user_id": user_id}).scalar_one()
        actual_rows = session.execute(text(
            "SELECT code,scheduled_date,actual_amount FROM plan_execution "
            "WHERE user_id=:user_id AND scheduled_date>=:start AND scheduled_date<=:end"
        ), {"user_id": user_id, "start": today.isoformat(),
            "end": planning_end.isoformat()}).mappings().all()
        active_plans = session.execute(text(
            "SELECT p.code,p.frequency,p.amount,p.execute_rule,p.status," 
            "COALESCE(e.name,p.code) AS name FROM investment_plan p "
            "LEFT JOIN etf_catalog e ON e.code=p.code "
            "WHERE p.user_id=:user_id AND p.status='active'"
        ), {"user_id": user_id}).mappings().all()
        current_budget = session.execute(text(
            "SELECT planned_amount,updated_at FROM investment_budget "
            "WHERE user_id=:user_id AND period=:period AND status='active' "
            "ORDER BY id DESC LIMIT 1"
        ), {"user_id": user_id, "period": current_period}).mappings().first()
    total_cash = float(balance or 0)
    min_cash = float((plan or {}).get("min_cash") or 0)
    pending_commitments = max(0.0, float(pending or 0))
    from monitor.plan_execution_service import scheduled_dates
    actual_by_schedule = {
        (row["code"], row["scheduled_date"]): float(row.get("actual_amount") or 0)
        for row in actual_rows
    }
    planned_by_code: dict[str, dict] = {}
    for plan_row in active_plans:
        investment_plan = dict(plan_row)
        rule = _execute_rule(investment_plan.pop("execute_rule", None))
        investment_plan["weekday"] = rule.get("weekday")
        investment_plan["start_date"] = rule.get("start_date")
        amount = max(0.0, float(investment_plan.get("amount") or 0))
        if amount <= 0:
            continue
        for scheduled in scheduled_dates(investment_plan, today, planning_end):
            remaining = max(0.0, amount - actual_by_schedule.get(
                (investment_plan["code"], scheduled.isoformat()), 0.0))
            if remaining <= 0:
                continue
            item = planned_by_code.setdefault(investment_plan["code"], {
                "code": investment_plan["code"], "name": investment_plan["name"], "amount": 0.0,
                "next_date": scheduled.isoformat(),
            })
            item["amount"] += remaining
    planned_items = [{**item, "amount": round(item["amount"], 2)}
                     for item in planned_by_code.values()]
    planned_30d = round(sum(item["amount"] for item in planned_items), 2)
    investment_reserve = max(0.0, total_cash - min_cash)
    available = max(0.0, investment_reserve - pending_commitments)
    monthly_planned = round(sum(
        float(row.get("amount") or 0)
        * (4.0 if row.get("frequency") == "weekly" else 1.0)
        for row in active_plans
    ), 2)
    explicit_capacity = (
        float(plan["monthly_invest_capacity"])
        if plan and plan.get("monthly_invest_capacity") is not None else None
    )
    budget_capacity = (
        float(current_budget["planned_amount"])
        if current_budget and current_budget.get("planned_amount") is not None else None
    )
    # 兼容 Web 已有“投资账户入金计划”：尚未单独设置持续投资能力时，
    # 本月 active 入金计划就是用户已经确认的当月新增资金能力。
    capacity = explicit_capacity if explicit_capacity is not None else budget_capacity
    capacity_origin = (
        "explicit" if explicit_capacity is not None else
        ("investment_budget" if budget_capacity is not None else None)
    )
    pressure = round(monthly_planned / capacity, 4) if capacity and capacity > 0 else None
    remaining = round(capacity - monthly_planned, 2) if capacity is not None else None
    coverage = round(total_cash / monthly_planned, 1) if monthly_planned > 0 else None
    coverage_until = (
        (today + timedelta(days=round(coverage * 30.4375))).isoformat()
        if coverage is not None else None
    )
    if pressure is None:
        pressure_status, pressure_label = "unconfigured", "尚未设置"
    elif pressure < 0.7:
        pressure_status, pressure_label = "low", "投资压力较低"
    elif pressure <= 1:
        pressure_status, pressure_label = "normal", "投资计划正常"
    else:
        pressure_status, pressure_label = "high", "投入压力较高"
    pressure_message = (
        "当前计划投入超过设定投资能力，请关注现金储备。"
        if pressure_status == "high" else None
    )
    return {
        "as_of": _date.today().isoformat(), "total_cash": round(total_cash, 2),
        "emergency_reserve": round(min_cash, 2),
        "investment_reserve": round(investment_reserve, 2),
        "pending_commitments": round(pending_commitments, 2),
        "planned_investment_30d": planned_30d,
        "planned_investment_items": planned_items,
        "planning_window_end": planning_end.isoformat(),
        "available_to_invest": round(available, 2),
        "monthly_invest_capacity": capacity,
        "investment_capacity_source": (
            plan.get("investment_capacity_source") if plan else None),
        "investment_capacity_updated_at": (
            plan.get("capacity_updated_at") if explicit_capacity is not None and plan
            else (current_budget.get("updated_at") if current_budget else None)),
        "investment_capacity_origin": capacity_origin,
        "monthly_planned_investment": monthly_planned,
        "remaining_monthly_capacity": remaining,
        "investment_pressure": pressure,
        "investment_pressure_status": pressure_status,
        "investment_pressure_label": pressure_label,
        "investment_capacity_message": pressure_message,
        "cash_coverage_months": coverage,
        "cash_coverage_until": coverage_until,
        "capacity_configured": capacity is not None,
        "data_status": "fresh" if plan else "unconfigured",
    }


def user_status(user_id: int) -> dict:
    today = _date.today()
    with session_scope() as session:
        rule_rows = session.execute(text(
            "SELECT execute_rule FROM investment_plan WHERE user_id=:user_id "
            "AND status IN ('active','paused')"
        ), {"user_id": user_id}).scalars().all()
        execution = session.execute(text(
            "SELECT COUNT(*) AS total,"
            "SUM(CASE WHEN status='completed' THEN 1 ELSE 0 END) AS completed,"
            "SUM(CASE WHEN status='missed' THEN 1 ELSE 0 END) AS missed "
            "FROM plan_execution WHERE user_id=:user_id AND scheduled_date<=:today"
        ), {"user_id": user_id, "today": today.isoformat()}).mappings().one()
        investment_started_at = session.execute(text(
            "SELECT MIN(date) FROM trade_logs WHERE user_id=:user_id "
            "AND action='buy' AND net_amount>0 AND "
            "(execution_type IN ('scheduled_dca','enhanced_dca') "
            "OR plan_execution_id IS NOT NULL)"
        ), {"user_id": user_id}).scalar_one_or_none()
        portfolio = session.scalar(select(UserPortfolioOrm).where(
            UserPortfolioOrm.user_id == user_id,
            UserPortfolioOrm.is_default == 1,
        ))

    start_dates = [
        rule.get("start_date") for value in rule_rows
        if (rule := _execute_rule(value)).get("start_date")
    ]
    first_start = min(start_dates) if start_dates else None
    if not first_start:
        stage = "preparing"
    else:
        start = _date.fromisoformat(first_start)
        stage = "building" if (today - start).days < 183 else "maintaining"
    cash = cash_allocation(user_id)
    cash_status = (
        "unconfigured" if cash["data_status"] == "unconfigured"
        else "insufficient" if cash["total_cash"] < cash["emergency_reserve"]
        else "healthy" if cash["available_to_invest"] > 0 else "attention"
    )
    total = int(execution["total"] or 0)
    missed = int(execution["missed"] or 0)
    completed = int(execution["completed"] or 0)
    investment_days = (
        max(0, (today - _date.fromisoformat(investment_started_at)).days + 1)
        if investment_started_at else 0
    )
    execution_status = (
        "not_started" if total == 0 else "behind" if missed >= 2
        else "attention" if missed else "good"
    )
    labels = {
        "preparing": "准备期", "building": "建仓期", "maintaining": "维护期",
        "unconfigured": "尚未配置", "insufficient": "现金不足",
        "attention": "需要关注", "healthy": "现金充足",
        "not_started": "尚未开始", "behind": "执行落后", "good": "执行良好",
    }
    return {
        "as_of": today.isoformat(), "investment_stage": stage,
        "investment_stage_label": labels[stage],
        "risk_level": "balanced" if portfolio and portfolio.status == "active" else "unconfigured",
        "risk_level_label": "风险均衡" if portfolio and portfolio.status == "active" else "尚未配置",
        "cash_status": cash_status, "cash_status_label": labels[cash_status],
        "execution_status": execution_status,
        "execution_status_label": labels[execution_status],
        "investment_started_at": investment_started_at,
        "investment_days": investment_days,
        "facts": {"completed_count": completed, "missed_count": missed},
        "rule_version": "user-status-1.0", "data_status": "fresh",
    }


def onboarding_status(user_id: int) -> dict:
    result = onboarding_steps(user_id)
    states = {row["key"]: row["completed"] for row in result["steps"]}
    return {
        "has_watchlist": states["watchlist"],
        "has_plan": states["plan"],
        "has_cash_plan": states["cash"],
        "next_step": result["next_step"],
    }


def opportunities(user_id: int, limit: int) -> dict:
    result = snapshot_service.opportunities(user_id, limit)
    if result["as_of"] is None:
        snapshot_service.attach_snapshot_chain(
            user_id, dashboard_service.build_dashboard(user_id))
        result = snapshot_service.opportunities(user_id, limit)
    return result


def opportunity_history(
    user_id: int, code: str, start: str | None, end: str | None, limit: int
) -> dict:
    return snapshot_service.opportunity_history(user_id, code, start, end, limit)


def observation_detail(user_id: int, code: str) -> dict:
    result = snapshot_service.observation_detail(user_id, code)
    if result is None:
        raise NotFoundError("该 ETF 暂无已保存的市场观察")
    return result


def opportunity_history_detail(user_id: int, code: str, snapshot_date: str) -> dict:
    result = snapshot_service.opportunity_history(
        user_id, code, snapshot_date, snapshot_date, 1)
    if not result["items"]:
        raise NotFoundError("该日期没有已保存的机会判断")
    return result["items"][0]
