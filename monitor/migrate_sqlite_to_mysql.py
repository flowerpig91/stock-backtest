"""Copy the legacy ETF Keep SQLite database into an ORM-managed database.

The target is expected to be MySQL in production.  The copier deliberately
uses SQLAlchemy Core table metadata so IDs and the existing string date/time
representation are preserved exactly.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Float, Integer, create_engine, delete, func, select

from monitor.config import DATABASE_URL, MONITOR_DIR
from monitor.database.orm_base import Base
from monitor.database.orm_models import MODEL_BY_TABLE, ORM_MODELS

DB_PATH = MONITOR_DIR / "monitor.db"


def _sqlite_tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    return {str(row[0]) for row in rows}


def _coerce_value(value, column):
    if value is None:
        return None, False
    if isinstance(column.type, (Float, Integer)) and isinstance(value, str):
        cleaned = value.replace(",", "").strip()
        if not cleaned:
            return None, True
        converted = float(cleaned)
        if isinstance(column.type, Integer):
            converted = int(converted)
        return converted, converted != value
    return value, False


def _source_rows(conn: sqlite3.Connection, table: str, columns: list, batch_size: int):
    names = [column.name for column in columns]
    quoted = ", ".join(f'"{name}"' for name in names)
    cursor = conn.execute(f'SELECT {quoted} FROM "{table}"')
    while True:
        rows = cursor.fetchmany(batch_size)
        if not rows:
            break
        output, cleaned_count = [], 0
        for row in rows:
            item = {}
            for column in columns:
                item[column.name], cleaned = _coerce_value(row[column.name], column)
                cleaned_count += int(cleaned)
            output.append(item)
        yield output, cleaned_count


def _source_count(conn: sqlite3.Connection, table: str) -> int:
    return int(conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])


def _source_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f'PRAGMA table_info("{table}")')}


def _sum_sqlite(conn: sqlite3.Connection, table: str, column: str) -> float:
    total = 0.0
    for row in conn.execute(f'SELECT "{column}" FROM "{table}"'):
        value = row[0]
        if value not in (None, ""):
            total += float(str(value).replace(",", ""))
    return total


def migrate_database(
    source: str | Path,
    target_url: str,
    *,
    apply: bool = False,
    replace: bool = False,
    batch_size: int = 500,
) -> dict[str, Any]:
    """Inspect or copy all known tables and return a machine-readable report."""
    source_path = Path(source).expanduser().resolve()
    if not source_path.exists():
        raise FileNotFoundError(f"SQLite source does not exist: {source_path}")
    if not target_url:
        raise ValueError("Target DATABASE_URL is required")

    report: dict[str, Any] = {
        "source": str(source_path),
        "target": target_url.split("@")[(-1)],  # do not leak credentials
        "applied": apply,
        "replace": replace,
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "tables": {},
        "checks": {},
        "ok": False,
    }
    source_conn = sqlite3.connect(str(source_path))
    source_conn.row_factory = sqlite3.Row
    target_engine = create_engine(target_url, pool_pre_ping=True, future=True)
    try:
        source_tables = _sqlite_tables(source_conn)
        missing = sorted(set(MODEL_BY_TABLE) - source_tables)
        report["missing_source_tables"] = missing
        if apply:
            Base.metadata.create_all(target_engine)

        with target_engine.begin() as target_conn:
            target_counts = {
                model.__tablename__: int(
                    target_conn.scalar(select(func.count()).select_from(model.__table__))
                    or 0
                )
                for model in ORM_MODELS
                if apply
            }
            populated = {name: count for name, count in target_counts.items() if count}
            if populated and not replace:
                raise RuntimeError(
                    "Target is not empty; aborting to prevent duplicates. "
                    "Use --replace only after confirming the target database is disposable. "
                    f"Populated tables: {populated}"
                )
            if apply and replace:
                for model in reversed(ORM_MODELS):
                    target_conn.execute(delete(model.__table__))

            for model in ORM_MODELS:
                table = model.__tablename__
                if table not in source_tables:
                    report["tables"][table] = {
                        "source_count": 0, "target_count": 0, "status": "missing_source"
                    }
                    continue
                source_columns = _source_columns(source_conn, table)
                columns = [
                    column for column in model.__table__.columns
                    if column.name in source_columns
                ]
                source_count = _source_count(source_conn, table)
                copied = cleaned_count = 0
                if apply and source_count:
                    for rows, cleaned in _source_rows(
                        source_conn, table, columns, batch_size
                    ):
                        target_conn.execute(model.__table__.insert(), rows)
                        copied += len(rows)
                        cleaned_count += cleaned
                target_count = (
                    int(target_conn.scalar(
                        select(func.count()).select_from(model.__table__)
                    ) or 0)
                    if apply else None
                )
                status = "ready" if not apply else (
                    "ok" if target_count == source_count else "mismatch"
                )
                report["tables"][table] = {
                    "source_count": source_count,
                    "copied": copied,
                    "target_count": target_count,
                    "columns": [column.name for column in columns],
                    "normalized_values": cleaned_count,
                    "status": status,
                }

            if apply:
                critical = {
                    "trade_logs.net_amount": ("trade_logs", "net_amount"),
                    "account_funds.amount": ("account_funds", "amount"),
                    "portfolio_snapshots.total_asset": (
                        "portfolio_snapshots", "total_asset"
                    ),
                }
                for label, (table_name, column_name) in critical.items():
                    if table_name not in source_tables:
                        continue
                    model = MODEL_BY_TABLE[table_name]
                    source_value = _sum_sqlite(source_conn, table_name, column_name)
                    target_value = float(target_conn.scalar(
                        select(func.coalesce(func.sum(
                            model.__table__.c[column_name]), 0
                        ))
                    ) or 0)
                    report["checks"][label] = {
                        "source": source_value,
                        "target": target_value,
                        "ok": abs(source_value - target_value) < 0.01,
                    }

        table_ok = all(
            item["status"] in {"ready", "ok", "missing_source"}
            for item in report["tables"].values()
        )
        checks_ok = all(item["ok"] for item in report["checks"].values())
        report["ok"] = table_ok and checks_ok
        report["finished_at"] = datetime.now().isoformat(timespec="seconds")
        return report
    finally:
        source_conn.close()
        target_engine.dispose()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Migrate ETF Keep SQLite data to MySQL")
    parser.add_argument("--source", default=str(DB_PATH), help="SQLite database path")
    parser.add_argument("--target", default=DATABASE_URL, help="SQLAlchemy target URL")
    parser.add_argument("--apply", action="store_true", help="Actually write target rows")
    parser.add_argument("--replace", action="store_true", help="Clear target tables first")
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--report", help="Optional JSON report path")
    return parser


def main() -> int:
    args = _parser().parse_args()
    if args.target.startswith("sqlite") and args.apply:
        raise SystemExit("Production migration target must be a MySQL DATABASE_URL")
    report = migrate_database(
        args.source, args.target, apply=args.apply,
        replace=args.replace, batch_size=max(1, args.batch_size),
    )
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    print(rendered)
    if args.report:
        Path(args.report).write_text(rendered + "\n", encoding="utf-8")
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
