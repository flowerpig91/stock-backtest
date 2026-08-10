from __future__ import annotations

import unittest
from unittest.mock import patch

from monitor.services.errors import NotFoundError
from monitor.services.watchlist_service import remove_watchlist


class WatchlistDeleteTests(unittest.TestCase):
    @patch("monitor.services.watchlist_service.snapshot_service.invalidate_dashboard")
    @patch("monitor.services.watchlist_service.watchlist_repository.mark_removed",
           return_value=True)
    @patch("monitor.services.watchlist_service.instrument_id_for_code", return_value=88)
    def test_cancel_only_marks_watch_relation_removed(self, resolve, removed, invalidate):
        result = remove_watchlist.__wrapped__(7, "159516")

        resolve.assert_called_once_with("159516", create=False)
        removed.assert_called_once_with(7, 88)
        invalidate.assert_called_once_with(7)
        self.assertEqual(result["removed"], "159516")
        self.assertIn("定投计划", result["note"])

    @patch("monitor.services.watchlist_service.snapshot_service.invalidate_dashboard")
    @patch("monitor.services.watchlist_service.watchlist_repository.mark_removed",
           return_value=False)
    @patch("monitor.services.watchlist_service.instrument_id_for_code", return_value=88)
    def test_already_removed_is_not_found(self, _resolve, _removed, invalidate):
        with self.assertRaises(NotFoundError):
            remove_watchlist.__wrapped__(7, "159516")
        invalidate.assert_not_called()

    @patch("monitor.services.watchlist_service.snapshot_service.invalidate_dashboard")
    @patch("monitor.services.watchlist_service.watchlist_repository.mark_removed")
    @patch("monitor.services.watchlist_service.instrument_id_for_code", return_value=None)
    def test_unknown_instrument_is_not_found(self, _resolve, removed, invalidate):
        with self.assertRaises(NotFoundError):
            remove_watchlist.__wrapped__(7, "999999")
        removed.assert_not_called()
        invalidate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
