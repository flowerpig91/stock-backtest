"""Phase 1.5：账户级资金分配、建议快照与执行反馈。"""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from monitor import investment_budget, monthly_review
from monitor import plan_execution_service as execution_service
from monitor.database import sqlite
from monitor.portfolio import position_service
from web.routers.dashboard import (
    _funding_status,
    _sync_guide_execution_summary,
    _today_plan,
)
from web.routers.plans import list_plan_executions


class FundingAllocationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary_directory.cleanup)
        db_path = Path(self._temporary_directory.name) / "funding.db"
        self._db_patch = patch.object(sqlite, "DB_PATH", db_path)
        self._db_patch.start()
        self.addCleanup(self._db_patch.stop)
        with sqlite.get_conn() as conn:
            conn.executescript(sqlite._SCHEMA)

    def _add_execution(
        self, code: str, planned: float, scheduled: str = "2026-07-23"
    ) -> dict:
        with sqlite.get_conn() as conn:
            conn.execute(
                "INSERT INTO plan_execution("
                "code,scheduled_date,window_end,planned_amount,suggested_amount,"
                "action,status,lifecycle_status,actual_amount,execution_note,"
                "created_at,updated_at"
                ") VALUES(?,?,?,?,?,'base','pending','active',0,'',?,?)",
                (code, scheduled, "2026-07-29", planned, planned,
                 "2026-07-23 09:00:00", "2026-07-23 09:00:00"),
            )
            row = conn.execute(
                "SELECT * FROM plan_execution WHERE code=? AND scheduled_date=?",
                (code, scheduled),
            ).fetchone()
        return dict(row)

    @staticmethod
    def _capacity(available: float = 5000) -> dict:
        return {
            "available_cash": available,
            "min_cash": 50_000,
            "coverage_month": 4.5,
            "capacity_status": "insufficient",
        }

    def test_three_etfs_share_one_cash_pool_proportionally(self) -> None:
        result = execution_service.allocate_funding_budgets(
            [
                {"planned_amount": 3000, "rule_suggested_amount": 3000},
                {"planned_amount": 3500, "rule_suggested_amount": 3500},
                {"planned_amount": 2000, "rule_suggested_amount": 2000},
            ],
            available_cash=5000,
        )

        self.assertEqual(
            [row["suggested_amount"] for row in result],
            [1764.71, 2058.82, 1176.47],
        )
        self.assertEqual(sum(row["funding_budget_amount"] for row in result), 5000)

    def test_base_plan_is_funded_before_enhancement(self) -> None:
        result = execution_service.allocate_funding_budgets(
            [
                {"planned_amount": 3000, "rule_suggested_amount": 4500},
                {"planned_amount": 2000, "rule_suggested_amount": 3000},
            ],
            available_cash=6000,
        )

        self.assertEqual([row["suggested_amount"] for row in result], [3600, 2400])

    def test_zero_rule_suggestion_does_not_consume_budget(self) -> None:
        result = execution_service.allocate_funding_budgets(
            [
                {"planned_amount": 3000, "rule_suggested_amount": 0},
                {"planned_amount": 3500, "rule_suggested_amount": 3500},
            ],
            available_cash=3500,
        )

        self.assertEqual(result[0]["funding_budget_amount"], 0)
        self.assertEqual(result[0]["suggested_amount"], 0)
        self.assertEqual(result[1]["suggested_amount"], 3500)

    def test_frozen_advice_cannot_be_overwritten(self) -> None:
        execution = self._add_execution("510300", 3000)
        first = execution_service.freeze_advice_batch(
            [{
                "execution_id": execution["id"],
                "rule_suggested_amount": 4500,
                "action": "enhance",
                "advice_reason": "首次建议",
            }],
            self._capacity(4000),
            generated_at="2026-07-23 10:00:00",
        )[0]
        second = execution_service.freeze_advice_batch(
            [{
                "execution_id": execution["id"],
                "rule_suggested_amount": 1000,
                "action": "base",
                "advice_reason": "刷新建议",
            }],
            self._capacity(1000),
            generated_at="2026-07-23 11:00:00",
        )[0]

        self.assertEqual(first["suggested_amount"], 4000)
        self.assertEqual(second["suggested_amount"], 4000)
        self.assertIn("首次建议", second["advice_reason"])
        self.assertNotIn("刷新建议", second["advice_reason"])
        self.assertEqual(second["advice_generated_at"], "2026-07-23 10:00:00")

    def test_later_same_day_advice_only_uses_unreserved_cash(self) -> None:
        first = self._add_execution("510300", 3000)
        second = self._add_execution("513650", 3500)
        execution_service.freeze_advice_batch(
            [{
                "execution_id": first["id"],
                "rule_suggested_amount": 3000,
                "action": "base",
                "advice_reason": "首个计划",
            }],
            self._capacity(5000),
        )

        rows = execution_service.freeze_advice_batch(
            [{
                "execution_id": second["id"],
                "rule_suggested_amount": 3500,
                "action": "base",
                "advice_reason": "稍后生成",
            }],
            self._capacity(5000),
        )
        by_code = {row["code"]: row for row in rows}

        self.assertEqual(by_code["513650"]["suggested_amount"], 2000)
        with sqlite.get_conn() as conn:
            total = conn.execute(
                "SELECT SUM(funding_budget_amount) FROM plan_execution"
                " WHERE scheduled_date='2026-07-23'"
            ).fetchone()[0]
        self.assertEqual(total, 5000)

    def test_linked_trade_prevents_first_advice_generation(self) -> None:
        execution = self._add_execution("510300", 3000)
        position_service.deposit(10_000, date="2026-07-22")
        position_service.record_trade(
            "510300", "buy", shares=1000, price=1, date="2026-07-23",
            plan_execution_id=execution["id"],
            execution_type="scheduled_dca",
        )

        row = execution_service.freeze_advice_batch(
            [{
                "execution_id": execution["id"],
                "rule_suggested_amount": 3000,
                "action": "base",
                "advice_reason": "不应写入",
            }],
            self._capacity(5000),
        )[0]

        self.assertIsNone(row["advice_generated_at"])
        self.assertIsNone(row["rule_suggested_amount"])

    def test_actual_amount_is_raw_and_extra_is_displayed(self) -> None:
        execution = self._add_execution("510300", 3500)
        execution_service.freeze_advice_batch(
            [{
                "execution_id": execution["id"],
                "rule_suggested_amount": 3500,
                "action": "base",
                "advice_reason": "基础投入",
            }],
            self._capacity(5000),
        )
        position_service.deposit(10_000, date="2026-07-22")
        for amount in (3000, 4000):
            position_service.record_trade(
                "510300", "buy", shares=amount, price=1, date="2026-07-23",
                plan_execution_id=execution["id"],
                execution_type="scheduled_dca",
            )
        execution_service.refresh_execution_status(
            execution["id"], as_of="2026-07-23")

        row = list_plan_executions(
            start="2026-07-23", end="2026-07-23",
            code="510300", status=None,
        )[0]
        self.assertEqual(row["actual_amount"], 7000)
        self.assertEqual(row["completion_ratio"], 1)
        self.assertEqual(row["extra_amount"], 3500)
        self.assertEqual(row["suggested_execution_rate"], 2)

    def test_monthly_feedback_uses_frozen_advice_and_actual(self) -> None:
        execution = self._add_execution("510300", 3500)
        execution_service.freeze_advice_batch(
            [{
                "execution_id": execution["id"],
                "rule_suggested_amount": 4500,
                "action": "enhance",
                "advice_reason": "规则增强",
            }],
            self._capacity(4000),
        )
        position_service.deposit(10_000, date="2026-07-22")
        position_service.record_trade(
            "510300", "buy", shares=4200, price=1, date="2026-07-23",
            plan_execution_id=execution["id"],
            execution_type="enhanced_dca",
        )
        execution_service.refresh_execution_status(
            execution["id"], as_of="2026-07-23")

        result = monthly_review._recommendation_feedback(
            sqlite, "2026-07-01", "2026-07-31")

        self.assertEqual(result["planned_amount"], 3500)
        self.assertEqual(result["rule_suggested_amount"], 4500)
        self.assertEqual(result["suggested_amount"], 4000)
        self.assertEqual(result["actual_amount"], 4200)
        self.assertEqual(result["advised_actual_amount"], 4200)
        self.assertEqual(result["extra_amount"], 200)

    def test_dashboard_monthly_actual_does_not_require_advice_snapshot(self) -> None:
        execution = self._add_execution("510300", 3500)
        position_service.deposit(10_000, date="2026-07-22")
        position_service.record_trade(
            "510300", "buy", shares=3500, price=1, date="2026-07-23",
            plan_execution_id=execution["id"],
            execution_type="scheduled_dca",
        )
        execution_service.refresh_execution_status(
            execution["id"], as_of="2026-07-23")

        investment_budget.set_budget("2026-07", 3500)
        status = _funding_status(
            period="2026-07", as_of=date(2026, 7, 23))

        self.assertEqual(status["monthly_budget"]["actual_amount"], 10_000)

    def test_today_plan_uses_real_execution_status(self) -> None:
        with sqlite.get_conn() as conn:
            conn.execute(
                "INSERT INTO investment_plan("
                "code,frequency,normal_amount,boost_ratio,weekday,status,start_date"
                ") VALUES('510300','weekly',3500,1.5,'thu','active','2026-07-01')"
            )
        execution = self._add_execution("510300", 3500)
        position_service.deposit(10_000, date="2026-07-22")
        position_service.record_trade(
            "510300", "buy", shares=3422, price=1, date="2026-07-23",
            plan_execution_id=execution["id"],
            execution_type="scheduled_dca",
        )
        guide = {"items": [{
            "code": "510300",
            "suggested_amount": 3500,
            "final_multiplier": 1,
            "action": "keep_base_dca",
            "explanation": "保持基础定投",
            "reason_codes": [],
        }]}

        with patch("web.routers.dashboard._date") as mocked_date:
            mocked_date.today.return_value = date(2026, 7, 23)
            result = _today_plan([], {"510300": "沪深300ETF"}, guide)

        self.assertEqual(result[0]["status"], "已执行")
        self.assertEqual(result[0]["actual_amount"], 3422)

    def test_guide_summary_does_not_treat_completed_day_as_pending(self) -> None:
        guide = {
            "regular_action": "今日 1 项待执行",
            "items": [{"code": "513650", "is_execution_day": True}],
        }
        _sync_guide_execution_summary(guide, [{
            "code": "513650",
            "status": "已执行",
            "actual_amount": 3422,
        }])

        self.assertEqual(guide["regular_action"], "今日1项已完成")
        self.assertEqual(guide["items"][0]["execution_status"], "已执行")
        self.assertEqual(guide["items"][0]["actual_amount"], 3422)


if __name__ == "__main__":
    unittest.main()
