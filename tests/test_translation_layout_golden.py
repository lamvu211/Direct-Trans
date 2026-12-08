"""Golden harness for translation-layout (L3–L5, truncated meta)."""

import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from clipboard_util import ClipboardUtil
from translation.layout import finalize_translation_output
from translation.parsed import (
    clean_parsed,
    parse_anthropic_messages,
    parse_gemini_response,
    parse_openai_chat_completion,
    require_non_empty,
)
from ui.qt.popup_window import QtPopupWindow, STATE_READY

_FIXTURES_DIR = os.path.join(
    os.path.dirname(__file__), "..", "fixtures", "translation_layout"
)


def _load_fixture(name: str) -> dict:
    path = os.path.join(_FIXTURES_DIR, name)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _parse_mock(fixture: dict):
    parser = fixture.get("parser", "openai_chat")
    data = fixture["mock_response"]
    if parser == "openai_chat":
        parsed = parse_openai_chat_completion(
            data,
            "Test",
            ignore_reasoning_content=fixture.get("ignore_reasoning_content", False),
        )
    elif parser == "anthropic":
        parsed = parse_anthropic_messages(data, "Test")
    elif parser == "gemini":
        parsed = parse_gemini_response(data)
    else:
        raise ValueError(f"unknown parser {parser}")
    return require_non_empty(clean_parsed(parsed), "Test")


class TestTranslationLayoutGolden(unittest.TestCase):
    def test_multiline_blank_paragraph(self):
        fx = _load_fixture("multiline_blank_paragraph.json")
        parsed = _parse_mock(fx)
        text, *_ = finalize_translation_output(
            fx["source_text"],
            text=parsed.text,
            provider="groq",
            truncated=parsed.meta.truncated,
            preserve_excel_layout=fx.get("preserve_excel", False),
        )
        self.assertEqual(text.split("\n"), fx["expected_l5_lines"])

    def test_groq_merged_lines_l5_heal(self):
        fx = _load_fixture("groq_merged_lines.json")
        parsed = _parse_mock(fx)
        text, _, layout_mismatch, warnings = finalize_translation_output(
            fx["source_text"],
            text=parsed.text,
            provider="groq",
            truncated=parsed.meta.truncated,
            preserve_excel_layout=False,
        )
        lines = text.split("\n")
        self.assertEqual(len(lines), fx["expected_l5_line_count"])
        if fx.get("expect_all_lines_nonempty"):
            self.assertTrue(all(line.strip() for line in lines))
        self.assertTrue(layout_mismatch)
        self.assertTrue(any("sentence-aware" in w.lower() for w in warnings))

    def test_excel_quoted_tsv(self):
        fx = _load_fixture("excel_quoted_tsv.json")
        parsed = _parse_mock(fx)
        text, *_ = finalize_translation_output(
            fx["source_text"],
            text=parsed.text,
            provider="openai",
            truncated=False,
            preserve_excel_layout=True,
        )
        self.assertEqual(text, fx["expected_l5_text"])

    def test_popup_truncated_partial_meta(self):
        fx = _load_fixture("popup_truncated_partial.json")
        parsed = _parse_mock(fx)
        self.assertTrue(parsed.meta.truncated)
        self.assertEqual(parsed.text, fx["expected_text"])

    def test_parser_no_reasoning_in_text(self):
        fx = _load_fixture("parser_no_reasoning_in_text.json")
        for case in fx["cases"]:
            parsed = _parse_mock(case)
            cleaned = clean_parsed(parsed)
            self.assertEqual(cleaned.text, case["expected_text"])
            self.assertNotIn("thinking", cleaned.text.lower())

    def test_popup_replace_disabled_when_truncated(self):
        popup = QtPopupWindow(config=None)
        popup.translated_text = "partial"
        popup.target_lang_code = "vi"
        popup.original_hwnd = 1
        popup._state = STATE_READY
        popup._truncated = True
        popup.copy_btn = mock.MagicMock()
        popup.replace_btn = mock.MagicMock()
        popup._sync_action_buttons()
        popup.copy_btn.setEnabled.assert_called_with(True)
        popup.replace_btn.setEnabled.assert_called_with(False)


class TestLineStructureGroqHeal(unittest.TestCase):
    def test_align_splits_five_merged_sentences(self):
        original = (
            "Line one.\nLine two.\nLine three.\nLine four.\nLine five."
        )
        translated = (
            "Dòng một. Dòng hai. Dòng ba. Dòng bốn. Dòng năm."
        )
        out = ClipboardUtil.align_translated_line_structure(original, translated)
        lines = out.split("\n")
        self.assertEqual(len(lines), 5)
        self.assertTrue(all(line.strip() for line in lines))


if __name__ == "__main__":
    unittest.main()