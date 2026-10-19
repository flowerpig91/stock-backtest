"""Idempotent schema/bootstrap migration for password authentication."""
from __future__ import annotations

import logging
import os
from datetime import datetime

from sqlalchemy import inspect, text

from monitor.database.orm_base import get_engine

logger = logging.getLogger(__name__)


def migrate_password_auth() -> None:
    """Add password fields to an email-only installation and bootstrap admin.

    Existing first user becomes the configured initial account. Other legacy
    email users receive deterministic unique usernames but a random unusable
    password; email-code login remains available for their compatibility.
    """
    from monitor.auth import hash_password

    username = os.getenv("ETF_INITIAL_USERNAME", "admin").strip() or "admin"
    password = os.getenv("ETF_INITIAL_PASSWORD", "admin").strip() or "admin"
    display_name = os.getenv("ETF_INITIAL_DISPLAY_NAME", "管理员").strip() or "管理员"
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    engine = get_engine()

    with engine.begin() as connection:
        inspector = inspect(connection)
        if "users" not in inspector.get_table_names():
            return
        columns = {item["name"] for item in inspector.get_columns("users")}
        if "username" not in columns:
            connection.execute(text(
                "ALTER TABLE users ADD COLUMN username VARCHAR(64) NULL"
            ))
            logger.info("账号迁移：users 增加 username")
        if "password_hash" not in columns:
            connection.execute(text(
                "ALTER TABLE users ADD COLUMN password_hash VARCHAR(255) NULL"
            ))
            logger.info("账号迁移：users 增加 password_hash")

        rows = connection.execute(text(
            "SELECT id,username,password_hash FROM users ORDER BY id"
        )).mappings().all()
        if not rows:
            connection.execute(text(
                "INSERT INTO users(username,email,password_hash,display_name,role,status,created_at) "
                "VALUES(:username,NULL,:password_hash,:display_name,'admin','active',:created_at)"
            ), {
                "username": username,
                "password_hash": hash_password(password),
                "display_name": display_name,
                "created_at": now,
            })
        else:
            for index, row in enumerate(rows):
                updates: dict[str, object] = {"user_id": int(row["id"])}
                assignments: list[str] = []
                if not row.get("username"):
                    updates["username"] = username if index == 0 else f"user_{row['id']}"
                    assignments.append("username=:username")
                if not row.get("password_hash"):
                    # Only the initial account receives the configured password.
                    # Other email-created users continue using email-code login.
                    value = password if index == 0 else os.urandom(32).hex()
                    updates["password_hash"] = hash_password(value)
                    assignments.append("password_hash=:password_hash")
                if assignments:
                    connection.execute(text(
                        f"UPDATE users SET {', '.join(assignments)} WHERE id=:user_id"
                    ), updates)

        inspector = inspect(connection)
        unique_names = {
            item.get("name") for item in inspector.get_unique_constraints("users")
        }
        if "uq_users_username" not in unique_names:
            connection.execute(text(
                "ALTER TABLE users ADD CONSTRAINT uq_users_username UNIQUE (username)"
            ))
        connection.execute(text(
            "ALTER TABLE users MODIFY username VARCHAR(64) NOT NULL, "
            "MODIFY password_hash VARCHAR(255) NOT NULL, "
            "MODIFY email VARCHAR(254) NULL"
        ))
