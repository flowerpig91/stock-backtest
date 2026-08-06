from __future__ import annotations

import tempfile
import unittest
from datetime import date as _date
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import text

from monitor import architecture_service, auth, snapshot_service
from monitor.database import orm_base
from monitor.database.orm_base import create_schema, session_scope
from monitor.database.orm_models import EtfInfoOrm, UserOrm
from monitor.database.models import Position, TradeLog
from monitor import database as db
from monitor.database.user_migration import migrate_initial_user
from web.main import app


class ArchitectureV12Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        url = f"sqlite:///{Path(self.tmp.name) / 'architecture-v12.db'}"
        self.db_patch = patch.object(orm_base, "DATABASE_URL", url)
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        orm_base.configure_engine(url)
        create_schema()
        with session_scope() as session:
            session.add(UserOrm(
                username="admin", password_hash=auth.hash_password("admin"),
                display_name="管理员", role="admin", status="active",
                created_at="2026-08-05 10:00:00",
            ))
            session.add(EtfInfoOrm(
                code="510300", name="沪深300ETF", market="A股", type="宽基",
                index_name="CSI300", currency="CNY", is_qdii=0,
            ))
        self.user_id = migrate_initial_user()

    def test_v12_routes_are_registered(self) -> None:
        paths = set(app.openapi()["paths"])
        required = {
            "/api/v1/etfs/search", "/api/v1/etfs/popular",
            "/api/v1/etfs/{code}", "/api/v1/portfolio",
            "/api/v1/user-watchlist/{code}",
            "/api/v1/portfolio/allocation", "/api/v1/onboarding/steps",
            "/api/v1/onboarding/status",
            "/api/v1/cash-allocation", "/api/v1/user/status",
            "/api/v1/investment-capacity",
            "/api/v1/opportunities", "/api/v1/opportunities/history",
            "/api/v1/observations/{code}",
            "/api/v1/opportunities/history/{code}/{snapshot_date}",
        }
        self.assertEqual(required - paths, set())

    def test_catalog_groups_etf_under_benchmark(self) -> None:
        items = architecture_service.search_etfs(self.user_id, "沪深", 20)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["code"], "510300")
        self.assertEqual(items[0]["benchmark_code"], "CSI300")
        self.assertFalse(items[0]["is_watched"])

    def test_app_watchlist_only_accepts_catalog_code(self) -> None:
        added = architecture_service.add_user_watchlist(self.user_id, "510300")
        self.assertIsNotNone(added)
        self.assertTrue(added["is_watched"])
        with session_scope() as session:
            row = session.execute(text(
                "SELECT name,region FROM watchlist WHERE code='510300' "
                "AND user_id=:user_id"
            ), {"user_id": self.user_id}).mappings().one()
        self.assertEqual(row["name"], "沪深300ETF")
        self.assertIsNone(architecture_service.add_user_watchlist(
            self.user_id, "999999"))
        self.assertTrue(architecture_service.remove_user_watchlist(
            self.user_id, "510300"))

    def test_portfolio_allocation_is_separate_from_plan(self) -> None:
        result = architecture_service.set_portfolio_allocation(
            self.user_id, "etf", "510300", 0.35)
        self.assertEqual(result["allocations"][0]["target_weight"], 0.35)
        self.assertFalse(result["is_balanced"])
        with session_scope() as session:
            plan_count = session.execute(text(
                "SELECT COUNT(*) FROM investment_plan WHERE user_id=:user_id"
            ), {"user_id": self.user_id}).scalar_one()
        self.assertEqual(plan_count, 0)

    def test_portfolio_falls_back_to_real_legacy_target_data(self) -> None:
        with session_scope() as session:
            session.execute(text(
                "INSERT INTO asset_allocation(code,category,target_weight,user_id) "
                "VALUES('510300','核心',1,:user_id)"
            ), {"user_id": self.user_id})
            session.execute(text(
                "INSERT INTO strategy_config(strategy_name,param_name,param_value,user_id) "
                "VALUES('allocation','cash_target_weight',10,:user_id)"
            ), {"user_id": self.user_id})
        result = architecture_service.portfolio_detail(self.user_id)
        self.assertEqual(result["source"], "legacy_allocation_bridge")
        self.assertEqual(result["allocations"][0]["display_name"], "沪深300ETF")
        self.assertAlmostEqual(result["equity_target_weight"], 0.9)
        self.assertAlmostEqual(result["cash_target_weight"], 0.1)
        self.assertTrue(result["is_balanced"])

    def test_onboarding_is_computed_by_one_domain_service(self) -> None:
        result = architecture_service.onboarding_steps(self.user_id)
        self.assertEqual(result["next_step"], "watchlist")
        self.assertEqual(
            {row["key"]: row["completed"] for row in result["steps"]},
            {"watchlist": False, "plan": False, "cash": False},
        )

    def test_trade_and_position_sources_are_preserved(self) -> None:
        trade_id = db.insert_trade(TradeLog(
            date="2026-08-05", code="510300", action="buy", shares=100,
            price=4.5, gross_amount=450, fee=0, net_amount=450,
            source="import", source_reference="csv-batch-1",
        ))
        trade = db.get_trades("510300")[0]
        self.assertEqual(trade.id, trade_id)
        self.assertEqual(trade.source, "import")
        self.assertEqual(trade.source_reference, "csv-batch-1")

        db.upsert_position(Position(
            code="510300", shares=100, avg_cost=4.5,
            position_source="trade_replay", source_as_of="2026-08-05",
            source_reference=str(trade_id),
        ))
        position = db.get_position("510300")
        self.assertEqual(position.position_source, "trade_replay")
        self.assertEqual(position.source_reference, str(trade_id))

    def test_cash_capacity_and_user_status_are_fact_based(self) -> None:
        with session_scope() as session:
            session.execute(text(
                "INSERT INTO cash_plan(id,min_cash,monthly_invest_amount,"
                "emergency_months,monthly_invest_capacity,user_id) "
                "VALUES(1,50000,0,6,20000,:user_id)"
            ), {"user_id": self.user_id})
            session.execute(text(
                "INSERT INTO account_funds(date,change_type,amount,balance,source_type,"
                "note,user_id) VALUES('2026-08-05','deposit',150000,150000,'deposit','',:user_id)"
            ), {"user_id": self.user_id})
        cash = architecture_service.cash_allocation(self.user_id)
        self.assertEqual(cash["investment_reserve"], 100000)
        self.assertEqual(cash["available_to_invest"], 100000)
        self.assertEqual(cash["monthly_invest_capacity"], 20000)

        status = architecture_service.user_status(self.user_id)
        self.assertEqual(status["investment_stage"], "preparing")
        self.assertEqual(status["cash_status"], "healthy")
        self.assertEqual(status["execution_status"], "not_started")

    def test_investment_capacity_calculates_plan_pressure_and_coverage(self) -> None:
        with session_scope() as session:
            session.execute(text(
                "INSERT INTO investment_plan(code,frequency,normal_amount,status,user_id) "
                "VALUES('510300','weekly',1500,'active',:user_id)"
            ), {"user_id": self.user_id})
            session.execute(text(
                "INSERT INTO account_funds(date,change_type,amount,balance,source_type,"
                "note,user_id) VALUES('2026-08-05','deposit',150000,150000,'deposit','',:user_id)"
            ), {"user_id": self.user_id})

        result = architecture_service.set_investment_capacity(
            self.user_id, 20000, "salary")

        self.assertEqual(result["monthly_planned_investment"], 6000)
        self.assertEqual(result["remaining_monthly_capacity"], 14000)
        self.assertEqual(result["investment_pressure"], 0.3)
        self.assertEqual(result["investment_pressure_status"], "low")
        self.assertEqual(result["cash_coverage_months"], 25.0)
        self.assertEqual(result["investment_capacity_source"], "salary")
        self.assertTrue(result["capacity_configured"])

    def test_cash_allocation_sums_the_next_30_days_plan_amount(self) -> None:
        today = _date.today()
        weekday = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][today.weekday()]
        with session_scope() as session:
            session.execute(text(
                "INSERT INTO investment_plan(code,frequency,normal_amount,weekday,"
                "start_date,status,user_id) VALUES('510300','weekly',1500,:weekday,"
                ":start_date,'active',:user_id)"
            ), {"weekday": weekday, "start_date": today.isoformat(),
                "user_id": self.user_id})

        result = architecture_service.cash_allocation(self.user_id)

        self.assertEqual(result["planned_investment_30d"], 7500)
        self.assertEqual(result["planned_investment_items"][0]["amount"], 7500)
        self.assertEqual(result["planned_investment_items"][0]["next_date"], today.isoformat())

    def test_current_investment_budget_is_capacity_fallback(self) -> None:
        period = _date.today().strftime("%Y-%m")
        with session_scope() as session:
            session.execute(text(
                "INSERT INTO investment_budget(period,planned_amount,actual_amount,status,"
                "note,created_at,updated_at,user_id) "
                "VALUES(:period,15000,0,'active','','2026-08-05 10:00:00',"
                "'2026-08-05 10:00:00',:user_id)"
            ), {"period": period, "user_id": self.user_id})

        result = architecture_service.cash_allocation(self.user_id)

        self.assertEqual(result["monthly_invest_capacity"], 15000)
        self.assertEqual(result["investment_capacity_origin"], "investment_budget")
        self.assertTrue(result["capacity_configured"])

    def test_snapshot_chain_preserves_public_and_user_fact_ids(self) -> None:
        dashboard = {
            "as_of": "2026-08-05",
            "today_plan": [],
            "investment_guide": {"items": [{
                "code": "510300", "zone": "opportunity",
                "zone_label": "机会区域", "pct_from_high": -18.5,
                "premium_rate": None, "premium_status": "not_applicable",
                "action": "base_purchase", "explanation": "按基础计划执行",
                "next_trigger": "回撤达到 -25% 进入深度观察",
            }]},
        }
        saved = snapshot_service.attach_snapshot_chain(self.user_id, dashboard)
        item = saved["investment_guide"]["items"][0]
        self.assertGreater(item["opportunity_snapshot_id"], 0)
        self.assertGreater(item["user_decision_snapshot_id"], 0)
        self.assertEqual(item["opportunity_level"], 2)
        self.assertEqual(saved["data_status"], "fresh")

        cached = snapshot_service.latest_dashboard(self.user_id, "2026-08-05")
        self.assertEqual(
            cached["investment_guide"]["items"][0]["opportunity_snapshot_id"],
            item["opportunity_snapshot_id"],
        )
        opportunities = snapshot_service.opportunities(self.user_id)
        self.assertEqual(opportunities["summary"]["opportunity_count"], 1)
        self.assertEqual(opportunities["items"][0]["final_action"], "base_purchase")

    def test_dashboard_invalidation_does_not_delete_history(self) -> None:
        snapshot_service.attach_snapshot_chain(self.user_id, {
            "as_of": "2026-08-05", "investment_guide": {"items": []},
        })
        snapshot_service.invalidate_dashboard(self.user_id)
        self.assertIsNone(snapshot_service.latest_dashboard(self.user_id, "2026-08-05"))


if __name__ == "__main__":
    unittest.main()
