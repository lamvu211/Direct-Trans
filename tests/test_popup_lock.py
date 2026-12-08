"""Tests for popup-lock (Lock toggle) behavior."""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

# tests import from src/
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from config import Config
from ui.qt.popup_window import QtPopupWindow, STATE_LOADING


class PopupLockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.config = Config()
        self.config.data["popup_lock_enabled"] = False
        QtPopupWindow.open_popups.clear()

    def tearDown(self):
        for popup in list(QtPopupWindow.open_popups):
            try:
                popup.close(invalidate_async=False)
            except Exception:
                pass
        QtPopupWindow.open_popups.clear()

    def test_lock_default_off_persisted(self):
        self.assertFalse(self.config.get_popup_lock_enabled())
        self.config.set_popup_lock_enabled(True)
        self.assertTrue(self.config.data.get("popup_lock_enabled"))

    def test_lock_on_blocks_outside_dismiss(self):
        self.config.set_popup_lock_enabled(True)
        popup = QtPopupWindow(config=self.config)
        popup.show(translated_text="Hi", target_lang="EN", target_lang_code="en")
        popup._outside_click_grace_until = 0.0
        self.app.processEvents()

        import ui.qt.popup_window as popup_mod

        popup_mod._handle_outside_click(10, 10)
        self.app.processEvents()
        self.assertTrue(popup.window.isVisible())

    def test_lock_off_outside_dismiss_unchanged(self):
        from unittest.mock import patch

        popup = QtPopupWindow(config=self.config)
        popup.show(translated_text="Hi", target_lang="EN", target_lang_code="en")
        popup._outside_click_grace_until = 0.0
        self.app.processEvents()

        import ui.qt.popup_window as popup_mod

        with patch.object(popup_mod, "_screen_point_hits_popup_ui", return_value=False):
            popup_mod._handle_outside_click(10, 10)
        self.app.processEvents()
        self.assertFalse(popup.window.isVisible())

    def test_lock_on_esc_does_not_close(self):
        self.config.set_popup_lock_enabled(True)
        popup = QtPopupWindow(config=self.config)
        popup.show(translated_text="Hi", target_lang="EN", target_lang_code="en")
        self.app.processEvents()
        popup.engage_popup_focus()
        key_event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        self.app.sendEvent(popup.window, key_event)
        self.app.processEvents()
        self.assertIsNotNone(popup.window)
        self.assertTrue(popup.window.isVisible())

    def test_lock_on_foreground_switch_keeps_visible(self):
        self.config.set_popup_lock_enabled(True)
        import ui.qt.popup_window as popup_mod

        popup = QtPopupWindow(config=self.config)
        popup.show(
            translated_text="Text",
            target_lang="VI",
            target_lang_code="vi",
            original_hwnd=0x1000,
        )
        popup._source_root_hwnd = 0x1000
        self.app.processEvents()

        with patch.object(popup_mod, "_root_hwnd") as root_mock:
            root_mock.side_effect = lambda hwnd: {
                0x1000: 0x1000,
                0x2000: 0x2000,
            }.get(popup_mod._hwnd_int(hwnd), popup_mod._hwnd_int(hwnd))
            with patch.object(popup_mod, "_hwnd_process_id", return_value=999):
                popup_mod._apply_foreground_to_popups(0x2000)
        self.app.processEvents()
        self.assertTrue(popup.window.isVisible())

    def test_close_does_not_clear_lock_preference(self):
        self.config.set_popup_lock_enabled(True)
        popup = QtPopupWindow(config=self.config)
        popup.show(translated_text="Hi", target_lang="EN", target_lang_code="en")
        self.app.processEvents()
        popup.close(invalidate_async=False)
        self.assertTrue(self.config.get_popup_lock_enabled())

    def test_toggle_off_dismisses_when_foreground_left_source(self):
        import ui.qt.popup_window as popup_mod

        popup = QtPopupWindow(config=self.config)
        popup.show(
            translated_text="Text",
            target_lang="VI",
            target_lang_code="vi",
            original_hwnd=0x1000,
        )
        popup._source_root_hwnd = 0x1000
        self.app.processEvents()

        with patch.object(popup_mod, "_current_foreground_hwnd", return_value=0x2000):
            with patch.object(popup_mod, "_root_hwnd") as root_mock:
                root_mock.side_effect = lambda hwnd: {
                    0x1000: 0x1000,
                    0x2000: 0x2000,
                }.get(popup_mod._hwnd_int(hwnd), popup_mod._hwnd_int(hwnd))
                with patch.object(popup_mod, "_hwnd_process_id", return_value=999):
                    popup._on_lock_toggled(True)
                    popup._on_lock_toggled(False)

        self.app.processEvents()
        self.assertFalse(popup.window.isVisible())

    def test_reuse_updates_selection_binding(self):
        self.config.set_popup_lock_enabled(True)
        popup = QtPopupWindow(config=self.config)
        popup.show(
            translated_text="First",
            target_lang="VI",
            target_lang_code="vi",
            original_hwnd=0x1000,
            original_text="old",
        )
        self.app.processEvents()
        first_win = popup.window

        popup.reuse_for_new_translation(
            target_lang="EN",
            target_lang_code="en",
            original_hwnd=0x2000,
            original_text="new text",
        )
        self.app.processEvents()
        self.assertIs(popup.window, first_win)
        self.assertEqual(popup.original_hwnd, 0x2000)
        self.assertEqual(popup.original_text, "new text")
        self.assertEqual(popup._state, STATE_LOADING)

    def test_replace_keeps_popup_when_lock_on(self):
        self.config.set_popup_lock_enabled(True)
        popup = QtPopupWindow(config=self.config)
        popup.show(
            translated_text="Hi",
            target_lang="VI",
            target_lang_code="vi",
            original_hwnd=0x1000,
            original_text="x",
        )
        self.app.processEvents()

        with patch("clipboard_util.ClipboardUtil.replace_selected_text"), patch(
            "threading.Thread",
            side_effect=lambda target, daemon=True: PopupLockTests._run_sync(target),
        ):
            popup._replace()
        self.app.processEvents()
        self.assertTrue(popup.window.isVisible())

    @staticmethod
    def _run_sync(target):
        target()
        return MagicMock()


if __name__ == "__main__":
    unittest.main()