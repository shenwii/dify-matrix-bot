"""Lightweight YAML-based i18n with LANG-driven language selection and English fallback."""

from __future__ import annotations

import logging
import re
import threading
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

LOCALES_DIR = Path(__file__).resolve().parent / "locales"
DEFAULT_LANGUAGE = "en"
SUPPORTED_LANGUAGES = ("en", "zh", "ja")


def resolve_language(lang_env: str | None) -> str:
    """Map a POSIX LANG value (e.g. 'zh_CN.UTF-8', 'ja_JP', 'C.UTF-8') to a supported language code."""
    if not lang_env:
        return DEFAULT_LANGUAGE
    primary = re.split(r"[._@\-]", lang_env.strip().lower(), maxsplit=1)[0]
    return primary if primary in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE


def _flatten(data: Any, prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    if isinstance(data, dict):
        for key, value in data.items():
            full_key = f"{prefix}.{key}" if prefix else str(key)
            flat.update(_flatten(value, full_key))
    elif data is not None:
        flat[prefix] = str(data)
    return flat


def load_locale(language: str) -> dict[str, str]:
    """Load and flatten a locale YAML file into dotted keys; returns {} if the file is missing."""
    path = LOCALES_DIR / f"{language}.yaml"
    if not path.is_file():
        logger.warning("Locale file not found: %s", path)
        return {}
    with path.open("r", encoding="utf-8") as fh:
        return _flatten(yaml.safe_load(fh) or {})


class Translator:
    """Resolve translation keys for the active language, falling back to English, then the key itself."""

    def __init__(self, language: str = DEFAULT_LANGUAGE) -> None:
        self._lock = threading.Lock()
        self._fallback = load_locale(DEFAULT_LANGUAGE)
        self.language = DEFAULT_LANGUAGE
        self._messages = self._fallback
        self.set_language(language)

    def set_language(self, language: str) -> None:
        lang = language if language in SUPPORTED_LANGUAGES else DEFAULT_LANGUAGE
        messages = self._fallback if lang == DEFAULT_LANGUAGE else load_locale(lang)
        with self._lock:
            self.language = lang
            self._messages = messages

    def translate(self, key: str, **kwargs: Any) -> str:
        template = self._messages.get(key) or self._fallback.get(key)
        if template is None:
            logger.warning("Missing translation key: %s", key)
            return key
        if not kwargs:
            return template
        try:
            return template.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            logger.warning("Failed to format translation key %s with %s", key, list(kwargs))
            return template


_translator: Translator | None = None


def get_translator() -> Translator:
    global _translator
    if _translator is None:
        _translator = Translator()
    return _translator


def set_language(language: str) -> None:
    """Switch the process-wide active language."""
    get_translator().set_language(language)


def t(key: str, **kwargs: Any) -> str:
    """Translate a dotted key (e.g. 'chat.conversation_reset_confirmation') with named placeholders."""
    return get_translator().translate(key, **kwargs)
