"""Tests for popup-lock (Lock toggle) behavior."""

import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

# tests import from src/
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtGui import QCloseEvent, QGuiApplication
from PySide6.QtWidgets import QApplication

from config import Config
from constants import PROVIDER_GEMINI, PROVIDER_GROQ
from ui.qt.popup_window import QtPopupWindow, STATE_LOADING


class PopupLockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._env_patch = patch.dict(
            os.environ,
            {
                "LOCALAPPDATA": os.path.join(self._tmp.name, "Local"),
                "APPDATA": os.path.join(self._tmp.name, "Roaming"),
            },
            clear=False,
        )
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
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

    def test_title_bar_close_removes_popup_keeps_lock_preference(self):
        self.config.set_popup_lock_enabled(True)
        popup = QtPopupWindow(config=self.config)
        popup.show(translated_text="Hi", target_lang="EN", target_lang_code="en")
        self.app.processEvents()
        self.assertIn(popup, QtPopupWindow.open_popups)

        event = QCloseEvent()
        popup.window.closeEvent(event)
        self.app.processEvents()
        self.assertNotIn(popup, QtPopupWindow.open_popups)
        self.assertTrue(self.config.get_popup_lock_enabled())

    def test_reuse_keeps_frame_geometry(self):
        self.config.set_popup_lock_enabled(True)
        popup = QtPopupWindow(config=self.config)
        popup.show(translated_text="First", target_lang="VI", target_lang_code="vi")
        self.app.processEvents()
        win = popup.window
        screen = QGuiApplication.screenAt(win.frameGeometry().center()) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        if avail.width() - win.frameGeometry().width() < 120:
            win.setMinimumSize(320, 240)
            win.resize(min(win.width(), max(320, avail.width() - 160)), min(win.height(), max(240, avail.height() - 120)))
            self.app.processEvents()
        win.move(avail.left() + 80, avail.top() + 60)
        self.app.processEvents()
        before = win.frameGeometry()

        with patch.object(popup, "_center_on_work_area") as center_mock, patch.object(
            popup, "_clamp_window_size"
        ):
            popup.reuse_for_new_translation(
                target_lang="EN",
                target_lang_code="en",
                original_hwnd=0x3000,
                original_text="next",
            )
        self.app.processEvents()
        center_mock.assert_not_called()
        after = win.frameGeometry()
        self.assertEqual(after.x(), before.x())
        self.assertEqual(after.y(), before.y())
        self.assertEqual(after.width(), before.width())
        self.assertEqual(after.height(), before.height())

    def test_reuse_syncs_provider_from_settings(self):
        self.config.set_popup_lock_enabled(True)
        self.config.set_provider(PROVIDER_GEMINI)
        popup = QtPopupWindow(config=self.config)
        popup.show(translated_text="Hi", target_lang="EN", target_lang_code="en")
        self.app.processEvents()
        gemini_idx = popup.provider_combo.findData(PROVIDER_GEMINI)
        self.assertEqual(popup.provider_combo.currentIndex(), gemini_idx)

        self.config.set_provider(PROVIDER_GROQ)
        popup.reuse_for_new_translation(
            target_lang="EN",
            target_lang_code="en",
            original_hwnd=0x1000,
            original_text="again",
        )
        self.app.processEvents()
        groq_idx = popup.provider_combo.findData(PROVIDER_GROQ)
        self.assertEqual(popup.provider_combo.currentIndex(), groq_idx)
        self.assertEqual(popup.provider_key, PROVIDER_GROQ)

    def test_reuse_clamps_offscreen_popup_into_work_area(self):
        self.config.set_popup_lock_enabled(True)
        popup = QtPopupWindow(config=self.config)
        popup.show(translated_text="Hi", target_lang="EN", target_lang_code="en")
        self.app.processEvents()
        win = popup.window
        screen = QGuiApplication.screenAt(win.frameGeometry().center()) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        win.move(avail.right() + 400, avail.bottom() + 300)
        self.app.processEvents()

        popup.reuse_for_new_translation(
            target_lang="EN",
            target_lang_code="en",
            original_hwnd=0x1000,
            original_text="moved",
        )
        self.app.processEvents()
        fg = win.frameGeometry()
        self.assertLessEqual(fg.right(), avail.right() + 8)
        self.assertLessEqual(fg.bottom(), avail.bottom() + 8)
        self.assertGreaterEqual(fg.left(), avail.left())
        self.assertGreaterEqual(fg.top(), avail.top())

    def test_lock_switch_visual_updates_on_toggle(self):
        self.config.data["ui_language"] = "en"
        popup = QtPopupWindow(config=self.config)
        popup.show(translated_text="Hi", target_lang="EN", target_lang_code="en")
        self.app.processEvents()
        switch = popup._lock_switch
        label = popup._lock_label
        self.assertIsNotNone(switch)
        self.assertFalse(switch.isChecked())
        self.assertEqual(label.text(), "Lock Popup")
        self.assertNotIn("🔓", label.text())
        self.assertNotIn("🔒", label.text())

        switch.setChecked(True)
        switch.toggled.emit(True)
        self.app.processEvents()
        self.assertTrue(switch.isChecked())
        self.assertTrue(switch.property("lockActive"))
        self.assertIn("lockActive", switch.dynamicPropertyNames())

        switch.setChecked(False)
        switch.toggled.emit(False)
        self.app.processEvents()
        self.assertFalse(switch.property("lockActive"))

    def test_replace_closes_popup_when_lock_on(self):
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
        self.assertIsNone(popup.window)
        self.assertNotIn(popup, QtPopupWindow.open_popups)

    def test_replace_lock_off_failure_deferred_callback_no_name_error(self):
        """Replace error path must work when run_on_main runs after the except block (real thread)."""
        run_on_main_calls: list = []

        def capture_run_on_main(fn, *args, **kwargs):
            run_on_main_calls.append((fn, args, kwargs))

        import ui.qt.popup_window as popup_mod
        self.config.set_popup_lock_enabled(False)
        popup = QtPopupWindow(config=self.config)
        popup.show(
            translated_text="Hi",
            target_lang="VI",
            target_lang_code="vi",
            original_hwnd=0x1000,
            original_text="x",
        )
        self.app.processEvents()

        def raise_focus_lost(*_args, **_kwargs):
            raise RuntimeError("FOCUS_LOST: target window lost focus")

        with patch(
            "clipboard_util.ClipboardUtil.replace_selected_text",
            side_effect=raise_focus_lost,
        ), patch.object(popup_mod, "run_on_main", side_effect=capture_run_on_main):
            popup._replace()
            deadline = time.time() + 2.0
            while not run_on_main_calls and time.time() < deadline:
                time.sleep(0.02)
            self.assertTrue(run_on_main_calls, "expected deferred run_on_main from paste thread")
            for fn, args, kwargs in run_on_main_calls:
                if getattr(fn, "__name__", "") == "restore_and_error":
                    fn(*args, **kwargs)
        self.app.processEvents()
        self.assertIsNotNone(popup.window)
        self.assertTrue(popup.window.isVisible())
        plain = popup.text_widget.toPlainText()
        self.assertIn("FOCUS_LOST", plain)
        self.assertNotIn("free variable", plain)

    def test_replace_lock_on_failure_deferred_callback_notifies(self):
        from PySide6.QtWidgets import QMessageBox

        import ui.qt.popup_window as popup_mod

        run_on_main_calls: list = []

        def capture_run_on_main(fn, *args, **kwargs):
            run_on_main_calls.append((fn, args, kwargs))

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

        def raise_clipboard_fail(*_args, **_kwargs):
            raise RuntimeError("clipboard write fail")

        with patch(
            "clipboard_util.ClipboardUtil.replace_selected_text",
            side_effect=raise_clipboard_fail,
        ), patch.object(popup_mod, "run_on_main", side_effect=capture_run_on_main), patch.object(
            QMessageBox, "warning"
        ) as warn_mock:
            popup._replace()
            deadline = time.time() + 2.0
            while not run_on_main_calls and time.time() < deadline:
                time.sleep(0.02)
            self.assertTrue(run_on_main_calls)
            for fn, args, kwargs in run_on_main_calls:
                if getattr(fn, "__name__", "") == "restore_and_error":
                    fn(*args, **kwargs)
        self.app.processEvents()
        self.assertIsNone(popup.window)
        warn_mock.assert_called_once()
        self.assertIn("clipboard write fail", str(warn_mock.call_args))

    def test_replace_restore_and_shows_error_when_lock_off(self):
        self.config.set_popup_lock_enabled(False)
        popup = QtPopupWindow(config=self.config)
        popup.show(
            translated_text="Hi",
            target_lang="VI",
            target_lang_code="vi",
            original_hwnd=0x1000,
            original_text="x",
        )
        self.app.processEvents()

        def raise_error(*_args, **_kwargs):
            raise RuntimeError("paste failed")

        with patch(
            "clipboard_util.ClipboardUtil.replace_selected_text",
            side_effect=raise_error,
        ), patch(
            "threading.Thread",
            side_effect=lambda target, daemon=True: PopupLockTests._run_sync(target),
        ):
            popup._replace()
        self.app.processEvents()
        self.assertIsNotNone(popup.window)
        self.assertTrue(popup.window.isVisible())
        self.assertIn("paste failed", popup.text_widget.toPlainText())

    def test_popup_translations_key_parity(self):
        langs = QtPopupWindow.popup_translation_languages()
        self.assertEqual(set(langs), {"vi", "en", "ko", "zh", "ja"})
        reference = QtPopupWindow.popup_translation_keys("en")
        for lang in langs:
            with self.subTest(lang=lang):
                self.assertEqual(QtPopupWindow.popup_translation_keys(lang), reference)

    def test_replace_lock_on_failure_notifies_user(self):
        from PySide6.QtWidgets import QMessageBox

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

        def raise_error(*_args, **_kwargs):
            raise RuntimeError("paste failed")

        with patch(
            "clipboard_util.ClipboardUtil.replace_selected_text",
            side_effect=raise_error,
        ), patch(
            "threading.Thread",
            side_effect=lambda target, daemon=True: PopupLockTests._run_sync(target),
        ), patch.object(QMessageBox, "warning") as warn_mock:
            popup._replace()
        self.app.processEvents()
        self.assertIsNone(popup.window)
        warn_mock.assert_called_once()
        self.assertIn("paste failed", str(warn_mock.call_args))

    def test_replace_double_click_single_paste(self):
        self.config.set_popup_lock_enabled(False)
        popup = QtPopupWindow(config=self.config)
        popup.show(
            translated_text="Hi",
            target_lang="VI",
            target_lang_code="vi",
            original_hwnd=0x1000,
            original_text="x",
        )
        self.app.processEvents()
        calls = []
        started = threading.Event()

        def track_replace(*_args, **_kwargs):
            calls.append(1)
            started.set()
            time.sleep(0.2)

        with patch(
            "clipboard_util.ClipboardUtil.replace_selected_text",
            side_effect=track_replace,
        ):
            popup._replace()
            self.assertTrue(started.wait(timeout=1.0))
            popup._replace()
        deadline = time.time() + 2.0
        while popup._replace_in_progress and time.time() < deadline:
            self.app.processEvents()
            time.sleep(0.05)
        self.app.processEvents()
        self.assertEqual(len(calls), 1)

    def test_begin_retranslate_skips_deleted_widget(self):
        popup = QtPopupWindow(config=self.config)
        popup.show(translated_text="Hi", target_lang="EN", target_lang_code="en")
        self.app.processEvents()
        popup.text_widget = None
        popup.begin_retranslate()
        self.app.processEvents()

    def test_replace_does_not_restore_visible_when_lock_on(self):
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
        popup.window.hide()
        self.app.processEvents()
        popup._replace_closing = True
        popup.restore_visible()
        self.app.processEvents()
        self.assertFalse(popup.window.isVisible())

    @staticmethod
    def _run_sync(target):
        target()
        return MagicMock()


if __name__ == "__main__":
    unittest.main()