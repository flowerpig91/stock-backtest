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
        self.assertIn("/api/v1/auth/login", paths)
        self.assertIn("/api/v1/auth/email/code", paths)
        self.assertIn("/api/v1/auth/email/register", paths)
        self.assertIn("/api/v1/auth/email/login", paths)
        self.assertIn("/api/v1/auth/account", paths)
        self.assertEqual(set(paths["/api/v1/auth/account"]), {"delete"})

    def test_user_model_has_unique_email_identity(self):
        self.assertIn("email", UserOrm.__table__.columns)
        self.assertIn("username", UserOrm.__table__.columns)
        self.assertIn("password_hash", UserOrm.__table__.columns)
        unique_columns = {
            tuple(constraint.columns.keys())
            for constraint in UserOrm.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        self.assertIn(("email",), unique_columns)
        self.assertIn(("username",), unique_columns)

    def test_password_hash_is_salted_and_verifiable(self):
        encoded = auth.hash_password("correct horse battery staple")
        self.assertNotIn("correct horse battery staple", encoded)
        self.assertTrue(auth.verify_password("correct horse battery staple", encoded))
        self.assertFalse(auth.verify_password("wrong", encoded))

    def test_account_delete_anonymizes_identity_and_preserves_facts(self):
        session = Mock()
        user = Mock(status="active")
        session.get.return_value = user

        @contextmanager
        def scope():
            yield session

        with patch.object(auth, "session_scope", scope):
            auth.delete_account(42)

        sql = "\n".join(str(call.args[0]) for call in session.execute.call_args_list)
        self.assertIn("UPDATE user_sessions", sql)
        self.assertIn("UPDATE user_devices", sql)
        self.assertIn("UPDATE market_data_sync_job", sql)
        self.assertNotIn("DELETE FROM", sql)
        self.assertEqual(user.status, "deleted")
        self.assertTrue(user.email.endswith("@invalid.local"))
        self.assertIsNotNone(user.deleted_at)


if __name__ == "__main__":
    unittest.main()
