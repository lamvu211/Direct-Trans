"""Runtime race fixes — item #82."""

from __future__ import annotations

import os
import sys
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from clipboard_util import ClipboardReplaceError, ClipboardUtil
from main import DirectTransApp
from update_service import UpdateService


class TestHotkeyDebounceLatestWins(unittest.TestCase):
    def test_two_hotkeys_within_debounce_runs_last_config(self):
        app = DirectTransApp.__new__(DirectTransApp)
        app._hotkey_debounce_s = 0.15
        app._hotkey_schedule_lock = threading.Lock()
        app._pending_hotkey = None
        app._pending_hotkey_timer = None
        app._gen_lock = threading.Lock()
        app._current_generation = 0
        app.enabled = True
        app._gui_ready = True
        dispatched: list[dict] = []

        def _capture(config, generation):
            dispatched.append((dict(config), generation))

        with patch.object(DirectTransApp, "_process_translation", side_effect=_capture):
            hk1 = {"target_language_code": "vi", "mode": "popup"}
            hk2 = {"target_language_code": "ja", "mode": "popup"}
            app._on_hotkey(hk1)
            time.sleep(0.1)
            app._on_hotkey(hk2)
            time.sleep(0.25)

        self.assertEqual(len(dispatched), 1)
        self.assertEqual(dispatched[0][0]["target_language_code"], "ja")


class TestReplaceClipboardGuards(unittest.TestCase):
    @patch("clipboard_util.time.sleep")
    @patch("input_util.release_modifier_keys")
    @patch("selection_util.prepare_text_selection_for_paste", return_value="none")
    @patch("selection_util.focus_window_for_paste", return_value=1)
    def test_focus_change_aborts_ctrl_v(self, _focus, _prep, _rel, _sleep):
        user32 = MagicMock()
        user32.GetForegroundWindow.return_value = 0x2000
        user32.GetClipboardSequenceNumber.return_value = 1
        with patch("clipboard_util.ctypes.windll.user32", user32):
            with patch.object(ClipboardUtil, "_write_clipboard", return_value=True):
                with patch("input_util.send_ctrl_v_keybd") as ctrl_v:
                    with patch.object(
                        ClipboardUtil,
                        "_read_clipboard",
                        return_value=({}, {}),
                    ):
                        with self.assertRaises(ClipboardReplaceError) as ctx:
                            ClipboardUtil.replace_selected_text(
                                "hi",
                                None,
                                "vi",
                                target_hwnd=0x1000,
                            )
        self.assertEqual(ctx.exception.code, "FOCUS_LOST")
        ctrl_v.assert_not_called()

    @patch("clipboard_util.time.sleep")
    @patch("input_util.release_modifier_keys")
    @patch("selection_util.prepare_text_selection_for_paste", return_value="none")
    @patch("selection_util.focus_window_for_paste", return_value=0x1000)
    def test_write_failure_aborts_ctrl_v(self, _focus, _prep, _rel, _sleep):
        user32 = MagicMock()
        user32.GetForegroundWindow.return_value = 0x1000
        with patch("clipboard_util.ctypes.windll.user32", user32):
            with patch.object(ClipboardUtil, "_write_clipboard", return_value=False):
                with patch("input_util.send_ctrl_v_keybd") as ctrl_v:
                    with patch.object(
                        ClipboardUtil,
                        "_read_clipboard",
                        return_value=({}, {}),
                    ):
                        with self.assertRaises(ClipboardReplaceError) as ctx:
                            ClipboardUtil.replace_selected_text(
                                "hi",
                                None,
                                "vi",
                                target_hwnd=0x1000,
                            )
        self.assertEqual(ctx.exception.code, "CLIPBOARD_WRITE")
        ctrl_v.assert_not_called()


class TestUpdateDownloadGuards(unittest.TestCase):
    def test_duplicate_download_same_version_rejected(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as td:
            svc = UpdateService(MagicMock(), data_dir=td, current_version="3.1.7")
            started = threading.Event()
            release = threading.Event()
            calls = {"n": 0}

            def worker(_spec):
                calls["n"] += 1
                started.set()
                release.wait(timeout=3)
                return True

            spec = {"version": "3.1.8", "tag": "v3.1.8"}
            with patch.object(svc, "_download_worker", side_effect=worker):
                self.assertTrue(svc.start_download(spec, blocking=False))
                self.assertTrue(started.wait(timeout=2))
                with svc._lock:
                    svc._status.state = "downloading"
                    svc._status.latest_version = "3.1.8"
                self.assertFalse(svc.start_download(spec, blocking=False))
                release.set()
                time.sleep(0.05)
            self.assertEqual(calls["n"], 1)

    def test_check_returns_busy_while_downloading(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            svc = UpdateService(None, data_dir=td)
            with svc._lock:
                svc._status.state = "downloading"
            out = svc.check()
            self.assertEqual(out["status"], "busy")


if __name__ == "__main__":
    unittest.main()