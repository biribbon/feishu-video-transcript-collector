import unittest
from pathlib import Path
from unittest.mock import MagicMock, call, patch

import httpx

from src.platforms import xhs


class XhsTikHubTests(unittest.TestCase):
    def setUp(self):
        xhs._note_cache.clear()

    def test_extracts_direct_video_addresses_alongside_streams(self):
        primary = "https://cdn.example/main.mp4"
        backup = "https://cdn.example/backup.mp4"
        video = {"url": primary, "url_info_list": [{"url": primary}, {"url": backup}]}
        self.assertEqual(xhs._pick_video_urls({"video": video}), [primary, backup])
        stream = "https://cdn.example/stream.mp4"
        note = {"video_info_v2": {"media": {"stream": {"h264": [{"master_url": stream}]}}},
                "video": video}
        self.assertEqual(xhs._pick_video_urls(note), [stream, primary, backup])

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
        with patch.object(xhs, "_note_id_from_link", return_value=""), \
             patch.object(xhs, "_request_tikhub", return_value=payload):
            material = xhs.fetch_metadata("https://xhslink.cn/o/test")
            note, _ = xhs._fetch_note_tikhub("https://xhslink.cn/o/test")

        self.assertEqual(material.title, "原笔记")
        self.assertEqual(material.author, "作者")
        self.assertEqual((material.likes, material.favorites, material.comments), (2571, 2967, 36))
        self.assertEqual(material.duration, 418)
        self.assertEqual(xhs._pick_video_urls(note), [
            "https://cdn.example/video.mp4",
            "https://backup.example/video.mp4",
        ])

    def test_short_image_note_collects_body_without_audio(self):
        from main import collect

        url = "https://xhslink.cn/o/example"
        note_id = "f" * 24
        body = "这是一段用于核对图文正文保留情况的样本文字。" * 10
        card = {"note_id": note_id, "type": "normal", "title": "图文标题", "desc": body}
        payload = {"data": {"code": 0, "data": {"items": [{"id": note_id, "note_card": card}]}}}
        redirect = httpx.Request("GET", f"https://www.xiaohongshu.com/discovery/item/{note_id}")
        with patch.object(xhs, "_request_tikhub", return_value=payload) as request, \
             patch.object(xhs.httpx, "Client") as client, \
             patch("main.segment_transcript", side_effect=lambda text: text), \
             patch("main.summarize", return_value="摘要"), \
             patch("main.analyze_emotions", return_value={}), \
             patch("main.extract_audio") as audio:
            client.return_value.__enter__.return_value.get.return_value.next_request = redirect
            material = collect(url).material

        request.assert_called_once_with(url, web=True)
        audio.assert_not_called()
        self.assertEqual(material.content_type, "image_text")
        self.assertEqual(material.transcript, body)
        self.assertEqual(material.source_url, url)

    def test_retries_tikhub_400_by_resolving_short_link(self):
        url = "https://xhslink.cn/o/test"
        note_id = "a" * 24
        bad_response = httpx.Response(400, request=httpx.Request("GET", "https://api.tikhub.io"))
        error = httpx.HTTPStatusError("share request failed", request=bad_response.request,
                                     response=bad_response)
        payload = {"data": {"code": 0, "data": [{"id": note_id, "type": "normal", "desc": "正文"}]}}
        redirect = MagicMock()
        redirect.next_request = httpx.Request(
            "GET", f"https://www.xiaohongshu.com/discovery/item/{note_id}?type=video"
        )
        with patch.object(xhs, "_request_tikhub", side_effect=[error, error, payload]) as request, \
             patch.object(xhs.httpx, "Client") as client:
            client.return_value.__enter__.return_value.get.return_value = redirect
            note, _ = xhs._fetch_note_tikhub(url)

        self.assertEqual(note["id"], note_id)
        request.assert_called_with(url, note_id=note_id)
        self.assertEqual(request.call_args_list, [call(url, web=True), call(url), call(url, note_id=note_id)])

    def test_metadata_recovers_from_two_400s_using_same_video_id(self):
        url = "https://xhslink.cn/o/test"
        note_id = "b" * 24
        req = httpx.Request("GET", "https://api.tikhub.io/test")
        error = httpx.HTTPStatusError("bad", request=req, response=httpx.Response(400, request=req))
        payload = {"data": {"data": [{"note_list": [
            {"id": "recommendation", "source_note": True, "title": "其他笔记"},
            {"id": note_id, "type": "video", "title": "目标笔记", "video": {"url": "https://cdn.example/video.mp4"}},
        ]}]}}
        with patch.object(xhs, "_note_id_from_link", return_value=note_id), \
             patch.object(xhs, "_request_tikhub", side_effect=[error, error, error, payload]) as request:
            material = xhs.fetch_metadata(url)
        self.assertEqual(material.title, "目标笔记")
        request.assert_called_with(url, note_id=note_id, video=True)
        self.assertEqual(xhs._extract_tikhub_note(payload, "missing"), {})

    def test_web_detail_matches_long_link_and_reuses_media_for_audio(self):
        note_id = "c" * 24
        url = f"https://www.xiaohongshu.com/discovery/item/{note_id}?xsec_token=test"
        play_url = "https://cdn.example/video.mp4"
        payload = {"data": {"code": 0, "data": {"items": [
            {"id": note_id, "note_card": {"note_id": "other", "title": "其他笔记"}},
            {"id": note_id, "note_card": {
                "note_id": note_id, "type": "video", "title": "目标笔记",
                "interact_info": {"liked_count": "123", "collected_count": "45", "comment_count": "6"},
                "video": {"capa": {"duration": 113}, "media": {"stream": {
                    "h264": [{"master_url": play_url}],
                }}},
            }},
        ]}}}
        with patch.object(xhs, "_request_tikhub", return_value=payload) as request, \
             patch.object(xhs, "_download_video") as download, \
             patch.object(xhs.subprocess, "run", side_effect=RuntimeError("stop before ffmpeg")):
            material = xhs.fetch_metadata(url)
            with self.assertRaisesRegex(RuntimeError, "stop before ffmpeg"):
                xhs.extract_audio(url, Path("."))

        self.assertEqual((material.work_id, material.title, material.duration), (note_id, "目标笔记", 113))
        self.assertEqual((material.likes, material.favorites, material.comments), (123, 45, 6))
        request.assert_called_once_with(url, web=True)
        download.assert_called_once_with([play_url], Path("video.mp4"))
        with patch.object(xhs, "_request_tikhub", return_value=payload):
            with self.assertRaisesRegex(xhs.NoteDetailError, "未返回与分享链接匹配"):
                xhs._fetch_web_note(url, "other")

    def test_web_mismatch_or_missing_media_falls_back_to_app(self):
        note_id = "e" * 24
        url = f"https://www.xiaohongshu.com/explore/{note_id}"
        play_url = "https://cdn.example/video.mp4"
        app = {"data": {"data": [{"id": note_id, "type": "video", "video": {"url": play_url}}]}}
        for card_id in ("other", note_id):
            with self.subTest(card_id=card_id):
                xhs._note_cache.clear()
                card = {"note_id": card_id, "type": "video"}
                web = {"data": {"data": {"items": [{"id": note_id, "note_card": card}]}}}
                with patch.object(xhs, "_request_tikhub", side_effect=[web, app]) as request:
                    self.assertEqual(xhs.fetch_metadata(url).work_id, note_id)
                self.assertEqual(request.call_args_list, [call(url, web=True), call(url)])

    def test_failed_download_refreshes_web_then_uses_fresh_app_url(self):
        note_id = "9" * 24
        url = f"https://www.xiaohongshu.com/explore/{note_id}"
        stale, fresh = "https://cdn.example/stale.mp4", "https://cdn.example/fresh.mp4"
        card = {"note_id": note_id, "type": "video", "video": {"url": stale}}
        web = {"data": {"data": {"items": [{"id": note_id, "note_card": card}]}}}
        app = {"data": {"data": [{"id": note_id, "type": "video", "video": {"url": fresh}}]}}
        with patch.object(xhs, "_request_tikhub", side_effect=[web, web, app]) as request, \
             patch.object(xhs, "_download_video", side_effect=[RuntimeError("stale"), None]) as download, \
             patch.object(xhs.subprocess, "run", side_effect=RuntimeError("stop before ffmpeg")):
            xhs.fetch_metadata(url)
            with self.assertRaisesRegex(RuntimeError, "stop before ffmpeg"):
                xhs.extract_audio(url, Path("."))
        self.assertEqual(request.call_args_list, [call(url, web=True), call(url, web=True), call(url)])
        self.assertEqual(download.call_args_list, [call([stale], Path("video.mp4")),
                                                   call([fresh], Path("video.mp4"))])

    @patch.dict("os.environ", {"TIKHUB_API_KEY": "test-key"})
    def test_retries_id_based_image_400_only_once(self):
        req = httpx.Request("GET", "https://api.tikhub.io/test")
        with patch.object(xhs.httpx, "Client") as client, patch.object(xhs.time, "sleep") as sleep:
            get = client.return_value.__enter__.return_value.get
            get.return_value = httpx.Response(400, request=req)
            with self.assertRaises(httpx.HTTPStatusError):
                xhs._request_tikhub("https://xhslink.cn/o/test", note_id="id")
            self.assertEqual(get.call_count, 2)
            sleep.assert_called_once_with(2)

    def test_metadata_reports_both_statuses_without_sensitive_url(self):
        req = httpx.Request("GET", "https://api.tikhub.io/test?xsec_token=private")
        error = httpx.HTTPStatusError(str(req.url), request=req, response=httpx.Response(400, request=req))
        url = "https://www.xiaohongshu.com/discovery/item/" + "d" * 24
        with patch.object(xhs, "_request_tikhub", side_effect=error):
            with self.assertRaises(xhs.NoteDetailError) as raised:
                xhs.fetch_metadata(url)
        self.assertIn("Web V3：HTTP 400；App V2：HTTP 400", str(raised.exception))
        self.assertNotIn("private", str(raised.exception))

    def test_video_fetches_playback_by_note_id_when_app_share_has_no_media(self):
        url = "https://xhslink.cn/o/test"
        metadata = {"data": {"code": 0, "data": [{"id": "source", "type": "video"}]}}
        play_url = "https://cdn.example/video.mp4"
        video = {"data": {"code": 0, "data": [{
            "id": "source",
            "video_info_v2": {"media": {"stream": {"h264": [{"master_url": play_url}]}}},
        }]}}
        with patch.object(xhs, "_note_id_from_link", return_value=""), \
             patch.object(xhs, "_request_tikhub", side_effect=[metadata, video]) as request, \
             patch.object(xhs, "_download_video") as download, \
             patch.object(xhs.subprocess, "run", side_effect=RuntimeError("stop before ffmpeg")):
            self.assertEqual(xhs.fetch_metadata(url).content_type, "video")
            with self.assertRaisesRegex(RuntimeError, "stop before ffmpeg"):
                xhs.extract_audio(url, Path("."))

        request.assert_called_with(url, note_id="source", video=True)
        self.assertEqual(request.call_count, 2)
        download.assert_called_once_with([play_url], Path("video.mp4"))

    def test_uses_playback_from_share_detail_without_video_detail_request(self):
        url = "https://xhslink.com/o/test"
        master = "https://cdn.example/master.mp4"
        backup = "https://backup.example/video.mp4"
        direct = "https://cdn.example/direct.mp4"
        stream = "https://cdn.example/stream.mp4"
        metadata = {"data": {"code": 0, "data": [{"note_list": [{
            "id": "source",
            "source_note": True,
            "type": "video",
            "video": {
                "master_url": master,
                "video_url": direct,
                "backup_urls": [backup],
                "media_str_json": {"stream": {"h264": [{
                    "master_url": stream,
                    "backup_urls": [backup],
                }]}},
            },
        }]}]}}
        with patch.object(xhs, "_note_id_from_link", return_value=""), \
             patch.object(xhs, "_request_tikhub", return_value=metadata) as request, \
             patch.object(xhs, "_download_video") as download, \
             patch.object(xhs.subprocess, "run", side_effect=RuntimeError("stop before ffmpeg")):
            self.assertEqual(xhs.fetch_metadata(url).work_id, "source")
            with self.assertRaisesRegex(RuntimeError, "stop before ffmpeg"):
                xhs.extract_audio(url, Path("."))

        request.assert_called_once_with(url)
        download.assert_called_once_with([stream, backup, master, direct], Path("video.mp4"))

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
