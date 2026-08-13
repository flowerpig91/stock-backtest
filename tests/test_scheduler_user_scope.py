from __future__ import annotations

import unittest
from unittest.mock import patch

from monitor.scheduler import _active_market_codes, _run_user_scan
from monitor.market_data.observation_worker import active_codes
from monitor.user_scope import current_user_id


class SchedulerUserScopeTests(unittest.TestCase):
    @patch("monitor.market_data.observation_worker.session_scope")
    def test_system_active_codes_use_public_union_without_user_scope(self, scope):
        from contextlib import nullcontext
        from unittest.mock import Mock
        session = Mock()
        session.execute.return_value.scalars.return_value.all.return_value = [
            "510300", "513100"]
        scope.return_value = nullcontext(session)

        self.assertEqual(_active_market_codes(), ["510300", "513100"])
        sql = str(session.execute.call_args.args[0])
        self.assertIn("user_watchlist", sql)
        self.assertIn("investment_plan", sql)
        self.assertIn("position", sql)

    @patch("monitor.market_data.observation_worker.session_scope")
    def test_observation_collection_uses_same_system_union(self, scope):
        from contextlib import nullcontext
        from unittest.mock import Mock
        session = Mock()
        session.execute.return_value.scalars.return_value.all.return_value = [
            "510300", "513100"]
        scope.return_value = nullcontext(session)

        self.assertEqual(active_codes(), ["510300", "513100"])
        sql = str(session.execute.call_args.args[0])
        self.assertIn("user_watchlist", sql)
        self.assertIn("investment_plan", sql)
        self.assertIn("position", sql)

    @patch("monitor.summary.build_summary")
    @patch("monitor.scan.run_scan")
    def test_scan_and_summary_share_user_scope(self, scan, summary):
        scan.side_effect = lambda **_kwargs: {
            "user_id_seen": current_user_id()}
        summary.side_effect = lambda _result: f"user={current_user_id()}"

        result, text = _run_user_scan(7, [])

        self.assertEqual(result["user_id_seen"], 7)
        self.assertEqual(text, "user=7")
        self.assertIsNone(current_user_id())

    @patch("monitor.summary.build_summary", side_effect=RuntimeError("failed"))
    @patch("monitor.scan.run_scan", return_value={})
    def test_scope_is_cleaned_when_summary_fails(self, _scan, _summary):
        with self.assertRaisesRegex(RuntimeError, "failed"):
            _run_user_scan(9, [])
        self.assertIsNone(current_user_id())


if __name__ == "__main__":
    unittest.main()
