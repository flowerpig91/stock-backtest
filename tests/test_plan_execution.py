"""投资纪律 V2 Phase 1：计划实例、交易关联与兼容接口测试。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from monitor import discipline
from monitor import migrate_plan_executions
from monitor import plan_execution_service as execution_service
from monitor.database import sqlite
from monitor.portfolio import position_service
from web.routers.discipline import get_discipline
from web.routers.dashboard import _risk_exposure_star
from web.routers.plans import list_plan_executions


class PlanExecutionPhase1Tests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary_directory.cleanup)
        db_path = Path(self._temporary_directory.name) / "phase1.db"
        self._db_patch = patch.object(sqlite, "DB_PATH", db_path)
        self._db_patch.start()
        self.addCleanup(self._db_patch.stop)
        with sqlite.get_conn() as conn:
            conn.executescript(sqlite._SCHEMA)

    def _add_plan(
        self,
        code: str = "510300",
        amount: float = 3500,
        status: str = "active",
        frequency: str = "weekly",
        weekday: str | None = "thu",
        start_date: str = "2026-07-02",
    ) -> None:
        with sqlite.get_conn() as conn:
            conn.execute(
                "INSERT INTO investment_plan("
                "code,frequency,normal_amount,boost_ratio,weekday,status,start_date"
                ") VALUES(?,?,?,?,?,?,?)",
                (code, frequency, amount, 1.5, weekday, status, start_date),
            )

    def _execution(self, code: str = "510300") -> dict:
        rows = execution_service.generate_execution_instances(
            "2026-07-02", "2026-07-02")
        return next(row for row in rows if row["code"] == code)

    @staticmethod
    def _record_buy(
        amount: float,
        execution_id: int | None,
        execution_type: str = "scheduled_dca",
    ) -> None:
        position_service.record_trade(
            "510300",
            "buy",
            shares=amount,
            price=1,
            date="2026-07-02",
            plan_execution_id=execution_id,
            execution_type=execution_type,
        )

    def test_three_trades_complete_only_one_plan_instance(self) -> None:
        self._add_plan()
        execution = self._execution()

        for amount in (1000, 1000, 1500):
            self._record_buy(amount, execution["id"])

        refreshed = execution_service.refresh_execution_status(
            execution["id"], as_of="2026-07-02")
        stats = discipline.compute_discipline(
            period="custom", start="2026-07-02", end="2026-07-02")

        self.assertEqual(refreshed["actual_amount"], 3500)
        self.assertEqual(refreshed["status"], "completed")
        self.assertEqual(stats["total"]["scheduled_count"], 1)
        self.assertEqual(stats["total"]["completed_count"], 1)
        self.assertEqual(stats["total"]["done"], 1)

    def test_execution_api_groups_multiple_trades_under_one_plan(self) -> None:
        self._add_plan()
        execution = self._execution()
        for amount in (1000, 1000, 1500):
            self._record_buy(amount, execution["id"])

        rows = list_plan_executions(
            start="2026-07-02", end="2026-07-02", code="510300", status=None)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "completed")
        self.assertEqual(rows[0]["actual_amount"], 3500)
        self.assertEqual(len(rows[0]["trades"]), 3)

    def test_ninety_percent_amount_completes_plan(self) -> None:
        self._add_plan(amount=3500)
        execution = self._execution()
        self._record_buy(3150, execution["id"])

        refreshed = execution_service.refresh_execution_status(
            execution["id"], as_of="2026-07-02")

        self.assertEqual(refreshed["actual_amount"], 3150)
        self.assertEqual(refreshed["status"], "completed")

    def test_paused_plan_does_not_generate_instance(self) -> None:
        self._add_plan(status="paused")

        rows = execution_service.generate_execution_instances(
            "2026-07-01", "2026-07-31")

        self.assertEqual(rows, [])

    def test_disabled_plan_does_not_generate_instance(self) -> None:
        self._add_plan(status="disabled")

        rows = execution_service.generate_execution_instances(
            "2026-07-01", "2026-07-31")

        self.assertEqual(rows, [])

    def test_manual_buy_does_not_increase_completion(self) -> None:
        self._add_plan()
        execution = self._execution()
        self._record_buy(3500, None, execution_type="manual_buy")

        refreshed = execution_service.refresh_execution_status(
            execution["id"], as_of="2026-07-02")
        stats = discipline.compute_discipline(
            period="custom", start="2026-07-02", end="2026-07-02")

        self.assertEqual(refreshed["actual_amount"], 0)
        self.assertEqual(refreshed["status"], "not_started")
        self.assertEqual(refreshed["lifecycle_status"], "not_started")
        self.assertEqual(stats["total"]["completed_count"], 0)
        self.assertEqual(stats["total"]["done"], 0)

    def test_periods_before_first_real_investment_are_not_started(self) -> None:
        self._add_plan(start_date="2026-06-01", weekday="thu")
        rows = execution_service.generate_execution_instances(
            "2026-06-01", "2026-07-23")
        july_execution = next(
            row for row in rows if row["scheduled_date"] == "2026-07-16"
        )
        position_service.record_trade(
            "510300", "buy", shares=3500, price=1, date="2026-07-16",
            plan_execution_id=july_execution["id"],
            execution_type="scheduled_dca",
        )
        execution_service.refresh_execution_statuses(
            start="2026-06-01", end="2026-07-23", as_of="2026-07-23")

        rows = execution_service.list_execution_instances(
            start="2026-06-01", end="2026-07-23")
        before = [
            row for row in rows if row["scheduled_date"] < "2026-07-16"
        ]
        self.assertTrue(before)
        self.assertTrue(all(row["status"] == "not_started" for row in before))
        self.assertTrue(all(
            row["lifecycle_status"] == "not_started" for row in before
        ))

        stats = discipline.compute_discipline(
            period="custom", start="2026-06-01", end="2026-07-23")
        self.assertEqual(stats["total"]["scheduled_count"], 2)
        self.assertEqual(stats["total"]["completed_count"], 1)
        self.assertEqual(stats["total"]["missed"], 0)
        self.assertEqual(stats["items"][0]["first_execution_date"], "2026-07-16")

    def test_linked_manual_buy_does_not_complete_plan(self) -> None:
        self._add_plan(amount=2000)
        execution = self._execution()
        self._record_buy(
            5000, execution["id"], execution_type="manual_buy"
        )

        refreshed = execution_service.refresh_execution_status(
            execution["id"], as_of="2026-07-02")
        rows = list_plan_executions(
            start="2026-07-02", end="2026-07-02", code="510300", status=None)

        self.assertEqual(refreshed["actual_amount"], 0)
        self.assertEqual(refreshed["status"], "pending")
        self.assertEqual(rows[0]["plan_investment_amount"], 0)
        self.assertEqual(rows[0]["extra_manual_amount"], 5000)
        self.assertEqual(rows[0]["completion_ratio"], 0)

    def test_amount_above_plan_is_reported_as_extra_not_over_completion(self) -> None:
        self._add_plan(amount=2000)
        execution = self._execution()
        self._record_buy(
            7392, execution["id"], execution_type="scheduled_dca"
        )

        refreshed = execution_service.refresh_execution_status(
            execution["id"], as_of="2026-07-02")
        rows = list_plan_executions(
            start="2026-07-02", end="2026-07-02", code="510300", status=None)

        self.assertEqual(refreshed["actual_amount"], 7392)
        self.assertEqual(refreshed["status"], "completed")
        self.assertEqual(rows[0]["plan_investment_amount"], 2000)
        self.assertEqual(rows[0]["extra_amount"], 5392)
        self.assertEqual(rows[0]["extra_manual_amount"], 0)
        self.assertEqual(rows[0]["completion_ratio"], 1)

    def test_never_started_plan_is_not_marked_missed(self) -> None:
        self._add_plan(start_date="2026-06-01", weekday="thu")
        execution_service.generate_execution_instances(
            "2026-06-01", "2026-06-30")
        execution_service.refresh_execution_statuses(
            start="2026-06-01", end="2026-06-30", as_of="2026-07-23")

        rows = execution_service.list_execution_instances(
            start="2026-06-01", end="2026-06-30")
        stats = discipline.compute_discipline(
            period="custom", start="2026-06-01", end="2026-06-30")
        self.assertTrue(all(row["status"] == "not_started" for row in rows))
        self.assertEqual(stats["total"]["scheduled_count"], 0)
        self.assertEqual(stats["total"]["missed"], 0)

    def test_association_changes_only_trade_metadata(self) -> None:
        self._add_plan()
        execution = self._execution()
        self._record_buy(3500, None, execution_type="manual_buy")
        with sqlite.get_conn() as conn:
            before_trade = dict(conn.execute(
                "SELECT * FROM trade_logs ORDER BY id DESC LIMIT 1").fetchone())
            before_funds = [dict(row) for row in conn.execute(
                "SELECT * FROM account_funds ORDER BY id")]
            before_position = dict(conn.execute(
                "SELECT * FROM portfolio WHERE code='510300'").fetchone())

        updated = execution_service.associate_trade(
            before_trade["id"], execution["id"], "scheduled_dca")

        with sqlite.get_conn() as conn:
            after_funds = [dict(row) for row in conn.execute(
                "SELECT * FROM account_funds ORDER BY id")]
            after_position = dict(conn.execute(
                "SELECT * FROM portfolio WHERE code='510300'").fetchone())
        financial_fields = {
            "date", "code", "action", "shares", "price",
            "gross_amount", "fee", "net_amount", "note",
        }
        self.assertEqual(
            {key: before_trade[key] for key in financial_fields},
            {key: updated[key] for key in financial_fields},
        )
        self.assertEqual(before_funds, after_funds)
        self.assertEqual(before_position, after_position)
        self.assertEqual(updated["plan_execution_id"], execution["id"])
        self.assertEqual(updated["execution_type"], "scheduled_dca")

    def test_legacy_migration_is_unique_idempotent_and_financially_safe(self) -> None:
        self._add_plan()
        execution = self._execution()
        self._record_buy(1000, None, execution_type="unclassified")
        position_service.record_trade(
            "513100", "buy", shares=500, price=1, date="2026-07-02",
            execution_type="unclassified",
        )
        with sqlite.get_conn() as conn:
            before_trades = [dict(row) for row in conn.execute(
                "SELECT * FROM trade_logs ORDER BY id")]
            before_funds = [dict(row) for row in conn.execute(
                "SELECT * FROM account_funds ORDER BY id")]
            before_positions = [dict(row) for row in conn.execute(
                "SELECT * FROM portfolio ORDER BY code")]

        preview = migrate_plan_executions.preview_legacy_trade_migration()
        self.assertEqual(preview["matched_count"], 1)
        self.assertEqual(preview["unmatched_count"], 1)
        self.assertEqual(preview["ambiguous_count"], 0)

        report = migrate_plan_executions.apply_legacy_trade_migration(
            create_backup=False)
        self.assertEqual(report["applied_count"], 1)
        with sqlite.get_conn() as conn:
            after_trades = [dict(row) for row in conn.execute(
                "SELECT * FROM trade_logs ORDER BY id")]
            after_funds = [dict(row) for row in conn.execute(
                "SELECT * FROM account_funds ORDER BY id")]
            after_positions = [dict(row) for row in conn.execute(
                "SELECT * FROM portfolio ORDER BY code")]

        financial_fields = {
            "id", "date", "code", "action", "shares", "price",
            "gross_amount", "fee", "net_amount", "note",
        }
        self.assertEqual(
            [{key: row[key] for key in financial_fields} for row in before_trades],
            [{key: row[key] for key in financial_fields} for row in after_trades],
        )
        self.assertEqual(before_funds, after_funds)
        self.assertEqual(before_positions, after_positions)
        linked = next(row for row in after_trades if row["code"] == "510300")
        unmatched = next(row for row in after_trades if row["code"] == "513100")
        self.assertEqual(linked["plan_execution_id"], execution["id"])
        self.assertEqual(linked["execution_type"], "scheduled_dca")
        self.assertIsNone(unmatched["plan_execution_id"])
        self.assertEqual(
            migrate_plan_executions.preview_legacy_trade_migration()["matched_count"], 0)

    def test_unviewed_signal_does_not_change_investment_habits(self) -> None:
        self._add_plan()
        execution = self._execution()
        self._record_buy(3500, execution["id"])
        before = discipline.compute_discipline(
            period="custom", start="2026-07-02", end="2026-07-02")

        with sqlite.get_conn() as conn:
            conn.execute(
                "INSERT INTO signal_history("
                "ts,code,signal_type,level,signal_value,reason,strategy_version"
                ") VALUES(?,?,?,?,?,?,?)",
                (
                    "2026-07-02 10:00:00",
                    "510300",
                    "asset",
                    "extreme",
                    -20,
                    "未查看的市场信号",
                    "test",
                ),
            )

        after = discipline.compute_discipline(
            period="custom", start="2026-07-02", end="2026-07-02")
        self.assertEqual(before["total"], after["total"])

        unviewed = [{
            "ts": "2026-07-02 10:00:00",
            "level": "strong",
            "viewed_at": None,
            "handled_at": None,
        }]
        handled = [{**unviewed[0], "viewed_at": "2026-07-02 11:00:00",
                    "handled_at": "2026-07-02 11:00:00"}]
        self.assertEqual(
            _risk_exposure_star(unviewed, {"level": "normal"},
                                {"status": "sufficient"}, []),
            _risk_exposure_star(handled, {"level": "normal"},
                                {"status": "sufficient"}, []),
        )

    def test_legacy_discipline_api_fields_are_preserved(self) -> None:
        self._add_plan()
        execution = self._execution()
        self._record_buy(3500, execution["id"])

        response = get_discipline(
            period="custom",
            code=None,
            start="2026-07-02",
            end="2026-07-02",
        )
        total = response["total"]

        legacy_fields = {
            "planned",
            "done",
            "completion_rate",
            "skipped",
            "unknown",
            "rating",
        }
        phase1_fields = {
            "scheduled_count",
            "completed_count",
            "planned_amount",
            "actual_amount",
            "amount_completion_rate",
            "pending",
            "waited",
            "missed",
        }
        self.assertTrue(legacy_fields <= total.keys())
        self.assertTrue(phase1_fields <= total.keys())


if __name__ == "__main__":
    unittest.main()
