"""
定时任务（APScheduler）

每日低频运行：默认上午 10:00、下午 14:30 各扫描一次（见 config.SCAN_TIMES），
只在交易日（周一~周五）触发。这是常驻进程模式，适合服务器 / Docker 部署：

    python monitor.py --schedule

若更偏好系统级 cron / Docker healthcheck，也可以让 cron 直接调用单次扫描：
    0 10 * * 1-5  cd /path && .venv/bin/python monitor.py
    30 14 * * 1-5 cd /path && .venv/bin/python monitor.py
"""
from __future__ import annotations

from monitor import config


def run_once() -> None:
    """执行一次扫描并打印哨兵报告（供定时器与手动调用复用）。"""
    from monitor.scan import run_scan
    from monitor.summary import build_summary

    result = run_scan()
    print(build_summary(result))
    # Phase 2：异常信号在此触发 notification.sender.send_message(...)


def start_scheduler() -> None:
    """启动常驻定时器（阻塞运行，Ctrl+C 退出）。"""
    from apscheduler.schedulers.blocking import BlockingScheduler
    from apscheduler.triggers.cron import CronTrigger

    sched = BlockingScheduler(timezone=config.TIMEZONE)
    for hh, mm in config.SCAN_TIMES:
        sched.add_job(
            run_once,
            CronTrigger(day_of_week=config.SCAN_DAYS_OF_WEEK,
                        hour=hh, minute=mm, timezone=config.TIMEZONE),
            id=f"scan_{hh:02d}{mm:02d}",
            name=f"每日扫描 {hh:02d}:{mm:02d}",
            misfire_grace_time=3600,   # 进程晚启动 1 小时内仍补跑
        )

    times = "、".join(f"{h:02d}:{m:02d}" for h, m in config.SCAN_TIMES)
    print(f"[定时] 已启动，交易日（{config.SCAN_DAYS_OF_WEEK}）每天 {times} 各扫描一次。")
    print("[定时] 时区：", config.TIMEZONE, "  按 Ctrl+C 退出。")
    try:
        sched.start()
    except (KeyboardInterrupt, SystemExit):
        print("\n[定时] 已停止。")
