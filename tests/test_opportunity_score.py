import unittest

from monitor.strategy.opportunity_score import evaluate_opportunity
from monitor.daily_report import _range_row


def ranges(d60=-8, d120=-12, d250=-16, d52=-17):
    return {"60d": {"pct_from_high": d60}, "120d": {"pct_from_high": d120},
            "250d": {"pct_from_high": d250}, "52w": {"pct_from_high": d52}}


class OpportunityScoreTests(unittest.TestCase):
    def test_range_distance_uses_current_realtime_price(self):
        row = _range_row("2026-07-23", "TEST", "60d", {
            "high": 100, "high_date": "2026-07-01", "low": 70,
            "low_date": "2026-06-01", "current": 90,
            "pct_from_high": -10, "pct_above_low": 28.57, "position_pct": 66.67,
        }, current_price=80)
        self.assertEqual(row["current"], 80)
        self.assertEqual(row["pct_from_high"], -20.0)

    def test_multi_period_low_position_and_cash_create_opportunity(self):
        result = evaluate_opportunity(
            ranges(), "far_below_target_amount", "abundant",
            {"final_status": "normal", "current_rate": 2.1,
             "percentile": 42, "lookback_days": 180})
        self.assertEqual(result["market_state"], "medium_adjustment")
        self.assertGreaterEqual(result["level"], 2)
        self.assertIn("增加投入", result["action"])
        self.assertEqual(result["distances"]["60d"], -8.0)

    def test_historical_high_premium_blocks_extra_purchase(self):
        result = evaluate_opportunity(
            ranges(-18, -22, -28, -31), "far_below_target_amount", "abundant",
            {"final_status": "historical_high", "current_rate": 8.8,
             "percentile": 93, "lookback_days": 365})
        self.assertEqual(result["market_state"], "extreme_opportunity")
        self.assertIn("暂停场内增强", result["action"])
        self.assertTrue(result["risks"])

    def test_over_target_never_recommends_enhancement(self):
        result = evaluate_opportunity(
            ranges(-18, -22, -28, -31), "above_target_amount", "abundant")
        self.assertIn("配置已经偏高", result["action"])


if __name__ == "__main__":
    unittest.main()
