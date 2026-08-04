from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import inspect, select, text

from monitor import auth
from monitor.database import orm_base
from monitor.database.orm_base import create_schema, get_engine, session_scope
from monitor.database.orm_models import UserOrm, UserSessionOrm
from monitor.database.user_migration import migrate_initial_user


class AuthenticationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.url = f"sqlite:///{Path(self.tmp.name) / 'auth.db'}"
        self.db_patch = patch.object(orm_base, "DATABASE_URL", self.url)
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        orm_base.configure_engine(self.url)
        create_schema()

    def test_initial_user_claims_legacy_private_data(self) -> None:
        with get_engine().begin() as connection:
            connection.execute(text(
                "INSERT INTO account_funds(date,change_type,amount,balance,source_type,note) "
                "VALUES('2026-08-01','deposit',100,100,'deposit','')"
            ))
        with patch.dict("os.environ", {
            "ETF_INITIAL_USERNAME": "owner",
            "ETF_INITIAL_PASSWORD": "test-password",
        }):
            user_id = migrate_initial_user()
            self.assertEqual(migrate_initial_user(), user_id)

        with get_engine().connect() as connection:
            columns = {item["name"] for item in inspect(connection).get_columns("account_funds")}
            owner = connection.execute(text(
                "SELECT user_id FROM account_funds LIMIT 1")).scalar_one()
        self.assertIn("user_id", columns)
        self.assertEqual(owner, user_id)
        self.assertIsNotNone(auth.authenticate("owner", "test-password"))
        self.assertIsNone(auth.authenticate("owner", "wrong-password"))

    def test_access_refresh_logout_and_password_change(self) -> None:
        with session_scope() as session:
            user = UserOrm(
                username="owner", password_hash=auth.hash_password("old-password"),
                display_name="Owner", role="admin", status="active",
                created_at="2026-08-04 12:00:00",
            )
            session.add(user)
            session.flush()
            user_id = user.id

        user = auth.get_user(user_id)
        with patch.dict("os.environ", {"ETF_JWT_SECRET": "unit-test-secret"}):
            tokens = auth.issue_tokens(user)
            claims = auth.decode_access_token(tokens["access_token"])
            self.assertEqual(claims["sub"], str(user_id))
            refreshed = auth.refresh_tokens(tokens["refresh_token"])
            self.assertIsNotNone(refreshed)
            _, replacement = refreshed
            auth.revoke_refresh_token(replacement["refresh_token"])
            self.assertIsNone(auth.refresh_tokens(replacement["refresh_token"]))

            self.assertTrue(auth.change_password(
                user_id, "old-password", "new-password"))
            self.assertIsNone(auth.authenticate("owner", "old-password"))
            self.assertIsNotNone(auth.authenticate("owner", "new-password"))
            with session_scope() as session:
                active_sessions = session.scalars(select(UserSessionOrm).where(
                    UserSessionOrm.user_id == user_id,
                    UserSessionOrm.revoked_at.is_(None),
                )).all()
            self.assertEqual(active_sessions, [])


if __name__ == "__main__":
    unittest.main()
