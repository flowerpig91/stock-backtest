import sqlite3
import tempfile
import unittest
from pathlib import Path

from monitor.database.orm_models import MODEL_BY_TABLE
from sqlalchemy import create_engine

from monitor.database.sqlalchemy_compat import (
    ConnectionAdapter,
    _bind_qmarks,
    _translate_sql,
)
from monitor.migrate_sqlite_to_mysql import migrate_database


class MysqlMigrationTests(unittest.TestCase):
    def test_copy_preserves_ids_and_normalizes_numeric_strings(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.db"
            target = Path(tmp) / "target.db"
            conn = sqlite3.connect(source)
            conn.execute(
                "CREATE TABLE account_funds (id INTEGER PRIMARY KEY, date TEXT, "
                "change_type TEXT, amount REAL, balance REAL, source_type TEXT, note TEXT)"
            )
            conn.execute(
                "INSERT INTO account_funds VALUES(?,?,?,?,?,?,?)",
                (7, "2026-07-01", "deposit", "12,345.67", "12,345.67", "deposit", ""),
            )
            conn.commit()
            conn.close()

            report = migrate_database(
                source, f"sqlite:///{target}", apply=True, batch_size=1
            )
            self.assertTrue(report["ok"])
            self.assertEqual(report["tables"]["account_funds"]["normalized_values"], 2)
            target_conn = sqlite3.connect(target)
            try:
                copied = target_conn.execute(
                    "SELECT id, amount, balance FROM account_funds"
                ).fetchone()
            finally:
                target_conn.close()
            self.assertEqual(copied, (7, 12345.67, 12345.67))

    def test_nonempty_target_requires_explicit_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.db"
            target = Path(tmp) / "target.db"
            for path in (source, target):
                conn = sqlite3.connect(path)
                conn.execute("CREATE TABLE etf_info (code TEXT PRIMARY KEY, name TEXT, market TEXT, type TEXT, index_name TEXT, currency TEXT, is_qdii INTEGER)")
                conn.execute("INSERT INTO etf_info VALUES('510300','ETF','A股','宽基','CSI300','CNY',0)")
                conn.commit()
                conn.close()
            with self.assertRaises(RuntimeError):
                migrate_database(source, f"sqlite:///{target}", apply=True)

    def test_mysql_translation_handles_upsert_and_dates(self):
        sql, bindings = _bind_qmarks(
            "INSERT INTO portfolio(code,shares) VALUES(?,?) "
            "ON CONFLICT(code) DO UPDATE SET shares=excluded.shares",
            ("510300", 100),
        )
        translated = _translate_sql(sql, "mysql")
        self.assertIn("ON DUPLICATE KEY UPDATE", translated)
        self.assertIn("shares=VALUES(shares)", translated)
        self.assertEqual(bindings, {"p0": "510300", "p1": 100})

    def test_named_bindings_are_preserved_for_daily_report_upsert(self):
        sql, bindings = _bind_qmarks(
            "INSERT INTO daily_position_report(date,code,name) "
            "VALUES(:date,:code,:name)",
            {
                "date": "2026-08-04",
                "code": "588000",
                "name": "科创50ETF",
                "unused": "ignored",
            },
        )
        self.assertEqual(
            sql,
            "INSERT INTO daily_position_report(date,code,name) "
            "VALUES(:date,:code,:name)",
        )
        self.assertEqual(
            bindings,
            {"date": "2026-08-04", "code": "588000", "name": "科创50ETF"},
        )

    def test_named_bindings_report_missing_values(self):
        with self.assertRaisesRegex(ValueError, "missing name"):
            _bind_qmarks(
                "INSERT INTO daily_position_report(date,name) VALUES(:date,:name)",
                {"date": "2026-08-04"},
            )

    def test_result_row_supports_position_name_and_dict_access(self):
        engine = create_engine("sqlite:///:memory:")
        with engine.begin() as connection:
            row = ConnectionAdapter(connection).execute(
                "SELECT COALESCE(SUM(value),0) AS total FROM "
                "(SELECT 12.5 AS value UNION ALL SELECT 7.5 AS value)"
            ).fetchone()

        self.assertEqual(row[0], 20.0)
        self.assertEqual(row["total"], 20.0)
        self.assertEqual(dict(row), {"total": 20.0})

    def test_orm_schema_covers_current_sqlite_schema(self):
        conn = sqlite3.connect("monitor_data/monitor.db")
        try:
            for table, model in MODEL_BY_TABLE.items():
                source_columns = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
                if not source_columns:
                    continue
                orm_columns = {column.name for column in model.__table__.columns}
                self.assertEqual(source_columns - orm_columns, set(), table)
        finally:
            conn.close()

    def test_every_orm_table_and_column_has_comment(self):
        for table, model in MODEL_BY_TABLE.items():
            self.assertTrue(model.__table__.comment, table)
            for column in model.__table__.columns:
                self.assertTrue(column.comment, f"{table}.{column.name}")


if __name__ == "__main__":
    unittest.main()
