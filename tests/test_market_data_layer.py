from __future__ import annotations

import unittest
import sys
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pandas as pd

from monitor.market_data.domain import (
    Adjustment, DailyBar, DailyBarRequest, InstrumentRef, ProviderResult,
    validate_daily_bar,
)
from monitor.market_data.fetch_gateway import MarketDataFetchGateway
from monitor.market_data.providers.base import ProviderError
from monitor.market_data.providers.akshare import AkShareDailyBarProvider
from monitor.market_data.providers.baostock import BaoStockDailyBarProvider
from monitor.market_data import sync_service


def request(adjustment=Adjustment.FORWARD):
    return DailyBarRequest(
        instrument=InstrumentRef(1, "CN", "SH", "513100"),
        provider_symbol="513100", start_date=date(2026, 1, 1),
        end_date=date(2026, 1, 31), adjustment=adjustment,
    )


def bar(provider="test", high=1.2):
    return DailyBar(
        instrument_id=1, trade_date=date(2026, 1, 2),
        adjustment=Adjustment.FORWARD, open=1.0, high=high,
        low=0.9, close=1.1, volume=100, provider=provider,
        provider_symbol="513100",
    )


class MarketDataDomainTests(unittest.TestCase):
    def test_request_requires_adjustment_enum(self):
        with self.assertRaisesRegex(TypeError, "Adjustment"):
            request("qfq")

    def test_daily_bar_quality_rules(self):
        self.assertEqual(validate_daily_bar(bar()), [])
        self.assertIn("最高价", validate_daily_bar(bar(high=1.05))[0])

    def test_orm_registers_new_market_data_tables(self):
        from monitor.database.orm_models import Base
        self.assertTrue({
            "instrument", "instrument_provider_symbol", "market_daily_bar",
            "fund_nav_fact", "market_data_sync_job",
            "market_data_fetch_batch", "market_data_quality_issue",
        }.issubset(Base.metadata.tables))


class MarketDataGatewayTests(unittest.TestCase):
    def test_gateway_fails_over_without_exposing_provider_to_caller(self):
        primary = Mock(name="primary", supports=Mock(return_value=True))
        primary.fetch_daily_bars.side_effect = ProviderError("limited")
        backup = Mock(name="backup", supports=Mock(return_value=True))
        backup.fetch_daily_bars.return_value = ProviderResult(
            provider="backup", bars=[bar("backup")])
        gateway = MarketDataFetchGateway(
            {"primary": primary, "backup": backup},
            {"daily_bar.cn_etf.forward": ["primary", "backup"]})

        with patch("monitor.market_data.fetch_gateway.repository.get_provider_symbol",
                   return_value=None):
            result = gateway.fetch_daily_bars(request())

        self.assertEqual(result.provider, "backup")


class DailyBarProviderContractTests(unittest.TestCase):
    def test_akshare_maps_forward_adjustment_and_columns(self):
        fake_ak = SimpleNamespace(fund_etf_hist_em=Mock(return_value=pd.DataFrame({
            "日期": ["2026-01-02"], "开盘": [1.0], "最高": [1.2],
            "最低": [0.9], "收盘": [1.1], "成交量": [100],
        })))
        with patch.dict(sys.modules, {"akshare": fake_ak}), \
             patch("src.net.call_with_retry", side_effect=lambda fn, **_: fn()):
            result = AkShareDailyBarProvider().fetch_daily_bars(request())
        self.assertEqual(result.bars[0].trade_date, date(2026, 1, 2))
        self.assertEqual(fake_ak.fund_etf_hist_em.call_args.kwargs["adjust"], "qfq")

    def test_baostock_maps_forward_adjustment(self):
        rows = [["2026-01-02", "1.0", "1.2", "0.9", "1.1", "100"]]

        class Result:
            error_code = "0"
            error_msg = ""
            fields = ["date", "open", "high", "low", "close", "volume"]

            def next(self):
                return bool(rows)

            def get_row_data(self):
                return rows.pop(0)

        fake_bs = SimpleNamespace(
            login=Mock(return_value=SimpleNamespace(error_code="0", error_msg="")),
            logout=Mock(), query_history_k_data_plus=Mock(return_value=Result()),
        )
        with patch.dict(sys.modules, {"baostock": fake_bs}):
            result = BaoStockDailyBarProvider().fetch_daily_bars(request())
        self.assertEqual(result.bars[0].close, 1.1)
        self.assertEqual(
            fake_bs.query_history_k_data_plus.call_args.kwargs["adjustflag"], "2")
        self.assertEqual(len(result.bars), 1)

    def test_gateway_rejects_invalid_bar_and_uses_backup(self):
        invalid = Mock(supports=Mock(return_value=True))
        invalid.fetch_daily_bars.return_value = ProviderResult(
            provider="invalid", bars=[bar("invalid", high=1.05)])
        backup = Mock(supports=Mock(return_value=True))
        backup.fetch_daily_bars.return_value = ProviderResult(
            provider="backup", bars=[bar("backup")])
        gateway = MarketDataFetchGateway(
            {"invalid": invalid, "backup": backup},
            {"daily_bar.cn_etf.forward": ["invalid", "backup"]})
        with patch("monitor.market_data.fetch_gateway.repository.get_provider_symbol",
                   return_value=None):
            result = gateway.fetch_daily_bars(request())
        self.assertEqual(result.provider, "backup")


class MarketDataWorkerTests(unittest.TestCase):
    @patch("monitor.market_data.derived_metrics.persist_range_metrics", return_value=4)
    @patch("monitor.market_data.sync_service.repository.finish_job")
    @patch("monitor.market_data.sync_service.repository.finish_fetch_batch")
    @patch("monitor.market_data.sync_service.repository.upsert_daily_bars", return_value=1)
    @patch("monitor.market_data.sync_service.repository.start_fetch_batch")
    @patch("monitor.market_data.sync_service.repository.get_provider_symbol",
           return_value="sh.513100")
    @patch("monitor.market_data.sync_service.repository.latest_trade_date",
           return_value="2026-01-10")
    @patch("monitor.market_data.sync_service.repository.get_instrument",
           return_value=InstrumentRef(1, "CN", "SH", "513100"))
    def test_worker_only_fetches_after_latest_fact(
        self, _instrument, _latest, _symbol, _start_batch, _upsert, _finish_batch,
        _finish_job, _metrics,
    ):
        gateway = Mock()
        gateway.fetch_daily_bars.return_value = ProviderResult(
            provider="baostock", bars=[bar("baostock")])
        job = {
            "id": 9, "instrument_id": 1, "adjustment": "forward",
            "start_date": "2026-01-01", "end_date": "2026-01-31",
        }
        result = sync_service._execute_daily_bar_job(job, gateway)
        sent = gateway.fetch_daily_bars.call_args.args[0]
        self.assertEqual(sent.start_date, date(2026, 1, 11))
        self.assertEqual(result["written"], 1)

    @patch("monitor.market_data.derived_metrics.persist_range_metrics", return_value=4)
    @patch("monitor.market_data.sync_service.repository.finish_job")
    @patch("monitor.market_data.sync_service.repository.latest_trade_date",
           return_value="2026-01-31")
    @patch("monitor.market_data.sync_service.repository.get_instrument",
           return_value=InstrumentRef(1, "CN", "SH", "513100"))
    def test_worker_skips_provider_when_watermark_is_current(
        self, _instrument, _latest, _finish_job, _metrics,
    ):
        gateway = Mock()
        result = sync_service._execute_daily_bar_job({
            "id": 9, "instrument_id": 1, "adjustment": "forward",
            "start_date": "2026-01-01", "end_date": "2026-01-31",
        }, gateway)
        self.assertEqual(result["written"], 0)
        gateway.fetch_daily_bars.assert_not_called()


if __name__ == "__main__":
    unittest.main()
