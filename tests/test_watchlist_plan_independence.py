from __future__ import annotations

import unittest
from unittest.mock import patch

from monitor.services import plan_service
from web.schemas import PlanIn


class WatchlistPlanIndependenceTests(unittest.TestCase):
    def _body(self):
        return PlanIn(code="159516", frequency="weekly", normal_amount=1000,
                      boost_ratio=1.0, weekday="1", status="active",
                      start_date="2026-08-01")

    @patch("monitor.watchlist_repository.ensure_active",
           return_value={"id": 1, "created": True, "restored": False})
    @patch("monitor.instrument_service.instrument_id_for_code", return_value=88)
    @patch("monitor.services.plan_service.db.get_investment_plan",
           return_value={"code": "159516"})
    @patch("monitor.services.plan_service.db.get_etf_info")
    @patch("monitor.services.plan_service.db.set_investment_plan")
    def test_plan_core_automatically_follows_instrument(
            self, _set, info, _get, _resolve, ensure):
        info.return_value = type("Info", (), {"name": "半导体ETF"})()
        result = plan_service._set_plan_core.__wrapped__(self._body(), 7)
        ensure.assert_called_once_with(7, 88)
        self.assertTrue(result["watchlist"]["created"])

    @patch("monitor.services.plan_service.snapshot_service.invalidate_dashboard")
    @patch("monitor.market_data.sync_service.submit_code_daily_sync",
           side_effect=RuntimeError("provider unavailable"))
    @patch("monitor.services.plan_service._set_plan_core",
           return_value={"code": "159516"})
    def test_market_schedule_failure_does_not_rollback_core_plan(
            self, core, _schedule, invalidate):
        result = plan_service.set_plan(self._body(), 7)
        core.assert_called_once()
        invalidate.assert_called_once_with(7)
        self.assertEqual(result["market_data_sync"]["status"], "schedule_failed")


if __name__ == "__main__":
    unittest.main()
