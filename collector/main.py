"""视频文案提取 + 数据采集 CLI 入口"""

import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

# 先加载配置，再导入按环境选择模型的模块。
load_dotenv(Path(__file__).parent.parent / ".env")

from src.platform import extract_audio, fetch_metadata
from src.summarizer import analyze_emotions, correct_asr_transcript, segment_transcript, summarize
from src.transcriber import transcribe_audio
from src.types import CollectResult

# 加载 .env
load_dotenv(Path(__file__).parent.parent / ".env")

# 日志配置
LOG_DIR = Path(__file__).parent.parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_DIR / "collector.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger("collector")


def collect(url: str) -> CollectResult:
    """采集素材全流程（视频走ASR，图文直接提取正文）"""
    logger.info("开始采集: %s", url)

    # 1. 获取元数据（自动识别视频/图文类型）
    material = fetch_metadata(url)
    material.source_url = url
    logger.info("标题: %s | 作者: %s | 类型: %s", material.title, material.author, material.content_type)

    audio_path = None

    if material.content_type == "image_text" and (
        material.platform in ("zhihu", "xiaohongshu") or material.transcript.strip()
    ):
        # 图文有作者正文时，直接采集原文。
        logger.info("图文内容，正文 %d 字，跳过音频提取", len(material.transcript))
    else:
        # 视频或无正文的抖音图文：提取音频并转写。
        if material.content_type == "image_text":
            logger.info("图文内容但正文仅 %d 字，尝试音频提取", len(material.transcript))
        try:
            audio_path = extract_audio(url)
            material.audio_path = str(audio_path)
            asr_text = transcribe_audio(audio_path)
            if asr_text.strip() and asr_text != "未识别到文本内容":
                material.transcript = correct_asr_transcript(material.title, asr_text)
        except Exception as e:
            logger.warning("音频提取/ASR 失败，保留已有正文: %s", e)
            if not material.transcript:
                raise

    # 确定最终正文后统一分段：包括图文、ASR 和音频失败时保留的正文。
    structure = {"protected_lines": tuple(material.transcript_structure)} if material.transcript_structure else {}
    material.transcript = segment_transcript(material.transcript, **structure)

    # 检查 ASR 质量：每分钟少于 200 字可能漏内容
    content_warning = ""
    if material.duration and material.duration > 0 and material.transcript:
        minutes = material.duration / 60
        words_per_minute = len(material.transcript) / max(minutes, 0.5)
        if words_per_minute < 200:
            content_warning = (
                f"⚠️ 内容可能不完整：{len(material.transcript)} 字 / "
                f"{minutes:.1f} 分钟（{words_per_minute:.0f} 字/分钟，阈值 200）"
            )
            logger.warning(content_warning)

    # AI 摘要
    if material.transcript:
        material.summary = summarize(material.title, material.author, material.transcript)
        material.emotion_analysis = analyze_emotions(
            material.title, material.author, material.transcript
        )
        analysis_warnings = []
        if not material.summary:
            analysis_warnings.append("内容摘要未生成，正文已保留")
        if not material.emotion_analysis:
            analysis_warnings.append("情绪分析未生成，正文已保留")
        content_warning = "\n".join(filter(None, [content_warning, *analysis_warnings]))

    result = CollectResult(material=material, warning=content_warning)

    # 落地由调用方负责（bot_handler 追加到飞书文档）；collect 只做提取。

    # 清理临时音频
    if audio_path and audio_path.exists():
        audio_path.unlink()
        audio_path.parent.rmdir()

    logger.info("采集完成!")
    return result


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: uv run main.py <视频链接>")
        sys.exit(1)
    collect(sys.argv[1])
