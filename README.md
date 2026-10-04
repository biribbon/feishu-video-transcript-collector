# 飞书视频文案采集机器人

把抖音、小红书、B站、视频号或知乎回答/文章链接发给飞书机器人，自动提取元数据和文案，
生成内容摘要与情绪价值分析，并追加到指定飞书文档。

> 本项目面向个人研究和已获授权的内容整理。请遵守内容平台条款、著作权规则与
> 所在地区法律，不要采集、传播无权使用的内容。

## 功能

- 飞书 WebSocket 长连接，无需公网回调地址。
- 支持抖音、小红书、B站、视频号、知乎链接。
- 提取标题、作者、发布时间、点赞/收藏/评论/播放量及原始链接。
- 视频音频自动分片，通过硅基流动 `XingChenAGI/XingChenASR-V3.2-Ultra` 转写。
- 使用硅基流动 DeepSeek-V3 对全文分段、总结并分析浅层/深层情绪。
- 结果写入普通飞书文档或知识库文档。
- 并发队列、消息去重、网络重试、临时视频自动清理。
- 支持 macOS、Windows、Ubuntu、Docker。

## 数据流

```text
飞书消息
  → 识别平台并获取元数据
  → 视频：下载临时媒体并提取音频 → 硅基流动星辰 Ultra ASR 转写
  → 图文/知乎回答与文章：直接提取正文
  → DeepSeek 全文分段、摘要、情绪分析
  → 追加至飞书文档
  → 删除本地临时媒体
```

## 服务依赖

| 服务 | 用途 | 说明 |
|---|---|---|
| TikHub | 抖音、小红书、B站、视频号、知乎解析 | 需要用户自己的 API Key；中国大陆推荐 `.dev` 域名 |
| 硅基流动 ASR | 语音转文字 | 默认 `XingChenAGI/XingChenASR-V3.2-Ultra`，复用硅基流动密钥 |
| 硅基流动 | 摘要与情绪分析 | 不配置时仍可保留逐字稿 |
| 飞书开放平台 | 消息接入和文档写入 | 使用企业自建应用 |
| ffmpeg | 音视频处理 | 系统依赖 |

本仓库不提供、转售或共享任何第三方 API 密钥。

## 快速开始

### 使用 Codex 安装（最省步骤）

克隆项目后，在自己的 Codex 中发送：

> 请先问我安装到自己的服务器还是当前电脑，再严格按照 CODEX_SETUP.md 的对应分支部署。不要重新设计或改写代码，
> 不要读取或输出 .env 中的密钥。

详见 [Codex 极简部署说明](CODEX_SETUP.md)。

### 先选择：自己的服务器还是当前电脑？

- **自己的服务器（24 小时在线）**：准备 Ubuntu 24.04、SSH 地址、用户名、端口及登录方式。在电脑克隆项目后运行 `python3 scripts/deploy-server.py`（Windows 用 `py -3 scripts/deploy-server.py`），通过 SSH 登录后自动在服务器克隆、安装和注册服务。无需先装本地机器人依赖。
- 支持服务器已启用的密码登录；密码只在 SSH 终端提示处本人隐藏输入，不发送给 Codex，不保存到仓库。首次连接需要本人核对主机指纹；没有交互终端时由本人运行入口。
- **当前电脑**：明确选择本机后再按下方步骤安装；关机、休眠或结束进程后无法持续采集。
- 已有安装不会被远程首次安装脚本覆盖，需先确认更新及任务完成情况。

### macOS / Linux

要求 Python 3.11+、ffmpeg 和 curl：

```bash
git clone https://github.com/biribbon/feishu-video-transcript-collector.git
cd feishu-video-transcript-collector
./scripts/setup-local.sh
./scripts/configure.py
./scripts/check-config.sh
./scripts/run-local.sh
```

`configure.py` 使用不回显输入收集密钥，避免密钥进入 Shell 历史。完整的飞书应用、
Windows 和 Ubuntu 服务器操作见[中文部署手册](docs/DEPLOYMENT.zh-CN.md)。

### Docker Compose

先复制并填写配置：

```bash
cp .env.employee.example .env
docker compose up -d --build
docker compose logs -f
```

## 飞书配置摘要

1. 创建企业自建应用并启用机器人。
2. 开通接收/回复消息、编辑云文档权限；使用知识库时增加知识库读取权限。
3. 选择长连接接收事件，订阅 `im.message.receive_v1`。
4. 发布应用并由管理员审核。
5. 将目标文档共享给应用/机器人并授予编辑权限。
6. 配置 App ID、App Secret，以及 `docx` document ID 或 wiki token。

飞书后台的具体权限名称可能随平台调整，以后台当前显示为准。

## 环境变量

配置模板位于 [`.env.employee.example`](.env.employee.example)。核心字段：

```dotenv
TIKHUB_API_KEY=
ASR_PROVIDER=siliconflow
ASR_MODEL=XingChenAGI/XingChenASR-V3.2-Ultra
SILICONFLOW_API_KEY=
FEISHU_BOT_APP_ID=
FEISHU_BOT_APP_SECRET=
FEISHU_TARGET_DOC_ID=
```

普通文档和知识库配置二选一。不要提交 `.env`。

## 测试

```bash
cd collector
.venv/bin/python -m unittest discover -s tests -v
```

测试使用 mock，不会调用付费 API。

## 安全与隐私

- API 密钥只保存在部署机器的 `.env` 中。
- 视频仅作为转写临时文件，任务结束后删除。
- 日志不会主动打印密钥，但分享日志前仍应检查链接及业务信息。
- 发现漏洞请按 [SECURITY.md](SECURITY.md) 私下报告，不要提交公开 Issue。

## 许可证

[MIT License](LICENSE)。第三方服务、平台内容及其 API 分别适用各自条款。

## B站与知乎接入

- B站：发送 `https://www.bilibili.com/video/BV…`、`av…` 或 `https://b23.tv/…` 视频分享链接。多分P默认第1P，链接带 `?p=2` 时只采集第2P，不自动采集全集。通过 TikHub 获取详情和播放地址，优先下载独立音轨，使用现有 ASR 转写。
- 知乎：发送 `https://www.zhihu.com/question/问题ID/answer/回答ID` 或 `https://www.zhihu.com/answer/回答ID`；也支持 `https://zhuanlan.zhihu.com/p/文章ID`。使用 TikHub 的回答/专栏文章详情接口，保留完整正文并按现有策略分段、摘要和情绪分析，不调用语音转写。
- 知乎问题首页没有指定回答，会提示发送具体回答链接；暂不支持问题下全部回答、想法、独立视频或绕过付费/登录限制。接口标明正文截断时会报错，不拿摘要冒充全文。
- 复用已有 `TIKHUB_API_KEY` / `TIKHUB_BASE_URL`，无需新增平台密钥。TikHub 请求仍按供应商规则收费。
- 飞书采集格式不变：标题、作者、平台、采集时间、原始链接、互动数据、发布时间、内容摘要、情绪分析、文案全文。知乎赞同数映射到点赞；接口没有返回的统计值沿用 0，这不代表真实互动数为零。
