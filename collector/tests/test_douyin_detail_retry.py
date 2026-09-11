import unittest
from unittest.mock import MagicMock, patch

import httpx

from src.platforms import douyin


class DouyinDetailRetryTests(unittest.TestCase):
    def setUp(self):
        douyin._detail_cache.clear()

    @patch.dict("os.environ", {"TIKHUB_API_KEY": "test-key"})
    @patch("src.platforms.douyin.time.sleep")
    @patch("src.platforms.douyin.httpx.Client")
    def test_retries_read_timeout_then_succeeds(self, client_class, sleep):
        request = httpx.Request("GET", "https://api.tikhub.io/test")
        client = MagicMock()
        client.get.side_effect = [
            httpx.ReadTimeout("timed out", request=request),
            httpx.Response(
                200,
                request=request,
                json={"data": {"aweme_detail": {"aweme_id": "123"}}},
            ),
        ]
        client_class.return_value.__enter__.return_value = client

        result = douyin._request_detail_endpoint("123", "/test")

        self.assertEqual(result["data"]["aweme_detail"]["aweme_id"], "123")
        self.assertEqual(client.get.call_count, 2)
        sleep.assert_called_once_with(2)

    @patch("src.platforms.douyin._request_detail_endpoint")
    def test_web_failure_falls_back_to_app_v3(self, request_detail):
        request_detail.side_effect = [
            httpx.HTTPStatusError(
                "400",
                request=httpx.Request("GET", "https://example.com"),
                response=httpx.Response(400),
            ),
            {"data": {"aweme_detail": {"aweme_id": "123"}}},
        ]

        detail = douyin._fetch_detail("123")

        self.assertEqual(detail["aweme_id"], "123")
        self.assertEqual(request_detail.call_count, 2)
        self.assertIn("/app/v3/", request_detail.call_args_list[1].args[1])


if __name__ == "__main__":
    unittest.main()
