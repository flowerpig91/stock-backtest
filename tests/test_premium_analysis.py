from __future__ import annotations

import unittest

from monitor.strategy.portfolio_advice import DEFAULT_CONFIG, generate_advice
from monitor.strategy.premium_analysis import PremiumAnalysisConfig, analyze_premium


C = PremiumAnalysisConfig(min_sample_count=60, absolute_warning=3,
                          absolute_high=5, absolute_extreme=10)
HISTORY = [float(i) / 10 for i in range(100)]


def analysis(rate, history=HISTORY):
    r = analyze_premium(rate, history, C)
    r["lookback_days"] = 180
    return r


def advice_with(premium_analysis, **extra):
    data = {"code": "QDII", "name": "QDII ETF", "market_zone": "opportunity",
            "market_data_available": True, "target_position_min": .1,
            "target_position_max": .2, "current_market_value": 5_000,
            "total_asset": 100_000, "equity_market_value": 100_000,
            "base_dca_amount": 1_000,
            "available_cash": 50_000, "cash_status": "sufficient",
            "is_qdii": True, "premium_rate": premium_analysis["current_rate"],
            "premium_analysis": premium_analysis, "is_execution_day": True}
    data.update(extra)
    return generate_advice(data, DEFAULT_CONFIG)


class PremiumAnalysisTests(unittest.TestCase):
    def test_10th_percentile_is_historical_low(self):
        r = analysis(.9)
        self.assertEqual(r["percentile"], 10)
        self.assertEqual(r["relative_status"], "historical_low")
        self.assertEqual(r["final_status"], "normal")

    def test_below_50th_percentile_is_normal(self):
        self.assertEqual(analysis(4.8)["relative_status"], "normal")

    def test_80th_percentile_is_historical_high(self):
        self.assertEqual(analysis(7.9)["relative_status"], "historical_high")

    def test_92nd_percentile_is_extreme(self):
        self.assertEqual(analysis(9.1)["relative_status"], "extreme")

    def test_high_absolute_premium_stays_high_risk(self):
        self.assertEqual(analysis(9.7)["final_status"], "historical_high")

    def test_normal_percentile_but_absolute_high(self):
        values = [6 + (i % 10) / 10 for i in range(100)]
        r = analyze_premium(6.5, values, C)
        self.assertEqual(r["relative_status"], "elevated")
        self.assertEqual(r["final_status"], "historical_high")

    def test_above_p90_does_not_override_normal_absolute_level(self):
        values = [i / 100 for i in range(100)]
        r = analyze_premium(.92, values, C)
        self.assertEqual(r["relative_status"], "extreme")
        self.assertEqual(r["final_status"], "normal")
        self.assertIn("绝对溢价仍在", r["explanation"])

    def test_insufficient_history_falls_back_absolute(self):
        r = analyze_premium(6, [1, 2, 3], C)
        self.assertEqual(r["relative_status"], "insufficient_data")
        self.assertEqual(r["threshold_source"], "fallback_absolute")
        self.assertEqual(r["final_status"], "historical_high")

    def test_discount(self):
        self.assertEqual(analyze_premium(-1, HISTORY, C)["final_status"], "discount")

    def test_missing_and_outlier_are_invalid(self):
        self.assertEqual(analyze_premium(None, HISTORY, C)["data_status"], "invalid")
        self.assertEqual(analyze_premium(31, HISTORY, C)["final_status"], "premium_data_invalid")

    def test_different_windows_produce_different_percentiles(self):
        p90 = analyze_premium(2, [1] * 89 + [3], C)["percentile"]
        p180 = analyze_premium(2, [1] * 90 + [3] * 90, C)["percentile"]
        self.assertNotEqual(p90, p180)

    def test_each_etf_uses_its_own_distribution(self):
        low_center = analyze_premium(4, [1] * 99 + [5], C)
        high_center = analyze_premium(4, [5] * 100, C)
        self.assertNotEqual(low_center["percentile"], high_center["percentile"])

    def test_historical_high_but_low_absolute_premium_does_not_block(self):
        relative_only = analyze_premium(.79, [i / 100 for i in range(100)], C)
        relative_only["lookback_days"] = 180
        r = advice_with(relative_only)
        self.assertEqual(r["action"], "increase_dca")
        self.assertGreater(r["suggested_amount"], 1_000)
        self.assertIn("QDII_PREMIUM_NORMAL", r["reason_codes"])

    def test_high_premium_overrides_far_below_position(self):
        r = advice_with(analysis(9.7), current_market_value=0)
        self.assertEqual(r["action"], "pause_extra_purchase")
        self.assertEqual(r["suggested_amount"], 1_000)

    def test_extreme_premium_overrides_non_execution_day(self):
        r = advice_with(analysis(10.1), is_execution_day=False)
        self.assertEqual(r["action"], "wait_for_premium")

    def test_low_premium_does_not_override_position_upper_limit(self):
        r = advice_with(analysis(.9), current_market_value=25_000)
        self.assertEqual(r["action"], "rebalance_needed")

    def test_extreme_explanation_mentions_otc_alternative(self):
        r = advice_with(analysis(10.1))
        self.assertIn("场外基金", r["explanation"])

    def test_absolute_weight_dominates_high_percentile(self):
        custom = PremiumAnalysisConfig(min_sample_count=60, absolute_warning=2,
                                       absolute_high=5, absolute_extreme=8)
        history = [-2 + i * .025 for i in range(100)]
        r = analyze_premium(.29, history, custom)
        self.assertGreater(r["percentile"], 90)
        self.assertEqual(r["absolute_status"], "normal")
        self.assertEqual(r["final_status"], "normal")
        self.assertLess(r["premium_score"], 35)

    def test_results_are_deterministic(self):
        self.assertEqual(analysis(4.9), analysis(4.9))


if __name__ == "__main__":
    unittest.main()
