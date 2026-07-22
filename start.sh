#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_DIR="$PROJECT_DIR/.run"
PID_FILE="$PID_DIR/web.pid"
LOG_DIR="$PROJECT_DIR/logs"
LOG_FILE="$LOG_DIR/web-server.log"
VENV_UVICORN="$PROJECT_DIR/.venv/bin/uvicorn"

if [[ -x "$VENV_UVICORN" ]]; then
  UVICORN="$VENV_UVICORN"
elif command -v uvicorn >/dev/null 2>&1; then
  UVICORN="$(command -v uvicorn)"
else
  echo "启动失败：没有找到 uvicorn，请先安装 requirements.txt。"
  exit 1
fi

mkdir -p "$PID_DIR" "$LOG_DIR"

if [[ -f "$PID_FILE" ]]; then
  OLD_PID="$(cat "$PID_FILE")"
  if kill -0 "$OLD_PID" 2>/dev/null; then
    echo "服务已经运行，PID: $OLD_PID"
    exit 0
  fi
  rm -f "$PID_FILE"
fi

export ETF_ACCESS_TOKEN="123456"

cd "$PROJECT_DIR"
nohup "$UVICORN" web.main:app --host 0.0.0.0 --port 8000 \
  >>"$LOG_FILE" 2>&1 &
PID=$!
echo "$PID" >"$PID_FILE"

sleep 1
if ! kill -0 "$PID" 2>/dev/null; then
  rm -f "$PID_FILE"
  echo "启动失败，请查看日志：$LOG_FILE"
  exit 1
fi

echo "服务启动成功"
echo "访问地址：http://localhost:8000"
echo "进程 PID：$PID"
echo "运行日志：$LOG_FILE"
