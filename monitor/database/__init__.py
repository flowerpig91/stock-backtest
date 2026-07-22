"""
数据中心（SQLite）对外接口。

上层统一 `from monitor import database` 后调用这里再导出的函数，
既兼容上一轮的 record_price/record_signal，也提供新的持仓/现金/快照/策略读写。
"""
from monitor.database.sqlite import (  # noqa: F401
    get_conn, init_db,
    seed_etf_info, seed_strategy_config,
    # etf_info
    get_etf_info, all_etf_info,
    # trade_logs
    insert_trade, get_trades,
    # portfolio
    upsert_position, set_target_weight, get_position, get_positions,
    # account_funds
    insert_cash, get_cash,
    # snapshots
    insert_snapshot, get_snapshots,
    # strategy_config
    get_strategy_params, set_strategy_param,
    # investment_plan
    get_investment_plans, get_investment_plan, set_investment_plan,
    seed_investment_plan,
    # 上一轮保留
    record_price, record_signal, recent_signals,
    # 备份
    backup_db,
)
from monitor.database.models import (  # noqa: F401
    EtfInfo, TradeLog, Position, AccountFund, PortfolioSnapshot,
)
