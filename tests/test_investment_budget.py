"""Phase 2：月度投资预算、分配、执行和复盘。"""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from monitor import budget_allocator, funding_capacity, investment_budget
from monitor import monthly_review
from monitor import plan_execution_service
from monitor.database import sqlite
from monitor.portfolio import position_service


class InvestmentBudgetTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary_directory.cleanup)
        path = Path(self._temporary_directory.name) / "budget.db"
        self._db_patch = patch.object(sqlite, "DB_PATH", path)
        self._db_patch.start()
        self.addCleanup(self._db_patch.stop)
        with sqlite.get_conn() as conn:
            conn.executescript(sqlite._SCHEMA)

    def _plan(self, code: str, amount: float, status: str = "active") -> None:
        with sqlite.get_conn() as conn:
            conn.execute(
                "INSERT INTO investment_plan("
                "code,frequency,normal_amount,boost_ratio,weekday,status,start_date"
                ") VALUES(?, 'monthly', ?, 1.5, NULL, ?, '2026-07-23')",
                (code, amount, status),
            )

    def _execution(self, code: str, amount: float) -> dict:
        with sqlite.get_conn() as conn:
            conn.execute(
                "INSERT INTO plan_execution("
                "code,scheduled_date,window_end,planned_amount,suggested_amount,"
                "action,status,lifecycle_status,actual_amount,execution_note,"
                "created_at,updated_at"
                ") VALUES(?, '2026-07-23', '2026-07-31', ?, ?, 'base',"
                "'pending','active',0,'','2026-07-23 09:00:00','2026-07-23 09:00:00')",
                (code, amount, amount),
            )
            row = conn.execute(
                "SELECT * FROM plan_execution WHERE code=?", (code,)
            ).fetchone()
        return dict(row)

    @staticmethod
    def _capacity(available: float = 100_000) -> dict:
        return {
            "available_cash": available,
            "min_cash": 50_000,
            "coverage_month": 8,
            "capacity_status": "healthy",
        }

    def test_budget_below_monthly_demand_scales_all_etfs(self) -> None:
        for code, amount in (("510300", 3000), ("513650", 3500), ("513050", 2000)):
            self._plan(code, amount)
        executions = [
            self._execution("510300", 3000),
            self._execution("513650", 3500),
            self._execution("513050", 2000),
        ]
        budget = investment_budget.set_budget("2026-07", 5000)
        context = budget_allocator.build_context("2026-07", budget)

        rows = plan_execution_service.freeze_advice_batch(
            [{
                "execution_id": row["id"],
                "rule_suggested_amount": row["planned_amount"],
                "action": "base",
                "advice_reason": "基础计划",
            } for row in executions],
            self._capacity(),
            budget_context=context,
        )
        by_code = {row["code"]: row for row in rows}

        self.assertEqual(context["base_demand"], 8500)
        self.assertEqual(sum(row["suggested_amount"] for row in rows), 5000)
        self.assertEqual(by_code["510300"]["suggested_amount"], 1764.71)
        self.assertEqual(by_code["513650"]["suggested_amount"], 2058.82)
        self.assertEqual(by_code["513050"]["suggested_amount"], 1176.47)
        self.assertTrue(all(row["budget_id"] == budget["id"] for row in rows))

    def test_all_suggestions_never_exceed_budget(self) -> None:
        self._plan("510300", 3000)
        self._plan("513650", 3500)
        first = self._execution("510300", 3000)
        second = self._execution("513650", 3500)
        budget = investment_budget.set_budget("2026-07", 4000)
        context = budget_allocator.build_context("2026-07", budget)

        plan_execution_service.freeze_advice_batch(
            [{"execution_id": first["id"], "rule_suggested_amount": 6000}],
            self._capacity(), budget_context=context)
        context = budget_allocator.build_context(
            "2026-07", investment_budget.get_budget("2026-07"))
        plan_execution_service.freeze_advice_batch(
            [{"execution_id": second["id"], "rule_suggested_amount": 7000}],
            self._capacity(), budget_context=context)

        with sqlite.get_conn() as conn:
            total = conn.execute(
                "SELECT SUM(suggested_amount) FROM plan_execution"
                " WHERE budget_id=?", (budget["id"],)
            ).fetchone()[0]
        self.assertLessEqual(total, 4000)

    def test_budget_change_does_not_rewrite_frozen_execution(self) -> None:
        self._plan("510300", 3000)
        execution = self._execution("510300", 3000)
        budget = investment_budget.set_budget("2026-07", 2000)
        context = budget_allocator.build_context("2026-07", budget)
        first = plan_execution_service.freeze_advice_batch(
            [{"execution_id": execution["id"], "rule_suggested_amount": 3000}],
            self._capacity(), budget_context=context)[0]

        investment_budget.set_budget("2026-07", 10_000)
        new_context = budget_allocator.build_context(
            "2026-07", investment_budget.get_budget("2026-07"))
        second = plan_execution_service.freeze_advice_batch(
            [{"execution_id": execution["id"], "rule_suggested_amount": 10_000}],
            self._capacity(), budget_context=new_context)[0]

        self.assertEqual(first["suggested_amount"], 2000)
        self.assertEqual(second["suggested_amount"], 2000)
        self.assertEqual(first["advice_generated_at"], second["advice_generated_at"])

    def test_actual_only_counts_budget_plan_trades(self) -> None:
        self._plan("510300", 3000)
        execution = self._execution("510300", 3000)
        budget = investment_budget.set_budget("2026-07", 5000)
        context = budget_allocator.build_context("2026-07", budget)
        plan_execution_service.freeze_advice_batch(
            [{"execution_id": execution["id"], "rule_suggested_amount": 3000}],
            self._capacity(), budget_context=context)
        position_service.deposit(20_000, date="2026-07-01")
        position_service.record_trade(
            "510300", "buy", shares=2500, price=1, date="2026-07-23",
            plan_execution_id=execution["id"], execution_type="scheduled_dca")
        position_service.record_trade(
            "510300", "buy", shares=4000, price=1, date="2026-07-23",
            execution_type="manual_buy")

        summary = investment_budget.budget_summary("2026-07")

        self.assertEqual(summary["actual_amount"], 2500)
        self.assertEqual(summary["base_actual_amount"], 2500)
        self.assertEqual(summary["enhanced_actual_amount"], 0)
        self.assertEqual(summary["remaining_amount"], 2500)

    def test_monthly_review_budget_matches_execution(self) -> None:
        self._plan("510300", 3000)
        execution = self._execution("510300", 3000)
        budget = investment_budget.set_budget("2026-07", 5000)
        context = budget_allocator.build_context("2026-07", budget)
        plan_execution_service.freeze_advice_batch(
            [{"execution_id": execution["id"], "rule_suggested_amount": 3000}],
            self._capacity(), budget_context=context)
        position_service.deposit(10_000, date="2026-07-01")
        position_service.record_trade(
            "510300", "buy", shares=3000, price=1, date="2026-07-23",
            plan_execution_id=execution["id"], execution_type="enhanced_dca")

        review = monthly_review.build_monthly_review(2026, 7)

        self.assertEqual(review["investment_budget"]["planned_amount"], 5000)
        self.assertEqual(review["investment_budget"]["actual_amount"], 3000)
        self.assertEqual(review["investment_budget"]["enhanced_actual_amount"], 3000)

    def test_cash_is_still_a_hard_limit(self) -> None:
        self._plan("510300", 3000)
        execution = self._execution("510300", 3000)
        budget = investment_budget.set_budget("2026-07", 5000)
        context = budget_allocator.build_context("2026-07", budget)

        row = plan_execution_service.freeze_advice_batch(
            [{"execution_id": execution["id"], "rule_suggested_amount": 3000}],
            self._capacity(1000), budget_context=context)[0]

        self.assertEqual(row["suggested_amount"], 1000)
        self.assertEqual(row["available_cash_snapshot"], 1000)

    def test_paused_plan_is_not_in_monthly_demand(self) -> None:
        self._plan("510300", 3000)
        self._plan("513650", 9000, status="paused")

        demand = budget_allocator.monthly_base_demand("2026-07")

        self.assertEqual(demand["total"], 3000)
        self.assertEqual([row["code"] for row in demand["items"]], ["510300"])

    def test_historical_capacity_uses_actual_plan_investments(self) -> None:
        position_service.deposit(20_000, date="2026-07-01")
        position_service.record_trade(
            "510300", "buy", shares=3000, price=1, date="2026-07-23",
            execution_type="scheduled_dca")
        position_service.record_trade(
            "510300", "buy", shares=5000, price=1, date="2026-07-23",
            execution_type="manual_buy")

        result = funding_capacity.evaluate(months=1, as_of=date(2026, 7, 23))

        self.assertEqual(result["average_monthly_capacity"], 3000)
        self.assertEqual(result["investment_trend"][0]["actual_investment"], 3000)

    def test_confirmed_budget_drives_coverage_and_keeps_safety_cash(self) -> None:
        self._plan("510300", 30_000)
        sqlite.set_cash_plan(
            min_cash=50_000, monthly_invest_amount=0, emergency_months=6)
        position_service.deposit(170_000, date="2026-07-01")
        investment_budget.set_budget("2026-07", 15_000)

        result = funding_capacity.build_funding_status(
            period="2026-07", as_of=date(2026, 7, 23))
        reserve = result["cash_reserve"]

        self.assertEqual(reserve["coverage_basis"], "investment_budget")
        self.assertEqual(result["monthly_budget"]["planned_amount"], 15_000)
        self.assertEqual(reserve["available_cash"], 120_000)
        self.assertEqual(reserve["static_coverage_months"], 8)
        self.assertEqual(reserve["cash_reserve_status"], "healthy")
        self.assertIn("未来没有新增入金", reserve["description"])


if __name__ == "__main__":
    unittest.main()
