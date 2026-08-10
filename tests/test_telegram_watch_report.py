from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from monitor.database.models import TradeLog
from monitor.scan import _push
from monitor.telegram_watch_report import build_watch_report, format_watch_report


def _trade(date: str, amount: float, execution_type: str) -> TradeLog:
    return TradeLog(
        id=1, date=date, code="513050", action="buy", shares=1000,
        price=amount / 1000, gross_amount=amount, fee=0,
        net_amount=amount, execution_type=execution_type,
    )


def _item(qdii: bool = False) -> dict:
    return {
        "code": "513050",
        "name": "中概互联网ETF",
        "qdii": qdii,
        "snapshot": {"price": 0.8, "change_pct": -1.2, "iopv": 0.79},
        "premium": {"premium_pct": 1.27} if qdii else None,
        "report_row": {"date": "2026-07-24"},
        "range_metrics": [{
            "range_type": "52w", "high": 1.0, "high_date": "2026-07-01",
            "low": 0.7, "pct_from_high": -20.0,
        }],
        "opportunity": {
            "level": 2,
            "action": "二级机会：深度回撤且明显低配，可分批增加投入",
            "reasons": ["距52周高点 -20.0%", "当前持仓低于最终目标"],
            "risks": [],
        },
    }


class TelegramWatchReportTests(unittest.TestCase):
    @patch("monitor.telegram_watch_report.db.get_premium_history", return_value=[])
    @patch("monitor.telegram_watch_report.db.get_trades", return_value=[])
    def test_no_enhanced_trade_is_reported_as_empty(self, _trades, _premium):
        report = build_watch_report(
            _item(), dca_plan={"normal": 2000, "amount": 6000},
            available_cash=10000,
        )
        self.assertEqual(report["recent_add_count"], 0)
        self.assertEqual(report["recommended_extra_amount"], 4000)
        self.assertIn("暂无规则增强记录", format_watch_report(report, "上午播报"))

    @patch("monitor.telegram_watch_report.db.get_premium_history", return_value=[])
    @patch("monitor.telegram_watch_report.db.get_trades")
    def test_only_enhanced_dca_counts_and_prevents_repeating_same_amount(
        self, trades, _premium,
    ):
        trades.return_value = [
            _trade("2026-07-20", 4000, "enhanced_dca"),
            _trade("2026-07-21", 5000, "manual_buy"),
            _trade("2026-07-22", 2000, "scheduled_dca"),
        ]
        report = build_watch_report(
            _item(), dca_plan={"normal": 2000, "amount": 6000},
            available_cash=10000,
        )
        self.assertEqual(report["recent_add_count"], 1)
        self.assertEqual(report["recent_add_amount"], 4000)
        self.assertEqual(report["recommended_extra_amount"], 0)
        self.assertIn("本档增强已经执行", report["suggestion"])

    @patch("monitor.telegram_watch_report.db.get_premium_history", return_value=[])
    @patch("monitor.telegram_watch_report.db.get_trades", return_value=[])
    def test_enhancement_never_exceeds_available_cash(self, _trades, _premium):
        report = build_watch_report(
            _item(), dca_plan={"normal": 2000, "amount": 8000},
            available_cash=1500,
        )
        self.assertEqual(report["recommended_extra_amount"], 1500)

    @patch("monitor.telegram_watch_report.db.get_premium_history", return_value=[{
        "premium_pct": 1.27, "percentile_180": 63.0,
    }])
    @patch("monitor.telegram_watch_report.db.get_trades", return_value=[])
    def test_qdii_premium_and_percentile_are_included(self, _trades, _premium):
        report = build_watch_report(_item(qdii=True))
        message = format_watch_report(report, "下午播报")
        self.assertIn("QDII溢价：1.27%", message)
        self.assertIn("历史位置：63%分位", message)

    @patch("monitor.telegram_watch_report.format_watch_report",
           side_effect=lambda report, session: report["symbol"])
    @patch("monitor.telegram_watch_report.build_watch_report",
           side_effect=lambda item, **kwargs: {
               "symbol": item["code"], "name": item["code"],
               "status": "正常定投", "drawdown": -5.0,
               "suggestion": "保持观察"})
    @patch("monitor.notification.message_service.deliver_pending_telegram")
    @patch("monitor.notification.message_service.create_message")
    @patch("monitor.notification.message_service.render_template", return_value={
        "template_code": "market_watch_report", "template_version": 1,
        "title": "标题", "summary": "摘要", "content": "正文"})
    @patch("monitor.instrument_service.instrument_id_for_code", return_value=8)
    @patch("monitor.notification.service.current_delivery_slot", return_value="am")
    def test_all_watch_items_are_sent_one_message_each(
        self, _slot, _instrument, _render, create, deliver, _build, _format,
    ):
        from monitor.user_scope import bind_user_id, reset_user_id
        token = bind_user_id(7)
        try:
            with patch("monitor.scan.db.get_investment_plans", return_value=[]):
                _push({
                    "as_of": "2026-08-10", "items": [
                        {"code": "510300"}, {"code": "513050"},
                        {"code": "513650"}],
                    "dca_plan": [], "cash_plan": {"available_cash": 10000},
                })
        finally:
            reset_user_id(token)
        self.assertEqual(create.call_count, 3)
        deliver.assert_called_once()


@unittest.skipUnless(
    os.getenv("RUN_TELEGRAM_WATCH_REPORT_TEST") == "1",
    "仅在显式开启时执行真实行情扫描并发送 Telegram 标的广播",
)
class TelegramWatchReportIntegrationTest(unittest.TestCase):
    def test_run_scan_and_send_watch_reports(self):
        """真实执行一次完整扫描、落库，并发送上午/下午时段的标的广播。

        手动执行：
            RUN_TELEGRAM_WATCH_REPORT_TEST=1 \
            .venv/bin/python -m unittest \
            tests.test_telegram_watch_report.TelegramWatchReportIntegrationTest -v
        """
        from monitor import config
        from monitor.notification import service
        from monitor.notification import telegram
        from monitor.scan import run_scan

        token = config.TELEGRAM_BOT_TOKEN_CONFIG.strip()
        chat_id = config.TELEGRAM_CHAT_ID_CONFIG.strip()
        self.assertTrue(
            token and chat_id,
            "请先在 monitor/config.py 配置 Telegram Bot Token 和 Chat ID",
        )

        send_results: list[bool] = []
        original_send = telegram.send

        def send_real(message: str) -> bool:
            result = original_send(message)
            send_results.append(result)
            return result

        # 集成测试明确使用 config.py 的配置，避免数据库配置或当前 shell
        # 环境变量让测试消息误发到其他会话。
        with patch.object(config, "TELEGRAM_BOT_TOKEN", token), \
                patch.object(config, "telegram_chat_id", return_value=chat_id), \
                patch.object(config, "telegram_configured", return_value=True), \
                patch.object(service.config, "TELEGRAM_BOT_TOKEN", token), \
                patch.object(service.config, "telegram_chat_id", return_value=chat_id), \
                patch.object(service.config, "telegram_configured", return_value=True), \
                patch.object(config, "TELEGRAM_MESSAGE_INTERVAL_SECONDS", 1.0), \
                patch("monitor.database.get_last_send_time", return_value=None), \
                patch("monitor.notification.service.telegram.send",
                      side_effect=send_real) as sender:
            result = run_scan(record=True, notify=True)

        self.assertGreater(
            len(result.get("items") or []), 0,
            "关注列表为空，未生成任何标的广播",
        )
        self.assertEqual(
            len(result["items"]),
            len({str(item["code"]) for item in result["items"]}),
        )
        self.assertEqual(sender.call_count, len(result["items"]))
        self.assertTrue(all(send_results), "至少一条 Telegram 标的广播发送失败")


if __name__ == "__main__":
    unittest.main()
