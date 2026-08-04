from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from monitor.database import sqlite
from web.routers.premium import _with_nav_reference


class PremiumStorageTests(unittest.TestCase):
    def test_chart_nav_reference_prefers_official_nav_and_falls_back_to_iopv(self):
        rows = _with_nav_reference([
            {"date": "2026-07-21", "unit_nav": 1.13, "iopv": 1.12},
            {"date": "2026-07-22", "unit_nav": None, "iopv": 1.14},
        ])

        self.assertEqual(rows[0]["nav_reference"], 1.13)
        self.assertEqual(rows[0]["nav_reference_type"], "official_unit_nav")
        self.assertEqual(rows[0]["nav_reference_label"], "单位净值")
        self.assertEqual(rows[1]["nav_reference"], 1.14)
        self.assertEqual(rows[1]["nav_reference_type"], "realtime_iopv")
        self.assertEqual(rows[1]["nav_reference_label"], "实时IOPV参考净值")

    def test_same_code_and_date_are_upserted(self):
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "premium-test.db"
            with patch.object(sqlite, "DB_PATH", db_path):
                sqlite.init_db()
                sqlite.record_premium(
                    "2026-07-22", "513100", 1.0, 1.0, 0.0,
                    "normal", source="first", data_status="ok",
                )
                sqlite.record_premium(
                    "2026-07-22", "513100", 1.08, 1.0, 8.0,
                    "high", source="second", data_status="ok",
                )

                with sqlite.get_conn() as conn:
                    rows = conn.execute(
                        "SELECT premium_pct, source FROM premium_history "
                        "WHERE code = ? AND date = ?",
                        ("513100", "2026-07-22"),
                    ).fetchall()

                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["premium_pct"], 8.0)
                self.assertEqual(rows[0]["source"], "second")

                stats = sqlite.get_premium_history("513100", days=365)[0]
                self.assertEqual(stats["avg_180"], 8.0)
                self.assertEqual(stats["median_180"], 8.0)
                self.assertEqual(stats["percentile_180"], 100.0)

    def test_default_thresholds_are_etf_specific(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(sqlite, "DB_PATH", Path(directory) / "thresholds.db"):
                sqlite.init_db()
                self.assertEqual(sqlite.get_premium_thresholds("513050")["normal_max"], 2.0)
                self.assertEqual(sqlite.get_premium_thresholds("513100")["normal_max"], 5.0)
                self.assertEqual(sqlite.get_premium_thresholds("513650")["danger_max"], 8.0)

    def test_historical_unit_nav_is_stored_separately_from_iopv(self):
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "nav-test.db"
            with patch.object(sqlite, "DB_PATH", db_path):
                sqlite.init_db()
                sqlite.record_premium(
                    "2026-07-21", "513100", 2.15, None, 7.5, "red",
                    source="akshare_close_unit_nav", unit_nav=2.0,
                )
                with sqlite.get_conn() as conn:
                    row = conn.execute(
                        "SELECT iopv, unit_nav FROM premium_history WHERE code=?",
                        ("513100",),
                    ).fetchone()
                self.assertIsNone(row["iopv"])
                self.assertEqual(row["unit_nav"], 2.0)

    def test_nav_sync_does_not_overwrite_same_day_realtime_premium(self):
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "nav-merge-test.db"
            with patch.object(sqlite, "DB_PATH", db_path):
                sqlite.init_db()
                sqlite.record_premium(
                    "2026-07-22", "513050", 1.082, 1.073, 0.84,
                    "normal", source="akshare", data_status="ok",
                )
                sqlite.upsert_unit_nav(
                    "2026-07-22", "513050", 1.0815,
                    source="akshare_unit_nav",
                )

                with sqlite.get_conn() as conn:
                    row = conn.execute(
                        "SELECT market_price,iopv,unit_nav,premium_pct,source "
                        "FROM premium_history WHERE code=? AND date=?",
                        ("513050", "2026-07-22"),
                    ).fetchone()

                self.assertEqual(row["market_price"], 1.082)
                self.assertEqual(row["iopv"], 1.073)
                self.assertEqual(row["unit_nav"], 1.0815)
                self.assertEqual(row["premium_pct"], 0.84)
                self.assertEqual(row["source"], "akshare")


if __name__ == "__main__":
    unittest.main()
