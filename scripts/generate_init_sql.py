#!/usr/bin/env python3
"""Generate a fresh-install MySQL schema from SQLAlchemy metadata."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateIndex, CreateTable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from monitor.database.orm_base import Base  # noqa: E402
from monitor.database import orm_models  # noqa: F401,E402


def _identifier(value: str, label: str) -> str:
    if not value.replace("_", "").isalnum():
        raise ValueError(f"{label} may only contain letters, digits and underscores")
    return value


def _literal(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "''")


def render(database: str, app_user: str, app_password: str) -> str:
    database = _identifier(database, "database name")
    app_user = _identifier(app_user, "application user")
    if not app_password:
        raise ValueError("application password must not be empty")
    dialect = mysql.dialect()
    statements = [
        "-- ETF Keep fresh-install schema.",
        "-- Generated from monitor/database/orm_models.py; contains no business data.",
        "-- Regenerate with: python scripts/generate_init_sql.py",
        "SET NAMES utf8mb4;",
        f"CREATE DATABASE IF NOT EXISTS `{database}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;",
        (
            f"CREATE USER IF NOT EXISTS '{_literal(app_user)}'@'%' "
            f"IDENTIFIED BY '{_literal(app_password)}';"
        ),
        f"GRANT ALL PRIVILEGES ON `{database}`.* TO '{_literal(app_user)}'@'%';",
        f"USE `{database}`;",
        "SET FOREIGN_KEY_CHECKS = 0;",
    ]
    for table in Base.metadata.sorted_tables:
        statements.append(str(CreateTable(table, if_not_exists=True).compile(dialect=dialect)).strip() + ";")
    for table in Base.metadata.sorted_tables:
        for index in sorted(table.indexes, key=lambda item: item.name or ""):
            statements.append(str(CreateIndex(index).compile(dialect=dialect)).strip() + ";")
    statements.append("SET FOREIGN_KEY_CHECKS = 1;")
    return "\n\n".join(statements) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", default="stock")
    parser.add_argument("--app-user", default="etf_keep")
    parser.add_argument("--app-password", default="etf_keep")
    parser.add_argument("--output", type=Path, default=ROOT / "sql" / "init.sql")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        render(args.database, args.app_user, args.app_password), encoding="utf-8"
    )
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
