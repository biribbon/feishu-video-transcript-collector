"""微信视频号元数据与音频提取（TikHub API）。"""

import logging
import os
import subprocess
import time
from pathlib import Path

import httpx

from ..platform import FFMPEG_BIN, _safe_int
from ..types import VideoMaterial
from ..wcc import WechatVideoDecryptor

logger = logging.getLogger(__name__)

_TIKHUB_BASE = os.getenv("TIKHUB_BASE_URL", "https://api.tikhub.io").rstrip("/")
_detail_cache: dict[str, dict] = {}
_RETRYABLE_STATUS_CODES = {502, 503, 504}
_RETRY_DELAYS = (2, 4, 8)


def _headers() -> dict[str, str]:
    key = os.getenv("TIKHUB_API_KEY", "").strip()
    if not key:
        raise RuntimeError("缺少 TIKHUB_API_KEY 环境变量")
    return {"Authorization": f"Bearer {key}", "Accept": "application/json"}


def _text_value(value: object, *preferred_keys: str) -> str:
    """兼容 TikHub 字符串、对象及列表形式的文本字段。"""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        for item in value:
            text = _text_value(item, *preferred_keys)
            if text:
                return text
        return ""
    if isinstance(value, dict):
        keys = preferred_keys or ("text", "title", "content", "desc")
        for key in keys:
            text = _text_value(value.get(key), *preferred_keys)
            if text:
                return text
    return ""


def _fetch_detail(url: str, *, force_refresh: bool = False) -> dict:
    if force_refresh:
        _detail_cache.pop(url, None)
    if url in _detail_cache:
        return _detail_cache[url]
    with httpx.Client(timeout=60, follow_redirects=True) as client:
        for attempt in range(len(_RETRY_DELAYS) + 1):
            try:
                response = client.post(
                    f"{_TIKHUB_BASE}/api/v1/wechat_channels/v2/fetch_video_detail",
                    json={"share_url": url, "raw": False},
                    headers=_headers(),
                )
                if response.status_code not in _RETRYABLE_STATUS_CODES:
                    response.raise_for_status()
                    payload = response.json()
                    break
                error: Exception = httpx.HTTPStatusError(
                    f"TikHub 返回 {response.status_code}",
                    request=response.request,
                    response=response,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                error = exc

            if attempt >= len(_RETRY_DELAYS):
                raise error
            delay = _RETRY_DELAYS[attempt]
            logger.warning(
                "TikHub 视频号解析失败，将在 %d 秒后重试（%d/%d）: %s",
                delay,
                attempt + 1,
                len(_RETRY_DELAYS),
                error,
            )
            time.sleep(delay)
    if payload.get("code") not in (None, 0, 200):
        raise RuntimeError(
            f"TikHub 视频号解析失败: "
            f"{payload.get('message') or payload.get('detail')}"
        )
    data = payload.get("data") or {}
    media = data.get("media") or {}
    if not media:
        raise RuntimeError(f"TikHub 未返回视频号媒体信息: {str(payload)[:500]}")
    _detail_cache[url] = data
    return data


def fetch_metadata(url: str) -> VideoMaterial:
    data = _fetch_detail(url)
    duration = _safe_int(data.get("duration") or data.get("duration_ms"))
    if duration > 10_000:
        duration //= 1000
    return VideoMaterial(
        platform="wechat_channels",
        title=_text_value(
            data.get("title"), "shortTitle", "title", "text", "content", "desc"
        )
        or "视频号作品",
        author=_text_value(
            data.get("nickname"), "nickname", "name", "text"
        )
        or "未知作者",
        url=url,
        likes=_safe_int(data.get("like_count")),
        favorites=_safe_int(data.get("favorite_count")),
        comments=_safe_int(data.get("comment_count")),
        views=_safe_int(data.get("view_count")),
        duration=duration,
        publish_time=str(data.get("create_time") or ""),
    )


def extract_audio(url: str, output_dir: Path) -> Path:
    data = _fetch_detail(url)
    media = data.get("media") or {}
    media_url = media.get("full_url") or (
        f"{media.get('url') or ''}{media.get('url_token') or ''}"
    )
    decode_key = media.get("decode_key")
    if not media_url or decode_key in (None, ""):
        raise RuntimeError("TikHub 未返回视频号媒体地址或 decode_key")

    output_dir.mkdir(parents=True, exist_ok=True)
    encrypted_path = output_dir / "wechat.encrypted"
    video_path = output_dir / "wechat.mp4"
    audio_path = output_dir / "audio.mp3"

    def _download_with_resume(download_url: str) -> None:
        """下载加密媒体；连接中断时保留已下载内容并用 Range 续传。"""
        delays = (2, 4, 8)
        last_error: Exception | None = None
        with httpx.Client(
            follow_redirects=True, timeout=httpx.Timeout(180, connect=20)
        ) as client:
            for attempt in range(len(delays) + 1):
                existing = encrypted_path.stat().st_size if encrypted_path.exists() else 0
                headers = {"Range": f"bytes={existing}-"} if existing else {}
                try:
                    with client.stream("GET", download_url, headers=headers) as response:
                        response.raise_for_status()
                        append = existing > 0 and response.status_code == 206
                        mode = "ab" if append else "wb"
                        if existing and not append:
                            logger.warning("视频号 CDN 不支持续传，将从头重新下载")
                        with encrypted_path.open(mode) as target:
                            for chunk in response.iter_bytes(chunk_size=64 * 1024):
                                target.write(chunk)
                    logger.info(
                        "视频号媒体下载完成: %d bytes", encrypted_path.stat().st_size
                    )
                    return
                except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
                    last_error = exc
                    if attempt >= len(delays):
                        break
                    logger.warning(
                        "视频号下载中断，保留 %d bytes，%d 秒后续传（%d/%d）: %s",
                        encrypted_path.stat().st_size if encrypted_path.exists() else 0,
                        delays[attempt],
                        attempt + 1,
                        len(delays),
                        exc,
                    )
                    time.sleep(delays[attempt])
        raise RuntimeError(f"视频号媒体下载重试后仍失败: {last_error}")

    try:
        _download_with_resume(media_url)
    except RuntimeError:
        # 签名 URL 可能在排队期间过期；刷新 TikHub 详情后再完整尝试一次。
        logger.warning("视频号媒体地址下载失败，刷新 TikHub 地址后重试")
        encrypted_path.unlink(missing_ok=True)
        refreshed = _fetch_detail(url, force_refresh=True)
        refreshed_media = refreshed.get("media") or {}
        media_url = refreshed_media.get("full_url") or (
            f"{refreshed_media.get('url') or ''}"
            f"{refreshed_media.get('url_token') or ''}"
        )
        decode_key = refreshed_media.get("decode_key")
        if not media_url or decode_key in (None, ""):
            raise RuntimeError("刷新后 TikHub 仍未返回视频号媒体地址或 decode_key")
        _download_with_resume(media_url)

    # 先完整下载加密文件，再从头解密。这样断点可跨越前 128 KiB 加密区。
    decryptor = WechatVideoDecryptor(int(str(decode_key)))
    with encrypted_path.open("rb") as source, video_path.open("wb") as target:
        while chunk := source.read(64 * 1024):
            target.write(decryptor.transform(chunk))
    encrypted_path.unlink(missing_ok=True)

    if video_path.read_bytes()[:12][4:8] != b"ftyp":
        video_path.unlink(missing_ok=True)
        raise RuntimeError("视频号媒体解密校验失败，请重新复制分享链接后再试")

    result = subprocess.run(
        [
            FFMPEG_BIN, "-y", "-i", str(video_path), "-vn",
            "-acodec", "libmp3lame", "-ar", "16000", "-ac", "1",
            "-b:a", "64k", str(audio_path),
        ],
        capture_output=True,
        text=True,
        timeout=180,
    )
    video_path.unlink(missing_ok=True)
    if result.returncode != 0 or not audio_path.exists():
        raise RuntimeError(f"视频号音频提取失败: {result.stderr[-300:]}")
    return audio_path
