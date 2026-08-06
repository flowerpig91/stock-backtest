import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from monitor import scheduler_status


class SchedulerStatusTest(unittest.TestCase):
    def test_next_scan_is_same_day_when_a_scan_remains(self):
        now = datetime(2026, 8, 5, 10, 31, 12, tzinfo=ZoneInfo("Asia/Shanghai"))
        self.assertEqual(
            scheduler_status.next_full_scan_at(now),
            "2026-08-05T15:10:00+08:00",
        )

    def test_next_scan_skips_weekend(self):
        now = datetime(2026, 8, 7, 16, 0, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        self.assertEqual(
            scheduler_status.next_full_scan_at(now),
            "2026-08-10T10:30:00+08:00",
        )

    @patch("monitor.scheduler_status.db.get_system_config")
    def test_homepage_schedule_exposes_persisted_completed_time(self, get_config):
        get_config.side_effect = lambda key: {
            scheduler_status.LAST_STARTED_KEY: "2026-08-05T10:30:00+08:00",
            scheduler_status.LAST_COMPLETED_KEY: "2026-08-05T10:30:27+08:00",
        }.get(key)
        now = datetime(2026, 8, 5, 11, 0, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        result = scheduler_status.homepage_schedule(now)
        self.assertEqual(result["last_scan_completed_at"], "2026-08-05T10:30:27+08:00")
        self.assertEqual(result["next_check_at"], "2026-08-05T15:10:00+08:00")


if __name__ == "__main__":
    unittest.main()
