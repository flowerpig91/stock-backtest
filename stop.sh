#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$PROJECT_DIR/.run/web.pid"

if [[ ! -f "$PID_FILE" ]]; then
  echo "服务未运行：没有找到 PID 文件。"
  exit 0
fi

PID="$(cat "$PID_FILE")"
if ! kill -0 "$PID" 2>/dev/null; then
  rm -f "$PID_FILE"
  echo "服务已经停止，已清理失效的 PID 文件。"
  exit 0
fi

kill "$PID"
for _ in {1..10}; do
  if ! kill -0 "$PID" 2>/dev/null; then
    rm -f "$PID_FILE"
    echo "服务已停止，PID: $PID"
    exit 0
  fi
  sleep 1
done

echo "服务在 10 秒内未退出，正在强制停止……"
kill -9 "$PID"
rm -f "$PID_FILE"
echo "服务已强制停止，PID: $PID"

