import unittest

from src.platform import detect_platform


class PlatformDetectionTests(unittest.TestCase):
    def test_detects_new_xiaohongshu_short_domain(self):
        self.assertEqual(
            detect_platform("http://xhslink.cn/o/AJoSaeN3NLj"),
            "xiaohongshu",
        )

    def test_detects_existing_xiaohongshu_domains(self):
        for url in (
            "https://xhslink.com/a/test",
            "https://www.xiaohongshu.com/explore/test",
            "https://xhs.cn/test",
        ):
            with self.subTest(url=url):
                self.assertEqual(detect_platform(url), "xiaohongshu")


if __name__ == "__main__":
    unittest.main()
