#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SERVICE_NAME="feishu-content-collector"

if [ "$(uname -s)" != Linux ] || [ ! -f /etc/os-release ]; then
  echo "此脚本应在目标 Ubuntu 24.04 服务器上执行。" >&2
  exit 1
fi
. /etc/os-release
if [ "$ID" != ubuntu ] || [ "$VERSION_ID" != 24.04 ]; then
  echo "自动首次安装目前仅支持 Ubuntu 24.04（Python 3.11+）。" >&2
  exit 1
fi
if [[ ! "$ROOT_DIR" =~ ^[a-zA-Z0-9/_.-]+$ ]]; then
  echo "安装路径不能包含空格或特殊字符，请使用普通目录名。" >&2
  exit 1
fi
if systemctl cat "$SERVICE_NAME.service" >/dev/null 2>&1; then
  echo "服务已存在；为保护运行任务，首次安装器不会覆盖或重启。请先确认更新方案。" >&2
  exit 1
fi
ADMIN=()
if [ "$(id -u)" -ne 0 ]; then ADMIN=(sudo); fi

"${ADMIN[@]}" apt-get update -qq
"${ADMIN[@]}" apt-get install -y -qq python3 python3-venv ffmpeg curl
python3 -c 'import sys; assert sys.version_info >= (3, 11), "需要 Python 3.11+"'
"$ROOT_DIR/scripts/setup-local.sh"
if [ ! -f "$ROOT_DIR/.env" ]; then
  "$ROOT_DIR/collector/.venv/bin/python" "$ROOT_DIR/scripts/configure.py"
fi
chmod 600 "$ROOT_DIR/.env"
"$ROOT_DIR/scripts/check-config.sh"

SERVICE_TMP="$(mktemp)"
trap 'rm -f "$SERVICE_TMP"' EXIT
sed \
  -e "s|__WORKING_DIRECTORY__|$ROOT_DIR/collector|g" \
  -e "s|__ENV_FILE__|$ROOT_DIR/.env|g" \
  -e "s|__PYTHON__|$ROOT_DIR/collector/.venv/bin/python|g" \
  -e "s|__SERVICE_USER__|$(id -un)|g" \
  "$ROOT_DIR/deploy/employee-content-collector.service.template" > "$SERVICE_TMP"
"${ADMIN[@]}" install -m 644 "$SERVICE_TMP" "/etc/systemd/system/$SERVICE_NAME.service"
"${ADMIN[@]}" systemctl daemon-reload
"${ADMIN[@]}" systemctl enable --now "$SERVICE_NAME"
"${ADMIN[@]}" systemctl is-enabled "$SERVICE_NAME"
"${ADMIN[@]}" systemctl is-active "$SERVICE_NAME"
echo "服务已注册。请检查脱敏后的飞书连接状态，并发送一条链接完成验收。"
