"""应用日志配置：控制台输出 + 按大小滚动的 UTF-8 日志文件。"""
from __future__ import annotations

import logging
from logging.handlers import TimedRotatingFileHandler

from monitor.config import (
    LOG_BACKUP_COUNT, LOG_FILE, LOG_FORMAT, LOG_LEVEL,
)

_configured = False


def setup_logging() -> None:
    """幂等初始化日志系统，Web 与命令行入口都可安全调用。"""
    global _configured
    if _configured:
        return

    level = getattr(logging, LOG_LEVEL.upper(), logging.INFO)
    formatter = logging.Formatter(LOG_FORMAT)
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    file_handler = TimedRotatingFileHandler(
        LOG_FILE,
        when="midnight",
        interval=1,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.suffix = "%Y-%m-%d"
    file_handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()
    root.addHandler(console)
    root.addHandler(file_handler)

    # Uvicorn 默认使用自己的 handler；交给根 logger 后才能统一写入文件。
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True

    _configured = True
