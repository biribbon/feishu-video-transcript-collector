#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SERVICE_NAME="feishu-content-collector"

if [ ! -f "$ROOT_DIR/.env" ]; then
  echo "缺少 $ROOT_DIR/.env；请先复制模板并填写" >&2
  exit 1
fi

sudo apt-get update -qq
sudo apt-get install -y -qq python3 python3-venv ffmpeg curl
"$ROOT_DIR/scripts/setup-local.sh"
chmod 600 "$ROOT_DIR/.env"
"$ROOT_DIR/scripts/check-config.sh"

SERVICE_TMP="$(mktemp)"
trap 'rm -f "$SERVICE_TMP"' EXIT
sed \
  -e "s|__WORKING_DIRECTORY__|$ROOT_DIR/collector|g" \
  -e "s|__ENV_FILE__|$ROOT_DIR/.env|g" \
  -e "s|__PYTHON__|$ROOT_DIR/collector/.venv/bin/python|g" \
  "$ROOT_DIR/deploy/employee-content-collector.service.template" > "$SERVICE_TMP"
sudo install -m 644 "$SERVICE_TMP" "/etc/systemd/system/$SERVICE_NAME.service"
sudo systemctl daemon-reload
sudo systemctl enable --now "$SERVICE_NAME"
sudo systemctl --no-pager --full status "$SERVICE_NAME"
