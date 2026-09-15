import unittest
from unittest.mock import patch

from src.formatter import to_feishu_blocks, to_feishu_append_blocks
from src.types import VideoMaterial


class SourceUrlTests(unittest.TestCase):
    def test_original_link_in_both_output_modes_for_all_platforms(self):
        links = {
            "bilibili": "https://www.bilibili.com/video/BV1M1421t7hT",
            "zhihu": "https://www.zhihu.com/question/123/answer/456",
            "douyin": "https://v.douyin.com/example/",
            "xiaohongshu": "http://xhslink.cn/o/example?xsec_token=test&source=share",
            "wechat_channels": "https://weixin.qq.com/sph/example",
        }
        for platform, url in links.items():
            for formatter, index in ((to_feishu_blocks, 1), (to_feishu_append_blocks, 2)):
                with self.subTest(platform=platform, formatter=formatter.__name__):
                    material = VideoMaterial(platform, "标题", "作者", "https://example.com/canonical",
                                             source_url=url, collect_time="2026-09-02 10:41:40")
                    elements = formatter(material)[index]["text"]["elements"]
                    self.assertTrue(elements[0]["text_run"]["content"].endswith(
                        "采集时间: 2026-09-02 10:41:40 | 视频链接: "))
                    self.assertEqual(elements[1]["text_run"], {
                        "content": url, "text_element_style": {"link": {"url": url}},
                    })

    def test_legacy_material_uses_public_url(self):
        material = VideoMaterial("douyin", "标题", "作者", "https://www.douyin.com/video/123")
        elements = to_feishu_append_blocks(material)[2]["text"]["elements"]
        self.assertEqual(elements[1]["text_run"]["text_element_style"]["link"]["url"], material.url)

    def test_missing_link_does_not_create_empty_hyperlink(self):
        material = VideoMaterial("douyin", "标题", "作者", "")
        elements = to_feishu_blocks(material)[1]["text"]["elements"]
        self.assertEqual(len(elements), 1)
        self.assertNotIn("视频链接", elements[0]["text_run"]["content"])

    def test_collect_preserves_submitted_url(self):
        from main import collect

        material = VideoMaterial("xiaohongshu", "标题", "作者", "https://example.com/canonical",
                                 content_type="image_text", transcript="正文" * 100)
        original = "https://xhslink.cn/o/example"
        with patch("main.fetch_metadata", return_value=material), \
                patch("main.segment_transcript", side_effect=lambda text: text), \
                patch("main.summarize", return_value="摘要"), \
                patch("main.analyze_emotions", return_value={}), \
                patch("main.extract_audio") as extract:
            result = collect(original)
        extract.assert_not_called()
        self.assertEqual(result.material.source_url, original)
        self.assertEqual(result.material.url, "https://example.com/canonical")


if __name__ == "__main__":
    unittest.main()
