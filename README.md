# 飞书视频文案采集机器人

把抖音、小红书、B 站或视频号链接发给飞书机器人，自动提取元数据和视频文案，
生成内容摘要与情绪价值分析，并追加到指定飞书文档。

> 本项目面向个人研究和已获授权的内容整理。请遵守内容平台条款、著作权规则与
> 所在地区法律，不要采集、传播无权使用的内容。

## 功能

- 飞书 WebSocket 长连接，无需公网回调地址。
- 支持抖音、小红书、B 站、视频号链接。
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
  → 下载临时视频并提取音频
  → 硅基流动星辰 Ultra ASR 转写
  → DeepSeek 全文分段、摘要、情绪分析
  → 追加至飞书文档
  → 删除本地临时媒体
```

## 服务依赖

| 服务 | 用途 | 说明 |
|---|---|---|
| TikHub | 抖音、小红书、视频号解析 | 需要用户自己的 API Key；中国大陆推荐 `.dev` 域名 |
| 硅基流动 ASR | 语音转文字 | 默认 `XingChenAGI/XingChenASR-V3.2-Ultra`，复用硅基流动密钥 |
| 硅基流动 | 摘要与情绪分析 | 不配置时仍可保留逐字稿 |
| 飞书开放平台 | 消息接入和文档写入 | 使用企业自建应用 |
| ffmpeg | 音视频处理 | 系统依赖 |
| yt-dlp | B站与小红书备用路径 | 安装脚本自动安装；其他平台不依赖 |

本仓库不提供、转售或共享任何第三方 API 密钥。

## 快速开始

### 使用 Codex 安装（最省步骤）

克隆项目后，在自己的 Codex 中发送：

> 请严格按照 CODEX_SETUP.md 部署这个现成项目。不要重新设计或改写代码，
> 不要读取或输出 .env 中的密钥。

详见 [Codex 极简部署说明](CODEX_SETUP.md)。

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
