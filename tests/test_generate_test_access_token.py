from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from scripts.generate_test_access_token import generate_test_access_token


class GenerateTestAccessTokenTests(unittest.TestCase):
    @patch("scripts.generate_test_access_token.auth.create_access_token")
    @patch("scripts.generate_test_access_token.auth.get_user_by_email")
    def test_generates_real_signer_token_without_session(
        self, get_user, create_access_token,
    ) -> None:
        user = SimpleNamespace(id=71, status="active")
        get_user.return_value = user
        create_access_token.return_value = ("signed.jwt.token", 900)

        token = generate_test_access_token(" User@Example.com ")

        self.assertEqual(token, "signed.jwt.token")
        get_user.assert_called_once_with("user@example.com")
        create_access_token.assert_called_once_with(user, session_id=None)

    @patch("scripts.generate_test_access_token.auth.get_user_by_email",
           return_value=None)
    def test_rejects_unknown_user(self, _get_user) -> None:
        with self.assertRaisesRegex(ValueError, "用户不存在"):
            generate_test_access_token("missing@example.com")

    @patch("scripts.generate_test_access_token.auth.get_user_by_email")
    def test_rejects_inactive_user(self, get_user) -> None:
        get_user.return_value = SimpleNamespace(id=71, status="deleted")
        with self.assertRaisesRegex(ValueError, "不是 active"):
            generate_test_access_token("deleted@example.com")


if __name__ == "__main__":
    unittest.main()
