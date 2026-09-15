"""语音转写：默认硅基流动星辰 Ultra，可显式切回阿里百炼。"""

import base64
import logging
import os
import subprocess
import time
from pathlib import Path

import httpx

from .platform import FFMPEG_BIN

logger = logging.getLogger(__name__)

ASR_PROVIDER = os.getenv("ASR_PROVIDER", "siliconflow").strip().lower()
ASR_MODEL = os.getenv("ASR_MODEL") or (
    "qwen3-asr-flash" if ASR_PROVIDER == "dashscope"
    else "XingChenAGI/XingChenASR-V3.2-Ultra"
)
ASR_BASE = os.getenv(
    "DASHSCOPE_BASE", "https://dashscope.aliyuncs.com/compatible-mode/v1"
)
ASR_API_URL = f"{ASR_BASE}/chat/completions"

# 单片最大时长（秒）。qwen3-asr-flash 单段约 ≤180s，留余量
CHUNK_DURATION = 170
ASR_RETRIES = 5


def _get_audio_duration(audio_path: Path) -> float:
    """用 ffprobe 获取音频时长（秒）"""
    cmd = [
        FFMPEG_BIN.replace("ffmpeg", "ffprobe"),
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        return 0.0
    try:
        return float(result.stdout.strip())
    except ValueError:
        return 0.0


def _split_audio(audio_path: Path) -> list[Path]:
    """将长音频按 CHUNK_DURATION 分片（重新编码为标准 mp3），返回分片列表"""
    duration = _get_audio_duration(audio_path)
    if duration <= 0 or duration <= CHUNK_DURATION + 10:
        return [audio_path]

    chunks: list[Path] = []
    chunk_dir = audio_path.parent / "chunks"
    chunk_dir.mkdir(exist_ok=True)

    start = 0.0
    idx = 0
    while start < duration:
        chunk_path = chunk_dir / f"chunk_{idx:03d}.mp3"
        cmd = [
            FFMPEG_BIN, "-y",
            "-i", str(audio_path),
            "-ss", str(start),
            "-t", str(CHUNK_DURATION),
            "-acodec", "libmp3lame",
            "-ar", "16000", "-ac", "1", "-b:a", "64k",
            str(chunk_path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if result.returncode == 0 and chunk_path.exists():
            chunks.append(chunk_path)
        start += CHUNK_DURATION
        idx += 1

    logger.info("音频已分为 %d 片（总时长 %.0f 秒）", len(chunks), duration)
    return chunks if chunks else [audio_path]


def _transcribe_single(audio_path: Path, api_key: str) -> str:
    """转写单个音频文件（阿里 qwen3-asr-flash，对偶发 5xx 重试退避）"""
    if ASR_PROVIDER == "siliconflow":
        return _transcribe_siliconflow(audio_path, api_key)
    b64 = base64.b64encode(audio_path.read_bytes()).decode("utf-8")
    payload = {
        "model": ASR_MODEL,
        "messages": [
            {"role": "system", "content": [{"type": "text", "text": ""}]},
            {"role": "user", "content": [
                {"type": "input_audio",
                 "input_audio": {"data": f"data:;base64,{b64}", "format": "mp3"}},
            ]},
        ],
        "modalities": ["text"],
        "asr_options": {"enable_lid": True, "enable_itn": False},
    }
    headers = {"Authorization": f"Bearer {api_key}"}
    last_exc: Exception | None = None
    for attempt in range(ASR_RETRIES + 1):
        try:
            resp = httpx.post(ASR_API_URL, headers=headers, json=payload, timeout=300)
        except (httpx.TransportError, httpx.TimeoutException) as e:
            last_exc = e
            if attempt < ASR_RETRIES:
                time.sleep(min(2 ** attempt + 1, 30))
                continue
            raise
        if resp.status_code >= 500 and attempt < ASR_RETRIES:
            logger.warning("阿里 ASR 5xx 重试 %d/%d: %d",
                           attempt + 1, ASR_RETRIES, resp.status_code)
            time.sleep(min(2 ** attempt + 1, 30))
            continue
        if resp.status_code != 200:
            raise RuntimeError(f"ASR 转写失败: {resp.status_code} {resp.text[:300]}")
        return resp.json()["choices"][0]["message"]["content"] or ""
    if last_exc:
        raise last_exc
    raise RuntimeError("ASR 重试用尽")


def _transcribe_siliconflow(audio_path: Path, api_key: str) -> str:
    """按官方 multipart 接口上传音频；重试时重新打开文件，避免空文件重传。"""
    if audio_path.stat().st_size > 50_000_000:
        raise RuntimeError("硅基流动 ASR 单文件不能超过 50MB")
    endpoint = "https://api.siliconflow.cn/v1/audio/transcriptions"
    for attempt in range(4):
        try:
            with audio_path.open("rb") as audio:
                response = httpx.post(
                    endpoint,
                    headers={"Authorization": f"Bearer {api_key}"},
                    data={"model": ASR_MODEL},
                    files={"file": (audio_path.name, audio, "audio/mpeg")},
                    timeout=300,
                )
            if response.status_code == 429 or response.status_code >= 500:
                response.raise_for_status()
            if response.status_code != 200:
                raise RuntimeError(f"硅基流动 ASR 请求失败（HTTP {response.status_code}）")
            text = response.json().get("text")
            if not isinstance(text, str):
                raise RuntimeError("硅基流动 ASR 响应缺少 text 字符串")
            return text
        except (httpx.TransportError, httpx.HTTPStatusError):
            if attempt == 3:
                raise
            delay = (2, 4, 8)[attempt]
            logger.warning("硅基流动 ASR 临时错误，%d 秒后重试", delay)
            time.sleep(delay)
    raise RuntimeError("硅基流动 ASR 重试用尽")


def transcribe_audio(audio_path: Path) -> str:
    """将本地音频文件转写为文字（长音频自动分片，某段失败降级跳过）"""
    if ASR_PROVIDER not in {"siliconflow", "dashscope"}:
        raise RuntimeError("ASR_PROVIDER 必须是 siliconflow 或 dashscope")
    key_name = "SILICONFLOW_API_KEY" if ASR_PROVIDER == "siliconflow" else "DASHSCOPE_API_KEY"
    api_key = os.getenv(key_name, "")
    if not api_key:
        raise RuntimeError(f"缺少 {key_name} 环境变量")

    logger.info("正在转写音频（%s / %s）...", ASR_PROVIDER, ASR_MODEL)
    chunks = _split_audio(audio_path)

    if len(chunks) == 1:
        text = _transcribe_single(chunks[0], api_key)
    else:
        parts: list[str] = []
        failed = 0
        for i, chunk in enumerate(chunks):
            logger.info("转写分片 %d/%d ...", i + 1, len(chunks))
            try:
                part = _transcribe_single(chunk, api_key)
                if part:
                    parts.append(part)
            except Exception as e:
                failed += 1
                logger.warning("分片 %d/%d 转写失败（跳过）: %s", i + 1, len(chunks), e)
                parts.append(f"\n【⚠️ 第{i + 1}段转写失败已跳过】\n")
        for chunk in chunks:
            chunk.unlink(missing_ok=True)
        chunk_dir = audio_path.parent / "chunks"
        if chunk_dir.exists():
            chunk_dir.rmdir()
        if failed == len(chunks):
            raise RuntimeError(f"全部 {len(chunks)} 段都转写失败")
        text = "".join(parts)

    if not text:
        logger.warning("ASR 未识别到文本")
        return "未识别到文本内容"

    logger.info("转写完成，共 %d 字", len(text))
    return text
