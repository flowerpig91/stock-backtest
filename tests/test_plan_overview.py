from __future__ import annotations

import unittest
from datetime import date
from unittest.mock import patch

from types import SimpleNamespace

from web.routers.plans import (
    end_plan_by_id, get_plan_overview, list_plans, set_plan_status_by_id,
)
from web.schemas import PlanStatusIn


class PlanOverviewTests(unittest.TestCase):
    @patch("monitor.services.plan_service.snapshot_service.invalidate_dashboard")
    @patch("monitor.services.plan_service.db.get_etf_info")
    @patch("monitor.services.plan_service.db.set_investment_plan_status_by_id")
    def test_plan_can_pause_and_resume_without_replacing_configuration(
        self, set_status, etf, invalidate,
    ) -> None:
        set_status.return_value = {"id": 88, "code": "510300", "status": "paused"}
        etf.return_value = SimpleNamespace(name="沪深300ETF")

        result = set_plan_status_by_id(
            88, PlanStatusIn(status="paused"),
            SimpleNamespace(id=7),
        )

        self.assertEqual(result["status"], "paused")
        self.assertEqual(result["name"], "沪深300ETF")
        set_status.assert_called_once_with(7, 88, "paused")
        invalidate.assert_called_once_with(7)

    @patch("monitor.services.plan_service.snapshot_service.invalidate_dashboard")
    @patch("monitor.services.plan_service.db.set_investment_plan_status_by_id")
    def test_delete_plan_preserves_history_contract(
        self, end, invalidate,
    ) -> None:
        end.return_value = {"id": 88, "code": "510300", "status": "ended"}
        result = end_plan_by_id(88, SimpleNamespace(id=7))

        end.assert_called_once_with(7, 88, "ended")
        invalidate.assert_called_once_with(7)
        self.assertEqual(result["id"], 88)
        self.assertIn("历史已保留", result["note"])

    @patch("monitor.plan_execution_service.first_execution_dates",
           return_value={})
    @patch("monitor.plan_execution_service.scheduled_dates")
    @patch("monitor.discipline.is_plan_due_on", return_value=False)
    @patch("monitor.strategy.cash_defense.suggested_monthly_invest",
           return_value=5000)
    @patch("monitor.services.plan_service.db.all_etf_info")
    @patch("monitor.services.plan_service.db.get_investment_plans")
    def test_plan_list_contains_catalog_name(
        self, plans, catalog, _monthly, _due, scheduled, _first_dates,
    ) -> None:
        plans.return_value = [{"code": "510300", "status": "active"}]
        catalog.return_value = [
            SimpleNamespace(code="510300", name="沪深300ETF")]
        scheduled.return_value = [date.today()]

        result = list_plans(SimpleNamespace(id=7))

        self.assertEqual(result["plans"][0]["name"], "沪深300ETF")
        self.assertEqual(
            result["plans"][0]["next_investment_date"],
            date.today().isoformat(),
        )

    @patch("monitor.plan_execution_service.refresh_execution_statuses")
    @patch("monitor.plan_execution_service.generate_execution_instances")
    @patch("monitor.plan_execution_service.list_execution_instances")
    @patch("monitor.services.plan_service.db.get_investment_plans")
    def test_overview_uses_settled_execution_semantics(
        self, plans, executions, _generate, _refresh,
    ) -> None:
        today = date.today()
        period = today.strftime("%Y-%m")
        plans.return_value = [
            {"code": "510300", "frequency": "weekly",
             "amount": 1500, "status": "active"},
            {"code": "513050", "frequency": "monthly",
             "amount": 2000, "status": "active"},
            {"code": "588000", "frequency": "weekly",
             "amount": 1000, "status": "paused"},
        ]
        executions.return_value = [
            {"scheduled_date": f"{period}-01", "status": "completed",
             "planned_amount": 1500, "actual_amount": 1500},
            {"scheduled_date": f"{period}-02", "status": "missed",
             "planned_amount": 1500, "actual_amount": 0},
            {"scheduled_date": f"{period}-03", "status": "waited",
             "planned_amount": 2000, "actual_amount": 0},
            {"scheduled_date": f"{period}-04", "status": "pending",
             "planned_amount": 1500, "actual_amount": 0},
        ]

        result = get_plan_overview(months=1, user=SimpleNamespace(id=7))

        self.assertEqual(result["plan_counts"]["active"], 2)
        self.assertEqual(result["contribution"]["weekly_base_amount"], 1500)
        self.assertEqual(result["contribution"]["monthly_base_amount"], 2000)
        self.assertEqual(result["execution"]["settled_count"], 2)
        self.assertEqual(result["execution"]["waited_count"], 1)
        self.assertEqual(result["execution"]["execution_rate"], 0.5)
        self.assertEqual(result["health_status"], "attention")
        self.assertEqual(result["monthly_trend"][0]["actual_amount"], 1500)

    @patch("monitor.plan_execution_service.refresh_execution_statuses")
    @patch("monitor.plan_execution_service.generate_execution_instances")
    @patch("monitor.plan_execution_service.list_execution_instances",
           return_value=[])
    @patch("monitor.services.plan_service.db.get_investment_plans", return_value=[])
    def test_empty_overview_has_no_fake_rate(self, *_mocks) -> None:
        result = get_plan_overview(months=1, user=SimpleNamespace(id=7))

        self.assertEqual(result["data_status"], "empty")
        self.assertEqual(result["health_status"], "empty")
        self.assertIsNone(result["execution"]["execution_rate"])


if __name__ == "__main__":
    unittest.main()
