import unittest

from monitor.plan_execution_service import completion_target


class PlanExecutionCompletionTest(unittest.TestCase):
    def test_uses_positive_rule_suggested_amount(self):
        self.assertEqual(completion_target({
            "planned_amount": 1000,
            "suggested_amount": 1500,
        }), 1500)

    def test_zero_rule_advice_falls_back_to_base_plan(self):
        self.assertEqual(completion_target({
            "planned_amount": 1000,
            "suggested_amount": 0,
            "action": "no_action",
        }), 1000)

    def test_missing_suggestion_falls_back_to_base_plan(self):
        self.assertEqual(completion_target({
            "planned_amount": 1000,
            "suggested_amount": None,
        }), 1000)


if __name__ == "__main__":
    unittest.main()
