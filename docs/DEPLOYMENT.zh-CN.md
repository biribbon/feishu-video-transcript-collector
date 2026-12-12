# 飞书视频文案机器人：员工独立部署手册

本安装包是一份独立机器人。每位员工使用自己的 API 账号、飞书应用和目标文档，
不会连接原机器人的服务器，也不包含原机器人的密钥、Cookie、日志或素材。

若由员工自己的 Codex 安装，请只让 Codex 读取根目录 `CODEX_SETUP.md`，执行其中
对应部署位置的固定命令；安装前必须先问是自己的服务器还是当前电脑，不能根据当前操作系统默认本机安装。无需分析或重写项目。

## 功能与费用归属

| 服务 | 用途 | 是否必须 |
|---|---|---|
| TikHub | 抖音、小红书、B站、视频号、知乎的元数据和视频地址 | 使用这些平台时必须，由员工自行注册充值 |
| 硅基流动 | XingChenAGI/XingChenASR-V3.2-Ultra 转写，以及 DeepSeek-V3 分段、摘要、情绪分析 | 默认必须，填写自己的 SILICONFLOW_API_KEY |
| 阿里云百炼 DashScope | `qwen3-asr-flash` 转写备选 | 默认不调用；切回时配置 ASR_PROVIDER=dashscope、ASR_MODEL=qwen3-asr-flash 和 DASHSCOPE_API_KEY |
| 飞书开放平台 | 接收消息、回复消息、写入员工文档 | 必须，使用员工所在企业的自建应用 |

目前支持：抖音、小红书、B站、视频号、知乎。五个平台均使用 TikHub 获取元数据、视频地址或正文；
小红书优先使用 TikHub Web V3 详情，失败或缺少正文、视频流时切换 App V2。使用 curl 下载媒体、FFmpeg 提取音频。

## 一、准备账号和密钥

1. TikHub：注册、验证邮箱、充值并创建 API Key。中国大陆网络使用
   `https://api.tikhub.dev`，海外使用 `https://api.tikhub.io`。
2. 阿里云百炼：仅在选择阿里转写时需要开通。
3. 硅基流动：创建 API Key，用于星辰 Ultra 转写及 DeepSeek 分段、摘要与情绪分析。
4. 密钥只填写到目标部署机器的 `.env`，不要发到群聊、截图、网盘或提交 Git。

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

自动首次安装支持 Ubuntu 24.04，需要 root 或 sudo 权限。Python 要求 3.11+，其他系统需单独适配，不要直接执行 apt 安装器。

在当前电脑克隆项目后运行（Windows 将 python3 换成 py -3）：

```bash
python3 scripts/deploy-server.py
```

依次填写服务器地址、SSH 用户名和端口；确认目标，核对首次连接的主机指纹。
服务器密码由本人在 SSH password 提示处输入，不回显；脚本不接收、不保存密码。
登录后自动在远程克隆和安装，再由本人输入 API 与飞书配置，注册常驻服务。
已有目录或服务时会停止，避免覆盖配置或中断任务。

如果已经 SSH 登录服务器并克隆项目，直接运行：

```bash
./scripts/install-server.sh
```

管理命令：

```bash
sudo systemctl status feishu-content-collector
sudo systemctl restart feishu-content-collector
sudo journalctl -u feishu-content-collector -f
```

安装脚本会创建独立虚拟环境，将 `.env` 权限设为仅当前用户可读写，并注册
systemd 服务（以安装用户身份运行）。已有服务时首次安装脚本会停止；更新或迁移目录需先等任务完成、备份，再单独调整服务，不要盲目重装。

## 五、验证

1. 运行配置检查，所有必需项应显示 `OK`。
2. 在飞书私聊机器人发送一条短视频分享链接。
3. 机器人先回复“已加入采集队列”，完成后回复结果。
4. 目标文档应新增标题、原始链接、互动数据、内容摘要、情绪价值分析和全文。

配置检查不会打印任何密钥，也不会产生付费 API 请求。

## 常见问题

- 收不到消息：检查应用已发布、机器人已加入会话、长连接事件和消息事件已开启。
- 能回复但写不了文档：检查文档可编辑权限、doc ID，以及应用的云文档权限。
- 抖音/小红书/B站/视频号/知乎 401 或 402：检查员工自己的 TikHub Key、余额和 API 域名。
- ASR 失败：检查当前 ASR_PROVIDER 对应的密钥和模型权限。默认使用硅基流动 audio/transcriptions 接口；单文件限制 1 小时/50MB，项目保留 170 秒分片和自动重试，不自动切换阿里。
- 没有摘要/情绪分析：检查硅基流动 Key；这不会影响已经生成的逐字稿。
- Linux 服务反复重启：用 `journalctl` 查看错误，不要把完整日志和 `.env` 发到群里。

## B站与知乎接入

- B站：发送 `https://www.bilibili.com/video/BV…`、`av…` 或 `https://b23.tv/…` 视频分享链接。多分P默认第1P，链接带 `?p=2` 时只采集第2P，不自动采集全集。通过 TikHub 获取详情和播放地址，优先下载独立音轨，使用现有 ASR 转写。
- 知乎：发送 `https://www.zhihu.com/question/问题ID/answer/回答ID` 或 `https://www.zhihu.com/answer/回答ID`；也支持 `https://zhuanlan.zhihu.com/p/文章ID`。使用 TikHub 的回答/专栏文章详情接口，保留完整正文并按现有策略分段、摘要和情绪分析，不调用语音转写。
- 知乎问题首页没有指定回答，会提示发送具体回答链接；暂不支持问题下全部回答、想法、独立视频或绕过付费/登录限制。接口标明正文截断时会报错，不拿摘要冒充全文。
- 复用已有 `TIKHUB_API_KEY` / `TIKHUB_BASE_URL`，无需新增平台密钥。TikHub 请求仍按供应商规则收费。
- 飞书采集格式不变：标题、作者、平台、采集时间、原始链接、互动数据、发布时间、内容摘要、情绪分析、文案全文。知乎赞同数映射到点赞；接口没有返回的统计值沿用 0，这不代表真实互动数为零。
