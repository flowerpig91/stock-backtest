from __future__ import annotations

import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, patch

from monitor import snapshot_service
from monitor.services import dashboard_service


class HomeUserInstrumentFilterTests(unittest.TestCase):
    @patch.object(dashboard_service.db, "get_positions", return_value=[])
    @patch.object(dashboard_service.db, "get_investment_plans", return_value=[])
    @patch.object(dashboard_service.db, "watchlist_codes", return_value=["159985"])
    def test_relevant_codes_are_scoped_to_current_user(
        self, watchlist, plans, positions,
    ):
        self.assertEqual(dashboard_service._user_instrument_codes(17), {"159985"})
        watchlist.assert_called_once_with(17)
        plans.assert_called_once_with(user_id=17)
        positions.assert_called_once_with(17, nonzero=True)

    @patch.object(snapshot_service.db, "get_positions", return_value=[])
    @patch.object(snapshot_service.db, "get_investment_plans", return_value=[])
    @patch.object(snapshot_service.db, "watchlist_codes", return_value=[])
    def test_new_account_without_relations_has_no_opportunities(
        self, _watchlist, _plans, _positions,
    ):
        result = snapshot_service.opportunities(18)
        self.assertEqual(result["items"], [])
        self.assertEqual(result["summary"]["opportunity_count"], 0)

    def test_stale_decisions_for_other_etfs_are_hidden(self):
        food_market = self._market("159985", 1)
        other_market = self._market("513050", 2)
        food_decision = self._decision("159985", 11)
        other_decision = self._decision("513050", 12)
        session = Mock()
        session.scalar.return_value = "2026-08-10"
        session.execute.return_value.all.return_value = [
            (food_market, food_decision), (other_market, other_decision),
        ]

        @contextmanager
        def scope():
            yield session

        info = SimpleNamespace(name="粮食ETF", is_qdii=0)
        with patch.object(snapshot_service, "session_scope", scope), \
             patch.object(snapshot_service.db, "watchlist_codes", return_value=["159985"]), \
             patch.object(snapshot_service.db, "get_investment_plans", return_value=[]), \
             patch.object(snapshot_service.db, "get_positions", return_value=[]), \
             patch.object(snapshot_service.db, "get_etf_info", return_value=info), \
             patch.object(snapshot_service.db, "get_position", return_value=None), \
             patch.object(snapshot_service.db, "get_investment_plan", return_value=None), \
             patch.object(snapshot_service.db, "get_watch_item", return_value={"region": "cn"}):
            result = snapshot_service.opportunities(19)

        self.assertEqual([item["code"] for item in result["items"]], ["159985"])

    @staticmethod
    def _market(code: str, row_id: int) -> SimpleNamespace:
        return SimpleNamespace(
            id=row_id, code=code, date="2026-08-10", opportunity_level=2,
            opportunity_label="观察", market_action="observe", reason="回撤",
            pct_from_high=-17.1, position_52w_pct=30.2, premium_pct=None,
        )

    @staticmethod
    def _decision(code: str, row_id: int) -> SimpleNamespace:
        return SimpleNamespace(
            id=row_id, code=code, final_action="observe", action_label="继续观察",
            reason="等待条件", next_trigger=-20.0, data_status="fresh",
            rule_version="v1",
        )


if __name__ == "__main__":
    unittest.main()
