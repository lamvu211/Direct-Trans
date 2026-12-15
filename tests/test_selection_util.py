import ctypes
import os
import sys
import unittest
from ctypes import wintypes
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from clipboard_util import ClipboardUtil
from win32_user32_hwnd import normalize_hwnd
from selection_util import (
    GUITHREADINFO,
    _foreground_focus_hwnd,
    capture_selection,
    focus_window_for_paste,
    is_em_edit_hwnd,
    is_office_process,
    restore_selection,
    user32,
)


class TestSelectionUtil(unittest.TestCase):
    def test_normalize_hwnd_keeps_full_width_handle(self):
        high = 0xFFFFFFFF80000000
        self.assertEqual(normalize_hwnd(high), high)
        self.assertNotEqual(normalize_hwnd(high), high & 0xFFFFFFFF)

    def test_get_window_thread_process_id_high_hwnd_no_overflow(self):
        pid = wintypes.DWORD(0)
        try:
            user32.GetWindowThreadProcessId(0xFFFFFFFF80000000, ctypes.byref(pid))
        except (OverflowError, ctypes.ArgumentError) as exc:
            self.fail(f"ctypes rejected 64-bit HWND: {exc}")

    def test_foreground_focus_hwnd_high_foreground_handle(self):
        high_fg = 0xFFFFFFFF80000000
        focus_hwnd = 0x20040
        expected_tid = 90210

        def mock_gti(tid, gti_ptr):
            self.assertEqual(tid, expected_tid)
            info = ctypes.cast(gti_ptr, ctypes.POINTER(GUITHREADINFO)).contents
            info.hwndFocus = focus_hwnd
            return 1

        with patch.object(user32, "GetForegroundWindow", return_value=high_fg):
            with patch("selection_util._window_thread_id", return_value=expected_tid) as wtid:
                with patch.object(user32, "GetGUIThreadInfo", side_effect=mock_gti):
                    result = _foreground_focus_hwnd()
            wtid.assert_called_once_with(high_fg)
        self.assertEqual(result, focus_hwnd)

    def test_is_em_edit_hwnd(self):
        with patch("selection_util.win32gui.IsWindow", return_value=True):
            with patch("selection_util.win32gui.GetClassName", return_value="Edit"):
                self.assertTrue(is_em_edit_hwnd(1))
            with patch("selection_util.win32gui.GetClassName", return_value="RichEdit20W"):
                self.assertTrue(is_em_edit_hwnd(1))
            with patch("selection_util.win32gui.GetClassName", return_value="Chrome_RenderWidgetHostHWND"):
                self.assertFalse(is_em_edit_hwnd(1))

    def test_capture_skips_non_edit(self):
        with patch("selection_util._foreground_focus_hwnd", return_value=99):
            with patch("selection_util.is_em_edit_hwnd", return_value=False):
                self.assertIsNone(capture_selection())

    def test_em_edit_excludes_wechat_process(self):
        with patch("selection_util.win32gui.IsWindow", return_value=True):
            with patch("selection_util.win32gui.GetClassName", return_value="Edit"):
                with patch(
                    "selection_util.hwnd_process_basename", return_value="weixin.exe"
                ):
                    self.assertFalse(is_em_edit_hwnd(1))

    def test_is_office_process(self):
        self.assertTrue(is_office_process("excel.exe"))
        self.assertTrue(is_office_process("winword.exe"))
        self.assertTrue(is_office_process("powerpnt.exe"))
        self.assertFalse(is_office_process("notepad.exe"))
        self.assertFalse(is_office_process(None))

    def test_restore_requires_em_flag(self):
        state = {"focus_hwnd": 1, "sel_start": 0, "sel_end": 3}
        self.assertFalse(restore_selection(state))
        state["em_selection"] = True
        with patch("selection_util.is_em_edit_hwnd", return_value=True):
            with patch("selection_util._send_message_timeout", return_value=1) as send:
                self.assertTrue(restore_selection(state))
                send.assert_called_once()

    def test_suspect_stray_c(self):
        self.assertTrue(ClipboardUtil._is_suspect_stray_c_copy("c"))
        self.assertTrue(ClipboardUtil._is_suspect_stray_c_copy("C"))
        self.assertFalse(ClipboardUtil._is_suspect_stray_c_copy("copy"))
        self.assertFalse(ClipboardUtil._is_suspect_stray_c_copy(""))
    def test_prepare_text_selection_for_paste(self):
        from selection_util import prepare_text_selection_for_paste
        self.assertEqual(prepare_text_selection_for_paste(None, 'hello'), 'none')
        state_zalo = {'focus_hwnd': 1, 'em_selection': False, 'fg_process': 'zalo.exe'}
        self.assertEqual(prepare_text_selection_for_paste(state_zalo, 'hello'), 'none')
        state_wechat = {'focus_hwnd': 1, 'em_selection': False, 'fg_process': 'weixin.exe'}
        self.assertEqual(prepare_text_selection_for_paste(state_wechat, 'hello'), 'none')

    def test_focus_window_for_paste_already_foreground_skips_win32_and_sleep(self):
        target = 0x10040
        with patch.object(user32, "GetForegroundWindow", return_value=target):
            with patch("selection_util.win32gui.IsWindow", return_value=True):
                with patch("selection_util.win32gui.IsIconic", return_value=False):
                    with patch.object(user32, "SetForegroundWindow") as sfw:
                        with patch("selection_util.time.sleep") as sleep:
                            with patch(
                                "selection_util._foreground_focus_hwnd", return_value=target
                            ):
                                result = focus_window_for_paste(target)
        sfw.assert_not_called()
        sleep.assert_not_called()
        self.assertEqual(result, target)

    def test_focus_window_for_paste_already_foreground_masks_hwnd_bits(self):
        target = 0xFFFFFFFF80010040
        fg_masked = 0x80010040
        with patch.object(user32, "GetForegroundWindow", return_value=fg_masked):
            with patch("selection_util.win32gui.IsWindow", return_value=True):
                with patch("selection_util.win32gui.IsIconic", return_value=False):
                    with patch.object(user32, "SetForegroundWindow") as sfw:
                        with patch("selection_util.time.sleep") as sleep:
                            with patch(
                                "selection_util._foreground_focus_hwnd", return_value=target
                            ):
                                focus_window_for_paste(target)
        sfw.assert_not_called()
        sleep.assert_not_called()

    def test_focus_window_for_paste_different_foreground_sets_and_sleeps(self):
        target = 0x10040
        with patch.object(user32, "GetForegroundWindow", return_value=0x20040):
            with patch("selection_util.win32gui.IsWindow", return_value=True):
                with patch("selection_util.win32gui.IsIconic", return_value=False):
                    with patch.object(user32, "AllowSetForegroundWindow", return_value=1):
                        with patch.object(user32, "SetForegroundWindow", return_value=1) as sfw:
                            with patch(
                                "selection_util._window_thread_id", return_value=1
                            ):
                                with patch.object(
                                    ctypes.windll.kernel32,
                                    "GetCurrentThreadId",
                                    return_value=1,
                                ):
                                    with patch("selection_util.time.sleep") as sleep:
                                        with patch(
                                            "selection_util._foreground_focus_hwnd",
                                            return_value=target,
                                        ):
                                            focus_window_for_paste(target)
        sfw.assert_called()
        sleep.assert_called_once_with(0.12)

    def test_focus_window_for_paste_iconic_uses_full_path(self):
        target = 0x10040
        with patch.object(user32, "GetForegroundWindow", return_value=target):
            with patch("selection_util.win32gui.IsWindow", return_value=True):
                with patch("selection_util.win32gui.IsIconic", return_value=True):
                    with patch("selection_util.win32gui.ShowWindow") as show:
                        with patch.object(user32, "AllowSetForegroundWindow", return_value=1):
                            with patch.object(
                                user32, "SetForegroundWindow", return_value=1
                            ) as sfw:
                                with patch(
                                    "selection_util._window_thread_id", return_value=1
                                ):
                                    with patch.object(
                                        ctypes.windll.kernel32,
                                        "GetCurrentThreadId",
                                        return_value=1,
                                    ):
                                        with patch("selection_util.time.sleep") as sleep:
                                            with patch(
                                                "selection_util._foreground_focus_hwnd",
                                                return_value=target,
                                            ):
                                                focus_window_for_paste(target)
        show.assert_called_once()
        sfw.assert_called()
        sleep.assert_called_once_with(0.12)

    def test_safe_clipboard_formats(self):
        import win32con
        self.assertTrue(ClipboardUtil._is_safe_clipboard_format(win32con.CF_UNICODETEXT, 'text'))
        self.assertTrue(ClipboardUtil._is_safe_clipboard_format(win32con.CF_TEXT, b'text'))
        # Non-str/bytes like handles must be rejected
        self.assertFalse(ClipboardUtil._is_safe_clipboard_format(12345, 99999))
        self.assertFalse(ClipboardUtil._is_safe_clipboard_format(12345, None))
