"""RTF uc scope, bullet fonts, PowerPoint unicode paste, replace failures."""

from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

import win32con

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from clipboard_util import CF_RTF, ClipboardUtil, RTFManipulator


class TestRtfUcScope(unittest.TestCase):
    def test_nested_uc0_does_not_change_top_level_uc(self):
        hdr = r"{\rtf1\uc1\ansi{\uc0 nested} }"
        self.assertEqual(RTFManipulator._default_uc_fallback(hdr), 1)

    def test_escape_uc1_vietnamese_no_stray_question(self):
        out = RTFManipulator._escape_rtf_text("Xin chào", uc_fallback=1)
        self.assertNotIn("chà?", out)

    def test_tokenize_respects_body_uc2(self):
        pad = "x" * 2100
        body = pad + r"\uc2 Hello\par"
        toks = RTFManipulator._tokenize_rtf(body, initial_uc=1)
        self.assertTrue(any(t == "text" for t, _ in toks))


class TestRtfBulletFont(unittest.TestCase):
    def test_pntext_font_not_rewritten(self):
        rtf = (
            r"{\rtf1\ansi\deff0{\fonttbl{\f0 Arial;}{\f1 Symbol;}}"
            r"\pard{\pntext\f1\'b7\tab}Body text\par}"
        ).encode("latin-1")
        out = RTFManipulator.replace_text_preserve_format(
            rtf, "Translated", "en", original_text="Body text"
        ).decode("latin-1", errors="replace")
        self.assertIn(r"\pntext\f1", out)
        self.assertNotIn(r"\pntext\f2", out)


class TestPowerPointUnicode(unittest.TestCase):
    def test_powerpnt_single_line_unicode_only(self):
        self.assertTrue(
            ClipboardUtil.should_prefer_unicode_paste(
                {"excel": False}, "one line", "một dòng", fg_process="POWERPNT.EXE"
            )
        )

    def test_word_single_line_keeps_rtf_path(self):
        self.assertFalse(
            ClipboardUtil.should_prefer_unicode_paste(
                {"excel": False},
                "one line",
                "một dòng",
                original_rtf=b"{\\rtf1 test}",
                fg_process="winword.exe",
            )
        )


class TestReplaceOmitsRtfOnFailure(unittest.TestCase):
    @patch("clipboard_util.ClipboardUtil._write_clipboard")
    @patch("clipboard_util.ClipboardUtil._read_clipboard", return_value=({}, {}))
    @patch("input_util.send_ctrl_v_keybd")
    @patch("clipboard_util.time.sleep")
    def test_no_cf_rtf_when_preserve_fails(self, *_m):
        with patch.object(
            RTFManipulator,
            "try_replace_text_preserve_format",
            return_value=None,
        ):
            ClipboardUtil.replace_selected_text(
                "hi",
                b"{\\rtf1 bad",
                "vi",
                original_text="ho",
                target_hwnd=1,
            )
        args = ClipboardUtil._write_clipboard.call_args_list[0][0][0]
        self.assertNotIn(CF_RTF, args)
        self.assertIn(win32con.CF_UNICODETEXT, args)


if __name__ == "__main__":
    unittest.main()