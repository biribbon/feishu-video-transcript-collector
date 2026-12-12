"""视频素材数据结构"""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class VideoMaterial:
    """视频素材完整信息"""

    platform: str  # "douyin" | "xiaohongshu" | "wechat_channels" | "bilibili" | "zhihu"
    title: str
    author: str
    url: str
    likes: int = 0
    favorites: int = 0
    comments: int = 0
    views: int = 0
    duration: int = 0  # 秒
    publish_time: str = ""
    transcript: str = ""  # ASR 文案
    summary: str = ""  # AI 内容摘要
    collect_time: str = field(
        default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    )
    audio_path: str = ""  # 临时音频文件路径
    content_type: str = "video"  # "video" | "image_text"
    source_url: str = ""  # 用户提交的原始作品分享链接（非 CDN 播放地址）
    emotion_analysis: dict[str, str] = field(default_factory=dict)
    work_id: str = ""  # 平台返回的作品 ID
    transcript_structure: list[int] = field(default_factory=list)  # 原正文中需保留的结构行（从 0 开始）


@dataclass
class CollectResult:
    """采集结果摘要（用于机器人回复等场景）"""

    material: VideoMaterial
    feishu_url: str = ""
    warning: str = ""  # 采集告警信息（如 ASR 内容过短）
