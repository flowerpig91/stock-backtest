from __future__ import annotations

import unittest
from unittest.mock import Mock, call, patch

from monitor.market_data import observation_worker
from monitor.market_data.domain import InstrumentRef


class MarketDataPhase2CTests(unittest.TestCase):
    @patch("monitor.market_data.observation_worker.repository.create_sync_job")
    @patch("monitor.market_data.observation_worker._instrument_for_code")
    def test_different_users_reuse_public_job_keys(self, instrument, create):
        instrument.return_value = InstrumentRef(8, "CN", "SH", "513100")
        create.side_effect = lambda **kwargs: {
            "id": 1, "instrument_id": 8, "data_type": kwargs["data_type"],
            "status": "succeeded", "start_date": kwargs["start_date"],
            "end_date": kwargs["end_date"],
        }
        observation_worker.submit_observation_jobs(
            ["513100"], requested_by_user_id=1)
        first = [call.kwargs["idempotency_key"] for call in create.mock_calls]
        create.reset_mock()
        observation_worker.submit_observation_jobs(
            ["513100"], requested_by_user_id=2)
        second = [call.kwargs["idempotency_key"] for call in create.mock_calls]
        self.assertEqual(first, second)
        self.assertNotIn("user", ":".join(first))

    @patch("monitor.market_data.observation_worker.repository.create_sync_job")
    @patch("monitor.market_data.observation_worker._instrument_for_code")
    def test_observation_jobs_use_common_sync_table(self, instrument, create):
        instrument.return_value = InstrumentRef(8, "CN", "SH", "513100")
        create.side_effect = lambda **kwargs: {
            "id": len(create.mock_calls), "instrument_id": 8,
            "data_type": kwargs["data_type"], "status": "pending",
            "start_date": kwargs["start_date"], "end_date": kwargs["end_date"],
        }
        jobs = observation_worker.submit_observation_jobs(["513100"])
        self.assertEqual({key: len(value) for key, value in jobs.items()}, {
            "realtime_quote": 1, "unit_nav": 1, "valuation": 1,
            "premium_history": 0})
        self.assertEqual(create.call_count, 3)
        keys = [row.kwargs["idempotency_key"] for row in create.mock_calls]
        self.assertTrue(any(":realtime_quote:" in key for key in keys))
        self.assertTrue(any(":unit_nav:" in key for key in keys))

    @patch("monitor.market_data.observation_worker.market_data_query.cache_quotes",
           return_value=2)
    @patch("monitor.market_data.observation_worker.AkShareRealtimeProvider")
    @patch("monitor.market_data.observation_worker.repository.finish_job")
    @patch("monitor.market_data.observation_worker.repository.finish_fetch_batch")
    @patch("monitor.market_data.observation_worker.repository.start_fetch_batch")
    @patch("monitor.market_data.observation_worker.repository.mark_job_running")
    def test_quote_jobs_share_one_provider_request(
        self, mark, _start, _finish_batch, finish_job, provider_cls, _cache,
    ):
        provider_cls.return_value.fetch_quotes.return_value = {
            "510300": {"code": "510300", "price": 4.0},
            "513100": {"code": "513100", "price": 1.2},
        }
        jobs = [
            {"id": 1, "instrument_id": 10, "data_type": "realtime_quote",
             "symbol": "510300", "status": "pending", "start_date": "2026-08-07",
             "end_date": "2026-08-07"},
            {"id": 2, "instrument_id": 11, "data_type": "realtime_quote",
             "symbol": "513100", "status": "pending", "start_date": "2026-08-07",
             "end_date": "2026-08-07"},
        ]
        result = observation_worker.execute_quote_jobs(jobs)
        provider_cls.return_value.fetch_quotes.assert_called_once_with(
            ["510300", "513100"])
        self.assertEqual(result["received"], 2)
        self.assertEqual(mark.call_count, 2)
        self.assertEqual(finish_job.call_args_list,
                         [call(1, "succeeded"), call(2, "succeeded")])

    @patch("monitor.market_data.observation_worker.repository.fail_or_retry_job")
    def test_failure_uses_common_retry_state(self, fail):
        fail.return_value = {"status": "pending", "next_retry_at": "later"}
        result = observation_worker._failure(
            {"id": 9}, ConnectionError("limited"))
        self.assertEqual(result["status"], "pending")
        self.assertEqual(result["next_retry_at"], "later")


if __name__ == "__main__":
    unittest.main()
