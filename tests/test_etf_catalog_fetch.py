from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from monitor import architecture_service
from monitor.market_data.catalog_provider import (
    BaoStockEtfCatalogProvider, EtfCatalogFetchGateway, EtfMetadata,
    normalize_cn_etf_code,
)


class EtfCatalogFetchTests(unittest.TestCase):
    def test_only_domestic_listed_etf_code_families_are_accepted(self):
        self.assertEqual(normalize_cn_etf_code("513500"), "513500")
        self.assertEqual(normalize_cn_etf_code("159915"), "159915")
        self.assertIsNone(normalize_cn_etf_code("234234"))
        self.assertIsNone(normalize_cn_etf_code("600000"))

    @patch("baostock.query_stock_basic")
    @patch("baostock.logout")
    @patch("baostock.login")
    def test_baostock_fetches_basic_metadata(self, login, logout, query):
        login.return_value = SimpleNamespace(error_code="0", error_msg="")
        result = Mock(error_code="0", error_msg="", fields=[
            "code", "code_name", "status",
        ])
        result.next.side_effect = [True, False]
        result.get_row_data.return_value = ["sh.513500", "标普500ETF", "1"]
        query.return_value = result

        metadata = BaoStockEtfCatalogProvider().fetch_etf("513500")

        self.assertEqual(metadata.name, "标普500ETF")
        self.assertTrue(metadata.is_qdii)
        self.assertEqual(metadata.region, "overseas")
        query.assert_called_once_with(code="sh.513500")
        logout.assert_called_once()

    def test_gateway_uses_baostock_before_fallback(self):
        baostock, fallback = Mock(), Mock()
        baostock.fetch_etf.return_value = EtfMetadata(
            code="510300", name="沪深300ETF", provider="baostock")
        result = EtfCatalogFetchGateway([baostock, fallback]).fetch_etf("510300")
        self.assertEqual(result.provider, "baostock")
        fallback.fetch_etf.assert_not_called()

    @patch("monitor.architecture_service.sync_catalog_from_legacy")
    @patch("monitor.architecture_service._get_local_etf")
    def test_local_catalog_hit_never_calls_external_provider(self, local, _sync):
        local.return_value = {"code": "510300", "name": "沪深300ETF"}
        with patch(
            "monitor.market_data.catalog_provider.create_etf_catalog_fetch_gateway"
        ) as factory:
            result = architecture_service.get_etf(7, "510300")
        self.assertEqual(result["code"], "510300")
        factory.assert_not_called()

    @patch("monitor.architecture_service._persist_public_etf")
    @patch("monitor.architecture_service.sync_catalog_from_legacy")
    @patch("monitor.architecture_service._get_local_etf")
    def test_catalog_miss_fetches_persists_then_reads_local(
        self, local, _sync, persist,
    ):
        local.side_effect = [None, {"code": "513500", "name": "标普500ETF"}]
        metadata = EtfMetadata(
            code="513500", name="标普500ETF", provider="baostock",
            region="overseas", market="QDII", is_qdii=True,
        )
        gateway = Mock()
        gateway.fetch_etf.return_value = metadata
        with patch(
            "monitor.market_data.catalog_provider.create_etf_catalog_fetch_gateway",
            return_value=gateway,
        ):
            result = architecture_service.get_etf(7, "513500")
        persist.assert_called_once_with(metadata)
        self.assertEqual(result["code"], "513500")


if __name__ == "__main__":
    unittest.main()
