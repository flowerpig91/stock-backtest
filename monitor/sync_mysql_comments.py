"""Synchronize ORM table/column comments to an existing MySQL database."""
from __future__ import annotations

import argparse

from sqlalchemy import inspect
from sqlalchemy.schema import CreateColumn

from monitor.config import DATABASE_URL
from monitor.database.orm_base import get_engine
from monitor.database.orm_models import ORM_MODELS


def _literal(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "''") + "'"


def build_comment_statements(engine) -> list[str]:
    if engine.dialect.name != "mysql":
        raise ValueError("Comment synchronization is only required for MySQL")
    existing = set(inspect(engine).get_table_names())
    quote = engine.dialect.identifier_preparer.quote
    statements: list[str] = []
    for model in ORM_MODELS:
        table = model.__table__
        if table.name not in existing:
            continue
        table_name = quote(table.name)
        statements.append(
            f"ALTER TABLE {table_name} COMMENT = {_literal(table.comment or '')}"
        )
        for column in table.columns:
            definition = str(CreateColumn(column).compile(dialect=engine.dialect))
            statements.append(f"ALTER TABLE {table_name} MODIFY COLUMN {definition}")
    return statements


def sync_comments(url: str = DATABASE_URL, *, apply: bool = False) -> dict:
    engine = get_engine(url)
    statements = build_comment_statements(engine)
    if apply:
        with engine.begin() as connection:
            for statement in statements:
                connection.exec_driver_sql(statement)
    return {
        "applied": apply,
        "table_count": sum(1 for statement in statements if " COMMENT = " in statement),
        "column_count": sum(1 for statement in statements if " MODIFY COLUMN " in statement),
        "statement_count": len(statements),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync ORM comments to MySQL")
    parser.add_argument("--target", default=DATABASE_URL)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    result = sync_comments(args.target, apply=args.apply)
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
