"""MySQL-only architecture contracts; these tests do not open a database connection."""
from __future__ import annotations

import unittest
from pathlib import Path

from monitor.database.orm_base import get_engine
from monitor.database.orm_models import Base
from web.main import app


class MySQLOnlyTests(unittest.TestCase):
    def test_non_mysql_database_url_is_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "仅支持 MySQL"):
            get_engine("postgresql://user:password@localhost/stock")

    def test_sqlite_implementation_is_removed(self):
        root = Path(__file__).resolve().parents[1]
        self.assertFalse((root / "monitor/database/sqlite.py").exists())
        self.assertFalse((root / "monitor/migrate_sqlite_to_mysql.py").exists())

    def test_core_mysql_tables_are_registered(self):
        self.assertTrue({
            "users", "etf_catalog", "investment_plan", "plan_execution",
            "trade_logs", "position", "account_funds", "dashboard_snapshot",
        }.issubset(Base.metadata.tables))

    def test_client_routes_remain_registered(self):
        paths = set(app.openapi()["paths"])
        self.assertTrue({
            "/api/v1/auth/email/login", "/api/v1/dashboard", "/api/v1/plans",
            "/api/v1/positions", "/api/v1/trades", "/api/v1/opportunities",
        }.issubset(paths))
        self.assertIn("/api/v1/user-watchlist/{instrument_id}", paths)
        self.assertNotIn("/api/v1/watchlist", paths)
        self.assertFalse(any(
            path.startswith("/api/") and not path.startswith("/api/v1/")
            for path in paths
        ))


if __name__ == "__main__":
    unittest.main()
