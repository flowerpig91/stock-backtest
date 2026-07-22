"""
定投回测模块（Dollar-Cost Averaging Backtest）

面向长期投资者的核心回测：**如果我从某年开始，每月/每周固定金额买入，会怎样？**
优先级高于择时类（均线）策略——因为绝大多数长期投资者用的是定投，而非择时。

不依赖 backtesting.py：定投是简单的按期买入累积份额，用纯 pandas 实现更清晰、更快。

关键产出（投资者真正关心的持有体验）：
  - 累计投入 / 当前资产 / 收益率
  - 年化收益率（用现金流近似 XIRR）
  - 最大浮亏（账户市值相对累计投入的最深回撤）
  - 最长亏损周期（账户处于浮亏状态的最长连续月数）
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def run_dca_backtest(
    df: pd.DataFrame,
    monthly: float | None = None,
    weekly: float | None = None,
    start: str | None = None,
    end: str | None = None,
) -> dict:
    """
    模拟定期定额投资。monthly 与 weekly 二选一（都给则用 monthly）。

    Args:
        df:       OHLCV DataFrame（index 为日期）
        monthly:  每月投入金额（在每月首个交易日买入）
        weekly:   每周投入金额（在每周首个交易日买入）
        start:    定投起始日期 "YYYY-MM-DD"（默认数据起点）
        end:      定投结束日期 "YYYY-MM-DD"（默认数据终点）

    Returns:
        {
          "frequency":        "每月"|"每周",
          "amount":           float,
          "start", "end":     str,
          "num_contributions": int,
          "total_invested":   float,
          "final_value":      float,
          "profit":           float,
          "return_pct":       float,
          "annual_return_pct": float,     # 现金流加权年化（近似 XIRR）
          "max_paper_loss_pct": float,    # 最大浮亏（相对累计投入）
          "max_paper_loss_date": str | None,
          "longest_underwater_months": float,
          "shares": float,
        }
    """
    if monthly is None and weekly is None:
        monthly = 5000.0   # 合理默认：每月 5000

    close = df["Close"].astype(float).copy()
    if start:
        close = close[close.index >= pd.Timestamp(start)]
    if end:
        close = close[close.index <= pd.Timestamp(end)]
    if len(close) < 20:
        raise ValueError("定投回测所需数据不足（区间内交易日 < 20）")

    if monthly is not None:
        freq_label, amount = "每月", float(monthly)
        period_key = close.index.to_period("M")
    else:
        freq_label, amount = "每周", float(weekly)
        period_key = close.index.to_period("W")

    # 每个周期的首个交易日为买入日
    buy_mask = ~pd.Series(period_key, index=close.index).duplicated()
    buy_days = close.index[buy_mask.to_numpy()]

    # 逐日推进，累积份额、累计投入、账户市值
    shares = 0.0
    invested = 0.0
    buy_set = set(buy_days)

    invested_series = []
    value_series = []
    for date_i, price in close.items():
        if date_i in buy_set:
            shares += amount / price
            invested += amount
        invested_series.append(invested)
        value_series.append(shares * price)

    invested_arr = np.array(invested_series)
    value_arr = np.array(value_series)

    total_invested = float(invested_arr[-1])
    final_value = float(value_arr[-1])
    profit = final_value - total_invested
    return_pct = profit / total_invested * 100 if total_invested else 0.0

    # 浮盈/浮亏序列（仅在已有投入之后有意义）
    valid = invested_arr > 0
    pnl_pct = np.where(valid, (value_arr - invested_arr) / np.maximum(invested_arr, 1e-9) * 100, 0.0)
    min_idx = int(np.argmin(pnl_pct)) if valid.any() else 0
    max_paper_loss = float(pnl_pct[min_idx])
    max_paper_loss_date = str(close.index[min_idx].date()) if max_paper_loss < 0 else None

    longest_uw = _longest_underwater_months(close.index, value_arr, invested_arr)
    annual = _money_weighted_annual(close.index, buy_days, amount, final_value)

    return {
        "frequency":                freq_label,
        "amount":                   round(amount, 2),
        "start":                    str(close.index[0].date()),
        "end":                      str(close.index[-1].date()),
        "num_contributions":        int(len(buy_days)),
        "total_invested":           round(total_invested, 2),
        "final_value":              round(final_value, 2),
        "profit":                   round(profit, 2),
        "return_pct":               round(return_pct, 1),
        "annual_return_pct":        round(annual, 1),
        "max_paper_loss_pct":       round(max_paper_loss, 1),
        "max_paper_loss_date":      max_paper_loss_date,
        "longest_underwater_months": longest_uw,
        "shares":                   round(shares, 4),
    }


def _longest_underwater_months(index: pd.DatetimeIndex, value: np.ndarray,
                               invested: np.ndarray) -> float:
    """账户市值低于累计投入（浮亏）的最长连续天数 → 折算月数。"""
    underwater = (value < invested) & (invested > 0)
    longest_days = 0
    run_start = None
    for i, uw in enumerate(underwater):
        if uw and run_start is None:
            run_start = index[i]
        elif not uw and run_start is not None:
            longest_days = max(longest_days, (index[i] - run_start).days)
            run_start = None
    if run_start is not None:
        longest_days = max(longest_days, (index[-1] - run_start).days)
    return round(longest_days / 30.4, 1)


def _money_weighted_annual(index: pd.DatetimeIndex, buy_days, amount: float,
                           final_value: float) -> float:
    """
    用现金流近似 XIRR：求使所有投入现金流与期末市值净现值为 0 的年化收益率。
    定投场景下比"总收益率/年数"更真实（后期投入的钱持有时间短）。
    """
    end_date = index[-1]
    # 现金流：每次投入为负，期末赎回为正
    days = np.array([(end_date - d).days for d in buy_days], dtype=float)
    if len(days) == 0 or final_value <= 0:
        return 0.0

    def npv(rate: float) -> float:
        # 每笔投入折现到期末：amount * (1+rate)^(t/365)
        grown = amount * np.sum((1 + rate) ** (days / 365.0))
        return grown - final_value

    # 二分法求解 rate ∈ (-0.99, 2.0)
    lo, hi = -0.99, 2.0
    f_lo, f_hi = npv(lo), npv(hi)
    if f_lo * f_hi > 0:
        # 无法括住根（极端情形），退化为简单年化
        years = max((end_date - buy_days[0]).days / 365.0, 0.5)
        total_invested = amount * len(buy_days)
        return ((final_value / total_invested) ** (1 / years) - 1) * 100 if total_invested else 0.0

    for _ in range(100):
        mid = (lo + hi) / 2
        f_mid = npv(mid)
        if abs(f_mid) < 1e-6:
            break
        if f_lo * f_mid < 0:
            hi, f_hi = mid, f_mid
        else:
            lo, f_lo = mid, f_mid
    return round((lo + hi) / 2 * 100, 2)
