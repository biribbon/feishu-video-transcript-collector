import unittest
from unittest.mock import MagicMock, patch

import httpx

from src.platforms import wechat_channels


class WechatChannelsRetryTests(unittest.TestCase):
    def setUp(self):
        wechat_channels._detail_cache.clear()

    def test_extracts_title_from_structured_list(self):
        value = [
            {
                "shortTitle": "你能给孩子最好的教育",
                "pbRequestMsgInfo": None,
            }
        ]

        self.assertEqual(
            wechat_channels._text_value(
                value, "shortTitle", "title", "text"
            ),
            "你能给孩子最好的教育",
        )

    @patch.dict("os.environ", {"TIKHUB_API_KEY": "test-key"})
    @patch("src.platforms.wechat_channels.time.sleep")
    @patch("src.platforms.wechat_channels.httpx.Client")
    def test_retries_502_503_504_with_expected_delays(
        self, client_class, sleep
    ):
        request = httpx.Request("POST", "https://api.tikhub.io/test")
        responses = [
            httpx.Response(code, request=request)
            for code in (502, 503, 504)
        ]
        responses.append(
            httpx.Response(
                200,
                request=request,
                json={"data": {"media": {"url": "https://example.com/video"}}},
            )
        )
        client = MagicMock()
        client.post.side_effect = responses
        client_class.return_value.__enter__.return_value = client

        result = wechat_channels._fetch_detail(
            "https://weixin.qq.com/sph/test"
        )

        self.assertIn("media", result)
        self.assertEqual(client.post.call_count, 4)
        self.assertEqual(
            [call.args[0] for call in sleep.call_args_list],
            [2, 4, 8],
        )

    @patch.dict("os.environ", {"TIKHUB_API_KEY": "test-key"})
    @patch("src.platforms.wechat_channels.time.sleep")
    @patch("src.platforms.wechat_channels.httpx.Client")
    def test_does_not_retry_non_retryable_4xx(self, client_class, sleep):
        request = httpx.Request("POST", "https://api.tikhub.io/test")
        client = MagicMock()
        client.post.return_value = httpx.Response(400, request=request)
        client_class.return_value.__enter__.return_value = client

        with self.assertRaises(httpx.HTTPStatusError):
            wechat_channels._fetch_detail(
                "https://weixin.qq.com/sph/test"
            )

        self.assertEqual(client.post.call_count, 1)
        sleep.assert_not_called()

    @patch.dict("os.environ", {"TIKHUB_API_KEY": "test-key"})
    @patch("src.platforms.wechat_channels.time.sleep")
    @patch("src.platforms.wechat_channels.httpx.Client")
    def test_retries_network_timeout(self, client_class, sleep):
        request = httpx.Request("POST", "https://api.tikhub.io/test")
        client = MagicMock()
        client.post.side_effect = [
            httpx.ReadTimeout("timed out", request=request),
            httpx.Response(
                200,
                request=request,
                json={"data": {"media": {"url": "https://example.com/video"}}},
            ),
        ]
        client_class.return_value.__enter__.return_value = client

        result = wechat_channels._fetch_detail(
            "https://weixin.qq.com/sph/timeout-test"
        )

        self.assertIn("media", result)
        self.assertEqual(client.post.call_count, 2)
        sleep.assert_called_once_with(2)


if __name__ == "__main__":
    unittest.main()
