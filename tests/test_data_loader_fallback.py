import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from src import data_loader


class _Result:
    error_code = "0"
    error_msg = "success"
    fields = ["date", "open", "high", "low", "close", "volume"]

    def __init__(self, rows):
        self.rows = iter(rows)
        self.current = None

    def next(self):
        try:
            self.current = next(self.rows)
            return True
        except StopIteration:
            return False

    def get_row_data(self):
        return self.current


class DataLoaderFallbackTests(unittest.TestCase):
    def test_baostock_code_uses_exchange_prefix(self):
        self.assertEqual(data_loader._baostock_code("588000"), "sh.588000")
        self.assertEqual(data_loader._baostock_code("159915"), "sz.159915")

    def test_akshare_failure_falls_back_to_baostock_and_caches(self):
        dates = pd.date_range("2026-01-01", periods=100, freq="D")
        rows = [
            [d.strftime("%Y-%m-%d"), "1", "1.1", "0.9", "1.05", "1000"]
            for d in dates
        ]
        fake_bs = types.SimpleNamespace(
            login=lambda: types.SimpleNamespace(error_code="0", error_msg="success"),
            logout=lambda: None,
            query_history_k_data_plus=lambda *args, **kwargs: _Result(rows),
        )
        fake_ak = types.SimpleNamespace(
            fund_etf_hist_em=lambda **kwargs: (_ for _ in ()).throw(ConnectionError("limited"))
        )

        with tempfile.TemporaryDirectory() as tmpdir, \
             patch.object(data_loader, "DATA_DIR", Path(tmpdir)), \
             patch.dict(sys.modules, {"akshare": fake_ak, "baostock": fake_bs}), \
             patch("src.net.call_with_retry", side_effect=ConnectionError("limited")):
            df = data_loader._load_akshare("588000", "2026-01-01", "2026-04-10")

            self.assertEqual(len(df), 100)
            self.assertEqual(list(df.columns), ["Open", "High", "Low", "Close", "Volume"])
            self.assertTrue((Path(tmpdir) / "588000_2026-01-01_2026-04-10.csv").exists())


if __name__ == "__main__":
    unittest.main()
