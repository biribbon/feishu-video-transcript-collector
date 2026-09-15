import json
import unittest
from unittest.mock import Mock, patch

from src.formatter import to_feishu_blocks, to_feishu_append_blocks
from src.summarizer import summarize, analyze_emotions, segment_transcript
from src.types import VideoMaterial


EMOTIONS = {"浅层情绪": "不甘：努力没有回报", "深层情绪": "希望被认可", "创作判断": "付出与回报的落差"}


def response(content, reason="stop"):
    result = Mock()
    result.json.return_value = {"choices": [{"message": {"content": content}, "finish_reason": reason}]}
    return result


@patch.dict("os.environ", {"SILICONFLOW_API_KEY": "test-only"})
class FullTextAnalysisTests(unittest.TestCase):
    def test_summary_sends_full_text(self):
        transcript = "长文" * 3000 + "最后结论不可省略"
        with patch("src.summarizer.httpx.post", return_value=response("摘要")) as post:
            self.assertEqual(summarize("标题", "作者", transcript), "摘要")
        self.assertIn(transcript, post.call_args.kwargs["json"]["messages"][0]["content"])

    def test_emotion_sends_full_original_not_summary(self):
        transcript = "完整原文" * 2000 + "最后的情绪转折"
        with patch("src.summarizer.httpx.post", return_value=response(json.dumps(EMOTIONS))) as post:
            self.assertEqual(analyze_emotions("标题", "作者", transcript), EMOTIONS)
        messages = post.call_args.kwargs["json"]["messages"]
        self.assertEqual(messages[0]["role"], "system")
        self.assertEqual(json.loads(messages[1]["content"])["文案全文"], transcript)

    def test_emotion_rejects_invalid_or_incomplete_outputs(self):
        for raw in ["不是JSON", "[]", "{}", '{"浅层情绪": "焦虑"}',
                    json.dumps({**EMOTIONS, "深层情绪": []}),
                    json.dumps({**EMOTIONS, "深层情绪": " "})]:
            with self.subTest(raw=raw), patch("src.summarizer.httpx.post", return_value=response(raw)):
                self.assertEqual(analyze_emotions("", "", "原文"), {})

    def test_code_fenced_json_is_accepted(self):
        with patch("src.summarizer.httpx.post", return_value=response("```json\n" + json.dumps(EMOTIONS) + "\n```")):
            self.assertEqual(analyze_emotions("", "", "原文"), EMOTIONS)

    def test_truncated_analysis_not_published(self):
        with patch("src.summarizer.httpx.post", return_value=response(json.dumps(EMOTIONS), "length")):
            self.assertEqual(analyze_emotions("", "", "原文"), {})
            self.assertEqual(summarize("", "", "原文"), "")

    def test_segment_sends_full_text_and_preserves_tail_on_truncation(self):
        transcript = "逐字原文" * 1500 + "最后结论"
        with patch("src.summarizer.httpx.post", return_value=response(transcript[:4000], "length")) as post:
            self.assertEqual(segment_transcript(transcript), transcript)
        self.assertIn(transcript, post.call_args.kwargs["json"]["messages"][0]["content"])

    def test_segment_accepts_only_whitespace_changes(self):
        with patch("src.summarizer.httpx.post", return_value=response("第一句。\n\n第二句。")):
            self.assertEqual(segment_transcript("第一句。第二句。"), "第一句。  \n第二句。")
        with patch("src.summarizer.httpx.post", return_value=response("改写后。")):
            self.assertEqual(segment_transcript("原文。"), "原文。")

    def test_api_failure_preserves_body(self):
        with patch("src.summarizer.httpx.post", side_effect=TimeoutError("test timeout")):
            self.assertEqual(segment_transcript("原文"), "原文")
            self.assertEqual(summarize("", "", "原文"), "")
            self.assertEqual(analyze_emotions("", "", "原文"), {})

    def test_segmentation_preserves_punctuation_and_numbers(self):
        original = "收入100元。\n成本50元！"
        for changed in ["收入100元，成本50元！", "收入1000元。成本50元！"]:
            with patch("src.summarizer.httpx.post", return_value=response(changed)):
                self.assertEqual(segment_transcript(original), original)
        with patch("src.summarizer.httpx.post", return_value=response("收入100元。成本50元！")):
            self.assertEqual(segment_transcript(original), "收入100元。成本50元！")

    def test_final_body_segmented_once_for_video_and_fallback(self):
        from main import collect
        for asr, fail in [("完整转写文本。观点转换。", False), ("短", False), ("", True)]:
            material = VideoMaterial("douyin", "标题", "作者", "https://example.com",
                                     transcript="原有正文。第二句。")
            original = material.transcript
            with patch("main.fetch_metadata", return_value=material), \
                    patch("main.extract_audio", side_effect=RuntimeError("失败") if fail else None, return_value=None), \
                    patch("main.transcribe_audio", return_value=asr), \
                    patch("main.segment_transcript", side_effect=lambda text: text.replace("。", "。\n")) as segment, \
                    patch("main.summarize", return_value="摘要"), \
                    patch("main.analyze_emotions", return_value=EMOTIONS):
                result = collect(material.url)
            selected = asr if not fail and len(asr) > len(original) else original
            segment.assert_called_once_with(selected)
            self.assertEqual(result.material.transcript, selected.replace("。", "。\n"))

    def test_empty_input_or_missing_key_skips_requests(self):
        with patch("src.summarizer.httpx.post") as post:
            self.assertEqual(analyze_emotions("", "", ""), {})
            with patch.dict("os.environ", {"SILICONFLOW_API_KEY": ""}):
                self.assertEqual(analyze_emotions("", "", "原文"), {})
                self.assertEqual(summarize("", "", "原文"), "")
            post.assert_not_called()

    def test_pipeline_uses_same_full_text_and_warns_on_analysis_failure(self):
        from main import collect

        for emotions in [EMOTIONS, {}]:
            material = VideoMaterial("xiaohongshu", "标题", "作者", "https://example.com",
                                     transcript="全文" * 2000, content_type="image_text")
            with patch("main.fetch_metadata", return_value=material), \
                    patch("main.segment_transcript", side_effect=lambda text: text) as segment, \
                    patch("main.summarize", return_value="摘要") as summary, \
                    patch("main.analyze_emotions", return_value=emotions) as analyze:
                result = collect(material.url)
            segment.assert_called_once_with(material.transcript)
            summary.assert_called_once_with("标题", "作者", material.transcript)
            analyze.assert_called_once_with("标题", "作者", material.transcript)
            self.assertEqual(result.material.emotion_analysis, emotions)
            self.assertEqual("情绪分析未生成" in result.warning, not bool(emotions))

    def test_both_document_modes_show_summary_then_emotions_then_body(self):
        material = VideoMaterial("douyin", "标题", "作者", "https://example.com",
                                 summary="摘要正文", transcript="完整文案", emotion_analysis=EMOTIONS)
        for formatter in [to_feishu_blocks, to_feishu_append_blocks]:
            blocks = formatter(material)
            headings = [b["heading3"]["elements"][0]["text_run"]["content"] for b in blocks if "heading3" in b]
            self.assertEqual(headings, ["内容摘要", "情绪价值分析", "文案全文"])
            text = "\n".join(e["text_run"]["content"] for b in blocks if "text" in b for e in b["text"]["elements"])
            for key, value in EMOTIONS.items():
                self.assertIn(f"{key}：{value}", text)
            self.assertIn("完整文案", text)


if __name__ == "__main__":
    unittest.main()
