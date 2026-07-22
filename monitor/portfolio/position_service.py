"""
持仓服务：由交易流水自动计算持仓与平均成本，不手工维护 shares。

唯一写入口 record_trade()：
  1. 写入 trade_logs
  2. 重算 portfolio 的 shares / avg_cost
  3. 在 account_funds 自动记一笔现金变动（买 -，卖 +）

平均成本公式（买入）：
  new_cost = (old_shares*old_cost + buy_shares*buy_price) / (old_shares + buy_shares)
卖出：数量减少，平均成本不变（已实现盈亏单独返回）。

现金：
  deposit()/withdraw() 手动出入金；买卖由 record_trade 自动扣加。
"""
from __future__ import annotations

from datetime import date as _date

from monitor import database as db
from monitor.database.models import TradeLog, Position


def deposit(amount: float, date: str | None = None, note: str = "入金") -> float:
    """入金，返回现金余额。"""
    if amount <= 0:
        raise ValueError("入金金额必须为正")
    return db.insert_cash("deposit", amount, date or _today(), note)


def withdraw(amount: float, date: str | None = None, note: str = "出金") -> float:
    """出金，返回现金余额。"""
    if amount <= 0:
        raise ValueError("出金金额必须为正")
    return db.insert_cash("withdraw", -amount, date or _today(), note)


def record_trade(code: str, action: str, shares: float, price: float,
                 fee: float = 0.0, date: str | None = None, note: str = "") -> dict:
    """
    记录一笔买/卖，自动更新持仓与现金。

    Returns:
        {code, action, shares, price, avg_cost, position_shares,
         cash_change, cash_balance, realized_pnl}
    """
    action = action.lower()
    if action not in ("buy", "sell"):
        raise ValueError("action 必须是 buy 或 sell")
    if shares <= 0 or price <= 0:
        raise ValueError("shares 和 price 必须为正")

    date = date or _today()
    pos = db.get_position(code)
    old_shares = pos.shares if pos else 0.0
    old_cost = pos.avg_cost if pos else 0.0
    target_weight = pos.target_weight if pos else 0.0

    realized_pnl = 0.0

    if action == "buy":
        gross = shares * price
        amount = gross + fee                      # 现金流出（含费用）
        new_shares = old_shares + shares
        new_cost = (old_shares * old_cost + gross) / new_shares
        cash_change = -amount
    else:  # sell
        if shares > old_shares + 1e-9:
            raise ValueError(f"卖出数量 {shares} 超过持仓 {old_shares}（{code}）")
        gross = shares * price
        amount = gross - fee                      # 现金流入（扣费用）
        new_shares = old_shares - shares
        new_cost = old_cost if new_shares > 1e-9 else 0.0
        realized_pnl = (price - old_cost) * shares - fee
        cash_change = amount

    # 1) 交易流水
    db.insert_trade(TradeLog(date=date, code=code, action=action, shares=shares,
                             price=price, fee=fee, amount=amount, note=note))
    # 2) 持仓
    db.upsert_position(Position(code=code, shares=round(new_shares, 4),
                               avg_cost=round(new_cost, 6),
                               target_weight=target_weight))
    # 3) 现金
    cash_balance = db.insert_cash(action, cash_change, date,
                                  note=f"{action} {code} {shares}@{price}")

    return {
        "code": code, "action": action, "shares": shares, "price": price,
        "avg_cost": round(new_cost, 4), "position_shares": round(new_shares, 4),
        "cash_change": round(cash_change, 2), "cash_balance": round(cash_balance, 2),
        "realized_pnl": round(realized_pnl, 2),
    }


def get_positions() -> list[Position]:
    """当前非零持仓。"""
    return db.get_positions(nonzero=True)


def get_position(code: str) -> Position | None:
    return db.get_position(code)


def rebuild_from_trades() -> None:
    """
    从零重放全部 trade_logs 重建 portfolio（数据校准/迁移用）。
    不动 account_funds，只重算持仓与成本。
    """
    trades = db.get_trades()
    state: dict[str, dict] = {}
    for t in trades:
        s = state.setdefault(t.code, {"shares": 0.0, "cost": 0.0})
        if t.action == "buy":
            gross = t.shares * t.price
            new_shares = s["shares"] + t.shares
            s["cost"] = (s["shares"] * s["cost"] + gross) / new_shares if new_shares else 0.0
            s["shares"] = new_shares
        else:
            s["shares"] -= t.shares
            if s["shares"] <= 1e-9:
                s["shares"], s["cost"] = 0.0, 0.0
    for code, s in state.items():
        db.upsert_position(Position(code=code, shares=round(s["shares"], 4),
                                   avg_cost=round(s["cost"], 6)))


def _today() -> str:
    return _date.today().strftime("%Y-%m-%d")
