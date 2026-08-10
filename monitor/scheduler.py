"""
定时任务（APScheduler）

每日三个时间点（见 config.FULL_SCAN_TIMES / OVERNIGHT_SCAN_TIME），只在交易日
（周一~周五）触发。这是常驻进程模式，适合服务器部署：

    python monitor.py --schedule

若更偏好系统级 cron，也可以让 cron 直接调用单次扫描：
    30 10 * * 1-5 cd /path && .venv/bin/python monitor.py
    10 15 * * 1-5 cd /path && .venv/bin/python monitor.py
    30 23 * * 1-5 cd /path && .venv/bin/python monitor.py --overnight
"""
from __future__ import annotations

import logging

from monitor import config

logger = logging.getLogger(__name__)


def run_once() -> None:
    """执行完整扫描并发送对应上午/下午的全ETF陪伴播报。"""
    from monitor import scheduler_status

    scheduler_status.mark_full_scan_started()
    from monitor.market_data.observation_worker import prepare_market_data_for_scan
    prepared = prepare_market_data_for_scan()
    from sqlalchemy import select
    from monitor.database.orm_base import session_scope
    from monitor.database.orm_models import UserOrm
    with session_scope() as session:
        user_ids = list(session.scalars(select(UserOrm.id).where(
            UserOrm.status == "active")).all())
    results = []
    for user_id in user_ids:
        try:
            result, summary = _run_user_scan(
                int(user_id), prepared["quotes"]["data"])
            results.append(result)
            logger.info("用户 %s 扫描摘要：\n%s", user_id, summary)
        except Exception:  # one user's report must not stop the remaining users
            logger.exception("用户 %s 完整扫描或摘要生成失败", user_id)
    scheduler_status.mark_full_scan_completed()
    from monitor import snapshot_service
    snapshot_service.invalidate_all_dashboards()
    logger.info("完整扫描执行完成：%d 个用户", len(results))
    _submit_close_daily_jobs()


def _run_user_scan(user_id: int, snapshots: list[dict]) -> tuple[dict, str]:
    """在同一用户作用域中完成扫描和所有依赖私有数据的摘要读取。"""
    from monitor.scan import run_scan
    from monitor.summary import build_summary
    from monitor.user_scope import bind_user_id, reset_user_id

    token = bind_user_id(int(user_id))
    try:
        result = run_scan(snapshots=snapshots)
        return result, build_summary(result)
    finally:
        reset_user_id(token)


def _submit_close_daily_jobs() -> list[int]:
    """收盘任务只投递增量日线；上午扫描不采集未收盘日线。"""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    if datetime.now(ZoneInfo(config.TIMEZONE)).hour < 15:
        return []
    from monitor.market_data.sync_service import submit_code_daily_sync
    codes = _active_market_codes()
    job_ids = []
    for code in codes:
        try:
            job = submit_code_daily_sync(
                code, trigger_type="scheduled", priority=50)
            job_ids.append(int(job["id"]))
        except Exception:  # noqa: BLE001
            logger.exception("提交 %s 收盘日线同步任务失败", code)
    logger.info("已提交 %d 个收盘日线同步任务", len(job_ids))
    return job_ids


def _active_market_codes() -> list[str]:
    """系统级采集范围：所有用户关注、启用计划和非零持仓的公共代码并集。"""
    from sqlalchemy import text
    from monitor.database.orm_base import session_scope

    with session_scope() as session:
        rows = session.execute(text(
            "SELECT DISTINCT i.symbol FROM instrument i JOIN ("
            "SELECT instrument_id FROM user_watchlist WHERE status='active' "
            "UNION SELECT instrument_id FROM investment_plan WHERE status='active' "
            "UNION SELECT instrument_id FROM portfolio WHERE shares>0"
            ") active ON active.instrument_id=i.instrument_id "
            "WHERE i.status='active' ORDER BY i.symbol"
        )).scalars().all()
    return [str(code) for code in rows if code]


def run_market_data_worker() -> None:
    """短任务轮询；MySQL pending表保证Redis通知丢失时任务仍可执行。"""
    try:
        from monitor.market_data.sync_service import run_pending_jobs
        results = run_pending_jobs()
        if results:
            logger.info("市场数据Worker处理 %d 个任务", len(results))
    except Exception:  # noqa: BLE001
        logger.exception("市场数据Worker执行失败")


def run_notification_delivery_worker() -> None:
    """投递已持久化消息；失败只重试 Delivery，不重新执行来源业务。"""
    try:
        from monitor.notification.message_service import deliver_pending
        result = deliver_pending()
        if any(result.values()):
            logger.info("消息投递完成：%s", result)
    except Exception:  # noqa: BLE001
        logger.exception("消息Delivery Worker执行失败")


def run_overnight() -> None:
    """执行隔夜外盘参考扫描（只抓 QQQ/SPY 涨跌，不重复写当天的场内价结论）。"""
    from monitor.scan import run_overnight_scan

    run_overnight_scan()


def start_scheduler() -> None:
    """启动常驻定时器（阻塞运行，Ctrl+C 退出）。"""
    from apscheduler.schedulers.blocking import BlockingScheduler
    from apscheduler.triggers.cron import CronTrigger

    sched = BlockingScheduler(timezone=config.TIMEZONE)
    sched.add_job(
        run_market_data_worker, "interval",
        seconds=config.MARKET_DATA_WORKER_INTERVAL_SECONDS,
        id="market_data_worker", max_instances=1, coalesce=True,
    )
    sched.add_job(
        run_notification_delivery_worker, "interval", seconds=30,
        id="notification_delivery_worker", max_instances=1, coalesce=True,
    )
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
