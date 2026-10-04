# 安装前先选择部署位置

## 必须先问
“你要安装在自己的服务器上，还是当前电脑上？服务器适合 24 小时在线；电脑关机或休眠后无法持续运行。”
用户已明确选择则不重复问；没有选择时暂停安装，不根据当前电脑操作系统默认本地部署。

## A. 自己的服务器
1. 确认服务器地址、SSH 用户名和端口（默认 22）。自动首次安装支持 Ubuntu 24.04，需要 root 或 sudo 权限。
2. 在当前电脑的项目目录运行（只需 Python 3 和 OpenSSH，不用先安装本地项目依赖）：
   - macOS/Linux：`python3 scripts/deploy-server.py`
   - Windows PowerShell：`py -3 scripts/deploy-server.py`
3. 入口显示目标并确认，通过原生 SSH 连接。支持服务器已启用的密码认证或已有 SSH 密钥认证，不修改认证策略。首次连接请用户对照云厂商控制台确认主机指纹，不能关闭主机校验。
4. 服务器密码仅由本人在终端 SSH password 提示处隐藏输入，不在聊天中索取，不写进命令、文件或日志。没有可供本人操作的交互终端时，交接该步骤，让用户在自己的终端运行入口；不能用明文密码或 sshpass 代替。
5. 登录后脚本在远程安装 git、克隆仓库到远程用户的 ~/feishu-video-transcript-collector，再执行服务器安装器。已有目录或同名服务时停止，不覆盖原配置或打断任务。
6. 用户在终端输入自己的 API、飞书机器人和文档配置，密钥直接保存到服务器 .env。sudo 密码也由本人输入。

如果已经位于目标服务器的 SSH 终端，在克隆的项目目录执行：
```bash
./scripts/install-server.sh
```
安装器先安装系统依赖和虚拟环境，再交互配置、检查、注册服务。不必先执行 setup-local.sh 或 configure.py。

## B. 当前电脑
只有明确选择本地才执行。需要 Python 3.11+、ffmpeg、curl。

macOS / Linux：
```bash
./scripts/setup-local.sh
./scripts/configure.py
./scripts/check-config.sh
./scripts/run-local.sh
```

Windows PowerShell：
```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\setup-windows.ps1
.\scripts\configure-windows.ps1
.\scripts\check-config.ps1
.\scripts\run-windows.ps1
```

密钥由本人在终端输入，不在聊天提供。电脑必须保持开机、不休眠且机器人进程持续运行。

## 执行边界与完成标准
- 只执行现有脚本，不重新设计、不通读 src；失败只读取相关且脱敏的错误。
- 已有安装先检查运行任务和备份，保留 .env 和定制代码，不覆盖、不自动重启，不启动两个同凭证实例。
- 配置检查 0 项失败；不打印 .env，不自动测试付费 API。
- 服务器部署必须在服务器上确认 `systemctl is-active feishu-content-collector` 为 active，`systemctl is-enabled feishu-content-collector` 为 enabled；检查日志确认飞书长连接成功。日志可能包含连接凭证，只报告状态和脱敏错误，不原样回传。
- 本地安装确认本地进程持续运行。克隆成功、配置完成或本地启动都不等于服务器上线。
- 最后让用户在飞书发送一条链接，验收回复和文档追加。
