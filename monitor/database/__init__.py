"""
数据中心（SQLite）对外接口。

上层统一 `from monitor import database as db` 后调用这里再导出的函数，
不直接 import monitor.database.sqlite，也不手写 SQL。
"""
from monitor.database.sqlite import (  # noqa: F401
    get_conn, init_db, migrate,
    seed_etf_info, seed_strategy_config, seed_investment_plan, seed_watchlist,
    # etf_info
    get_etf_info, all_etf_info, upsert_etf_info,
    # watchlist
    get_watchlist, watchlist_codes, get_watch_item,
    upsert_watchlist_item, remove_watchlist_item,
    # trade_logs（模式A 真相源）
    insert_trade, get_trades,
    # position_sync_logs（模式B 真相源）
    insert_position_sync, get_latest_sync,
    # portfolio（计算缓存，只有 recalculate_position 能写）
    upsert_position, get_position, get_positions,
    # asset_allocation
    get_asset_allocation, all_asset_allocation, set_asset_allocation,
    # account_funds
    insert_cash, get_cash, get_account_funds,
    # snapshots
    insert_snapshot, get_snapshots, get_latest_snapshot, max_total_asset_before,
    get_snapshots_range, get_snapshot_on_or_before,
    # cash_plan
    get_cash_plan, set_cash_plan,
    # strategy_config
    get_strategy_params, set_strategy_param,
    # investment_plan
    get_investment_plans, get_investment_plan, set_investment_plan,
    # dca_checkin
    insert_checkin, get_checkins,
    # 价格历史 / 多周期指标 / 溢价历史
    record_price, get_price_on_or_before,
    upsert_range_metric, get_range_metrics,
    record_premium, upsert_unit_nav, get_premium_history, avg_premium,
    get_premium_thresholds, set_premium_thresholds,
    upsert_overnight_reference, get_overnight_reference,
    # daily_position_report / market_state_daily
    upsert_daily_report, get_daily_reports, get_daily_report,
    upsert_market_state, get_market_state,
    # signal_history
    record_signal, recent_signals, get_latest_signal, ack_signal,
    # notification_log
    get_last_send_time, touch_notification_log,
    # system_config
    get_system_config, set_system_config, all_system_config,
    # 备份
    backup_db,
)
from monitor.database.models import (  # noqa: F401
    EtfInfo, TradeLog, PositionSyncLog, Position, AccountFund, PortfolioSnapshot,
)
