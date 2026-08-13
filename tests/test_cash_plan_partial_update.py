import unittest
from types import SimpleNamespace
from unittest.mock import patch

from web.routers.strategy import set_cash_plan
from web.schemas import CashPlanIn


class CashPlanPartialUpdateTest(unittest.TestCase):
    @patch("web.routers.strategy.snapshot_service.invalidate_dashboard")
    @patch("web.routers.strategy.db.set_cash_plan")
    @patch("web.routers.strategy.db.get_cash_plan")
    @patch("monitor.strategy.cash_defense.evaluate_cash_plan", return_value={})
    def test_hidden_fields_are_preserved_when_omitted(
        self, _evaluate, get_plan, set_plan, _invalidate
    ):
        get_plan.side_effect = [
            {"min_cash": 1000, "emergency_months": 9,
             "monthly_invest_capacity": 2000,
             "investment_capacity_source": "salary"},
            {"min_cash": 3000, "emergency_months": 9,
             "monthly_invest_capacity": 5000,
             "investment_capacity_source": "salary"},
        ]
        body = CashPlanIn(min_cash=3000, monthly_invest_capacity=5000)
        set_cash_plan.__wrapped__(body, SimpleNamespace(id=7))
        set_plan.assert_called_once_with(7, 3000, 9, 5000, "salary")


if __name__ == "__main__":
    unittest.main()
