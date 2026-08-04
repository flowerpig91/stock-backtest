"""Telegram 通知测试。

默认测试全部使用 mock，不访问网络、不向真实聊天发送消息。
如需端到端验证，在已配置 Bot Token/Chat ID 后显式执行：
    RUN_TELEGRAM_INTEGRATION_TEST=1 python -m unittest \
        tests.test_telegram_notification.TelegramIntegrationTest -v
"""
from __future__ import annotations

import os
import unittest
from unittest.mock import Mock, patch

from monitor.notification import service, telegram


class TelegramNotificationTests(unittest.TestCase):
    @patch("requests.post")
    @patch("monitor.notification.telegram.config.telegram_chat_id", return_value="987654")
    @patch("monitor.notification.telegram.config.telegram_configured", return_value=True)
    def test_send_builds_correct_bot_api_request(self, _configured, _chat_id, post):
        response = Mock(status_code=200)
        response.json.return_value = {"ok": True}
        post.return_value = response

        with patch.object(telegram.config, "TELEGRAM_BOT_TOKEN", "123456:TEST_TOKEN"):
            result = telegram.send("ETF Keep 测试消息", parse_mode="HTML")

        self.assertTrue(result)
        post.assert_called_once_with(
            "https://api.telegram.org/bot123456:TEST_TOKEN/sendMessage",
            json={"chat_id": "987654", "text": "ETF Keep 测试消息",
                  "disable_web_page_preview": True, "parse_mode": "HTML"},
            timeout=15,
        )

    @patch("requests.post")
    @patch("monitor.notification.telegram.config.telegram_configured", return_value=False)
    def test_unconfigured_telegram_does_not_call_network(self, _configured, post):
        self.assertFalse(telegram.send("不会发送"))
        post.assert_not_called()

    @patch("requests.post")
    @patch("monitor.notification.telegram.config.telegram_configured", return_value=True)
    def test_bot_api_error_returns_false_without_crashing(self, _configured, post):
        response = Mock(status_code=401, text="Unauthorized")
        response.json.return_value = {"ok": False}
        post.return_value = response
        with patch.object(telegram.config, "TELEGRAM_BOT_TOKEN", "invalid"), \
                patch("monitor.notification.telegram.config.telegram_chat_id",
                      return_value="987654"):
            self.assertFalse(telegram.send("测试错误处理"))

    @patch("monitor.notification.service.telegram.send", return_value=True)
    @patch("monitor.notification.service.config.telegram_configured", return_value=True)
    def test_service_hides_internal_warning_prefix(self, _configured, send):
        self.assertTrue(service.send_notification("综合信号测试", level="WARNING"))
        send.assert_called_once_with("综合信号测试")

    @patch("monitor.notification.service.telegram.send")
    def test_info_level_is_filtered_before_sending(self, send):
        self.assertFalse(service.send_notification("普通信息", level="INFO"))
        send.assert_not_called()

    @patch("monitor.database.get_last_send_time",
           return_value="2026-07-23 14:30:00")
    @patch("monitor.notification.service.current_delivery_slot", return_value="am")
    @patch("monitor.notification.service.datetime")
    def test_yesterday_afternoon_does_not_hide_today_morning_signal(
        self, clock, _slot, _last_send,
    ):
        clock.now.return_value.strftime.return_value = "2026-07-24"
        clock.strptime.side_effect = __import__("datetime").datetime.strptime
        signals = [{"code": "510300", "type": "asset"}]

        self.assertEqual(service.filter_notifiable(signals), signals)

    @patch("monitor.database.get_last_send_time",
           return_value="2026-07-24 10:00:00")
    @patch("monitor.notification.service.current_delivery_slot", return_value="am")
    @patch("monitor.notification.service.datetime")
    def test_same_day_second_scan_is_suppressed(
        self, clock, _slot, _last_send,
    ):
        clock.now.return_value.strftime.return_value = "2026-07-24"
        clock.strptime.side_effect = __import__("datetime").datetime.strptime
        signals = [{"code": "510300", "type": "asset"}]

        self.assertEqual(service.filter_notifiable(signals), [])

    @patch("monitor.database.get_last_send_time", return_value=None)
    @patch("monitor.notification.service.current_delivery_slot", return_value="pm")
    @patch("monitor.notification.service.datetime")
    def test_afternoon_uses_independent_delivery_key(
        self, clock, _slot, last_send,
    ):
        clock.now.return_value.strftime.return_value = "2026-07-24"
        signals = [{"code": "510300", "type": "asset"}]

        self.assertEqual(service.filter_notifiable(signals), signals)
        last_send.assert_called_once_with("510300", "asset@pm")


@unittest.skipUnless(os.getenv("RUN_TELEGRAM_INTEGRATION_TEST") == "1",
                     "仅在显式开启时向真实 Telegram 发送测试消息")
class TelegramIntegrationTest(unittest.TestCase):
    def test_send_real_message_from_config(self):
        from monitor import config

        # 真实测试明确使用 monitor/config.py 中的两个 *_CONFIG 值，不读取数据库，
        # 也不要求用户再次填写密钥环境变量。
        token = config.TELEGRAM_BOT_TOKEN_CONFIG.strip()
        chat_id = config.TELEGRAM_CHAT_ID_CONFIG.strip()
        self.assertTrue(token and chat_id,
                        "请先在 monitor/config.py 配置 Bot Token 和 Chat ID")
        with patch.object(config, "TELEGRAM_BOT_TOKEN", token), \
                patch.object(config, "telegram_chat_id", return_value=chat_id):
            self.assertTrue(service.send_notification(
                "ETF Keep Telegram 端到端测试成功。", level="WARNING"))


if __name__ == "__main__":
    unittest.main()
