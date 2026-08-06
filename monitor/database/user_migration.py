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
    "trade_logs": {
        "source": ("VARCHAR(32) NOT NULL DEFAULT 'manual'", "TEXT DEFAULT 'manual'"),
        "source_reference": ("VARCHAR(128) NULL", "TEXT"),
    },
    "portfolio": {
        "position_source": (
            "VARCHAR(32) NOT NULL DEFAULT 'trade_replay'",
            "TEXT DEFAULT 'trade_replay'",
        ),
        "source_as_of": ("VARCHAR(32) NULL", "TEXT"),
        "source_reference": ("VARCHAR(128) NULL", "TEXT"),
    },
    "cash_plan": {
        "monthly_invest_capacity": ("DOUBLE NULL", "REAL"),
        "investment_capacity_source": ("VARCHAR(32) NULL", "TEXT"),
        "capacity_created_at": ("VARCHAR(32) NULL", "TEXT"),
        "capacity_updated_at": ("VARCHAR(32) NULL", "TEXT"),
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

    engine = get_engine()
    dialect = engine.dialect.name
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
    return user_id
