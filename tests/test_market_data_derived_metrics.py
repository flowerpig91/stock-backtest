from __future__ import annotations

import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from monitor.market_data.derived_metrics import calculate_range_metrics
from monitor.market_data.domain import Adjustment, DailyBar, InstrumentRef
from monitor.market_data.query_service import MarketDataQueryService


class MarketDataDerivedMetricTests(unittest.TestCase):
    @patch("monitor.market_data.derived_metrics.repository.get_daily_bars")
    def test_daily_facts_generate_watchlist_range_fields(self, get_bars):
        start = date(2025, 1, 1)
        get_bars.return_value = [DailyBar(
            instrument_id=1, trade_date=start + timedelta(days=index),
            adjustment=Adjustment.FORWARD,
            open=100 + index, high=101 + index, low=99 + index,
            close=100 + index, volume=1000, provider="test",
            provider_symbol="159516",
        ) for index in range(300)]
        rows = calculate_range_metrics(
            InstrumentRef(1, "CN", "SZ", "159516"), as_of="2026-01-01")
        by_type = {row["range_type"]: row for row in rows}
        self.assertIn("52w", by_type)
        self.assertIn("60d", by_type)
        self.assertIsNotNone(by_type["52w"]["position_pct"])
        self.assertIsNotNone(by_type["52w"]["pct_from_high"])

    @patch("monitor.market_data.query_service.MarketDataQueryService.get_daily_close_on_or_before")
    @patch("monitor.market_data.query_service.db.get_price_on_or_before", return_value=None)
    def test_price_falls_back_to_canonical_daily_fact(self, _legacy, daily):
        daily.return_value = {"trade_date": "2026-08-07", "close": 1.234}
        cache = SimpleNamespace(get_json=lambda _key: None)
        price = MarketDataQueryService(cache_factory=lambda: cache).get_price_on_or_before(
            "159516", "2026-08-07")
        self.assertEqual(price, 1.234)


if __name__ == "__main__":
    unittest.main()
