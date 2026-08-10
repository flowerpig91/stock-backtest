"""
持仓服务：模式A（流水）+ 模式B（同步）双真相源，portfolio 是两者推导出的计算缓存。

record_trade()（模式A）写 trade_logs，sync_position()（模式B）写 position_sync_logs，
两者都各自"只增不改"，从不互相覆盖。当前持仓统一由 recalculate_position() 算出：

    trade_logs ────────┐
                        ▼
                  recalculate_position() ──→ portfolio（计算缓存）
                        ▲
    position_sync_logs ─┘（人工同步 = 重放的新起点，不覆盖、不删除 trade_logs）

取 position_sync_logs 里最新一条同步记录作为重放基准（没有则从 0 开始），
再把该同步日期之后的 trade_logs 按买/卖公式重放上去，得到最终 shares/avg_cost。

现金记账只有一条路径：record_trade() 写完 trade_logs 后，在同一次调用里自动生成
对应的 account_funds 记录（source_type='trade'）；deposit()/withdraw() 各自只写
account_funds（source_type='deposit'/'withdraw'）。不提供任何"只改现金不管交易"
的旁路，避免"买入一次、现金减两次"的重复记账。

成本算法固定为加权平均（cost_method='weighted'）：
  买入：new_cost = (old_shares*old_cost + buy_shares*buy_price) / (old_shares + buy_shares)
  卖出：数量减少，平均成本不变（已实现盈亏单独返回）。
"""
from __future__ import annotations

from datetime import date as _date

from monitor import database as db
from monitor.database.models import TradeLog, PositionSyncLog, Position


def deposit(user_id: int, amount: float, date: str | None = None, note: str = "入金",
            change_type: str = "deposit") -> float:
    """入金，返回现金余额。"""
    if amount <= 0:
        raise ValueError("入金金额必须为正")
    if change_type not in {"deposit", "income", "transfer_in", "dividend"}:
        raise ValueError("无效的现金流入类型")
    return db.insert_cash(
        user_id, change_type, amount, change_type, date or _today(), note)


def withdraw(user_id: int, amount: float, date: str | None = None,
             note: str = "出金") -> float:
    """出金，返回现金余额。"""
    if amount <= 0:
        raise ValueError("出金金额必须为正")
    return db.insert_cash(
        user_id, "withdraw", -amount, "withdraw", date or _today(), note)


def record_trade(user_id: int, code: str, action: str, shares: float, price: float,
                 fee: float = 0.0, date: str | None = None, note: str = "",
                 plan_execution_id: int | None = None,
                 execution_type: str = "unclassified",
                 source: str = "manual",
                 source_reference: str | None = None) -> dict:
    """
    记录一笔买/卖（模式A）。自动写 trade_logs + 对应的 account_funds，
    并重算该标的的当前持仓（recalculate_position）。

    Returns:
        {code, action, shares, price, avg_cost, position_shares,
         cash_change, cash_balance, realized_pnl}
    """
    from monitor.instrument_service import instrument_id_for_code
    instrument_id = instrument_id_for_code(code)
    action = action.lower()
    if action not in ("buy", "sell"):
        raise ValueError("action 必须是 buy 或 sell")
    if shares <= 0 or price <= 0:
        raise ValueError("shares 和 price 必须为正")

    date = date or _today()
    gross = round(shares * price, 4)

    if action == "buy":
        net_amount = round(gross + fee, 2)      # 实际扣款
        cash_change = -net_amount
    else:  # sell
        current = db.get_position_by_instrument(user_id, instrument_id)
        if current and shares > current.shares + 1e-9:
            raise ValueError(f"卖出数量 {shares} 超过持仓 {current.shares}（{code}）")
        net_amount = round(gross - fee, 2)       # 实际到账
        cash_change = net_amount

    # 1) 交易事实（唯一真相源之一，只增不改）
    db.insert_trade(TradeLog(date=date, code=code, action=action, shares=shares,
                             price=price, gross_amount=gross, fee=fee,
                             net_amount=net_amount, note=note,
                             plan_execution_id=plan_execution_id,
                             execution_type=execution_type, source=source,
                             source_reference=source_reference,
                             instrument_id=instrument_id), user_id)
    # 2) 现金：record_trade 是唯一自动写入口，调用方不用也不该再手工记一笔
    cash_balance = db.insert_cash(user_id, action, cash_change, "trade", date,
                                  note=f"{action} {code} {shares}@{price}")
    # 3) 重算持仓（唯一写 portfolio 的入口）
    pos = recalculate_position(user_id, code)
    if plan_execution_id is not None:
        from monitor import investment_budget
        from monitor import plan_execution_service
        execution = plan_execution_service.refresh_execution_status(
            user_id, plan_execution_id, as_of=date)
        if execution and execution.get("budget_id"):
            investment_budget.refresh_actual(int(execution["budget_id"]))
    if action == "buy" and execution_type in {"scheduled_dca", "enhanced_dca"}:
        from monitor import investment_budget
        period_budget = investment_budget.get_budget(date[:7], refresh=False)
        if period_budget:
            investment_budget.refresh_actual(int(period_budget["id"]))

    realized_pnl = 0.0
    if action == "sell" and pos:
        # 已实现盈亏 = (卖出价 - 卖出前的平均成本) * 卖出份额 - 手续费；
        # 卖出前成本 = 重算后 avg_cost（加权平均法卖出不改变成本），直接用当前值即可。
        realized_pnl = round((price - pos["avg_cost"]) * shares - fee, 2)

    return {
        "code": code, "action": action, "shares": shares, "price": price,
        "avg_cost": pos["avg_cost"] if pos else 0.0,
        "position_shares": pos["shares"] if pos else 0.0,
        "cash_change": round(cash_change, 2), "cash_balance": round(cash_balance, 2),
        "realized_pnl": realized_pnl,
    }


def sync_position(user_id: int, code: str, shares: float, avg_cost: float,
                  date: str | None = None, note: str = "") -> dict:
    """
    快速同步持仓（模式B）。只插入 position_sync_logs，不直接改 portfolio——
    真正的 portfolio 更新经 recalculate_position() 统一完成，和模式A 共用同一条计算路径。
    """
    if shares < 0 or avg_cost < 0:
        raise ValueError("shares 和 avg_cost 不能为负")
    from monitor.instrument_service import instrument_id_for_code
    instrument_id = instrument_id_for_code(code)
    date = date or _today()
    db.insert_position_sync(PositionSyncLog(
        date=date, code=code, shares=shares, avg_cost=avg_cost,
        source="manual_sync", note=note,
        instrument_id=instrument_id), user_id)
    return recalculate_position(user_id, code)


def recalculate_position(user_id: int, code: str) -> dict:
    """
    portfolio 的唯一写入口。取 position_sync_logs 最新一条作为重放基准
    （没有则从 0 开始），重放该基准之后的 trade_logs，得到最终 shares/avg_cost。
    """
    from monitor.instrument_service import instrument_id_for_code
    instrument_id = instrument_id_for_code(code)
    latest_sync = db.get_latest_sync_by_instrument(user_id, instrument_id)
    if latest_sync:
        shares, cost, since = latest_sync.shares, latest_sync.avg_cost, latest_sync.date
    else:
        shares, cost, since = 0.0, 0.0, None

    trades = db.get_trades_by_instrument(
        user_id, instrument_id, since=since)
    for t in trades:
        if t.action == "buy":
            new_shares = shares + t.shares
            cost = (shares * cost + t.shares * t.price) / new_shares if new_shares else 0.0
            shares = new_shares
        else:  # sell
            shares -= t.shares
            if shares <= 1e-9:
                shares, cost = 0.0, 0.0

    if latest_sync:
        position_source = (
            "broker_sync" if latest_sync.source == "broker_sync" else "manual_adjust"
        )
        source_as_of = latest_sync.date
        source_reference = str(latest_sync.id) if latest_sync.id is not None else None
    else:
        position_source = "trade_replay"
        source_as_of = trades[-1].date if trades else None
        source_reference = str(trades[-1].id) if trades and trades[-1].id else None
    pos = Position(code=code, shares=round(shares, 4), avg_cost=round(cost, 6),
                   cost_method="weighted", position_source=position_source,
                   source_as_of=source_as_of, source_reference=source_reference,
                   instrument_id=instrument_id)
    db.upsert_position(pos, user_id)
    return {"code": code, "shares": pos.shares, "avg_cost": pos.avg_cost}


def get_positions(user_id: int) -> list[Position]:
    """当前非零持仓。"""
    return db.get_positions(user_id, nonzero=True)


def get_position(user_id: int, code: str) -> Position | None:
    return db.get_position(user_id, code)


def _today() -> str:
    return _date.today().strftime("%Y-%m-%d")
