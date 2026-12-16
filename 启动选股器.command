#!/bin/zsh
set -euo pipefail

export PATH="/opt/homebrew/bin:/usr/local/bin:/Applications/Docker.app/Contents/Resources/bin:$PATH"
cd "${0:A:h}"

pause_on_interactive() {
  if [[ -t 0 ]]; then
    read "?按回车退出"
  fi
}

if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
  print "未检测到 Docker 或 Docker Compose，请先安装 Docker Desktop。"
  pause_on_interactive
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  if [[ -d "/Applications/Docker.app" ]]; then
    print "Docker Desktop 未启动，正在自动打开并等待就绪..."
    open -a Docker
    ready=0
    for _ in {1..45}; do
      if docker info >/dev/null 2>&1; then
        ready=1
        break
      fi
      sleep 2
    done
    if [[ "$ready" -ne 1 ]]; then
      print "等待 Docker Desktop 启动超时，请确认 Docker 已就绪后重试。"
      pause_on_interactive
      exit 1
    fi
  else
    print "Docker 守护进程未运行，请先启动 Docker 后重试。"
    pause_on_interactive
    exit 1
  fi
fi

EFFECTIVE_PORT="${PORT:-}"
if [[ -z "$EFFECTIVE_PORT" && -f ".env" ]]; then
  EFFECTIVE_PORT="$(grep -E '^[[:space:]]*PORT=' .env | tail -n 1 | cut -d '=' -f 2- | tr -d '[:space:]"'"'" || true)"
fi
EFFECTIVE_PORT="${EFFECTIVE_PORT:-8501}"

# Detect non-Docker local listeners holding the target port before starting Compose.
existing_frontend_port="$(docker compose port frontend 80 2>/dev/null || true)"
if [[ "$existing_frontend_port" != *":${EFFECTIVE_PORT}" ]]; then
  port_conflict="$(lsof -nP -iTCP:"${EFFECTIVE_PORT}" -sTCP:LISTEN 2>/dev/null | awk 'NR>1 {print $1 " (PID " $2 ")"}' | head -n 1 || true)"
  if [[ -n "$port_conflict" ]]; then
    print "端口 ${EFFECTIVE_PORT} 已被本地进程占用：${port_conflict}"
    print "请先停止该进程，或换一个端口启动，例如：PORT=8502 ./启动选股器.command"
    pause_on_interactive
    exit 1
  fi
fi

print "正在通过 Docker Compose 构建并启动服务（前端 Nginx + 后端 FastAPI）..."
docker compose up -d --build --wait

if ! curl -fsS "http://127.0.0.1:${EFFECTIVE_PORT}/api/health" >/dev/null 2>&1; then
  print "容器已启动，但健康检查未通过，请查看日志：docker compose logs"
  pause_on_interactive
  exit 1
fi

APP_URL="http://127.0.0.1:${EFFECTIVE_PORT}/industries"
print ""
print "选股器已启动："
print "  行业涨幅榜: ${APP_URL}"
print "  全市场趋势: http://127.0.0.1:${EFFECTIVE_PORT}/market-scan"
print "  API 文档:   http://127.0.0.1:${EFFECTIVE_PORT}/docs"
print "如需停止，请双击「停止选股器.command」或运行 docker compose down"

if command -v open >/dev/null 2>&1; then
  open "$APP_URL"
fi
