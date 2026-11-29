#!/bin/zsh
set -e
cd "${0:A:h}"
if ! .venv/bin/python -c 'import fastapi, uvicorn' 2>/dev/null || ! command -v npm >/dev/null; then
  print "请先按 README.md 安装 Python 和 Node.js 依赖。"
  read "?按回车退出"
  exit 1
fi
if [[ ! -d frontend/node_modules ]]; then
  npm --prefix frontend ci
fi
npm --prefix frontend run build
exec .venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8501
