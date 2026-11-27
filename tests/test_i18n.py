"""Unit tests for YAML-based i18n, LANG resolution, and locale key parity."""

from __future__ import annotations

import unittest

from app.i18n import (
    DEFAULT_LANGUAGE,
    SUPPORTED_LANGUAGES,
    Translator,
    load_locale,
    resolve_language,
    set_language,
    t,
)


class TestI18n(unittest.TestCase):
    def tearDown(self) -> None:
        set_language(DEFAULT_LANGUAGE)

    def test_resolve_language_from_lang_env(self) -> None:
        self.assertEqual(resolve_language(None), "en")
        self.assertEqual(resolve_language(""), "en")
        self.assertEqual(resolve_language("C.UTF-8"), "en")
        self.assertEqual(resolve_language("en_US.UTF-8"), "en")
        self.assertEqual(resolve_language("zh_CN.UTF-8"), "zh")
        self.assertEqual(resolve_language("zh-TW"), "zh")
        self.assertEqual(resolve_language("ja_JP.UTF-8"), "ja")
        self.assertEqual(resolve_language("fr_FR.UTF-8"), "en")

    def test_all_locales_have_matching_keys(self) -> None:
        en_keys = set(load_locale("en").keys())
        self.assertTrue(en_keys)
        for lang in SUPPORTED_LANGUAGES:
            self.assertEqual(set(load_locale(lang).keys()), en_keys, f"Key mismatch in {lang}.yaml")

    def test_translate_and_english_fallback(self) -> None:
        tr = Translator("zh")
        self.assertIn("Alice", tr.translate("voice.transcription_reply_title", sender_name="Alice"))
        self.assertEqual(tr.translate("nonexistent.key"), "nonexistent.key")

        tr.set_language("ja")
        self.assertIn("Alice", tr.translate("voice.transcription_reply_title", sender_name="Alice"))

        set_language("en")
        self.assertIn("Voice transcription", t("voice.transcription_reply_title", sender_name="Alice"))


if __name__ == "__main__":
    unittest.main()
