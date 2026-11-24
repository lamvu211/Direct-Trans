"""Pre-merge regressions: popup alternation, splash, api test, RTF uc."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestPopupAlternateReplace(unittest.TestCase):
    def test_same_chrome_hwnd_not_treated_as_from_popup(self):
        from ui.qt import popup_window as pw

        chrome = 0x5000
        p1 = MagicMock()
        p1.window = None
        p1.original_hwnd = chrome
        p1._source_root_hwnd = chrome

        with patch.object(pw, "_popup_window_hwnd", return_value=None):
            oh, root, from_popup = pw.resolve_popup_show_targets(chrome, [p1])

        self.assertFalse(from_popup)
        self.assertEqual(oh, chrome)

    def test_replace_enabled_after_consecutive_chrome(self):
        from ui.qt import popup_window as pw
        from ui.qt.popup_window import QtPopupWindow, STATE_READY

        chrome = 0x5000
        p1 = MagicMock()
        p1.window = None
        p1.original_hwnd = chrome
        p1._source_root_hwnd = chrome

        with patch.object(pw, "_popup_window_hwnd", return_value=None):
            oh, _root, from_popup = pw.resolve_popup_show_targets(chrome, [p1])
        self.assertFalse(from_popup)

        popup = QtPopupWindow(config=MagicMock())
        popup._state = STATE_READY
        popup.translated_text = "hi"
        popup.target_lang_code = "en"
        popup.original_hwnd = oh
        popup.copy_btn = MagicMock()
        popup.replace_btn = MagicMock()
        popup.provider_combo = MagicMock()
        popup._sync_action_buttons()
        popup.replace_btn.setEnabled.assert_called_with(True)


class TestBootstrapAutostart(unittest.TestCase):
    def test_bootstrap_skips_splash_when_autostart_arg(self):
        text = (REPO_ROOT / "src/bootstrap.py").read_text(encoding="utf-8")
        self.assertIn("WINDOWS_AUTOSTART_ARG not in sys.argv", text)

    def test_main_dismisses_splash_when_no_settings_startup(self):
        text = (REPO_ROOT / "src/main.py").read_text(encoding="utf-8")
        self.assertIn("else:\n            self._dismiss_startup_splash()", text)


class TestApiTestProviderSwitch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._cfg_path = os.path.join(self._tmp.name, "config.json")
        self._patch = patch("config.Config._resolve_config_path", return_value=self._cfg_path)
        self._patch.start()
        from config import Config

        self.config = Config()

    def tearDown(self):
        self._patch.stop()
        self._tmp.cleanup()

    def test_stale_test_reenables_ui_without_touching_active_toolbar(self):
        from constants import PROVIDER_GEMINI, PROVIDER_GROQ
        from ui.qt.api_section import ApiSection
        from ui.qt.dispatch import set_qt_application

        set_qt_application(self.app)
        sec = ApiSection(self.config, None, lambda: "en")
        sec.set_provider(PROVIDER_GEMINI)
        gemini_status = sec._status_labels[PROVIDER_GEMINI]
        sec._toolbar_status.setText("groq-toolbar-idle")
        run_id = sec._test_generation = 1
        provider = PROVIDER_GEMINI
        combo = sec._model_combos[PROVIDER_GEMINI]
        combo.setEnabled(False)
        sec._toolbar_test.setEnabled(False)

        def _finish_ui(message: str, kind: str | None) -> None:
            if run_id != sec._test_generation:
                return
            sec._set_status(gemini_status, message, kind)
            combo.setEnabled(True)
            sec._toolbar_test.setEnabled(True)
            if provider == sec._active_provider():
                sec._sync_toolbar_status_from(gemini_status)

        sec.set_provider(PROVIDER_GROQ)
        sec._toolbar_status.setText("groq-toolbar-idle")
        _finish_ui("done", "pass")
        self.assertTrue(combo.isEnabled())
        self.assertTrue(sec._toolbar_test.isEnabled())
        self.assertEqual(sec._toolbar_status.text(), "groq-toolbar-idle")


class TestRtfUcEscape(unittest.TestCase):
    def test_uc0_vietnamese_no_stray_question(self):
        from clipboard_util import RTFManipulator

        out = RTFManipulator._escape_rtf_text("à", uc_fallback=0)
        self.assertNotIn("?", out)
        self.assertIn("\\u", out)

    def test_uc2_emoji_surrogate_pair(self):
        from clipboard_util import RTFManipulator

        out = RTFManipulator._escape_rtf_text("😀", uc_fallback=2)
        self.assertIn("\\uc2", out)
        self.assertEqual(out.count("?"), 4)

    def test_ansicpg_static_on_class_and_instance(self):
        from clipboard_util import RTFManipulator

        enc = RTFManipulator._ansicpg_encoding(r"\\ansicpg936")
        self.assertEqual(enc, "gbk")
        inst = RTFManipulator()
        self.assertEqual(inst._ansicpg_encoding(r"\\ansicpg1252"), "cp1252")


if __name__ == "__main__":
    unittest.main()