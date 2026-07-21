"""
回测执行模块

职责：
  1. 用 backtesting.py 的 Backtest 类组装回测环境
  2. 运行回测，提取关键统计指标
  3. 生成 HTML 交互图表（由 Bokeh 渲染）

backtesting.py 统计指标说明（常见的几个）：
  Return [%]          : 总收益率（相对初始资金）
  Return (Ann.) [%]   : 年化收益率（将总收益率换算为每年的复利增长率）
  Max. Drawdown [%]   : 最大回撤（从峰值到谷底的最大跌幅，衡量风险）
  Win Rate [%]        : 胜率（盈利交易次数 / 总交易次数）
  Sharpe Ratio        : 夏普比率（风险调整后收益，> 1 算不错，> 2 算优秀）
  Buy & Hold Return   : 同期买入持有收益率（策略的比较基准）
"""
import pandas as pd
from backtesting import Backtest, Strategy

from config import REPORTS_DIR


def run_backtest(
    df: pd.DataFrame,
    strategy_cls: type[Strategy],
    ticker: str,
    cash: float = 100_000,
    commission: float = 0.001,
    plot: bool = True,
) -> dict:
    """
    运行回测，返回统计指标字典，并（可选）生成 HTML 图表。

    Args:
        df:           OHLCV DataFrame（来自 data_loader.load_data）
        strategy_cls: 策略类（继承自 backtesting.Strategy）
        ticker:       股票代码，用于生成报告文件名
        cash:         初始资金（美元）
        commission:   单边手续费率（0.001 = 0.1%）
        plot:         是否生成 HTML 图表

    Returns:
        包含回测核心指标的字典，可直接传给 report 模块。
    """
    bt = Backtest(
        df,
        strategy_cls,
        cash=cash,
        commission=commission,
        # exclusive_orders=True：新信号出现时自动取消未成交的旧订单，
        # 适合全仓策略，避免订单堆积导致意外超额买入
        exclusive_orders=True,
        # finalize_trades=True：回测结束时强制平掉所有未平仓头寸，
        # 让期末持仓也计入收益统计（更贴近真实情况）
        finalize_trades=True,
    )

    print("[回测] 正在运行，请稍候...")
    stats = bt.run()

    # 从 backtesting.py 的 _Stats 对象提取指标，做类型转换和空值保护
    def safe_float(key: str, default: float = 0.0) -> float:
        val = stats.get(key, default)
        return round(float(val), 3) if pd.notna(val) else default

    result = {
        "ticker":               ticker,
        "start":                str(df.index[0].date()),
        "end":                  str(df.index[-1].date()),
        "initial_cash":         cash,
        "commission":           commission,
        "final_equity":         round(float(stats["Equity Final [$]"]), 2),
        "return_pct":           safe_float("Return [%]"),
        "annual_return_pct":    safe_float("Return (Ann.) [%]"),
        "max_drawdown_pct":     safe_float("Max. Drawdown [%]"),
        "win_rate_pct":         safe_float("Win Rate [%]"),
        "num_trades":           int(stats["# Trades"]),
        "sharpe_ratio":         safe_float("Sharpe Ratio"),
        "buy_hold_return_pct":  safe_float("Buy & Hold Return [%]"),
    }

    # 生成 HTML 交互图表（包含 K 线、均线、净值曲线、交易点位）
    if plot:
        html_path = REPORTS_DIR / f"{ticker}_backtest.html"
        bt.plot(filename=str(html_path), open_browser=False)
        result["html_report"] = str(html_path)
        print(f"[报告] HTML 图表已保存：{html_path}")

    return result
