"""用户字段迁移后的旧版资产数据访问兼容性测试。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from monitor import database as db
from monitor.database import orm_base
from monitor.database.models import PositionSyncLog
from monitor.database.orm_base import create_schema
from monitor.portfolio import position_service


class UserMigratedAssetModelTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary_directory.cleanup)
        url = (
            f"sqlite:///{Path(self._temporary_directory.name) / 'user-migrated-assets.db'}"
        )
        self._database_url_patch = patch.object(orm_base, "DATABASE_URL", url)
        self._database_url_patch.start()
        self.addCleanup(self._database_url_patch.stop)
        orm_base.configure_engine(url)
        create_schema()

        with db.get_conn() as conn:
            for table in (
                "trade_logs",
                "position_sync_logs",
                "portfolio",
                "account_funds",
                "portfolio_snapshots",
            ):
                conn.execute(
                    f"ALTER TABLE {table} ADD COLUMN user_id INTEGER NOT NULL DEFAULT 1"
                )

    def test_trade_recalculation_accepts_user_id_on_sync_trade_and_position(self) -> None:
        db.insert_position_sync(PositionSyncLog(
            date="2026-08-01",
            code="510300",
            shares=100,
            avg_cost=4,
        ))

        result = position_service.record_trade(
            code="510300",
            action="buy",
            shares=10,
            price=5,
            date="2026-08-06",
        )

        self.assertEqual(result["position_shares"], 110)
        self.assertEqual(db.get_latest_sync("510300").user_id, 1)
        self.assertEqual(db.get_trades("510300")[0].shares, 10)
        self.assertEqual(db.get_position("510300").shares, 110)


if __name__ == "__main__":
    unittest.main()
