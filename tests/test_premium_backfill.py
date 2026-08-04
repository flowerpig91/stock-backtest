from __future__ import annotations

import unittest
from unittest.mock import patch

import pandas as pd

from monitor.premium_backfill import (
    NAV_SOURCE, SOURCE, _fetch_unit_nav_history,
    backfill_nav_history, backfill_premium_history,
)


class PremiumBackfillTests(unittest.TestCase):
    @patch("monitor.premium_backfill._fetch_unit_nav_history_fallback")
    @patch("akshare.fund_etf_fund_info_em")
    def test_column_length_mismatch_uses_named_field_fallback(self, fetch, fallback):
        fetch.side_effect = ValueError(
            "Length mismatch: Expected axis has 14 elements, new values have 13 elements"
        )
        fallback.return_value = pd.DataFrame({
            "净值日期": ["2026-08-01"], "单位净值": [1.23],
        })
        result = _fetch_unit_nav_history("588000", "20250801", "20260801")
        self.assertEqual(float(result.iloc[0]["单位净值"]), 1.23)
        fallback.assert_called_once_with("588000", "20250801", "20260801")

    @patch("monitor.premium_backfill.db.record_premium")
    @patch("akshare.fund_etf_fund_info_em")
    def test_non_qdii_backfill_records_only_unit_nav(self, nav_fetch, record):
        nav_fetch.return_value = pd.DataFrame({
            "净值日期": ["2026-07-20", "2026-07-21"], "单位净值": [4.7, 4.8],
        })
        result = backfill_nav_history("510300", days=183)
        self.assertEqual(result["written"], 2)
        self.assertEqual(result["source"], NAV_SOURCE)
        record.assert_any_call(
            "2026-07-20", "510300", None, None, None, "nav_only",
            NAV_SOURCE, "ok", unit_nav=4.7)

    @patch("monitor.premium_backfill.db.record_premium")
    @patch("akshare.fund_etf_fund_info_em")
    @patch("akshare.fund_etf_hist_em")
    def test_merges_same_date_and_records_premium(self, price_fetch, nav_fetch, record):
        price_fetch.return_value = pd.DataFrame({
            "日期": ["2026-07-20", "2026-07-21"], "收盘": [1.05, 1.10],
        })
        nav_fetch.return_value = pd.DataFrame({
            "净值日期": ["2026-07-20", "2026-07-22"], "单位净值": [1.00, 1.02],
        })

        result = backfill_premium_history("513100", days=183)

        self.assertEqual(result["written"], 1)
        self.assertEqual(result["source"], SOURCE)
        record.assert_called_once_with(
            "2026-07-20", "513100", 1.05, None, 5.0, "strong", SOURCE, "ok",
            unit_nav=1.0)


if __name__ == "__main__":
    unittest.main()
