from __future__ import annotations

import os
import unittest
from contextlib import contextmanager
from unittest.mock import Mock
from unittest.mock import patch

from monitor import auth, email_verification
from monitor.database.orm_models import UserOrm
from web.main import app


class EmailAuthenticationTests(unittest.TestCase):
    def setUp(self) -> None:
        email_verification.reset_for_tests()

    def test_email_is_normalized_and_validated(self):
        self.assertEqual(
            email_verification.normalize_email(" User@Example.COM "),
            "user@example.com",
        )
        with self.assertRaises(ValueError):
            email_verification.normalize_email("not-an-email")

    def test_fixed_code_requires_prior_issue_and_is_single_use(self):
        with patch.dict(os.environ, {"ETF_EMAIL_VERIFICATION_CODE": "1234"}):
            self.assertFalse(email_verification.verify_code(
                "a@example.com", "1234", "client", "login"))
            email_verification.issue_code(
                "a@example.com", "client", "login")
            self.assertTrue(email_verification.verify_code(
                "a@example.com", "1234", "client", "login"))
            self.assertFalse(email_verification.verify_code(
                "a@example.com", "1234", "client", "login"))

    def test_code_is_bound_to_purpose(self):
        email_verification.issue_code(
            "a@example.com", "client", "register")
        self.assertFalse(email_verification.verify_code(
            "a@example.com", "1234", "client", "delete_account"))

    def test_issue_endpoint_is_rate_limited(self):
        for _ in range(email_verification.MAX_ISSUES):
            email_verification.issue_code(
                "rate@example.com", "client", "login")
        with self.assertRaises(email_verification.VerificationRateLimited):
            email_verification.issue_code(
                "rate@example.com", "client", "login")

    def test_email_and_account_delete_contracts_are_registered(self):
        paths = app.openapi()["paths"]
        self.assertIn("/api/v1/auth/email/code", paths)
        self.assertIn("/api/v1/auth/email/register", paths)
        self.assertIn("/api/v1/auth/email/login", paths)
        self.assertIn("/api/v1/auth/account", paths)
        self.assertEqual(set(paths["/api/v1/auth/account"]), {"delete"})

    def test_user_model_has_unique_email_identity(self):
        self.assertIn("email", UserOrm.__table__.columns)
        unique_columns = {
            tuple(constraint.columns.keys())
            for constraint in UserOrm.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        self.assertIn(("email",), unique_columns)

    def test_account_delete_removes_private_rows_but_not_market_facts(self):
        session = Mock()
        session.get_bind.return_value = object()
        inspector = Mock()
        inspector.get_table_names.return_value = [
            "users", "user_sessions", "trade_logs", "user_portfolios",
            "portfolio_allocations", "notification_message",
            "notification_delivery", "market_data_sync_job",
            "market_daily_bar",
        ]
        columns = {
            "users": ["id", "email"],
            "user_sessions": ["id", "user_id"],
            "trade_logs": ["id", "user_id"],
            "user_portfolios": ["id", "user_id"],
            "portfolio_allocations": ["id", "portfolio_id"],
            "notification_message": ["id", "user_id"],
            "notification_delivery": ["id", "notification_id"],
            "market_data_sync_job": ["id", "requested_by_user_id"],
            "market_daily_bar": ["id", "instrument_id"],
        }
        inspector.get_columns.side_effect = lambda table: [
            {"name": name} for name in columns[table]
        ]

        @contextmanager
        def scope():
            yield session

        with patch.object(auth, "session_scope", scope), patch.object(
                auth, "inspect", return_value=inspector):
            auth.delete_account(42)

        sql = "\n".join(str(call.args[0]) for call in session.execute.call_args_list)
        self.assertIn("DELETE FROM `trade_logs`", sql)
        self.assertIn("DELETE FROM `user_sessions`", sql)
        self.assertIn("DELETE FROM portfolio_allocations", sql)
        self.assertIn("DELETE FROM notification_delivery", sql)
        self.assertIn("UPDATE market_data_sync_job", sql)
        self.assertIn("DELETE FROM users", sql)
        self.assertNotIn("DELETE FROM market_daily_bar", sql)


if __name__ == "__main__":
    unittest.main()
