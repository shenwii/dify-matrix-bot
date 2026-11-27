"""Unit tests for the OpenAI-compatible STT client."""

from __future__ import annotations

import asyncio
import types
import unittest

from tests._stubs import ensure_httpx_stub

ensure_httpx_stub()

from app.stt_client import (
    SttClient,
    SttError,
    guess_audio_filename,
    parse_transcription_response,
)


class TestSttClient(unittest.TestCase):
    def test_guess_audio_filename(self) -> None:
        self.assertEqual(guess_audio_filename("message.ogg", "audio/ogg"), "message.ogg")
        self.assertEqual(guess_audio_filename("Voice message", "audio/ogg; codecs=opus"), "voice.ogg")
        self.assertEqual(guess_audio_filename("", "audio/mp4"), "voice.m4a")
        self.assertEqual(guess_audio_filename("", ""), "voice.ogg")

    def test_parse_transcription_response(self) -> None:
        self.assertEqual(parse_transcription_response('{"text": " hello world "}'), "hello world")
        self.assertEqual(parse_transcription_response("  plain transcript  "), "plain transcript")

    def test_transcribe_success_and_error(self) -> None:
        client = SttClient(
            base_url="https://stt.example.org/v1/",
            api_key="sk-test",
            model="whisper-1",
            language="zh",
        )
        captured: dict = {}

        async def _ok_post(url, headers=None, data=None, files=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["data"] = data
            captured["files"] = files
            return types.SimpleNamespace(status_code=200, text='{"text": "你好世界"}')

        client._client.post = _ok_post  # type: ignore[attr-defined]
        result = asyncio.run(client.transcribe(b"RIFF...", "voice.ogg", "audio/ogg"))
        self.assertEqual(result, "你好世界")
        self.assertEqual(captured["url"], "https://stt.example.org/v1/audio/transcriptions")
        self.assertEqual(captured["headers"], {"Authorization": "Bearer sk-test"})
        self.assertEqual(captured["data"], {"model": "whisper-1", "response_format": "json", "language": "zh"})

        async def _err_post(url, headers=None, data=None, files=None):
            return types.SimpleNamespace(status_code=500, text="Internal error")

        client._client.post = _err_post  # type: ignore[attr-defined]
        with self.assertRaises(SttError):
            asyncio.run(client.transcribe(b"RIFF...", "voice.ogg", "audio/ogg"))


if __name__ == "__main__":
    unittest.main()
