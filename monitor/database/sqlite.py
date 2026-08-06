"""
SQLite 数据中心：连接、建表、种子数据、增删查、备份。

设计取向：轻量、零第三方依赖（标准库 sqlite3），一个文件承载"数据层"的全部读写。
上层（position_service / daily_report / scan / discipline / ...）只调用这里的函数，
不直接写 SQL。完整字段注释见 docs/database_schema.md，本文件是它的落地实现。

文件位置：monitor_data/monitor.db。仅供旧库迁移和单元测试使用。
"""
from __future__ import annotations

import shutil
import sqlite3
import logging
from contextlib import contextmanager
from datetime import datetime, date as _date

from monitor.config import (
    MONITOR_DIR,
    STRATEGY_VERSION,
    WATCHLIST,
)
from monitor.database.models import (
    EtfInfo, TradeLog, PositionSyncLog, Position, AccountFund, PortfolioSnapshot,
)

logger = logging.getLogger(__name__)
DB_PATH = MONITOR_DIR / "monitor.db"

# ─────────────────────────── 建表 ──────────────────────────────────

_SCHEMA = """
-- ETF 基础信息（名称/类型不写死在代码里）
CREATE TABLE IF NOT EXISTS etf_info (
    code       TEXT PRIMARY KEY,
    name       TEXT,
    market     TEXT,
    type       TEXT,
    index_name TEXT,
    currency   TEXT,
    is_qdii    INTEGER DEFAULT 0
);

-- 交易流水：模式A 的真相源，只增不改
CREATE TABLE IF NOT EXISTS trade_logs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    date         TEXT NOT NULL,
    code         TEXT NOT NULL,
    action       TEXT NOT NULL,      -- buy / sell
    shares       REAL NOT NULL,
    price        REAL NOT NULL,
    gross_amount REAL NOT NULL,      -- 成交金额 = shares×price，不含手续费
    fee          REAL DEFAULT 0,
    net_amount   REAL NOT NULL,      -- 实际现金变动绝对值：买=gross+fee，卖=gross-fee
    note         TEXT DEFAULT '',
    plan_execution_id INTEGER,
    execution_type TEXT DEFAULT 'unclassified'
    ,source TEXT DEFAULT 'manual'
    ,source_reference TEXT
);
CREATE INDEX IF NOT EXISTS idx_trade_code_date ON trade_logs(code, date);

-- 持仓同步记录：模式B 的真相源，只增不改
CREATE TABLE IF NOT EXISTS position_sync_logs (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    date      TEXT NOT NULL,
    code      TEXT NOT NULL,
    shares    REAL NOT NULL,
    avg_cost  REAL NOT NULL,
    source    TEXT DEFAULT 'manual_sync',
    note      TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_sync_code_date ON position_sync_logs(code, date);

-- 持仓：计算缓存，由 recalculate_position() 写入，不被外部直接改
CREATE TABLE IF NOT EXISTS portfolio (
    code        TEXT PRIMARY KEY,
    shares      REAL DEFAULT 0,
    avg_cost    REAL DEFAULT 0,
    cost_method TEXT DEFAULT 'weighted',
    updated_at  TEXT
    ,position_source TEXT DEFAULT 'trade_replay'
    ,source_as_of TEXT
    ,source_reference TEXT
);

-- 现金台账：只有 record_trade()/deposit()/withdraw() 能写，禁止手工绕过
CREATE TABLE IF NOT EXISTS account_funds (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    date        TEXT NOT NULL,
    change_type TEXT NOT NULL,      -- deposit/withdraw/buy/sell/dividend
    amount      REAL NOT NULL,      -- 带符号：流入+ 流出-
    balance     REAL NOT NULL,      -- 记账后余额
    source_type TEXT NOT NULL,      -- trade / deposit / withdraw / manual_adjust
    note        TEXT DEFAULT ''
);

-- 每日资产快照
CREATE TABLE IF NOT EXISTS portfolio_snapshots (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    date           TEXT NOT NULL,
    total_asset    REAL,
    stock_value    REAL,
    stock_cost     REAL,
    cash           REAL,
    position_ratio REAL,
    profit_loss    REAL,
    profit_rate    REAL,
    max_drawdown   REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_snapshot_date ON portfolio_snapshots(date);

-- 目标资产配置：portfolio.target_weight 的替代品，风控中心读这张表
CREATE TABLE IF NOT EXISTS asset_allocation (
    code          TEXT PRIMARY KEY,
    category      TEXT,
    target_weight REAL NOT NULL,
    max_weight    REAL,
    min_weight    REAL
);

-- 现金流计划：单例配置
CREATE TABLE IF NOT EXISTS cash_plan (
    id                    INTEGER PRIMARY KEY CHECK (id = 1),
    min_cash              REAL,
    monthly_invest_amount REAL,
    emergency_months      REAL
    ,monthly_invest_capacity REAL
    ,investment_capacity_source TEXT
    ,capacity_created_at TEXT
    ,capacity_updated_at TEXT
);

-- 策略参数：规则入库，改参数不改代码
CREATE TABLE IF NOT EXISTS strategy_config (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy_name TEXT NOT NULL,
    param_name    TEXT NOT NULL,
    param_value   REAL NOT NULL,
    UNIQUE(strategy_name, param_name)
);

-- 定投计划：每只 ETF 的定投频率/常规金额/加码倍数/执行星期/启用状态/生效起始日
CREATE TABLE IF NOT EXISTS investment_plan (
    code          TEXT PRIMARY KEY,
    frequency     TEXT DEFAULT 'weekly',   -- weekly / monthly
    normal_amount REAL DEFAULT 0,
    boost_ratio   REAL DEFAULT 1.5,
    weekday       TEXT,                     -- 'mon'~'fri'，仅 weekly 时使用
    status        TEXT DEFAULT 'active',    -- active / paused / disabled（用户手动开关）
    start_date    TEXT                      -- 计划生效起始日，纪律统计分母从这天起算
);

-- 月度投资预算：用户确认本周期准备投入多少，与单只 ETF 计划分离
CREATE TABLE IF NOT EXISTS investment_budget (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    period         TEXT NOT NULL UNIQUE,
    planned_amount REAL NOT NULL DEFAULT 0,
    actual_amount  REAL NOT NULL DEFAULT 0,
    status         TEXT NOT NULL DEFAULT 'active',
    note           TEXT DEFAULT '',
    created_at     TEXT NOT NULL,
    updated_at     TEXT
);

-- 计划执行实例：一次计划周期对应一行，多笔交易可关联到同一个实例
CREATE TABLE IF NOT EXISTS plan_execution (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    code             TEXT NOT NULL,
    scheduled_date   TEXT NOT NULL,
    window_end       TEXT NOT NULL,
    planned_amount   REAL NOT NULL DEFAULT 0,
    suggested_amount REAL NOT NULL DEFAULT 0,
    action           TEXT NOT NULL DEFAULT 'base',
    status           TEXT NOT NULL DEFAULT 'pending',
    lifecycle_status TEXT NOT NULL DEFAULT 'active',
    actual_amount    REAL NOT NULL DEFAULT 0,
    available_cash_snapshot REAL,
    min_cash_snapshot       REAL,
    coverage_month_snapshot REAL,
    capacity_status         TEXT,
    funding_budget_amount   REAL,
    rule_suggested_amount   REAL,
    advice_reason           TEXT,
    advice_generated_at     TEXT,
    budget_id        INTEGER,
    execution_note   TEXT DEFAULT '',
    created_at       TEXT NOT NULL,
    updated_at       TEXT,
    UNIQUE(code, scheduled_date)
);

-- 定投打卡：模式B 用户弥补纪律统计精度
CREATE TABLE IF NOT EXISTS dca_checkin (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    date    TEXT NOT NULL,
    code    TEXT NOT NULL,
    status  TEXT NOT NULL DEFAULT 'UNKNOWN',  -- DONE / SKIP / UNKNOWN
    note    TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_checkin_code_date ON dca_checkin(code, date);

-- 历史价格 / 回撤记录（iopv/premium 已迁移到 premium_history）
CREATE TABLE IF NOT EXISTS etf_price_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT NOT NULL,
    date          TEXT NOT NULL,
    code          TEXT NOT NULL,
    price         REAL,
    pct_from_high REAL
);
CREATE INDEX IF NOT EXISTS idx_price_code_date ON etf_price_history(code, date);

-- 多周期窗口指标：60d/120d/250d/52w 统一存储
CREATE TABLE IF NOT EXISTS range_metrics (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    date           TEXT NOT NULL,
    code           TEXT NOT NULL,
    range_type     TEXT NOT NULL,   -- 60d/120d/250d/52w
    high           REAL,
    high_date      TEXT,
    low            REAL,
    low_date       TEXT,
    current        REAL,
    pct_from_high  REAL,
    pct_above_low  REAL,
    position_pct   REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_range_metrics_date_code_type
    ON range_metrics(date, code, range_type);

-- QDII 场内溢价历史（独立模块）
CREATE TABLE IF NOT EXISTS premium_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    date          TEXT NOT NULL,
    code          TEXT NOT NULL,
    market_price  REAL,
    iopv          REAL,
    unit_nav      REAL,
    premium_pct   REAL,
    level         TEXT,
    source        TEXT,
    data_status   TEXT DEFAULT 'ok',
    avg_180       REAL,
    median_180    REAL,
    p75_180       REAL,
    p90_180       REAL,
    percentile_180 REAL,
    created_at    TEXT,
    updated_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_premium_code_date ON premium_history(code, date);

-- 单只 QDII 的绝对溢价护栏；未配置时回退 strategy_config('premium')。
CREATE TABLE IF NOT EXISTS qdii_premium_thresholds (
    code       TEXT PRIMARY KEY,
    warning    REAL NOT NULL,
    high       REAL NOT NULL,
    extreme    REAL NOT NULL
);

-- 隔夜外盘参考（23:30 那一轮专用）
CREATE TABLE IF NOT EXISTS overnight_reference (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    date       TEXT NOT NULL,
    benchmark  TEXT NOT NULL,
    change_pct REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_overnight_date_benchmark
    ON overnight_reference(date, benchmark);

-- 关注列表（从代码常量迁移到DB）
CREATE TABLE IF NOT EXISTS watchlist (
    code   TEXT PRIMARY KEY,
    name   TEXT,
    region TEXT,
    qdii   INTEGER DEFAULT 0
);

-- 市场整体状态：一天一行，不按标的
CREATE TABLE IF NOT EXISTS market_state_daily (
    date         TEXT PRIMARY KEY,
    market_state TEXT NOT NULL,     -- normal/cheap/expensive/panic
    note         TEXT DEFAULT ''
);

-- 每日结论：一天一行每标的
CREATE TABLE IF NOT EXISTS daily_position_report (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    date                TEXT NOT NULL,
    code                TEXT NOT NULL,
    name                TEXT,
    current_price       REAL,
    price_status        TEXT NOT NULL,   -- ok / missing
    range_position_pct  REAL,
    position_zone       TEXT,            -- high/normal/low/extreme
    attention_level     TEXT,            -- low/normal/high
    valuation_status    TEXT,            -- cheap/normal/expensive/unavailable
    valuation_source    TEXT,            -- PE_HISTORY/PB_HISTORY/UNAVAILABLE
    valuation_note      TEXT,
    rule_name           TEXT,
    signal_reason       TEXT,
    strategy_version    TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_daily_report_date_code
    ON daily_position_report(date, code);

-- 信号历史（含确认状态/策略版本/触发数值）
CREATE TABLE IF NOT EXISTS signal_history (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    ts               TEXT NOT NULL,
    code             TEXT NOT NULL,
    signal_type      TEXT NOT NULL,
    level            TEXT,
    signal_value     REAL,
    reason           TEXT,
    viewed_at        TEXT,
    handled_at       TEXT,
    strategy_version TEXT
);
CREATE INDEX IF NOT EXISTS idx_signal_code_ts ON signal_history(code, ts);

-- 通知降噪
CREATE TABLE IF NOT EXISTS notification_log (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    code           TEXT NOT NULL,
    signal_type    TEXT NOT NULL,
    last_send_time TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_notif_log_code_type
    ON notification_log(code, signal_type);

-- 非敏感系统设置（真正的密钥仍走环境变量）
CREATE TABLE IF NOT EXISTS system_config (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=DELETE")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today() -> str:
    return _date.today().strftime("%Y-%m-%d")


# 后加的列：CREATE TABLE IF NOT EXISTS 不会给已存在的表补列，需要单独 ALTER。
# (表名, 列名, 列定义)。加新列时往这里追加一行即可，migrate() 幂等且不动数据。
_ADDED_COLUMNS = [
    ("investment_plan", "start_date", "TEXT"),
    ("trade_logs", "plan_execution_id", "INTEGER"),
    ("trade_logs", "execution_type", "TEXT DEFAULT 'unclassified'"),
    ("trade_logs", "source", "TEXT DEFAULT 'manual'"),
    ("trade_logs", "source_reference", "TEXT"),
    ("portfolio", "position_source", "TEXT DEFAULT 'trade_replay'"),
    ("portfolio", "source_as_of", "TEXT"),
    ("portfolio", "source_reference", "TEXT"),
    ("plan_execution", "lifecycle_status", "TEXT NOT NULL DEFAULT 'active'"),
    ("plan_execution", "available_cash_snapshot", "REAL"),
    ("plan_execution", "min_cash_snapshot", "REAL"),
    ("plan_execution", "coverage_month_snapshot", "REAL"),
    ("plan_execution", "capacity_status", "TEXT"),
    ("plan_execution", "funding_budget_amount", "REAL"),
    ("plan_execution", "rule_suggested_amount", "REAL"),
    ("plan_execution", "advice_reason", "TEXT"),
    ("plan_execution", "advice_generated_at", "TEXT"),
    ("plan_execution", "budget_id", "INTEGER"),
    ("cash_plan", "monthly_invest_capacity", "REAL"),
    ("cash_plan", "investment_capacity_source", "TEXT"),
    ("cash_plan", "capacity_created_at", "TEXT"),
    ("cash_plan", "capacity_updated_at", "TEXT"),
    ("premium_history", "data_status", "TEXT DEFAULT 'ok'"),
    ("premium_history", "created_at", "TEXT"),
    ("premium_history", "updated_at", "TEXT"),
    ("premium_history", "unit_nav", "REAL"),
    ("premium_history", "avg_180", "REAL"),
    ("premium_history", "median_180", "REAL"),
    ("premium_history", "p75_180", "REAL"),
    ("premium_history", "p90_180", "REAL"),
    ("premium_history", "percentile_180", "REAL"),
]


def migrate() -> None:
    """给已存在的旧表补齐后加的列（幂等，纯 ADD COLUMN，不改动任何已有数据）。"""
    with get_conn() as conn:
        for table, column, coldef in _ADDED_COLUMNS:
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            if not existing:            # 表还不存在（首次建库），_SCHEMA 会带上这一列
                continue
            if column not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {coldef}")
                logger.info("数据库迁移：%s 补充列 %s", table, column)

        # premium_history 只有日期粒度，同一标的同一天多次扫描应覆盖当天结果，
        # 而不是在趋势图上生成多个相同日期。旧数据保留当天最后一次记录。
        conn.execute(
            "DELETE FROM premium_history WHERE id NOT IN ("
            " SELECT MAX(id) FROM premium_history GROUP BY code,date)"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_premium_code_date_unique"
            " ON premium_history(code,date)"
        )
        # 旧版历史回补把单位净值暂存在 iopv；按来源识别后迁入明确字段。
        conn.execute(
            "UPDATE premium_history SET unit_nav=iopv, iopv=NULL"
            " WHERE source='akshare_close_unit_nav' AND unit_nav IS NULL AND iopv IS NOT NULL"
        )


def init_db() -> None:
    """建表、补列、写入种子数据（幂等）。每次启动调用一次即可。"""
    with get_conn() as conn:
        conn.executescript(_SCHEMA)
    migrate()
    seed_etf_info()
    seed_strategy_config()
    seed_investment_plan()
    seed_watchlist()
    seed_premium_thresholds()
    backfill_premium_statistics()


# ─────────────────────────── 种子数据 ──────────────────────────────

_ETF_SEED = {
    "510300": ("A股",  "宽基",   "CSI300",     "CNY"),
    "513100": ("QDII", "成长",   "NASDAQ100",  "USD"),
    "513500": ("QDII", "宽基",   "SP500",      "USD"),
    "513650": ("QDII", "宽基",   "SP500",      "USD"),
    "513050": ("QDII", "互联网", "中国互联网50", "CNY"),
}

# 策略参数种子。策略层从这里读，改参数不改代码。
_STRATEGY_SEED = {
    "premium":  {"green_max": 1.5, "yellow_max": 3.0, "red_max": 5.0,
                 "lookback_days": 180.0, "min_sample_count": 60.0,
                 "relative_low_percentile": 25.0, "relative_elevated_percentile": 75.0,
                 "relative_high_percentile": 90.0, "relative_extreme_percentile": 95.0,
                 "absolute_warning": 3.0, "absolute_high": 5.0,
                 "absolute_extreme": 10.0, "invalid_abs_rate": 30.0,
                 "allow_base_at_historical_high": 1.0},
    "drawdown": {"watch": -10.0, "opportunity": -15.0, "extreme": -25.0},
    "cash":     {"red": 10.0, "yellow": 30.0, "green": 50.0},
    "discipline": {"chase_gap": 5.0, "chase_rsi": 70.0,
                   "panic_drop": -20.0, "panic_rsi": 35.0},
    "allocation": {"over_band": 5.0, "cash_target_weight": 0.0,
                   "completion_far_below": 0.5, "completion_below": 0.9,
                   "completion_reached": 1.0, "completion_above": 1.1},
    # 首页“投资规则”使用的定投行动系数；状态判断仍由 drawdown 组负责。
    "investment_rule": {"normal_multiplier": 1.0, "watch_multiplier": 1.3,
                        "opportunity_multiplier": 1.7, "extreme_multiplier": 2.0,
                        "far_below_ratio": 0.7, "near_upper_ratio": 0.9,
                        "far_below_position_multiplier": 1.1,
                        "below_position_multiplier": 1.0,
                        "within_position_multiplier": 0.7,
                        "max_final_multiplier": 3.0},
    # 长期财富规划三档收益率假设（V1.5 用，V1 阶段先落种子数据不影响其余功能）
    "wealth": {"return_conservative": 0.05, "return_normal": 0.07, "return_optimistic": 0.10},
}


def seed_etf_info() -> None:
    """把关注列表 + 元信息写入 etf_info（存在则更新名称/类型）。"""
    watch = {w["code"]: w for w in WATCHLIST}
    with get_conn() as conn:
        for code, (market, typ, index_name, currency) in _ETF_SEED.items():
            w = watch.get(code, {})
            name = w.get("name", code)
            is_qdii = 1 if (w.get("qdii") or market == "QDII") else 0
            conn.execute(
                "INSERT INTO etf_info(code,name,market,type,index_name,currency,is_qdii)"
                " VALUES(?,?,?,?,?,?,?)"
                " ON CONFLICT(code) DO UPDATE SET name=excluded.name,"
                " market=excluded.market, type=excluded.type,"
                " index_name=excluded.index_name, currency=excluded.currency,"
                " is_qdii=excluded.is_qdii",
                (code, name, market, typ, index_name, currency, is_qdii),
            )


def seed_strategy_config() -> None:
    """写入默认策略参数（仅当不存在时插入，保留用户后续修改）。"""
    with get_conn() as conn:
        for strat, params in _STRATEGY_SEED.items():
            for pname, pval in params.items():
                conn.execute(
                    "INSERT OR IGNORE INTO strategy_config(strategy_name,param_name,param_value)"
                    " VALUES(?,?,?)", (strat, pname, pval))


def seed_premium_thresholds() -> None:
    """每只 QDII 的绝对溢价区间：正常上限、关注上限、高风险上限。"""
    defaults = {
        "513050": (2.0, 5.0, 8.0),
        "513100": (5.0, 8.0, 10.0),
        "513650": (3.0, 5.0, 8.0),
        "513500": (3.0, 5.0, 8.0),
    }
    with get_conn() as conn:
        for code, thresholds in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO qdii_premium_thresholds"
                "(code,warning,high,extreme) VALUES(?,?,?,?)",
                (code, *thresholds))


def seed_investment_plan() -> None:
    """为关注列表建默认定投计划（仅当不存在时插入）：每周一 1000 元，加码 1.5×，启用。

    start_date 默认取建库当天：新建的计划从今天开始算纪律，不会把建库之前那些
    "计划还不存在"的周次算进执行率的分母里。
    """
    today = _today()
    with get_conn() as conn:
        for w in WATCHLIST:
            conn.execute(
                "INSERT OR IGNORE INTO investment_plan"
                "(code,frequency,normal_amount,boost_ratio,weekday,status,start_date)"
                " VALUES(?,?,?,?,?,?,?)",
                (w["code"], "weekly", 1000.0, 1.5, "mon", "active", today))


def seed_watchlist() -> None:
    """把 config.WATCHLIST 常量写入 watchlist 表（仅当不存在时插入）。
    以后新增/停用关注标的走 add_watchlist_item()/remove_watchlist_item()，不改代码。"""
    with get_conn() as conn:
        for w in WATCHLIST:
            conn.execute(
                "INSERT OR IGNORE INTO watchlist(code,name,region,qdii) VALUES(?,?,?,?)",
                (w["code"], w["name"], w["region"], 1 if w["qdii"] else 0))


# ─────────────────────────── etf_info ──────────────────────────────

def get_etf_info(code: str) -> EtfInfo | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM etf_info WHERE code=?", (code,)).fetchone()
    return EtfInfo(**dict(row)) if row else None


def all_etf_info() -> list[EtfInfo]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM etf_info ORDER BY code").fetchall()
    return [EtfInfo(**dict(r)) for r in rows]


def upsert_etf_info(code: str, name: str, market: str = "A股",
                    typ: str = "", index_name: str = "",
                    currency: str = "CNY", is_qdii: bool = False) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO etf_info(code,name,market,type,index_name,currency,is_qdii)"
            " VALUES(?,?,?,?,?,?,?)"
            " ON CONFLICT(code) DO UPDATE SET name=excluded.name,"
            " market=excluded.market,type=excluded.type,index_name=excluded.index_name,"
            " currency=excluded.currency,is_qdii=excluded.is_qdii",
            (code, name, market, typ, index_name, currency, 1 if is_qdii else 0))


# ─────────────────────────── watchlist ──────────────────────────────

def get_watchlist() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM watchlist ORDER BY code").fetchall()
    return [dict(r) for r in rows]


def watchlist_codes() -> list[str]:
    return [r["code"] for r in get_watchlist()]


def get_watch_item(code: str) -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM watchlist WHERE code=?", (code,)).fetchone()
    if row:
        d = dict(row)
        d["qdii"] = bool(d["qdii"])
        return d
    return {"code": code, "name": code, "region": "cn", "qdii": False}


def upsert_watchlist_item(code: str, name: str, region: str = "cn",
                          qdii: bool = False) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO watchlist(code,name,region,qdii) VALUES(?,?,?,?)"
            " ON CONFLICT(code) DO UPDATE SET name=excluded.name,"
            " region=excluded.region, qdii=excluded.qdii",
            (code, name, region, 1 if qdii else 0))


def remove_watchlist_item(code: str) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM watchlist WHERE code=?", (code,))


# ─────────────────────────── trade_logs ────────────────────────────

def insert_trade(t: TradeLog) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO trade_logs("
            "date,code,action,shares,price,gross_amount,fee,net_amount,note,"
            "plan_execution_id,execution_type,source,source_reference"
            ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (t.date, t.code, t.action, t.shares, t.price, t.gross_amount,
             t.fee, t.net_amount, t.note, t.plan_execution_id, t.execution_type,
             t.source, t.source_reference))
        return cur.lastrowid


def get_trades(code: str | None = None, since: str | None = None) -> list[TradeLog]:
    q = "SELECT * FROM trade_logs"
    conds, params = [], []
    if code:
        conds.append("code=?")
        params.append(code)
    if since:
        conds.append("date>?")
        params.append(since)
    if conds:
        q += " WHERE " + " AND ".join(conds)
    q += " ORDER BY id"
    with get_conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [TradeLog(**dict(r)) for r in rows]


# ─────────────────────── position_sync_logs ─────────────────────────

def insert_position_sync(s: PositionSyncLog) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO position_sync_logs(date,code,shares,avg_cost,source,note)"
            " VALUES(?,?,?,?,?,?)",
            (s.date, s.code, s.shares, s.avg_cost, s.source, s.note))
        return cur.lastrowid


def get_latest_sync(code: str) -> PositionSyncLog | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM position_sync_logs WHERE code=? ORDER BY date DESC, id DESC LIMIT 1",
            (code,)).fetchone()
    return PositionSyncLog(**dict(row)) if row else None


# ─────────────────────────── portfolio ─────────────────────────────
# 只有 recalculate_position()（position_service.py）能调用 upsert_position，
# 其余代码只读，不直接改持仓。

def upsert_position(p: Position) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO portfolio(code,shares,avg_cost,cost_method,updated_at,"
            "position_source,source_as_of,source_reference)"
            " VALUES(?,?,?,?,?,?,?,?)"
            " ON CONFLICT(code) DO UPDATE SET shares=excluded.shares,"
            " avg_cost=excluded.avg_cost, cost_method=excluded.cost_method,"
            " updated_at=excluded.updated_at,position_source=excluded.position_source,"
            " source_as_of=excluded.source_as_of,source_reference=excluded.source_reference",
            (p.code, p.shares, p.avg_cost, p.cost_method, p.updated_at or _now(),
             p.position_source, p.source_as_of, p.source_reference))


def get_position(code: str) -> Position | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM portfolio WHERE code=?", (code,)).fetchone()
    return Position(**dict(row)) if row else None


def get_positions(nonzero: bool = True) -> list[Position]:
    q = "SELECT * FROM portfolio"
    if nonzero:
        q += " WHERE shares > 0"
    q += " ORDER BY code"
    with get_conn() as conn:
        rows = conn.execute(q).fetchall()
    return [Position(**dict(r)) for r in rows]


# ─────────────────────────── asset_allocation ───────────────────────

def get_asset_allocation(code: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM asset_allocation WHERE code=?", (code,)).fetchone()
    return dict(row) if row else None


def all_asset_allocation() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM asset_allocation WHERE target_weight > 0 ORDER BY code").fetchall()
    return [dict(r) for r in rows]


def set_asset_allocation(code: str, target_weight: float, category: str = "",
                         max_weight: float | None = None,
                         min_weight: float | None = None) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO asset_allocation(code,category,target_weight,max_weight,min_weight)"
            " VALUES(?,?,?,?,?)"
            " ON CONFLICT(code) DO UPDATE SET category=excluded.category,"
            " target_weight=excluded.target_weight, max_weight=excluded.max_weight,"
            " min_weight=excluded.min_weight",
            (code, category, target_weight, max_weight, min_weight))


# ─────────────────────────── account_funds ─────────────────────────

def insert_cash(change_type: str, amount: float, source_type: str,
                date: str | None = None, note: str = "") -> float:
    """记一笔现金变动，返回记账后余额。amount 带符号（流入+ / 流出-）。
    source_type: trade（由 record_trade 自动生成）/ deposit / withdraw / manual_adjust。"""
    date = date or _today()
    with get_conn() as conn:
        prev = conn.execute(
            "SELECT balance FROM account_funds ORDER BY id DESC LIMIT 1").fetchone()
        balance = (prev["balance"] if prev else 0.0) + amount
        conn.execute(
            "INSERT INTO account_funds(date,change_type,amount,balance,source_type,note)"
            " VALUES(?,?,?,?,?,?)", (date, change_type, amount, balance, source_type, note))
    return balance


def get_cash() -> float:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT balance FROM account_funds ORDER BY id DESC LIMIT 1").fetchone()
    return row["balance"] if row else 0.0


def get_account_funds(start: str | None = None, end: str | None = None,
                      change_type: str | None = None) -> list[dict]:
    """按日期区间/变动类型查现金台账（月度总结统计当月投入用）。"""
    q = "SELECT * FROM account_funds"
    conds, params = [], []
    if start:
        conds.append("date>=?")
        params.append(start)
    if end:
        conds.append("date<=?")
        params.append(end)
    if change_type:
        conds.append("change_type=?")
        params.append(change_type)
    if conds:
        q += " WHERE " + " AND ".join(conds)
    q += " ORDER BY date, id"
    with get_conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [dict(r) for r in rows]


# ─────────────────────────── snapshots ─────────────────────────────

def insert_snapshot(s: PortfolioSnapshot) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO portfolio_snapshots"
            "(date,total_asset,stock_value,stock_cost,cash,position_ratio,"
            " profit_loss,profit_rate,max_drawdown)"
            " VALUES(?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(date) DO UPDATE SET total_asset=excluded.total_asset,"
            " stock_value=excluded.stock_value, stock_cost=excluded.stock_cost,"
            " cash=excluded.cash, position_ratio=excluded.position_ratio,"
            " profit_loss=excluded.profit_loss, profit_rate=excluded.profit_rate,"
            " max_drawdown=excluded.max_drawdown",
            (s.date, s.total_asset, s.stock_value, s.stock_cost, s.cash,
             s.position_ratio, s.profit_loss, s.profit_rate, s.max_drawdown))


def get_snapshots(limit: int = 365) -> list[PortfolioSnapshot]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM portfolio_snapshots ORDER BY date DESC LIMIT ?",
            (limit,)).fetchall()
    return [PortfolioSnapshot(**dict(r)) for r in rows]


def get_latest_snapshot() -> PortfolioSnapshot | None:
    rows = get_snapshots(limit=1)
    return rows[0] if rows else None


def get_snapshots_range(start: str, end: str) -> list[PortfolioSnapshot]:
    """按日期区间取快照（升序），月度总结用。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM portfolio_snapshots WHERE date>=? AND date<=? ORDER BY date",
            (start, end)).fetchall()
    return [PortfolioSnapshot(**dict(r)) for r in rows]


def get_snapshot_on_or_before(date: str) -> PortfolioSnapshot | None:
    """取 date 当天或之前最近的一条快照（月初对照点可能不是交易日）。"""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM portfolio_snapshots WHERE date<=? ORDER BY date DESC LIMIT 1",
            (date,)).fetchone()
    return PortfolioSnapshot(**dict(row)) if row else None


def max_total_asset_before(date: str) -> float:
    """截至 date（含）的历史 total_asset 最大值，用于算 max_drawdown。"""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT MAX(total_asset) AS m FROM portfolio_snapshots WHERE date<=?",
            (date,)).fetchone()
    return row["m"] if row and row["m"] is not None else 0.0


# ─────────────────────────── cash_plan ──────────────────────────────

def get_cash_plan() -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM cash_plan WHERE id=1").fetchone()
    return dict(row) if row else None


def set_cash_plan(min_cash: float, monthly_invest_amount: float,
                  emergency_months: float,
                  monthly_invest_capacity: float | None = None) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO cash_plan(id,min_cash,monthly_invest_amount,emergency_months,"
            "monthly_invest_capacity) VALUES(1,?,?,?,?)"
            " ON CONFLICT(id) DO UPDATE SET min_cash=excluded.min_cash,"
            " monthly_invest_amount=excluded.monthly_invest_amount,"
            " emergency_months=excluded.emergency_months,"
            " monthly_invest_capacity=excluded.monthly_invest_capacity",
            (min_cash, monthly_invest_amount, emergency_months,
             monthly_invest_capacity))


# ─────────────────────────── strategy_config ───────────────────────

def get_strategy_params(strategy_name: str) -> dict[str, float]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT param_name,param_value FROM strategy_config WHERE strategy_name=?",
            (strategy_name,)).fetchall()
    return {r["param_name"]: r["param_value"] for r in rows}


def set_strategy_param(strategy_name: str, param_name: str, value: float) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO strategy_config(strategy_name,param_name,param_value)"
            " VALUES(?,?,?)"
            " ON CONFLICT(strategy_name,param_name) DO UPDATE SET param_value=excluded.param_value",
            (strategy_name, param_name, value))


# ─────────────────────────── investment_plan ───────────────────────

def get_investment_plans(active_only: bool = False) -> list[dict]:
    q = ("SELECT code,frequency,normal_amount,boost_ratio,weekday,status,start_date"
         " FROM investment_plan")
    if active_only:
        q += " WHERE status != 'disabled'"
    q += " ORDER BY code"
    with get_conn() as conn:
        rows = conn.execute(q).fetchall()
    return [dict(r) for r in rows]


def get_investment_plan(code: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT code,frequency,normal_amount,boost_ratio,weekday,status,start_date"
            " FROM investment_plan WHERE code=?", (code,)).fetchone()
    return dict(row) if row else None


def set_investment_plan(code: str, frequency: str = "weekly",
                        normal_amount: float = 0.0, boost_ratio: float = 1.5,
                        weekday: str | None = None, status: str = "active",
                        start_date: str | None = None) -> None:
    """start_date 传 None 时保留该计划原有的起始日（首次创建则记为今天），
    避免每次改金额都把纪律统计的起点悄悄推后。"""
    start_date = start_date or (
        (get_investment_plan(code) or {}).get("start_date") or _today())
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO investment_plan"
            "(code,frequency,normal_amount,boost_ratio,weekday,status,start_date)"
            " VALUES(?,?,?,?,?,?,?)"
            " ON CONFLICT(code) DO UPDATE SET frequency=excluded.frequency,"
            " normal_amount=excluded.normal_amount, boost_ratio=excluded.boost_ratio,"
            " weekday=excluded.weekday, status=excluded.status,"
            " start_date=excluded.start_date",
            (code, frequency, normal_amount, boost_ratio, weekday, status, start_date))


def delete_investment_plan(code: str) -> bool:
    """只删除计划配置；执行实例、交易和持仓属于历史事实，必须保留。"""
    with get_conn() as conn:
        cursor = conn.execute(
            "DELETE FROM investment_plan WHERE code=?", (code,))
        return cursor.rowcount > 0


# ─────────────────────────── dca_checkin ────────────────────────────

def insert_checkin(date: str, code: str, status: str = "DONE", note: str = "") -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO dca_checkin(date,code,status,note) VALUES(?,?,?,?)",
            (date, code, status, note))
        return cur.lastrowid


def get_checkins(code: str | None = None, since: str | None = None) -> list[dict]:
    q = "SELECT * FROM dca_checkin"
    conds, params = [], []
    if code:
        conds.append("code=?")
        params.append(code)
    if since:
        conds.append("date>=?")
        params.append(since)
    if conds:
        q += " WHERE " + " AND ".join(conds)
    q += " ORDER BY date"
    with get_conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [dict(r) for r in rows]


# ─────────────────── 价格历史 / 多周期指标 / 溢价历史 ────────────────

def record_price(date: str, code: str, price, pct_from_high) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO etf_price_history(ts,date,code,price,pct_from_high)"
            " VALUES(?,?,?,?,?)", (_now(), date, code, price, pct_from_high))


def get_price_on_or_before(code: str, date: str) -> float | None:
    """取 date 当天或之前最近的场内价。

    扫描行情可能存在于 etf_price_history 或 daily_position_report；两者统一按日期
    选最新值。同日优先 daily_position_report，避免价格历史缺行时错误回退到成本价。
    """
    with get_conn() as conn:
        row = conn.execute(
            "SELECT price FROM ("
            " SELECT date,id,price,0 AS source_priority FROM etf_price_history"
            " WHERE code=? AND date<=? AND price IS NOT NULL"
            " UNION ALL"
            " SELECT date,id,current_price AS price,1 AS source_priority"
            " FROM daily_position_report"
            " WHERE code=? AND date<=? AND current_price IS NOT NULL"
            ") ORDER BY date DESC,source_priority DESC,id DESC LIMIT 1",
            (code, date, code, date)).fetchone()
    return row["price"] if row else None


def upsert_range_metric(date: str, code: str, range_type: str, high, high_date,
                        low, low_date, current, pct_from_high, pct_above_low,
                        position_pct) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO range_metrics(date,code,range_type,high,high_date,low,low_date,"
            "current,pct_from_high,pct_above_low,position_pct)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(date,code,range_type) DO UPDATE SET high=excluded.high,"
            " high_date=excluded.high_date, low=excluded.low, low_date=excluded.low_date,"
            " current=excluded.current, pct_from_high=excluded.pct_from_high,"
            " pct_above_low=excluded.pct_above_low, position_pct=excluded.position_pct",
            (date, code, range_type, high, high_date, low, low_date, current,
             pct_from_high, pct_above_low, position_pct))


def get_range_metrics(code: str, range_type: str | None = None,
                      limit: int = 400) -> list[dict]:
    q = "SELECT * FROM range_metrics WHERE code=?"
    params = [code]
    if range_type:
        q += " AND range_type=?"
        params.append(range_type)
    q += " ORDER BY date DESC LIMIT ?"
    params.append(limit)
    with get_conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [dict(r) for r in rows]


def record_premium(date: str, code: str, market_price, iopv, premium_pct,
                   level: str, source: str = "akshare", data_status: str = "ok",
                   unit_nav: float | None = None) -> None:
    now = _now()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO premium_history(date,code,market_price,iopv,unit_nav,premium_pct,level,source,"
            " data_status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(code,date) DO UPDATE SET market_price=excluded.market_price,"
            " iopv=excluded.iopv,unit_nav=COALESCE(excluded.unit_nav,premium_history.unit_nav),"
            " premium_pct=excluded.premium_pct,level=excluded.level,"
            " source=excluded.source,data_status=excluded.data_status,updated_at=excluded.updated_at",
            (date, code, market_price, iopv, unit_nav, premium_pct, level, source,
             data_status, now, now))
        _update_premium_stats(conn, date, code)


def upsert_unit_nav(date: str, code: str, unit_nav: float,
                    source: str = "akshare_unit_nav") -> None:
    """增量补充官方单位净值，不覆盖同日已记录的场内价、IOPV和溢价。"""
    now = _now()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO premium_history(date,code,unit_nav,source,data_status,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?)"
            " ON CONFLICT(code,date) DO UPDATE SET unit_nav=excluded.unit_nav,"
            " updated_at=excluded.updated_at",
            (date, code, unit_nav, source, "ok", now, now),
        )


def _update_premium_stats(conn, date: str, code: str) -> None:
    """保存该日期向前180天的统计快照，历史回补时也能形成当时可见的滚动统计。"""
    rows = conn.execute(
        "SELECT premium_pct FROM premium_history WHERE code=? AND date<=?"
        " AND date>=date(?, '-180 days') AND premium_pct IS NOT NULL"
        " AND COALESCE(data_status,'ok')='ok' ORDER BY premium_pct",
        (code, date, date)).fetchall()
    values = [float(row["premium_pct"]) for row in rows]
    current_row = conn.execute(
        "SELECT premium_pct FROM premium_history WHERE code=? AND date=?",
        (code, date)).fetchone()
    if not values or not current_row or current_row["premium_pct"] is None:
        return
    import statistics
    from monitor.strategy.premium_analysis import _quantile
    current = float(current_row["premium_pct"])
    conn.execute(
        "UPDATE premium_history SET avg_180=?,median_180=?,p75_180=?,p90_180=?,"
        " percentile_180=? WHERE code=? AND date=?",
        (statistics.fmean(values), _quantile(values, .5), _quantile(values, .75),
         _quantile(values, .9), sum(v <= current for v in values) / len(values) * 100,
         code, date))


def backfill_premium_statistics() -> None:
    """为迁移前已有的有效溢价记录补齐180日滚动统计；已有统计时不重复计算。"""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT code,date FROM premium_history WHERE premium_pct IS NOT NULL"
            " AND COALESCE(data_status,'ok')='ok' AND percentile_180 IS NULL"
            " ORDER BY code,date").fetchall()
        for row in rows:
            _update_premium_stats(conn, row["date"], row["code"])


def get_premium_history(code: str, days: int = 365) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT p.* FROM premium_history p WHERE p.code=?"
            " AND p.date >= date('now', ?)"
            " AND p.id=(SELECT MAX(p2.id) FROM premium_history p2"
            " WHERE p2.code=p.code AND p2.date=p.date)"
            " ORDER BY p.date",
            (code, f"-{days} days")).fetchall()
    return [dict(r) for r in rows]


def avg_premium(code: str, days: int = 365) -> float | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT AVG(p.premium_pct) AS avg_pct FROM premium_history p WHERE p.code=?"
            " AND p.date >= date('now', ?) AND p.premium_pct IS NOT NULL"
            " AND COALESCE(p.data_status,'ok')='ok'"
            " AND p.id=(SELECT MAX(p2.id) FROM premium_history p2"
            " WHERE p2.code=p.code AND p2.date=p.date)",
            (code, f"-{days} days")).fetchone()
    return row["avg_pct"] if row and row["avg_pct"] is not None else None


def get_premium_thresholds(code: str | None) -> dict | None:
    if not code:
        return None
    with get_conn() as conn:
        row = conn.execute(
            "SELECT warning,high,extreme FROM qdii_premium_thresholds WHERE code=?",
            (code,)).fetchone()
    if not row:
        return None
    value = dict(row)
    return {**value, "normal_max": value["warning"],
            "warning_max": value["high"], "danger_max": value["extreme"]}


def set_premium_thresholds(code: str, warning: float, high: float,
                           extreme: float) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO qdii_premium_thresholds(code,warning,high,extreme) VALUES(?,?,?,?)"
            " ON CONFLICT(code) DO UPDATE SET warning=excluded.warning,high=excluded.high,"
            " extreme=excluded.extreme", (code, warning, high, extreme))


def upsert_overnight_reference(date: str, benchmark: str, change_pct) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO overnight_reference(date,benchmark,change_pct) VALUES(?,?,?)"
            " ON CONFLICT(date,benchmark) DO UPDATE SET change_pct=excluded.change_pct",
            (date, benchmark, change_pct))


def get_overnight_reference(date: str | None = None) -> list[dict]:
    date = date or _today()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM overnight_reference WHERE date=?", (date,)).fetchall()
    return [dict(r) for r in rows]


# ─────────────────────── daily_position_report ──────────────────────

def upsert_daily_report(row: dict) -> None:
    """row 需含全部列（见 _SCHEMA daily_position_report），date+code 冲突时覆盖。"""
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO daily_position_report(date,code,name,current_price,price_status,"
            "range_position_pct,position_zone,attention_level,valuation_status,"
            "valuation_source,valuation_note,rule_name,signal_reason,strategy_version)"
            " VALUES(:date,:code,:name,:current_price,:price_status,"
            ":range_position_pct,:position_zone,:attention_level,:valuation_status,"
            ":valuation_source,:valuation_note,:rule_name,:signal_reason,:strategy_version)"
            " ON CONFLICT(date,code) DO UPDATE SET name=excluded.name,"
            " current_price=excluded.current_price, price_status=excluded.price_status,"
            " range_position_pct=excluded.range_position_pct, position_zone=excluded.position_zone,"
            " attention_level=excluded.attention_level, valuation_status=excluded.valuation_status,"
            " valuation_source=excluded.valuation_source, valuation_note=excluded.valuation_note,"
            " rule_name=excluded.rule_name, signal_reason=excluded.signal_reason,"
            " strategy_version=excluded.strategy_version",
            row)


def get_daily_reports(days: int = 30, code: str | None = None) -> list[dict]:
    q = "SELECT * FROM daily_position_report WHERE date >= date('now', ?)"
    params = [f"-{days} days"]
    if code:
        q += " AND code=?"
        params.append(code)
    q += " ORDER BY date DESC, code"
    with get_conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [dict(r) for r in rows]


def get_daily_report(date: str, code: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM daily_position_report WHERE date=? AND code=?",
            (date, code)).fetchone()
    return dict(row) if row else None


def upsert_market_state(date: str, market_state: str, note: str = "") -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO market_state_daily(date,market_state,note) VALUES(?,?,?)"
            " ON CONFLICT(date) DO UPDATE SET market_state=excluded.market_state,"
            " note=excluded.note",
            (date, market_state, note))


def get_market_state(date: str | None = None) -> dict | None:
    date = date or _today()
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM market_state_daily WHERE date=?", (date,)).fetchone()
    return dict(row) if row else None


# ─────────────────────────── signal_history ──────────────────────────

def record_signal(code: str, signal_type: str, level: str, reason: str,
                  signal_value: float | None = None,
                  replace_same_day: bool = False) -> None:
    with get_conn() as conn:
        if replace_same_day:
            row = conn.execute(
                "SELECT id FROM signal_history WHERE code=? AND signal_type=?"
                " AND substr(ts,1,10)=? ORDER BY id DESC LIMIT 1",
                (code, signal_type, _today())).fetchone()
            if row:
                conn.execute(
                    "UPDATE signal_history SET ts=?,level=?,signal_value=?,reason=?,"
                    " strategy_version=? WHERE id=?",
                    (_now(), level, signal_value, reason, STRATEGY_VERSION, row["id"]))
                return
        conn.execute(
            "INSERT INTO signal_history(ts,code,signal_type,level,signal_value,reason,strategy_version)"
            " VALUES(?,?,?,?,?,?,?)",
            (_now(), code, signal_type, level, signal_value, reason, STRATEGY_VERSION))


def recent_signals(limit: int = 20) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM signal_history ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_latest_signal(code: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM signal_history WHERE code=? ORDER BY id DESC LIMIT 1",
            (code,)).fetchone()
    return dict(row) if row else None


def ack_signal(signal_id: int, handled: bool = False) -> None:
    """标记信号已查看，handled=True 时同时标记已处理。"""
    with get_conn() as conn:
        if handled:
            conn.execute(
                "UPDATE signal_history SET viewed_at=COALESCE(viewed_at,?), handled_at=?"
                " WHERE id=?", (_now(), _now(), signal_id))
        else:
            conn.execute(
                "UPDATE signal_history SET viewed_at=? WHERE id=? AND viewed_at IS NULL",
                (_now(), signal_id))


# ─────────────────────────── notification_log ────────────────────────

def get_last_send_time(code: str, signal_type: str) -> str | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT last_send_time FROM notification_log WHERE code=? AND signal_type=?",
            (code, signal_type)).fetchone()
    return row["last_send_time"] if row else None


def touch_notification_log(code: str, signal_type: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO notification_log(code,signal_type,last_send_time) VALUES(?,?,?)"
            " ON CONFLICT(code,signal_type) DO UPDATE SET last_send_time=excluded.last_send_time",
            (code, signal_type, _now()))


# ─────────────────────────── system_config ───────────────────────────

def get_system_config(key: str, default: str | None = None) -> str | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT value FROM system_config WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_system_config(key: str, value: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO system_config(key,value) VALUES(?,?)"
            " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def all_system_config() -> dict[str, str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT key,value FROM system_config").fetchall()
    return {r["key"]: r["value"] for r in rows}


# ─────────────────────────── 备份 ──────────────────────────────────

def backup_db(backup_dir=None) -> str | None:
    """把当前 db 复制到 backup/etf_invest_YYYYMMDD.db，返回备份路径。"""
    if not DB_PATH.exists():
        return None
    backup_dir = backup_dir or (MONITOR_DIR / "backup")
    backup_dir.mkdir(exist_ok=True)
    stamp = _date.today().strftime("%Y%m%d")
    dst = backup_dir / f"etf_invest_{stamp}.db"
    shutil.copy2(DB_PATH, dst)
    return str(dst)
