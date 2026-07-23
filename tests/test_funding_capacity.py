"""资金覆盖指标语义拆分。"""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from monitor import funding_capacity, investment_budget, monthly_review
from monitor.database import sqlite
from monitor.portfolio import position_service
from web.routers.dashboard import _funding_status


class FundingCapacityTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary_directory.cleanup)
        path = Path(self._temporary_directory.name) / "capacity.db"
        self._db_patch = patch.object(sqlite, "DB_PATH", path)
        self._db_patch.start()
        self.addCleanup(self._db_patch.stop)
        with sqlite.get_conn() as conn:
            conn.executescript(sqlite._SCHEMA)
        sqlite.set_cash_plan(
            min_cash=50_000, monthly_invest_amount=0, emergency_months=6)

    def _cash(self, amount: float) -> None:
        position_service.deposit(amount, date="2026-07-01")

    def _plan(
        self,
        code: str,
        amount: float,
        status: str = "active",
    ) -> None:
        with sqlite.get_conn() as conn:
            conn.execute(
                "INSERT INTO investment_plan("
                "code,frequency,normal_amount,boost_ratio,weekday,status,start_date"
                ") VALUES(?, 'monthly', ?, 1.5, NULL, ?, '2026-07-01')",
                (code, amount, status),
            )

    def _status(self) -> dict:
        return funding_capacity.build_funding_status(
            period="2026-07", as_of=date(2026, 7, 23), history_months=1)

    def test_confirmed_budget_calculates_static_coverage(self) -> None:
        self._cash(170_000)
        investment_budget.set_budget("2026-07", 15_000)

        result = self._status()

        self.assertEqual(result["cash_reserve"]["available_cash"], 120_000)
        self.assertEqual(
            result["cash_reserve"]["static_coverage_months"], 8)
        self.assertIn(
            "未来没有新增入金", result["cash_reserve"]["description"])
        self.assertEqual(
            result["cash_reserve"]["projection_assumption"],
            {
                "future_income_included": False,
                "assumption_type": "current_cash_only",
                "description": "假设未来无新增入金，仅使用当前可投资现金覆盖投资预算",
            },
        )

    def test_active_plan_is_not_coverage_fallback_without_budget(self) -> None:
        self._cash(170_000)
        self._plan("510300", 30_000)

        result = self._status()

        self.assertIsNone(result["coverage_month"])
        self.assertEqual(result["capacity_status"], "unconfigured")
        self.assertEqual(result["plan_demand"]["monthly_amount"], 30_000)

    def test_paused_plan_is_not_in_demand(self) -> None:
        self._plan("510300", 3_000)
        self._plan("513650", 9_000, status="paused")
        investment_budget.set_budget("2026-07", 3_000)

        result = self._status()["plan_demand"]

        self.assertEqual(result["monthly_amount"], 3_000)
        self.assertEqual(result["active_plan_count"], 1)

    def test_budget_below_demand_is_scaled(self) -> None:
        self._plan("510300", 10_000)
        investment_budget.set_budget("2026-07", 5_000)
        self.assertEqual(
            self._status()["plan_demand"]["plan_funding_status"], "scaled")

    def test_budget_equal_to_demand_is_fully_funded(self) -> None:
        self._plan("510300", 10_000)
        investment_budget.set_budget("2026-07", 10_000)
        self.assertEqual(
            self._status()["plan_demand"]["plan_funding_status"],
            "fully_funded",
        )

    def test_budget_above_demand_is_surplus(self) -> None:
        self._plan("510300", 10_000)
        investment_budget.set_budget("2026-07", 12_000)
        self.assertEqual(
            self._status()["plan_demand"]["plan_funding_status"], "surplus")

    def test_cash_at_safety_floor_is_protected(self) -> None:
        self._cash(50_000)
        investment_budget.set_budget("2026-07", 10_000)
        self.assertEqual(
            self._status()["cash_reserve"]["cash_reserve_status"], "protected")

    def test_historical_reference_names_actual_investment(self) -> None:
        self._cash(20_000)
        position_service.record_trade(
            "510300", "buy", shares=3_000, price=1, date="2026-07-20",
            execution_type="scheduled_dca",
        )
        result = self._status()["historical_reference"]
        self.assertEqual(result["average_actual_investment"], 3_000)
        self.assertNotIn("average_monthly_capacity", result)

    def test_dashboard_and_monthly_review_share_funding_structure(self) -> None:
        self._cash(170_000)
        investment_budget.set_budget("2026-07", 15_000)
        dashboard = _funding_status(
            period="2026-07", as_of=date(2026, 7, 23))
        review = monthly_review.build_monthly_review(2026, 7)

        self.assertEqual(
            dashboard["cash_reserve"], review["funding_status"]["cash_reserve"])
        self.assertEqual(
            dashboard["monthly_budget"],
            review["funding_status"]["monthly_budget"],
        )
        self.assertEqual(
            dashboard["plan_demand"], review["funding_status"]["plan_demand"])

    def test_compatibility_fields_map_to_cash_reserve(self) -> None:
        self._cash(170_000)
        investment_budget.set_budget("2026-07", 15_000)
        result = self._status()
        self.assertEqual(
            result["coverage_month"],
            result["cash_reserve"]["static_coverage_months"],
        )
        self.assertEqual(
            result["capacity_status"],
            result["cash_reserve"]["cash_reserve_status"],
        )

    def test_zero_budget_does_not_divide_or_create_coverage(self) -> None:
        self._cash(170_000)
        investment_budget.set_budget("2026-07", 0)
        result = self._status()
        self.assertIsNone(result["coverage_month"])
        self.assertEqual(result["capacity_status"], "unconfigured")

    def test_static_projection_moves_budget_cash_without_return(self) -> None:
        reserve = funding_capacity.build_cash_reserve(
            current_cash=165_941,
            min_cash=50_000,
            confirmed_monthly_budget=15_000,
            horizon_months=6,
        )
        projection = funding_capacity.build_asset_allocation_projection(
            reserve,
            {"configured": True, "planned_amount": 15_000},
            current_stock_value=54_485,
        )

        self.assertIsNotNone(projection)
        self.assertEqual(projection["current_assets"], {
            "cash": 165_941,
            "investment": 54_485,
            "total": 220_426,
        })
        cash_only = projection["cash_only_simulation"]
        continuous = projection["continuous_investment_simulation"]
        self.assertEqual(cash_only["months"], 7.7)
        self.assertEqual(cash_only["additional_investment"], 115_500)
        self.assertEqual(cash_only["cash_after_period"], 50_441)
        self.assertEqual(cash_only["investment_after_period"], 169_985)
        self.assertEqual(cash_only["total_assets"], 220_426)
        self.assertEqual(continuous["cash_after_period"], 165_941)
        self.assertEqual(continuous["investment_after_period"], 169_985)
        self.assertEqual(continuous["total_assets"], 335_926)
        self.assertFalse(cash_only["market_return_included"])
        self.assertFalse(continuous["market_return_included"])
        self.assertFalse(cash_only["future_income_included"])
        self.assertFalse(continuous["future_income_included"])
        self.assertEqual(
            projection["current_assets"]["total"],
            cash_only["total_assets"],
        )

    def test_projection_is_none_without_budget(self) -> None:
        reserve = funding_capacity.build_cash_reserve(
            current_cash=165_941,
            min_cash=50_000,
            confirmed_monthly_budget=None,
            horizon_months=6,
        )
        self.assertIsNone(funding_capacity.build_asset_allocation_projection(
            reserve,
            {"configured": False, "planned_amount": None},
            current_stock_value=54_485,
        ))

    def test_projection_supports_zero_stock_value(self) -> None:
        reserve = funding_capacity.build_cash_reserve(
            current_cash=165_941,
            min_cash=50_000,
            confirmed_monthly_budget=15_000,
            horizon_months=6,
        )
        projection = funding_capacity.build_asset_allocation_projection(
            reserve,
            {"configured": True, "planned_amount": 15_000},
            current_stock_value=0,
        )
        self.assertEqual(
            projection["cash_only_simulation"]["investment_after_period"],
            115_500,
        )
        self.assertEqual(
            projection["cash_only_simulation"]["total_assets"], 165_941)

    def test_zero_budget_does_not_generate_projection(self) -> None:
        reserve = funding_capacity.build_cash_reserve(
            current_cash=165_941,
            min_cash=50_000,
            confirmed_monthly_budget=0,
            horizon_months=6,
        )
        self.assertIsNone(funding_capacity.build_asset_allocation_projection(
            reserve,
            {"configured": True, "planned_amount": 0},
            current_stock_value=54_485,
        ))


if __name__ == "__main__":
    unittest.main()
