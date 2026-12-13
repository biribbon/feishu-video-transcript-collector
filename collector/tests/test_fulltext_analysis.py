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

    @staticmethod
    def segment_requests(answer):
        client = Mock()
        client.__enter__ = Mock(return_value=client)
        client.__exit__ = Mock(return_value=False)
        client.post.side_effect = answer
        return client

    @staticmethod
    def rows(kwargs):
        messages = kwargs["json"]["messages"]
        return json.loads(messages[1]["content"])["编号原文"]

    def test_segment_batches_context_and_retries_only_bad_batches(self):
        sentences = [f"第{i}句原文。" for i in range(75)]
        transcript = "".join(sentences)
        batches = []

        def answer(*args, **kwargs):
            rows = self.rows(kwargs)
            ids = [i for i, _, _ in rows if type(i) is int]
            batches.append((ids[0], rows))
            if ids[0] == 31:
                return response("[33]" if len(batches) % 2 else "[]", "length")
            return response(json.dumps(ids[4:5]))

        with patch("src.paragraphs.httpx.Client", return_value=self.segment_requests(answer)):
            result = segment_transcript(transcript)
        self.assertEqual([number for number, _ in batches], [2, 31, 31, 31, 61])
        self.assertEqual(batches[1][1][0][:2], ["参考", sentences[27]])
        self.assertEqual(batches[1][1][-1][:2], ["参考", sentences[62]])
        self.assertEqual(result.replace("\n", ""), transcript)
        self.assertEqual(len(result.splitlines()), 3)
        self.assertTrue(result.endswith(sentences[-1]))

    def test_rejects_invalid_number_sequences_before_retrying(self):
        for raw in ["[true]", "[1]", "[3,2]", "[2,2]", "[999]", "{}"]:
            transcript = "第一句。第二句。第三句。"
            client = self.segment_requests(iter([response(raw), response("[3]")]))
            with self.subTest(raw=raw), patch("src.paragraphs.httpx.Client", return_value=client):
                self.assertEqual(segment_transcript(transcript), "第一句。第二句。\n第三句。")
                self.assertEqual(client.post.call_count, 2)

    def test_api_failure_preserves_body(self):
        original = "第一行。\r\n第二行！ "
        client = self.segment_requests(TimeoutError("test timeout"))
        with patch("src.paragraphs.httpx.Client", return_value=client):
            self.assertEqual(segment_transcript(original), original)
        self.assertEqual(client.post.call_count, 3)
        with patch("src.summarizer.httpx.post", side_effect=TimeoutError("test timeout")):
            self.assertEqual(summarize("", "", "原文"), "")
            self.assertEqual(analyze_emotions("", "", "原文"), {})

    def test_segmentation_preserves_text_spaces_and_joins_introduction(self):
        original = "收入  100元。\n我解释道，\n“成本 50元！还有一笔。”\n他接着讲下一件事。"
        def answer(*args, **kwargs):
            rows = self.rows(kwargs)
            self.assertIn(["参考", "“成本 50元！还有一笔。”", "原文换行"], rows)
            return response("[4]")
        client = self.segment_requests(answer)
        with patch("src.paragraphs.httpx.Client", return_value=client):
            self.assertEqual(segment_transcript(original),
                             "收入  100元。我解释道，“成本 50元！还有一笔。”\n他接着讲下一件事。")

    def test_short_and_unpunctuated_long_text_stay_intact(self):
        with patch("src.paragraphs.httpx.Client") as client:
            for body in ("短稿。", "单句" * 5000):
                self.assertEqual(segment_transcript(body), body)
            client.assert_not_called()

    def test_structural_lines_remain_whole(self):
        body = "引言。\n\n章节。小标题。\n\n第一项。说明。\n\n第二项。续。\n\n后记。"
        with patch("src.paragraphs.httpx.Client") as client:
            cam = client.return_value.__enter__.return_value
            self.assertEqual(segment_transcript(body, protected_lines=(2, 4, 6)), body)
            cam.post.assert_not_called()

    def test_feishu_body_uses_paragraph_blocks_and_preserves_spaces(self):
        material = VideoMaterial("douyin", "标题", "作者", "https://example.com",
                                 transcript="一段  两句。  \r\n\r\n  第二段。")
        for formatter in (to_feishu_blocks, to_feishu_append_blocks):
            blocks = formatter(material)
            self.assertEqual(
                [b["text"]["elements"][0]["text_run"]["content"] for b in blocks[-2:]],
                ["一段  两句。  ", "  第二段。"],
            )

    def test_video_prefers_recognized_speech_and_keeps_description_on_failure(self):
        from main import collect

        for asr in ("短句。", "", "未识别到文本内容", None):
            description = "一段比语音更长的视频描述。"
            material = VideoMaterial("douyin", "标题", "作者", "https://example.com",
                                     transcript=description)
            with patch("main.fetch_metadata", return_value=material), \
                    patch("main.extract_audio", return_value=None), \
                    patch("main.transcribe_audio", return_value=asr,
                          side_effect=RuntimeError("下载失败") if asr is None else None), \
                    patch("main.correct_asr_transcript", return_value="短句。") as proofread, \
                    patch("main.segment_transcript", side_effect=lambda text: text) as segment, \
                    patch("main.summarize", return_value="摘要"), \
                    patch("main.analyze_emotions", return_value=EMOTIONS):
                result = collect(material.url)
            expected = asr if asr == "短句。" else description
            if asr == "短句。":
                proofread.assert_called_once_with("标题", asr)
            else:
                proofread.assert_not_called()
            segment.assert_called_once_with(expected)
            self.assertEqual(result.material.transcript, expected)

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
