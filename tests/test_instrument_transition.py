from __future__ import annotations

import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from monitor import database as public_db
from monitor.database.models import Position, TradeLog
from monitor.database import orm_repository
from monitor.database.orm_models import (
    InvestmentPlanOrm, PlanExecutionOrm, PortfolioOrm, UserWatchlistOrm,
)
from monitor.database.user_migration import INSTRUMENT_LINK_TABLES


class InstrumentTransitionTests(unittest.TestCase):
    def test_all_transitional_relationship_tables_are_backfilled(self):
        self.assertEqual(set(INSTRUMENT_LINK_TABLES), {
            "etf_info", "etf_catalog", "watchlist", "investment_plan",
            "trade_logs", "position_sync_logs", "portfolio", "plan_execution",
        })

    def test_user_relationships_have_instrument_unique_constraints(self):
        names = {
            constraint.name
            for model in (UserWatchlistOrm, InvestmentPlanOrm,
                          PortfolioOrm, PlanExecutionOrm)
            for constraint in model.__table__.constraints
            if constraint.name
        }
        self.assertIn("uq_user_watchlist_user_instrument", names)
        self.assertIn("uq_plan_user_instrument", names)
        self.assertIn("uq_portfolio_user_instrument", names)
        self.assertIn("uq_execution_user_instrument_date", names)

    @patch("monitor.database.orm_repository.session_scope")
    def test_stable_repository_position_lookup_uses_user_composite_key(self, scope):
        session = Mock()
        session.get.return_value = None
        scope.return_value = nullcontext(session)
        self.assertIsNone(public_db.get_position(7, "513100"))
        session.get.assert_called_once_with(
            orm_repository.PortfolioOrm, ("513100", 7))

    @patch("monitor.database.orm_repository.session_scope")
    def test_trade_dual_write_keeps_code_and_instrument_id(self, scope):
        session = Mock()
        session.add.side_effect = lambda row: setattr(row, "id", 1)
        scope.return_value = nullcontext(session)
        trade = TradeLog(
            date="2026-08-09", code="513100", action="buy", shares=100,
            price=1.2, gross_amount=120, fee=0, net_amount=120,
            instrument_id=88,
        )

        public_db.insert_trade(trade, 7)

        row = session.add.call_args.args[0]
        self.assertEqual(row.user_id, 7)
        self.assertEqual(row.instrument_id, 88)
        self.assertEqual(row.code, "513100")

    @patch("monitor.database.orm_repository.session_scope")
    def test_position_dual_write_keeps_code_and_instrument_id(self, scope):
        session = Mock()
        session.scalar.return_value = None
        session.get.return_value = None
        scope.return_value = nullcontext(session)

        public_db.upsert_position(
            Position("510300", 200, 4.1, instrument_id=66), 9)

        row = session.add.call_args.args[0]
        self.assertEqual((row.user_id, row.instrument_id, row.code),
                         (9, 66, "510300"))


if __name__ == "__main__":
    unittest.main()
