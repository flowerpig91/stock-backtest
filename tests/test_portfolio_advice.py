from __future__ import annotations

import unittest

from monitor.strategy.portfolio_advice import DEFAULT_CONFIG, generate_advice


def facts(**overrides):
    data = {
        "code": "TEST", "name": "测试ETF", "market_zone": "opportunity",
        "market_data_available": True, "target_position_min": 0.10,
        "target_position_max": 0.15, "current_market_value": 5_000,
        "total_asset": 100_000, "equity_market_value": 100_000,
        "base_dca_amount": 1_000,
        "available_cash": 50_000, "cash_status": "sufficient",
        "is_qdii": False, "premium_rate": None, "is_execution_day": True,
    }
    data.update(overrides)
    return data


class PortfolioAdviceTests(unittest.TestCase):
    def test_low_market_far_below_target_cash_sufficient(self):
        r = generate_advice(facts(market_zone="extreme", current_market_value=4_000))
        self.assertEqual(r["position_status"], "far_below_target")
        self.assertEqual(r["action"], "increase_dca")
        self.assertGreater(r["final_multiplier"], 1)

    def test_low_market_within_target(self):
        r = generate_advice(facts(current_market_value=12_000))
        self.assertEqual(r["position_status"], "within_target")
        self.assertGreaterEqual(r["final_multiplier"], 1)
        self.assertLess(r["final_multiplier"], DEFAULT_CONFIG.market_multipliers["opportunity"])

    def test_low_market_near_upper_limit_caps_at_base(self):
        r = generate_advice(facts(market_zone="extreme", current_market_value=14_000))
        self.assertEqual(r["position_status"], "near_upper_limit")
        self.assertEqual(r["final_multiplier"], 1)
        self.assertEqual(r["action"], "keep_base_dca")

    def test_low_market_above_target_stops_purchase(self):
        r = generate_advice(facts(market_zone="extreme", current_market_value=17_000))
        self.assertEqual(r["action"], "rebalance_needed")
        self.assertEqual(r["suggested_amount"], 0)
        self.assertIn("POSITION_ABOVE_TARGET", r["reason_codes"])

    def test_normal_market_below_target(self):
        r = generate_advice(facts(market_zone="normal", current_market_value=8_000))
        self.assertEqual(r["position_status"], "below_target")
        self.assertEqual(r["final_multiplier"], 1)

    def test_high_market_below_target_keeps_base(self):
        r = generate_advice(facts(market_zone="high", current_market_value=8_000))
        self.assertEqual(r["action"], "keep_base_dca")
        self.assertEqual(r["suggested_amount"], 1_000)

    def test_qdii_below_target_high_premium(self):
        r = generate_advice(facts(is_qdii=True, premium_rate=7.5,
                                  target_position_min=0.20, target_position_max=0.25,
                                  current_market_value=12_000))
        self.assertEqual(r["action"], "wait_for_premium")
        self.assertEqual(r["final_multiplier"], 0)
        self.assertIn("QDII_PREMIUM_HIGH", r["reason_codes"])

    def test_qdii_below_target_acceptable_premium(self):
        r = generate_advice(facts(is_qdii=True, premium_rate=1.0))
        self.assertEqual(r["premium_status"], "acceptable")
        self.assertEqual(r["action"], "increase_dca")

    def test_below_target_cash_tight_caps_at_base(self):
        r = generate_advice(facts(market_zone="extreme", cash_status="tight"))
        self.assertEqual(r["final_multiplier"], 1)
        self.assertIn("CASH_TIGHT", r["reason_codes"])

    def test_target_not_configured_preserves_market_rule(self):
        r = generate_advice(facts(target_position_min=None, target_position_max=None))
        self.assertEqual(r["position_status"], "not_configured")
        self.assertEqual(r["final_multiplier"], DEFAULT_CONFIG.market_multipliers["opportunity"])

    def test_zero_current_holding_is_far_below(self):
        r = generate_advice(facts(current_market_value=0))
        self.assertEqual(r["position_status"], "far_below_target")
        self.assertGreater(r["suggested_amount"], 1_000)

    def test_zero_total_asset_has_no_action(self):
        r = generate_advice(facts(total_asset=0, current_market_value=0, available_cash=0))
        self.assertEqual(r["action"], "no_action")
        self.assertIn("DATA_INSUFFICIENT", r["reason_codes"])

    def test_missing_market_data_has_no_action(self):
        r = generate_advice(facts(market_zone="unknown", market_data_available=False))
        self.assertEqual(r["action"], "no_action")
        self.assertIn("MARKET_DATA_MISSING", r["reason_codes"])

    def test_non_execution_day_does_not_trade_extreme_drawdown(self):
        r = generate_advice(facts(market_zone="extreme", is_execution_day=False))
        self.assertEqual(r["action"], "no_action")
        self.assertEqual(r["suggested_amount"], 0)
        self.assertIn("NOT_EXECUTION_DAY", r["reason_codes"])
        self.assertGreater(r["calculated_multiplier_before_schedule"], 1)

    def test_suggested_amount_capped_by_available_cash(self):
        r = generate_advice(facts(market_zone="extreme", available_cash=500))
        self.assertEqual(r["suggested_amount"], 500)
        self.assertEqual(r["action"], "reduce_dca")
        self.assertIn("AMOUNT_CAPPED_BY_CASH", r["reason_codes"])


if __name__ == "__main__":
    unittest.main()
