#!/usr/bin/env python3
"""首次远程部署入口。认证交给原生 SSH，不接收或记录密码。"""
import ipaddress
import re
import shlex
import shutil
import subprocess
import sys

REMOTE_SCRIPT = r'''
set -eu
. /etc/os-release
if [ "$ID" != ubuntu ] || [ "$VERSION_ID" != 24.04 ]; then
  echo '自动首次部署仅支持 Ubuntu 24.04；未修改服务器。' >&2
  exit 1
fi
target="$HOME/feishu-video-transcript-collector"
if [ -e "$target" ] || [ -L "$target" ]; then
  echo '目录已存在；停止首次安装，请先确认更新方案。' >&2
  exit 1
fi
if systemctl cat feishu-content-collector.service >/dev/null 2>&1; then
  echo '服务已存在；停止首次安装，避免打断任务。' >&2
  exit 1
fi
if [ "$(id -u)" -eq 0 ]; then
  apt-get update -qq
  apt-get install -y -qq git
else
  sudo apt-get update -qq
  sudo apt-get install -y -qq git
fi
git clone https://github.com/biribbon/feishu-video-transcript-collector.git "$target"
cd "$target"
exec ./scripts/install-server.sh
'''


def ssh_command(host, user, port):
    try:
        ipaddress.ip_address(host)
        valid_host = True
    except ValueError:
        valid_host = len(host) <= 253 and all(
            re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
            for label in host.split(".")
        )
    if not valid_host or not re.fullmatch(r"[a-z_][a-z0-9_-]*", user):
        raise ValueError("服务器地址或 SSH 用户名格式无效")
    if not str(port).isdigit() or not 1 <= int(port) <= 65535:
        raise ValueError("SSH 端口应为 1–65535")
    return ["ssh", "-t", "-o", "StrictHostKeyChecking=ask", "-p", str(int(port)),
            "-l", user, host, "bash -lc " + shlex.quote(REMOTE_SCRIPT)]


def main():
    if not sys.stdin.isatty():
        print("请本人在交互终端运行，以便安全输入 SSH 密码；不要通过管道传入密码。")
        return 1
    if not shutil.which("ssh"):
        print("未找到 OpenSSH 客户端，请安装后重试。")
        return 1
    print("首次部署到自己的 Ubuntu 24.04 服务器，不在本机启动机器人。")
    print("密码只在 SSH / sudo 提示处本人输入，不回显；首次连接请核对主机指纹。")
    try:
        host = input("服务器 IP 或域名: ").strip()
        user = input("SSH 用户名 [root]: ").strip() or "root"
        port = input("SSH 端口 [22]: ").strip() or "22"
        command = ssh_command(host, user, port)
        if input(f"确认首次安装到 {user}@{host}:{port}？输入 YES: ").strip() != "YES":
            print("已取消，未连接服务器。")
            return 1
        # 继承本人终端，密码不经过 Python 或输出捕获。
        return subprocess.call(command)
    except (ValueError, EOFError, KeyboardInterrupt) as exc:
        print(f"安装未完成: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
