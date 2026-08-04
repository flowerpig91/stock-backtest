from __future__ import annotations

import unittest
from unittest.mock import patch

from src import net


class NetworkThrottleTests(unittest.TestCase):
    def tearDown(self):
        net._LAST_REQUEST_AT = 0.0
        net._PROXY_BYPASS_UNTIL = 0.0

    def test_waits_before_next_data_source_request(self):
        net._LAST_REQUEST_AT = 8.0
        with patch.object(net.time, "monotonic", side_effect=[10.0, 11.0]), \
                patch.object(net.time, "sleep") as sleep:
            net.wait_for_request_slot(min_interval=3.0)

        sleep.assert_called_once_with(1.0)
        self.assertEqual(net._LAST_REQUEST_AT, 11.0)

    def test_zero_interval_does_not_sleep(self):
        with patch.object(net.time, "monotonic", side_effect=[10.0, 10.0]), \
                patch.object(net.time, "sleep") as sleep:
            net.wait_for_request_slot(min_interval=0)

        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
