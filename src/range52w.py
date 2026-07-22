"""
52 周高低点模块（52-Week High / Low）

回答一个很直接的问题：**这只基金/ETF 现在处在过去一年的什么位置？**

输出：
  - 52 周最高价（及出现日期）
  - 52 周最低价（及出现日期）
  - 当前价（最近收盘）
  - 距高点回撤 %、距低点涨幅 %、在区间中的位置（0~100%）

口径说明：
  - 高点取窗口内 High 的最大值，低点取 Low 的最小值（贴近行情软件常见口径）
  - 当前价取最近一个交易日的 Close
  - 价格与主流程一致（A股 ETF 为前复权 qfq），保证纵向可比

数据源沿用统一入口 data_loader.get_data，自带缓存与断线重试。
"""

from __future__ import annotations

import pandas as pd


# ─────────────────────────── 对外接口 ──────────────────────────────

def get_52w_range(ticker: str, start: str, end: str, weeks: int = 52) -> dict:
    """加载行情并计算 52 周高低点画像。"""
    from src.data_loader import get_data
    df = get_data(ticker, start, end)
    return compute_52w_range(df, ticker=ticker, weeks=weeks)


def compute_52w_range(df: pd.DataFrame, ticker: str = "",
                      weeks: int = 52, as_of=None) -> dict:
    """
    从 OHLCV 数据计算截至 as_of（默认最后一个交易日）过去 weeks 周的高低点。

    Returns:
        {
          "ticker", "as_of", "window_start", "trading_days",
          "current", "high", "high_date", "low", "low_date",
          "pct_from_high",   # 距高点：负数=低于高点
          "pct_above_low",   # 距低点：正数=高于低点
          "position_pct",    # 当前价在[low, high]中的位置 0~100
        }
    """
    df = df.sort_index()
    as_of = pd.Timestamp(as_of) if as_of is not None else df.index[-1]
    window_start = as_of - pd.Timedelta(weeks=weeks)

    win = df[(df.index >= window_start) & (df.index <= as_of)]
    if win.empty:
        win = df  # 数据不足一年时退化为全区间，避免空结果

    high_col = "High" if "High" in win.columns else "Close"
    low_col  = "Low"  if "Low"  in win.columns else "Close"

    high = float(win[high_col].max())
    low  = float(win[low_col].min())
    high_date = win[high_col].idxmax()
    low_date  = win[low_col].idxmin()
    current   = float(win["Close"].iloc[-1])

    span = high - low
    position = (current - low) / span * 100 if span > 0 else 100.0

    return {
        "ticker":        ticker,
        "as_of":         win.index[-1],
        "window_start":  win.index[0],
        "trading_days":  len(win),
        "current":       round(current, 3),
        "high":          round(high, 3),
        "high_date":     high_date,
        "low":           round(low, 3),
        "low_date":      low_date,
        "pct_from_high": round((current / high - 1) * 100, 2) if high else 0.0,
        "pct_above_low": round((current / low - 1) * 100, 2) if low else 0.0,
        "position_pct":  round(position, 1),
    }


# ─────────────────────────── 报告输出 ──────────────────────────────

def print_52w_range(r: dict) -> None:
    """把 52 周高低点画像打印成简洁的终端报告。"""
    def _d(ts) -> str:
        return pd.Timestamp(ts).strftime("%Y-%m-%d")

    ticker = r["ticker"] or "标的"
    print(f"\n{'─'*54}")
    print(f"  {ticker}  ·  52 周高低点  （截至 {_d(r['as_of'])}）")
    print(f"{'─'*54}")
    print(f"  52 周最高    {r['high']:>12,.3f}   （{_d(r['high_date'])}）")
    print(f"  当前价格     {r['current']:>12,.3f}")
    print(f"  52 周最低    {r['low']:>12,.3f}   （{_d(r['low_date'])}）")
    print(f"{'─'*54}")
    print(f"  距高点       {r['pct_from_high']:>+11.2f}%")
    print(f"  距低点       {r['pct_above_low']:>+11.2f}%")
    print(f"  区间位置     {r['position_pct']:>11.1f}%   {_bar(r['position_pct'])}")
    print(f"  统计交易日   {r['trading_days']:>11d}")
    print(f"{'─'*54}\n")


def _bar(pct: float, width: int = 20) -> str:
    """把 0~100 的区间位置画成简易进度条。"""
    pct = max(0.0, min(100.0, pct))
    filled = int(round(pct / 100 * width))
    return "低 [" + "█" * filled + "·" * (width - filled) + "] 高"
