"""小红书元数据与音频提取（TikHub App V2，网页/yt-dlp 兜底）。"""

import json
import logging
import os
import re
import subprocess
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx

from ..types import VideoMaterial
from ..platform import FFMPEG_BIN, _clean_text, _safe_int

logger = logging.getLogger(__name__)

_TIKHUB_BASE = os.getenv("TIKHUB_BASE_URL", "https://api.tikhub.io").rstrip("/")
_TIKHUB_ENDPOINT = "/api/v1/xiaohongshu/app_v2/get_video_note_detail"
_DETAIL_RETRY_DELAYS = (2, 4, 8)
_DETAIL_RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}
_XHS_HEADERS = {
    "user-agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

# 避免 metadata + audio 对同一素材重复计费请求 TikHub。
_note_cache: dict[str, tuple[dict, str]] = {}


def _tikhub_headers() -> dict[str, str]:
    api_key = os.getenv("TIKHUB_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("缺少 TIKHUB_API_KEY 环境变量")
    return {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}


def _request_tikhub(url: str) -> dict:
    """请求 TikHub 小红书详情；临时错误按 2/4/8 秒退避重试。"""
    api_url = f"{_TIKHUB_BASE}{_TIKHUB_ENDPOINT}"
    last_error: Exception | None = None
    for attempt in range(len(_DETAIL_RETRY_DELAYS) + 1):
        try:
            with httpx.Client(timeout=httpx.Timeout(60, connect=20)) as client:
                response = client.get(
                    api_url,
                    params={"share_text": url},
                    headers=_tikhub_headers(),
                )
            if response.status_code not in _DETAIL_RETRYABLE_STATUS:
                response.raise_for_status()
                return response.json()
            last_error = httpx.HTTPStatusError(
                f"TikHub 返回 {response.status_code}",
                request=response.request,
                response=response,
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_error = exc

        if attempt >= len(_DETAIL_RETRY_DELAYS):
            break
        delay = _DETAIL_RETRY_DELAYS[attempt]
        logger.warning(
            "TikHub 小红书详情请求失败，%d 秒后重试（%d/%d）: %s",
            delay,
            attempt + 1,
            len(_DETAIL_RETRY_DELAYS),
            last_error,
        )
        time.sleep(delay)

    assert last_error is not None
    raise last_error


def _extract_tikhub_note(payload: dict) -> dict:
    """从 TikHub 双层 data 包装中选出分享链接对应的源笔记。"""
    outer_data = payload.get("data")
    if not isinstance(outer_data, dict):
        return {}
    if outer_data.get("code") not in (None, 0):
        raise RuntimeError(
            f"TikHub 小红书接口返回异常: "
            f"{outer_data.get('msg') or outer_data.get('message') or outer_data.get('code')}"
        )
    notes = outer_data.get("data")
    if isinstance(notes, dict):
        return notes
    if not isinstance(notes, list):
        return {}
    valid_notes = [item for item in notes if isinstance(item, dict)]
    return next((item for item in valid_notes if item.get("source_note")), valid_notes[0] if valid_notes else {})


def _canonical_url(note: dict, original_url: str) -> str:
    share_info = note.get("share_info") or {}
    mini_program = note.get("qq_mini_program_info") or {}
    return share_info.get("link") or mini_program.get("webpage_url") or original_url


def _fetch_note_tikhub(url: str, *, force_refresh: bool = False) -> tuple[dict, str]:
    if force_refresh:
        _note_cache.pop(url, None)
    if url in _note_cache:
        return _note_cache[url]
    payload = _request_tikhub(url)
    note = _extract_tikhub_note(payload)
    if not note or not note.get("id"):
        raise RuntimeError(f"TikHub 未返回小红书笔记详情: {str(payload)[:500]}")
    result = (note, _canonical_url(note, url))
    _note_cache[url] = result
    return result


def _fetch_note_html(url: str) -> tuple[dict, str]:
    """旧网页解析兜底；不作为主链路。"""
    with httpx.Client(follow_redirects=True, timeout=15) as client:
        response = client.get(url, headers=_XHS_HEADERS)
        response.raise_for_status()
        html = response.text
        final_url = str(response.url).split("?")[0]
    match = re.search(r"__INITIAL_STATE__\s*=\s*({.+?})\s*</script>", html, re.S)
    if not match:
        raise RuntimeError("小红书页面未找到 __INITIAL_STATE__")
    data = json.loads(match.group(1).replace("undefined", "null"))
    note_map = data.get("note", {}).get("noteDetailMap", {})
    if not note_map:
        raise RuntimeError("小红书 __INITIAL_STATE__ 无笔记数据")
    return next(iter(note_map.values())).get("note", {}), final_url


def _fetch_note(url: str, *, force_refresh: bool = False) -> tuple[dict, str]:
    """TikHub 为主，网页解析为兜底。"""
    try:
        return _fetch_note_tikhub(url, force_refresh=force_refresh)
    except Exception as tikhub_error:
        logger.warning("TikHub 小红书详情失败，回退网页解析: %s", tikhub_error)
        try:
            return _fetch_note_html(url)
        except Exception as html_error:
            raise RuntimeError(
                f"小红书 TikHub 与网页解析均失败；TikHub: {tikhub_error}; 网页: {html_error}"
            ) from html_error


def _pick_video_urls(note: dict) -> list[str]:
    """兼容 TikHub snake_case 与旧网页 camelCase，返回全部可用视频地址。"""
    video = note.get("video_info_v2") or note.get("video") or {}
    media = video.get("media") or {}
    stream = media.get("stream") or {}
    seen: set[str] = set()
    result: list[str] = []
    for codec in ("h264", "h265", "h266", "av1"):
        for item in stream.get(codec) or []:
            urls = [item.get("master_url") or item.get("masterUrl")]
            urls.extend(item.get("backup_urls") or item.get("backupUrls") or [])
            for media_url in urls:
                if media_url and media_url not in seen:
                    seen.add(media_url)
                    result.append(media_url)
    if not result:
        raise RuntimeError("小红书笔记中无视频播放地址")
    return result


def _parse_count(value) -> int:
    """兼容整数、千分位和万/亿缩写（缩写只能还原近似值）。"""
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


def _duration_seconds(note: dict) -> int:
    if note.get("video_info_v2"):
        video = note["video_info_v2"]
        value = _safe_int((video.get("capa") or {}).get("duration"))
        if not value:
            value = _safe_int(((video.get("media") or {}).get("video") or {}).get("duration"))
        return value // 1000 if value >= 10000 else value
    value = _safe_int((note.get("video") or {}).get("duration"))
    return value // 1000 if value >= 1000 else value


def fetch_metadata(url: str) -> VideoMaterial | None:
    """优先通过 TikHub 获取小红书完整元数据。"""
    try:
        note, final_url = _fetch_note(url)
    except Exception as exc:
        logger.warning("小红书元数据提取失败: %s", exc)
        return None
    user = note.get("user") or {}
    interact = note.get("interactInfo") or {}
    return VideoMaterial(
        platform="xiaohongshu",
        title=_clean_text(note.get("title") or note.get("desc") or "未知标题"),
        author=_clean_text(user.get("nickname") or user.get("name") or "未知作者"),
        url=final_url,
        likes=_parse_count(note.get("liked_count", interact.get("likedCount"))),
        favorites=_parse_count(note.get("collected_count", interact.get("collectedCount"))),
        comments=_parse_count(note.get("comments_count", interact.get("commentCount"))),
        views=_parse_count(note.get("view_count")),
        duration=_duration_seconds(note),
        publish_time=str(note.get("time") or ""),
    )


def _download_video(play_urls: list[str], video_path: Path) -> None:
    last_error = "无可用地址"
    for play_url in play_urls:
        video_path.unlink(missing_ok=True)
        command = [
            "curl", "-sS", "-L", "-m", "180",
            "--retry", "3", "--retry-delay", "3", "--retry-all-errors",
            "-H", f"User-Agent: {_XHS_HEADERS['user-agent']}",
            "-o", str(video_path), play_url,
        ]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=200)
        except subprocess.TimeoutExpired:
            last_error = "下载超时"
            continue
        if result.returncode == 0 and video_path.exists() and video_path.stat().st_size >= 50000:
            logger.info("小红书视频已下载: %d bytes", video_path.stat().st_size)
            return
        last_error = result.stderr[:200] or f"curl 返回 {result.returncode}"
    video_path.unlink(missing_ok=True)
    raise RuntimeError(f"小红书全部 CDN 地址下载失败: {last_error}")


def extract_audio(url: str, output_dir: Path) -> Path:
    """通过 TikHub 媒体地址下载视频并用 ffmpeg 提取音频。"""
    note, _ = _fetch_note(url)
    video_path = output_dir / "video.mp4"
    audio_path = output_dir / "audio.mp3"
    try:
        _download_video(_pick_video_urls(note), video_path)
    except RuntimeError as first_error:
        logger.warning("首轮小红书 CDN 下载失败，刷新 TikHub 详情后重试: %s", first_error)
        note, _ = _fetch_note_tikhub(url, force_refresh=True)
        _download_video(_pick_video_urls(note), video_path)
    command = [
        FFMPEG_BIN, "-y", "-i", str(video_path), "-vn",
        "-acodec", "libmp3lame", "-ar", "16000", "-ac", "1", "-b:a", "64k",
        str(audio_path),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    video_path.unlink(missing_ok=True)
    if result.returncode != 0 or not audio_path.exists():
        raise RuntimeError(f"小红书音频提取失败: {result.stderr[:300]}")
    logger.info("小红书音频已提取: %d bytes", audio_path.stat().st_size)
    return audio_path
