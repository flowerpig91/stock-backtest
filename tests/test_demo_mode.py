from __future__ import annotations

import unittest
from pathlib import Path

from monitor.user_scope import current_user_id
from web.demo.provider import StaticSnapshotProvider
from web.main import app


class DemoModeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.provider = StaticSnapshotProvider()

    def test_demo_contract_is_public_and_read_only(self):
        schema = app.openapi()
        expected = {
            "/api/v1/demo/home",
            "/api/v1/demo/observations",
            "/api/v1/demo/observations/{code}",
            "/api/v1/demo/notifications",
            "/api/v1/demo/notifications/{message_id}",
            "/api/v1/demo/growth",
        }
        self.assertTrue(expected.issubset(schema["paths"]))
        for path in expected:
            self.assertEqual(set(schema["paths"][path]), {"get"})

    def test_demo_routes_do_not_require_user_dependency(self):
        operations = [
            operation
            for path, methods in app.openapi()["paths"].items()
            if path.startswith("/api/v1/demo/")
            for operation in methods.values()
        ]
        self.assertTrue(operations)
        self.assertTrue(all("security" not in operation for operation in operations))
        self.assertIsNone(current_user_id())

    def test_static_snapshots_are_isolated_between_requests(self):
        first = self.provider.observations()
        first["items"][0]["name"] = "被请求修改"
        second = self.provider.observations()
        self.assertEqual(second["items"][0]["name"], "沪深300ETF")

    def test_demo_has_no_fake_asset_and_has_explicit_sample_state(self):
        home = self.provider.home()
        growth = self.provider.growth()
        self.assertTrue(home["demo"])
        self.assertIsNone(home["dashboard"]["asset"])
        self.assertEqual(
            growth["dashboard"]["investment_status"]["stage"],
            "示例成长记录",
        )

    def test_observation_and_notification_ids_stay_in_demo_namespace(self):
        self.assertIsNotNone(self.provider.observation_detail("513100"))
        self.assertIsNone(self.provider.observation_detail("159999"))
        message = self.provider.notification_detail(900001)
        self.assertEqual(message["payload"]["symbol"], "513100")
        self.assertIsNone(self.provider.notification_detail(1))

    def test_demo_implementation_does_not_import_user_repositories(self):
        demo_root = Path(__file__).resolve().parents[1] / "web" / "demo"
        source = "\n".join(
            path.read_text(encoding="utf-8")
            for path in demo_root.glob("*.py")
        )
        self.assertNotIn("orm_repository", source)
        self.assertNotIn("current_user", source)
        self.assertNotIn("user_id", source)


if __name__ == "__main__":
    unittest.main()
