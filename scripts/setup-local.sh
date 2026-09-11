#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
python3 -m venv "$ROOT_DIR/collector/.venv"
"$ROOT_DIR/collector/.venv/bin/python" -m pip install -q --disable-pip-version-check --upgrade pip
"$ROOT_DIR/collector/.venv/bin/python" -m pip install -q --disable-pip-version-check "$ROOT_DIR/collector"
mkdir -p "$ROOT_DIR/logs"
echo "安装完成。运行 scripts/configure.py，再运行 scripts/check-config.sh"
