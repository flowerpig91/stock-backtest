"""月度复盘资金流：只使用现有现金台账、交易和计划。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from monitor import monthly_review
from monitor.database import sqlite
from monitor.portfolio import position_service


class MonthlyReviewCashFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary_directory.cleanup)
        db_path = Path(self._temporary_directory.name) / "cash-flow.db"
        self._db_patch = patch.object(sqlite, "DB_PATH", db_path)
        self._db_patch.start()
        self.addCleanup(self._db_patch.stop)
        with sqlite.get_conn() as conn:
            conn.executescript(sqlite._SCHEMA)

    def test_month_cash_flow_reconciles_income_investment_and_end_cash(self) -> None:
        position_service.deposit(100_000, date="2026-06-30", note="历史现金")
        position_service.deposit(20_000, date="2026-07-05", note="工资收入")
        position_service.deposit(5_000, date="2026-07-08", note="账户转入")
        position_service.record_trade(
            "510300", "buy", shares=31_881, price=1, date="2026-07-10",
            execution_type="manual_buy",
        )

        result = monthly_review._cash_flow(
            sqlite, "2026-07-01", "2026-07-31")

        self.assertEqual(result["begin_cash"], 100_000)
        self.assertEqual(result["income"], 25_000)
        self.assertEqual(result["investment_outflow"], 31_881)
        self.assertEqual(result["change"], -6_881)
        self.assertEqual(result["end_cash"], 93_119)
        self.assertEqual(result["other_change"], 0)
        self.assertEqual(
            [(row["name"], row["amount"]) for row in result["sources"]],
            [("历史现金", 100_000), ("工资收入", 20_000), ("账户转入", 5_000)],
        )

    def test_initial_cash_record_in_month_is_opening_not_income(self) -> None:
        position_service.deposit(
            100_000, date="2026-07-09", note="初始入金记录")
        position_service.deposit(5_000, date="2026-07-10")

        result = monthly_review._cash_flow(
            sqlite, "2026-07-01", "2026-07-31")

        self.assertEqual(result["begin_cash"], 100_000)
        self.assertEqual(result["income"], 5_000)
        self.assertEqual(result["end_cash"], 105_000)

    def test_unidentified_deposit_is_other_income(self) -> None:
        position_service.deposit(5_000, date="2026-07-05")

        result = monthly_review._cash_flow(
            sqlite, "2026-07-01", "2026-07-31")

        self.assertEqual(result["sources"][0]["name"], "其他入金")

    def test_capacity_uses_active_future_plan_and_current_cash(self) -> None:
        position_service.deposit(120_000, date="2026-07-01")
        with sqlite.get_conn() as conn:
            conn.execute(
                "INSERT INTO investment_plan("
                "code,frequency,normal_amount,boost_ratio,weekday,status,start_date"
                ") VALUES(?,?,?,?,?,?,?)",
                ("510300", "weekly", 3_000, 1.5, "thu", "active", "2026-07-01"),
            )
            conn.execute(
                "INSERT INTO investment_plan("
                "code,frequency,normal_amount,boost_ratio,weekday,status,start_date"
                ") VALUES(?,?,?,?,?,?,?)",
                ("513100", "weekly", 9_999, 1.5, "thu", "paused", "2026-07-01"),
            )

        result = monthly_review._investment_capacity(sqlite)

        self.assertEqual(result["cash"], 120_000)
        self.assertGreater(result["future_plan"], 0)
        self.assertEqual(
            result["monthly_average_plan"],
            round(result["future_plan"] / 6, 2),
        )
        self.assertEqual(
            result["coverage_month"],
            round(result["cash"] / result["monthly_average_plan"], 1),
        )


if __name__ == "__main__":
    unittest.main()
