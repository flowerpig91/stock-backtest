from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from web.routers.positions import (
    change_cash, get_asset_analytics, list_cash_flows, list_trades_paged,
)
from web.schemas import CashIn
from monitor.services.asset_service import _asset_region
from monitor.database.models import TradeLog
from monitor.portfolio.asset_calculator import replay_realized_profit, realized_profit
from monitor.portfolio import position_service


class AssetAnalyticsTests(unittest.TestCase):
    @staticmethod
    def _trade(action: str, shares: float, price: float, fee: float = 0) -> TradeLog:
        gross = shares * price
        return TradeLog(
            date="2026-08-01", code="510300", action=action,
            shares=shares, price=price, gross_amount=gross, fee=fee,
            net_amount=gross + fee if action == "buy" else gross - fee,
            instrument_id=1,
        )

    def test_unrealized_only_before_any_sell(self):
        realized, complete = replay_realized_profit([
            self._trade("buy", 1000, 1.0),
        ])
        self.assertEqual(realized, 0)
        self.assertTrue(complete)
        self.assertAlmostEqual((1.1 - 1.0) * 1000, 100)

    def test_partial_sell_uses_weighted_average_cost(self):
        realized, complete = replay_realized_profit([
            self._trade("buy", 1000, 1.0),
            self._trade("sell", 500, 1.2),
        ])
        unrealized = (1.1 - 1.0) * 500
        self.assertEqual(realized, 100)
        self.assertAlmostEqual(unrealized, 50)
        self.assertAlmostEqual(realized + unrealized, 150)
        self.assertTrue(complete)

    def test_full_sell_keeps_realized_profit(self):
        realized, complete = replay_realized_profit([
            self._trade("buy", 1000, 1.0),
            self._trade("sell", 1000, 1.2),
        ])
        self.assertEqual(realized, 200)
        self.assertEqual(realized + 0, 200)
        self.assertTrue(complete)

    @patch("monitor.portfolio.position_service.recalculate_position",
           return_value={"shares": 0, "avg_cost": 0})
    @patch("monitor.portfolio.position_service.db.insert_cash", return_value=1200)
    @patch("monitor.portfolio.position_service.db.insert_trade")
    @patch("monitor.portfolio.position_service.db.get_position_by_instrument")
    @patch("monitor.instrument_service.instrument_id_for_code", return_value=1)
    def test_full_sell_response_uses_pre_sell_average_cost(
        self, _instrument, get_position, _insert_trade, _insert_cash, _recalculate,
    ):
        get_position.return_value = SimpleNamespace(shares=1000, avg_cost=1.0)
        result = position_service.record_trade(
            7, "510300", "sell", 1000, 1.2, fee=5)
        self.assertEqual(result["realized_pnl"], 195)

    @patch("monitor.portfolio.position_service.db.get_cash", return_value=0)
    @patch("monitor.portfolio.position_service.db.insert_trade")
    @patch("monitor.instrument_service.instrument_id_for_code", return_value=1)
    def test_buy_requires_available_cash_before_writing_trade(
        self, _instrument, insert_trade, _cash,
    ):
        with self.assertRaisesRegex(ValueError, "请先记录转入资金"):
            position_service.record_trade(7, "510300", "buy", 1000, 1.0)
        insert_trade.assert_not_called()

    def test_rebuy_does_not_erase_historical_realized_profit(self):
        realized, complete = replay_realized_profit([
            self._trade("buy", 1000, 1.0),
            self._trade("sell", 1000, 1.2),
            self._trade("buy", 500, 0.9),
        ])
        self.assertEqual(realized, 200)
        self.assertTrue(complete)

    def test_realized_loss_and_unrealized_gain_combine_correctly(self):
        realized, complete = replay_realized_profit([
            self._trade("buy", 1000, 3.0),
            self._trade("sell", 500, 1.0),
        ])
        unrealized = (3.6 - 3.0) * 500
        self.assertEqual(realized, -1000)
        self.assertAlmostEqual(unrealized, 300)
        self.assertAlmostEqual(realized + unrealized, -700)
        self.assertTrue(complete)

    @patch("monitor.portfolio.asset_calculator.db.get_cash", return_value=20_000)
    @patch("monitor.portfolio.asset_calculator.realized_profit", return_value=(0, True))
    @patch("monitor.portfolio.asset_calculator.db.all_etf_info", return_value=[])
    @patch("monitor.portfolio.asset_calculator.db.get_positions", return_value=[])
    def test_deposit_changes_cash_but_not_investment_profit(
        self, _positions, _catalog, _realized, _cash,
    ):
        from monitor.portfolio.asset_calculator import calculate

        result = calculate(7, {})
        self.assertEqual(result["cash"], 20_000)
        self.assertEqual(result["total_asset"], 20_000)
        self.assertEqual(result["total_profit"], 0)

    @patch("monitor.portfolio.asset_calculator.db.get_latest_adjustment_by_instrument",
           return_value=None)
    @patch("monitor.portfolio.asset_calculator.db.get_positions", return_value=[])
    @patch("monitor.portfolio.asset_calculator.db.get_trades")
    def test_realized_profit_is_strictly_user_scoped(
        self, trades, _positions, _adjustment,
    ):
        trades.side_effect = lambda user_id: (
            [self._trade("buy", 1000, 1), self._trade("sell", 1000, 1.2)]
            if user_id == 7 else
            [self._trade("buy", 1000, 1), self._trade("sell", 1000, 0.8)]
        )
        self.assertEqual(realized_profit(7), (200, True))
        self.assertEqual(realized_profit(8), (-200, True))
        self.assertEqual([call.args[0] for call in trades.call_args_list], [7, 8])

    def test_position_valuation_does_not_conflict_with_snapshot_field(self):
        from monitor.database.models import Position

        position = Position(
            code="510300", shares=100, avg_cost=4,
            market_value=None,
        )
        self.assertEqual(position.value_at(4.5), 450)
        self.assertIsNone(position.market_value)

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
            "total_profit": 5_000, "realized_profit": 0,
            "unrealized_profit": 5_000, "profit_data_complete": True,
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
        self.assertEqual(result["performance"]["cumulative_profit"], 5_000)
        self.assertEqual(result["performance"]["realized_profit"], 0)
        self.assertEqual(result["performance"]["unrealized_profit"], 5_000)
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
