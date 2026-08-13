from __future__ import annotations

import unittest
from unittest.mock import patch

from monitor.strategy.allocation import evaluate_allocation
from monitor.strategy.portfolio_advice import generate_advice
from web.routers.allocation import _by_category, _cash_deviation
from monitor.services.allocation_service import get_allocation


class CashAllocationTests(unittest.TestCase):
    CONFIG = {"cash_target_weight": 20, "over_band": 5,
              "completion_far_below": .5, "completion_below": .9,
              "completion_reached": 1.0, "completion_above": 1.1}
    @staticmethod
    def asset(cash, positions):
        stock = sum(p[1] for p in positions)
        return {
            "cash": cash, "stock_value": stock, "total_asset": cash + stock,
            "positions": [{"code": code, "market_value": value} for code, value in positions],
        }

    @staticmethod
    def targets(*rows):
        return [{"code": code, "target_weight": target} for code, target in rows]

    def test_cash_target_is_in_category_distribution(self):
        asset = {"total_asset": 100_000, "cash": 20_000, "positions": []}
        rows = _by_category(asset, [], [], cash_target=0.3)
        cash = next(row for row in rows if row["category"] == "现金")
        self.assertEqual(cash["target"], 30.0)
        self.assertEqual(cash["actual"], 20.0)

    def test_cash_below_target_requests_recovery(self):
        result = _cash_deviation(0.3, 0.2)
        self.assertEqual(result["state"], "under")
        self.assertEqual(result["diff"], -10.0)
        self.assertIn("恢复现金仓位", result["action"])

    def test_cash_near_target_is_balanced(self):
        self.assertEqual(_cash_deviation(0.3, 0.305)["state"], "balanced")

    def test_cash_80_percent_keeps_structure_balanced_but_target_incomplete(self):
        rows = evaluate_allocation(
            self.asset(80_000, [("A", 10_000), ("B", 10_000)]),
            self.targets(("A", .5), ("B", .5)), {}, set(),
        )
        self.assertEqual(rows[0]["current_total_ratio"], .1)
        self.assertEqual(rows[0]["current_equity_ratio"], .5)
        self.assertEqual(rows[0]["structure_status"], "structure_balanced")
        self.assertEqual(rows[0]["target_progress_status"], "far_below_target_amount")

    def test_severe_equity_misallocation_is_detected(self):
        rows = evaluate_allocation(
            self.asset(80_000, [("A", 18_000), ("B", 2_000)]),
            self.targets(("A", .5), ("B", .5)), {}, set(),
        )
        self.assertEqual(rows[0]["current_equity_ratio"], .9)
        self.assertEqual(rows[0]["structure_status"], "structure_overweight")
        self.assertNotEqual(rows[0]["target_progress_status"], "above_target_amount")
        self.assertEqual(rows[1]["structure_status"], "structure_underweight")

    def test_equity_allocation_is_same_when_cash_is_zero_or_fully_invested(self):
        targets = self.targets(("A", .25), ("B", .75))
        with_cash = evaluate_allocation(
            self.asset(80_000, [("A", 5_000), ("B", 15_000)]), targets, {}, set())
        no_cash = evaluate_allocation(
            self.asset(0, [("A", 25_000), ("B", 75_000)]), targets, {}, set())
        self.assertEqual([r["current_equity_ratio"] for r in with_cash], [.25, .75])
        self.assertEqual([r["current_equity_ratio"] for r in no_cash], [.25, .75])

    def test_single_etf_has_100_percent_equity_ratio(self):
        row = evaluate_allocation(
            self.asset(90_000, [("A", 10_000)]), self.targets(("A", 1.0)), {}, set())[0]
        self.assertEqual(row["current_total_ratio"], .1)
        self.assertEqual(row["current_equity_ratio"], 1.0)
        self.assertEqual(row["target_equity_ratio"], 1.0)

    def test_new_etf_has_zero_equity_ratio(self):
        rows = evaluate_allocation(
            self.asset(80_000, [("A", 20_000)]),
            self.targets(("A", .8), ("NEW", .2)), {}, set(),
        )
        new = next(r for r in rows if r["code"] == "NEW")
        self.assertEqual(new["current_total_ratio"], 0)
        self.assertEqual(new["current_equity_ratio"], 0)
        self.assertEqual(new["state"], "under")

    def test_changed_target_recalculates_deviation(self):
        asset = self.asset(80_000, [("A", 10_000), ("B", 10_000)])
        before = evaluate_allocation(asset, self.targets(("A", .5)), {}, set())[0]
        after = evaluate_allocation(asset, self.targets(("A", .25)), {}, set())[0]
        self.assertEqual(before["deviation"], 0)
        self.assertEqual(after["deviation"], .25)

    def test_advice_engine_uses_equity_ratio_not_total_ratio(self):
        result = generate_advice({
            "code": "A", "name": "A", "market_zone": "normal",
            "market_data_available": True, "target_position_min": .2,
            "target_position_max": .3, "current_market_value": 10_000,
            "equity_market_value": 20_000, "total_asset": 100_000,
            "base_dca_amount": 1_000, "available_cash": 80_000,
            "cash_status": "abundant", "is_execution_day": True,
        })
        self.assertEqual(result["current_total_ratio"], .1)
        self.assertEqual(result["current_equity_ratio"], .5)
        self.assertEqual(result["position_status"], "above_target")
        self.assertEqual(result["action"], "rebalance_needed")

    def test_api_exposes_explicit_portfolio_and_etf_ratios(self):
        with patch("monitor.services.allocation_service.db.get_positions", return_value=[]), \
                patch("monitor.services.allocation_service.db.all_etf_info", return_value=[]), \
                patch("monitor.services.allocation_service.db.get_daily_reports", return_value=[]), \
                patch("monitor.architecture_service.portfolio_detail", return_value={
                    "allocations": [{"asset_type": "cash", "asset_key": "cash",
                                     "target_weight": .2}],
                }), \
                patch("monitor.services.allocation_service.db.get_strategy_params",
                      return_value={"over_band": 5}), \
                patch("monitor.portfolio.asset_calculator.calculate", return_value={
                    "cash": 80_000, "stock_value": 20_000, "total_asset": 100_000,
                    "positions": [],
                }):
            response = get_allocation(1)
        summary = response["portfolio_summary"]
        self.assertEqual(
            round(summary["cash_ratio"] + summary["equity_ratio"], 6), 1.0)
        self.assertIn("cash_target", summary)
        self.assertIn("equity_target", summary)
        for row in response["deviations"]:
            self.assertIn("current_total_ratio", row)
            self.assertIn("current_equity_ratio", row)
            self.assertIn("target_equity_ratio", row)
            self.assertIn("deviation", row)

    def test_realistic_building_stage_amounts(self):
        rows = evaluate_allocation(
            self.asset(164_006, [("510300", 24_301.5), ("513050", 10_279),
                                 ("513100", 4_899), ("513650", 11_406)]),
            self.targets(("510300", .25), ("513050", .10),
                         ("513100", .25), ("513650", .40)), {}, set(), self.CONFIG)
        hs300 = rows[0]
        self.assertAlmostEqual(hs300["target_total_amount"], 42_978.3, places=1)
        self.assertEqual(hs300["target_total_asset_ratio"], .2)
        self.assertLess(hs300["target_total_asset_deviation"], 0)
        self.assertAlmostEqual(hs300["target_completion_ratio"], .5655, places=3)
        self.assertEqual(hs300["structure_status"], "structure_overweight")
        self.assertEqual(hs300["target_progress_status"], "below_target_amount")
        self.assertNotEqual(hs300["action_code"], "pause_active_purchase")
        self.assertEqual([r["code"] for r in sorted(
            rows, key=lambda r: r["allocation_priority_rank"])],
            ["513100", "513650", "510300", "513050"])
        china = rows[1]
        self.assertEqual(china["target_total_asset_ratio"], .08)
        self.assertLess(china["target_total_asset_deviation"], 0)

    def test_structure_high_and_final_amount_exceeded_really_pauses(self):
        row = evaluate_allocation(
            self.asset(20_000, [("A", 25_000), ("B", 55_000)]),
            self.targets(("A", .25), ("B", .75)), {}, set(), self.CONFIG)[0]
        # A 最终目标金额为 20,000，当前 25,000，完成率 125%。
        self.assertEqual(row["target_progress_status"], "above_target_amount")
        self.assertEqual(row["action_code"], "pause_active_purchase")
        self.assertEqual(row["state"], "over")

    def test_target_amount_changes_with_total_assets(self):
        target = self.targets(("A", .25))
        smaller = evaluate_allocation(
            self.asset(80_000, [("A", 10_000)]), target, {}, set(), self.CONFIG)[0]
        after_deposit = evaluate_allocation(
            self.asset(180_000, [("A", 10_000)]), target, {}, set(), self.CONFIG)[0]
        self.assertEqual(smaller["target_total_amount"], 18_000)
        self.assertEqual(after_deposit["target_total_amount"], 38_000)
        self.assertGreater(after_deposit["target_amount_gap"], smaller["target_amount_gap"])

    def test_zero_equity_target_is_handled(self):
        config = {**self.CONFIG, "cash_target_weight": 100}
        row = evaluate_allocation(
            self.asset(100_000, [("A", 0)]), self.targets(("A", 1)), {}, set(), config)[0]
        self.assertEqual(row["target_total_amount"], 0)
        self.assertIsNone(row["target_completion_ratio"])
        self.assertEqual(row["target_progress_status"], "target_unavailable")

    def test_building_stage_advice_reduces_priority_but_keeps_base(self):
        result = generate_advice({
            "code": "A", "name": "A", "market_zone": "normal",
            "market_data_available": True, "target_position_min": .2,
            "target_position_max": .3, "current_market_value": 24_000,
            "equity_market_value": 50_000, "total_asset": 215_000,
            "target_total_amount": 43_000, "target_amount_gap": 19_000,
            "target_completion_ratio": .558,
            "target_progress_status": "below_target_amount",
            "structure_status": "structure_overweight",
            "base_dca_amount": 1_000, "available_cash": 160_000,
            "cash_status": "abundant", "is_execution_day": True,
        })
        self.assertEqual(result["action"], "reduce_priority")
        self.assertEqual(result["suggested_amount"], 1_000)
        self.assertNotEqual(result["action"], "rebalance_needed")

    def test_qdii_premium_overrides_low_target_completion(self):
        result = generate_advice({
            "code": "QDII", "market_zone": "opportunity",
            "market_data_available": True, "current_market_value": 5_000,
            "equity_market_value": 50_000, "total_asset": 200_000,
            "target_total_amount": 40_000, "target_amount_gap": 35_000,
            "target_completion_ratio": .125,
            "target_progress_status": "far_below_target_amount",
            "structure_status": "structure_underweight", "base_dca_amount": 1_000,
            "available_cash": 150_000, "cash_status": "abundant",
            "is_qdii": True, "premium_rate": 12,
            "premium_analysis": {"final_status": "extreme"},
            "is_execution_day": True,
        })
        self.assertEqual(result["action"], "wait_for_premium")
        self.assertEqual(result["suggested_amount"], 0)

    def test_non_execution_day_still_does_not_trade_building_stage(self):
        result = generate_advice({
            "code": "A", "market_zone": "normal", "market_data_available": True,
            "current_market_value": 5_000, "equity_market_value": 20_000,
            "total_asset": 100_000, "target_total_amount": 40_000,
            "target_amount_gap": 35_000, "target_completion_ratio": .125,
            "target_progress_status": "far_below_target_amount",
            "structure_status": "structure_underweight", "base_dca_amount": 1_000,
            "available_cash": 80_000, "cash_status": "abundant",
            "is_execution_day": False,
        })
        self.assertEqual(result["action"], "no_action")
        self.assertEqual(result["suggested_amount"], 0)


if __name__ == "__main__":
    unittest.main()
