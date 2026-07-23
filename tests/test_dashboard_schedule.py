import unittest
from unittest.mock import patch

from web.routers.dashboard import _latest_report_per_code, _today_plan


class DashboardScheduleTest(unittest.TestCase):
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
    def test_due_plan_is_not_hidden_when_rule_data_is_missing(self, plans, _due):
        plans.return_value = [{
            "code": "510300", "normal_amount": 1000, "status": "active"
        }]
        result = _today_plan([], {"510300": "沪深300ETF"}, {"items": []})
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["amount"], 1000)
        self.assertEqual(result[0]["status"], "数据待更新")


if __name__ == "__main__":
    unittest.main()
