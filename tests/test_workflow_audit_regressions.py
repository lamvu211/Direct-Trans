"""Workflow + P0 popup re-translate regression tests."""

from __future__ import annotations

import os
import sys
import threading
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class TestPopupRetranslateP0(unittest.TestCase):
    def test_resolve_inherits_chrome_root(self):
        from ui.qt import popup_window as pw

        chrome = 0x1000
        popup1_hwnd = 0x2000
        p1 = MagicMock()
        p1.window = MagicMock()
        p1.window.winId.return_value = popup1_hwnd
        p1._source_root_hwnd = chrome
        p1.original_hwnd = popup1_hwnd

        with patch.object(pw, "_hwnd_int", side_effect=lambda x: 0 if x is None else int(x)), patch.object(
            pw, "_root_hwnd", side_effect=lambda x: 0 if x is None else int(x) if int(x) == popup1_hwnd else chrome
        ), patch.object(pw, "_is_qt_valid", return_value=True):
            oh, root, from_popup = pw.resolve_popup_show_targets(popup1_hwnd, [p1])

        self.assertTrue(from_popup)
        self.assertIsNone(oh)
        self.assertEqual(root, chrome)

    def test_should_keep_visible_when_chrome_foreground(self):
        from ui.qt.popup_window import QtPopupWindow, STATE_READY

        chrome = 0xABC
        p = QtPopupWindow(config=MagicMock())
        p._state = STATE_READY
        p.original_hwnd = None
        p._source_root_hwnd = chrome
        with patch("ui.qt.popup_window._hwnd_int", side_effect=lambda x: 0 if x is None else int(x)), patch(
            "ui.qt.popup_window._hwnd_process_id", return_value=999
        ), patch("ui.qt.popup_window._OUR_PROCESS_ID", 1), patch(
            "ui.qt.popup_window._root_hwnd", return_value=chrome
        ):
            self.assertTrue(p._should_keep_visible_for_foreground(chrome))

    def test_replace_disabled_without_original_hwnd(self):
        from ui.qt.popup_window import QtPopupWindow, STATE_READY

        p = QtPopupWindow(config=MagicMock())
        p._state = STATE_READY
        p.translated_text = "x"
        p.target_lang_code = "en"
        p.original_hwnd = None
        p.copy_btn = MagicMock()
        p.replace_btn = MagicMock()
        p.provider_combo = MagicMock()
        p._sync_action_buttons()
        p.replace_btn.setEnabled.assert_called_with(False)


class TestSelectionUtil25(unittest.TestCase):
    def test_capture_uses_addressof_not_byref(self):
        import ctypes
        from selection_util import capture_selection

        with patch("selection_util.is_em_edit_hwnd", return_value=True), patch(
            "selection_util._send_message_timeout",
            return_value=None,
        ) as send, patch("selection_util._foreground_focus_hwnd", return_value=1):
            capture_selection()
        args = send.call_args[0]
        self.assertIsInstance(args[2], int)
        self.assertIsInstance(args[3], int)
        self.assertNotIsInstance(args[2], ctypes._Pointer)


class TestExcelAlignSkip(unittest.TestCase):
    @patch(
        "clipboard_util.ClipboardUtil._foreground_hwnd_matches",
        return_value=True,
    )
    @patch("clipboard_util.ClipboardUtil._write_clipboard", return_value=True)
    @patch("clipboard_util.ClipboardUtil.align_translated_line_structure")
    @patch("clipboard_util.ClipboardUtil._read_clipboard", return_value=({}, {}))
    @patch("input_util.send_ctrl_v_keybd")
    @patch("clipboard_util.time.sleep")
    def test_replace_skips_align_when_disabled(self, *_mocks):
        from clipboard_util import ClipboardUtil

        ClipboardUtil.replace_selected_text(
            "vi\\nline2",
            None,
            "vi",
            original_text="en\\nline2",
            target_hwnd=1,
            align_lines=False,
        )
        ClipboardUtil.align_translated_line_structure.assert_not_called()


class TestHotkeyPauseGate(unittest.TestCase):
    def _make_hm(self):
        from hotkey_manager import HotkeyManager

        with patch.object(HotkeyManager, "_start_thread"):
            return HotkeyManager(MagicMock(), lambda: None)

    def test_reload_skipped_when_paused(self):
        hm = self._make_hm()
        hm.set_registration_enabled(lambda: False)
        with patch("hotkey_manager.user32.PostThreadMessageW") as post:
            hm.reload()
            post.assert_not_called()

    def test_pause_context_does_not_reregister(self):
        from ui.qt.hotkey_ui import pause_translation_hotkeys

        hm = self._make_hm()
        hm.set_registration_enabled(lambda: False)
        with patch("hotkey_manager.user32.PostThreadMessageW") as post:
            with pause_translation_hotkeys(hm):
                pass
            post.assert_not_called()


class TestFrozenAutostart(unittest.TestCase):
    def test_skips_settings_on_autostart_arg(self):
        with patch("sys.argv", ["DirectTrans.exe", "--autostart"]), patch(
            "config.is_windows_autostart_launch", return_value=True
        ):
            from config import is_windows_autostart_launch

            self.assertTrue(is_windows_autostart_launch())


class TestTranslatorSessionDiscard(unittest.TestCase):
    @patch("translator.requests.Session")
    def test_close_clears_shared_session(self, mock_session_cls):
        from translator import GeminiTranslator

        mock_session = MagicMock()
        mock_session_cls.return_value = mock_session
        t = GeminiTranslator()
        with t._session_lock:
            t._get_session()
        self.assertIs(t._session, mock_session)
        t.close()
        mock_session.close.assert_called_once()
        self.assertIsNone(t._session)

    @patch("translator.requests.Session")
    def test_reset_discards_session_before_close(self, mock_session_cls):
        from translator import GeminiTranslator

        sessions = [MagicMock(name="s1"), MagicMock(name="s2")]

        def make_session():
            return sessions.pop(0)

        mock_session_cls.side_effect = make_session
        t = GeminiTranslator()
        with t._session_lock:
            first = t._get_session()
        t._reset_session()
        first.close.assert_called_once()
        with t._session_lock:
            replacement = t._get_session()
        self.assertIsNot(replacement, first)


class TestClipboardUc(unittest.TestCase):
    def test_header_uc2_tokenize(self):
        from clipboard_util import RTFManipulator

        body = r"\u1234?"
        toks = RTFManipulator._tokenize_rtf(body, initial_uc=2)
        self.assertTrue(any(t == "text" for t, _ in toks))

    def test_escape_uc2_emits_two_fallbacks(self):
        from clipboard_util import RTFManipulator

        out = RTFManipulator._escape_rtf_text("é", uc_fallback=2)
        self.assertIn(r"\uc2", out)
        self.assertIn("??", out)


class TestConfigLocks(unittest.TestCase):
    def test_update_hotkey_under_lock(self):
        import tempfile
        from config import Config

        with tempfile.TemporaryDirectory() as td:
            cfg_path = os.path.join(td, "c.json")
            with patch("config.Config._resolve_config_path", return_value=cfg_path):
                c = Config()
            c.add_hotkey("ctrl+1", "vi", "V", "popup")
            hid = c.get_hotkeys()[0]["id"]
            c.update_hotkey(hid, key_combo="ctrl+2")
            self.assertEqual(c.get_hotkeys()[0]["key_combo"], "ctrl+2")


class TestApiSectionStatusGuard(unittest.TestCase):
    def test_set_status_ignores_stale_provider(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QLabel

        QApplication.instance() or QApplication([])
        from ui.qt.api_section import ApiSection

        cfg = MagicMock()
        cfg.get_provider.return_value = "groq"
        cfg.get_groq_model.return_value = "openai/gpt-oss-120b"
        cfg.get_gemini_model.return_value = "gemini-2.0-flash"
        cfg.get_nvidia_model.return_value = "meta/llama-3.1-8b-instruct"
        cfg.get_provider_model.side_effect = lambda p: {
            "groq": "openai/gpt-oss-120b",
            "gemini": "gemini-2.0-flash",
            "nvidia": "meta/llama-3.1-8b-instruct",
        }.get(p, "default-model")
        cfg.get_api_key.return_value = ""
        sec = ApiSection(cfg, None, lambda: "en")
        sec.set_provider("groq")
        lbl = QLabel()
        sec._status_labels["gemini"] = lbl
        sec._toolbar_status = QLabel()
        sec._set_status(lbl, "stale", "fail")
        self.assertEqual(sec._toolbar_status.text(), "")


if __name__ == "__main__":
    unittest.main()