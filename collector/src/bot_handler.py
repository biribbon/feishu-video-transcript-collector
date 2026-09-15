"""飞书机器人消息处理：提取URL → 调用采集 → 回复结果"""

import json
import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import lark_oapi as lark
from lark_oapi.api.im.v1 import (
    P2ImMessageReceiveV1,
    ReplyMessageRequest,
    ReplyMessageRequestBody,
)

from .feishu import FeishuWriter
from .platform import detect_platform
from .types import CollectResult

logger = logging.getLogger(__name__)

URL_PATTERN = re.compile(r"https?://[^\s\"'<>]+")
_MAX_COLLECT_WORKERS = max(1, min(5, int(os.getenv("COLLECT_MAX_WORKERS", "3"))))
_COLLECT_EXECUTOR = ThreadPoolExecutor(
    max_workers=_MAX_COLLECT_WORKERS, thread_name_prefix="collect"
)
_REPLY_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="reply")
_SEEN_TTL_SECONDS = 24 * 60 * 60
_seen_messages: dict[str, float] = {}
_seen_lock = threading.Lock()

PLATFORM_LABEL = {
    "bilibili": "B站",
    "zhihu": "知乎",
    "douyin": "抖音",
    "xiaohongshu": "小红书",
    "wechat_channels": "视频号",
}


def _mark_message_seen(message_id: str, now: float | None = None) -> bool:
    """首次收到消息返回 True；飞书重投同一 message_id 时返回 False。"""
    current = time.monotonic() if now is None else now
    with _seen_lock:
        expired_before = current - _SEEN_TTL_SECONDS
        expired = [key for key, seen_at in _seen_messages.items() if seen_at < expired_before]
        for key in expired:
            _seen_messages.pop(key, None)
        if message_id in _seen_messages:
            return False
        _seen_messages[message_id] = current
        return True


def _format_count(n: int) -> str:
    """格式化数字：超过1万用 x.xw 显示"""
    if n >= 10000:
        return f"{n / 10000:.1f}w"
    return str(n)


def _build_success_reply(result: CollectResult) -> str:
    """构建采集成功的回复文本"""
    m = result.material
    label = PLATFORM_LABEL.get(m.platform, m.platform)
    word_count = len(m.transcript) if m.transcript else 0
    type_label = "图文" if m.content_type == "image_text" else "视频"

    lines = [
        "采集完成!",
        "",
        f"[{type_label}] {m.title}",
        f"作者: {m.author} | 平台: {label}",
        f"点赞 {_format_count(m.likes)} | 收藏 {_format_count(m.favorites)} | 评论 {_format_count(m.comments)}",
        f"正文 {word_count} 字",
    ]
    if result.warning:
        lines.append(f"\n{result.warning}")
    if result.feishu_url:
        lines.append(f"\n飞书文档: {result.feishu_url}")
    return "\n".join(lines)


def _reply_text(client: lark.Client, message_id: str, text: str) -> None:
    """回复纯文本消息"""
    req = (
        ReplyMessageRequest.builder()
        .message_id(message_id)
        .request_body(
            ReplyMessageRequestBody.builder()
            .content(json.dumps({"text": text}))
            .msg_type("text")
            .build()
        )
        .build()
    )
    resp = client.im.v1.message.reply(req)
    if not resp.success():
        logger.error("回复消息失败: code=%d, msg=%s", resp.code, resp.msg)


def _extract_url(content_json: str) -> str | None:
    """从消息 content JSON 中提取第一个 URL"""
    try:
        obj = json.loads(content_json)
        text = obj.get("text", "")
    except (json.JSONDecodeError, AttributeError):
        text = content_json

    match = URL_PATTERN.search(text)
    return match.group(0) if match else None


def _classify_collect_error(error: Exception) -> str:
    """将采集异常归类到失败阶段"""
    text = str(error)
    if (
        "元数据" in text
        or "aweme_id" in text
        or "TikHub" in text
        or "TIKHUB_API_KEY" in text
    ):
        return "元数据抓取失败"
    if "音频提取失败" in text:
        return "音频提取失败"
    if "ASR" in text or "转写" in text:
        return "ASR 转写失败"
    return "采集失败"


def _append_to_fixed_doc(result: CollectResult) -> str | None:
    """追加采集结果到固定飞书文档，返回文档链接。

    目标类型判定：
      (A) 若配置 FEISHU_TARGET_DOC_ID（原始 docx document_id）→ 直连追加；
      (B) 否则读 FEISHU_TARGET_WIKI_TOKEN（知识库 wiki node token）→
          先 resolve_wiki_token 解析出 obj_token 再追加（默认主链路，与现网一致）。
    两个目标都空则跳过。
    """
    # 接收消息的机器人和写文档的应用可以属于不同飞书租户。
    # 未单独配置时保持原行为，由当前机器人自己写入。
    app_id = os.getenv("FEISHU_WRITER_APP_ID", "") or os.getenv(
        "FEISHU_BOT_APP_ID", ""
    )
    app_secret = os.getenv("FEISHU_WRITER_APP_SECRET", "") or os.getenv(
        "FEISHU_BOT_APP_SECRET", ""
    )
    doc_id_cfg = os.getenv("FEISHU_TARGET_DOC_ID", "").strip()
    wiki_token = os.getenv("FEISHU_TARGET_WIKI_TOKEN", "").strip()

    if not app_id or not app_secret:
        logger.warning("未配置机器人应用凭证，跳过写入飞书文档")
        return None
    if not doc_id_cfg and not wiki_token:
        logger.warning("未配置 FEISHU_TARGET_DOC_ID / FEISHU_TARGET_WIKI_TOKEN，跳过写入")
        return None

    writer = FeishuWriter(app_id, app_secret)
    try:
        if doc_id_cfg:
            # (A) 原始 docx document_id：直连追加，不做 wiki 解析
            writer.append_material(doc_id_cfg, result.material)
            doc_url = os.getenv("FEISHU_TARGET_DOC_URL", "").strip()
            return doc_url or None

        # (B) 知识库 wiki node token：解析出 document_id 再追加
        doc_id = writer.resolve_wiki_token(wiki_token)
        writer.append_material(doc_id, result.material)
        # 返回 wiki 页链接：域名前缀从配置读取，不硬编码
        url_prefix = os.getenv("FEISHU_TARGET_WIKI_URL", "").strip().rstrip("/")
        if url_prefix:
            return f"{url_prefix}/wiki/{wiki_token}"
        return None
    finally:
        writer.close()


def _handle_collect(
    client: lark.Client, message_id: str, url: str
) -> None:
    """在子线程中执行采集并回复（避免阻塞 WebSocket）"""
    # 延迟导入避免循环依赖
    from main import collect

    try:
        result = collect(url)

        # 追加到固定飞书文档
        try:
            doc_link = _append_to_fixed_doc(result)
            if doc_link:
                result.feishu_url = doc_link
        except Exception as e:
            logger.exception("追加到固定文档失败")

        reply = _build_success_reply(result)
    except Exception as e:
        logger.exception("采集失败: %s", url)
        stage = _classify_collect_error(e)
        reply = f"{stage}\n\n链接: {url}\n错误: {e}"

    _reply_text(client, message_id, reply)


def make_handler(
    client: lark.Client,
):
    """创建消息事件处理函数"""

    def do_p2_im_message_receive_v1(
        data: P2ImMessageReceiveV1,
    ) -> None:
        msg = data.event.message
        message_id = msg.message_id

        if not _mark_message_seen(message_id):
            logger.info("忽略飞书重复投递: message_id=%s", message_id)
            return

        # 仅处理文本消息
        if msg.message_type != "text":
            _reply_text(client, message_id, "请发送包含视频链接的文本消息")
            return

        url = _extract_url(msg.content)
        if not url:
            _reply_text(client, message_id, "未检测到链接，请直接发送视频链接")
            return

        # 验证是否为支持的平台
        try:
            platform = detect_platform(url)
        except ValueError:
            _reply_text(
                client,
                message_id,
                "不支持的平台链接，目前支持：抖音、小红书、B站、视频号、知乎（回答/文章）",
            )
            return

        label = PLATFORM_LABEL.get(platform, platform)
        # 回复和采集都移出 WebSocket 回调，避免批量消息阻塞长连接心跳。
        _REPLY_EXECUTOR.submit(
            _reply_text,
            client,
            message_id,
            f"收到 {label} 链接，已加入采集队列（最多同时处理 {_MAX_COLLECT_WORKERS} 条）...",
        )
        _COLLECT_EXECUTOR.submit(_handle_collect, client, message_id, url)

    return do_p2_im_message_receive_v1
