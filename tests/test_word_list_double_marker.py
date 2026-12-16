"""Word list items: avoid double bullet/number after Replace — item #89."""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from clipboard_util import RTFManipulator
from test_rtf_visible_controls_package import _rtf_body_visible_text


class TestWordListMarkerStrip(unittest.TestCase):
    def test_list_paragraph_strips_bullet_from_translation(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}"
            r"\pard{\listtext\f1\bullet\tab}Check that\par}"
        )
        out = RTFManipulator._do_rtf_replace(
            rtf,
            "• Kiểm tra điều đó",
            "Arial",
            original_text="Check that",
            target_lang="vi",
            strip_word_list_markers=True,
        )
        visible = _rtf_body_visible_text(out).strip()
        self.assertEqual(visible, "Kiểm tra điều đó")
        self.assertIn(r"\bullet", out)

    def test_list_paragraph_strips_number_from_translation(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}"
            r"\pard{\listtext\f1 1.\tab}Verify setup\par}"
        )
        out = RTFManipulator._do_rtf_replace(
            rtf,
            "1. Verify translated",
            "Arial",
            original_text="Verify setup",
            target_lang="en",
            strip_word_list_markers=True,
        )
        body_after_marker = out.split(r"\tab}", 1)[-1]
        self.assertIn(r"\f1 Verify translated", body_after_marker)
        self.assertNotIn("1. Verify", body_after_marker)

    def test_plain_paragraph_keeps_leading_number(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}"
            r"\pard\f0 1. Introduction\par}"
        )
        out = RTFManipulator._do_rtf_replace(
            rtf,
            "1. Giới thiệu",
            "Arial",
            original_text="1. Introduction",
            target_lang="vi",
            strip_word_list_markers=True,
        )
        visible = _rtf_body_visible_text(out).strip()
        self.assertEqual(visible, "1. Giới thiệu")

    def test_three_line_list_without_trailing_par_on_last(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}"
            r"\pard{\listtext\f1\bullet\tab}Line1\par"
            r"\pard{\listtext\f1\bullet\tab}Line2\par"
            r"\pard{\listtext\f1\bullet\tab}Line3"
            r"}"
        )
        out = RTFManipulator._do_rtf_replace(
            rtf,
            "L1\nL2\n•\tL3",
            "Arial",
            original_text="Line1\nLine2\n•\tLine3",
            target_lang="en",
            strip_word_list_markers=True,
        )
        tail = out.split(r"Line2\par", 1)[-1]
        self.assertIn(r"\f1 L3", tail)
        self.assertNotRegex(tail, r"\\f\d+\s+•")

    def test_tail_paragraph_literal_bullet_tab_without_listtext(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}"
            r"\pard{\listtext\f1\bullet\tab}Line1\par"
            r"\pard{\listtext\f1\bullet\tab}Line2\par"
            r"\pard\f0 \bullet\tab Line3"
            r"}"
        )
        out = RTFManipulator._do_rtf_replace(
            rtf,
            "L1\nL2\n•\tL3",
            "Arial",
            original_text="Line1\nLine2\n•\tLine3",
            target_lang="en",
            strip_word_list_markers=True,
        )
        tail = out.rsplit(r"\bullet", 1)[-1]
        self.assertIn(r"\f1 L3", out)
        self.assertNotIn(r"\bullet\tab }\f1", out)
        self.assertNotIn(r"\bullet\tab \f1 L3", out)

    def test_tail_paragraph_literal_number_tab_without_listtext(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}"
            r"\pard{\listtext\f1 1.\tab}One\par"
            r"\pard{\listtext\f1 2.\tab}Two\par"
            r"\pard\f0 3.\tab Three"
            r"}"
        )
        out = RTFManipulator._do_rtf_replace(
            rtf,
            "A\nB\n3.\tC",
            "Arial",
            original_text="One\nTwo\n3.\tThree",
            target_lang="en",
            strip_word_list_markers=True,
        )
        self.assertIn(r"\f1 C", out)
        self.assertNotRegex(out, r"\\f\d+\s+3\.\s*\\tab\s*\\f\d+\s+C")

    def test_tail_plain_rtf_strips_when_original_plain_has_tab_marker(self):
        """QA case: RTF tail has no pntext; CF_UNICODETEXT line still has bullet+tab."""
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}"
            r"\pard{\pntext\f1\bullet\tab}The quick brown fox\par"
            r"\pard{\pntext\f1\bullet\tab}Today is sunny\par"
            r"\pard\f0 Translation should keep each bullet once."
            r"}"
        )
        orig = (
            "•\tThe quick brown fox\n"
            "•\tToday is sunny\n"
            "•\tTranslation should keep each bullet once."
        )
        trans = (
            "•\tQuick\n"
            "•\tSunny day\n"
            "•\tKeep one bullet per line"
        )
        out = RTFManipulator._do_rtf_replace(
            rtf,
            trans,
            "Arial",
            original_text=orig,
            target_lang="en",
            strip_word_list_markers=True,
        )
        tail = out.split(r"Today is sunny\par", 1)[-1]
        self.assertIn(r"\f1 Keep one bullet per line", tail)
        self.assertNotRegex(tail, r"\\f\d+\s+•")

    def test_tail_numbered_plain_rtf_strips_from_original_plain(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}"
            r"\pard{\pntext\f1 1.\tab}One\par"
            r"\pard{\pntext\f1 2.\tab}Two\par"
            r"\pard\f0 Three"
            r"}"
        )
        orig = "1.\tOne\n2.\tTwo\n3.\tThree"
        trans = "1.\tA\n2.\tB\n3.\tC"
        out = RTFManipulator._do_rtf_replace(
            rtf,
            trans,
            "Arial",
            original_text=orig,
            target_lang="en",
            strip_word_list_markers=True,
        )
        self.assertIn(r"\f1 C", out)
        self.assertNotRegex(out, r"\\f\d+\s+3\.")

    def test_strip_disabled_preserves_marker(self):
        rtf = (
            r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}"
            r"\pard{\listtext\f1\bullet\tab}Item\par}"
        )
        out = RTFManipulator._do_rtf_replace(
            rtf,
            "• Mục",
            "Arial",
            original_text="Item",
            target_lang="vi",
            strip_word_list_markers=False,
        )
        visible = _rtf_body_visible_text(out).strip()
        self.assertIn("•", visible)


if __name__ == "__main__":
    unittest.main()