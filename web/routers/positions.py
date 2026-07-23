"""
持仓管理：持仓列表 / 记一笔（模式A）/ 快速同步（模式B）/ 出入金 / 流水查看。

**没有直接写 account_funds 的接口**——现金变动只能是"记一笔交易的副产物"或
"显式出入金"，从入口上杜绝"买入一次、现金减两次"的重复记账。
"""
from __future__ import annotations

from datetime import date as _date

from fastapi import APIRouter, HTTPException, Query

from monitor import database as db
from monitor.portfolio import position_service as ps
from web.schemas import CashIn, PositionSyncIn, TradeIn, TradePlanLinkIn

router = APIRouter(tags=["positions"])


@router.get("/positions")
def list_positions() -> dict:
    from monitor.portfolio import asset_calculator as ac

    today = _date.today().strftime("%Y-%m-%d")
    positions = db.get_positions(nonzero=True)
    prices = {p.code: db.get_price_on_or_before(p.code, today) or p.avg_cost
              for p in positions}
    return ac.calculate(prices)


@router.post("/trades")
def create_trade(body: TradeIn) -> dict:
    """记一笔买/卖（模式A）。内部同时写 trade_logs + account_funds 并重算持仓。"""
    try:
        return ps.record_trade(body.code, body.action, body.shares, body.price,
                               fee=body.fee, date=body.date, note=body.note,
                               plan_execution_id=body.plan_execution_id,
                               execution_type=body.execution_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/trades")
def list_trades(code: str | None = None, limit: int = Query(default=200, le=1000)) -> list[dict]:
    from dataclasses import asdict
    trades = db.get_trades(code=code)
    from monitor import plan_execution_service as execution_service
    executions = {
        row["id"]: row for row in execution_service.list_execution_instances()
    }
    names = {item.code: item.name for item in db.all_etf_info()}
    # 仅接口展示按交易日期倒序；底层 get_trades 仍保持正序，供持仓重放计算使用。
    trades.sort(key=lambda t: (t.date, t.id or 0), reverse=True)
    result = []
    for trade in trades[:limit]:
        row = asdict(trade)
        execution = executions.get(trade.plan_execution_id)
        row["plan_execution"] = (
            {
                "id": execution["id"],
                "code": execution["code"],
                "name": names.get(execution["code"], execution["code"]),
                "scheduled_date": execution["scheduled_date"],
                "planned_amount": execution["planned_amount"],
                "status": execution["status"],
            }
            if execution else None
        )
        result.append(row)
    return result


@router.patch("/trades/{trade_id}/plan-execution")
def link_trade_to_plan(trade_id: int, body: TradePlanLinkIn) -> dict:
    """只更新计划关联元数据；交易金额、现金和持仓均不重放、不修改。"""
    from monitor import plan_execution_service as execution_service

    try:
        return execution_service.associate_trade(
            trade_id, body.plan_execution_id, body.execution_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/positions/{code}/sync")
def sync_position(code: str, body: PositionSyncIn) -> dict:
    """快速同步持仓（模式B）。写 position_sync_logs 作为重算起点，
    不覆盖也不删除任何 trade_logs——两个真相源各自只增不改。"""
    try:
        return ps.sync_position(code, body.shares, body.avg_cost,
                                date=body.date, note=body.note)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/positions/{code}/sync-logs")
def list_sync_logs(code: str) -> list[dict]:
    latest = db.get_latest_sync(code)
    if not latest:
        return []
    from dataclasses import asdict
    return [asdict(latest)]


@router.post("/cash")
def change_cash(body: CashIn) -> dict:
    try:
        if body.action == "withdraw":
            balance = ps.withdraw(
                body.amount, date=body.date, note=body.note or "出金")
        else:
            default_note = {
                "deposit": "入金",
                "income": "收入",
                "transfer_in": "账户转入",
            }[body.action]
            balance = ps.deposit(
                body.amount, date=body.date,
                note=body.note or default_note,
                change_type=body.action,
            )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"action": body.action, "amount": body.amount, "balance": balance}


@router.get("/cash")
def get_cash(start: str | None = None, end: str | None = None) -> dict:
    return {"balance": db.get_cash(), "records": db.get_account_funds(start, end)}


@router.get("/snapshots")
def list_snapshots(limit: int = Query(default=90, le=1000)) -> list[dict]:
    from dataclasses import asdict
    snaps = db.get_snapshots(limit=limit)
    return [asdict(s) for s in reversed(snaps)]   # 升序，方便前端直接画曲线
