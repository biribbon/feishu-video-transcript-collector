import unittest
from unittest.mock import patch

from src.platforms.xhs import _parse_count, fetch_metadata


class XhsCountTests(unittest.TestCase):
    def test_count_formats(self):
        for value, expected in [(123, 123), ("0", 0), ("9999", 9999),
                                ("1.2万", 12000), ("3万+", 30000),
                                ("1.25w", 12500), ("2.3K", 2300),
                                ("1.1亿", 110000000), ("12,345", 12345),
                                (" 1.2 万 ", 12000), (None, 0),
                                ("", 0), ("点赞", 0), ([], 0), (True, 0)]:
            with self.subTest(value=value):
                self.assertEqual(_parse_count(value), expected)

    def test_metadata_converts_all_interaction_counts(self):
        note = {"title": "测试", "interactInfo": {
            "likedCount": "1.2万", "collectedCount": "2,345", "commentCount": "1.1万"},
            "video": {"duration": 15000}}
        with patch("src.platforms.xhs._fetch_note_tikhub", return_value=(note, "https://example.com")):
            material = fetch_metadata("https://xhslink.cn/o/test")
        self.assertEqual((material.likes, material.favorites, material.comments), (12000, 2345, 11000))
        self.assertEqual(material.duration, 15)


if __name__ == "__main__":
    unittest.main()
