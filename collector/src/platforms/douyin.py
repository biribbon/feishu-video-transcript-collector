"""抖音元数据 + 音频提取（TikHub API + curl 下载）"""

import logging
import os
import re
import subprocess
import time
from pathlib import Path

import httpx

from ..types import VideoMaterial
from ..platform import FFMPEG_BIN, _clean_text, _safe_int

logger = logging.getLogger(__name__)

_TIKHUB_BASE = os.getenv("TIKHUB_BASE_URL", "https://api.tikhub.io")
_USER_AGENT = "okhttp/3.10.0.1"
_DETAIL_RETRY_DELAYS = (2, 4, 8)
_DETAIL_RETRYABLE_STATUS = {400, 408, 429, 500, 502, 503, 504}

# 缓存：避免 fetch_metadata + extract_audio 重复调 TikHub
_detail_cache: dict[str, dict] = {}


# ── TikHub 认证 ───────────────────────────────────────────


def _tikhub_headers() -> dict[str, str]:
    api_key = os.getenv("TIKHUB_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("缺少 TIKHUB_API_KEY 环境变量")
    return {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}


# ── ID 解析 ───────────────────────────────────────────────


def _resolve_aweme_id(url: str) -> str:
    """从分享链接解析 aweme_id"""
    for pattern in (r"/video/(\d+)", r"/note/(\d+)", r"/share/video/(\d+)"):
        match = re.search(pattern, url)
        if match:
            return match.group(1)

    with httpx.Client(follow_redirects=True, timeout=15) as client:
        resp = client.get(url, headers={"user-agent": _USER_AGENT})
        final_url = str(resp.url)

    for pattern in (r"/video/(\d+)", r"/note/(\d+)"):
        match = re.search(pattern, final_url)
        if match:
            return match.group(1)

    raise RuntimeError(f"无法从 URL 解析 aweme_id: {final_url[:200]}")


# ── TikHub API ────────────────────────────────────────────


def _request_detail_endpoint(aweme_id: str, endpoint: str) -> dict:
    """请求单个 TikHub 详情端点，对临时 HTTP/网络错误退避重试。"""
    api_url = f"{_TIKHUB_BASE}{endpoint}"
    last_error: Exception | None = None
    for attempt in range(len(_DETAIL_RETRY_DELAYS) + 1):
        try:
            with httpx.Client(timeout=httpx.Timeout(60, connect=20)) as client:
                resp = client.get(
                    api_url,
                    params={"aweme_id": aweme_id},
                    headers=_tikhub_headers(),
                )
            if resp.status_code not in _DETAIL_RETRYABLE_STATUS:
                resp.raise_for_status()
                return resp.json()
            last_error = httpx.HTTPStatusError(
                f"TikHub 返回 {resp.status_code}",
                request=resp.request,
                response=resp,
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_error = exc

        if attempt >= len(_DETAIL_RETRY_DELAYS):
            break
        delay = _DETAIL_RETRY_DELAYS[attempt]
        logger.warning(
            "TikHub 抖音详情请求失败，%d 秒后重试（%d/%d，端点=%s）: %s",
            delay,
            attempt + 1,
            len(_DETAIL_RETRY_DELAYS),
            endpoint,
            last_error,
        )
        time.sleep(delay)
    assert last_error is not None
    raise last_error


def _extract_aweme_detail(payload: dict) -> dict:
    data = payload.get("data") or {}
    if not isinstance(data, dict):
        return {}
    detail = data.get("aweme_detail") or {}
    return detail if isinstance(detail, dict) else {}


def _fetch_detail(aweme_id: str, *, force_refresh: bool = False) -> dict:
    """通过 TikHub 获取视频详情（Web 失败自动回退 App V3，带缓存）。"""
    if force_refresh:
        _detail_cache.pop(aweme_id, None)
    if aweme_id in _detail_cache:
        return _detail_cache[aweme_id]

    web_endpoint = "/api/v1/douyin/web/fetch_one_video"
    app_endpoint = "/api/v1/douyin/app/v3/fetch_one_video"
    payload: dict = {}
    detail: dict = {}
    try:
        payload = _request_detail_endpoint(aweme_id, web_endpoint)
        detail = _extract_aweme_detail(payload)
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("TikHub Web 详情不可用，回退 App V3: %s", exc)

    if not detail:
        logger.warning("TikHub Web 未返回有效详情，回退 App V3")
        payload = _request_detail_endpoint(aweme_id, app_endpoint)
        detail = _extract_aweme_detail(payload)

    if not detail or not detail.get("aweme_id"):
        raise RuntimeError(f"TikHub 未返回视频详情: {str(payload)[:500]}")

    _detail_cache[aweme_id] = detail
    return detail


def _pick_play_urls(detail: dict) -> list[str]:
    """从详情中按优先级收集全部播放地址，去重保序返回列表。

    优先级：douyin.com/aweme > amemv.com > v3-dy-o > 兜底首个
    调用方依次尝试，全部失败才报错。
    """
    video = detail.get("video") or {}
    seen: set[str] = set()
    result: list[str] = []

    def _add(u: str) -> None:
        if u and u not in seen:
            seen.add(u)
            result.append(u)

    # 按优先级分三轮扫描三个字段
    for field in ("play_addr", "play_addr_h264", "download_addr"):
        urls = video.get(field, {}).get("url_list") or []
        for u in urls:
            if "douyin.com/aweme" in u:
                _add(u)
    for field in ("play_addr", "play_addr_h264", "download_addr"):
        urls = video.get(field, {}).get("url_list") or []
        for u in urls:
            if "amemv.com" in u:
                _add(u)
    for field in ("play_addr", "play_addr_h264", "download_addr"):
        urls = video.get(field, {}).get("url_list") or []
        for u in urls:
            if "v3-dy-o" in u:
                _add(u)

    # 兜底：收录所有剩余 URL
    for field in ("play_addr", "play_addr_h264", "download_addr"):
        urls = video.get(field, {}).get("url_list") or []
        for u in urls:
            _add(u)

    if not result:
        raise RuntimeError("TikHub 返回中无视频播放地址")
    return result


# ── 对外接口：元数据 ──────────────────────────────────────


def fetch_metadata(url: str) -> VideoMaterial:
    """获取抖音视频元数据"""
    aweme_id = _resolve_aweme_id(url)
    logger.info("解析到 aweme_id: %s", aweme_id)

    detail = _fetch_detail(aweme_id)

    stats = detail.get("statistics") or {}
    author_info = detail.get("author") or {}
    music = detail.get("music") or {}
    duration = _safe_int(detail.get("duration"))
    if duration >= 1000:
        duration //= 1000

    desc = _clean_text(detail.get("desc") or "")
    title = desc or _clean_text(
        music.get("title") or detail.get("preview_title") or "未知标题"
    )

    aweme_type = _safe_int(detail.get("aweme_type"))
    is_image_text = aweme_type in (68, 150)
    if is_image_text:
        # 图文 desc 是正文，preview_title 也可能是完整正文；不能作为标题兜底。
        # 只使用原帖独立标题，不生成或截取正文来冒充作者标题。
        item_title = detail.get("item_title")
        title = (
            _clean_text(item_title) if isinstance(item_title, str) else ""
        ) or "抖音图文（未提供独立标题）"
    logger.info("aweme_type=%d, is_image_text=%s", aweme_type, is_image_text)

    url_type = "note" if is_image_text else "video"
    video_url = (
        detail.get("share_url")
        or f"https://www.douyin.com/{url_type}/{aweme_id}"
    )

    material = VideoMaterial(
        platform="douyin",
        title=title,
        author=_clean_text(author_info.get("nickname") or "未知作者"),
        url=video_url,
        likes=_safe_int(stats.get("digg_count")),
        favorites=_safe_int(stats.get("collect_count")),
        comments=_safe_int(stats.get("comment_count")),
        views=_safe_int(stats.get("play_count")),
        duration=duration,
        publish_time=str(detail.get("create_time") or ""),
    )

    if is_image_text:
        material.content_type = "image_text"
        material.transcript = (detail.get("desc") or "").strip("\r\n")

    return material


# ── 对外接口：音频提取 ────────────────────────────────────


def extract_audio(url: str, output_dir: Path) -> Path:
    """用 curl 下载视频 + ffmpeg 本地提取音频（避免 ffmpeg HTTP 超时）

    对每个候选 URL 依次尝试下载；某条 URL 超时或失败时自动 fallback 到下一条。
    """
    aweme_id = _resolve_aweme_id(url)
    detail = _fetch_detail(aweme_id)
    play_urls = _pick_play_urls(detail)
    logger.info("共 %d 条候选 URL", len(play_urls))

    video_path = output_dir / "video.mp4"
    audio_path = output_dir / "audio.mp3"

    def _try_download(play_url: str, dest: Path) -> bool:
        """尝试用 curl 下载单条 URL；成功返回 True，失败/超时返回 False。"""
        curl_cmd = [
            "curl", "-sS", "-f", "-L",
            "-m", "180",
            "--retry", "3", "--retry-delay", "3",
            "-H", f"User-Agent: {_USER_AGENT}",
            "-H", "Referer: https://www.douyin.com/",
            "-o", str(dest),
            play_url,
        ]
        try:
            result = subprocess.run(
                curl_cmd, capture_output=True, text=True, timeout=200
            )
        except subprocess.TimeoutExpired:
            logger.warning("CDN 下载超时")
            dest.unlink(missing_ok=True)
            return False

        if result.returncode != 0 or not dest.exists():
            logger.warning(
                "CDN 下载错误: curl=%d, %s",
                result.returncode,
                result.stderr.strip()[:200] or "无响应详情",
            )
            dest.unlink(missing_ok=True)
            return False

        file_size = dest.stat().st_size
        if file_size < 50000:
            logger.warning("CDN 返回内容过小: %d bytes", file_size)
            dest.unlink(missing_ok=True)
            return False

        return True

    def _try_candidates(candidates: list[str]) -> bool:
        for idx, play_url in enumerate(candidates, start=1):
            logger.info("URL #%d 下载中: %s", idx, play_url[:120])
            if _try_download(play_url, video_path):
                logger.info(
                    "URL #%d 下载成功: %d bytes", idx, video_path.stat().st_size
                )
                return True
            logger.warning(
                "URL #%d 下载失败，尝试下一条: %s", idx, play_url[:120]
            )
        return False

    downloaded = _try_candidates(play_urls)
    if not downloaded:
        # TikHub 返回的是带签名、会过期的 CDN 地址。任务排队较久或同一
        # 视频再次处理时，内存缓存中的元数据仍有效，但其中的播放地址
        # 可能已经失效。全部候选失败后强制刷新一次，再用新地址重试。
        logger.warning("首轮 CDN 地址全部失败，刷新 TikHub 视频详情后重试")
        detail = _fetch_detail(aweme_id, force_refresh=True)
        refreshed_urls = _pick_play_urls(detail)
        logger.info("刷新后获得 %d 条候选 URL", len(refreshed_urls))
        downloaded = _try_candidates(refreshed_urls)

    if not downloaded:
        raise RuntimeError(
            f"刷新 TikHub 地址后仍下载失败（首轮 {len(play_urls)} 条）"
        )

    logger.info("视频已下载: %d bytes", video_path.stat().st_size)

    # ffmpeg 本地提取音频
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
        raise RuntimeError(f"音频提取失败: {result.stderr[:300]}")

    logger.info("音频已提取: %d bytes", audio_path.stat().st_size)
    return audio_path
