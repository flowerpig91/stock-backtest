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

    def test_active_plan_demand_calculates_static_coverage(self) -> None:
        self._cash(170_000)
        self._plan("510300", 15_000)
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
                "description": "假设未来无新增入金，仅使用当前可投资现金执行现有投资计划",
            },
        )
        self.assertEqual(
            result["cash_reserve"]["coverage_basis"],
            "active_investment_plan",
        )

    def test_active_plan_drives_coverage_without_funding_plan(self) -> None:
        self._cash(170_000)
        self._plan("510300", 30_000)

        result = self._status()

        self.assertEqual(result["coverage_month"], 4)
        self.assertEqual(result["plan_demand"]["monthly_amount"], 30_000)

    def test_paused_plan_is_not_in_demand(self) -> None:
        self._plan("510300", 3_000)
        self._plan("513650", 9_000, status="paused")
        investment_budget.set_budget("2026-07", 3_000)

        result = self._status()["plan_demand"]

        self.assertEqual(result["monthly_amount"], 3_000)
        self.assertEqual(result["active_plan_count"], 1)

    def test_planned_inflow_does_not_scale_investment_demand(self) -> None:
        self._cash(70_000)
        self._plan("510300", 10_000)
        investment_budget.set_budget("2026-07", 5_000)
        self.assertEqual(
            self._status()["plan_demand"]["plan_funding_status"], "cash_supported")

    def test_equal_planned_inflow_is_not_investment_funding_ratio(self) -> None:
        self._cash(70_000)
        self._plan("510300", 10_000)
        investment_budget.set_budget("2026-07", 10_000)
        self.assertEqual(
            self._status()["plan_demand"]["plan_funding_status"],
            "cash_supported",
        )

    def test_larger_planned_inflow_is_not_investment_surplus(self) -> None:
        self._cash(70_000)
        self._plan("510300", 10_000)
        investment_budget.set_budget("2026-07", 12_000)
        self.assertEqual(
            self._status()["plan_demand"]["plan_funding_status"], "cash_supported")

    def test_cash_at_safety_floor_is_protected(self) -> None:
        self._cash(50_000)
        self._plan("510300", 10_000)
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
            monthly_investment_demand=15_000,
            horizon_months=6,
        )
        projection = funding_capacity.build_asset_allocation_projection(
            reserve,
            {"configured": True, "planned_amount": 15_000},
            monthly_investment_demand=15_000,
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
        self.assertEqual(cash_only["simulation_basis"], "cash_coverage")
        self.assertEqual(continuous["months"], 6)
        self.assertEqual(continuous["additional_investment"], 90_000)
        self.assertEqual(continuous["planned_inflow"], 90_000)
        self.assertEqual(continuous["cash_after_period"], 165_941)
        self.assertEqual(continuous["investment_after_period"], 144_485)
        self.assertEqual(continuous["total_assets"], 310_426)
        self.assertEqual(
            continuous["simulation_basis"], "configured_horizon")
        self.assertFalse(cash_only["market_return_included"])
        self.assertFalse(continuous["market_return_included"])
        self.assertFalse(cash_only["future_income_included"])
        self.assertFalse(continuous["future_income_included"])
        self.assertEqual(
            projection["current_assets"]["total"],
            cash_only["total_assets"],
        )

    def test_larger_inflow_does_not_change_coverage_or_investment_demand(
        self,
    ) -> None:
        reserve_15k = funding_capacity.build_cash_reserve(
            current_cash=165_941,
            min_cash=50_000,
            monthly_investment_demand=20_000,
            horizon_months=6,
        )
        reserve_20k = funding_capacity.build_cash_reserve(
            current_cash=165_941,
            min_cash=50_000,
            monthly_investment_demand=20_000,
            horizon_months=6,
        )
        projection_15k = funding_capacity.build_asset_allocation_projection(
            reserve_15k,
            {"configured": True, "planned_amount": 15_000},
            monthly_investment_demand=20_000,
            current_stock_value=54_485,
        )
        projection_20k = funding_capacity.build_asset_allocation_projection(
            reserve_20k,
            {"configured": True, "planned_amount": 20_000},
            monthly_investment_demand=20_000,
            current_stock_value=54_485,
        )

        self.assertEqual(reserve_15k["static_coverage_months"], 5.8)
        self.assertEqual(reserve_20k["static_coverage_months"], 5.8)
        self.assertEqual(
            projection_15k["continuous_investment_simulation"][
                "additional_investment"
            ],
            120_000,
        )
        self.assertEqual(
            projection_20k["continuous_investment_simulation"][
                "additional_investment"
            ],
            120_000,
        )
        self.assertEqual(
            projection_15k["continuous_investment_simulation"]["planned_inflow"],
            90_000,
        )
        self.assertEqual(
            projection_20k["continuous_investment_simulation"]["planned_inflow"],
            120_000,
        )

    def test_cash_coverage_shows_with_and_without_planned_inflow(self) -> None:
        reserve = funding_capacity.build_cash_reserve(
            current_cash=165_941,
            min_cash=50_000,
            monthly_investment_demand=37_750,
            horizon_months=6,
            planned_monthly_inflow=20_000,
        )

        self.assertEqual(reserve["coverage_without_inflow_months"], 3.1)
        self.assertEqual(reserve["net_monthly_cash_use"], 17_750)
        self.assertEqual(reserve["coverage_with_inflow_months"], 6.5)
        self.assertEqual(reserve["cash_reserve_status"], "healthy")
        self.assertEqual(
            reserve["cash_reserve_status_without_inflow"], "attention")

    def test_inflow_covering_demand_does_not_force_infinite_number(self) -> None:
        reserve = funding_capacity.build_cash_reserve(
            current_cash=165_941,
            min_cash=50_000,
            monthly_investment_demand=20_000,
            horizon_months=6,
            planned_monthly_inflow=25_000,
        )

        self.assertTrue(reserve["planned_inflow_covers_demand"])
        self.assertIsNone(reserve["coverage_with_inflow_months"])
        self.assertEqual(reserve["net_monthly_cash_use"], 0)

    def test_projection_is_none_without_budget(self) -> None:
        reserve = funding_capacity.build_cash_reserve(
            current_cash=165_941,
            min_cash=50_000,
            monthly_investment_demand=None,
            horizon_months=6,
        )
        self.assertIsNone(funding_capacity.build_asset_allocation_projection(
            reserve,
            {"configured": False, "planned_amount": None},
            monthly_investment_demand=0,
            current_stock_value=54_485,
        ))

    def test_projection_supports_zero_stock_value(self) -> None:
        reserve = funding_capacity.build_cash_reserve(
            current_cash=165_941,
            min_cash=50_000,
            monthly_investment_demand=15_000,
            horizon_months=6,
        )
        projection = funding_capacity.build_asset_allocation_projection(
            reserve,
            {"configured": True, "planned_amount": 15_000},
            monthly_investment_demand=15_000,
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
            monthly_investment_demand=0,
            horizon_months=6,
        )
        self.assertIsNone(funding_capacity.build_asset_allocation_projection(
            reserve,
            {"configured": True, "planned_amount": 0},
            monthly_investment_demand=0,
            current_stock_value=54_485,
        ))


if __name__ == "__main__":
    unittest.main()
