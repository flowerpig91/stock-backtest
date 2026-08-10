from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from web.routers.positions import (
    change_cash, get_asset_analytics, list_cash_flows, list_trades_paged,
)
from web.schemas import CashIn
from monitor.services.asset_service import _asset_region


class AssetAnalyticsTests(unittest.TestCase):
    def test_region_uses_qdii_when_legacy_etf_has_no_region_field(self) -> None:
        self.assertEqual(_asset_region(SimpleNamespace(
            market="A股", is_qdii=0)), "china")
        self.assertEqual(_asset_region(SimpleNamespace(
            market="QDII", is_qdii=1)), "overseas")

    @patch("monitor.services.asset_service.ps.deposit", return_value=101_000)
    def test_dividend_uses_existing_cash_ledger(self, deposit) -> None:
        result = change_cash(
            CashIn(action="dividend", amount=1000), SimpleNamespace(id=7))

        self.assertEqual(result["balance"], 101_000)
        self.assertEqual(deposit.call_args.kwargs["change_type"], "dividend")

    @patch("monitor.services.asset_service.db.get_snapshots")
    @patch("monitor.services.asset_service.db.get_account_funds")
    @patch("monitor.services.asset_service.db.get_trades")
    @patch("monitor.services.asset_service.db.all_etf_info")
    @patch("monitor.services.asset_service._current_assets")
    def test_analytics_are_derived_from_financial_facts(
        self, assets, catalog, trades, funds, snapshots,
    ) -> None:
        assets.return_value = {
            "positions": [
                {"code": "510300", "market_value": 60_000},
                {"code": "513100", "market_value": 25_000},
            ],
            "stock_value": 85_000, "cash": 15_000, "total_asset": 100_000,
            "total_cost": 80_000,
            "total_profit_loss": 5_000, "total_profit_rate": .0625,
        }
        catalog.return_value = [
            SimpleNamespace(code="510300", region="cn"),
            SimpleNamespace(code="513100", region="us"),
        ]
        trades.return_value = [
            SimpleNamespace(action="buy", net_amount=80_000),
            SimpleNamespace(action="sell", net_amount=5_000),
        ]
        funds.return_value = [{"change_type": "dividend", "amount": 1_000}]
        snapshots.return_value = [SimpleNamespace(
            date="2026-08-05", cash=15_000, total_asset=100_000)]

        result = get_asset_analytics(months=12, user=SimpleNamespace(id=7))

        self.assertEqual(result["region_distribution"][0]["ratio"], .7059)
        self.assertEqual(result["region_distribution"][1]["ratio"], .2941)
        self.assertEqual(
            [row["key"] for row in result["region_distribution"]],
            ["china", "overseas"])
        self.assertNotIn(
            "其他资产", [row["label"] for row in result["region_distribution"]])
        self.assertEqual(result["performance"]["cumulative_invested"], 80_000)
        self.assertEqual(result["performance"]["cumulative_profit"], 11_000)
        self.assertEqual(result["performance"]["current_position_cost"], 80_000)
        self.assertEqual(result["performance"]["current_position_profit"], 5_000)
        self.assertEqual(result["performance"]["current_position_return_rate"], .0625)
        self.assertEqual(result["cash_ratio_trend"][0]["cash_ratio"], .15)

    @patch("monitor.services.asset_service.db.get_cash", return_value=90_000)
    @patch("monitor.services.asset_service.db.get_account_funds")
    def test_cash_flows_have_user_facing_labels(self, funds, _cash) -> None:
        funds.return_value = [{
            "id": 1, "date": "2026-08-05", "change_type": "buy",
            "amount": -1500, "balance": 90_000, "note": "定投",
        }]

        result = list_cash_flows(
            limit=1, offset=0, user=SimpleNamespace(id=7))

        self.assertEqual(result["items"][0]["title"], "买入 ETF")
        self.assertEqual(result["items"][0]["direction"], "out")
        self.assertFalse(result["has_more"])

    @patch("monitor.services.asset_service.list_trades")
    def test_trade_pagination_returns_next_offset(self, trades) -> None:
        trades.return_value = [{"id": value} for value in range(5)]

        result = list_trades_paged(
            limit=2, offset=2, user=SimpleNamespace(id=7))

        self.assertEqual([row["id"] for row in result["items"]], [2, 3])
        self.assertEqual(result["next_offset"], 4)
        self.assertTrue(result["has_more"])


if __name__ == "__main__":
    unittest.main()
