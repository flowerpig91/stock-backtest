from __future__ import annotations

import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

from monitor import architecture_service
from monitor.market_data import sync_service
from web.main import app


class MarketDataPhase2Tests(unittest.TestCase):
    def test_market_names_are_normalized(self):
        self.assertEqual(sync_service.normalize_market("A股"), "CN")
        self.assertEqual(sync_service.normalize_market("港股"), "HK")
        self.assertEqual(sync_service.normalize_market("美股"), "US")

    @patch("monitor.snapshot_service.invalidate_all_dashboards")
    @patch("monitor.market_data.sync_service.run_daily_bar_job")
    @patch("monitor.market_data.sync_service.repository.list_pending_sync_jobs")
    @patch("monitor.market_data.sync_service.repository.recover_stale_running_jobs")
    def test_worker_polls_mysql_as_reliable_queue(
        self, recover, pending, run, invalidate,
    ):
        pending.return_value = [
            {"id": 1, "data_type": "daily_bar"},
            {"id": 2, "data_type": "daily_bar"},
        ]
        run.side_effect = [
            {"job_id": 1, "status": "succeeded"}, RuntimeError("limited")]
        result = sync_service.run_pending_jobs(limit=2)
        self.assertEqual(result[0]["status"], "succeeded")
        self.assertEqual(result[1]["status"], "failed")
        self.assertEqual(run.call_count, 2)
        recover.assert_called_once()
        invalidate.assert_called_once()

    @patch("monitor.market_data.sync_service.get_job_queue")
    @patch("monitor.market_data.sync_service.repository.retry_sync_job")
    def test_retry_requeues_failed_job(self, retry, queue):
        retry.return_value = {"id": 7, "status": "pending"}
        result = sync_service.retry_job(7)
        self.assertEqual(result["status"], "pending")
        queue.return_value.enqueue.assert_called_once_with(
            sync_service.QUEUE_NAME, {"job_id": 7})

    @patch("monitor.market_data.sync_service.submit_initial_market_data")
    @patch("monitor.watchlist_repository.ensure_active")
    @patch("monitor.architecture_service.snapshot_service.invalidate_dashboard")
    @patch("monitor.architecture_service.get_etf")
    @patch("monitor.architecture_service.session_scope")
    @patch("monitor.architecture_service.sync_catalog_from_legacy")
    def test_adding_watchlist_returns_async_job(
        self, _sync, scope, get_etf, _invalidate, ensure, submit,
    ):
        session = Mock()
        session.scalar.return_value = SimpleNamespace(
            code="513100", instrument_id=88, enabled=1, is_qdii=1)
        scope.return_value = nullcontext(session)
        get_etf.return_value = {"code": "513100", "instrument_id": 88}
        submit.return_value = {"daily_bar": [{
            "id": 42, "data_type": "daily_bar", "status": "pending"}]}
        result = architecture_service.add_user_watchlist(3, 88)
        self.assertEqual(result["market_data_sync"]["jobs"][0]["job_id"], 42)
        ensure.assert_called_once_with(3, 88)
        submit.assert_called_once()

    def test_market_data_job_routes_are_registered(self):
        paths = set(app.openapi()["paths"])
        self.assertIn("/api/v1/market-data/jobs", paths)
        self.assertIn("/api/v1/market-data/backfill", paths)
        self.assertIn("/api/v1/market-data/jobs/{job_id}/retry", paths)


if __name__ == "__main__":
    unittest.main()
