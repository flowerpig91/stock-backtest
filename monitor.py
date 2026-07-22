"""
个人 ETF 投资监控系统 —— 入口

在原有 `python main.py --ticker ...`（单只深度分析）之外，新增“每日监控”入口：

  python monitor.py                 # 立即扫描一次，打印今日哨兵报告（cron 用这个）
  python monitor.py --schedule      # 常驻定时器，交易日 10:00 / 14:30 自动扫描
  python monitor.py --codes 513100 513050   # 只扫指定代码
  python monitor.py --no-record     # 不写数据库（临时试跑）

Phase 1 覆盖：每日任务 / 实时数据获取 / QDII 溢价监控 / 52 周回撤决策 / 今日行动摘要。
Phase 2（持仓管理、资产结构、通知）、Phase 3（复利预测、AI 总结、Web）见 README。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="个人 ETF 投资监控系统（每日溢价 / 回撤 / 行动摘要）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--schedule", action="store_true",
                   help="常驻定时器模式：交易日 10:00 / 14:30 自动扫描")
    p.add_argument("--codes", nargs="+", metavar="CODE",
                   help="只扫描指定 ETF 代码（默认扫描 config 关注列表）")
    p.add_argument("--no-record", action="store_true",
                   help="不写入 SQLite（临时试跑用）")
    return p.parse_args()


def main() -> None:
    args = parse_args()

    if args.schedule:
        from monitor.scheduler import start_scheduler
        start_scheduler()
        return

    from monitor.scan import run_scan
    from monitor.summary import build_summary

    result = run_scan(codes=args.codes, record=not args.no_record)
    print("\n" + build_summary(result) + "\n")


if __name__ == "__main__":
    main()
