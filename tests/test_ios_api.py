from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from monitor import auth
from monitor.database import orm_base
from monitor.database.orm_base import create_schema, session_scope
from monitor.database.orm_models import UserOrm
from web.main import app
from web.routers import ios


class IosApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        url = f"sqlite:///{Path(self.tmp.name) / 'ios-api.db'}"
        self.db_patch = patch.object(orm_base, "DATABASE_URL", url)
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        orm_base.configure_engine(url)
        create_schema()
        with session_scope() as session:
            user = UserOrm(
                username="admin", password_hash=auth.hash_password("admin"),
                display_name="管理员", role="admin", status="active",
                created_at="2026-08-04 12:00:00",
            )
            session.add(user)
            session.flush()
            self.user_id = user.id

    def _user(self) -> UserOrm:
        return auth.get_user(self.user_id)

    def test_documented_v1_routes_are_registered(self) -> None:
        paths = set(app.openapi()["paths"])
        required = {
            "/api/v1/auth/login", "/api/v1/auth/refresh",
            "/api/v1/auth/logout", "/api/v1/me", "/api/v1/dashboard",
            "/api/v1/positions", "/api/v1/cash", "/api/v1/trades",
            "/api/v1/asset-analytics", "/api/v1/cash-flows",
            "/api/v1/trades/paged",
            "/api/v1/plans", "/api/v1/plans/overview",
            "/api/v1/plans/{code}/status", "/api/v1/plans/{code}",
            "/api/v1/plan-executions",
            "/api/v1/investment-budget", "/api/v1/watchlist",
            "/api/v1/range-metrics", "/api/v1/premium-history",
            "/api/v1/monthly-review", "/api/v1/wealth-archive",
            "/api/v1/devices", "/api/v1/notification-preferences",
            "/api/v1/ai/coach",
            "/api/v1/etfs/search", "/api/v1/portfolio",
            "/api/v1/onboarding/steps",
            "/api/v1/cash-allocation", "/api/v1/user/status",
        }
        self.assertEqual(required - paths, set())

    def test_device_registration_is_idempotent_per_user(self) -> None:
        body = ios.DeviceIn(
            device_id="installation-1", device_token="token-a",
            environment="sandbox",
        )
        first = ios.register_device(body, self._user())
        body.device_token = "token-b"
        second = ios.register_device(body, self._user())
        self.assertEqual(first["id"], second["id"])
        self.assertTrue(second["enabled"])
        self.assertEqual(
            ios.remove_device("installation-1", self._user()),
            {"removed": "installation-1"},
        )

    def test_profile_and_notification_preferences(self) -> None:
        profile = ios.update_profile(
            ios.ProfileUpdate(display_name="ETF用户"), self._user())
        self.assertEqual(profile["display_name"], "ETF用户")

        defaults = ios.get_notification_preferences(self._user())
        self.assertTrue(defaults["apns_enabled"])
        changed = ios.set_notification_preferences(
            ios.NotificationPreferencesIn(
                telegram_enabled=False, apns_enabled=True,
                morning_enabled=True, afternoon_enabled=False,
            ),
            self._user(),
        )
        self.assertFalse(changed["telegram_enabled"])
        self.assertFalse(changed["afternoon_enabled"])

    def test_access_token_contains_session_id(self) -> None:
        with patch.dict("os.environ", {"ETF_JWT_SECRET": "ios-test-secret"}):
            tokens = auth.issue_tokens(self._user(), "installation-1")
            claims = auth.decode_access_token(tokens["access_token"])
        self.assertIsInstance(claims["sid"], int)
        self.assertEqual(claims["sub"], str(self.user_id))


if __name__ == "__main__":
    unittest.main()
