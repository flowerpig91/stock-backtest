"""投资账户月度入金计划。

数据库沿用历史名称 investment_budget，但 planned_amount 表示本月计划向投资账户
补充的外部资金，actual_amount 表示实际外部入金。它不是 ETF 买入上限，也不参与
定投建议缩放；ETF 投入需求统一来自 active investment_plan。
"""
from __future__ import annotations

import re
from datetime import datetime

from monitor import database as db

_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
VALID_STATUSES = {"active", "closed"}


def get_budget(period: str, refresh: bool = True,
               user_id: int | None = None) -> dict | None:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    _validate_period(period)
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM investment_budget WHERE user_id=? AND period=?",
            (user_id, period)
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    return refresh_actual(result["id"], user_id) if refresh else result


def get_budget_by_id(budget_id: int, refresh: bool = True,
                     user_id: int | None = None) -> dict | None:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM investment_budget WHERE user_id=? AND id=?",
            (user_id, budget_id)
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    return refresh_actual(result["id"], user_id) if refresh else result


def list_budgets(limit: int = 24, refresh: bool = True,
                 user_id: int | None = None) -> list[dict]:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM investment_budget WHERE user_id=? "
            "ORDER BY period DESC LIMIT ?", (user_id, max(1, int(limit))),
        ).fetchall()
    result = [dict(row) for row in rows]
    if refresh:
        return [refresh_actual(row["id"], user_id) for row in result]
    return result


def set_budget(
    period: str,
    planned_amount: float,
    status: str = "active",
    note: str = "",
    user_id: int | None = None,
) -> dict:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    _validate_period(period)
    if planned_amount < 0:
        raise ValueError("计划入金不能为负")
    if status not in VALID_STATUSES:
        raise ValueError("预算状态必须是 active 或 closed")
    now = _now()
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO investment_budget("
            "period,planned_amount,actual_amount,status,note,created_at,updated_at,user_id"
            ") VALUES(?,?,0,?,?,?,?,?)"
            " ON CONFLICT(user_id,period) DO UPDATE SET"
            " planned_amount=excluded.planned_amount,status=excluded.status,"
            " note=excluded.note,updated_at=excluded.updated_at",
            (period, round(float(planned_amount), 2), status, note, now, now,
             user_id),
        )
    result = get_budget(period, user_id=user_id)
    assert result is not None
    return result


def refresh_actual(budget_id: int, user_id: int | None = None) -> dict:
    """按月份从现金流水重算实际外部入金，不使用 ETF 交易金额。"""
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM investment_budget WHERE user_id=? AND id=?",
            (user_id, budget_id)
        ).fetchone()
        if row is None:
            raise ValueError(f"投资预算 {budget_id} 不存在")
        actual = float(conn.execute(
            "SELECT COALESCE(SUM(CASE WHEN amount>0 THEN amount ELSE 0 END),0)"
            " FROM account_funds WHERE user_id=? AND date LIKE ?"
            " AND change_type IN ('deposit','income','transfer_in')",
            (user_id, f"{row['period']}%"),
        ).fetchone()[0] or 0.0)
        conn.execute(
            "UPDATE investment_budget SET actual_amount=?,updated_at=? "
            "WHERE user_id=? AND id=?",
            (round(actual, 2), _now(), user_id, budget_id),
        )
        updated = conn.execute(
            "SELECT * FROM investment_budget WHERE user_id=? AND id=?",
            (user_id, budget_id)
        ).fetchone()
    return dict(updated)


def budget_summary(period: str, user_id: int | None = None) -> dict | None:
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    budget = get_budget(period, user_id=user_id)
    if budget is None:
        return None
    planned = float(budget["planned_amount"] or 0.0)
    actual = float(budget["actual_amount"] or 0.0)
    with db.get_conn() as conn:
        base_actual = float(conn.execute(
            "SELECT COALESCE(SUM(t.net_amount),0)"
            " FROM trade_logs t WHERE t.user_id=? AND t.date LIKE ? AND t.action='buy'"
            " AND t.execution_type='scheduled_dca'",
            (user_id, f"{budget['period']}%"),
        ).fetchone()[0] or 0.0)
        enhanced_actual = float(conn.execute(
            "SELECT COALESCE(SUM(t.net_amount),0)"
            " FROM trade_logs t WHERE t.user_id=? AND t.date LIKE ? AND t.action='buy'"
            " AND t.execution_type='enhanced_dca'",
            (user_id, f"{budget['period']}%"),
        ).fetchone()[0] or 0.0)
    return {
        **budget,
        # 兼容旧接口字段；入金计划不再承诺或限制 ETF 建议金额。
        "committed_amount": 0.0,
        "remaining_amount": round(max(0.0, planned - actual), 2),
        "uncommitted_amount": round(max(0.0, planned - actual), 2),
        "completion_rate": round(actual / planned, 4) if planned > 0 else None,
        "base_actual_amount": round(base_actual, 2),
        "enhanced_actual_amount": round(enhanced_actual, 2),
    }


def monthly_budget_status(period: str) -> dict:
    """返回入金计划生命周期事实，不评价纪律或 ETF 执行情况。"""
    budget = budget_summary(period)
    if budget is None:
        return {
            "period": period,
            "configured": False,
            "planned_amount": None,
            "actual_amount": 0.0,
            "remaining_amount": None,
            "completion_rate": None,
            "budget_status": "unconfigured",
        }

    planned = float(budget.get("planned_amount") or 0.0)
    actual = float(budget.get("actual_amount") or 0.0)
    remaining = max(0.0, planned - actual)
    if budget.get("status") == "closed":
        status = "closed"
    elif actual > planned:
        status = "overspent"
    elif planned > 0 and remaining <= 0:
        status = "exhausted"
    else:
        status = "active"
    return {
        "period": period,
        "configured": True,
        "planned_amount": round(planned, 2),
        "actual_amount": round(actual, 2),
        "remaining_amount": round(remaining, 2),
        "completion_rate": (
            round(actual / planned, 4) if planned > 0 else None
        ),
        "budget_status": status,
        "source_status": budget.get("status"),
        "semantic_type": "account_funding_plan",
        "note": budget.get("note") or "",
        "committed_amount": round(
            float(budget.get("committed_amount") or 0.0), 2),
        "uncommitted_amount": round(
            float(budget.get("uncommitted_amount") or 0.0), 2),
        "base_actual_amount": round(
            float(budget.get("base_actual_amount") or 0.0), 2),
        "enhanced_actual_amount": round(
            float(budget.get("enhanced_actual_amount") or 0.0), 2),
    }


def _validate_period(period: str) -> None:
    if not _PERIOD_RE.fullmatch(period or ""):
        raise ValueError("预算周期格式必须是 YYYY-MM")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
