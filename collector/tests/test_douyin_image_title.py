import unittest
from unittest.mock import patch

from src.platforms.douyin import fetch_metadata
from src.formatter import to_feishu_blocks, to_feishu_append_blocks


class DouyinImageTitleTests(unittest.TestCase):
    def material(self, **fields):
        detail = dict(aweme_id="123", aweme_type=68, item_title="原作者的标题",
                      desc="正文第一段。\n正文第二段。", music={"title": "背景音乐"})
        detail.update(fields)
        with patch("src.platforms.douyin._fetch_detail", return_value=detail):
            return fetch_metadata("https://www.douyin.com/note/123")

    def test_original_title_and_body_separate(self):
        for aweme_type in (68, 150):
            m = self.material(aweme_type=aweme_type)
            self.assertEqual(m.title, "原作者的标题")
            self.assertEqual(m.transcript, "正文第一段。\n正文第二段。")

    def test_missing_title_never_uses_body_preview_or_music(self):
        body = "这是长篇图文正文。\n" * 100
        for title in (None, "", "   ", [], {}):
            m = self.material(item_title=title, desc=body, preview_title=body)
            self.assertEqual(m.title, "抖音图文（未提供独立标题）")
            self.assertEqual(m.transcript, body.strip())

    def test_body_written_as_text_in_both_formats(self):
        m = self.material()
        for formatter in (to_feishu_blocks, to_feishu_append_blocks):
            blocks = formatter(m)
            headings = [b.get("heading1", b.get("heading2", b.get("heading3")))
                        for b in blocks if b["block_type"] in (3, 4, 5)]
            titles = [h["elements"][0]["text_run"]["content"] for h in headings]
            self.assertIn("原作者的标题", titles)
            self.assertNotIn(m.transcript, titles)
            self.assertEqual([b["text"]["elements"][0]["text_run"]["content"]
                              for b in blocks[-2:]],
                             ["正文第一段。", "正文第二段。"])
            self.assertTrue(all(b["block_type"] == 2 for b in blocks[-2:]))

    def test_short_article_uses_original_description_without_extracting_audio(self):
        from main import collect
        material = self.material(desc="短正文。")
        with patch("main.fetch_metadata", return_value=material), \
             patch("main.extract_audio") as audio, \
             patch("main.summarize", return_value=""), \
             patch("main.analyze_emotions", return_value={}):
            result = collect(material.url)
        audio.assert_not_called()
        self.assertEqual(result.material.transcript, "短正文。")

    def test_video_title_strategy_unchanged(self):
        m = self.material(aweme_type=0)
        self.assertEqual(m.title, "正文第一段。\n正文第二段。")
        self.assertEqual(m.content_type, "video")
