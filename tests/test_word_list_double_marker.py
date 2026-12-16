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