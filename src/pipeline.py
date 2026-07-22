"""
分析流水线（Pipeline）

把 5 个维度的分析串成一个统一入口 analyze_asset()，返回结构化结果。
这是全系统的"单一事实来源"：报告模块（report.py）与横向比较（compare.py）
都消费同一份结构，避免逻辑重复，也为"ETF 资产配置助手"打好底座。

返回结构（AssetAnalysis）：
  {
    "ticker", "profile",
    "market":     analyze_market(...),
    "valuation":  get_valuation(...),
    "drawdown":   analyze_drawdown(...),
    "dca":        run_dca_backtest(...) | None,
    "logic":      analyze_long_term_logic(...),
    "scoring":    compute_score(...),
    "advice":     get_investor_advice(...),
  }
"""

from __future__ import annotations

import pandas as pd

from config import DEFAULT_START, DEFAULT_END
from src.data_loader import get_data
from src.asset_profiles import get_asset_profile
from src.market_analysis import analyze_market
from src.valuation import get_valuation
from src.drawdown import analyze_drawdown
from src.dca_backtest import run_dca_backtest
from src.long_term_logic import analyze_long_term_logic
from src.scoring import compute_score
from src.position_advisor import get_investor_advice


def analyze_asset(
    ticker: str,
    start: str = DEFAULT_START,
    end: str = DEFAULT_END,
    df: pd.DataFrame | None = None,
    dca_monthly: float | None = None,
    dca_weekly: float | None = None,
    dca_start: str | None = None,
    stress_capital: float = 1_000_000,
    run_dca: bool = True,
) -> dict:
    """
    对单个标的运行完整的 5 维分析，返回结构化结果字典。

    Args:
        ticker:       标的代码
        start, end:   行情数据区间
        df:           已加载的行情（可选，用于批量比较时复用/避免重复下载）
        dca_monthly:  每月定投金额（与 dca_weekly 二选一）
        dca_weekly:   每周定投金额
        dca_start:    定投起始日期（默认数据起点）
        stress_capital: 压力测试示例本金
        run_dca:      是否运行定投回测
    """
    ticker = ticker.upper()
    profile = get_asset_profile(ticker)

    if df is None:
        df = get_data(ticker, start, end)

    market    = analyze_market(df, profile)
    valuation = get_valuation(ticker, profile, df)
    drawdown  = analyze_drawdown(df, initial_capital=stress_capital)
    logic     = analyze_long_term_logic(ticker, df, profile)

    dca = None
    if run_dca:
        try:
            dca = run_dca_backtest(df, monthly=dca_monthly, weekly=dca_weekly,
                                   start=dca_start, end=end)
        except Exception as e:
            dca = {"error": str(e)}

    scoring = compute_score(valuation, market, logic, drawdown)
    advice  = get_investor_advice(scoring, valuation, market)

    return {
        "ticker":    ticker,
        "profile":   profile,
        "market":    market,
        "valuation": valuation,
        "drawdown":  drawdown,
        "dca":       dca,
        "logic":     logic,
        "scoring":   scoring,
        "advice":    advice,
    }
