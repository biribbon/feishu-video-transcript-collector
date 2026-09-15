# 飞书视频文案机器人：员工独立部署手册

本安装包是一份独立机器人。每位员工使用自己的 API 账号、飞书应用和目标文档，
不会连接原机器人的服务器，也不包含原机器人的密钥、Cookie、日志或素材。

若由员工自己的 Codex 安装，请只让 Codex 读取根目录 `CODEX_SETUP.md`，执行其中
对应系统的固定命令；无需让它分析或重写项目，能显著减少 token 消耗。

## 功能与费用归属

| 服务 | 用途 | 是否必须 |
|---|---|---|
| TikHub | 抖音、小红书、视频号的元数据和视频地址 | 使用这三个平台时必须，由员工自行注册充值 |
| 硅基流动 | XingChenAGI/XingChenASR-V3.2-Ultra 转写，以及 DeepSeek-V3 分段、摘要、情绪分析 | 默认必须，填写自己的 SILICONFLOW_API_KEY |
| 阿里云百炼 DashScope | `qwen3-asr-flash` 转写备选 | 默认不调用；切回时配置 ASR_PROVIDER=dashscope、ASR_MODEL=qwen3-asr-flash 和 DASHSCOPE_API_KEY |
| 飞书开放平台 | 接收消息、回复消息、写入员工文档 | 必须，使用员工所在企业的自建应用 |

目前支持：抖音、小红书、B 站、视频号。抖音、小红书和视频号优先使用 TikHub；
B 站使用 `yt-dlp`。B站元数据不消耗 TikHub，小红书仅在 TikHub 异常时使用
网页/yt-dlp 兜底。

`yt-dlp` 仅用于 B 站及小红书失败时的备用路径，抖音和视频号不依赖它。员工完整
版将它作为 Python 依赖自动安装，无需员工或 Codex 单独配置，也不会消耗任何模型
API token。删除它会失去 B 站支持并降低小红书提取的容错能力，因此完整版保留。

## 一、准备账号和密钥

1. TikHub：注册、验证邮箱、充值并创建 API Key。中国大陆网络使用
   `https://api.tikhub.dev`，海外使用 `https://api.tikhub.io`。
2. 阿里云百炼：仅在选择阿里转写时需要开通。
3. 硅基流动：创建 API Key，用于星辰 Ultra 转写及 DeepSeek 分段、摘要与情绪分析。
4. 密钥只填写到本机 `.env`，不要发到群聊、截图、网盘或提交 Git。

参考入口：

- TikHub：https://user.tikhub.io/
- TikHub 文档：https://docs.tikhub.io/
- 阿里云百炼 API Key：https://bailian.console.aliyun.com/
- 硅基流动：https://cloud.siliconflow.cn/

## 二、创建飞书机器人

1. 登录 https://open.feishu.cn/，创建“企业自建应用”，开启机器人能力。
2. 添加机器人接收消息、以机器人身份回复消息、读取知识库（仅 wiki 方案）及
   编辑云文档所需权限。权限名称以飞书后台当前显示为准。
3. 在“事件与回调”选择“使用长连接接收事件”，订阅
   `im.message.receive_v1`（接收消息）。此方案无需公网域名和回调地址。
4. 创建并发布应用版本，由企业管理员审核通过。
5. 将机器人加入测试会话；把目标文档共享给该应用/机器人并授予可编辑权限。
6. 从“凭证与基础信息”复制 App ID 和 App Secret，填入 `.env`。

目标文档推荐使用普通 `docx` 链接：将 `/docx/` 后面的字符串填入
`FEISHU_TARGET_DOC_ID`，完整链接填入 `FEISHU_TARGET_DOC_URL`。若使用知识库，
填写 `/wiki/` 后的 token 和企业域名，并给应用知识库读取权限。

## 三、电脑安装

### macOS

先安装 Python 3.11+ 和 ffmpeg，然后在解压目录运行：

```bash
brew install python ffmpeg
./scripts/setup-local.sh
./scripts/configure.py
```

配置完成后检查并启动：

```bash
./scripts/check-config.sh
./scripts/run-local.sh
```

终端必须保持运行。需要 24 小时在线时建议部署 Linux 服务器。

### Windows 10/11

在 PowerShell 中进入解压目录：

```powershell
winget install Python.Python.3.12
winget install Gyan.FFmpeg
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\setup-windows.ps1
.\scripts\configure-windows.ps1
```

配置完成后运行：

```powershell
.\scripts\check-config.ps1
.\scripts\run-windows.ps1
```

如果刚安装 Python/ffmpeg，先关闭并重新打开 PowerShell。

## 四、Linux 服务器常驻部署

建议 Ubuntu 22.04/24.04。将安装包上传并解压后：

```bash
./scripts/setup-local.sh
./scripts/configure.py
./scripts/install-server.sh
```

管理命令：

```bash
sudo systemctl status feishu-content-collector
sudo systemctl restart feishu-content-collector
sudo journalctl -u feishu-content-collector -f
```

安装脚本会创建独立虚拟环境，将 `.env` 权限设为仅当前用户可读写，并注册
systemd 服务。移动项目目录后，需要重新运行安装脚本以更新服务路径。

## 五、验证

1. 运行配置检查，所有必需项应显示 `OK`。
2. 在飞书私聊机器人发送一条短视频分享链接。
3. 机器人先回复“已加入采集队列”，完成后回复结果。
4. 目标文档应新增标题、原始链接、互动数据、内容摘要、情绪价值分析和全文。

配置检查不会打印任何密钥，也不会产生付费 API 请求。

## 常见问题

- 收不到消息：检查应用已发布、机器人已加入会话、长连接事件和消息事件已开启。
- 能回复但写不了文档：检查文档可编辑权限、doc ID，以及应用的云文档权限。
- 抖音/小红书/视频号 401 或 402：检查员工自己的 TikHub Key、余额和 API 域名。
- ASR 失败：检查当前 ASR_PROVIDER 对应的密钥和模型权限。默认使用硅基流动 audio/transcriptions 接口；单文件限制 1 小时/50MB，项目保留 170 秒分片和自动重试，不自动切换阿里。
- 没有摘要/情绪分析：检查硅基流动 Key；这不会影响已经生成的逐字稿。
- Linux 服务反复重启：用 `journalctl` 查看错误，不要把完整日志和 `.env` 发到群里。
