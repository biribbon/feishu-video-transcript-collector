import json
import unittest
from unittest.mock import patch

import httpx

from src.summarizer import analyze_emotions, correct_asr_transcript, segment_transcript, summarize


@patch.dict("os.environ", {"SILICONFLOW_API_KEY": "test-only"})
class TextModelTests(unittest.TestCase):
    def test_all_text_tasks_send_v41_flash_with_thinking_disabled(self):
        original = "我做好了心里准备。然后开始行动。"
        emotions = {"浅层情绪": "期待", "深层情绪": "确定感", "创作判断": "从准备到行动"}
        outputs = iter([
            json.dumps([["心里准备", "心理准备"]]),
            "[2]",
            "准备之后开始行动。",
            json.dumps(emotions),
        ])
        requests = []

        def send(client, request, **kwargs):
            requests.append(json.loads(request.content))
            return httpx.Response(200, request=request, json={
                "choices": [{"finish_reason": "stop", "message": {"content": next(outputs)}}],
            })

        with patch.object(httpx.Client, "send", send):
            corrected = correct_asr_transcript("标题", original)
            self.assertEqual(corrected, "我做好了心理准备。然后开始行动。")
            formatted = segment_transcript(corrected)
            self.assertEqual(formatted, "我做好了心理准备。\n然后开始行动。")
            self.assertEqual(summarize("标题", "作者", formatted), "准备之后开始行动。")
            self.assertEqual(analyze_emotions("标题", "作者", formatted), emotions)
        self.assertEqual(len(requests), 4)
        for payload in requests:
            self.assertEqual(payload["model"], "deepseek-ai/DeepSeek-V4.1-Flash")
            self.assertIs(payload["enable_thinking"], False)

    def test_proofreading_applies_only_unique_local_edits(self):
        original = "我做好了心里准备。重复重复，保留  原样。"
        response = httpx.Response(200, request=httpx.Request("POST", "https://example.invalid"), json={
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps([
                ["心里准备", "心理准备"],
                ["重复", "反复"],
                ["原样", "原来的样子"],
                ["样。", "样！"],
            ])}}],
        })
        with patch("src.summarizer.httpx.post", return_value=response):
            self.assertEqual(correct_asr_transcript("标题", original),
                             "我做好了心理准备。重复重复，保留  原样。")
        with patch("src.summarizer.httpx.post", side_effect=httpx.ReadTimeout("test timeout")):
            self.assertEqual(correct_asr_transcript("标题", original), original)
