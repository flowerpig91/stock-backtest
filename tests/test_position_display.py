import unittest

import pandas as pd

from monitor.strategy.action import classify_drawdown_status, classify_position_zone
from src.range52w import compute_52w_range


class PositionDisplayTests(unittest.TestCase):
    def test_star_market_range_position_and_drawdown_coexist(self):
        index = pd.to_datetime(["2025-09-01", "2026-01-05", "2026-08-04"])
        frame = pd.DataFrame(
            {
                "Open": [2.0, 1.2, 1.7],
                "High": [2.390, 1.3, 1.706],
                "Low": [1.8, 1.095, 1.65],
                "Close": [2.2, 1.2, 1.706],
                "Volume": [100, 100, 100],
            },
            index=index,
        )

        result = compute_52w_range(frame, ticker="588000", as_of="2026-08-04")
        self.assertAlmostEqual(result["position_pct"], 47.2, places=1)
        self.assertAlmostEqual(result["pct_from_high"], -28.62, places=2)
        self.assertEqual(classify_position_zone(result["position_pct"]), "normal")
        self.assertEqual(
            classify_drawdown_status(result["pct_from_high"]),
            {"key": "low_opportunity", "label": "低位机会", "stars": "⭐⭐"},
        )

    def test_drawdown_display_boundaries(self):
        cases = [
            (-9.99, "normal_volatility"),
            (-10.0, "medium_adjustment"),
            (-20.0, "low_opportunity"),
            (-30.0, "deep_drawdown"),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(classify_drawdown_status(value)["key"], expected)


if __name__ == "__main__":
    unittest.main()
