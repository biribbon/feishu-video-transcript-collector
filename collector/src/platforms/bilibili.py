"""TikHub B站视频详情及音轨下载；支持 BV、AV、b23 分享链接和指定分P。"""
import re
import subprocess
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx

from .tikhub_common import request
from ..platform import FFMPEG_BIN, _safe_int
from ..types import VideoMaterial


@lru_cache(maxsize=128)
def detail(url: str) -> tuple[dict, dict]:
    if urlsplit(url).hostname == "b23.tv":
        with httpx.Client(follow_redirects=True, timeout=20) as client:
            r = client.get(url)
            r.raise_for_status()
            url = str(r.url)
    parsed = urlsplit(url)
    bv = re.search(r"/video/(BV[0-9A-Za-z]+)", parsed.path)
    av = re.search(r"/video/av(\d+)", parsed.path)
    if bv:
        data = request("/api/v1/bilibili/web/fetch_one_video", bv_id=bv[1])
    elif av:
        data = request("/api/v1/bilibili/web/fetch_video_detail", aid=av[1])
        # AV 详情是聚合接口，视频详情位于 View；BV 接口直接返回详情。
        data = data.get("View") or data
    else:
        raise ValueError("请发送 B站视频详情链接或 b23.tv 视频分享链接")
    page_number = int(parse_qs(parsed.query).get("p", ["1"])[0])
    page = next((p for p in data.get("pages", []) if p.get("page") == page_number), None)
    if not page or not page.get("cid") or not data.get("bvid"):
        raise RuntimeError("B站视频详情或指定分P不存在")
    return data, page


def fetch_metadata(url: str) -> VideoMaterial:
    data, page = detail(url)
    stat = data.get("stat") or {}
    title = data.get("title") or "B站视频"
    if len(data.get("pages", [])) > 1:
        title += f" · P{page['page']} {page.get('part', '')}"
    return VideoMaterial(
        platform="bilibili", title=title, author=(data.get("owner") or {}).get("name") or "未知作者",
        url=url, likes=_safe_int(stat.get("like")), favorites=_safe_int(stat.get("favorite")),
        comments=_safe_int(stat.get("reply")), views=_safe_int(stat.get("view")),
        publish_time=str(data.get("pubdate") or ""), duration=_safe_int(page.get("duration")),
    )


def media_groups(data: dict) -> list[list[str]]:
    def urls(item):
        values = [item.get("baseUrl") or item.get("base_url") or item.get("url")]
        backups = item.get("backupUrl") or item.get("backup_url") or []
        values += [backups] if isinstance(backups, str) else backups
        return list(dict.fromkeys(u for u in values if isinstance(u, str) and u.startswith(("https://", "http://"))))
    audio = (data.get("dash") or {}).get("audio") or []
    if audio:
        choices = []
        for item in sorted(audio, key=lambda v: v.get("bandwidth", 0)):
            choices.extend(urls(item))
        if choices:
            return [list(dict.fromkeys(choices))]
    segments = data.get("durl") or []
    groups = [urls(item) for item in sorted(segments, key=lambda v: v.get("order", 0))]
    if not groups or any(not group for group in groups):
        raise RuntimeError("TikHub 未返回可用的 B站音轨或视频流")
    return groups


def extract_audio(url: str, output_dir: Path) -> Path:
    data, page = detail(url)
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / "audio.mp3"
    files = []
    try:
        play = request("/api/v1/bilibili/web/fetch_video_playurl", bv_id=data["bvid"], cid=str(page["cid"]))
        parts = []
        for index, candidates in enumerate(media_groups(play)):
            media = output_dir / f"bili_{index}.media"
            mp3 = output_dir / f"bili_{index}.mp3"
            files.extend([media, mp3])
            for candidate in candidates:
                media.unlink(missing_ok=True)
                try:
                    r = subprocess.run(["curl", "-f", "-sS", "-L", "--max-time", "180", "--retry", "2",
                                        "-H", "Referer: https://www.bilibili.com/", "-A", "Mozilla/5.0",
                                        "-o", str(media), candidate], capture_output=True, timeout=240)
                    if r.returncode:
                        continue
                    r = subprocess.run([FFMPEG_BIN, "-y", "-v", "error", "-i", str(media), "-vn",
                                        "-ar", "16000", "-ac", "1", "-b:a", "64k", str(mp3)],
                                       capture_output=True, timeout=300)
                    if r.returncode == 0 and mp3.exists() and mp3.stat().st_size:
                        break
                except subprocess.TimeoutExpired:
                    continue
            else:
                raise RuntimeError("B站媒体地址下载或音轨转换失败")
            parts.append(mp3)
        if len(parts) == 1:
            parts[0].replace(output)
        else:
            r = subprocess.run([FFMPEG_BIN, "-y", "-v", "error", "-i", "concat:" + "|".join(map(str, parts)),
                                "-c", "copy", str(output)], capture_output=True, timeout=300)
            if r.returncode:
                raise RuntimeError("B站音频分片合并失败")
        return output
    finally:
        for path in files:
            path.unlink(missing_ok=True)
