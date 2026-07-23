"""
FastAPI 应用入口

一个进程同时承担两件事，一个 systemd unit 就能管全部：
  1. HTTP 服务（Web 页面 + /api 接口）
  2. APScheduler 后台线程（交易日 10:00 / 14:30 完整扫描、23:30 隔夜外盘参考）

启动：
    uvicorn web.main:app --host 127.0.0.1 --port 8000            # 本机自用
    uvicorn web.main:app --host 0.0.0.0 --port 8000              # 服务器部署（需配置访问密码）

前端构建产物存在时自动挂载 frontend/dist；不存在时 API 照常可用，
根路径给一句提示，不至于报 500。
"""
from __future__ import annotations

import os
import sys
import logging
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import Depends, FastAPI  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from web import deps  # noqa: E402
from web.routers import (  # noqa: E402
    allocation, budgets, dashboard, discipline, plans, positions,
    premium, review, signals, strategy, watchlist, wealth, wealth_archive,
)
from monitor.logging_config import setup_logging  # noqa: E402

setup_logging()
logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIST = ROOT / "frontend" / "dist"

_scheduler = None


def _bound_host() -> str:
    """uvicorn 的监听地址：优先读环境变量，其次从命令行参数猜，默认按本机处理。"""
    host = os.getenv("ETF_HOST")
    if host:
        return host
    argv = sys.argv
    if "--host" in argv:
        i = argv.index("--host")
        if i + 1 < len(argv):
            return argv[i + 1]
    return "127.0.0.1"


def _start_scheduler():
    """在后台线程里跑 APScheduler，复用 monitor.scheduler 的任务定义。

    用 BackgroundScheduler（不是 CLI 那个阻塞版 BlockingScheduler），
    否则会把 uvicorn 的事件循环卡死。
    """
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.cron import CronTrigger

    from monitor import config
    from monitor.scheduler import run_once, run_overnight

    sched = BackgroundScheduler(timezone=config.TIMEZONE)
    for hh, mm in config.FULL_SCAN_TIMES:
        sched.add_job(run_once,
                      CronTrigger(day_of_week=config.SCAN_DAYS_OF_WEEK,
                                  hour=hh, minute=mm, timezone=config.TIMEZONE),
                      id=f"scan_{hh:02d}{mm:02d}", misfire_grace_time=3600)
    oh, om = config.OVERNIGHT_SCAN_TIME
    sched.add_job(run_overnight,
                  CronTrigger(day_of_week=config.SCAN_DAYS_OF_WEEK,
                              hour=oh, minute=om, timezone=config.TIMEZONE),
                  id=f"overnight_{oh:02d}{om:02d}", misfire_grace_time=3600)
    sched.start()

    times = "、".join(f"{h:02d}:{m:02d}" for h, m in config.FULL_SCAN_TIMES)
    logger.info("后台调度已启动：完整扫描 %s，隔夜参考 %02d:%02d（%s，%s）",
                times, oh, om, config.SCAN_DAYS_OF_WEEK, config.TIMEZONE)
    return sched


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _scheduler

    from monitor import database as db
    db.init_db()      # 建表 + 补列 + 种子数据，幂等

    host = _bound_host()
    deps.LOCAL_ONLY = host in ("127.0.0.1", "localhost", "::1")
    if not deps.LOCAL_ONLY and not deps.ACCESS_TOKEN:
        logger.warning("服务监听在 %s 但未配置访问密码，所有 /api 请求将被拒绝。"
                       "请修改 monitor/config.py 或设置 ETF_ACCESS_TOKEN 后重启。", host)

    if os.getenv("ETF_DISABLE_SCHEDULER") != "1":
        _scheduler = _start_scheduler()

    yield

    if _scheduler:
        _scheduler.shutdown(wait=False)
        logger.info("后台调度已停止")


app = FastAPI(title="ETF Keep", version="1.5", lifespan=lifespan,
              description="个人 ETF 定投驾驶舱：不做交易执行，只做展示/记录/建议。")

for r in (dashboard, positions, allocation, watchlist, plans, budgets,
          strategy, signals, premium, discipline, review, wealth,
          wealth_archive):
    app.include_router(r.router, prefix="/api",
                       dependencies=[Depends(deps.token_required)])


@app.get("/api/health")
def health() -> dict:
    """健康检查，不需要 token（供反代/监控探活用，不泄露任何数据）。"""
    return {"status": "ok"}


if FRONTEND_DIST.is_dir():
    # 静态资源（/assets/xxx.js|css）直接由 StaticFiles 提供
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False, response_model=None)
    def spa_fallback(full_path: str) -> FileResponse:
        """SPA history 模式回退：/dashboard、/positions 这些路径在磁盘上并不存在文件，
        必须一律返回 index.html 交给前端路由处理，否则刷新页面或直接粘贴链接就是 404。

        /api 前缀不会走到这里（前面已注册的真实路由优先匹配），但真实存在的
        静态文件（favicon 之类）仍然直接返回，不要塞给前端路由。
        """
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
else:
    @app.get("/")
    def _no_frontend() -> JSONResponse:
        return JSONResponse({
            "message": "前端尚未构建。API 可用，见 /docs。",
            "build": "cd frontend && npm install && npm run build",
        })
