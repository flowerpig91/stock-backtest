import unittest
from datetime import date, timedelta
from unittest.mock import patch

from monitor.discipline import build_habit_weeks, compute_discipline


class GrowthHabitWeeksTest(unittest.TestCase):
    today = date(2026, 8, 13)

    def execution(self, weeks_ago, status="completed", lifecycle="active"):
        monday = self.today - timedelta(days=self.today.weekday(), weeks=weeks_ago)
        return {
            "code": "510300",
            "scheduled_date": monday.isoformat(),
            "status": status,
            "lifecycle_status": lifecycle,
            "suggested_amount": 1000,
            "actual_amount": 1000 if status == "completed" else 0,
        }

    def test_new_user_only_real_completed_weeks_are_lit(self):
        weeks = build_habit_weeks([
            self.execution(2), self.execution(1, "missed"), self.execution(0)
        ], today=self.today)
        self.assertEqual(len(weeks), 52)
        self.assertEqual([row["completed"] for row in weeks[-3:]],
                         [True, False, True])
        self.assertFalse(any(row["completed"] for row in weeks[:-3]))

    def test_more_than_one_year_is_clipped_to_latest_52_weeks(self):
        executions = [self.execution(weeks_ago) for weeks_ago in range(80)]
        weeks = build_habit_weeks(executions, today=self.today)
        self.assertEqual(len(weeks), 52)
        self.assertTrue(all(row["completed"] for row in weeks))

    def test_single_plan_requires_completed_status(self):
        self.assertTrue(build_habit_weeks(
            [self.execution(0)], today=self.today)[-1]["completed"])
        self.assertFalse(build_habit_weeks(
            [self.execution(0, "pending")], today=self.today)[-1]["completed"])

    def test_all_plans_in_week_must_be_completed(self):
        completed = [self.execution(0), self.execution(0)]
        partial = [self.execution(0), self.execution(0, "missed")]
        self.assertTrue(build_habit_weeks(
            completed, today=self.today)[-1]["completed"])
        self.assertFalse(build_habit_weeks(
            partial, today=self.today)[-1]["completed"])

    def test_no_execution_means_no_manual_trade_can_light_week(self):
        weeks = build_habit_weeks([], today=self.today)
        self.assertFalse(any(row["completed"] for row in weeks))

    def test_non_completed_sell_equivalent_cannot_light_week(self):
        weeks = build_habit_weeks(
            [self.execution(0, "skipped")], today=self.today)
        self.assertFalse(weeks[-1]["completed"])

    def test_not_started_calendar_instance_is_not_due(self):
        weeks = build_habit_weeks(
            [self.execution(0, lifecycle="not_started")], today=self.today)
        self.assertFalse(weeks[-1]["completed"])

    @patch("monitor.plan_execution_service.first_execution_dates", return_value={})
    @patch("monitor.plan_execution_service.refresh_execution_statuses")
    @patch("monitor.plan_execution_service.generate_execution_instances")
    @patch("monitor.plan_execution_service.list_execution_instances")
    def test_lifetime_count_is_independent_from_ytd_period(
        self, list_instances, _generate, _refresh, _first_dates
    ):
        ytd = [self.execution(0)]
        habit = [self.execution(0)]
        lifetime = [self.execution(0), self.execution(60),
                    self.execution(70, "missed")]
        list_instances.side_effect = [ytd, habit, lifetime]
        result = compute_discipline(period="ytd")
        self.assertEqual(result["total"]["completed_count"], 1)
        self.assertEqual(result["lifetime_completed_count"], 2)


if __name__ == "__main__":
    unittest.main()
