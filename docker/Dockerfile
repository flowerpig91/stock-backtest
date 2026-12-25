# syntax=docker/dockerfile:1
#
# ETF Keep：前端构建 + 后端运行的多阶段镜像。
# FastAPI 会自动托管 frontend/dist，所以一个容器同时提供 Web 页面和 /api 接口。
#
# 国内网络可通过 build-arg 切换镜像源，例如：
#   (在 docker/ 目录下) docker compose build \
#     --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
#     --build-arg NPM_REGISTRY=https://registry.npmmirror.com

# ───────────── 1) 构建 Vue 前端 ─────────────
FROM node:20-alpine AS frontend
ARG NPM_REGISTRY=https://registry.npmjs.org
WORKDIR /build

COPY frontend/package.json frontend/package-lock.json ./
RUN npm config set registry "$NPM_REGISTRY" && npm ci

COPY frontend/ ./
RUN npm run build

# ───────────── 2) 后端运行时 ─────────────
FROM python:3.11-slim AS runtime
ARG PIP_INDEX_URL=https://pypi.org/simple

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Shanghai

WORKDIR /app

COPY requirements.txt ./
RUN pip install --index-url "$PIP_INDEX_URL" -r requirements.txt

COPY config.py main.py monitor.py ./
COPY monitor/ ./monitor/
COPY web/ ./web/
COPY src/ ./src/
COPY --from=frontend /build/dist ./frontend/dist

# 运行时目录：日志、本地缓存。以非 root 用户运行。
RUN mkdir -p /app/logs /app/data /app/reports \
    && useradd --system --uid 10001 --home /app etfkeep \
    && chown -R etfkeep:etfkeep /app/logs /app/data /app/reports
USER etfkeep

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4).status == 200 else 1)"

CMD ["uvicorn", "web.main:app", "--host", "0.0.0.0", "--port", "8000"]
