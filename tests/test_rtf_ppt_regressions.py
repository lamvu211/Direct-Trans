"""RTF uc scope, bullet fonts, PowerPoint unicode paste, replace failures."""

from __future__ import annotations

import ctypes
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

import win32con

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from clipboard_util import CF_RTF, ClipboardUtil, RTFManipulator


def _rtf_body_visible_text(rtf_str: str) -> str:
    fonttbl_start = rtf_str.find(r"{\fonttbl")
    if fonttbl_start == -1:
        return ""
    brace_count = 0
    fonttbl_end = -1
    for i in range(fonttbl_start, len(rtf_str)):
        if rtf_str[i] == "{":
            brace_count += 1
        elif rtf_str[i] == "}":
            brace_count -= 1
            if brace_count == 0:
                fonttbl_end = i + 1
                break
    if fonttbl_end == -1:
        return ""
    header_prefix = rtf_str[:fonttbl_start]
    body = rtf_str[fonttbl_end:]
    uc_fallback = RTFManipulator._default_uc_fallback(header_prefix)
    enc = RTFManipulator._ansicpg_encoding(rtf_str)
    tokens = RTFManipulator._tokenize_rtf(
        body, hex_encoding=enc, initial_uc=uc_fallback
    )
    return "".join(v for t, v in tokens if t == "text")


def _big_fonttbl(min_bytes: int = 2100) -> str:
    chunks = [r"{\fonttbl{\f0 Arial;}"]
    total = len(chunks[0])
    i = 1
    while total < min_bytes:
        entry = rf"{{\f{i} Font{i}Name;}}"
        chunks.append(entry)
        total += len(entry)
        i += 1
    return "".join(chunks) + "}"


class TestRtfUcScope(unittest.TestCase):
    def test_nested_uc0_does_not_change_top_level_uc(self):
        hdr = r"{\rtf1\uc1\ansi{\uc0 nested} }"
        self.assertEqual(RTFManipulator._default_uc_fallback(hdr), 1)

    def test_last_top_level_uc_before_fonttbl(self):
        hdr = r"{\rtf1\uc0 foo \uc2 bar "
        self.assertEqual(RTFManipulator._default_uc_fallback(hdr), 2)

    def test_escape_uc1_vietnamese_no_stray_question(self):
        out = RTFManipulator._escape_rtf_text("Xin chào", uc_fallback=1)
        self.assertNotIn("chà?", out)

    def test_tokenize_respects_body_uc2(self):
        pad = "x" * 2100
        body = pad + r"\uc2 Hello\par"
        toks = RTFManipulator._tokenize_rtf(body, initial_uc=1)
        self.assertTrue(any(t == "text" for t, _ in toks))

    def test_do_rtf_replace_uc1_nested_uc0_header_vietnamese(self):
        nested = r"{\uc0 " + "n" * 1800 + "}"
        original = "Xin chào thế giới"
        escaped = RTFManipulator._escape_rtf_text(original, uc_fallback=1)
        rtf = (
            r"{\rtf1\uc1\ansi\deff0"
            + nested
            + r"{\fonttbl{\f0 Arial;}}"
            + r"\pard\f0 "
            + escaped
            + r"\par}"
        )
        out = RTFManipulator._do_rtf_replace(
            rtf, original, "Arial", original_text=original
        )
        visible = _rtf_body_visible_text(out).strip()
        self.assertEqual(visible, original)
        self.assertNotIn("chà?", visible)

    def test_do_rtf_replace_large_fonttbl_body_uc2_vietnamese(self):
        original = "Xin chào"
        escaped = RTFManipulator._escape_rtf_text(original, uc_fallback=2)
        rtf = (
            r"{\rtf1\ansi"
            + _big_fonttbl()
            + r"\uc2\pard\f0 "
            + escaped
            + r"\par}"
        )
        out = RTFManipulator._do_rtf_replace(
            rtf, original, "Arial", original_text=original
        )
        self.assertEqual(_rtf_body_visible_text(out).strip(), original)

    def test_do_rtf_replace_large_fonttbl_body_uc2_emoji(self):
        original = "Hi \U0001f600 ok"
        escaped = RTFManipulator._escape_rtf_text(original, uc_fallback=2)
        rtf = (
            r"{\rtf1\ansi"
            + _big_fonttbl()
            + r"\uc2\pard\f0 "
            + escaped
            + r"\par}"
        )
        out = RTFManipulator._do_rtf_replace(
            rtf, original, "Arial", original_text=original
        )
        visible = _rtf_body_visible_text(out)
        normalized = visible.encode("utf-16", "surrogatepass").decode("utf-16")
        self.assertEqual(normalized, original)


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

    @patch("clipboard_util.ClipboardUtil._write_clipboard")
    @patch("clipboard_util.ClipboardUtil._read_clipboard", return_value=({}, {}))
    @patch("clipboard_util.ClipboardUtil._copy_selection_to_clipboard")
    @patch("clipboard_util.time.sleep")
    @patch("selection_util.foreground_process_basename", return_value="powerpnt.exe")
    @patch("selection_util.capture_focus_hint", return_value=None)
    @patch("selection_util.capture_selection", return_value=None)
    def test_get_selected_text_fg_process_without_capture(
        self,
        _cap,
        _hint,
        _fg,
        _sleep,
        _copy,
        _read,
        _write,
    ):
        seq = MagicMock(side_effect=[10, 11, 11, 11])
        fake_user32 = MagicMock()
        fake_user32.GetClipboardSequenceNumber = seq
        with patch("clipboard_util.ctypes.windll.user32", fake_user32):
            _read.return_value = ({win32con.CF_UNICODETEXT: "slide"}, {"excel": False})
            _text, _rtf, _hints, state = ClipboardUtil.get_selected_text()
        self.assertIsNotNone(state)
        self.assertEqual(state.get("fg_process"), "powerpnt.exe")
        self.assertEqual(state.get("original_char_count"), len("slide"))

    @patch(
        "clipboard_util.ClipboardUtil._foreground_hwnd_matches",
        return_value=True,
    )
    @patch("clipboard_util.ClipboardUtil._write_clipboard")
    @patch("clipboard_util.ClipboardUtil._read_clipboard", return_value=({}, {}))
    @patch("clipboard_util.time.sleep")
    @patch("input_util.send_ctrl_v_keybd")
    @patch("selection_util.prepare_text_selection_for_paste", return_value="none")
    @patch("selection_util.focus_window_for_paste", return_value=1)
    @patch("selection_util.hwnd_process_basename", return_value="powerpnt.exe")
    @patch(
        "clipboard_util.ClipboardUtil.should_prefer_unicode_paste",
        return_value=True,
    )
    def test_replace_resolves_fg_process_from_target_hwnd(
        self,
        prefer,
        _hwnd,
        _focus,
        _prep,
        _paste,
        _sleep,
        _read,
        _write,
        _fg_match,
    ):
        ClipboardUtil.replace_selected_text(
            "translated",
            b"{\\rtf1 test}",
            "en",
            original_text="orig",
            target_hwnd=0xBEEF,
            selection_state=None,
        )
        self.assertEqual(prefer.call_args.kwargs.get("fg_process"), "powerpnt.exe")


class TestReplaceOmitsRtfOnFailure(unittest.TestCase):
    @patch(
        "clipboard_util.ClipboardUtil._foreground_hwnd_matches",
        return_value=True,
    )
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