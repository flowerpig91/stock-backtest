"""为现有参数化查询提供 DB-API 形状的 MySQL SQLAlchemy 适配器。"""
from __future__ import annotations

import re
from collections.abc import Mapping
from contextlib import contextmanager

from sqlalchemy import text

from monitor.database.orm_base import current_session, get_engine


class RowAdapter(Mapping):
    """Expose a SQLAlchemy Row with positional and mapping access styles.

    Legacy code uses a mix of ``row[0]``, ``row["column"]`` and ``dict(row)``.
    SQLAlchemy's ``RowMapping`` supports the latter two but not positional
    indexes, so keep the original Row and present a small Mapping facade.
    """

    def __init__(self, row):
        self._row = row
        self._mapping = row._mapping

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._row[key]
        return self._mapping[key]

    def __iter__(self):
        return iter(self._mapping)

    def __len__(self):
        return len(self._mapping)


class ResultAdapter:
    def __init__(self, result):
        self._result = result
        self.lastrowid = getattr(result, "lastrowid", None)
        # DELETE/UPDATE callers use this to distinguish a real mutation from
        # "resource not found".  Keep the DB-API cursor contract intact.
        self.rowcount = getattr(result, "rowcount", -1)

    def fetchone(self):
        if not self._result.returns_rows:
            return None
        row = self._result.fetchone()
        return RowAdapter(row) if row is not None else None

    def fetchall(self):
        if not self._result.returns_rows:
            return []
        return [RowAdapter(row) for row in self._result.fetchall()]

    def __iter__(self):
        if not self._result.returns_rows:
            return iter(())
        return (RowAdapter(row) for row in self._result)


def _mysql_upsert(sql: str) -> str:
    match = re.search(
        r"\s+ON\s+CONFLICT\s*\([^)]*\)\s+DO\s+UPDATE\s+SET\s+(.+)$",
        sql, flags=re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return sql
    assignments = re.sub(
        r"excluded\.([A-Za-z_][A-Za-z0-9_]*)",
        r"VALUES(\1)", match.group(1), flags=re.IGNORECASE,
    )
    return sql[:match.start()] + " ON DUPLICATE KEY UPDATE " + assignments


def _translate_sql(sql: str, dialect: str) -> str:
    if dialect != "mysql":
        raise RuntimeError("ETF Keep 查询适配器仅支持 MySQL")
    translated = re.sub(
        r"\bINSERT\s+OR\s+IGNORE\s+INTO\b", "INSERT IGNORE INTO",
        sql, flags=re.IGNORECASE,
    )
    translated = _mysql_upsert(translated)
    # `key` is a MySQL reserved word; this table predates the MySQL backend.
    translated = re.sub(
        r"system_config\s*\(\s*key\s*,", "system_config (`key`,",
        translated, flags=re.IGNORECASE,
    )
    translated = re.sub(
        r"\bWHERE\s+key\s*=", "WHERE `key`=", translated, flags=re.IGNORECASE,
    )
    translated = re.sub(
        r"\bSELECT\s+key\s*,\s*value\s+FROM\s+system_config\b",
        "SELECT `key`,value FROM system_config", translated, flags=re.IGNORECASE,
    )
    translated = re.sub(
        r"date\((:p[0-9]+),\s*'-([0-9]+) days'\)",
        r"DATE_SUB(\1, INTERVAL \2 DAY)", translated, flags=re.IGNORECASE,
    )
    translated = re.sub(
        r"date\('now',\s*(:p[0-9]+)\)",
        r"DATE_ADD(CURDATE(), INTERVAL \1 DAY)", translated, flags=re.IGNORECASE,
    )
    return translated


def _bind_qmarks(sql: str, params) -> tuple[str, dict]:
    # A few legacy statements already use SQLAlchemy-style named bindings
    # (for example daily_position_report's ``:date`` payload).  Preserve those
    # bindings instead of treating a dict as an iterable of positional values.
    if isinstance(params, Mapping):
        names = set(re.findall(r"(?<!:):([A-Za-z_][A-Za-z0-9_]*)", sql))
        missing = names - set(params)
        if missing:
            raise ValueError(
                "SQL named parameter mismatch: missing " + ", ".join(sorted(missing))
            )
        return sql, {name: params[name] for name in names}

    values = list(params or ())
    index = 0

    def replace(_match):
        nonlocal index
        name = f"p{index}"
        index += 1
        return f":{name}"

    bound_sql = re.sub(r"\?", replace, sql)
    if index != len(values):
        raise ValueError(f"SQL parameter mismatch: expected {index}, got {len(values)}")
    return bound_sql, {f"p{i}": value for i, value in enumerate(values)}


class ConnectionAdapter:
    def __init__(self, connection):
        self._connection = connection
        self._dialect = connection.dialect.name

    def execute(self, sql, params=()):
        translated, bindings = _bind_qmarks(str(sql), params)
        if self._dialect == "mysql":
            # Legacy date('now', ?) parameters are strings such as '-365 days'.
            for name, value in list(bindings.items()):
                if re.search(rf"date\('now',\s*:{name}\)", translated, re.I):
                    match = re.fullmatch(r"\s*([+-]?\d+)\s+days?\s*", str(value))
                    if match:
                        bindings[name] = int(match.group(1))
        translated = _translate_sql(translated, self._dialect)
        return ResultAdapter(self._connection.execute(text(translated), bindings))


@contextmanager
def get_compat_connection():
    session = current_session()
    if session is not None:
        yield ConnectionAdapter(session.connection())
        return
    with get_engine().begin() as connection:
        yield ConnectionAdapter(connection)
