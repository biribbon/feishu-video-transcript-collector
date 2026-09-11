"""平台识别 + 元数据/音频提取 — 路由层"""

import json
import logging
import os
import re
import shutil
import subprocess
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
    ("bilibili", re.compile(r"(b23\.tv|bilibili\.com)")),
    ("wechat_channels", re.compile(r"weixin\.qq\.com/sph/")),
]

# ── 全局配置 ────────────────────────────────────────────

_COOKIES_PLATFORMS = {"douyin"}
YT_DLP_BIN = os.getenv("YT_DLP_BIN") or shutil.which("yt-dlp") or "yt-dlp"
FFMPEG_BIN = os.getenv("FFMPEG_BIN") or shutil.which("ffmpeg") or "ffmpeg"


# ── 公共工具函数 ────────────────────────────────────────


def _cookies_browser() -> str:
    return os.getenv("YT_DLP_COOKIES_BROWSER", "chrome")


def _cookies_file(platform: str) -> str:
    if platform == "douyin":
        return os.getenv("DOUYIN_COOKIES_FILE", "")
    return ""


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

    if platform == "douyin":
        from .platforms.douyin import fetch_metadata as _douyin
        return _douyin(url)

    if platform == "xiaohongshu":
        from .platforms.xhs import fetch_metadata as _xhs
        result = _xhs(url)
        if result:
            return result
        logger.warning("小红书自研提取失败，回退 yt-dlp")

    if platform == "wechat_channels":
        from .platforms.wechat_channels import fetch_metadata as _wechat
        return _wechat(url)

    from .platforms.generic import fetch_metadata as _generic
    return _generic(url, platform)


# ── 音频提取路由 ────────────────────────────────────────


def extract_audio(url: str, output_dir: Path | None = None) -> Path:
    """下载视频音频为 mp3"""
    if output_dir is None:
        output_dir = Path(tempfile.mkdtemp())

    platform = detect_platform(url)
    logger.info("正在提取音频...")

    if platform == "douyin":
        from .platforms.douyin import extract_audio as _douyin_audio
        return _douyin_audio(url, output_dir)

    if platform == "xiaohongshu":
        from .platforms.xhs import extract_audio as _xhs_audio
        try:
            return _xhs_audio(url, output_dir)
        except Exception as exc:
            logger.warning("小红书 TikHub/网页音频提取失败，回退 yt-dlp: %s", exc)
            return _extract_audio_ytdlp(url, platform, output_dir)

    if platform == "wechat_channels":
        from .platforms.wechat_channels import extract_audio as _wechat_audio
        return _wechat_audio(url, output_dir)

    return _extract_audio_ytdlp(url, platform, output_dir)


def _extract_audio_ytdlp(url: str, platform: str, output_dir: Path) -> Path:
    """通过 yt-dlp 提取音频（小红书/B站等通用平台）"""
    output_path = output_dir / "audio.mp3"
    cmd_base = [YT_DLP_BIN, "-x", "--audio-format", "mp3", "-o", str(output_path)]
    cookies = _cookies_file(platform)
    if cookies:
        cmd_base += ["--cookies", cookies]
    elif platform in _COOKIES_PLATFORMS:
        cmd_base += ["--cookies-from-browser", _cookies_browser()]
    cmd_base.append(url)

    # 优先纯音频流，失败回退最差视频流
    for fmt in ("worstaudio", "worst"):
        cmd = cmd_base[:-1] + ["-f", fmt, cmd_base[-1]]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode == 0:
            break
    if result.returncode != 0:
        raise RuntimeError(f"音频提取失败: {result.stderr[:500]}")

    actual = _find_audio_file(output_dir)
    logger.info("音频已保存: %s", actual)
    return actual


def _find_audio_file(directory: Path) -> Path:
    """在目录中找到音频文件"""
    for ext in ("*.mp3", "*.m4a", "*.wav", "*.opus", "*.webm"):
        files = list(directory.glob(ext))
        if files:
            return files[0]
    raise FileNotFoundError(f"未找到音频文件: {directory}")
