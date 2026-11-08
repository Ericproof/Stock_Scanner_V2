#!/bin/zsh
# 从脚本自身所在目录启动，避免双击时使用了错误工作目录。
set -e
cd "${0:A:h}"
if [[ ! -x .venv/bin/streamlit ]]; then
  print "请先执行：python3 -m venv .venv && .venv/bin/python -m pip install -e '.[dev]'"
  read "?按回车退出"
  exit 1
fi
exec .venv/bin/streamlit run app.py
