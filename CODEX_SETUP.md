# Codex 极简部署指令

把本压缩包解压后，在员工自己的 Codex 中发送下面这句话：

> 请严格按照 CODEX_SETUP.md 部署这个现成项目。不要重新设计、不要改写代码、
> 不要通读 src，不要联网搜索教程；只执行与当前操作系统对应的命令。任何命令
> 失败时，只读取该命令的最后 50 行错误。不要读取或输出 .env 中的密钥。

Codex 只需执行以下流程。

## macOS / Linux 电脑

```bash
./scripts/setup-local.sh
./scripts/configure.py
./scripts/check-config.sh
./scripts/run-local.sh
```

`configure.py` 等待输入密钥时，让员工本人在终端输入；不要让员工把密钥发到
Codex 对话中。`run-local.sh` 启动后保持终端运行。

## Windows PowerShell

确认 Python 3.11+ 和 ffmpeg 已安装，然后：

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\setup-windows.ps1
.\scripts\configure-windows.ps1
.\scripts\check-config.ps1
.\scripts\run-windows.ps1
```

## Ubuntu 服务器

先运行本地安装和交互配置，再注册常驻服务：

```bash
./scripts/setup-local.sh
./scripts/configure.py
./scripts/install-server.sh
```

完成标准：配置检查为 0 项失败；本地机器人保持运行，或服务器服务
`feishu-content-collector` 为 `active`。不要测试付费 API，最后让员工自己在飞书
发送一条链接做验收。
