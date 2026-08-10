"""Idempotent bootstrap migration for the first ETF Keep account."""
from __future__ import annotations

import logging
import os
from datetime import datetime

from sqlalchemy import inspect, select, text

from monitor.auth import hash_password
from monitor.database.orm_base import get_engine, session_scope
from monitor.database.orm_models import UserOrm

logger = logging.getLogger(__name__)

PRIVATE_TABLES = (
    "trade_logs", "position_sync_logs", "portfolio", "account_funds",
    "portfolio_snapshots", "asset_allocation", "cash_plan", "strategy_config",
    "investment_plan", "investment_budget", "plan_execution", "dca_checkin",
    "watchlist", "signal_history", "notification_log", "system_config",
)

DOMAIN_COLUMNS = {
    "users": {
        "email": ("VARCHAR(254) NULL", "TEXT"),
        "privacy_policy_version": ("VARCHAR(32) NULL", "TEXT"),
        "privacy_accepted_at": ("VARCHAR(32) NULL", "TEXT"),
    },
    "etf_info": {
        "instrument_id": ("INTEGER NULL", "INTEGER"),
    },
    "etf_catalog": {
        "instrument_id": ("INTEGER NULL", "INTEGER"),
    },
    # 仅用于从旧版本直接升级；迁移完成后该表会被删除。
    "watchlist": {
        "instrument_id": ("INTEGER NULL", "INTEGER"),
    },
    "investment_plan": {
        "instrument_id": ("INTEGER NULL", "INTEGER"),
    },
    "trade_logs": {
        "instrument_id": ("INTEGER NULL", "INTEGER"),
        "source": ("VARCHAR(32) NOT NULL DEFAULT 'manual'", "TEXT DEFAULT 'manual'"),
        "source_reference": ("VARCHAR(128) NULL", "TEXT"),
    },
    "position_sync_logs": {
        "instrument_id": ("INTEGER NULL", "INTEGER"),
    },
    "portfolio": {
        "instrument_id": ("INTEGER NULL", "INTEGER"),
        "position_source": (
            "VARCHAR(32) NOT NULL DEFAULT 'trade_replay'",
            "TEXT DEFAULT 'trade_replay'",
        ),
        "source_as_of": ("VARCHAR(32) NULL", "TEXT"),
        "source_reference": ("VARCHAR(128) NULL", "TEXT"),
    },
    "plan_execution": {
        "instrument_id": ("INTEGER NULL", "INTEGER"),
    },
    "cash_plan": {
        "monthly_invest_capacity": ("DOUBLE NULL", "REAL"),
        "investment_capacity_source": ("VARCHAR(32) NULL", "TEXT"),
        "capacity_created_at": ("VARCHAR(32) NULL", "TEXT"),
        "capacity_updated_at": ("VARCHAR(32) NULL", "TEXT"),
    },
    "notification_preferences": {
        "market_alert_enabled": ("INTEGER NOT NULL DEFAULT 1", "INTEGER DEFAULT 1"),
        "plan_reminder_enabled": ("INTEGER NOT NULL DEFAULT 1", "INTEGER DEFAULT 1"),
        "system_enabled": ("INTEGER NOT NULL DEFAULT 1", "INTEGER DEFAULT 1"),
    },
}


def migrate_initial_user() -> int:
    """Create the initial account, add user_id and claim all legacy rows.

    New installs default to ``admin / admin`` unless ETF_INITIAL_USERNAME and
    ETF_INITIAL_PASSWORD are explicitly configured. Existing password hashes
    are never overwritten during an idempotent startup migration.
    """
    username = os.getenv("ETF_INITIAL_USERNAME", "admin").strip() or "admin"
    password = os.getenv("ETF_INITIAL_PASSWORD", "admin").strip() or "admin"
    display_name = os.getenv("ETF_INITIAL_DISPLAY_NAME", "管理员").strip()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # ORM 已声明新的账号字段，旧库必须先补列，才能安全执行 UserOrm 查询。
    engine = get_engine()
    dialect = engine.dialect.name
    with engine.begin() as connection:
        existing_tables = set(inspect(connection).get_table_names())
        if "users" in existing_tables:
            columns = {
                column["name"] for column in
                inspect(connection).get_columns("users")
            }
            for column, definitions in DOMAIN_COLUMNS["users"].items():
                if column in columns:
                    continue
                definition = definitions[0] if dialect == "mysql" else definitions[1]
                connection.execute(text(
                    f"ALTER TABLE users ADD COLUMN {column} {definition}"
                ))
                logger.info("账号迁移：users 补充 %s", column)

    with session_scope() as session:
        user = session.scalar(select(UserOrm).where(UserOrm.username == username))
        if user is None:
            user = UserOrm(
                username=username, password_hash=hash_password(password),
                display_name=display_name, role="admin", status="active",
                created_at=now,
            )
            session.add(user)
            session.flush()
            logger.info("已创建初始用户：%s", username)
        user_id = int(user.id)

    with engine.begin() as connection:
        existing_tables = set(inspect(connection).get_table_names())
        for table, additions in DOMAIN_COLUMNS.items():
            if table not in existing_tables:
                continue
            columns = {column["name"] for column in inspect(connection).get_columns(table)}
            for column, definitions in additions.items():
                if column in columns:
                    continue
                definition = definitions[0] if dialect == "mysql" else definitions[1]
                connection.execute(text(
                    f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
                ))
                logger.info("领域迁移：%s 补充 %s", table, column)
        if "users" in existing_tables and dialect == "mysql":
            unique_names = {
                item.get("name") for item in
                inspect(connection).get_unique_constraints("users")
            }
            if "uq_users_email" not in unique_names:
                connection.execute(text(
                    "ALTER TABLE users ADD CONSTRAINT uq_users_email UNIQUE (email)"
                ))
                logger.info("账号迁移：users 增加邮箱唯一约束")
        if "user_sessions" in existing_tables:
            session_columns = {
                column["name"]
                for column in inspect(connection).get_columns("user_sessions")
            }
            if "device_id" not in session_columns:
                definition = (
                    "VARCHAR(128) NULL COMMENT '客户端安装实例标识'"
                    if dialect == "mysql" else "TEXT"
                )
                connection.execute(text(
                    f"ALTER TABLE user_sessions ADD COLUMN device_id {definition}"
                ))
        for table in PRIVATE_TABLES:
            if table not in existing_tables:
                continue
            columns = {column["name"] for column in inspect(connection).get_columns(table)}
            if "user_id" not in columns:
                definition = (
                    f"INTEGER NOT NULL DEFAULT {user_id} COMMENT '所属用户ID'"
                    if dialect == "mysql" else f"INTEGER NOT NULL DEFAULT {user_id}"
                )
                connection.execute(text(f"ALTER TABLE {table} ADD COLUMN user_id {definition}"))
                logger.info("用户迁移：%s 补充 user_id", table)
            connection.execute(text(
                f"UPDATE {table} SET user_id=:user_id WHERE user_id IS NULL"
            ), {"user_id": user_id})
            if dialect == "mysql":
                # Phase 1 only exposes the initial account. Existing business
                # writes do not yet pass user_id explicitly, so retain safe
                # ownership until repository-level multi-user isolation lands.
                connection.execute(text(
                    f"ALTER TABLE {table} MODIFY user_id INTEGER NOT NULL "
                    f"DEFAULT {user_id} COMMENT '所属用户ID'"
                ))
        _backfill_instrument_ids(connection, existing_tables, now)
        _migrate_user_watchlist(connection, existing_tables, now)
        # region 是跟踪资产地域，不是上市市场。历史 us 统一归为海外资产；
        # ETF 仍然是在沪深交易所、以人民币交易的境内上市 ETF。
        for table in ("watchlist", "etf_catalog"):
            if table not in existing_tables:
                continue
            columns = {
                column["name"] for column in inspect(connection).get_columns(table)
            }
            if "region" in columns:
                connection.execute(text(
                    f"UPDATE {table} SET region='overseas' "
                    "WHERE LOWER(COALESCE(region, '')) "
                    "IN ('us', 'usa', 'global', '美国资产')"
                ))
        if dialect == "mysql":
            for table in ("watchlist", "investment_plan", "portfolio"):
                if table not in existing_tables:
                    continue
                primary = inspect(connection).get_pk_constraint(table)
                columns = primary.get("constrained_columns") or []
                if columns == ["code"]:
                    connection.execute(text(
                        f"ALTER TABLE {table} DROP PRIMARY KEY, "
                        "ADD PRIMARY KEY (user_id, code)"
                    ))
                    logger.info("用户迁移：%s 主键升级为 (user_id, code)", table)
            unique_upgrades = (
                ("portfolio_snapshots", "uq_snapshot_date",
                 "uq_snapshot_user_date", "user_id, date"),
                ("investment_budget", "period",
                 "uq_budget_user_period", "user_id, period"),
            )
            for table, old_name, new_name, columns in unique_upgrades:
                if table not in existing_tables:
                    continue
                unique_names = {
                    item.get("name") for item in
                    inspect(connection).get_unique_constraints(table)
                }
                if old_name in unique_names:
                    connection.execute(text(
                        f"ALTER TABLE {table} DROP INDEX {old_name}, "
                        f"ADD CONSTRAINT {new_name} UNIQUE ({columns})"
                    ))
                    logger.info("用户迁移：%s 唯一约束升级为 (%s)", table, columns)
            _upgrade_instrument_unique_constraints(connection, existing_tables)
        _drop_legacy_watchlist(connection, existing_tables)
    return user_id


INSTRUMENT_LINK_TABLES = (
    "etf_info", "etf_catalog", "watchlist", "investment_plan",
    "trade_logs", "position_sync_logs", "portfolio", "plan_execution",
)


def _backfill_instrument_ids(connection, existing_tables: set[str], now: str) -> None:
    """Create missing CN ETF instruments and backfill every transitional relation."""
    if "instrument" not in existing_tables:
        return
    codes: set[str] = set()
    for table in INSTRUMENT_LINK_TABLES:
        if table not in existing_tables:
            continue
        columns = {c["name"] for c in inspect(connection).get_columns(table)}
        if not {"code", "instrument_id"}.issubset(columns):
            continue
        codes.update(str(value).strip() for value in connection.execute(text(
            f"SELECT DISTINCT code FROM {table} "
            "WHERE code IS NOT NULL AND code<>''"
        )).scalars().all())
    for code in sorted(filter(None, codes)):
        name = None
        if "etf_catalog" in existing_tables:
            name = connection.execute(text(
                "SELECT name FROM etf_catalog WHERE code=:code LIMIT 1"
            ), {"code": code}).scalar_one_or_none()
        if not name and "etf_info" in existing_tables:
            name = connection.execute(text(
                "SELECT name FROM etf_info WHERE code=:code LIMIT 1"
            ), {"code": code}).scalar_one_or_none()
        exchange = "SH" if code.startswith(("5", "6")) else "SZ"
        connection.execute(text(
            "INSERT IGNORE INTO instrument("
            "market,exchange,symbol,name,instrument_type,currency,timezone,status,created_at) "
            "VALUES('CN',:exchange,:symbol,:name,'etf','CNY',"
            "'Asia/Shanghai','active',:created_at)"
        ), {"exchange": exchange, "symbol": code,
            "name": name or code, "created_at": now})
        instrument_id = connection.execute(text(
            "SELECT instrument_id FROM instrument "
            "WHERE market='CN' AND exchange=:exchange AND symbol=:symbol LIMIT 1"
        ), {"exchange": exchange, "symbol": code}).scalar_one()
        for table in INSTRUMENT_LINK_TABLES:
            if table in existing_tables:
                columns = {c["name"] for c in inspect(connection).get_columns(table)}
                if {"code", "instrument_id"}.issubset(columns):
                    connection.execute(text(
                        f"UPDATE {table} SET instrument_id=:instrument_id "
                        "WHERE code=:code AND instrument_id IS NULL"
                    ), {"instrument_id": instrument_id, "code": code})
        if "instrument_provider_symbol" in existing_tables:
            prefix = "sh" if exchange == "SH" else "sz"
            connection.execute(text(
                "INSERT IGNORE INTO instrument_provider_symbol("
                "instrument_id,provider,provider_symbol,created_at) "
                "VALUES(:instrument_id,'baostock',:symbol,:created_at)"
            ), {"instrument_id": instrument_id,
                "symbol": f"{prefix}.{code}", "created_at": now})
            connection.execute(text(
                "INSERT IGNORE INTO instrument_provider_symbol("
                "instrument_id,provider,provider_symbol,created_at) "
                "VALUES(:instrument_id,'akshare',:symbol,:created_at)"
            ), {"instrument_id": instrument_id,
                "symbol": code, "created_at": now})


def _migrate_user_watchlist(connection, existing_tables: set[str], now: str) -> None:
    """幂等迁移旧关注关系；重复启动不得重新激活已取消的关注。"""
    if not {"watchlist", "user_watchlist"}.issubset(existing_tables):
        return
    columns = {c["name"] for c in inspect(connection).get_columns("watchlist")}
    if not {"user_id", "instrument_id"}.issubset(columns):
        return
    connection.execute(text(
        "INSERT IGNORE INTO user_watchlist("
        "user_id,instrument_id,status,created_at,updated_at) "
        "SELECT user_id,instrument_id,'active',:now,:now FROM watchlist "
        "WHERE user_id IS NOT NULL AND instrument_id IS NOT NULL"
    ), {"now": now})


def _upgrade_instrument_unique_constraints(connection,
                                           existing_tables: set[str]) -> None:
    definitions = {
        "etf_info": ("uq_etf_info_instrument", "instrument_id"),
        "etf_catalog": ("uq_etf_catalog_instrument", "instrument_id"),
        "investment_plan": ("uq_plan_user_instrument", "user_id, instrument_id"),
        "portfolio": ("uq_portfolio_user_instrument", "user_id, instrument_id"),
        "plan_execution": (
            "uq_execution_user_instrument_date",
            "user_id, instrument_id, scheduled_date",
        ),
    }
    for table, (name, columns) in definitions.items():
        if table not in existing_tables:
            continue
        existing = {
            item.get("name") for item in
            inspect(connection).get_unique_constraints(table)
        }
        if table == "plan_execution":
            for old in ("uq_execution_code_date", "uq_execution_user_code_date"):
                if old in existing:
                    connection.execute(text(
                        f"ALTER TABLE {table} DROP INDEX {old}"
                    ))
        existing = {
            item.get("name") for item in
            inspect(connection).get_unique_constraints(table)
        }
        if name not in existing:
            connection.execute(text(
                f"ALTER TABLE {table} ADD CONSTRAINT {name} UNIQUE ({columns})"
            ))


def _drop_legacy_watchlist(connection, existing_tables: set[str]) -> None:
    """Phase 4：历史关系复制成功后删除旧关注表。"""
    if "watchlist" in existing_tables and "user_watchlist" in existing_tables:
        connection.execute(text("DROP TABLE watchlist"))
        logger.info("Phase 4：旧 watchlist 表已删除")
