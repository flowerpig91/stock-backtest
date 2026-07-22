"""
主入口：ETF 长期配置分析助手

面向长期 ETF 投资者（定投 / 资产配置 / 长期持有），不面向短线交易者。

分析流程（5 维框架）：
  1. 估值状态（最重要）  2. 市场情绪   3. 趋势状态
  4. 长期基本面逻辑      5. 历史风险
  → 综合评分（0~100）→ 按投资者类型给出建议 → 定投回测

用法示例：
  python main.py --ticker 510300
  python main.py --ticker 510300 --dca-monthly 5000 --dca-start 2016-01-01
  python main.py --ticker QQQ --sma-backtest          # 额外跑择时策略回测
  python main.py --compare 510300 513650 513100 513050 # 横向对比
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from config import DEFAULT_CASH, DEFAULT_COMMISSION, DEFAULT_START, DEFAULT_END
from src.pipeline import analyze_asset
from src.report import print_report, save_report_markdown


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="ETF 长期配置分析助手 — 估值/情绪/趋势/长期逻辑/风险 五维分析",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例：
  python main.py --ticker 510300
  python main.py --ticker 510300 --dca-monthly 5000 --dca-start 2016-01-01
  python main.py --ticker QQQ --sma-backtest
  python main.py --compare 510300 513650 513100 513050
        """,
    )
    parser.add_argument("--ticker", help="标的代码，例如：510300、QQQ、513050")
    parser.add_argument("--compare", nargs="+", metavar="TICKER",
                        help="横向对比多个标的（统一口径），例如：--compare 510300 513650")
    parser.add_argument("--range52w", nargs="+", metavar="TICKER",
                        help="只看 52 周高低点与当前价，可传多个，例如：--range52w 513100 510300")
    parser.add_argument("--start", default=DEFAULT_START,
                        help=f"数据开始日期 YYYY-MM-DD（默认：{DEFAULT_START}）")
    parser.add_argument("--end", default=DEFAULT_END,
                        help=f"数据结束日期 YYYY-MM-DD（默认：{DEFAULT_END}）")

    # ── 定投回测参数（长期投资者核心）──
    parser.add_argument("--dca-monthly", type=float, default=None,
                        help="每月定投金额（默认按 5000 运行）")
    parser.add_argument("--dca-weekly", type=float, default=None,
                        help="每周定投金额（与 --dca-monthly 二选一）")
    parser.add_argument("--dca-start", default=None,
                        help="定投起始日期 YYYY-MM-DD（默认数据起点）")
    parser.add_argument("--no-dca", action="store_true", help="跳过定投回测")
    parser.add_argument("--stress-capital", type=float, default=1_000_000,
                        help="压力测试示例本金（默认 1,000,000）")

    # ── 择时策略回测（辅助，默认关闭）──
    parser.add_argument("--sma-backtest", action="store_true",
                        help="额外运行 SMA20/60 择时策略回测（辅助参考）")
    parser.add_argument("--cash", type=float, default=DEFAULT_CASH,
                        help=f"择时回测初始资金（默认：{DEFAULT_CASH:,.0f}）")
    parser.add_argument("--commission", type=float, default=DEFAULT_COMMISSION,
                        help=f"择时回测手续费率（默认：{DEFAULT_COMMISSION}）")
    parser.add_argument("--no-plot", action="store_true", help="跳过生成 HTML 图表")
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    # ── 52 周高低点模式（轻量，只取行情不跑五维分析）──
    if args.range52w:
        from src.range52w import get_52w_range, print_52w_range
        print(f"\n{'═'*62}\n  ETF 长期配置分析助手  |  52 周高低点\n{'═'*62}")
        for tk in args.range52w:
            r = get_52w_range(tk.upper(), start=args.start, end=args.end)
            print_52w_range(r)
        return

    # ── 横向对比模式 ──
    if args.compare:
        from src.compare import compare_assets, print_comparison
        print(f"\n{'═'*62}\n  ETF 长期配置分析助手  |  横向对比\n{'═'*62}")
        rows = compare_assets(args.compare, start=args.start, end=args.end,
                              dca_monthly=args.dca_monthly)
        print_comparison(rows)
        return

    if not args.ticker:
        print("[错误] 请指定 --ticker，或用 --compare 进行横向对比。", file=sys.stderr)
        sys.exit(2)

    ticker = args.ticker.upper()
    print(f"\n{'═'*62}\n  ETF 长期配置分析助手  |  {ticker}\n{'═'*62}")

    # ── 运行 5 维分析流水线 ──
    print("[分析] 正在运行五维分析（估值/情绪/趋势/长期逻辑/风险）...")
    analysis = analyze_asset(
        ticker,
        start=args.start,
        end=args.end,
        dca_monthly=args.dca_monthly,
        dca_weekly=args.dca_weekly,
        dca_start=args.dca_start,
        stress_capital=args.stress_capital,
        run_dca=not args.no_dca,
    )

    # ── 可选：择时策略回测（辅助）──
    sma_backtest = None
    if args.sma_backtest:
        from src.data_loader import get_data
        from src.strategies.sma_cross import SmaCrossStrategy
        from src.backtest_runner import run_backtest
        df = get_data(ticker, args.start, args.end)
        sma_backtest = run_backtest(
            df=df, strategy_cls=SmaCrossStrategy, ticker=ticker,
            cash=args.cash, commission=args.commission, plot=not args.no_plot,
        )

    # ── 输出报告 ──
    print_report(analysis, sma_backtest)
    save_report_markdown(analysis, sma_backtest)

    print("[完成] 分析结束。\n")


if __name__ == "__main__":
    main()
