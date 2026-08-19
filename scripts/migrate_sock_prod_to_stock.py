#!/usr/bin/env python3
"""把本地旧模型 `sock-prod` 升级迁移到当前模型 `stock`。

默认仅做只读预检：
    python scripts/migrate_sock_prod_to_stock.py

确认执行（会先把现有 stock 完整复制到时间戳备份 schema）：
    python scripts/migrate_sock_prod_to_stock.py \
        --execute --confirm MIGRATE_SOCK_PROD_TO_STOCK

安全约束：
- 源库名必须精确为 sock-prod，且全程只读；
- 目标库名必须精确为 stock；
- 不接受自定义任意库名，避免误操作线上库；
- 不复制旧密码、refresh token 或 APNS device token。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import create_engine, inspect, text

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from monitor.config import DATABASE_URL_CONFIG  # noqa: E402


SOURCE_DB = "sock-prod"
TARGET_DB = "stock"
CONFIRMATION = "MIGRATE_SOCK_PROD_TO_STOCK"
LEGACY_TABLES = {
    "asset_allocation", "dca_checkin", "etf_info", "etf_price_history",
    "portfolio", "position_sync_logs", "watchlist",
}

DIRECT_COPY_TABLES = (
    "benchmark_catalog",
    "daily_position_report",
    "dashboard_snapshot",
    "etf_opportunity_snapshot",
    "investment_budget",
    "market_state_daily",
    "notification_log",
    "notification_preferences",
    "overnight_reference",
    "portfolio_snapshots",
    "premium_history",
    "qdii_premium_thresholds",
    "range_metrics",
    "signal_history",
    "strategy_config",
    "system_config",
    "user_decision_snapshot",
    "account_funds",
    "cash_plan",
    "user_portfolios",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="将本地 sock-prod 旧模型升级迁移到 stock 当前模型。")
    parser.add_argument("--execute", action="store_true", help="执行迁移；默认只预检")
    parser.add_argument("--confirm", help=f"执行时必须为 {CONFIRMATION}")
    return parser.parse_args()


def admin_url() -> str:
    """沿用本机开发连接的主机和凭据，但不预选数据库。"""
    parsed = urlsplit(DATABASE_URL_CONFIG)
    if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError("拒绝执行：迁移脚本只允许连接本机 MySQL")
    return urlunsplit((parsed.scheme, parsed.netloc, "/", parsed.query, parsed.fragment))


def q(name: str) -> str:
    if name not in {SOURCE_DB, TARGET_DB} and not re.fullmatch(
            r"stock_backup_pre_sock_migration_\d{8}_\d{6}", name):
        raise ValueError(f"非法数据库名：{name}")
    return f"`{name}`"


def table_names(connection, database: str) -> list[str]:
    return sorted(row[0] for row in connection.execute(text(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema=:database AND table_type='BASE TABLE'"
    ), {"database": database}))


def columns(connection, database: str, table: str) -> list[str]:
    return [row[0] for row in connection.execute(text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema=:database AND table_name=:table "
        "ORDER BY ordinal_position"
    ), {"database": database, "table": table})]


def row_count(connection, database: str, table: str) -> int:
    return int(connection.exec_driver_sql(
        f"SELECT COUNT(*) FROM {q(database)}.`{table}`").scalar_one())


def preview(connection) -> dict:
    databases = {row[0] for row in connection.execute(text("SHOW DATABASES"))}
    missing = {SOURCE_DB, TARGET_DB} - databases
    if missing:
        raise RuntimeError(f"缺少数据库：{', '.join(sorted(missing))}")
    source_tables = set(table_names(connection, SOURCE_DB))
    target_tables = set(table_names(connection, TARGET_DB))
    if not LEGACY_TABLES.issubset(source_tables):
        raise RuntimeError("sock-prod 不符合预期旧模型，拒绝迁移")
    if LEGACY_TABLES & target_tables:
        raise RuntimeError("stock 仍含旧模型表，拒绝覆盖")
    required_target = {
        "instrument", "user_watchlist", "investment_plan", "plan_execution",
        "trade_logs", "position", "position_adjustment", "users",
    }
    if not required_target.issubset(target_tables):
        raise RuntimeError("stock 不是当前收敛模型，拒绝迁移")

    source_counts = {t: row_count(connection, SOURCE_DB, t) for t in source_tables}
    target_counts = {t: row_count(connection, TARGET_DB, t) for t in target_tables}
    bad_execution = int(connection.exec_driver_sql(
        f"SELECT COUNT(*) FROM {q(SOURCE_DB)}.plan_execution e "
        f"LEFT JOIN {q(SOURCE_DB)}.investment_plan p "
        "ON p.user_id=e.user_id AND p.code=e.code WHERE p.code IS NULL"
    ).scalar_one())
    bad_trade = int(connection.exec_driver_sql(
        f"SELECT COUNT(*) FROM {q(SOURCE_DB)}.trade_logs t "
        f"LEFT JOIN {q(SOURCE_DB)}.plan_execution e ON e.id=t.plan_execution_id "
        "WHERE t.plan_execution_id IS NOT NULL AND "
        "(e.id IS NULL OR e.user_id<>t.user_id OR e.code<>t.code)"
    ).scalar_one())
    if bad_execution or bad_trade:
        raise RuntimeError(
            f"源库关联异常：无法匹配计划的执行={bad_execution}，"
            f"错误执行关联交易={bad_trade}")
    return {
        "source_tables": len(source_tables),
        "target_tables": len(target_tables),
        "source_rows": sum(source_counts.values()),
        "target_rows": sum(target_counts.values()),
        "source_counts": source_counts,
        "target_counts": target_counts,
    }


def backup_target(connection) -> str:
    backup = "stock_backup_pre_sock_migration_" + datetime.now().strftime("%Y%m%d_%H%M%S")
    connection.exec_driver_sql(
        f"CREATE DATABASE {q(backup)} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
    connection.exec_driver_sql("SET FOREIGN_KEY_CHECKS=0")
    try:
        for table in table_names(connection, TARGET_DB):
            connection.exec_driver_sql(
                f"CREATE TABLE {q(backup)}.`{table}` LIKE {q(TARGET_DB)}.`{table}`")
            connection.exec_driver_sql(
                f"INSERT INTO {q(backup)}.`{table}` SELECT * FROM {q(TARGET_DB)}.`{table}`")
    finally:
        connection.exec_driver_sql("SET FOREIGN_KEY_CHECKS=1")
    return backup


def clear_target(connection) -> None:
    connection.exec_driver_sql("SET FOREIGN_KEY_CHECKS=0")
    try:
        for table in table_names(connection, TARGET_DB):
            connection.exec_driver_sql(f"TRUNCATE TABLE {q(TARGET_DB)}.`{table}`")
    finally:
        connection.exec_driver_sql("SET FOREIGN_KEY_CHECKS=1")


def copy_common_columns(connection, table: str) -> int:
    source = set(columns(connection, SOURCE_DB, table))
    target = columns(connection, TARGET_DB, table)
    common = [column for column in target if column in source]
    if not common:
        return 0
    names = ",".join(f"`{name}`" for name in common)
    result = connection.exec_driver_sql(
        f"INSERT INTO {q(TARGET_DB)}.`{table}` ({names}) "
        f"SELECT {names} FROM {q(SOURCE_DB)}.`{table}`")
    return int(result.rowcount or 0)


def normalized_email(username: str, user_id: int) -> str:
    value = (username or "").strip().lower()
    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        return value[:254]
    slug = re.sub(r"[^a-z0-9._-]+", "-", value).strip("-.") or f"user-{user_id}"
    return f"{slug[:220]}@invalid.local"


def market_identity(value: str | None, code: str) -> tuple[str, str, str]:
    raw = (value or "CN").strip().upper()
    if raw in {"CN", "A股", "中国", "CHINA"}:
        return "CN", ("SH" if code.startswith(("5", "6")) else "SZ"), "Asia/Shanghai"
    if raw in {"HK", "港股", "HONGKONG", "HONG KONG"}:
        return "HK", "HKEX", "Asia/Hong_Kong"
    return "US", "US", "America/New_York"


def migrate_users(connection) -> int:
    rows = connection.exec_driver_sql(
        f"SELECT id,username,display_name,role,status,created_at,updated_at "
        f"FROM {q(SOURCE_DB)}.users ORDER BY id").mappings()
    count = 0
    for row in rows:
        connection.exec_driver_sql(
            f"INSERT INTO {q(TARGET_DB)}.users "
            "(id,email,display_name,avatar_url,role,status,created_at,updated_at,"
            "privacy_policy_version,privacy_accepted_at,deleted_at) "
            "VALUES (%s,%s,%s,NULL,%s,%s,%s,%s,NULL,NULL,NULL)",
            (row["id"], normalized_email(row["username"], row["id"]),
             row["display_name"] or f"投资者{row['id']:04d}", row["role"],
             row["status"], row["created_at"], row["updated_at"]),
        )
        count += 1
    return count


def migrate_instruments(connection) -> dict[str, int]:
    rows = connection.exec_driver_sql(
        f"SELECT e.*,i.name AS info_name,i.market AS info_market,"
        "i.type AS info_type,i.index_name AS info_index_name,"
        "i.currency AS info_currency,i.is_qdii AS info_is_qdii "
        f"FROM {q(SOURCE_DB)}.etf_catalog e LEFT JOIN {q(SOURCE_DB)}.etf_info i "
        "ON i.code=e.code ORDER BY e.code").mappings()
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    mapping: dict[str, int] = {}
    for row in rows:
        code = str(row["code"]).upper()
        market, exchange, timezone = market_identity(
            row["market"] or row["info_market"], code)
        name = row["name"] or row["info_name"] or code
        currency = row["currency"] or row["info_currency"] or ("CNY" if market == "CN" else None)
        result = connection.exec_driver_sql(
            f"INSERT INTO {q(TARGET_DB)}.instrument "
            "(market,exchange,symbol,name,instrument_type,currency,timezone,status,created_at,updated_at) "
            "VALUES (%s,%s,%s,%s,'etf',%s,%s,'active',%s,%s)",
            (market, exchange, code, name, currency, timezone,
             row["created_at"] or now, row["updated_at"]),
        )
        instrument_id = int(result.lastrowid)
        mapping[code] = instrument_id
        connection.exec_driver_sql(
            f"INSERT INTO {q(TARGET_DB)}.etf_catalog "
            "(code,instrument_id,name,benchmark_id,index_name,market,region,type,currency,"
            "is_qdii,enabled,search_keywords,created_at,updated_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (code, instrument_id, name, row["benchmark_id"],
             row["index_name"] or row["info_index_name"], market, row["region"],
             row["type"] or row["info_type"], currency,
             row["is_qdii"] if row["is_qdii"] is not None else row["info_is_qdii"],
             row["enabled"], row["search_keywords"], row["created_at"] or now,
             row["updated_at"]),
        )
        providers = [("akshare", code)] if market == "CN" else [("yfinance", code)]
        if market == "CN":
            prefix = "sh" if exchange == "SH" else "sz"
            providers.append(("baostock", f"{prefix}.{code}"))
        for provider, provider_symbol in providers:
            connection.exec_driver_sql(
                f"INSERT INTO {q(TARGET_DB)}.instrument_provider_symbol "
                "(instrument_id,provider,provider_symbol,metadata_json,created_at,updated_at) "
                "VALUES (%s,%s,%s,NULL,%s,NULL)",
                (instrument_id, provider, provider_symbol, now),
            )
    return mapping


def migrate_plans(connection, instruments: dict[str, int]) -> dict[tuple[int, str], int]:
    rows = connection.exec_driver_sql(
        f"SELECT * FROM {q(SOURCE_DB)}.investment_plan ORDER BY user_id,code").mappings()
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    mapping: dict[tuple[int, str], int] = {}
    for row in rows:
        code = row["code"]
        execute_rule = json.dumps({
            "frequency": row["frequency"], "weekday": row["weekday"],
            "start_date": row["start_date"],
        }, ensure_ascii=False)
        boost_rule = json.dumps({
            "enabled": float(row["boost_ratio"] or 1) > 1,
            "max_multiplier": float(row["boost_ratio"] or 1),
        }, ensure_ascii=False)
        status = {"disabled": "ended"}.get(row["status"], row["status"])
        if status not in {"active", "paused", "ended"}:
            status = "ended"
        result = connection.exec_driver_sql(
            f"INSERT INTO {q(TARGET_DB)}.investment_plan "
            "(user_id,instrument_id,code,amount,frequency,execute_rule,boost_rule,status,created_at,updated_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (row["user_id"], instruments[code], code, row["normal_amount"],
             row["frequency"], execute_rule, boost_rule, status,
             row["start_date"] or now, now),
        )
        mapping[(int(row["user_id"]), code)] = int(result.lastrowid)
    return mapping


def migrate_executions(connection, instruments: dict[str, int],
                       plans: dict[tuple[int, str], int]) -> int:
    source_columns = columns(connection, SOURCE_DB, "plan_execution")
    target_columns = columns(connection, TARGET_DB, "plan_execution")
    common = [c for c in target_columns if c in source_columns]
    rows = connection.exec_driver_sql(
        f"SELECT * FROM {q(SOURCE_DB)}.plan_execution ORDER BY id").mappings()
    count = 0
    for row in rows:
        data = {column: row[column] for column in common}
        data["plan_id"] = plans[(int(row["user_id"]), row["code"])]
        data["instrument_id"] = instruments[row["code"]]
        names = list(data)
        placeholders = ",".join(["%s"] * len(names))
        connection.exec_driver_sql(
            f"INSERT INTO {q(TARGET_DB)}.plan_execution "
            f"({','.join(f'`{n}`' for n in names)}) VALUES ({placeholders})",
            tuple(data[name] for name in names),
        )
        count += 1
    return count


def merge_checkins(connection, instruments: dict[str, int],
                   plans: dict[tuple[int, str], int]) -> int:
    status_map = {"DONE": "completed", "SKIP": "skipped", "UNKNOWN": "not_started"}
    rows = connection.exec_driver_sql(
        f"SELECT * FROM {q(SOURCE_DB)}.dca_checkin ORDER BY id").mappings()
    count = 0
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    for row in rows:
        plan_id = plans[(int(row["user_id"]), row["code"])]
        status = status_map.get(row["status"], "not_started")
        existing = connection.exec_driver_sql(
            f"SELECT id FROM {q(TARGET_DB)}.plan_execution "
            "WHERE plan_id=%s AND scheduled_date=%s LIMIT 1",
            (plan_id, row["date"]),
        ).scalar()
        note = f"旧打卡 #{row['id']}：{row['note'] or ''}".strip()
        if existing:
            connection.exec_driver_sql(
                f"UPDATE {q(TARGET_DB)}.plan_execution SET status=%s,"
                "lifecycle_status='finished',execution_note=%s,updated_at=%s WHERE id=%s",
                (status, note, now, existing),
            )
        else:
            amount = connection.exec_driver_sql(
                f"SELECT amount FROM {q(TARGET_DB)}.investment_plan WHERE id=%s",
                (plan_id,),
            ).scalar_one()
            connection.exec_driver_sql(
                f"INSERT INTO {q(TARGET_DB)}.plan_execution "
                "(plan_id,user_id,instrument_id,code,scheduled_date,window_end,planned_amount,"
                "suggested_amount,action,status,lifecycle_status,actual_amount,execution_note,"
                "created_at,updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,0,'legacy_checkin',"
                "%s,'finished',0,%s,%s,%s)",
                (plan_id, row["user_id"], instruments[row["code"]], row["code"],
                 row["date"], row["date"], amount, status, note, now, now),
            )
        count += 1
    return count


def migrate_trades(connection, instruments: dict[str, int]) -> int:
    source_columns = columns(connection, SOURCE_DB, "trade_logs")
    target_columns = columns(connection, TARGET_DB, "trade_logs")
    common = [c for c in target_columns if c in source_columns]
    rows = connection.exec_driver_sql(
        f"SELECT * FROM {q(SOURCE_DB)}.trade_logs ORDER BY id").mappings()
    count = 0
    for row in rows:
        data = {column: row[column] for column in common}
        data["instrument_id"] = instruments[row["code"]]
        names = list(data)
        connection.exec_driver_sql(
            f"INSERT INTO {q(TARGET_DB)}.trade_logs "
            f"({','.join(f'`{n}`' for n in names)}) VALUES "
            f"({','.join(['%s'] * len(names))})",
            tuple(data[name] for name in names),
        )
        count += 1
    return count


def reconcile_traded_executions(connection) -> int:
    """按当前结算口径修复旧库中已有真实买入却仍 pending 的执行实例。

    suggested_amount=0 表示旧规则没有给出增强金额，并不应抹掉基础计划金额；
    因此与当前 completion_target() 一致，回退 planned_amount 作为完成目标。
    只处理实际存在关联买入的实例，不改写 skipped/waited 等显式状态，也不修改
    已冻结的历史建议金额和建议原因。
    """
    result = connection.exec_driver_sql(
        f"UPDATE {q(TARGET_DB)}.plan_execution e JOIN ("
        f"SELECT plan_execution_id,ROUND(SUM(net_amount),2) actual "
        f"FROM {q(TARGET_DB)}.trade_logs WHERE action='buy' "
        "AND execution_type IN ('scheduled_dca','enhanced_dca') "
        "AND plan_execution_id IS NOT NULL GROUP BY plan_execution_id"
        ") t ON t.plan_execution_id=e.id SET e.actual_amount=t.actual,"
        "e.status=CASE WHEN e.status IN ('waited','skipped') THEN e.status "
        "WHEN t.actual>=0.9*CASE WHEN e.suggested_amount>0 "
        "THEN e.suggested_amount ELSE e.planned_amount END THEN 'completed' "
        "ELSE e.status END,e.updated_at=%s",
        (datetime.now().astimezone().isoformat(timespec="seconds"),),
    )
    return int(result.rowcount or 0)


def migrate_watchlist(connection, instruments: dict[str, int]) -> int:
    rows = connection.exec_driver_sql(
        f"SELECT * FROM {q(SOURCE_DB)}.watchlist ORDER BY user_id,code").mappings()
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    count = 0
    for row in rows:
        connection.exec_driver_sql(
            f"INSERT INTO {q(TARGET_DB)}.user_watchlist "
            "(user_id,instrument_id,status,created_at,updated_at,deleted_at) "
            "VALUES (%s,%s,'active',%s,%s,NULL)",
            (row["user_id"], instruments[row["code"]], now, now),
        )
        count += 1
    return count


def migrate_allocations(connection) -> int:
    portfolios = {
        int(row["user_id"]): int(row["id"])
        for row in connection.exec_driver_sql(
            f"SELECT id,user_id FROM {q(TARGET_DB)}.user_portfolios "
            "WHERE is_default=1 ORDER BY id").mappings()
    }
    rows = list(connection.exec_driver_sql(
        f"SELECT * FROM {q(SOURCE_DB)}.asset_allocation ORDER BY user_id,code"
    ).mappings())
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    totals: dict[int, float] = {}
    count = 0
    for row in rows:
        user_id = int(row["user_id"])
        connection.exec_driver_sql(
            f"INSERT INTO {q(TARGET_DB)}.portfolio_allocations "
            "(portfolio_id,asset_type,asset_key,target_weight,min_weight,max_weight,status,"
            "created_at,updated_at) VALUES (%s,'etf',%s,%s,%s,%s,'active',%s,NULL)",
            (portfolios[user_id], row["code"], row["target_weight"],
             row["min_weight"], row["max_weight"], now),
        )
        totals[user_id] = totals.get(user_id, 0.0) + float(row["target_weight"] or 0)
        count += 1
    for user_id, total in totals.items():
        cash_weight = max(0.0, round(1.0 - total, 10))
        if total > 1.000001:
            raise RuntimeError(f"用户 {user_id} 资产目标合计超过 100%")
        connection.exec_driver_sql(
            f"INSERT INTO {q(TARGET_DB)}.portfolio_allocations "
            "(portfolio_id,asset_type,asset_key,target_weight,min_weight,max_weight,status,"
            "created_at,updated_at) VALUES (%s,'cash','cash',%s,NULL,NULL,'active',%s,NULL)",
            (portfolios[user_id], cash_weight, now),
        )
        count += 1
    return count


def migrate_positions(connection, instruments: dict[str, int]) -> tuple[int, int]:
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    adjustment_count = 0
    for row in connection.exec_driver_sql(
            f"SELECT * FROM {q(SOURCE_DB)}.position_sync_logs ORDER BY id").mappings():
        connection.exec_driver_sql(
            f"INSERT INTO {q(TARGET_DB)}.position_adjustment "
            "(id,user_id,instrument_id,effective_date,code,shares,avg_cost,source,"
            "source_reference,note,created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (row["id"], row["user_id"], instruments[row["code"]], row["date"],
             row["code"], row["shares"], row["avg_cost"], row["source"],
             f"legacy_position_sync:{row['id']}", row["note"], now),
        )
        adjustment_count += 1
    position_count = 0
    for row in connection.exec_driver_sql(
            f"SELECT * FROM {q(SOURCE_DB)}.portfolio ORDER BY user_id,code").mappings():
        connection.exec_driver_sql(
            f"INSERT INTO {q(TARGET_DB)}.position "
            "(user_id,instrument_id,code,shares,avg_cost,market_value,cost_method,updated_at,"
            "position_source,source_as_of,source_reference) "
            "VALUES (%s,%s,%s,%s,%s,NULL,%s,%s,%s,%s,%s)",
            (row["user_id"], instruments[row["code"]], row["code"], row["shares"],
             row["avg_cost"], row["cost_method"], row["updated_at"],
             row["position_source"], row["source_as_of"], row["source_reference"]),
        )
        position_count += 1
    return adjustment_count, position_count


def migrate_market_facts(connection, instruments: dict[str, int]) -> tuple[int, int]:
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    prices: dict[tuple[str, str], dict] = {}
    premium_rows = connection.exec_driver_sql(
        f"SELECT * FROM {q(SOURCE_DB)}.premium_history WHERE market_price IS NOT NULL "
        "ORDER BY id").mappings()
    for row in premium_rows:
        prices[(row["code"], row["date"])] = {
            "price": row["market_price"], "ts": row["updated_at"] or row["created_at"] or now,
            "provider": "legacy_premium_history",
        }
    history_rows = connection.exec_driver_sql(
        f"SELECT h.* FROM {q(SOURCE_DB)}.etf_price_history h JOIN "
        f"(SELECT code,date,MAX(id) id FROM {q(SOURCE_DB)}.etf_price_history "
        "WHERE price IS NOT NULL GROUP BY code,date) latest ON latest.id=h.id"
    ).mappings()
    for row in history_rows:
        prices[(row["code"], row["date"])] = {
            "price": row["price"], "ts": row["ts"],
            "provider": "legacy_etf_price_history",
        }
    for (code, trade_date), row in sorted(prices.items()):
        price = float(row["price"])
        connection.exec_driver_sql(
            f"INSERT INTO {q(TARGET_DB)}.market_daily_bar "
            "(instrument_id,trade_date,adjustment,open,high,low,close,volume,provider,"
            "provider_symbol,provider_time,fetched_at,batch_id,quality_status,quality_message,"
            "data_version,created_at,updated_at) VALUES "
            "(%s,%s,'legacy_snapshot',%s,%s,%s,%s,0,%s,%s,%s,%s,%s,'derived',%s,'v1',%s,NULL)",
            (instruments[code], trade_date, price, price, price, price, row["provider"],
             code, row["ts"], row["ts"] or now, f"legacy-price-{code}-{trade_date}",
             "由旧库日级价格快照迁移，不冒充正式 OHLC", now),
        )
    navs: dict[tuple[str, str], dict] = {}
    for row in connection.exec_driver_sql(
            f"SELECT * FROM {q(SOURCE_DB)}.premium_history WHERE unit_nav IS NOT NULL "
            "AND unit_nav>0 ORDER BY id").mappings():
        navs[(row["code"], row["date"])] = dict(row)
    for (code, nav_date), row in sorted(navs.items()):
        fetched = row["updated_at"] or row["created_at"] or now
        connection.exec_driver_sql(
            f"INSERT INTO {q(TARGET_DB)}.fund_nav_fact "
            "(instrument_id,nav_date,unit_nav,provider,fetched_at,batch_id,quality_status,"
            "quality_message,created_at,updated_at) "
            "VALUES (%s,%s,%s,'legacy_premium_history',%s,%s,'derived',%s,%s,NULL)",
            (instruments[code], nav_date, row["unit_nav"], fetched,
             f"legacy-nav-{code}-{nav_date}", "由旧 premium_history 迁移", now),
        )
    return len(prices), len(navs)


def fill_instrument_links(connection, instruments: dict[str, int]) -> None:
    for table in ("notification_log",):
        for code, instrument_id in instruments.items():
            connection.exec_driver_sql(
                f"UPDATE {q(TARGET_DB)}.`{table}` SET instrument_id=%s "
                "WHERE code=%s AND instrument_id IS NULL", (instrument_id, code))


def migrate(connection) -> dict[str, int | str]:
    backup = backup_target(connection)
    clear_target(connection)
    counts: dict[str, int | str] = {"backup_schema": backup}
    counts["users"] = migrate_users(connection)
    instruments = migrate_instruments(connection)
    counts["instrument"] = len(instruments)
    for table in DIRECT_COPY_TABLES:
        counts[table] = copy_common_columns(connection, table)
    counts["user_watchlist"] = migrate_watchlist(connection, instruments)
    plans = migrate_plans(connection, instruments)
    counts["investment_plan"] = len(plans)
    counts["plan_execution"] = migrate_executions(connection, instruments, plans)
    counts["dca_checkin_merged"] = merge_checkins(connection, instruments, plans)
    counts["trade_logs"] = migrate_trades(connection, instruments)
    counts["executions_reconciled"] = reconcile_traded_executions(connection)
    counts["portfolio_allocations"] = migrate_allocations(connection)
    adjustments, positions = migrate_positions(connection, instruments)
    counts["position_adjustment"] = adjustments
    counts["position"] = positions
    bars, navs = migrate_market_facts(connection, instruments)
    counts["market_daily_bar"] = bars
    counts["fund_nav_fact"] = navs
    fill_instrument_links(connection, instruments)
    return counts


def verify(connection, expected: dict) -> dict:
    source_tables = set(table_names(connection, SOURCE_DB))
    target_tables = set(table_names(connection, TARGET_DB))
    if LEGACY_TABLES & target_tables:
        raise RuntimeError("目标库出现已废弃旧表")
    checks = {
        "users": (row_count(connection, SOURCE_DB, "users"),
                  row_count(connection, TARGET_DB, "users")),
        "watchlist": (row_count(connection, SOURCE_DB, "watchlist"),
                      row_count(connection, TARGET_DB, "user_watchlist")),
        "plans": (row_count(connection, SOURCE_DB, "investment_plan"),
                  row_count(connection, TARGET_DB, "investment_plan")),
        "trades": (row_count(connection, SOURCE_DB, "trade_logs"),
                   row_count(connection, TARGET_DB, "trade_logs")),
        "positions": (row_count(connection, SOURCE_DB, "portfolio"),
                      row_count(connection, TARGET_DB, "position")),
        "adjustments": (row_count(connection, SOURCE_DB, "position_sync_logs"),
                        row_count(connection, TARGET_DB, "position_adjustment")),
        "funds": (row_count(connection, SOURCE_DB, "account_funds"),
                  row_count(connection, TARGET_DB, "account_funds")),
    }
    mismatches = {key: value for key, value in checks.items() if value[0] != value[1]}
    if mismatches:
        raise RuntimeError(f"迁移数量对账失败：{mismatches}")
    bad_links = int(connection.exec_driver_sql(
        f"SELECT COUNT(*) FROM {q(TARGET_DB)}.trade_logs t "
        f"LEFT JOIN {q(TARGET_DB)}.instrument i ON i.instrument_id=t.instrument_id "
        "WHERE i.instrument_id IS NULL"
    ).scalar_one())
    if bad_links:
        raise RuntimeError(f"目标交易存在 {bad_links} 条无效 instrument_id")
    allocation_totals = list(connection.exec_driver_sql(
        f"SELECT p.user_id,SUM(a.target_weight) total FROM {q(TARGET_DB)}.user_portfolios p "
        f"JOIN {q(TARGET_DB)}.portfolio_allocations a ON a.portfolio_id=p.id "
        "GROUP BY p.user_id HAVING ABS(SUM(a.target_weight)-1)>0.000001"
    ))
    if allocation_totals:
        raise RuntimeError(f"组合权重不是 100%：{allocation_totals}")
    return {"checks": checks, "target_tables": len(target_tables),
            "legacy_tables_remaining": sorted(LEGACY_TABLES & target_tables)}


def main() -> int:
    args = parse_args()
    if args.execute and args.confirm != CONFIRMATION:
        print(f"拒绝执行：必须同时传入 --execute --confirm {CONFIRMATION}")
        return 2
    engine = create_engine(admin_url(), pool_pre_ping=True, future=True)
    with engine.connect() as connection:
        report = preview(connection)
        print(json.dumps({
            "mode": "execute" if args.execute else "dry-run",
            "source": SOURCE_DB, "target": TARGET_DB,
            "source_tables": report["source_tables"],
            "source_rows": report["source_rows"],
            "target_tables": report["target_tables"],
            "target_rows_before": report["target_rows"],
        }, ensure_ascii=False, indent=2))
        if not args.execute:
            print(f"预检通过，未修改数据库。执行需追加：--execute --confirm {CONFIRMATION}")
            return 0
        result = migrate(connection)
        connection.commit()
        verification = verify(connection, report)
        print(json.dumps({
            "migration": result,
            "verification": verification,
            "sessions_migrated": 0,
            "devices_migrated": 0,
        }, ensure_ascii=False, indent=2, default=str))
        print("迁移完成：sock-prod 保持只读，stock 已升级为当前领域模型。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
