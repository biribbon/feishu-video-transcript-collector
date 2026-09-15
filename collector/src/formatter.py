"""输出格式化：生成 Markdown 和飞书 blocks"""

from datetime import datetime
from zoneinfo import ZoneInfo

from .types import VideoMaterial

PLATFORM_LABEL = {
    "bilibili": "B站",
    "zhihu": "知乎",
    "douyin": "抖音",
    "xiaohongshu": "小红书",
    "wechat_channels": "视频号",
}


def _format_publish_time(value: str) -> str:
    """将各平台的秒/毫秒时间戳或日期字符串统一为北京时间。"""
    raw = str(value or "").strip()
    if not raw:
        return ""

    if raw.isdigit():
        if len(raw) == 8 and raw.startswith(("19", "20")):
            try:
                return datetime.strptime(raw, "%Y%m%d").strftime("%Y-%m-%d")
            except ValueError:
                return raw
        timestamp = int(raw)
        if timestamp > 10_000_000_000:
            timestamp /= 1000
        try:
            return datetime.fromtimestamp(
                timestamp, ZoneInfo("Asia/Shanghai")
            ).strftime("%Y-%m-%d %H:%M:%S")
        except (OverflowError, OSError, ValueError):
            return raw

    return raw.replace("T", " ").removesuffix("Z")


def _stats_line(m: VideoMaterial) -> str:
    stats = (
        f"点赞: {m.likes:,} | 收藏: {m.favorites:,} | "
        f"评论: {m.comments:,} | 播放: {m.views:,}"
    )
    publish_time = _format_publish_time(m.publish_time)
    if publish_time:
        stats += f" | 发布时间: {publish_time}"
    return stats


def to_feishu_blocks(m: VideoMaterial) -> list[dict]:
    """生成飞书文档 block 列表"""
    stats = _stats_line(m)

    blocks = [
        _heading(m.title),
        _metadata_block(m),
        _text(stats),
        *_analysis_blocks(m),
        _heading("文案全文", level=3),
    ]

    # 文案按段落拆分写入
    for para in m.transcript.split("\n"):
        stripped = para.strip()
        if stripped:
            blocks.append(_text(stripped))

    return blocks


def _heading(content: str, level: int = 1) -> dict:
    """生成飞书 heading block"""
    key = f"heading{level}"
    block_type = {1: 3, 2: 4, 3: 5}.get(level, 3)
    return {
        "block_type": block_type,
        key: {
            "elements": [
                {"text_run": {"content": content, "text_element_style": {}}}
            ],
            "style": {},
        },
    }


def _text(content: str) -> dict:
    """生成飞书 text block"""
    return {
        "block_type": 2,
        "text": {
            "elements": [
                {"text_run": {"content": content, "text_element_style": {}}}
            ],
            "style": {},
        },
    }


def _metadata_block(m: VideoMaterial) -> dict:
    """采集时间后附上可点击的原始分享链接，兼容旧素材。"""
    label = PLATFORM_LABEL.get(m.platform, m.platform)
    meta_line = f"作者: {m.author} | 平台: {label} | 采集时间: {m.collect_time}"
    url = (m.source_url or m.url or "").strip()
    if not url:
        return _text(meta_line)
    block = _text(meta_line + " | 视频链接: ")
    block["text"]["elements"].append({
        "text_run": {
            "content": url,
            "text_element_style": {"link": {"url": url}},
        }
    })
    return block


def _divider() -> dict:
    """生成飞书分割线 block"""
    return {"block_type": 22, "divider": {}}


def _analysis_blocks(m: VideoMaterial) -> list[dict]:
    blocks = []
    if m.summary:
        blocks.extend([_heading("内容摘要", level=3), _text(m.summary)])
    if m.emotion_analysis:
        blocks.append(_heading("情绪价值分析", level=3))
        for key in ("浅层情绪", "深层情绪", "创作判断"):
            if m.emotion_analysis.get(key):
                blocks.append(_text(f"{key}：{m.emotion_analysis[key]}"))
    return blocks


def to_feishu_append_blocks(m: VideoMaterial) -> list[dict]:
    """生成追加到固定文档的 block 列表（带分隔线）"""
    stats = _stats_line(m)

    blocks = [
        _divider(),
        _heading(m.title, level=2),
        _metadata_block(m),
        _text(stats),
    ]

    blocks.extend(_analysis_blocks(m))

    blocks.append(_heading("文案全文", level=3))

    # 文案按段落拆分写入
    for para in m.transcript.split("\n"):
        stripped = para.strip()
        if stripped:
            blocks.append(_text(stripped))

    return blocks
