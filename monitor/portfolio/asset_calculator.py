"""
实时资产计算：给定价格，算每只 ETF 的市值/盈亏/收益率，以及账户总览。

价格来源解耦：核心函数接收一个 {code: price} 字典（便于离线测试），
需要实时价时用 live_prices() 复用上一轮的 fetch.get_realtime_snapshot（Phase 2 会
把行情正式接进来）。资产计算只依赖“价格 + 持仓 + 现金”，不关心价格怎么来的。
"""
from __future__ import annotations

from datetime import date as _date

from monitor import database as db
from monitor.database.models import PortfolioSnapshot


def replay_realized_profit(trades, initial_shares: float = 0.0,
                           initial_avg_cost: float = 0.0) -> tuple[float, bool]:
    """按 position 使用的加权平均法重放交易，返回已实现盈亏与口径完整性。"""
    shares = float(initial_shares)
    avg_cost = float(initial_avg_cost)
    realized = 0.0
    complete = True
    for trade in trades:
        quantity = float(trade.shares)
        if trade.action == "buy":
            new_shares = shares + quantity
            avg_cost = (
                (shares * avg_cost + quantity * float(trade.price)) / new_shares
                if new_shares > 0 else 0.0
            )
            shares = new_shares
            continue
        if quantity > shares + 1e-9:
            # 缺少期初持仓事实时不伪造卖出成本。
            complete = False
            quantity = max(0.0, shares)
        realized += (
            (float(trade.price) - avg_cost) * quantity - float(trade.fee or 0)
        )
        shares -= quantity
        if shares <= 1e-9:
            shares, avg_cost = 0.0, 0.0
    return round(realized, 2), complete


def realized_profit(user_id: int) -> tuple[float, bool]:
    """从用户交易事实计算已实现盈亏；持仓校准只作为其后的重放基线。"""
    trades = db.get_trades(user_id)
    grouped: dict[tuple[int | None, str], list] = {}
    for trade in trades:
        grouped.setdefault((trade.instrument_id, trade.code), []).append(trade)

    # 零持仓仍保留在 position 投影中；将仅有校准后交易的标的也纳入。
    for position in db.get_positions(user_id, nonzero=False):
        grouped.setdefault((position.instrument_id, position.code), [])

    total = 0.0
    complete = True
    for (instrument_id, _code), rows in grouped.items():
        adjustment = (
            db.get_latest_adjustment_by_instrument(user_id, int(instrument_id))
            if instrument_id is not None else None
        )
        if adjustment:
            eligible = [row for row in rows if row.date > adjustment.effective_date]
            # 校准覆盖之前的持仓历史，早期已实现结果无法由当前基线验证。
            complete = complete and not any(
                row.action == "sell" and row.date <= adjustment.effective_date
                for row in rows
            )
            value, valid = replay_realized_profit(
                eligible, adjustment.shares, adjustment.avg_cost)
        else:
            value, valid = replay_realized_profit(rows)
        total += value
        complete = complete and valid
    return round(total, 2), complete


def calculate(user_id: int | dict[str, float],
              prices: dict[str, float] | None = None) -> dict:
    """
    计算完整资产画像。

    Returns:
        {
          "positions": [ {code, name, shares, avg_cost, price, market_value,
                          profit_loss, profit_rate}, ... ],
          "stock_value", "cash", "total_asset",
          "cash_ratio", "equity_ratio",  # 现金/权益占总资产比例 0~1
          "total_cost", "total_profit_loss", "total_profit_rate",
          "missing_prices": [codes 缺价的],
        }
    """
    if prices is None:
        user_id, prices = None, user_id
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id if isinstance(user_id, int) else None)
    positions = db.get_positions(user_id, nonzero=True)
    info = {e.code: e for e in db.all_etf_info()}

    rows = []
    stock_value = 0.0
    total_cost = 0.0
    missing = []

    for pos in positions:
        price = prices.get(pos.code)
        if price is None:
            missing.append(pos.code)
            price = pos.avg_cost  # 缺价时按成本估值，避免整体崩掉
        mv = pos.value_at(price)
        cost_val = pos.shares * pos.avg_cost
        stock_value += mv
        total_cost += cost_val
        rows.append({
            "code": pos.code,
            "name": info[pos.code].name if pos.code in info else pos.code,
            "shares": pos.shares,
            "avg_cost": round(pos.avg_cost, 4),
            "price": round(price, 4),
            "market_value": round(mv, 2),
            "profit_loss": round(pos.profit_loss(price), 2),
            "profit_rate": round(pos.profit_rate(price), 4),
        })

    cash = db.get_cash(user_id)
    total = stock_value + cash
    total_pl = stock_value - total_cost
    for row in rows:
        row["current_total_ratio"] = round(row["market_value"] / total, 4) if total > 0 else 0.0
        row["current_equity_ratio"] = (
            round(row["market_value"] / stock_value, 4) if stock_value > 0 else 0.0
        )

    realized, profit_complete = realized_profit(user_id)
    unrealized = round(total_pl, 2)
    return {
        "positions": rows,
        "stock_value": round(stock_value, 2),
        "cash": round(cash, 2),
        "total_asset": round(total, 2),
        "cash_ratio": round(cash / total, 4) if total > 0 else 0.0,
        "equity_ratio": round(stock_value / total, 4) if total > 0 else 0.0,
        # 兼容历史快照字段；新代码统一使用 equity_ratio。
        "position_ratio": round(stock_value / total, 4) if total > 0 else 0.0,
        "total_cost": round(total_cost, 2),
        "total_profit_loss": round(total_pl, 2),
        "total_profit_rate": round(total_pl / total_cost, 4) if total_cost > 0 else 0.0,
        "missing_prices": missing,
        "unrealized_profit": unrealized,
        "realized_profit": realized,
        "total_profit": round(realized + unrealized, 2),
        "profit_data_complete": profit_complete,
    }


def live_prices(codes: list[str]) -> dict[str, float]:
    """从Query Service读取Worker最近缓存；不访问外部行情源。"""
    from monitor.market_data import market_data_query
    snap = market_data_query.get_latest_quotes(codes)
    return {c: v["price"] for c, v in snap.items() if v.get("price") is not None}


def calculate_from_stored_prices(user_id: int | str | None = None,
                                 as_of: str | None = None) -> dict:
    """用数据库中截至指定日期的最近价格计算资产，不发起实时行情请求。

    Dashboard、财富规划等只读页面必须共用这个入口，避免一处使用最新价格重算、
    另一处读取旧的 portfolio_snapshots，导致同一时刻显示不同的总资产。
    """
    if isinstance(user_id, str) and as_of is None:
        user_id, as_of = None, user_id
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    d = as_of or _date.today().strftime("%Y-%m-%d")
    positions = db.get_positions(user_id, nonzero=True)
    prices = {
        p.code: db.get_price_on_or_before(p.code, d) or p.avg_cost
        for p in positions
    }
    return calculate(user_id, prices)


def snapshot(user_id: int | dict[str, float], prices: dict[str, float] | None = None,
             date: str | None = None) -> dict:
    """算一次资产画像并写入 portfolio_snapshots（每日快照），返回画像。

    max_drawdown = (今日 total_asset − 历史峰值) / 历史峰值，<=0。历史峰值取
    "今天之前的历史最大值" 和 "今天自己" 两者中较大的一个，不需要额外维护峰值表。
    stock_cost 一并存下来，多年后回看某天的收益率不用依赖会被后续交易重算覆盖的
    portfolio 当前值。
    """
    if isinstance(user_id, dict):
        user_id, prices, date = None, user_id, prices if isinstance(prices, str) else date
    from monitor.user_scope import scoped_user_id
    user_id = scoped_user_id(user_id)
    d = date or _date.today().strftime("%Y-%m-%d")
    a = calculate(user_id, prices)

    prev_peak = db.max_total_asset_before(user_id, d)
    peak = max(prev_peak, a["total_asset"])
    max_drawdown = round((a["total_asset"] - peak) / peak, 4) if peak > 0 else 0.0

    db.insert_snapshot(PortfolioSnapshot(
        date=d, total_asset=a["total_asset"], stock_value=a["stock_value"],
        stock_cost=a["total_cost"], cash=a["cash"],
        # portfolio_snapshots.position_ratio 是历史列名，存储含义为权益占总资产比例。
        position_ratio=a["equity_ratio"], profit_loss=a["total_profit_loss"],
        profit_rate=a["total_profit_rate"], max_drawdown=max_drawdown), user_id)
    return a


# ─────────────────────────── 文本输出 ──────────────────────────────

def format_holdings(a: dict) -> str:
    """当前持仓明细块。"""
    lines = ["=" * 32, "当前持仓", ""]
    if not a["positions"]:
        lines.append("（暂无持仓）")
    for p in a["positions"]:
        sign = "+" if p["profit_rate"] >= 0 else ""
        lines += [
            f"{p['code']} {p['name']}",
            f"持仓：{p['shares']:,.0f} 份",
            f"成本：{p['avg_cost']:.4f}",
            f"现价：{p['price']:.4f}",
            f"市值：{p['market_value']:,.2f}",
            f"收益：{sign}{p['profit_rate']*100:.1f}%（{p['profit_loss']:+,.2f}）",
            "",
        ]
    lines.append("=" * 32)
    return "\n".join(lines)


def format_overview(a: dict) -> str:
    """资产总览块。"""
    ratio = a["equity_ratio"] * 100
    cash_ratio = 100 - ratio
    return "\n".join([
        "=" * 32, "资产总览", "",
        f"总资产  ：{a['total_asset']:,.2f}",
        f"股票市值：{a['stock_value']:,.2f}（{ratio:.1f}%）",
        f"现金    ：{a['cash']:,.2f}（{cash_ratio:.1f}%）",
        f"浮动盈亏：{a['total_profit_loss']:+,.2f}（{a['total_profit_rate']*100:+.1f}%）",
        "=" * 32,
    ])
