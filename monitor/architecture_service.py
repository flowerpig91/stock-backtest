"""P0 domain services for ETF Catalog, Benchmark and user Portfolios."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from datetime import date as _date

from sqlalchemy import or_, select, text

from monitor.database.orm_base import session_scope
from monitor.database.orm_models import (
    AssetAllocationOrm, BenchmarkCatalogOrm, CashPlanOrm, EtfCatalogOrm,
    EtfInfoOrm, InvestmentPlanOrm, PortfolioAllocationV2Orm,
    UserPortfolioOrm,
)
from monitor import snapshot_service
from monitor.services import dashboard_service
from monitor.services.errors import NotFoundError


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _benchmark_code(index_name: str) -> str:
    normalized = re.sub(r"[^A-Za-z0-9]+", "_", index_name.strip()).strip("_")
    if normalized:
        return normalized.upper()
    return "INDEX_" + index_name.encode("utf-8").hex()[:24].upper()


def sync_catalog_from_legacy() -> int:
    """Idempotently mirror legacy ETF metadata into the new public catalog."""
    now = _now()
    synced = 0
    with session_scope() as session:
        for legacy in session.scalars(select(EtfInfoOrm)).all():
            from monitor.instrument_service import ensure_cn_etf
            instrument = ensure_cn_etf(
                legacy.code, name=legacy.name or legacy.code,
                currency=legacy.currency or "CNY")
            legacy.instrument_id = instrument.instrument_id
            benchmark_id = None
            if legacy.index_name:
                code = _benchmark_code(legacy.index_name)
                benchmark = session.scalar(select(BenchmarkCatalogOrm).where(
                    BenchmarkCatalogOrm.benchmark_code == code))
                if benchmark is None:
                    benchmark = BenchmarkCatalogOrm(
                        benchmark_code=code, name=legacy.index_name,
                        market=legacy.market, region=_region(legacy.market),
                        asset_class=legacy.type, created_at=now,
                    )
                    session.add(benchmark)
                    session.flush()
                benchmark_id = benchmark.id

            row = session.get(EtfCatalogOrm, legacy.code)
            if row is None:
                row = EtfCatalogOrm(
                    code=legacy.code, name=legacy.name or legacy.code,
                    created_at=now,
                )
                session.add(row)
            row.name = legacy.name or legacy.code
            row.instrument_id = instrument.instrument_id
            row.benchmark_id = benchmark_id
            row.index_name = legacy.index_name
            row.market = legacy.market
            row.region = _region(legacy.market)
            row.type = legacy.type
            row.currency = legacy.currency
            row.is_qdii = int(bool(legacy.is_qdii))
            row.search_keywords = " ".join(filter(None, (
                legacy.code, legacy.name, legacy.index_name,
            )))
            row.updated_at = now
            synced += 1
    return synced


def _region(market: str | None) -> str:
    return "overseas" if market and market.upper() in {"QDII", "US", "美股"} else "cn"


def search_etfs(user_id: int, query: str = "", limit: int = 20,
                category: str | None = None) -> list[dict]:
    sync_catalog_from_legacy()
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
            "SELECT instrument_id FROM portfolio WHERE user_id=:user_id AND shares>0"
        ), {"user_id": user_id}).scalars().all())
        return [_catalog_dict(
            row, session, row.instrument_id in watched,
            row.instrument_id in planned, row.instrument_id in held)
                for row in rows]


def add_user_watchlist(user_id: int, instrument_id: int) -> dict | None:
    """App 只提交内部标的 ID；公共资料由 Catalog 负责。"""
    sync_catalog_from_legacy()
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
    sync_catalog_from_legacy()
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
            "SELECT instrument_id FROM portfolio "
            "WHERE user_id=:user_id AND instrument_id=:instrument_id "
            "AND shares>0 LIMIT 1"
        ), {"user_id": user_id,
            "instrument_id": row.instrument_id}).scalar_one_or_none() is not None
        return _catalog_dict(row, session, watched, planned, held)


def _persist_public_etf(metadata) -> None:
    """Persist provider discovery as public product and instrument master data."""
    now = _now()
    with session_scope() as session:
        legacy = session.get(EtfInfoOrm, metadata.code)
        if legacy is None:
            legacy = EtfInfoOrm(code=metadata.code)
            session.add(legacy)
        legacy.name = metadata.name
        legacy.market = metadata.market
        legacy.type = metadata.type
        legacy.index_name = metadata.index_name
        legacy.currency = metadata.currency
        legacy.is_qdii = int(metadata.is_qdii)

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
        legacy.instrument_id = instrument.instrument_id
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
    sync_catalog_from_legacy()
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
            items = _legacy_portfolio_allocations(user_id, session)
            source = "legacy_allocation_bridge" if items else "unconfigured"
        total = sum(float(row["target_weight"]) for row in items)
        cash_weight = sum(
            float(row["target_weight"]) for row in items
            if row["target_type"] == "cash"
        )
        equity_weight = sum(
            float(row["target_weight"]) for row in items
            if row["target_type"] != "cash"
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
    name = row.target_key
    if row.target_type == "cash":
        name = "现金"
    elif row.target_type == "etf":
        etf = session.get(EtfCatalogOrm, row.target_key)
        name = etf.name if etf else row.target_key
    elif row.target_type == "benchmark":
        benchmark = session.scalar(select(BenchmarkCatalogOrm).where(
            BenchmarkCatalogOrm.benchmark_code == row.target_key,
        ))
        name = benchmark.name if benchmark else row.target_key
    return {
        "id": row.id, "target_type": row.target_type,
        "target_key": row.target_key, "display_name": name,
        "target_weight": float(row.target_weight), "status": row.status,
    }


def _legacy_portfolio_allocations(user_id: int, session) -> list[dict]:
    """旧目标配置仍是真实用户数据，按权益目标比例转换为总资产比例。"""
    legacy = session.execute(text(
        "SELECT code,target_weight FROM asset_allocation "
        "WHERE user_id=:user_id ORDER BY code"
    ), {"user_id": user_id}).mappings().all()
    if not legacy:
        return []
    cash_percent = session.execute(text(
        "SELECT param_value FROM strategy_config WHERE user_id=:user_id "
        "AND strategy_name='allocation' AND param_name='cash_target_weight' LIMIT 1"
    ), {"user_id": user_id}).scalar_one_or_none()
    cash_weight = max(0.0, min(1.0, float(cash_percent or 0.0) / 100.0))
    equity_weight = 1.0 - cash_weight
    legacy_total = sum(float(row["target_weight"] or 0.0) for row in legacy)
    if legacy_total <= 0:
        return []
    items = []
    for index, row in enumerate(legacy, start=1):
        etf = session.get(EtfCatalogOrm, row["code"])
        weight = float(row["target_weight"] or 0.0) / legacy_total * equity_weight
        items.append({
            "id": -index, "target_type": "etf", "target_key": row["code"],
            "display_name": etf.name if etf else row["code"],
            "target_weight": round(weight, 6), "status": "active",
        })
    if cash_weight > 0:
        items.append({
            "id": 0, "target_type": "cash", "target_key": "cash",
            "display_name": "现金", "target_weight": round(cash_weight, 6),
            "status": "active",
        })
    return items


def set_portfolio_allocation(user_id: int, target_type: str, target_key: str,
                             target_weight: float) -> dict:
    portfolio = get_or_create_default_portfolio(user_id)
    now = _now()
    with session_scope() as session:
        row = session.scalar(select(PortfolioAllocationV2Orm).where(
            PortfolioAllocationV2Orm.portfolio_id == portfolio.id,
            PortfolioAllocationV2Orm.target_type == target_type,
            PortfolioAllocationV2Orm.target_key == target_key,
        ))
        if row is None:
            row = PortfolioAllocationV2Orm(
                portfolio_id=portfolio.id, target_type=target_type,
                target_key=target_key, target_weight=target_weight,
                status="active", created_at=now,
            )
            session.add(row)
        else:
            row.target_weight = target_weight
            row.status = "active"
            row.updated_at = now
    snapshot_service.invalidate_dashboard(user_id)
    return portfolio_detail(user_id)


def onboarding_steps(user_id: int) -> dict:
    with session_scope() as session:
        has_watchlist = session.execute(text(
            "SELECT instrument_id FROM user_watchlist "
            "WHERE user_id=:user_id AND status='active' LIMIT 1"
        ), {"user_id": user_id}).scalar_one_or_none() is not None
        has_plan = session.execute(text(
            "SELECT code FROM investment_plan WHERE user_id=:user_id "
            "AND status!='disabled' LIMIT 1"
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
            "SELECT COALESCE(SUM(suggested_amount-actual_amount),0) FROM plan_execution "
            "WHERE user_id=:user_id AND status='pending' AND suggested_amount>actual_amount"
        ), {"user_id": user_id}).scalar_one()
        actual_rows = session.execute(text(
            "SELECT code,scheduled_date,actual_amount FROM plan_execution "
            "WHERE user_id=:user_id AND scheduled_date>=:start AND scheduled_date<=:end"
        ), {"user_id": user_id, "start": today.isoformat(),
            "end": planning_end.isoformat()}).mappings().all()
        active_plans = session.execute(text(
            "SELECT p.code,p.frequency,p.normal_amount,p.weekday,p.start_date,p.status," 
            "COALESCE(e.name,p.code) AS name FROM investment_plan p "
            "LEFT JOIN etf_info e ON e.code=p.code "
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
        amount = max(0.0, float(investment_plan.get("normal_amount") or 0))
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
        float(row.get("normal_amount") or 0)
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


def set_investment_capacity(user_id: int, monthly_amount: float,
                            source: str | None) -> dict:
    """保存用户确认的投入能力；不改动计划、执行或资金事实。"""
    now = _now()
    with session_scope() as session:
        existing = session.execute(text(
            "SELECT id FROM cash_plan WHERE user_id=:user_id ORDER BY id LIMIT 1"
        ), {"user_id": user_id}).scalar_one_or_none()
        if existing is None:
            session.execute(text(
                "INSERT INTO cash_plan(id,min_cash,monthly_invest_amount,emergency_months,"
                "monthly_invest_capacity,investment_capacity_source,capacity_created_at,"
                "capacity_updated_at,user_id) VALUES(1,0,0,0,:amount,:source,:now,:now,:user_id)"
            ), {"amount": monthly_amount, "source": source, "now": now,
                "user_id": user_id})
        else:
            session.execute(text(
                "UPDATE cash_plan SET monthly_invest_capacity=:amount,"
                "investment_capacity_source=:source,capacity_updated_at=:now,"
                "capacity_created_at=COALESCE(capacity_created_at,:now) "
                "WHERE id=:id AND user_id=:user_id"
            ), {"amount": monthly_amount, "source": source, "now": now,
                "id": existing, "user_id": user_id})
    snapshot_service.invalidate_dashboard(user_id)
    return cash_allocation(user_id)


def user_status(user_id: int) -> dict:
    today = _date.today()
    with session_scope() as session:
        first_start = session.execute(text(
            "SELECT MIN(start_date) FROM investment_plan WHERE user_id=:user_id "
            "AND status!='disabled'"
        ), {"user_id": user_id}).scalar_one_or_none()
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
