"""
FastAPI 应用入口

一个进程同时承担两件事，一个 systemd unit 就能管全部：
  1. HTTP 服务（Web 页面 + /api 接口）
  2. APScheduler 后台线程（交易日 10:00 / 14:30 完整扫描、23:30 隔夜外盘参考）

启动：
    uvicorn web.main:app --host 127.0.0.1 --port 8000            # 本机自用
    uvicorn web.main:app --host 0.0.0.0 --port 8000              # 服务器部署（必须配置 HTTPS 与密钥）

前端构建产物存在时自动挂载 frontend/dist；不存在时 API 照常可用，
根路径给一句提示，不至于报 500。
"""
from __future__ import annotations

import os
import sys
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import Depends, FastAPI, HTTPException, Request  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from web import deps  # noqa: E402
from web.demo import router as demo  # noqa: E402
from web.routers import (  # noqa: E402
    ai_coach, allocation, architecture, auth, budgets, dashboard, discipline, ios, market_data,
    notifications, plans, positions, premium, review, signals, strategy, wealth, wealth_archive,
)
from monitor.logging_config import setup_logging  # noqa: E402

setup_logging()
logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIST = ROOT / "frontend" / "dist"

_scheduler = None


def _start_scheduler():
    """在后台线程里跑 APScheduler，复用 monitor.scheduler 的任务定义。

    用 BackgroundScheduler（不是 CLI 那个阻塞版 BlockingScheduler），
    否则会把 uvicorn 的事件循环卡死。
    """
    from apscheduler.schedulers.background import BackgroundScheduler
    from apscheduler.triggers.cron import CronTrigger

    from monitor import config
    from monitor.scheduler import run_market_data_worker, run_once, run_overnight

    sched = BackgroundScheduler(timezone=config.TIMEZONE)
    sched.add_job(
        run_market_data_worker, "interval",
        seconds=config.MARKET_DATA_WORKER_INTERVAL_SECONDS,
        id="market_data_worker", max_instances=1, coalesce=True,
    )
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

    if os.getenv("ETF_DISABLE_SCHEDULER") != "1":
        _scheduler = _start_scheduler()

    yield

    if _scheduler:
        _scheduler.shutdown(wait=False)
        logger.info("后台调度已停止")


app = FastAPI(title="ETF Keep", version="1.5", lifespan=lifespan,
              description="ETF Keep 中文 API 文档：面向境内上市 ETF 的定投、持仓、观察和市场数据管理。")


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    request.state.request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    code_by_status = {
        400: "BAD_REQUEST", 401: "UNAUTHORIZED", 403: "FORBIDDEN",
        404: "NOT_FOUND", 409: "CONFLICT", 429: "RATE_LIMITED",
        501: "NOT_IMPLEMENTED", 503: "SERVICE_UNAVAILABLE",
    }
    ai_error_messages = {
        "AI_COACH_DISABLED": "AI 投资教练当前未启用",
        "AI_COACH_UNAVAILABLE": "AI 投资教练暂时不可用，请稍后重试",
        "AI_COACH_TIMEOUT": "AI 投资教练响应超时，请稍后重试",
        "AI_COACH_INVALID_RESPONSE": "AI 投资教练暂时无法生成有效回答",
        "AI_COACH_CONTEXT_UNAVAILABLE": "暂时无法读取投资上下文",
    }
    ai_error_code = (
        exc.detail if isinstance(exc.detail, str) and exc.detail in ai_error_messages
        else None
    )
    return JSONResponse(
        status_code=exc.status_code,
        headers=exc.headers,
        content={
            "code": ai_error_code or code_by_status.get(
                exc.status_code, "REQUEST_FAILED"),
            "detail": ai_error_messages.get(ai_error_code, exc.detail),
            "request_id": request.state.request_id,
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={
        "code": "VALIDATION_ERROR",
        "detail": "请求参数格式不正确",
        "errors": exc.errors(),
        "request_id": request.state.request_id,
    })

app.include_router(auth.router, prefix="/api/v1")
# Demo 是独立的公开只读数据源，不绑定 current_user，也不创建游客账号。
app.include_router(demo.router, prefix="/api/v1")
app.include_router(
    ios.router, prefix="/api/v1",
    dependencies=[Depends(deps.token_required)],
)
app.include_router(
    architecture.router, prefix="/api/v1",
    dependencies=[Depends(deps.token_required)],
)

for r in (dashboard, positions, allocation, plans, budgets,
          strategy, signals, premium, discipline, review, wealth, market_data,
          wealth_archive, notifications, ai_coach):
    app.include_router(r.router, prefix="/api/v1",
                       dependencies=[Depends(deps.token_required)])


@app.get("/api/v1/health")
def health() -> dict:
    """健康检查，不需要 token（供反代/监控探活用，不泄露任何数据）。"""
    from monitor.infrastructure import redis_health
    return {"status": "ok", "redis": redis_health()}


from web.openapi_cn import install_chinese_openapi  # noqa: E402
install_chinese_openapi(app)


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
