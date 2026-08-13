import unittest
from argparse import Namespace
from unittest.mock import Mock

from scripts.clear_user_data import DIRECT_USER_TABLES, clear, resolve_users


class ClearUserDataScriptTest(unittest.TestCase):
    def test_core_user_fact_tables_are_included(self):
        required = {
            "trade_logs", "position", "position_adjustment", "account_funds",
            "plan_execution", "investment_plan", "cash_plan", "user_watchlist",
            "investment_budget", "portfolio_snapshots", "user_portfolios",
            "notification_message", "notification_preferences",
        }
        self.assertTrue(required.issubset(set(DIRECT_USER_TABLES)))
        self.assertNotIn("users", DIRECT_USER_TABLES)
        self.assertNotIn("instrument", DIRECT_USER_TABLES)
        self.assertNotIn("daily_bar", DIRECT_USER_TABLES)

    def test_clear_deletes_user_account_last(self):
        connection = Mock()
        clear(connection, set(), 7)
        statement, params = connection.execute.call_args.args
        self.assertEqual(statement.text, "DELETE FROM users WHERE id=:user_id")
        self.assertEqual(params, {"user_id": 7})

    def test_all_users_target_selects_every_account(self):
        connection = Mock()
        result = Mock()
        result.mappings.return_value.all.return_value = [
            {"id": 1, "email": "a@example.com", "status": "active"},
            {"id": 2, "email": "b@example.com", "status": "active"},
        ]
        connection.execute.return_value = result
        users = resolve_users(connection, Namespace(
            all_users=True, user_id=None, email=None))
        self.assertEqual([row["id"] for row in users], [1, 2])
        self.assertIn("FROM users ORDER BY id", connection.execute.call_args.args[0].text)


if __name__ == "__main__":
    unittest.main()
