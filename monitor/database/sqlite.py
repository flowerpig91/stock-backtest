"""
SQLite 数据中心：连接、建表、种子数据、增删查、备份。

设计取向：轻量、零第三方依赖（标准库 sqlite3），一个文件承载“数据层”的全部读写。
上层（position_service / asset_calculator / scan）只调用这里的函数，不直接写 SQL。

文件位置：monitor_data/monitor.db（见 config.DB_PATH）
"""
from __future__ import annotations

import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, date as _date

from monitor.config import DB_PATH, MONITOR_DIR, WATCHLIST
from monitor.database.models import (
    EtfInfo, TradeLog, Position, AccountFund, PortfolioSnapshot,
)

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

-- 交易流水：系统的“唯一真相源”，持仓与现金都由它推导
CREATE TABLE IF NOT EXISTS trade_logs (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    date    TEXT NOT NULL,
    code    TEXT NOT NULL,
    action  TEXT NOT NULL,      -- buy / sell
    shares  REAL NOT NULL,
    price   REAL NOT NULL,
    fee     REAL DEFAULT 0,
    amount  REAL NOT NULL,      -- 含费用的现金绝对额
    note    TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_trade_code_date ON trade_logs(code, date);

-- 持仓：由 trade_logs 自动维护，不手工改
CREATE TABLE IF NOT EXISTS portfolio (
    code          TEXT PRIMARY KEY,
    shares        REAL DEFAULT 0,
    avg_cost      REAL DEFAULT 0,
    target_weight REAL DEFAULT 0,   -- 目标权重 0~1（Phase 2 仓位控制）
    updated_at    TEXT
);

-- 现金台账：deposit/withdraw 手动，buy/sell 由记账自动写入
CREATE TABLE IF NOT EXISTS account_funds (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    date        TEXT NOT NULL,
    change_type TEXT NOT NULL,      -- deposit/withdraw/buy/sell/dividend
    amount      REAL NOT NULL,      -- 带符号：流入+ 流出-
    balance     REAL NOT NULL,      -- 记账后余额
    note        TEXT DEFAULT ''
);

-- 每日资产快照：资产曲线/回撤/月度总结的原料
CREATE TABLE IF NOT EXISTS portfolio_snapshots (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    date           TEXT NOT NULL,
    total_asset    REAL,
    stock_value    REAL,
    cash           REAL,
    position_ratio REAL,
    profit_loss    REAL,
    profit_rate    REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_snapshot_date ON portfolio_snapshots(date);

-- 策略参数：规则入库，改参数不改代码
CREATE TABLE IF NOT EXISTS strategy_config (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    strategy_name TEXT NOT NULL,
    param_name    TEXT NOT NULL,
    param_value   REAL NOT NULL,
    UNIQUE(strategy_name, param_name)
);

-- 定投计划：每只 ETF 的定投频率/常规金额/加码倍数
CREATE TABLE IF NOT EXISTS investment_plan (
    code          TEXT PRIMARY KEY,
    frequency     TEXT DEFAULT 'weekly',   -- weekly / monthly
    normal_amount REAL DEFAULT 0,
    boost_ratio   REAL DEFAULT 1.5
);

-- ── 上一轮已有，保留 ──
CREATE TABLE IF NOT EXISTS etf_price_history (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT NOT NULL,
    date          TEXT NOT NULL,
    code          TEXT NOT NULL,
    price         REAL,
    iopv          REAL,
    premium       REAL,
    pct_from_high REAL
);
CREATE INDEX IF NOT EXISTS idx_price_code_date ON etf_price_history(code, date);

CREATE TABLE IF NOT EXISTS signal_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    code        TEXT NOT NULL,
    signal_type TEXT NOT NULL,
    level       TEXT,
    reason      TEXT
);
CREATE INDEX IF NOT EXISTS idx_signal_code_ts ON signal_history(code, ts);
"""


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today() -> str:
    return _date.today().strftime("%Y-%m-%d")


def init_db() -> None:
    """建表并写入种子数据（幂等）。每次启动调用一次即可。"""
    with get_conn() as conn:
        conn.executescript(_SCHEMA)
    seed_etf_info()
    seed_strategy_config()
    seed_investment_plan()


# ─────────────────────────── 种子数据 ──────────────────────────────

# ETF 元信息：名称/is_qdii 取自关注列表，其余在此补齐
_ETF_SEED = {
    "510300": ("A股",  "宽基",   "CSI300",     "CNY"),
    "513100": ("QDII", "成长",   "NASDAQ100",  "USD"),
    "513500": ("QDII", "宽基",   "SP500",      "USD"),
    "513650": ("QDII", "宽基",   "SP500",      "USD"),
    "513050": ("QDII", "互联网", "中国互联网50", "CNY"),
}

# 策略参数种子（与 config 语义一致，单位见注释）。策略层从这里读，改参数不改代码。
_STRATEGY_SEED = {
    "premium":  {"green_max": 1.5, "yellow_max": 3.0, "red_max": 5.0},  # 溢价率 %
    "drawdown": {"watch": -10.0, "opportunity": -15.0, "extreme": -25.0},  # 距高点 %
    "cash":     {"red": 10.0, "yellow": 30.0, "green": 50.0},  # 现金比例 %
    # 纪律检查：追高（距高点 > -chase_gap% 且 RSI > chase_rsi）；
    #           恐慌机会（距高点 < panic_drop% 且 RSI < panic_rsi）
    "discipline": {"chase_gap": 5.0, "chase_rsi": 70.0,
                   "panic_drop": -20.0, "panic_rsi": 35.0},
    # 仓位控制：实际权重超出目标 over_band 个百分点算超配
    "allocation": {"over_band": 5.0},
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


def seed_investment_plan() -> None:
    """为关注列表建默认定投计划（仅当不存在时插入）：每周 1000 元，加码 1.5×。"""
    with get_conn() as conn:
        for w in WATCHLIST:
            conn.execute(
                "INSERT OR IGNORE INTO investment_plan(code,frequency,normal_amount,boost_ratio)"
                " VALUES(?,?,?,?)", (w["code"], "weekly", 1000.0, 1.5))


# ─────────────────────────── etf_info ──────────────────────────────

def get_etf_info(code: str) -> EtfInfo | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM etf_info WHERE code=?", (code,)).fetchone()
    return EtfInfo(**dict(row)) if row else None


def all_etf_info() -> list[EtfInfo]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM etf_info ORDER BY code").fetchall()
    return [EtfInfo(**dict(r)) for r in rows]


# ─────────────────────────── trade_logs ────────────────────────────

def insert_trade(t: TradeLog) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO trade_logs(date,code,action,shares,price,fee,amount,note)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (t.date, t.code, t.action, t.shares, t.price, t.fee, t.amount, t.note))
        return cur.lastrowid


def get_trades(code: str | None = None) -> list[TradeLog]:
    with get_conn() as conn:
        if code:
            rows = conn.execute(
                "SELECT * FROM trade_logs WHERE code=? ORDER BY id", (code,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM trade_logs ORDER BY id").fetchall()
    return [TradeLog(**dict(r)) for r in rows]


# ─────────────────────────── portfolio ─────────────────────────────

def upsert_position(p: Position) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO portfolio(code,shares,avg_cost,target_weight,updated_at)"
            " VALUES(?,?,?,?,?)"
            " ON CONFLICT(code) DO UPDATE SET shares=excluded.shares,"
            " avg_cost=excluded.avg_cost, target_weight=excluded.target_weight,"
            " updated_at=excluded.updated_at",
            (p.code, p.shares, p.avg_cost, p.target_weight, p.updated_at or _now()))


def set_target_weight(code: str, weight: float) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO portfolio(code,shares,avg_cost,target_weight,updated_at)"
            " VALUES(?,0,0,?,?)"
            " ON CONFLICT(code) DO UPDATE SET target_weight=excluded.target_weight",
            (code, weight, _now()))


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


# ─────────────────────────── account_funds ─────────────────────────

def insert_cash(change_type: str, amount: float, date: str | None = None,
                note: str = "") -> float:
    """记一笔现金变动，返回记账后余额。amount 带符号（流入+ / 流出-）。"""
    date = date or _today()
    with get_conn() as conn:
        prev = conn.execute(
            "SELECT balance FROM account_funds ORDER BY id DESC LIMIT 1").fetchone()
        balance = (prev["balance"] if prev else 0.0) + amount
        conn.execute(
            "INSERT INTO account_funds(date,change_type,amount,balance,note)"
            " VALUES(?,?,?,?,?)", (date, change_type, amount, balance, note))
    return balance


def get_cash() -> float:
    """当前现金余额（最近一条台账的 balance；无记录则 0）。"""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT balance FROM account_funds ORDER BY id DESC LIMIT 1").fetchone()
    return row["balance"] if row else 0.0


# ─────────────────────────── snapshots ─────────────────────────────

def insert_snapshot(s: PortfolioSnapshot) -> None:
    """写入每日快照（同日覆盖）。"""
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO portfolio_snapshots"
            "(date,total_asset,stock_value,cash,position_ratio,profit_loss,profit_rate)"
            " VALUES(?,?,?,?,?,?,?)"
            " ON CONFLICT(date) DO UPDATE SET total_asset=excluded.total_asset,"
            " stock_value=excluded.stock_value, cash=excluded.cash,"
            " position_ratio=excluded.position_ratio, profit_loss=excluded.profit_loss,"
            " profit_rate=excluded.profit_rate",
            (s.date, s.total_asset, s.stock_value, s.cash,
             s.position_ratio, s.profit_loss, s.profit_rate))


def get_snapshots(limit: int = 365) -> list[PortfolioSnapshot]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM portfolio_snapshots ORDER BY date DESC LIMIT ?",
            (limit,)).fetchall()
    return [PortfolioSnapshot(**dict(r)) for r in rows]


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

def get_investment_plans() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT code,frequency,normal_amount,boost_ratio FROM investment_plan"
            " ORDER BY code").fetchall()
    return [dict(r) for r in rows]


def get_investment_plan(code: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT code,frequency,normal_amount,boost_ratio FROM investment_plan"
            " WHERE code=?", (code,)).fetchone()
    return dict(row) if row else None


def set_investment_plan(code: str, frequency: str = "weekly",
                        normal_amount: float = 0.0, boost_ratio: float = 1.5) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO investment_plan(code,frequency,normal_amount,boost_ratio)"
            " VALUES(?,?,?,?)"
            " ON CONFLICT(code) DO UPDATE SET frequency=excluded.frequency,"
            " normal_amount=excluded.normal_amount, boost_ratio=excluded.boost_ratio",
            (code, frequency, normal_amount, boost_ratio))


# ─────────────────── 上一轮的价格/信号记录（保留）──────────────────

def record_price(date: str, code: str, price, iopv, premium, pct_from_high) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO etf_price_history(ts,date,code,price,iopv,premium,pct_from_high)"
            " VALUES(?,?,?,?,?,?,?)",
            (_now(), date, code, price, iopv, premium, pct_from_high))


def record_signal(code: str, signal_type: str, level: str, reason: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO signal_history(ts,code,signal_type,level,reason)"
            " VALUES(?,?,?,?,?)", (_now(), code, signal_type, level, reason))


def recent_signals(limit: int = 20) -> list[tuple]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT ts,code,signal_type,level,reason FROM signal_history"
            " ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [tuple(r) for r in rows]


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
