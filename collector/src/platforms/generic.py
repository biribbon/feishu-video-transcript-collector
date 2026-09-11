"""yt-dlp 通用平台元数据提取（B站等）"""

import json
import logging
import subprocess

from ..types import VideoMaterial
from ..platform import (
    YT_DLP_BIN,
    _COOKIES_PLATFORMS,
    _clean_text,
    _cookies_browser,
    _cookies_file,
    _safe_int,
)

logger = logging.getLogger(__name__)


def fetch_metadata(url: str, platform: str) -> VideoMaterial:
    """通过 yt-dlp 获取通用平台元数据"""
    cmd = [YT_DLP_BIN, "--dump-json", "--no-download"]
    cookies = _cookies_file(platform)
    if cookies:
        cmd += ["--cookies", cookies]
    elif platform in _COOKIES_PLATFORMS:
        cmd += ["--cookies-from-browser", _cookies_browser()]
    cmd.append(url)

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise RuntimeError(f"yt-dlp 元数据获取失败: {result.stderr[:500]}")

    data = json.loads(result.stdout)
    return VideoMaterial(
        platform=platform,
        title=_clean_text(data.get("title") or data.get("fulltitle") or "未知标题"),
        author=_clean_text(data.get("uploader") or data.get("channel") or "未知作者"),
        url=data.get("webpage_url") or url,
        likes=_safe_int(data.get("like_count")),
        favorites=_safe_int(data.get("favorite_count")),
        comments=_safe_int(data.get("comment_count")),
        views=_safe_int(data.get("view_count")),
        duration=_safe_int(data.get("duration")),
        publish_time=data.get("upload_date") or data.get("timestamp") or "",
    )
