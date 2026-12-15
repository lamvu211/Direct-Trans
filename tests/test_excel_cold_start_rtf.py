"""Excel cold-start: skip hung CF_RTF read — item #73."""

from __future__ import annotations

import logging
import os
import sys
import unittest
from unittest.mock import patch

import win32con

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from clipboard_util import CF_RTF, ClipboardUtil


def _enum_side_effect(format_ids: list[int]):
    def _enum(prev: int) -> int:
        if prev == 0:
            return format_ids[0]
        try:
            idx = format_ids.index(prev)
            return format_ids[idx + 1] if idx + 1 < len(format_ids) else 0
        except ValueError:
            return 0

    return _enum


class TestExcelColdStartSkipRtf(unittest.TestCase):
    @patch("win32clipboard.CloseClipboard")
    @patch("win32clipboard.OpenClipboard")
    @patch("win32clipboard.GetClipboardData")
    @patch("win32clipboard.GetClipboardFormatName", return_value="")
    @patch("win32clipboard.EnumClipboardFormats")
    def test_excel_fg_skips_cf_rtf_returns_unicode(
        self, enum_fmt, _name, get_data, _open, _close
    ):
        formats = [CF_RTF, win32con.CF_UNICODETEXT]

        enum_fmt.side_effect = _enum_side_effect(formats)

        def get_data_side_effect(fmt):
            if fmt == CF_RTF:
                raise AssertionError("must not read CF_RTF for Excel cold-start")
            if fmt == win32con.CF_UNICODETEXT:
                return "cell text"
            raise KeyError(fmt)

        get_data.side_effect = get_data_side_effect

        data, hints = ClipboardUtil._read_clipboard(fg_process="excel.exe")
        self.assertEqual(data.get(win32con.CF_UNICODETEXT), "cell text")
        self.assertNotIn(CF_RTF, data)
        get_data.assert_called_once_with(win32con.CF_UNICODETEXT)

    @patch("win32clipboard.CloseClipboard")
    @patch("win32clipboard.OpenClipboard")
    @patch("win32clipboard.GetClipboardData")
    @patch("win32clipboard.GetClipboardFormatName", return_value="Excel Worksheet")
    @patch("win32clipboard.EnumClipboardFormats")
    def test_excel_like_hint_skips_cf_rtf_without_fg(
        self, enum_fmt, _name, get_data, _open, _close
    ):
        formats = [CF_RTF, win32con.CF_UNICODETEXT]
        enum_fmt.side_effect = _enum_side_effect(formats)
        get_data.return_value = "grid"

        data, hints = ClipboardUtil._read_clipboard(fg_process=None)
        self.assertTrue(hints.get("excel"))
        self.assertNotIn(CF_RTF, data)
        get_data.assert_called_once_with(win32con.CF_UNICODETEXT)

    @patch("win32clipboard.CloseClipboard")
    @patch("win32clipboard.OpenClipboard")
    @patch("win32clipboard.GetClipboardData")
    @patch("win32clipboard.GetClipboardFormatName", return_value="")
    @patch("win32clipboard.EnumClipboardFormats")
    def test_winword_still_reads_cf_rtf(self, enum_fmt, _name, get_data, _open, _close):
        formats = [CF_RTF, win32con.CF_UNICODETEXT]
        enum_fmt.side_effect = _enum_side_effect(formats)
        get_data.side_effect = lambda fmt: {
            CF_RTF: b"{\\rtf1 word}",
            win32con.CF_UNICODETEXT: "word plain",
        }[fmt]

        data, _hints = ClipboardUtil._read_clipboard(fg_process="winword.exe")
        self.assertEqual(data.get(CF_RTF), b"{\\rtf1 word}")
        self.assertEqual(get_data.call_count, 2)

    @patch("win32clipboard.CloseClipboard")
    @patch("win32clipboard.OpenClipboard")
    @patch("win32clipboard.GetClipboardData")
    @patch("win32clipboard.GetClipboardFormatName", return_value="Rich Text Format")
    @patch("win32clipboard.EnumClipboardFormats")
    def test_rtf_read_failure_logs_warning_and_falls_back_to_unicode(
        self, enum_fmt, _name, get_data, _open, _close
    ):
        formats = [CF_RTF, win32con.CF_UNICODETEXT]
        enum_fmt.side_effect = _enum_side_effect(formats)

        def get_data_side_effect(fmt):
            if fmt == CF_RTF:
                raise OSError(1460, "timeout")
            return "fallback text"

        get_data.side_effect = get_data_side_effect

        with self.assertLogs("root", level="WARNING") as logs:
            data, _hints = ClipboardUtil._read_clipboard(fg_process="notepad.exe")
        self.assertEqual(data.get(win32con.CF_UNICODETEXT), "fallback text")
        self.assertNotIn(CF_RTF, data)
        joined = "\n".join(logs.output)
        self.assertIn("read failed", joined.lower())
        self.assertIn(str(CF_RTF), joined)


if __name__ == "__main__":
    unittest.main()