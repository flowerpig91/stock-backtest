"""月度投资预算服务。

预算表达用户本周期准备投入多少；actual_amount 只统计归属该预算的基础定投和规则增强，
自主买入不计入预算执行。历史 plan_execution 一旦固化，不因预算修改而重写。
"""
from __future__ import annotations

import re
from datetime import datetime

from monitor import database as db

_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
VALID_STATUSES = {"active", "closed"}


def get_budget(period: str, refresh: bool = True) -> dict | None:
    _validate_period(period)
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM investment_budget WHERE period=?", (period,)
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    return refresh_actual(result["id"]) if refresh else result


def get_budget_by_id(budget_id: int, refresh: bool = True) -> dict | None:
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM investment_budget WHERE id=?", (budget_id,)
        ).fetchone()
    if row is None:
        return None
    result = dict(row)
    return refresh_actual(result["id"]) if refresh else result


def list_budgets(limit: int = 24, refresh: bool = True) -> list[dict]:
    with db.get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM investment_budget ORDER BY period DESC LIMIT ?",
            (max(1, int(limit)),),
        ).fetchall()
    result = [dict(row) for row in rows]
    if refresh:
        return [refresh_actual(row["id"]) for row in result]
    return result


def set_budget(
    period: str,
    planned_amount: float,
    status: str = "active",
    note: str = "",
) -> dict:
    _validate_period(period)
    if planned_amount < 0:
        raise ValueError("投资预算不能为负")
    if status not in VALID_STATUSES:
        raise ValueError("预算状态必须是 active 或 closed")
    now = _now()
    with db.get_conn() as conn:
        conn.execute(
            "INSERT INTO investment_budget("
            "period,planned_amount,actual_amount,status,note,created_at,updated_at"
            ") VALUES(?,?,0,?,?,?,?)"
            " ON CONFLICT(period) DO UPDATE SET"
            " planned_amount=excluded.planned_amount,status=excluded.status,"
            " note=excluded.note,updated_at=excluded.updated_at",
            (period, round(float(planned_amount), 2), status, note, now, now),
        )
    result = get_budget(period)
    assert result is not None
    return result


def refresh_actual(budget_id: int) -> dict:
    """按预算月份从交易事实重算；manual_buy/rebalance 不进入预算执行。"""
    with db.get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM investment_budget WHERE id=?", (budget_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"投资预算 {budget_id} 不存在")
        actual = float(conn.execute(
            "SELECT COALESCE(SUM(t.net_amount),0)"
            " FROM trade_logs t WHERE t.date LIKE ? AND t.action='buy'"
            " AND t.execution_type IN ('scheduled_dca','enhanced_dca')",
            (f"{row['period']}%",),
        ).fetchone()[0] or 0.0)
        conn.execute(
            "UPDATE investment_budget SET actual_amount=?,updated_at=? WHERE id=?",
            (round(actual, 2), _now(), budget_id),
        )
        updated = conn.execute(
            "SELECT * FROM investment_budget WHERE id=?", (budget_id,)
        ).fetchone()
    return dict(updated)


def budget_summary(period: str) -> dict | None:
    budget = get_budget(period)
    if budget is None:
        return None
    planned = float(budget["planned_amount"] or 0.0)
    actual = float(budget["actual_amount"] or 0.0)
    with db.get_conn() as conn:
        committed = float(conn.execute(
            "SELECT COALESCE(SUM(suggested_amount),0) FROM plan_execution"
            " WHERE budget_id=? AND advice_generated_at IS NOT NULL",
            (budget["id"],),
        ).fetchone()[0] or 0.0)
        base_actual = float(conn.execute(
            "SELECT COALESCE(SUM(t.net_amount),0)"
            " FROM trade_logs t WHERE t.date LIKE ? AND t.action='buy'"
            " AND t.execution_type='scheduled_dca'",
            (f"{budget['period']}%",),
        ).fetchone()[0] or 0.0)
        enhanced_actual = float(conn.execute(
            "SELECT COALESCE(SUM(t.net_amount),0)"
            " FROM trade_logs t WHERE t.date LIKE ? AND t.action='buy'"
            " AND t.execution_type='enhanced_dca'",
            (f"{budget['period']}%",),
        ).fetchone()[0] or 0.0)
    return {
        **budget,
        "committed_amount": round(committed, 2),
        "remaining_amount": round(max(0.0, planned - actual), 2),
        "uncommitted_amount": round(max(0.0, planned - committed), 2),
        "completion_rate": round(actual / planned, 4) if planned > 0 else None,
        "base_actual_amount": round(base_actual, 2),
        "enhanced_actual_amount": round(enhanced_actual, 2),
    }


def monthly_budget_status(period: str) -> dict:
    """返回预算生命周期事实，不评价用户纪律。"""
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
