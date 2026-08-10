from __future__ import annotations

import unittest
from pathlib import Path

from monitor.database.orm_models import MODEL_BY_TABLE, NotificationMessageOrm
from monitor.notification.message_service import CATEGORIES, _message_dict
from monitor.market_data.chart_service import _premium_status, _sample
from web.main import app


class NotificationMessageCenterTests(unittest.TestCase):
    def test_only_supported_user_categories_are_exposed(self):
        self.assertEqual(CATEGORIES, {
            "market_alert", "plan_reminder", "system"})
        self.assertNotIn("position_alert", CATEGORIES)

    def test_message_fact_delivery_and_template_tables_are_registered(self):
        self.assertTrue({
            "notification_message", "notification_delivery",
            "notification_template",
        }.issubset(MODEL_BY_TABLE))

    def test_message_response_keeps_structured_payload_and_read_state(self):
        row = NotificationMessageOrm(
            id=11, user_id=7, category="market_alert",
            scene="daily_market_scan", message_type="market_watch_report",
            severity="warning", title="纳指ETF进入关注区域",
            summary="回撤15%", content="完整内容",
            payload_json='{"symbol":"513100","drawdown":-15.0}',
            idempotency_key="key", occurred_at="2026-08-10T09:30:00+08:00",
            created_at="2026-08-10T09:30:00+08:00",
        )
        result = _message_dict(row)
        self.assertEqual(result["payload"]["symbol"], "513100")
        self.assertIsNone(result["read_at"])

    def test_notification_api_contract_is_registered(self):
        paths = app.openapi()["paths"]
        self.assertIn("/api/v1/notifications", paths)
        self.assertIn("/api/v1/notifications/read-all", paths)
        self.assertIn("/api/v1/notifications/{notification_id}", paths)
        self.assertIn("/api/v1/notifications/{notification_id}/read", paths)

    def test_chart_sampling_keeps_both_ends(self):
        points = [{"date": str(index), "value": float(index)} for index in range(300)]
        sampled = _sample(points, maximum=120)
        self.assertEqual(len(sampled), 120)
        self.assertEqual(sampled[0], points[0])
        self.assertEqual(sampled[-1], points[-1])

    def test_premium_status_is_user_facing(self):
        self.assertEqual(_premium_status(3.8, 1.2), "偏高")
        self.assertEqual(_premium_status(-1.5, 0.2), "偏低")
        self.assertEqual(_premium_status(1.5, 1.2), "正常")

    def test_scan_no_longer_directly_sends_telegram(self):
        source = (Path(__file__).resolve().parents[1] / "monitor/scan.py").read_text()
        push_source = source[source.index("def _push"):source.index(
            "def _format_companion_message")]
        self.assertNotIn("send_notification(", push_source)
        self.assertIn("create_message(", push_source)


if __name__ == "__main__":
    unittest.main()
