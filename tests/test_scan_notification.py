import unittest
from unittest.mock import patch

from monitor.scan import _asset_signal, _format_companion_message


class ScanNotificationTest(unittest.TestCase):
    def test_asset_risk_without_opportunity_is_still_pushable(self):
        item = {"code": "513650", "name": "标普500ETF"}
        result = {
            "level": 0,
            "level_key": "opportunity_0",
            "score": 30,
            "market_state_label": "正常波动",
            "reasons": ["当前持仓明显低于最终目标"],
            "risks": ["QDII溢价 3.44%，相对偏高"],
            "action": "暂停场内增强，仅保留基础定投或等待",
        }

        signal = _asset_signal(item, result, record=False)

        self.assertEqual(signal["notify_level"], "WARNING")
        self.assertIn("暂停场内增强", signal["reason"])

    def test_asset_without_risk_or_opportunity_remains_info(self):
        item = {"code": "510300", "name": "沪深300ETF"}
        result = {
            "level": 0,
            "level_key": "opportunity_0",
            "score": 0,
            "market_state_label": "正常波动",
            "reasons": [],
            "risks": [],
            "action": "保持计划",
        }

        signal = _asset_signal(item, result, record=False)

        self.assertEqual(signal["notify_level"], "INFO")

    @patch("monitor.database.get_premium_history", return_value=[{
        "date": "2026-07-23", "unit_nav": 1.9744,
    }])
    def test_companion_message_puts_action_before_detailed_metrics(self, _history):
        opportunity = {
            "level": 2,
            "level_key": "opportunity_2",
            "score": 62,
            "market_state": "medium_adjustment",
            "market_state_label": "中期调整",
            "distances": {"60d": -17.3, "120d": -17.3,
                          "250d": -17.3, "52w": -17.3},
            "position_status": "far_below_target_amount",
            "cash_status": "abundant",
            "reasons": ["距60日高点 -17.3%", "当前持仓明显低于最终目标"],
            "risks": ["QDII溢价 8.54%，处于近180日 79% 分位"],
            "action": "价格存在机会，但溢价风险较高；暂停场内增强，仅保留基础定投或等待",
        }
        signal = {
            "type": "asset", "code": "513100", "name": "纳指100ETF",
            "reason": "完整指标",
            "opportunity": opportunity,
            "snapshot": {
                "price": 2.133, "iopv": 1.9642, "change_pct": 0.56,
            },
            "range_metrics": [
                {"range_type": key, "high": 2.577, "pct_from_high": -17.3}
                for key in ("60d", "120d", "250d", "52w")
            ],
        }
        message = _format_companion_message({
            "as_of": "2026-07-23",
            "cash": {"level": "green"},
            "dca_plan": [{"code": "513100"}],
        }, [signal])

        self.assertTrue(message.startswith("🛡️ ETF Keep 投资陪伴\n2026-07-23"))
        self.assertNotIn("[CRITICAL]", message)
        self.assertIn("🟡 二级关注", message)
        self.assertIn("建议：保持基础定投，暂停增强", message)
        self.assertIn("📊 当前状态", message)
        self.assertIn("重点关注：纳指100ETF溢价风险", message)
        self.assertIn("最新价 2.133｜涨跌 +0.56%｜溢价 8.54%", message)
        self.assertIn("单位净值：1.9744（2026-07-23）", message)
        self.assertIn("距60日高点 -17.3%｜高点价格 2.577", message)
        self.assertLess(message.index("建议："), message.index("距52周高点约"))
        self.assertLess(message.index("💡 为什么"), message.index("🔎 详细依据"))


if __name__ == "__main__":
    unittest.main()
