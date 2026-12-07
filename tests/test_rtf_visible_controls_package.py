"""RTF visible control words, fcharset, FontMapper, CJK split regressions."""

from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from clipboard_util import RTFManipulator
from font_mapper import FontMapper
from translator import GoogleFreeTranslator
from test_office_clipboard_rtf_regressions import _rtf_body_visible_text


class TestRtfVisibleControls(unittest.TestCase):
    def test_emdash_no_ghost_trailing(self):
        rtf = (
            r"{\rtf1\ansi\deff0{\fonttbl{\f0 Arial;}}\pard\f0 "
            r"DirectTrans \emdash  Practical\par}"
        )
        original = _rtf_body_visible_text(rtf)
        translated = "DirectTrans — Practical Test Suite for Word (.docx)"
        out = RTFManipulator._do_rtf_replace(
            rtf, translated, "Arial", original_text=original, target_lang="en"
        )
        visible = _rtf_body_visible_text(out)
        self.assertEqual(visible.strip(), translated)
        self.assertNotIn(r"\emdash", out)
        self.assertEqual(visible.count("—"), 1)

    def test_mixed_visible_controls_no_ghost(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}\pard\f0 "
            r"A \ldblquote quote\rdblquote \endash x\lquote y\rquote "
            r"\~sp \_ run \- soft\emspace e\enspace n\qmspace q\bullet item\tab t\par}"
        )
        original = _rtf_body_visible_text(rtf)
        translated = "T translated body"
        out = RTFManipulator._do_rtf_replace(
            rtf, translated, "Arial", original_text=original, target_lang="en"
        )
        visible = _rtf_body_visible_text(out)
        self.assertEqual(visible.strip(), translated)
        for w in ("emdash", "ldblquote", "rdblquote", "bullet", "tab"):
            self.assertNotIn("\\" + w, out)

    def test_pntext_listtext_bullet_untouched(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}\pard"
            r"{\pntext\f1\bullet\tab}Level\par"
            r"{\listtext\f1\bullet\tab}Item\par}"
        )
        body = _rtf_body_visible_text(rtf)
        out = RTFManipulator._do_rtf_replace(
            rtf, "L1\nI1", "Arial", original_text=body, target_lang="en"
        )
        self.assertIn(r"\bullet", out)
        self.assertIn(r"\tab", out)
        self.assertIn(r"\f1", out)
        self.assertNotIn(r"\bullet ?", out)

    def test_escape_rtf_text_tab_to_control_word(self):
        self.assertIn(r"\tab ", RTFManipulator._escape_rtf_text("a	b"))



    def test_emspace_leading_preserved_escaped(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}\pard\f0 \emspace Hello\par}"
        )
        original = _rtf_body_visible_text(rtf)
        translated = "World"
        out = RTFManipulator._do_rtf_replace(
            rtf, translated, "Arial", original_text=original, target_lang="en"
        )
        visible = _rtf_body_visible_text(out)
        self.assertEqual(visible, " World")
        self.assertNotIn("?World", visible)
        self.assertIn(r"\u8195?", out)

    def test_tab_leading_preserved_escaped(self):
        rtf = r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}\pard\f0 \tab Hello\par}"
        original = _rtf_body_visible_text(rtf)
        out = RTFManipulator._do_rtf_replace(
            rtf, "World", "Arial", original_text=original, target_lang="en"
        )
        self.assertIn(r"\tab ", out)
        self.assertNotIn("?World", _rtf_body_visible_text(out))
        out.encode("latin-1", errors="strict")

    def test_empty_paragraph_emspace_no_latin1_question(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}\pard\f0 \emspace\par"
            r"\pard\f0 Body\par}"
        )
        original = _rtf_body_visible_text(rtf)
        out = RTFManipulator._do_rtf_replace(
            rtf, "Text", "Arial", original_text=original, target_lang="en"
        )
        out.encode("latin-1", errors="strict")
        self.assertIn(r"\u8195?", out)
        self.assertNotIn(r"\f0 ?\par", out)
        self.assertEqual(_rtf_body_visible_text(out).strip(), "Text")

class TestRtfFcharsetAndAfRewrite(unittest.TestCase):
    def test_fcharset_per_language(self):
        self.assertEqual(RTFManipulator._rtf_fcharset_for_lang("en"), 0)
        self.assertEqual(RTFManipulator._rtf_fcharset_for_lang("vi"), 163)
        self.assertEqual(RTFManipulator._rtf_fcharset_for_lang("ko"), 129)
        self.assertEqual(RTFManipulator._rtf_fcharset_for_lang("zh"), 134)
        self.assertEqual(RTFManipulator._rtf_fcharset_for_lang("zh-CN"), 134)
        self.assertEqual(RTFManipulator._rtf_fcharset_for_lang("zh-TW"), 136)
        self.assertEqual(RTFManipulator._rtf_fcharset_for_lang("ja"), 128)

    def test_dbch_af_and_f_rewritten_not_in_skip(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}{\f1 Malgun Gothic;}}"
            r"\pard\dbch\af1\f1 Hangul\par}"
        )
        original = _rtf_body_visible_text(rtf)
        out = RTFManipulator._do_rtf_replace(
            rtf, "English", "Malgun Gothic", original_text=original, target_lang="ko"
        )
        self.assertIn(r"\fcharset129", out)
        self.assertIn(r"\af2 ", out)
        self.assertIn(r"\f2 ", out)

    def test_skip_group_keeps_original_f(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}\pard"
            r"{\pntext\f1\bullet\tab}Body\par}"
        )
        original = _rtf_body_visible_text(rtf)
        out = RTFManipulator._do_rtf_replace(
            rtf, "B", "Arial", original_text=original, target_lang="en"
        )
        self.assertIn(r"\f1\bullet", out)


class TestFontMapperLocaleFallback(unittest.TestCase):
    def test_locale_codes_resolve_cjk_fonts(self):
        for code in ("zh-CN", "zh-TW", "ko-KR", "ja-JP"):
            font = FontMapper.get_font(code)
            self.assertNotEqual(font, "Segoe UI")
            self.assertTrue(font)


class TestCjkSplitter(unittest.TestCase):
    def test_split_on_cjk_punctuation(self):
        text = "中" * 2000 + "。" + "文" * 2000
        chunks = GoogleFreeTranslator._split_text(text, 3500)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 3500 for c in chunks))


if __name__ == "__main__":
    unittest.main()

