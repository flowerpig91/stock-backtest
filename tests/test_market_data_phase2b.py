from __future__ import annotations

import inspect
import unittest
from unittest.mock import Mock, patch

from monitor import daily_report, scan
from monitor.database.orm_models import Base
from monitor.market_data import observation_worker


class MarketDataPhase2BTests(unittest.TestCase):
    def test_new_fact_tables_are_registered(self):
        self.assertIn("fund_nav_fact", Base.metadata.tables)
        self.assertIn("market_valuation_fact", Base.metadata.tables)

    def test_scan_source_does_not_import_external_fetch_module(self):
        source = inspect.getsource(scan)
        self.assertNotIn("from monitor.fetch import", source)
        self.assertNotIn("sync_recent_unit_navs", source)

    @patch("monitor.market_data.observation_worker.market_data_query.cache_quotes",
           return_value=1)
    @patch("monitor.market_data.observation_worker.AkShareRealtimeProvider")
    def test_quote_worker_returns_data_even_if_cache_is_only_acceleration(
        self, provider_cls, _cache,
    ):
        provider_cls.return_value.fetch_quotes.return_value = {
            "513100": {"code": "513100", "price": 1.2, "iopv": 1.19}}
        result = observation_worker.refresh_realtime_quotes(["513100"])
        self.assertEqual(result["data"]["513100"]["price"], 1.2)
        self.assertEqual(result["cached"], 1)

    @patch("monitor.market_data.observation_worker.db.upsert_unit_nav")
    @patch("monitor.market_data.observation_worker.repository.upsert_fund_navs",
           return_value=1)
    @patch("monitor.market_data.observation_worker._instrument_for_code")
    @patch("monitor.market_data.observation_worker.AkShareNavProvider")
    def test_nav_worker_persists_fact_and_compatibility_projection(
        self, provider_cls, instrument, upsert_fact, upsert_legacy,
    ):
        instrument.return_value = Mock(instrument_id=1, market="CN")
        provider_cls.return_value.name = "akshare_unit_nav"
        provider_cls.return_value.fetch_navs.return_value = [
            {"date": "2026-08-06", "unit_nav": 1.1}]
        result = observation_worker.refresh_recent_navs(["513100"])
        self.assertEqual(result["513100"]["written"], 1)
        upsert_fact.assert_called_once()
        upsert_legacy.assert_called_once_with(
            "2026-08-06", "513100", 1.1, "akshare_unit_nav")

    @patch("monitor.market_data.query_service.market_data_query.get_latest_valuation")
    def test_daily_report_valuation_reads_query_service_only(self, get_valuation):
        get_valuation.return_value = {
            "available": True, "rating": "低估", "pe": {"current": 10},
            "pb": None, "note": "stored",
        }
        result = daily_report.valuation_fields("510300")
        self.assertEqual(result["valuation_status"], "cheap")
        self.assertEqual(result["valuation_source"], "PE_HISTORY")


if __name__ == "__main__":
    unittest.main()
