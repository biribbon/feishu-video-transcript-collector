"""平台识别 + 元数据/音频提取 — 路由层"""

import json
import logging
import os
import re
import shutil
import tempfile
from pathlib import Path

from .types import VideoMaterial

logger = logging.getLogger(__name__)

# ── 平台正则映射 ────────────────────────────────────────

PLATFORM_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("douyin", re.compile(r"(v\.douyin\.com|douyin\.com)")),
    (
        "xiaohongshu",
        re.compile(r"(xhslink\.(?:com|cn)|xiaohongshu\.com|xhs\.cn)"),
    ),
    ("wechat_channels", re.compile(r"weixin\.qq\.com/sph/")),
    ("bilibili", re.compile(r"https?://(?:www\.|m\.)?(?:bilibili\.com|b23\.tv)(?:/|$)")),
    ("zhihu", re.compile(r"https?://(?:www\.|zhuanlan\.)?zhihu\.com(?:/|$)")),
]

# ── 全局配置 ────────────────────────────────────────────

FFMPEG_BIN = os.getenv("FFMPEG_BIN") or shutil.which("ffmpeg") or "ffmpeg"


# ── 公共工具函数 ────────────────────────────────────────


def _clean_text(value: str) -> str:
    """清理文本中的转义内容"""
    try:
        return json.loads(f'"{value}"') if "\\" in value else value.strip()
    except json.JSONDecodeError:
        return value.strip()


def _safe_int(value: str | int | None) -> int:
    """安全转换整数"""
    if value in (None, ""):
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _match_first(text: str, patterns: list[str]) -> str:
    """按顺序匹配第一个命中的分组"""
    for pattern in patterns:
        match = re.search(pattern, text, re.S)
        if match:
            return match.group(1)
    return ""


# ── 平台识别 ────────────────────────────────────────────


def detect_platform(url: str) -> str:
    """识别 URL 对应的平台"""
    for name, pattern in PLATFORM_PATTERNS:
        if pattern.search(url):
            return name
    raise ValueError(f"不支持的平台链接: {url}")


# ── 元数据路由 ──────────────────────────────────────────


def fetch_metadata(url: str) -> VideoMaterial:
    """获取视频元数据，按平台分发"""
    platform = detect_platform(url)
    logger.info("检测到平台: %s", platform)

    if platform == "bilibili":
        from .platforms.bilibili import fetch_metadata as _bilibili
        return _bilibili(url)
    if platform == "zhihu":
        from .platforms.zhihu import fetch_metadata as _zhihu
        return _zhihu(url)

    if platform == "douyin":
        from .platforms.douyin import fetch_metadata as _douyin
        return _douyin(url)

    if platform == "xiaohongshu":
        from .platforms.xhs import fetch_metadata as _xhs
        result = _xhs(url)
        if result:
            return result
        raise RuntimeError("小红书元数据提取失败")

    if platform == "wechat_channels":
        from .platforms.wechat_channels import fetch_metadata as _wechat
        return _wechat(url)

    raise ValueError(f"不支持的平台: {platform}")


# ── 音频提取路由 ────────────────────────────────────────


def extract_audio(url: str, output_dir: Path | None = None) -> Path:
    """下载视频音频为 mp3"""
    if output_dir is None:
        output_dir = Path(tempfile.mkdtemp())

    platform = detect_platform(url)
    logger.info("正在提取音频...")

    if platform == "bilibili":
        from .platforms.bilibili import extract_audio as _bilibili_audio
        return _bilibili_audio(url, output_dir)

    if platform == "douyin":
        from .platforms.douyin import extract_audio as _douyin_audio
        return _douyin_audio(url, output_dir)

    if platform == "xiaohongshu":
        from .platforms.xhs import extract_audio as _xhs_audio
        return _xhs_audio(url, output_dir)

    if platform == "wechat_channels":
        from .platforms.wechat_channels import extract_audio as _wechat_audio
        return _wechat_audio(url, output_dir)

    raise ValueError(f"不支持的平台: {platform}")
