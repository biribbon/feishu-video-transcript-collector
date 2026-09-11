"""小红书元数据 + 音频提取（自研 HTML 解析 + curl 下载）"""

import json
import logging
import re
import subprocess
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx

from ..types import VideoMaterial
from ..platform import FFMPEG_BIN, _clean_text, _safe_int

logger = logging.getLogger(__name__)

_XHS_HEADERS = {
    "user-agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# 缓存 HTML 解析结果，避免 metadata + audio 重复请求
_note_cache: dict[str, dict] = {}


def _fetch_note(url: str) -> tuple[dict, str]:
    """获取小红书笔记数据（带缓存），返回 (note_dict, final_url)"""
    if url in _note_cache:
        return _note_cache[url]

    with httpx.Client(follow_redirects=True, timeout=15) as client:
        resp = client.get(url, headers=_XHS_HEADERS)
        resp.raise_for_status()
        html = resp.text
        final_url = str(resp.url).split("?")[0]

    match = re.search(r"__INITIAL_STATE__\s*=\s*({.+?})\s*</script>", html, re.S)
    if not match:
        raise RuntimeError("小红书页面未找到 __INITIAL_STATE__")

    raw = match.group(1).replace("undefined", "null")
    data = json.loads(raw)
    note_map = data.get("note", {}).get("noteDetailMap", {})
    if not note_map:
        raise RuntimeError("小红书 __INITIAL_STATE__ 无笔记数据")

    note = next(iter(note_map.values())).get("note", {})
    result = (note, final_url)
    _note_cache[url] = result
    return result


def _pick_video_url(note: dict) -> str:
    """从笔记数据中提取视频播放地址"""
    video = note.get("video", {})
    media = video.get("media", {})
    stream = media.get("stream", {})

    # 优先 h264（兼容性最好），其次 h265、av1
    for codec in ("h264", "h265", "av1"):
        streams = stream.get(codec, [])
        if streams:
            url = streams[0].get("masterUrl", "")
            if url:
                logger.info("选用 %s 视频流", codec)
                return url

    raise RuntimeError("小红书笔记中无视频播放地址")


# ── 对外接口：元数据 ──────────────────────────────────────


def _parse_count(value) -> int:
    """兼容网页中的整数、千分位和万/亿缩写（缩写只能还原近似值）。"""
    if value is None or isinstance(value, bool):
        return 0
    raw = str(value).strip().replace(",", "").replace("，", "")
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([万亿wWkK]?)\+?", raw)
    if not match:
        return 0
    multiplier = {"万": 10000, "亿": 100000000, "w": 10000, "k": 1000}
    try:
        return int(Decimal(match[1]) * multiplier.get(match[2].lower(), 1))
    except (InvalidOperation, ValueError, OverflowError):
        return 0


def fetch_metadata(url: str) -> VideoMaterial | None:
    """从小红书网页提取完整元数据，失败返回 None"""
    try:
        note, final_url = _fetch_note(url)
    except Exception as exc:
        logger.warning("小红书元数据提取失败: %s", exc)
        return None

    user = note.get("user", {})
    interact = note.get("interactInfo", {})
    video_info = note.get("video", {})

    duration_ms = _safe_int(video_info.get("duration"))
    duration = duration_ms // 1000 if duration_ms >= 1000 else duration_ms

    return VideoMaterial(
        platform="xiaohongshu",
        title=_clean_text(note.get("title") or note.get("desc") or "未知标题"),
        author=_clean_text(user.get("nickname") or "未知作者"),
        url=final_url,
        likes=_parse_count(interact.get("likedCount")),
        favorites=_parse_count(interact.get("collectedCount")),
        comments=_parse_count(interact.get("commentCount")),
        views=0,
        duration=duration,
        publish_time=str(note.get("time") or ""),
    )


# ── 对外接口：音频提取 ────────────────────────────────────


def extract_audio(url: str, output_dir: Path) -> Path:
    """用 curl 下载小红书视频 + ffmpeg 本地提取音频"""
    note, _ = _fetch_note(url)
    play_url = _pick_video_url(note)
    logger.info("小红书视频地址: %s", play_url[:120])

    video_path = output_dir / "video.mp4"
    audio_path = output_dir / "audio.mp3"

    curl_cmd = [
        "curl", "-s", "-L", "-C", "-",
        "-m", "180",
        "--retry", "3", "--retry-delay", "3",
        "-H", f"User-Agent: {_XHS_HEADERS['user-agent']}",
        "-o", str(video_path),
        play_url,
    ]
    result = subprocess.run(curl_cmd, capture_output=True, text=True, timeout=200)
    if result.returncode != 0 or not video_path.exists():
        raise RuntimeError(f"小红书视频下载失败: curl 返回 {result.returncode}")

    file_size = video_path.stat().st_size
    if file_size < 50000:
        video_path.unlink(missing_ok=True)
        raise RuntimeError(f"小红书视频下载不完整: 仅 {file_size} 字节")
    logger.info("小红书视频已下载: %d bytes", file_size)

    ff_cmd = [
        FFMPEG_BIN, "-y",
        "-i", str(video_path),
        "-vn", "-acodec", "libmp3lame",
        "-ar", "16000", "-ac", "1", "-b:a", "64k",
        str(audio_path),
    ]
    result = subprocess.run(ff_cmd, capture_output=True, text=True, timeout=60)
    video_path.unlink(missing_ok=True)

    if result.returncode != 0 or not audio_path.exists():
        raise RuntimeError(f"小红书音频提取失败: {result.stderr[:300]}")

    logger.info("小红书音频已提取: %d bytes", audio_path.stat().st_size)
    return audio_path
