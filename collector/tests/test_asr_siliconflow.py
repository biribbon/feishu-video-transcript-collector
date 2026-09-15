import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from src import transcriber as t


class SiliconFlowASRTests(unittest.TestCase):
    def test_upload_retry_rewinds_and_preserves_text(self):
        request = httpx.Request("POST", "https://api.siliconflow.cn/v1/audio/transcriptions")
        bodies = []
        def post(url, **kwargs):
            bodies.append(kwargs["files"]["file"][1].read())
            self.assertEqual(kwargs["data"]["model"], "XingChenAGI/XingChenASR-V3.2-Ultra")
            if len(bodies) == 1:
                return httpx.Response(503, request=request)
            return httpx.Response(200, request=request, json={"text": "原文100元！"})
        with tempfile.TemporaryDirectory() as folder:
            audio = Path(folder) / "audio.mp3"
            audio.write_bytes(b"test-audio")
            with patch.object(t, "ASR_MODEL", "XingChenAGI/XingChenASR-V3.2-Ultra"), \
                    patch.object(t.httpx, "post", side_effect=post), patch.object(t.time, "sleep") as sleep:
                self.assertEqual(t._transcribe_siliconflow(audio, "test-key"), "原文100元！")
                sleep.assert_called_once_with(2)
        self.assertEqual(bodies, [b"test-audio", b"test-audio"])

    def test_invalid_credentials_not_retried(self):
        request = httpx.Request("POST", "https://api.siliconflow.cn/v1/audio/transcriptions")
        with tempfile.TemporaryDirectory() as folder:
            audio = Path(folder) / "audio.mp3"
            audio.write_bytes(b"test")
            with patch.object(t.httpx, "post", return_value=httpx.Response(401, request=request)) as post:
                with self.assertRaisesRegex(RuntimeError, "401"):
                    t._transcribe_siliconflow(audio, "test-key")
                self.assertEqual(post.call_count, 1)
