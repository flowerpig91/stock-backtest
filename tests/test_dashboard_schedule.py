import unittest
from datetime import date
from unittest.mock import patch

from sqlalchemy.exc import OperationalError

from monitor.plan_execution_service import _generate_with_deadlock_retry
from web.routers.dashboard import (
    _latest_report_per_code, _market_overview, _short_action_label, _today_plan,
)
from monitor.services.dashboard_service import _weekly_plan


class DashboardScheduleTest(unittest.TestCase):
    @patch("web.routers.dashboard.db.get_investment_plans", return_value=[
        {"id": 8, "status": "ended", "code": "588000"},
    ])
    @patch("monitor.plan_execution_service.refresh_execution_statuses", return_value=[{
        "id": 91, "plan_id": 8, "code": "588000",
        "scheduled_date": "2026-08-20", "status": "pending",
    }])
    @patch("monitor.plan_execution_service.generate_execution_instances", return_value=[])
    def test_weekly_plan_hides_future_instances_of_ended_plan(
        self, _generate, _refresh, _plans,
    ):
        self.assertEqual(_weekly_plan({}, user_id=5), [])

    @patch("monitor.plan_execution_service.refresh_execution_statuses", return_value=[])
    @patch("monitor.plan_execution_service.generate_execution_instances", return_value=[])
    @patch("web.routers.dashboard.db.get_investment_plans", return_value=[])
    def test_weekly_plan_passes_dates_as_keywords(self, _plans, _generate, refresh):
        self.assertEqual(_weekly_plan({}, user_id=23), [])
        self.assertEqual(_generate.call_args.args[0], 23)
        args, kwargs = refresh.call_args
        self.assertEqual(args, ())
        self.assertEqual(kwargs["user_id"], 23)
        self.assertIn("start", kwargs)
        self.assertIn("end", kwargs)
        self.assertIn("as_of", kwargs)

    def test_short_action_label_does_not_return_full_explanation(self):
        self.assertEqual(_short_action_label("wait_for_premium"), "等待溢价")
        self.assertEqual(_short_action_label("enhance"), "条件增强")

    @patch("monitor.plan_execution_service.time.sleep")
    @patch("monitor.plan_execution_service._insert_execution_instances")
    def test_execution_generation_retries_mysql_deadlock(self, insert, sleep):
        deadlock = OperationalError(
            "INSERT", {}, RuntimeError(1213, "Deadlock found"))
        insert.side_effect = [deadlock, None]
        from datetime import date
        _generate_with_deadlock_retry(7, date(2026, 8, 1), date(2026, 8, 5))
        self.assertEqual(insert.call_count, 2)
        sleep.assert_called_once()

    def test_latest_report_per_code_works_without_today_report(self):
        rows = [
            {"code": "510300", "date": "2026-07-21"},
            {"code": "513100", "date": "2026-07-22"},
            {"code": "510300", "date": "2026-07-22"},
        ]
        latest = {row["code"]: row for row in _latest_report_per_code(rows)}
        self.assertEqual(latest["510300"]["date"], "2026-07-22")
        self.assertEqual(latest["513100"]["date"], "2026-07-22")

    @patch("monitor.discipline.is_plan_due_on", return_value=True)
    @patch("web.routers.dashboard.db.get_investment_plans")
    @patch("monitor.plan_execution_service.generate_execution_instances", return_value=[])
    @patch("monitor.plan_execution_service.refresh_execution_statuses", return_value=[])
    def test_due_plan_is_not_hidden_when_rule_data_is_missing(
        self, _refresh, _generate, plans, _due,
    ):
        plans.return_value = [{
            "code": "510300", "amount": 1000, "status": "active"
        }]
        result = _today_plan([], {"510300": "沪深300ETF"}, {"items": []})
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["amount"], 1000)
        self.assertEqual(result[0]["status"], "待执行")

    @patch("monitor.discipline.is_plan_due_on", return_value=True)
    @patch("web.routers.dashboard.db.get_investment_plans")
    @patch("monitor.plan_execution_service.generate_execution_instances", return_value=[])
    @patch("monitor.plan_execution_service.refresh_execution_statuses")
    def test_zero_market_advice_does_not_erase_due_plan_amount(
        self, refresh, _generate, plans, _due,
    ):
        plans.return_value = [{
            "code": "588000", "amount": 1000, "status": "active"
        }]
        refresh.return_value = [{
            "id": 9, "code": "588000", "scheduled_date": date.today().isoformat(),
            "suggested_amount": 1000, "actual_amount": 0, "status": "pending",
        }]
        guide = {"items": [{
            "code": "588000", "action": "data_pending",
            "suggested_amount": 0, "final_multiplier": 1,
            "explanation": "等待行情", "reason_codes": ["data_pending"],
        }]}
        result = _today_plan([], {"588000": "科创50ETF"}, guide, user_id=7)
        self.assertEqual(result[0]["amount"], 1000)
        self.assertEqual(result[0]["suggested_amount"], 1000)
        self.assertEqual(result[0]["status"], "待执行")

    @patch("monitor.discipline.is_plan_due_on", return_value=True)
    @patch("web.routers.dashboard.db.get_investment_plans", return_value=[])
    @patch("monitor.plan_execution_service.generate_execution_instances", return_value=[])
    @patch("monitor.plan_execution_service.refresh_execution_statuses", return_value=[])
    def test_today_plan_uses_explicit_user_scope(
        self, refresh, generate, plans, _due,
    ):
        self.assertEqual(
            _today_plan([], {}, {"items": []}, user_id=29),
            [],
        )
        generate.assert_called_once()
        self.assertEqual(generate.call_args.args[0], 29)
        self.assertEqual(refresh.call_args.kwargs["user_id"], 29)
        plans.assert_called_once_with(user_id=29)

    @patch("web.routers.dashboard.db.get_watch_item")
    def test_market_overview_counts_opportunities_and_waiting(self, watch_item):
        watch_item.side_effect = lambda code: {
            "region": "us" if code == "513100" else "cn"
        }
        result = _market_overview({
            "date": "2026-08-05",
            "items": [
                {"code": "510300", "zone": "opportunity", "action": "base_purchase"},
                {"code": "513100", "zone": "extreme", "action": "wait_for_premium"},
            ],
        })
        self.assertEqual(result["opportunity_count"], 2)
        self.assertEqual(result["waiting_count"], 1)
        overseas = next(row for row in result["regions"] if row["id"] == "overseas")
        self.assertEqual(overseas["temperature"], "warm")


if __name__ == "__main__":
    unittest.main()
