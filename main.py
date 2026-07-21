"""
主入口：AI ETF 风险分析助手

运行流程：
  1. 下载/读取行情数据
  2. 市场状态分析（趋势、情绪、风险评分）
  3. 仓位建议生成
  4. 长期逻辑分析
  5. 可选：均线策略回测（辅助参考）
  6. 输出报告（终端 + Markdown + HTML图表）

用法示例：
  python main.py --ticker QQQ
  python main.py --ticker SPY --start 2018-01-01 --end 2025-01-01
  python main.py --ticker NVDA --no-backtest    # 跳过回测，只看风险分析
  python main.py --ticker QQQ --no-plot         # 跳过HTML图表
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from config import DEFAULT_CASH, DEFAULT_COMMISSION, DEFAULT_START, DEFAULT_END
from src.data_loader import get_data
from src.asset_profiles import get_asset_profile
from src.market_analysis import analyze_market
from src.position_advisor import get_position_advice
from src.long_term_logic import analyze_long_term_logic
from src.report import print_risk_report, save_risk_report_markdown


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="AI ETF 风险分析助手 — 面向长期投资者的市场状态与仓位分析",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  python main.py --ticker QQQ
  python main.py --ticker SPY --start 2018-01-01 --end 2025-01-01
  python main.py --ticker NVDA --no-backtest
  python main.py --ticker GLD --no-plot
        """,
    )
    parser.add_argument(
        "--ticker",
        required=True,
        help="股票/ETF 代码（不区分大小写），例如：QQQ、SPY、SOXX、GLD",
    )
    parser.add_argument(
        "--start",
        default=DEFAULT_START,
        help=f"数据开始日期，格式 YYYY-MM-DD（默认：{DEFAULT_START}）",
    )
    parser.add_argument(
        "--end",
        default=DEFAULT_END,
        help=f"数据结束日期，格式 YYYY-MM-DD（默认：{DEFAULT_END}）",
    )
    parser.add_argument(
        "--cash",
        type=float,
        default=DEFAULT_CASH,
        help=f"回测初始资金（默认：{DEFAULT_CASH:,.0f}，仅在回测时有效）",
    )
    parser.add_argument(
        "--commission",
        type=float,
        default=DEFAULT_COMMISSION,
        help=f"回测手续费率（默认：{DEFAULT_COMMISSION}）",
    )
    parser.add_argument(
        "--no-backtest",
        action="store_true",
        help="跳过均线策略回测（更快，纯风险分析模式）",
    )
    parser.add_argument(
        "--no-plot",
        action="store_true",
        help="跳过生成 HTML 图表",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    ticker = args.ticker.upper()

    print(f"\n{'═'*58}")
    print(f"  AI ETF 风险分析助手  |  {ticker}")
    print(f"{'═'*58}")

    # ── 步骤1：获取数据 ──
    df = get_data(ticker, args.start, args.end)

    # ── 步骤2：获取资产类型配置 ──
    profile = get_asset_profile(ticker)
    print(f"[配置] 资产类型：{profile['display_name']}"
          f"（RSI过热线：{profile['rsi_hot']}，极热线：{profile['rsi_extreme']}）")

    # ── 步骤3：市场状态分析 ──
    print("[分析] 正在运行市场状态分析...")
    market = analyze_market(df, profile)

    # ── 步骤4：仓位建议 ──
    advice = get_position_advice(market, profile)

    # ── 步骤5：长期逻辑分析 ──
    print("[分析] 正在评估长期投资逻辑...")
    logic = analyze_long_term_logic(ticker, df, profile)

    # ── 步骤6（可选）：均线策略回测 ──
    backtest_result = None
    if not args.no_backtest:
        from src.strategies.sma_cross import SmaCrossStrategy
        from src.backtest_runner import run_backtest
        backtest_result = run_backtest(
            df=df,
            strategy_cls=SmaCrossStrategy,
            ticker=ticker,
            cash=args.cash,
            commission=args.commission,
            plot=not args.no_plot,
        )

    # ── 步骤7：输出报告 ──
    print_risk_report(ticker, market, advice, logic, backtest_result)
    save_risk_report_markdown(ticker, market, advice, logic, backtest_result)

    print("[完成] 分析结束。\n")


if __name__ == "__main__":
    main()
