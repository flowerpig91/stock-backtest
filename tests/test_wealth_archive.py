"""长期投资档案只聚合事实，不预测未来。"""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from monitor import funding_capacity, wealth_archive
from monitor.database import sqlite
from monitor.database.models import PortfolioSnapshot, TradeLog


class WealthArchiveTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary_directory.cleanup)
        path = Path(self._temporary_directory.name) / "wealth-archive.db"
        self._db_patch = patch.object(sqlite, "DB_PATH", path)
        self._db_patch.start()
        self.addCleanup(self._db_patch.stop)
        with sqlite.get_conn() as conn:
            conn.executescript(sqlite._SCHEMA)
        sqlite.set_cash_plan(
            min_cash=50_000, monthly_invest_amount=0, emergency_months=6)

    def _trade(
        self,
        trade_date: str,
        amount: float,
        execution_type: str,
        code: str = "510300",
    ) -> None:
        sqlite.insert_trade(TradeLog(
            date=trade_date,
            code=code,
            action="buy",
            shares=amount,
            price=1,
            gross_amount=amount,
            fee=0,
            net_amount=amount,
            execution_type=execution_type,
        ))

    def _execution(
        self,
        scheduled_date: str,
        status: str = "completed",
        lifecycle: str = "active",
        code: str = "510300",
    ) -> int:
        with sqlite.get_conn() as conn:
            cursor = conn.execute(
                "INSERT INTO plan_execution("
                "code,scheduled_date,window_end,planned_amount,suggested_amount,"
                "action,status,lifecycle_status,actual_amount,execution_note,"
                "created_at,updated_at"
                ") VALUES(?,?,?,?,?,'base',?,?,?,'',?,?)",
                (
                    code,
                    scheduled_date,
                    scheduled_date,
                    3500,
                    3500,
                    status,
                    lifecycle,
                    3500 if status == "completed" else 0,
                    f"{scheduled_date} 09:00:00",
                    f"{scheduled_date} 09:00:00",
                ),
            )
            return int(cursor.lastrowid)

    def _snapshot(
        self,
        snapshot_date: str,
        total: float,
        stock: float,
        cash: float,
    ) -> None:
        sqlite.insert_snapshot(PortfolioSnapshot(
            date=snapshot_date,
            total_asset=total,
            stock_value=stock,
            stock_cost=stock,
            cash=cash,
            position_ratio=stock / total if total else 0,
            profit_loss=0,
            profit_rate=0,
            max_drawdown=0,
        ))

    def test_manual_buy_does_not_start_archive(self) -> None:
        self._trade("2026-01-10", 1000, "manual_buy")
        self._trade("2026-03-15", 2000, "scheduled_dca")
        result = wealth_archive.build_wealth_archive(
            as_of=date(2026, 7, 23))
        self.assertEqual(result["summary"]["start_date"], "2026-03-15")
        self.assertEqual(result["summary"]["investment_duration_months"], 4)

    def test_one_execution_with_many_trades_counts_one_cycle(self) -> None:
        execution_id = self._execution("2026-06-05")
        self._trade("2026-06-05", 1000, "scheduled_dca")
        self._trade("2026-06-05", 1000, "scheduled_dca")
        self._trade("2026-06-05", 1500, "scheduled_dca")
        with sqlite.get_conn() as conn:
            conn.execute(
                "UPDATE trade_logs SET plan_execution_id=?",
                (execution_id,),
            )
        self._execution(
            "2026-06-12", status="missed", lifecycle="not_started",
            code="513650",
        )
        result = wealth_archive.build_wealth_archive(
            as_of=date(2026, 7, 23))
        self.assertEqual(result["summary"]["completed_plan_cycles"], 1)
        self.assertEqual(
            result["investment_accumulation"]["completed_cycles"], 1)

    def test_investment_types_are_separate_and_future_is_excluded(self) -> None:
        self._trade("2026-07-01", 3000, "scheduled_dca")
        self._trade("2026-07-02", 2000, "enhanced_dca")
        self._trade("2026-07-03", 1000, "manual_buy")
        self._trade("2026-08-01", 9999, "scheduled_dca")
        result = wealth_archive.build_wealth_archive(
            as_of=date(2026, 7, 23), history_months=1)
        accumulation = result["investment_accumulation"]
        self.assertEqual(accumulation["scheduled_dca_amount"], 3000)
        self.assertEqual(accumulation["enhanced_dca_amount"], 2000)
        self.assertEqual(accumulation["manual_buy_amount"], 1000)
        self.assertNotIn("total_investment", accumulation)

    def test_asset_history_uses_last_real_snapshot_without_filling(self) -> None:
        self._snapshot("2026-01-05", 100_000, 20_000, 80_000)
        self._snapshot("2026-01-28", 110_000, 30_000, 80_000)
        self._snapshot("2026-03-18", 120_000, 40_000, 80_000)
        result = wealth_archive.build_wealth_archive(
            as_of=date(2026, 4, 30), history_months=4)
        self.assertEqual(
            [row["period"] for row in result["asset_history"]],
            ["2026-01", "2026-03"],
        )
        self.assertEqual(
            result["asset_history"][0]["snapshot_date"], "2026-01-28")
        self.assertEqual(result["asset_history"][0]["total_asset"], 110_000)

    def test_cash_flow_uses_ledger_only_without_trade_duplication(self) -> None:
        sqlite.insert_cash(
            "deposit", 1000, "deposit", "2026-07-01", "入金")
        sqlite.insert_cash("buy", -300, "trade", "2026-07-02", "买入")
        sqlite.insert_cash("sell", 100, "trade", "2026-07-03", "卖出")
        self._trade("2026-07-02", 300, "scheduled_dca")
        result = wealth_archive.build_wealth_archive(
            as_of=date(2026, 7, 23), history_months=1)
        cash = result["cash_flow_history"][0]
        self.assertEqual(cash["external_inflow"], 1000)
        self.assertEqual(cash["investment_outflow"], 300)
        self.assertEqual(cash["sell_return"], 100)
        self.assertEqual(cash["cash_change"], 800)

    def test_empty_archive_returns_zero_summary(self) -> None:
        result = wealth_archive.build_wealth_archive(
            as_of=date(2026, 7, 23))
        summary = result["summary"]
        self.assertIsNone(summary["start_date"])
        self.assertEqual(summary["investment_duration_months"], 0)
        self.assertEqual(summary["completed_plan_cycles"], 0)
        self.assertEqual(summary["cumulative_planned_investment"], 0)

    def test_cash_management_matches_dashboard_funding_basis(self) -> None:
        sqlite.insert_cash(
            "deposit", 170_000, "deposit", "2026-07-01", "入金")
        with sqlite.get_conn() as conn:
            conn.execute(
                "INSERT INTO investment_budget("
                "period,planned_amount,actual_amount,status,note,created_at,updated_at"
                ") VALUES('2026-07',15000,0,'active','','2026-07-01','2026-07-01')"
            )
        archive = wealth_archive.build_wealth_archive(
            as_of=date(2026, 7, 23), history_months=1)
        funding = funding_capacity.build_funding_status(
            period="2026-07", as_of=date(2026, 7, 23), history_months=1)
        reserve = funding["cash_reserve"]
        self.assertEqual(
            archive["cash_management"]["available_cash"],
            reserve["available_cash"],
        )
        self.assertEqual(
            archive["cash_management"]["static_coverage_months"],
            reserve["static_coverage_months"],
        )

    def test_milestones_only_report_facts(self) -> None:
        for index in range(10):
            day = index + 1
            self._execution(f"2026-06-{day:02d}", code=f"51{index:04d}")
        result = wealth_archive.build_wealth_archive(
            as_of=date(2026, 7, 23))
        milestone = next(
            row for row in result["milestones"]
            if row["type"] == "investment_cycle"
            and row["target_value"] == 10
        )
        self.assertTrue(milestone["completed"])
        self.assertEqual(milestone["completed_date"], "2026-06-10")
        self.assertNotIn("estimated_date", milestone)
        self.assertNotIn("years_from_now", milestone)


if __name__ == "__main__":
    unittest.main()
