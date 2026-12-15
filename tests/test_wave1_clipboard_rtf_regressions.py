"""Regression tests for Wave 1 clipboard, RTF, input, and selection fixes."""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch, call

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

import ctypes
import win32con

from clipboard_util import ClipboardUtil, RTFManipulator, CF_RTF
from input_util import release_modifier_keys, send_ctrl_chord_keybd, select_backward_characters
from selection_util import capture_selection


class TestRTFParControl(unittest.TestCase):
    def test_paragraph_break_detection(self):
        self.assertTrue(RTFManipulator._is_rtf_paragraph_break("\\par "))
        self.assertTrue(RTFManipulator._is_rtf_paragraph_break("\\line"))
        self.assertFalse(RTFManipulator._is_rtf_paragraph_break("\\pard"))
        self.assertFalse(RTFManipulator._is_rtf_paragraph_break("\\pararsid123"))
        self.assertFalse(RTFManipulator._is_rtf_paragraph_break("\\partightenfactor0"))

    def test_pard_does_not_split_paragraphs_in_replace(self):
        body = r"\f0 Hello\pard world"
        tokens = RTFManipulator._tokenize_rtf(body)
        # _do_rtf_replace grouping: only true \par splits — pard stays in one paragraph
        paragraphs = []
        current = []
        for token_type, token_value in tokens:
            if token_type == "control" and RTFManipulator._is_rtf_paragraph_break(
                token_value
            ):
                paragraphs.append(current)
                current = []
            else:
                current.append((token_type, token_value))
        paragraphs.append(current)
        self.assertEqual(len(paragraphs), 1)


class TestRTFSurrogateEscape(unittest.TestCase):
    def test_emoji_uses_utf16_surrogate_pair(self):
        out = RTFManipulator._escape_rtf_text("😀")
        self.assertIn("\\u", out)
        parts = [p for p in out.split("\\u") if p]
        self.assertEqual(len(parts), 2)
        self.assertTrue(all(p.endswith("?") for p in parts))


class TestRTFUcGroupStack(unittest.TestCase):
    def test_uc_scoped_to_group(self):
        body = r"{\uc2 \u101?\'41x}plain"
        tokens = RTFManipulator._tokenize_rtf(body)
        text = "".join(v for t, v in tokens if t == "text")
        self.assertIn("e", text)
        self.assertIn("plain", text)

    def test_uc_skip_does_not_eat_closing_brace(self):
        body = r"\u65?}"
        tokens = RTFManipulator._tokenize_rtf(body)
        controls = [v for t, v in tokens if t == "control"]
        self.assertIn("}", controls)

    def test_ansicpg_1258_hex_char(self):
        body = r"\ansicpg1258\'fd"
        tokens = RTFManipulator._tokenize_rtf(body)
        text = "".join(v for t, v in tokens if t == "text")
        self.assertTrue(text)


class TestClipboardReadFailure(unittest.TestCase):
    @patch("clipboard_util.win32clipboard.OpenClipboard", side_effect=OSError("locked"))
    def test_read_returns_none_on_lock(self, _open):
        data, hints = ClipboardUtil._read_clipboard()
        self.assertIsNone(data)
        self.assertTrue(hints.get("read_failed"))

    @patch("clipboard_util.win32clipboard.CloseClipboard")
    @patch("clipboard_util.set_clipboard_data_owned")
    @patch("clipboard_util.win32clipboard.EmptyClipboard")
    @patch("clipboard_util.win32clipboard.OpenClipboard")
    def test_write_rtf_appends_nul(self, _open, empty, set_owned, _close):
        raw = b"{\\rtf1 test}"
        ClipboardUtil._write_clipboard({CF_RTF: raw})
        empty.assert_called_once()
        fmt, payload = set_owned.call_args[0]
        self.assertEqual(fmt, CF_RTF)
        self.assertEqual(payload, raw + b"\x00")

    def test_unicode_payload_size_includes_terminator(self):
        text = "Facebook选中文本"
        payload = ClipboardUtil._clipboard_write_payload(win32con.CF_UNICODETEXT, text)
        self.assertEqual(len(payload), (len(text) + 1) * 2)
        self.assertTrue(payload.endswith(b"\x00\x00"))

    @patch("win32_clipboard_alloc.ctypes.memmove")
    @patch("win32_clipboard_alloc._user32")
    @patch("win32_clipboard_alloc._kernel32")
    def test_alloc_frees_on_set_failure(self, k32, u32, _memmove):
        import ctypes
        from win32_clipboard_alloc import set_clipboard_data_owned

        handle = ctypes.c_void_p(0x1000)
        k32.GlobalAlloc.return_value = handle
        k32.GlobalLock.return_value = ctypes.c_void_p(0x2000)
        k32.GlobalUnlock.return_value = 0
        u32.SetClipboardData.return_value = 0
        with self.assertRaises(OSError):
            set_clipboard_data_owned(win32con.CF_UNICODETEXT, b"a\x00")
        k32.GlobalFree.assert_called_once_with(handle)

    def test_slim_backup_drops_ansi_when_unicode_present(self):
        data = {
            win32con.CF_UNICODETEXT: "hello",
            win32con.CF_TEXT: b"hello",
        }
        slim = ClipboardUtil._slim_clipboard_backup(data)
        self.assertIn(win32con.CF_UNICODETEXT, slim)
        self.assertNotIn(win32con.CF_TEXT, slim)

    @patch(
        "clipboard_util.ClipboardUtil._foreground_hwnd_matches",
        return_value=True,
    )
    @patch("clipboard_util.ClipboardUtil._write_clipboard")
    @patch("input_util.send_ctrl_v_keybd")
    @patch("clipboard_util.ClipboardUtil._read_clipboard", return_value=(None, {}))
    def test_replace_skips_restore_when_read_failed(self, _read, _paste, write, _fg):
        ClipboardUtil.replace_selected_text(
            "x", None, "en", original_text="y", target_hwnd=1
        )
        # Paste still writes translated text; restore must be skipped when backup read failed.
        self.assertEqual(write.call_count, 1)


class TestInputModifierRelease(unittest.TestCase):
    @patch("input_util.win32api.keybd_event")
    @patch("input_util.win32api.GetAsyncKeyState", return_value=0)
    def test_release_only_pressed_modifiers(self, _state, keybd):
        release_modifier_keys()
        keybd.assert_not_called()

    @patch("input_util.win32api.keybd_event")
    @patch("input_util.win32api.GetAsyncKeyState")
    def test_ctrl_released_on_chord_finally(self, state, keybd):
        state.side_effect = lambda vk: 0
        send_ctrl_chord_keybd(ord("C"))
        up_calls = [c for c in keybd.call_args_list if c[0][2] & win32con.KEYEVENTF_KEYUP]
        ctrl_ups = [c for c in up_calls if c[0][0] == 0x11]
        self.assertTrue(ctrl_ups)

    @patch("input_util.win32api.keybd_event")
    @patch("input_util.win32api.MapVirtualKey", return_value=1)
    def test_arrow_extended_key(self, _mv, keybd):
        select_backward_characters(1)
        flags_used = {c[0][2] for c in keybd.call_args_list if c[0][0] == 0x25}
        self.assertIn(win32con.KEYEVENTF_EXTENDEDKEY, flags_used)


class TestEmGetSelDword(unittest.TestCase):
    def test_capture_uses_dword_pointers(self):
        with patch("selection_util._foreground_focus_hwnd", return_value=1):
            with patch("selection_util.is_em_edit_hwnd", return_value=True):
                with patch("selection_util.foreground_process_basename", return_value="notepad.exe"):
                    with patch("selection_util._send_message_timeout") as smt:

                        def fake_getsel(hwnd, msg, wparam, lparam):
                            if msg == win32con.EM_GETSEL:
                                ctypes.cast(wparam, ctypes.POINTER(ctypes.c_ulong)).contents.value = 70000
                                ctypes.cast(lparam, ctypes.POINTER(ctypes.c_ulong)).contents.value = 70005
                            return 0

                        smt.side_effect = fake_getsel
                        state = capture_selection(1)
                        self.assertIsNotNone(state)
                        self.assertEqual(state["sel_start"], 70000)
                        self.assertEqual(state["sel_end"], 70005)


class TestFontPerParagraph(unittest.TestCase):
    @patch("font_mapper.FontMapper.get_font", return_value="TargetFont")
    def test_target_font_each_text_paragraph(self, _font):
        rtf = (
            r"{\rtf1\ansi\deff0{\fonttbl{\f0 Arial;}}"
            r"\f0 First\par Second"
            r"}"
        )
        out = RTFManipulator.replace_text_preserve_format(
            rtf.encode("latin-1"),
            "Alpha\nBeta",
            "vi",
            original_text="First\nSecond",
        ).decode("latin-1", errors="replace")
        # Each translated paragraph should switch to the new font index (\f1)
        self.assertGreaterEqual(out.count("\\f1"), 2)


if __name__ == "__main__":
    unittest.main()