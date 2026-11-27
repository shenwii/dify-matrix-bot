"""Async client for OpenAI-compatible speech-to-text (POST {base_url}/audio/transcriptions)."""

from __future__ import annotations

import json
import mimetypes
import os

import httpx

_MIME_EXTENSION_OVERRIDES = {
    "audio/ogg": ".ogg",
    "audio/opus": ".ogg",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/aac": ".m4a",
    "audio/webm": ".webm",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/wave": ".wav",
    "audio/flac": ".flac",
    "audio/x-flac": ".flac",
}

_SUPPORTED_EXTENSIONS = {".ogg", ".oga", ".mp3", ".mp4", ".mpeg", ".mpga", ".m4a", ".webm", ".wav", ".flac"}


class SttError(RuntimeError):
    """Raised when the speech-to-text service returns an error."""


def guess_audio_filename(body: str | None, mimetype: str | None) -> str:
    """Pick an upload filename with an extension the STT service can use to detect the audio format."""
    candidate = os.path.basename((body or "").strip())
    ext = os.path.splitext(candidate)[1].lower()
    if ext in _SUPPORTED_EXTENSIONS:
        return candidate
    clean_mime = (mimetype or "").split(";", 1)[0].strip().lower()
    ext = _MIME_EXTENSION_OVERRIDES.get(clean_mime) or mimetypes.guess_extension(clean_mime) or ".ogg"
    return f"voice{ext}"


class SttClient:
    """Minimal OpenAI-compatible transcription client (works with OpenAI, Groq, faster-whisper servers, etc.)."""

    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        model: str = "whisper-1",
        language: str = "",
        timeout_seconds: float = 60.0,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/audio/transcriptions"
        self._api_key = api_key
        self._model = model
        self._language = language
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(timeout_seconds, connect=15.0))

    async def close(self) -> None:
        await self._client.aclose()

    async def transcribe(self, audio: bytes, filename: str, mimetype: str = "") -> str:
        """Upload audio bytes and return the recognized text (stripped)."""
        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        data = {"model": self._model, "response_format": "json"}
        if self._language:
            data["language"] = self._language
        files = {"file": (filename, audio, mimetype or "application/octet-stream")}

        resp = await self._client.post(self._url, headers=headers, data=data, files=files)
        if resp.status_code >= 400:
            raise SttError(f"STT API error ({resp.status_code}): {resp.text[:500]}")
        return parse_transcription_response(resp.text)


def parse_transcription_response(raw: str) -> str:
    """Extract text from a JSON ({"text": ...}) or plain-text transcription response."""
    raw = raw or ""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return raw.strip()
    if isinstance(payload, dict):
        return str(payload.get("text") or "").strip()
    if isinstance(payload, str):
        return payload.strip()
    return ""
