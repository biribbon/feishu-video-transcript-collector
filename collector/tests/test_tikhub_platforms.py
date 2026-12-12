import unittest
from unittest.mock import patch

from src.platform import detect_platform
from src.platforms import bilibili, zhihu, tikhub_common


class TikHubPlatformsTests(unittest.TestCase):
    def test_routes(self):
        for url, platform in [
            ("https://b23.tv/example", "bilibili"),
            ("https://www.bilibili.com/video/BV123?p=2", "bilibili"),
            ("https://www.zhihu.com/question/123/answer/456", "zhihu"),
            ("https://zhuanlan.zhihu.com/p/456", "zhihu"),
        ]:
            self.assertEqual(detect_platform(url), platform)
        with self.assertRaises(ValueError):
            detect_platform("https://zhihu.com.evil.test/answer/456")

    def test_answer_full_body(self):
        data = dict(id="456", question={"title": "问题"}, author={"name": "作者"},
                    content="<p>第一句<b>不修改</b>。</p><p>第二句&amp;结束。</p>",
                    voteup_count=23, created_time=1700000000)
        with patch.object(zhihu, "request", return_value=data) as api:
            m = zhihu.fetch_metadata("https://www.zhihu.com/question/123/answer/456")
        api.assert_called_once_with("/api/v1/zhihu/web/fetch_answer_detail", answer_id="456")
        self.assertEqual(m.transcript, "第一句不修改。\n第二句&结束。")
        self.assertEqual(m.likes, 23)
        self.assertEqual(m.content_type, "image_text")

    def test_zhihu_heading_and_list_items_keep_structure(self):
        body, lines = zhihu._parse_body(
            "<h2>标题。副题。</h2><p>引言。</p><ul>"
            "<li>第一条。补充。</li><li>第二条。</li></ul><p>结尾。</p>"
        )
        self.assertEqual(body, "标题。副题。\n\n引言。\n\n第一条。补充。\n\n第二条。\n\n结尾。")
        self.assertEqual(lines, [0, 4, 6])

    def test_missing_or_truncated_body_rejected(self):
        for data in [dict(id=456, excerpt="摘要"), dict(id=456, content="全文", content_need_truncated=True),
                     dict(id=999, content="错误回答")]:
            with patch.object(zhihu, "request", return_value=data):
                with self.assertRaises(RuntimeError):
                    zhihu.fetch_metadata("https://www.zhihu.com/answer/456")
        with patch.object(zhihu, "request") as api:
            with self.assertRaises(ValueError):
                zhihu.fetch_metadata("https://www.zhihu.com/question/123")
            api.assert_not_called()

    def test_short_answer_skips_audio(self):
        from main import collect
        with patch.object(zhihu, "request", return_value=dict(id=456, content="<p>短回答。</p>")), \
             patch("main.segment_transcript", side_effect=lambda x: x), \
             patch("main.summarize", return_value="摘要"), \
             patch("main.analyze_emotions", return_value={}), \
             patch("main.extract_audio") as audio:
            result = collect("https://www.zhihu.com/question/123/answer/456")
        audio.assert_not_called()
        self.assertEqual(result.material.transcript, "短回答。")

    def test_article(self):
        with patch.object(zhihu, "request", return_value=dict(id=456, title="文章", content="<p>正文</p>")) as api:
            self.assertEqual(zhihu.fetch_metadata("https://zhuanlan.zhihu.com/p/456").title, "文章")
        api.assert_called_once_with("/api/v1/zhihu/web/fetch_column_article_detail", article_id="456")

    def test_bili_audio_not_video(self):
        groups = bilibili.media_groups({"dash": {"video": [{"baseUrl": "https://cdn/video"}],
                    "audio": [{"baseUrl": "https://cdn/audio", "backupUrl": ["https://cdn/backup"]}]}})
        self.assertEqual(groups, [["https://cdn/audio", "https://cdn/backup"]])

    def test_bili_segments_are_not_alternatives(self):
        self.assertEqual(bilibili.media_groups({"durl": [
            {"order": 2, "url": "https://cdn/2"}, {"order": 1, "url": "https://cdn/1"}]}),
            [["https://cdn/1"], ["https://cdn/2"]])

    def test_bili_selected_page(self):
        bilibili.detail.cache_clear()
        data = dict(bvid="BV123", title="视频", owner={"name": "作者"}, stat={"like": 45},
                    pages=[dict(page=1,cid=1,duration=10),dict(page=2,cid=2,duration=20)])
        with patch.object(bilibili, "request", return_value=data):
            m = bilibili.fetch_metadata("https://www.bilibili.com/video/BV123?p=2")
        self.assertEqual(m.duration, 20)
        self.assertEqual(m.likes, 45)
        self.assertIn("P2", m.title)
        bilibili.detail.cache_clear()

    def test_retry_delays(self):
        import httpx
        response = httpx.Response(503, request=httpx.Request("GET", "https://example.com"))
        with patch.dict("os.environ", {"TIKHUB_API_KEY": "test-only"}), \
             patch.object(tikhub_common.httpx, "get", return_value=response) as get, \
             patch.object(tikhub_common.time, "sleep") as sleep:
            with self.assertRaises(httpx.HTTPStatusError):
                tikhub_common.request("/test")
        self.assertEqual(get.call_count, 4)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [2,4,8])

    def test_av_aggregate_response(self):
        bilibili.detail.cache_clear()
        data = {"View": dict(bvid="BV123", title="视频", pages=[dict(page=1,cid=1,duration=10)])}
        with patch.object(bilibili, "request", return_value=data):
            m = bilibili.fetch_metadata("https://www.bilibili.com/video/av123")
        self.assertEqual(m.duration, 10)
        bilibili.detail.cache_clear()

    def test_transport_timeout_retries(self):
        import httpx
        with patch.dict("os.environ", {"TIKHUB_API_KEY": "test-only"}), \
             patch.object(tikhub_common.httpx, "get", side_effect=httpx.ReadTimeout("timeout")) as get, \
             patch.object(tikhub_common.time, "sleep") as sleep:
            with self.assertRaises(httpx.ReadTimeout):
                tikhub_common.request("/test")
        self.assertEqual(get.call_count, 4)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [2,4,8])
