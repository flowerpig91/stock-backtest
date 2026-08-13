import unittest
from unittest.mock import patch

from monitor.services import plan_service
from monitor.services.errors import NotFoundError, ValidationError
from web.schemas import PlanIn


class PlanDuplicateGuardTest(unittest.TestCase):
    @staticmethod
    def body(code: str = "510300") -> PlanIn:
        return PlanIn(
            code=code, frequency="weekly", amount=1000,
            boost_ratio=1.0, weekday="thu", status="active",
            start_date="2026-08-13",
        )

    @patch("monitor.services.plan_service.db.get_investment_plan")
    def test_create_rejects_existing_plan_in_every_lifecycle(self, existing):
        for status in ("active", "paused", "ended"):
            with self.subTest(status=status):
                existing.return_value = {"id": 8, "code": "510300", "status": status}
                with self.assertRaises(ValidationError):
                    plan_service.create_plan(self.body(), 5)

    @patch("monitor.services.plan_service.set_plan", return_value={"id": 9})
    @patch("monitor.services.plan_service.db.get_investment_plan", return_value=None)
    def test_create_new_plan_uses_existing_write_path(self, _existing, set_plan):
        result = plan_service.create_plan(self.body(), 5)
        self.assertEqual(result["id"], 9)
        set_plan.assert_called_once()

    @patch("monitor.services.plan_service.db.get_investment_plan_by_id", return_value=None)
    def test_update_requires_owned_existing_plan(self, _existing):
        with self.assertRaises(NotFoundError):
            plan_service.update_plan(8, self.body(), 5)

    @patch("monitor.services.plan_service.db.get_investment_plan_by_id",
           return_value={"id": 8, "code": "588000"})
    def test_update_cannot_change_instrument(self, _existing):
        with self.assertRaises(ValidationError):
            plan_service.update_plan(8, self.body("510300"), 5)


if __name__ == "__main__":
    unittest.main()
