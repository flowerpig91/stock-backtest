"""
个人 ETF 投资监控系统 —— 入口

  python monitor.py                 # 立即完整扫描一次，打印今日哨兵报告（cron 用这个）
  python monitor.py --schedule      # 常驻定时器，交易日 10:00/14:30/23:30 自动扫描
  python monitor.py --overnight     # 只跑隔夜外盘参考（QQQ/SPY），cron 23:30 用这个
  python monitor.py --codes 513100 513050   # 只扫指定代码
  python monitor.py --no-record     # 不写数据库（临时试跑）
  python monitor.py --review           # 打印上个月的月度投资总结
  python monitor.py --review 2026-06   # 打印指定月份的总结
  python monitor.py --wealth           # 长期财富规划（复利/里程碑/熊市模拟）
  python monitor.py --wealth --years 20   # 指定预测年限

V1 覆盖：每日任务 / 实时数据获取 / QDII 溢价独立监控 / 52周+60/120/250天位置 /
        目标资产配置偏离 / 现金流计划 / 投资纪律 / 月度复盘 / TG 通知降噪。
V1.5 覆盖：长期财富规划（复利预测 / 财富里程碑 / 本金vs复利 / 熊市心理模拟）。
Web 与部署说明见仓库根 README.md。
"""
from __future__ import annotations

import argparse
import logging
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
                   help="常驻定时器模式：交易日 10:00/14:30/23:30 自动扫描")
    p.add_argument("--overnight", action="store_true",
                   help="只跑隔夜外盘参考（QQQ/SPY），不做完整扫描")
    p.add_argument("--review", nargs="?", const="last", metavar="YYYY-MM",
                   help="打印月度投资总结（不带参数=上个月）")
    p.add_argument("--wealth", action="store_true",
                   help="打印长期财富规划（复利预测/里程碑/本金vs复利/熊市模拟）")
    p.add_argument("--years", type=int, default=10, metavar="N",
                   help="财富规划的预测年限（默认 10）")
    p.add_argument("--codes", nargs="+", metavar="CODE",
                   help="只扫描指定 ETF 代码（默认扫描 watchlist 关注列表）")
    p.add_argument("--no-record", action="store_true",
                   help="不写入 MySQL（临时试跑用）")
    p.add_argument("--sync-daily", metavar="SYMBOL",
                   help="通过新市场数据Worker增量同步单个标的日线")
    p.add_argument("--market", choices=("CN", "US", "HK"), default="CN",
                   help="--sync-daily 的市场，默认CN")
    p.add_argument("--sync-start", default="2015-01-01", metavar="YYYY-MM-DD",
                   help="首次日线同步开始日期")
    p.add_argument("--sync-end", metavar="YYYY-MM-DD",
                   help="日线同步结束日期，默认今天")
    p.add_argument("--adjustment", choices=("none", "forward", "backward"),
                   default="forward", help="日线复权口径，默认forward")
    return p.parse_args()


def main() -> None:
    from monitor.logging_config import setup_logging
    setup_logging()
    logging.getLogger(__name__).info("命令行任务启动")
    args = parse_args()

    if args.sync_daily:
        from datetime import date
        from monitor import database as db
        from monitor.market_data import Adjustment
        from monitor.market_data.sync_service import (
            run_daily_bar_job, submit_daily_bar_sync,
        )
        db.init_db()
        job = submit_daily_bar_sync(
            symbol=args.sync_daily, market=args.market,
            start_date=date.fromisoformat(args.sync_start),
            end_date=date.fromisoformat(args.sync_end) if args.sync_end else date.today(),
            adjustment=Adjustment(args.adjustment), trigger_type="admin_backfill",
            priority=30, enqueue=False,
        )
        print(run_daily_bar_job(int(job["id"])))
        return

    if args.schedule:
        from monitor.scheduler import start_scheduler
        start_scheduler()
        return

    if args.overnight:
        from monitor.scan import run_overnight_scan
        run_overnight_scan()
        return

    if args.wealth:
        from monitor import database as db
        from monitor.wealth_projection import build_wealth_plan, format_wealth_plan
        db.init_db()
        print("\n" + format_wealth_plan(build_wealth_plan(years=args.years)) + "\n")
        return

    if args.review:
        from monitor import database as db
        from monitor.monthly_review import build_monthly_review, format_monthly_review, last_month
        db.init_db()
        if args.review == "last":
            year, month = last_month()
        else:
            year, month = int(args.review[:4]), int(args.review[5:7])
        print("\n" + format_monthly_review(build_monthly_review(year, month)) + "\n")
        return

    from monitor.scan import run_scan
    from monitor.summary import build_summary
    from monitor.market_data.observation_worker import prepare_market_data_for_scan

    prepared = prepare_market_data_for_scan(
        args.codes, persist=not args.no_record)
    result = run_scan(
        codes=args.codes, record=not args.no_record,
        snapshots=prepared["quotes"]["data"])
    print("\n" + build_summary(result) + "\n")


if __name__ == "__main__":
    main()
