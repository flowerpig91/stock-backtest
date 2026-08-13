from __future__ import annotations

import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch

from monitor.database import mysql_queries
from monitor.database.orm_models import (
    CashPlanOrm, InvestmentPlanOrm, NotificationLogOrm, PlanExecutionOrm,
    PortfolioAllocationV2Orm, PortfolioOrm, UserWatchlistOrm,
)
from monitor import architecture_service
from monitor.services.errors import ValidationError


class DomainConvergenceTests(unittest.TestCase):
    def test_mvp_profile_and_routes_are_converged(self):
        from monitor.database.orm_models import UserOrm
        from web.main import app

        self.assertIn("avatar_url", UserOrm.__table__.columns)
        paths = app.openapi()["paths"]
        self.assertNotIn("/api/v1/me/password", paths)
        self.assertNotIn("/api/v1/investment-capacity", paths)
        self.assertIn("put", paths["/api/v1/cash-plan"])

    def test_stable_plan_and_execution_identities(self):
        self.assertEqual(
            [column.name for column in InvestmentPlanOrm.__table__.primary_key], ["id"])
        plan_unique = {
            tuple(constraint.columns.keys())
            for constraint in InvestmentPlanOrm.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        execution_unique = {
            tuple(constraint.columns.keys())
            for constraint in PlanExecutionOrm.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        self.assertIn(("user_id", "instrument_id"), plan_unique)
        self.assertIn(("plan_id", "scheduled_date"), execution_unique)
        self.assertFalse(PlanExecutionOrm.__table__.c.plan_id.nullable)

    def test_user_scoped_projection_constraints(self):
        self.assertEqual(PortfolioOrm.__tablename__, "position")
        self.assertFalse(PortfolioOrm.__table__.c.instrument_id.nullable)
        self.assertTrue(any(
            tuple(constraint.columns.keys()) == ("user_id", "instrument_id")
            for constraint in PortfolioOrm.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        ))
        self.assertTrue(any(
            tuple(constraint.columns.keys()) == ("user_id",)
            for constraint in CashPlanOrm.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        ))

    def test_soft_delete_and_notification_dedup_dimensions(self):
        self.assertIn("deleted_at", UserWatchlistOrm.__table__.c)
        notification_unique = {
            tuple(constraint.columns.keys())
            for constraint in NotificationLogOrm.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        self.assertIn(("user_id", "code", "signal_type"), notification_unique)

    def test_portfolio_allocation_supports_bounds(self):
        self.assertIn("min_weight", PortfolioAllocationV2Orm.__table__.c)
        self.assertIn("max_weight", PortfolioAllocationV2Orm.__table__.c)

    def test_whole_portfolio_rejects_non_100_percent_total(self):
        with self.assertRaises(ValidationError):
            architecture_service.replace_portfolio_allocations(7, [{
                "asset_type": "etf", "asset_key": "510300",
                "target_weight": .8, "min_weight": None, "max_weight": None,
            }])

    def test_cash_plan_query_never_uses_fixed_id(self):
        result = Mock()
        result.fetchone.return_value = None
        connection = Mock()
        connection.execute.return_value = result

        @contextmanager
        def scope():
            yield connection

        with patch.object(mysql_queries, "get_conn", scope):
            self.assertIsNone(mysql_queries.get_cash_plan(23))
        sql, params = connection.execute.call_args.args
        self.assertIn("user_id=?", sql)
        self.assertNotIn("id=1", sql)
        self.assertEqual(params, (23,))


if __name__ == "__main__":
    unittest.main()
