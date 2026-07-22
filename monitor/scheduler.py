"""
定时任务（APScheduler）

每日三个时间点（见 config.FULL_SCAN_TIMES / OVERNIGHT_SCAN_TIME），只在交易日
（周一~周五）触发。这是常驻进程模式，适合服务器部署：

    python monitor.py --schedule

若更偏好系统级 cron，也可以让 cron 直接调用单次扫描：
    0 10 * * 1-5  cd /path && .venv/bin/python monitor.py
    30 14 * * 1-5 cd /path && .venv/bin/python monitor.py
    30 23 * * 1-5 cd /path && .venv/bin/python monitor.py --overnight
"""
from __future__ import annotations

import logging

from monitor import config

logger = logging.getLogger(__name__)


def run_once() -> None:
    """执行一次完整扫描（A股场内价+溢价+回撤+估值+配置偏离）并打印哨兵报告。"""
    from monitor.scan import run_scan
    from monitor.summary import build_summary

    result = run_scan()
    logger.info("完整扫描执行完成\n%s", build_summary(result))


def run_overnight() -> None:
    """执行隔夜外盘参考扫描（只抓 QQQ/SPY 涨跌，不重复写当天的场内价结论）。"""
    from monitor.scan import run_overnight_scan

    run_overnight_scan()


def start_scheduler() -> None:
    """启动常驻定时器（阻塞运行，Ctrl+C 退出）。"""
    from apscheduler.schedulers.blocking import BlockingScheduler
    from apscheduler.triggers.cron import CronTrigger

    sched = BlockingScheduler(timezone=config.TIMEZONE)
    for hh, mm in config.FULL_SCAN_TIMES:
        sched.add_job(
            run_once,
            CronTrigger(day_of_week=config.SCAN_DAYS_OF_WEEK,
                        hour=hh, minute=mm, timezone=config.TIMEZONE),
            id=f"scan_{hh:02d}{mm:02d}",
            name=f"完整扫描 {hh:02d}:{mm:02d}",
            misfire_grace_time=3600,   # 进程晚启动 1 小时内仍补跑
        )

    oh, om = config.OVERNIGHT_SCAN_TIME
    sched.add_job(
        run_overnight,
        CronTrigger(day_of_week=config.SCAN_DAYS_OF_WEEK,
                    hour=oh, minute=om, timezone=config.TIMEZONE),
        id=f"overnight_{oh:02d}{om:02d}",
        name=f"隔夜外盘参考 {oh:02d}:{om:02d}",
        misfire_grace_time=3600,
    )

    times = "、".join(f"{h:02d}:{m:02d}" for h, m in config.FULL_SCAN_TIMES)
    logger.info("定时器已启动：交易日（%s）每天 %s 完整扫描，%02d:%02d 隔夜参考；时区 %s",
                config.SCAN_DAYS_OF_WEEK, times, oh, om, config.TIMEZONE)
    try:
        sched.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("定时器已停止")
