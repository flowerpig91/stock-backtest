"""
数据中心对外接口。

上层统一 `from monitor import database as db` 后调用这里再导出的函数，
不直接 import monitor.database.sqlite，也不手写 SQL。
"""
from monitor.config import DATABASE_URL

if DATABASE_URL.startswith("sqlite"):
    from monitor.database import sqlite as _repository
else:
    from monitor.database import orm_repository as _repository

from monitor.database.models import (  # noqa: F401
    EtfInfo, TradeLog, PositionSyncLog, Position, AccountFund, PortfolioSnapshot,
)

# Keep explicit names here: this is the stable contract consumed by services.
get_conn = _repository.get_conn
init_db = _repository.init_db
migrate = _repository.migrate
seed_etf_info = _repository.seed_etf_info
seed_strategy_config = _repository.seed_strategy_config
seed_investment_plan = _repository.seed_investment_plan
seed_watchlist = _repository.seed_watchlist

from_types = (
    "get_etf_info", "all_etf_info", "upsert_etf_info",
    "get_watchlist", "watchlist_codes", "get_watch_item",
    "upsert_watchlist_item", "remove_watchlist_item",
    "insert_trade", "get_trades", "insert_position_sync", "get_latest_sync",
    "upsert_position", "get_position", "get_positions",
    "get_asset_allocation", "all_asset_allocation", "set_asset_allocation",
    "insert_cash", "get_cash", "get_account_funds",
    "insert_snapshot", "get_snapshots", "get_latest_snapshot", "max_total_asset_before",
    "get_snapshots_range", "get_snapshot_on_or_before", "get_cash_plan", "set_cash_plan",
    "get_strategy_params", "set_strategy_param", "get_investment_plans",
    "get_investment_plan", "set_investment_plan", "insert_checkin", "get_checkins",
    "record_price", "get_price_on_or_before", "upsert_range_metric", "get_range_metrics",
    "record_premium", "upsert_unit_nav", "get_premium_history", "avg_premium",
    "get_premium_thresholds", "set_premium_thresholds", "upsert_overnight_reference",
    "get_overnight_reference", "upsert_daily_report", "get_daily_reports",
    "get_daily_report", "upsert_market_state", "get_market_state", "record_signal",
    "recent_signals", "get_latest_signal", "ack_signal", "get_last_send_time",
    "touch_notification_log", "get_system_config", "set_system_config",
    "all_system_config", "backup_db",
)
for _name in from_types:
    globals()[_name] = getattr(_repository, _name)
