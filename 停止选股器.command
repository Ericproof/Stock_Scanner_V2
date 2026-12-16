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
  print "未检测到 Docker 或 Docker Compose。"
  pause_on_interactive
  exit 1
fi

if ! docker info >/dev/null 2>&1; then
  print "Docker 未运行，选股器服务当前未启动。"
  exit 0
fi

print "正在停止选股器容器（保留历史缓存数据卷 scanner_cache）..."
docker compose down
print "选股器已停止。"
