"""MySQL 仓储使用的业务查询。

本模块只保存数据库查询与种子数据逻辑。连接、事务和 SQL 方言适配由
``orm_repository`` 与 ``sqlalchemy_compat`` 提供，不包含本地文件数据库实现。
"""
from __future__ import annotations

import logging
import json
from datetime import datetime, date as _date

from monitor.config import STRATEGY_VERSION
from monitor.database.models import (
    EtfInfo, TradeLog, PositionAdjustment, Position, AccountFund, PortfolioSnapshot,
)

logger = logging.getLogger(__name__)
def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today() -> str:
    return _date.today().strftime("%Y-%m-%d")


# ─────────────────────────── 种子数据 ──────────────────────────────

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
    "allocation": {"over_band": 5.0,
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


# ─────────────────────────── etf_info ──────────────────────────────

def get_etf_info(code: str) -> EtfInfo | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT e.code,e.name,COALESCE(e.market,i.market) AS market,e.type,"
            "e.index_name,COALESCE(e.currency,i.currency) AS currency,e.is_qdii,"
            "e.instrument_id FROM etf_catalog e LEFT JOIN instrument i "
            "ON i.instrument_id=e.instrument_id WHERE e.code=? AND e.enabled=1",
            (code,),
        ).fetchone()
    return EtfInfo(**dict(row)) if row else None


def all_etf_info() -> list[EtfInfo]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT e.code,e.name,COALESCE(e.market,i.market) AS market,e.type,"
            "e.index_name,COALESCE(e.currency,i.currency) AS currency,e.is_qdii,"
            "e.instrument_id FROM etf_catalog e LEFT JOIN instrument i "
            "ON i.instrument_id=e.instrument_id WHERE e.enabled=1 ORDER BY e.code"
        ).fetchall()
    return [EtfInfo(**dict(r)) for r in rows]


def upsert_etf_info(code: str, name: str, market: str = "A股",
                    typ: str = "", index_name: str = "",
                    currency: str = "CNY", is_qdii: bool = False) -> None:
    from monitor.instrument_service import instrument_id_for_code
    instrument_id = instrument_id_for_code(code, name=name)
    now = _now()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO etf_catalog(code,name,market,region,type,index_name,currency,"
            "is_qdii,instrument_id,enabled,search_keywords,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,1,?,?,?)"
            " ON CONFLICT(code) DO UPDATE SET name=excluded.name,"
            " market=excluded.market,type=excluded.type,index_name=excluded.index_name,"
            " currency=excluded.currency,is_qdii=excluded.is_qdii,"
            " instrument_id=excluded.instrument_id,enabled=1,"
            " search_keywords=excluded.search_keywords,updated_at=excluded.updated_at",
            (code, name, market,
             "overseas" if is_qdii or market.upper() in {"QDII", "US", "美股"} else "cn",
             typ, index_name, currency, 1 if is_qdii else 0, instrument_id,
             " ".join(filter(None, (code, name, index_name))), now, now))


# ─────────────────────────── watchlist ──────────────────────────────

def get_watchlist(user_id: int | None = None) -> list[dict]:
    from monitor.user_scope import current_user_id
    from monitor.watchlist_repository import list_active
    return list_active(user_id if user_id is not None else current_user_id())


def watchlist_codes(user_id: int | None = None) -> list[str]:
    return list(dict.fromkeys(r["code"] for r in get_watchlist(user_id)))


def get_watch_item(code: str, user_id: int | None = None) -> dict:
    from monitor.user_scope import scoped_user_id
    from monitor.watchlist_repository import get_active
    row = get_active(scoped_user_id(user_id), code)
    if row:
        return row
    return {"code": code, "name": code, "region": "cn", "qdii": False}


# ─────────────────────────── trade_logs ────────────────────────────

def insert_trade(t: TradeLog, user_id: int) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO trade_logs("
            "date,code,action,shares,price,gross_amount,fee,net_amount,note,"
            "plan_execution_id,execution_type,source,source_reference,user_id,instrument_id"
            ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (t.date, t.code, t.action, t.shares, t.price, t.gross_amount,
             t.fee, t.net_amount, t.note, t.plan_execution_id, t.execution_type,
             t.source, t.source_reference, user_id, t.instrument_id))
        return cur.lastrowid


def get_trades(user_id: int | None = None, code: str | None = None,
               since: str | None = None) -> list[TradeLog]:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    q = "SELECT * FROM trade_logs"
    conds, params = ["user_id=?"], [user_id]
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


# ─────────────────────── 持仓调整事实 ───────────────────────────────

def insert_position_adjustment(s: PositionAdjustment, user_id: int) -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO position_adjustment("
            "effective_date,code,shares,avg_cost,source,source_reference,note,"
            "created_at,user_id,instrument_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (s.effective_date, s.code, s.shares, s.avg_cost, s.source,
             s.source_reference, s.note, s.created_at or _now(), user_id,
             s.instrument_id))
        return cur.lastrowid


def get_latest_adjustment(user_id: int | None, code: str) -> PositionAdjustment | None:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM position_adjustment WHERE user_id=? AND code=? "
            "ORDER BY effective_date DESC, id DESC LIMIT 1",
            (user_id, code)).fetchone()
    return PositionAdjustment(**dict(row)) if row else None


def get_latest_adjustment_by_instrument(
        user_id: int, instrument_id: int) -> PositionAdjustment | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM position_adjustment "
            "WHERE user_id=? AND instrument_id=? "
            "ORDER BY effective_date DESC,id DESC LIMIT 1",
            (user_id, instrument_id)).fetchone()
    return PositionAdjustment(**dict(row)) if row else None


# ─────────────────────────── position ──────────────────────────────
# 只有 recalculate_position()（position_service.py）能调用 upsert_position，
# 其余代码只读，不直接改持仓。

def upsert_position(p: Position, user_id: int) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO `position`(code,shares,avg_cost,cost_method,updated_at,"
            "position_source,source_as_of,source_reference,user_id,instrument_id)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(user_id,code) DO UPDATE SET shares=excluded.shares,"
            " avg_cost=excluded.avg_cost, cost_method=excluded.cost_method,"
            " updated_at=excluded.updated_at,position_source=excluded.position_source,"
            " source_as_of=excluded.source_as_of,source_reference=excluded.source_reference,"
            " instrument_id=excluded.instrument_id",
            (p.code, p.shares, p.avg_cost, p.cost_method, p.updated_at or _now(),
             p.position_source, p.source_as_of, p.source_reference, user_id,
             p.instrument_id))


def get_position(user_id: int | None, code: str) -> Position | None:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM `position` WHERE user_id=? AND code=?",
            (user_id, code)).fetchone()
    return Position(**dict(row)) if row else None


def get_positions(user_id: int | None = None, nonzero: bool = True) -> list[Position]:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    q = "SELECT * FROM `position` WHERE user_id=?"
    if nonzero:
        q += " AND shares > 0"
    q += " ORDER BY code"
    with get_conn() as conn:
        rows = conn.execute(q, (user_id,)).fetchall()
    return [Position(**dict(r)) for r in rows]


def all_position_codes() -> list[str]:
    """System scheduler projection: expose only distinct held symbols, never amounts."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT code FROM `position` WHERE shares>0 ORDER BY code"
        ).fetchall()
    return [str(row["code"]) for row in rows]


# ─────────────────────────── asset_allocation ───────────────────────

# ─────────────────────────── account_funds ─────────────────────────

def insert_cash(user_id: int, change_type: str, amount: float, source_type: str,
                date: str | None = None, note: str = "") -> float:
    """记一笔现金变动，返回记账后余额。amount 带符号（流入+ / 流出-）。
    source_type: trade（由 record_trade 自动生成）/ deposit / withdraw / manual_adjust。"""
    date = date or _today()
    with get_conn() as conn:
        # Lock the stable account-owner row first. Locking only the latest ledger
        # row does not serialize two concurrent first-ever cash entries.
        conn.execute("SELECT id FROM users WHERE id=? FOR UPDATE", (user_id,)).fetchone()
        prev = conn.execute(
            "SELECT balance FROM account_funds WHERE user_id=? "
            "ORDER BY id DESC LIMIT 1 FOR UPDATE", (user_id,)).fetchone()
        balance = (prev["balance"] if prev else 0.0) + amount
        conn.execute(
            "INSERT INTO account_funds(date,change_type,amount,balance,source_type,note,user_id)"
            " VALUES(?,?,?,?,?,?,?)",
            (date, change_type, amount, balance, source_type, note, user_id))
    return balance


def get_cash(user_id: int | None = None) -> float:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT balance FROM account_funds WHERE user_id=? "
            "ORDER BY id DESC LIMIT 1", (user_id,)).fetchone()
    return row["balance"] if row else 0.0


def get_account_funds(user_id: int | None = None, start: str | None = None,
                      end: str | None = None,
                      change_type: str | None = None) -> list[dict]:
    """按日期区间/变动类型查现金台账（月度总结统计当月投入用）。"""
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    q = "SELECT * FROM account_funds"
    conds, params = ["user_id=?"], [user_id]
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

def insert_snapshot(s: PortfolioSnapshot, user_id: int) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO portfolio_snapshots"
            "(date,total_asset,stock_value,stock_cost,cash,position_ratio,"
            " profit_loss,profit_rate,max_drawdown,user_id)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(user_id,date) DO UPDATE SET total_asset=excluded.total_asset,"
            " stock_value=excluded.stock_value, stock_cost=excluded.stock_cost,"
            " cash=excluded.cash, position_ratio=excluded.position_ratio,"
            " profit_loss=excluded.profit_loss, profit_rate=excluded.profit_rate,"
            " max_drawdown=excluded.max_drawdown",
            (s.date, s.total_asset, s.stock_value, s.stock_cost, s.cash,
             s.position_ratio, s.profit_loss, s.profit_rate, s.max_drawdown,
             user_id))


def get_snapshots(user_id: int | None = None,
                  limit: int = 365) -> list[PortfolioSnapshot]:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM portfolio_snapshots WHERE user_id=? "
            "ORDER BY date DESC LIMIT ?", (user_id, limit)).fetchall()
    return [PortfolioSnapshot(**dict(r)) for r in rows]


def get_latest_snapshot(user_id: int) -> PortfolioSnapshot | None:
    rows = get_snapshots(user_id, limit=1)
    return rows[0] if rows else None


def get_snapshots_range(user_id: int | str, start: str,
                        end: str | None = None) -> list[PortfolioSnapshot]:
    """按日期区间取快照（升序），月度总结用。"""
    if end is None:
        user_id, start, end = None, user_id, start
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id if isinstance(user_id, int) else None)
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM portfolio_snapshots WHERE user_id=? AND date>=? "
            "AND date<=? ORDER BY date", (user_id, start, end)).fetchall()
    return [PortfolioSnapshot(**dict(r)) for r in rows]


def get_snapshot_on_or_before(user_id: int | str,
                              date: str | None = None) -> PortfolioSnapshot | None:
    """取 date 当天或之前最近的一条快照（月初对照点可能不是交易日）。"""
    if date is None:
        user_id, date = None, user_id
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id if isinstance(user_id, int) else None)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM portfolio_snapshots WHERE user_id=? AND date<=? "
            "ORDER BY date DESC LIMIT 1", (user_id, date)).fetchone()
    return PortfolioSnapshot(**dict(row)) if row else None


def max_total_asset_before(user_id: int | str, date: str | None = None) -> float:
    """截至 date（含）的历史 total_asset 最大值，用于算 max_drawdown。"""
    if date is None:
        user_id, date = None, user_id
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id if isinstance(user_id, int) else None)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT MAX(total_asset) AS m FROM portfolio_snapshots "
            "WHERE user_id=? AND date<=?", (user_id, date)).fetchone()
    return row["m"] if row and row["m"] is not None else 0.0


# ─────────────────────────── cash_plan ──────────────────────────────

def get_cash_plan(user_id: int | None = None) -> dict | None:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM cash_plan WHERE user_id=? LIMIT 1", (user_id,)).fetchone()
    return dict(row) if row else None


def set_cash_plan(user_id: int, min_cash: float, emergency_months: float,
                  monthly_invest_capacity: float | None = None,
                  investment_capacity_source: str | None = None) -> None:
    now = _now()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO cash_plan(user_id,min_cash,emergency_months,"
            "monthly_invest_capacity,investment_capacity_source,"
            "capacity_updated_at) VALUES(?,?,?,?,?,?)"
            " ON CONFLICT(user_id) DO UPDATE SET min_cash=excluded.min_cash,"
            " emergency_months=excluded.emergency_months,"
            " monthly_invest_capacity=excluded.monthly_invest_capacity,"
            " investment_capacity_source=excluded.investment_capacity_source,"
            " capacity_updated_at=excluded.capacity_updated_at",
            (user_id, min_cash, emergency_months, monthly_invest_capacity,
             investment_capacity_source, now))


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

def _plan_dict(row) -> dict:
    result = dict(row)
    try:
        execute = json.loads(result.get("execute_rule") or "{}")
    except (TypeError, ValueError):
        execute = {}
    try:
        boost = json.loads(result.get("boost_rule") or "{}")
    except (TypeError, ValueError):
        boost = {}
    result["weekday"] = execute.get("weekday")
    result["start_date"] = execute.get("start_date")
    result["boost_ratio"] = float(boost.get("max_multiplier") or 1.0)
    return result


def get_investment_plans(active_only: bool = False,
                         user_id: int | None = None) -> list[dict]:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    q = ("SELECT id,code,instrument_id,amount,frequency,"
         "execute_rule,boost_rule,status,created_at,updated_at"
         " FROM investment_plan")
    conditions = ["user_id=?"]
    params = [user_id]
    if active_only:
        conditions.append("status='active'")
    if conditions:
        q += " WHERE " + " AND ".join(conditions)
    q += " ORDER BY code"
    with get_conn() as conn:
        rows = conn.execute(q, params).fetchall()
    return [_plan_dict(r) for r in rows]


def get_investment_plan(code: str, user_id: int | None = None) -> dict | None:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    with get_conn() as conn:
        sql = ("SELECT id,code,instrument_id,amount,frequency,"
               "execute_rule,boost_rule,status,created_at,updated_at "
               "FROM investment_plan WHERE user_id=? AND code=? LIMIT 1")
        params = [user_id, code]
        row = conn.execute(
            sql, params).fetchone()
    return _plan_dict(row) if row else None


def get_investment_plan_by_id(plan_id: int,
                              user_id: int | None = None) -> dict | None:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id,code,instrument_id,amount,frequency,"
            "execute_rule,boost_rule,status,created_at,updated_at "
            "FROM investment_plan WHERE user_id=? AND id=? LIMIT 1",
            (user_id, plan_id),
        ).fetchone()
    return _plan_dict(row) if row else None


def set_investment_plan(code: str, frequency: str = "weekly",
                        amount: float = 0.0, boost_ratio: float = 1.5,
                        weekday: str | None = None, status: str = "active",
                        start_date: str | None = None,
                        user_id: int | None = None) -> None:
    """start_date 传 None 时保留该计划原有的起始日（首次创建则记为今天），
    避免每次改金额都把纪律统计的起点悄悄推后。"""
    from monitor.instrument_service import instrument_id_for_code
    instrument_id = instrument_id_for_code(code)
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    if status not in {"active", "paused", "ended"}:
        raise ValueError("无效的计划状态")
    start_date = start_date or (
        (get_investment_plan(code, user_id) or {}).get("start_date") or _today())
    now = _now()
    execute_rule = json.dumps({
        "frequency": frequency, "weekday": weekday, "start_date": start_date,
    }, ensure_ascii=False)
    boost_rule = json.dumps({
        "enabled": float(boost_ratio) > 1,
        "max_multiplier": float(boost_ratio),
    }, ensure_ascii=False)
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO investment_plan"
            "(user_id,instrument_id,code,amount,frequency,execute_rule,boost_rule,"
            "status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(user_id,instrument_id) DO UPDATE SET code=excluded.code,"
            " amount=excluded.amount,frequency=excluded.frequency,"
            " execute_rule=excluded.execute_rule,boost_rule=excluded.boost_rule,"
            " status=excluded.status,updated_at=excluded.updated_at",
            (user_id, instrument_id, code, amount, frequency, execute_rule,
             boost_rule, status, now, now))


def set_investment_plan_status_by_id(user_id: int, plan_id: int,
                                     status: str) -> dict | None:
    if status not in {"active", "paused", "ended"}:
        raise ValueError("无效的计划状态")
    with get_conn() as conn:
        cursor = conn.execute(
            "UPDATE investment_plan SET status=?,updated_at=? WHERE user_id=? AND id=?",
            (status, _now(), user_id, plan_id),
        )
    return get_investment_plan_by_id(plan_id, user_id) if cursor.rowcount else None


# ─────────────────── 价格历史 / 多周期指标 / 溢价历史 ────────────────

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

def get_last_send_time(code: str, signal_type: str,
                       user_id: int | None = None) -> str | None:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    with get_conn() as conn:
        row = conn.execute(
            "SELECT last_send_time FROM notification_log "
            "WHERE user_id=? AND code=? AND signal_type=?",
            (user_id, code, signal_type)).fetchone()
    return row["last_send_time"] if row else None


def touch_notification_log(code: str, signal_type: str,
                           user_id: int | None = None) -> None:
    from monitor.instrument_service import instrument_id_for_code
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    instrument_id = instrument_id_for_code(code) if code.isdigit() else None
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO notification_log(user_id,instrument_id,code,signal_type,last_send_time) "
            "VALUES(?,?,?,?,?) ON CONFLICT(user_id,code,signal_type) DO UPDATE SET "
            "instrument_id=excluded.instrument_id,last_send_time=excluded.last_send_time",
            (user_id, instrument_id, code, signal_type, _now()))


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
