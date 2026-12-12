"""小红书元数据、图文正文与音频提取（TikHub Web V3 优先，App V2 备用）。"""

import logging
import os
import re
import subprocess
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlparse

import httpx

from ..types import VideoMaterial
from ..platform import FFMPEG_BIN, _clean_text, _safe_int

logger = logging.getLogger(__name__)

_TIKHUB_BASE = os.getenv("TIKHUB_BASE_URL", "https://api.tikhub.io").rstrip("/")
_TIKHUB_IMAGE_ENDPOINT = "/api/v1/xiaohongshu/app_v2/get_image_note_detail"
_TIKHUB_VIDEO_ENDPOINT = "/api/v1/xiaohongshu/app_v2/get_video_note_detail"
_TIKHUB_WEB_ENDPOINT = "/api/v1/xiaohongshu/web_v3/fetch_note_detail"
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


class NoteDetailError(RuntimeError):
    """可直接用于机器人回执的笔记详情错误。"""


def _detail_error_reason(error: Exception) -> str:
    if isinstance(error, httpx.HTTPStatusError):
        return f"HTTP {error.response.status_code}"
    if isinstance(error, httpx.TimeoutException):
        return "请求超时"
    if isinstance(error, NoteDetailError):
        return str(error)
    return "连接或解析失败"


def _tikhub_headers() -> dict[str, str]:
    api_key = os.getenv("TIKHUB_API_KEY", "").strip()
    if not api_key:
        raise NoteDetailError("尚未配置 TikHub 凭证")
    return {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}


def _request_tikhub(url: str, *, note_id: str = "", video: bool = False, web: bool = False) -> dict:
    """请求 TikHub 小红书详情；临时错误按 2/4/8 秒退避重试。"""
    endpoint = _TIKHUB_VIDEO_ENDPOINT if video else _TIKHUB_IMAGE_ENDPOINT
    if web:
        endpoint = _TIKHUB_WEB_ENDPOINT
    api_url = f"{_TIKHUB_BASE}{endpoint}"
    params = {"note_id": note_id} if note_id else {"share_text": url}
    if web:
        # 主接口失败后立即切换 App，避免把两路的退避时间叠加。
        with httpx.Client(timeout=httpx.Timeout(12, connect=5)) as client:
            response = client.get(api_url, params=params, headers=_tikhub_headers())
        response.raise_for_status()
        return response.json()
    last_error: Exception | None = None
    for attempt in range(len(_DETAIL_RETRY_DELAYS) + 1):
        try:
            with httpx.Client(timeout=httpx.Timeout(60, connect=20)) as client:
                response = client.get(
                    api_url,
                    params=params,
                    headers=_tikhub_headers(),
                )
            # 分享参数 400 直接换 ID；已确定 ID 后图文详情仅短重试一次。
            retry_id_detail = note_id and response.status_code == 400 and (video or attempt == 0)
            if response.status_code not in _DETAIL_RETRYABLE_STATUS and not retry_id_detail:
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
            _detail_error_reason(last_error),
        )
        time.sleep(delay)

    assert last_error is not None
    raise last_error


def _extract_tikhub_note(payload: dict, note_id: str = "") -> dict:
    """从 TikHub 双层 data 包装中选出分享链接对应的源笔记。"""
    outer_data = payload.get("data")
    if not isinstance(outer_data, dict):
        return {}
    if outer_data.get("code") not in (None, 0):
        raise NoteDetailError("详情接口返回业务错误")
    data = outer_data.get("data")
    groups = data if isinstance(data, list) else [data]
    notes = []
    for group in groups:
        if isinstance(group, dict):
            nested = group.get("note_list")
            notes.extend(nested if isinstance(nested, list) else [group])
    valid_notes = [note for note in notes if isinstance(note, dict) and note.get("id")]
    if note_id:
        return next((note for note in valid_notes if note["id"] == note_id), {})
    source = next((note for note in valid_notes if note.get("source_note")), None)
    if source:
        return source
    if len(valid_notes) == 1 and "source_note" not in valid_notes[0]:
        return valid_notes[0]
    return {}



def _canonical_url(note: dict, original_url: str) -> str:
    share_info = note.get("share_info") or {}
    mini_program = note.get("qq_mini_program_info") or {}
    return share_info.get("link") or mini_program.get("webpage_url") or original_url


def _note_id_from_link(url: str) -> str:
    parsed = urlparse(url)
    if parsed.hostname in {"xhslink.cn", "xhslink.com", "xhs.cn"}:
        with httpx.Client(timeout=10, follow_redirects=False) as client:
            response = client.get(url, headers=_XHS_HEADERS)
        if response.next_request is None:
            return ""
        parsed = urlparse(str(response.next_request.url))
    if parsed.hostname not in {"xiaohongshu.com", "www.xiaohongshu.com"}:
        return ""
    match = re.fullmatch(r"/(?:explore|discovery/item)/([a-f0-9]{24})/?", parsed.path)
    return match[1] if match else ""


def _fetch_web_note(url: str, note_id: str) -> dict:
    """通过授权 TikHub Web V3 详情匹配原笔记，并转换为 App 字段。"""
    payload = _request_tikhub(url, web=True)
    outer_data = payload.get("data")
    if not isinstance(outer_data, dict):
        raise NoteDetailError("TikHub Web V3 详情响应格式异常")
    if outer_data.get("code") not in (None, 0):
        raise NoteDetailError("TikHub Web V3 详情接口返回业务错误")
    data = outer_data.get("data")
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise NoteDetailError("TikHub Web V3 详情响应缺少笔记列表")
    for item in items:
        if not isinstance(item, dict) or item.get("id") != note_id:
            continue
        card = item.get("note_card")
        if not isinstance(card, dict) or card.get("note_id") != note_id:
            continue
        interact = card.get("interact_info") or {}
        logger.info("TikHub Web V3 已返回匹配的笔记详情")
        return {
            **card,
            "id": note_id,
            "video_info_v2": card.get("video"),
            "liked_count": interact.get("liked_count"),
            "collected_count": interact.get("collected_count"),
            "comments_count": interact.get("comment_count"),
        }
    raise NoteDetailError("TikHub Web V3 未返回与分享链接匹配的笔记")


def _fetch_app_note(url: str, note_id: str, *, excluded: tuple[str, ...] = ()) -> dict:
    """保留分享、图文 ID 和视频 ID 三种 App 详情路径。"""
    try:
        note = _extract_tikhub_note(_request_tikhub(url), note_id)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 400:
            raise
        note = {}
    if not note and note_id:
        logger.info("分享链接未返回源笔记，改用笔记 ID 获取详情")
        try:
            note = _extract_tikhub_note(_request_tikhub(url, note_id=note_id), note_id)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 400:
                raise
            note = {}
    if not note or not _has_required_content(note, excluded):
        note_id = note_id or str(note.get("id") or "")
        if not note_id:
            raise NoteDetailError("详情接口未返回与分享链接匹配的笔记")
        logger.info("App 图文详情未返回所需数据，改用同一 ID 获取视频详情")
        note = _extract_tikhub_note(_request_tikhub(url, note_id=note_id, video=True), note_id)
    if not note or not _has_required_content(note, excluded):
        raise NoteDetailError("详情接口未返回与分享链接匹配的完整笔记")
    return note


def _has_required_content(note: dict, excluded: tuple[str, ...]) -> bool:
    if note.get("type") == "normal":
        return not excluded and bool(_clean_text(note.get("desc") or ""))
    return any(play_url not in excluded for play_url in _pick_video_urls(note))


def _fetch_note_tikhub(url: str, *, excluded: tuple[str, ...] = ()) -> tuple[dict, str]:
    if not excluded and url in _note_cache:
        return _note_cache[url]
    if excluded:
        _note_cache.pop(url, None)
    note_id = ""
    try:
        note_id = _note_id_from_link(url)
        if not note_id:
            raise NoteDetailError("分享链接未提供可识别的笔记 ID")
        note = _fetch_web_note(url, note_id)
        if not _has_required_content(note, excluded):
            raise NoteDetailError("Web V3 未返回正文或可用的视频流")
    except (httpx.HTTPError, NoteDetailError, ValueError) as web_error:
        web_reason = _detail_error_reason(web_error)
        logger.info("TikHub 小红书 Web V3 详情不可用，改用 App V2: %s", web_reason)
        try:
            note = _fetch_app_note(url, note_id, excluded=excluded)
        except (httpx.HTTPError, NoteDetailError, ValueError) as app_error:
            raise NoteDetailError(
                f"小红书详情获取失败（Web V3：{web_reason}；App V2：{_detail_error_reason(app_error)}）"
            ) from None
    result = (note, _canonical_url(note, url))
    _note_cache[url] = result
    return result


def _pick_video_urls(note: dict) -> list[str]:
    """按优先级收集分码率流和视频详情接口的直接播放地址。"""
    candidates = []
    for field in ("video_info_v2", "video"):
        video = note.get(field) or {}
        for media in (video.get("media"), video.get("media_str_json")):
            if not isinstance(media, dict):
                continue
            stream = media.get("stream") or {}
            for codec in ("h264", "h265", "h266", "av1"):
                for item in stream.get(codec) or []:
                    candidates.append(item.get("master_url") or item.get("masterUrl"))
                    candidates.extend(item.get("backup_urls") or item.get("backupUrls") or [])
        candidates.extend((video.get("url"), video.get("master_url"), video.get("video_url")))
        candidates.extend(video.get("backup_urls") or [])
        for item in video.get("url_info_list") or video.get("urlInfoList") or []:
            if isinstance(item, dict):
                candidates.append(item.get("url"))
    return list(dict.fromkeys(url for url in candidates
                              if isinstance(url, str) and url.startswith(("https://", "http://"))))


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


def fetch_metadata(url: str) -> VideoMaterial:
    """优先通过 TikHub 获取小红书完整元数据。"""
    note, final_url = _fetch_note_tikhub(url)
    user = note.get("user") or {}
    interact = note.get("interactInfo") or {}
    is_image_text = note.get("type") == "normal"
    return VideoMaterial(
        platform="xiaohongshu",
        title=_clean_text(note.get("title") or note.get("desc") or "未知标题"),
        author=_clean_text(user.get("nickname") or user.get("name") or "未知作者"),
        url=final_url,
        work_id=str(note.get("id") or note.get("noteId") or ""),
        likes=_parse_count(note.get("liked_count", interact.get("likedCount"))),
        favorites=_parse_count(note.get("collected_count", interact.get("collectedCount"))),
        comments=_parse_count(note.get("comments_count", interact.get("commentCount"))),
        views=_parse_count(note.get("view_count")),
        duration=_duration_seconds(note),
        publish_time=str(note.get("time") or ""),
        content_type="image_text" if is_image_text else "video",
        transcript=(note.get("desc") or "").strip("\r\n") if is_image_text else "",
    )


def _download_video(play_urls: list[str], video_path: Path) -> None:
    if not play_urls:
        raise RuntimeError("小红书笔记中无视频播放地址")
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
        last_error = f"curl 返回 {result.returncode}" if result.returncode else "响应不是有效视频"
    video_path.unlink(missing_ok=True)
    raise RuntimeError(f"小红书全部 CDN 地址下载失败: {last_error}")


def extract_audio(url: str, output_dir: Path) -> Path:
    """通过 TikHub 媒体地址下载视频并用 ffmpeg 提取音频。"""
    note, _ = _fetch_note_tikhub(url)
    video_path = output_dir / "video.mp4"
    audio_path = output_dir / "audio.mp3"
    play_urls = _pick_video_urls(note)
    if not play_urls:
        raise NoteDetailError("小红书笔记中无视频播放地址")
    try:
        _download_video(play_urls, video_path)
    except RuntimeError as first_error:
        logger.warning("首轮小红书 CDN 下载失败，刷新 TikHub 视频详情后重试: %s", first_error)
        note, _ = _fetch_note_tikhub(url, excluded=tuple(play_urls))
        refreshed_urls = [play_url for play_url in _pick_video_urls(note) if play_url not in play_urls]
        _download_video(refreshed_urls, video_path)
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
