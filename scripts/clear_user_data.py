#!/usr/bin/env python3
"""清空测试用户及其全部私有数据，保留公共市场和平台数据。

默认仅预览：
  python scripts/clear_user_data.py --all-users
  python scripts/clear_user_data.py --email test@example.com

确认执行：
  python scripts/clear_user_data.py --all-users --execute --confirm CLEAR_ALL
  python scripts/clear_user_data.py --email test@example.com --execute --confirm CLEAR
  python scripts/clear_user_data.py --user-id 12 --execute --confirm CLEAR
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import inspect, text

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from monitor.database.orm_base import get_engine  # noqa: E402


DIRECT_USER_TABLES = (
    "notification_preferences",
    "user_devices",
    "user_sessions",
    "notification_log",
    "notification_message",
    "dashboard_snapshot",
    "user_decision_snapshot",
    "portfolio_snapshots",
    "position",
    "position_adjustment",
    "account_funds",
    "trade_logs",
    "plan_execution",
    "investment_budget",
    "investment_plan",
    "cash_plan",
    "user_watchlist",
    "user_portfolios",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="清空测试用户账号及其业务数据，保留公共 ETF/行情和平台配置。")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--user-id", type=int, help="目标 users.id")
    target.add_argument("--email", help="目标用户邮箱（精确匹配）")
    target.add_argument(
        "--all-users", action="store_true",
        help="清空全部用户账号及其私有业务数据，但保留公共数据",
    )
    parser.add_argument("--execute", action="store_true", help="真正执行删除；默认仅预览")
    parser.add_argument(
        "--confirm",
        help="执行单用户清理传 CLEAR；清理全部用户传 CLEAR_ALL",
    )
    return parser.parse_args()


def resolve_user(connection, user_id: int | None, email: str | None):
    if user_id is not None:
        return connection.execute(text(
            "SELECT id,email,status FROM users WHERE id=:value LIMIT 1"
        ), {"value": user_id}).mappings().first()
    return connection.execute(text(
        "SELECT id,email,status FROM users WHERE email=:value LIMIT 1"
    ), {"value": email}).mappings().first()


def resolve_users(connection, args: argparse.Namespace) -> list[dict]:
    if args.all_users:
        return list(connection.execute(text(
            "SELECT id,email,status FROM users ORDER BY id"
        )).mappings().all())
    user = resolve_user(connection, args.user_id, args.email)
    return [dict(user)] if user is not None else []


def existing_tables(connection) -> set[str]:
    return set(inspect(connection).get_table_names())


def count_rows(connection, table: str, user_id: int) -> int:
    return int(connection.execute(text(
        f"SELECT COUNT(*) FROM `{table}` WHERE user_id=:user_id"
    ), {"user_id": user_id}).scalar_one())


def preview(connection, tables: set[str], user_id: int) -> dict[str, int]:
    counts: dict[str, int] = {}
    if "notification_delivery" in tables and "notification_message" in tables:
        counts["notification_delivery"] = int(connection.execute(text(
            "SELECT COUNT(*) FROM notification_delivery d "
            "JOIN notification_message m ON m.id=d.notification_id "
            "WHERE m.user_id=:user_id"
        ), {"user_id": user_id}).scalar_one())
    if "portfolio_allocations" in tables and "user_portfolios" in tables:
        counts["portfolio_allocations"] = int(connection.execute(text(
            "SELECT COUNT(*) FROM portfolio_allocations a "
            "JOIN user_portfolios p ON p.id=a.portfolio_id "
            "WHERE p.user_id=:user_id"
        ), {"user_id": user_id}).scalar_one())
    for table in DIRECT_USER_TABLES:
        if table in tables:
            counts[table] = count_rows(connection, table, user_id)
    if "market_data_sync_job" in tables:
        counts["market_data_sync_job.requested_by_user"] = int(
            connection.execute(text(
                "SELECT COUNT(*) FROM market_data_sync_job "
                "WHERE requested_by_user_id=:user_id"
            ), {"user_id": user_id}).scalar_one())
    return counts


def clear(connection, tables: set[str], user_id: int) -> None:
    if "notification_delivery" in tables and "notification_message" in tables:
        connection.execute(text(
            "DELETE d FROM notification_delivery d "
            "JOIN notification_message m ON m.id=d.notification_id "
            "WHERE m.user_id=:user_id"
        ), {"user_id": user_id})
    if "portfolio_allocations" in tables and "user_portfolios" in tables:
        connection.execute(text(
            "DELETE a FROM portfolio_allocations a "
            "JOIN user_portfolios p ON p.id=a.portfolio_id "
            "WHERE p.user_id=:user_id"
        ), {"user_id": user_id})
    for table in DIRECT_USER_TABLES:
        if table in tables:
            connection.execute(text(
                f"DELETE FROM `{table}` WHERE user_id=:user_id"
            ), {"user_id": user_id})
    if "market_data_sync_job" in tables:
        connection.execute(text(
            "UPDATE market_data_sync_job SET requested_by_user_id=NULL "
            "WHERE requested_by_user_id=:user_id"
        ), {"user_id": user_id})
    # 用户表最后删除，确保所有显式或逻辑上的子记录已经清理。
    connection.execute(text(
        "DELETE FROM users WHERE id=:user_id"
    ), {"user_id": user_id})


def main() -> int:
    args = parse_args()
    required_confirmation = "CLEAR_ALL" if args.all_users else "CLEAR"
    if args.execute and args.confirm != required_confirmation:
        print(
            "拒绝执行：当前目标要求同时传入 "
            f"--execute --confirm {required_confirmation}。"
        )
        return 2

    engine = get_engine()
    with engine.begin() as connection:
        users = resolve_users(connection, args)
        if not users:
            print("没有找到目标用户，未执行任何操作。")
            return 1
        tables = existing_tables(connection)
        totals: dict[str, int] = {}
        print(f"目标账号数量：{len(users)}")
        for user in users:
            user_id = int(user["id"])
            counts = preview(connection, tables, user_id)
            print(
                f"用户 id={user_id} email={user['email']} "
                f"status={user['status']}：{sum(counts.values())} 条关联数据"
            )
            for table, count in counts.items():
                totals[table] = totals.get(table, 0) + count
        print("汇总（users 账号将删除，公共 ETF/行情和平台配置保留）：")
        for table, count in totals.items():
            print(f"  {table}: {count}")
        if not args.execute:
            print(
                "预览完成，未删除数据。确认后追加："
                f"--execute --confirm {required_confirmation}"
            )
            return 0
        for user in users:
            clear(connection, tables, int(user["id"]))
        remaining_private = sum(
            sum(preview(connection, tables, int(user["id"])).values())
            for user in users
        )
        remaining_users = sum(
            int(connection.execute(text(
                "SELECT COUNT(*) FROM users WHERE id=:user_id"
            ), {"user_id": int(user["id"])}).scalar_one())
            for user in users
        )
        if remaining_private or remaining_users:
            raise RuntimeError(
                "清理后仍发现 "
                f"{remaining_private} 条用户关联数据、{remaining_users} 个用户账号，"
                "事务已回滚"
            )
        print(
            f"清理完成，共处理 {len(users)} 个账号。"
            "用户账号和私有数据已删除，公共市场与平台数据已保留。"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
