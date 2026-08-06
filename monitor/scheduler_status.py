"""定时扫描的运行事实与下一次计划时间。

首页只读取这里记录的调度事实，不把 HTTP 请求时间冒充市场更新时间。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from monitor import config
from monitor import database as db


LAST_STARTED_KEY = "scheduler.full_scan.last_started_at"
LAST_COMPLETED_KEY = "scheduler.full_scan.last_completed_at"


def _now() -> datetime:
    return datetime.now(ZoneInfo(config.TIMEZONE))


def mark_full_scan_started(at: datetime | None = None) -> str:
    value = (at or _now()).astimezone(ZoneInfo(config.TIMEZONE)).isoformat(timespec="seconds")
    db.set_system_config(LAST_STARTED_KEY, value)
    return value


def mark_full_scan_completed(at: datetime | None = None) -> str:
    value = (at or _now()).astimezone(ZoneInfo(config.TIMEZONE)).isoformat(timespec="seconds")
    db.set_system_config(LAST_COMPLETED_KEY, value)
    return value


def next_full_scan_at(now: datetime | None = None) -> str:
    """返回下一个交易日完整扫描时间，精确到秒。"""
    timezone = ZoneInfo(config.TIMEZONE)
    current = (now or _now()).astimezone(timezone)
    candidates: list[datetime] = []
    for offset in range(8):
        day = (current + timedelta(days=offset)).date()
        if day.weekday() >= 5:
            continue
        for hour, minute in config.FULL_SCAN_TIMES:
            candidate = datetime(
                day.year, day.month, day.day, hour, minute, 0, tzinfo=timezone,
            )
            if candidate > current:
                candidates.append(candidate)
    return min(candidates).isoformat(timespec="seconds")


def homepage_schedule(now: datetime | None = None) -> dict:
    return {
        "timezone": config.TIMEZONE,
        "last_scan_started_at": db.get_system_config(LAST_STARTED_KEY),
        "last_scan_completed_at": db.get_system_config(LAST_COMPLETED_KEY),
        "next_check_at": next_full_scan_at(now),
    }
