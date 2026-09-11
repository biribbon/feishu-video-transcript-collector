import unittest
from unittest.mock import MagicMock, patch

import httpx

from src.platforms import xhs


class XhsTikHubTests(unittest.TestCase):
    def setUp(self):
        xhs._note_cache.clear()

    def test_extracts_source_note_and_tikhub_metadata(self):
        payload = {
            "data": {
                "code": 0,
                "data": [
                    {"id": "recommendation", "title": "推荐笔记"},
                    {
                        "id": "source",
                        "source_note": True,
                        "title": "原笔记",
                        "user": {"nickname": "作者"},
                        "liked_count": 2571,
                        "collected_count": 2967,
                        "comments_count": 36,
                        "view_count": 10,
                        "time": 1786966230,
                        "share_info": {"link": "https://www.xiaohongshu.com/discovery/item/source"},
                        "video_info_v2": {
                            "capa": {"duration": 418},
                            "media": {"stream": {"h264": [{
                                "master_url": "https://cdn.example/video.mp4",
                                "backup_urls": ["https://backup.example/video.mp4"],
                            }]}},
                        },
                    },
                ],
            }
        }
        with patch("src.platforms.xhs._request_tikhub", return_value=payload):
            material = xhs.fetch_metadata("https://xhslink.cn/o/test")
            note, _ = xhs._fetch_note("https://xhslink.cn/o/test")

        self.assertEqual(material.title, "原笔记")
        self.assertEqual(material.author, "作者")
        self.assertEqual((material.likes, material.favorites, material.comments), (2571, 2967, 36))
        self.assertEqual(material.duration, 418)
        self.assertEqual(xhs._pick_video_urls(note), [
            "https://cdn.example/video.mp4",
            "https://backup.example/video.mp4",
        ])

    @patch.dict("os.environ", {"TIKHUB_API_KEY": "test-key"})
    @patch("src.platforms.xhs.time.sleep")
    @patch("src.platforms.xhs.httpx.Client")
    def test_retries_transient_errors_with_expected_delays(self, client_class, sleep):
        request = httpx.Request("GET", "https://api.tikhub.io/test")
        responses = [httpx.Response(code, request=request) for code in (502, 503, 504)]
        responses.append(httpx.Response(200, request=request, json={"data": {"code": 0, "data": []}}))
        client = MagicMock()
        client.get.side_effect = responses
        client_class.return_value.__enter__.return_value = client

        result = xhs._request_tikhub("https://xhslink.cn/o/test")

        self.assertIn("data", result)
        self.assertEqual(client.get.call_count, 4)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [2, 4, 8])

    @patch.dict("os.environ", {"TIKHUB_API_KEY": "test-key"})
    @patch("src.platforms.xhs.time.sleep")
    @patch("src.platforms.xhs.httpx.Client")
    def test_does_not_retry_non_retryable_4xx(self, client_class, sleep):
        request = httpx.Request("GET", "https://api.tikhub.io/test")
        client = MagicMock()
        client.get.return_value = httpx.Response(400, request=request)
        client_class.return_value.__enter__.return_value = client

        with self.assertRaises(httpx.HTTPStatusError):
            xhs._request_tikhub("https://xhslink.cn/o/test")
        self.assertEqual(client.get.call_count, 1)
        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
