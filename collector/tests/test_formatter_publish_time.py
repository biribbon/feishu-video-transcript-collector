import unittest

from src.formatter import _format_publish_time, to_feishu_append_blocks
from src.types import VideoMaterial


def _text_content(block: dict) -> str:
    return block["text"]["elements"][0]["text_run"]["content"]


class FormatterPublishTimeTests(unittest.TestCase):
    def test_formats_unix_seconds_as_china_time(self):
        self.assertEqual(
            _format_publish_time("1767225600"),
            "2026-01-01 08:00:00",
        )

    def test_formats_unix_milliseconds_as_china_time(self):
        self.assertEqual(
            _format_publish_time("1767225600000"),
            "2026-01-01 08:00:00",
        )

    def test_places_publish_time_after_views(self):
        material = VideoMaterial(
            platform="wechat_channels",
            title="测试",
            author="作者",
            url="https://weixin.qq.com/sph/test",
            views=123,
            publish_time="1767225600",
        )

        blocks = to_feishu_append_blocks(material)

        self.assertEqual(
            _text_content(blocks[3]),
            "点赞: 0 | 收藏: 0 | 评论: 0 | 播放: 123 | "
            "发布时间: 2026-01-01 08:00:00",
        )

    def test_omits_publish_time_when_missing(self):
        material = VideoMaterial(
            platform="douyin",
            title="测试",
            author="作者",
            url="https://example.com",
        )

        blocks = to_feishu_append_blocks(material)

        self.assertNotIn("发布时间", _text_content(blocks[3]))


if __name__ == "__main__":
    unittest.main()
