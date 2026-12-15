"""Regression tests for Wave 2 audit fixes (#1-#4, #12, #17-#21, #31, #36-#38)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))
os.environ["QT_QPA_PLATFORM"] = "offscreen"

import shiboken6
from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QDialog, QScrollArea, QWidget

from config import Config
from ui.i18n import LANGUAGES
from ui.qt.api_section import ApiSection
from ui.qt.hotkey_dialog import HotkeyDialog
from ui.qt.hotkey_manage_dialog import HotkeyManageDialog
from ui.qt.popup_window import QtPopupWindow
from ui.qt.settings_window import QtSettingsWindow
from ui.qt.widgets import apply_premium_app


class TestWave2UiSplashFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_premium_app(cls.app)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._cfg_path = os.path.join(self._tmp.name, "config.json")
        self._cfg_patcher = patch("config.Config._resolve_config_path", return_value=self._cfg_path)
        self._cfg_patcher.start()
        self.config = Config()
        if not self.config.get_hotkeys():
            self.config.data["hotkeys"] = list(self.config.DEFAULT_CONFIG["hotkeys"])

    @classmethod
    def tearDownClass(cls):
        import gc

        for p in list(QtPopupWindow.open_popups):
            p.close()
        if cls.app is not None:
            cls.app.processEvents()
        gc.collect()

    def tearDown(self):
        for p in list(QtPopupWindow.open_popups):
            p.close()
        self.app.processEvents()
        QGuiApplication.clipboard().clear()
        self._cfg_patcher.stop()
        self._tmp.cleanup()

    # ── #1: Popup close non-recursion & deleteLater guarantee ───────────────
    def test_01_popup_close_no_recursion_and_delete_later(self):
        popup = QtPopupWindow(config=self.config)
        popup.show(translated_text="Hello", target_lang="English", target_lang_code="en")
        self.app.processEvents()
        win = popup.window
        self.assertIsNotNone(win)

        close_calls = 0
        delete_calls = 0
        orig_close = win.close
        orig_delete = win.deleteLater

        def tracked_close():
            nonlocal close_calls
            close_calls += 1
            return orig_close()

        def tracked_delete():
            nonlocal delete_calls
            delete_calls += 1
            return orig_delete()

        win.close = tracked_close
        win.deleteLater = tracked_delete

        popup.close()
        self.app.processEvents()
        self.assertEqual(close_calls, 1)
        self.assertEqual(delete_calls, 1)
        self.assertIsNone(popup.window)
        self.assertNotIn(popup, QtPopupWindow.open_popups)

    def test_01_popup_widget_close_event_no_recursion(self):
        popup = QtPopupWindow(config=self.config)
        popup.show(translated_text="Hello", target_lang="English", target_lang_code="en")
        self.app.processEvents()
        win = popup.window
        delete_calls = 0
        orig_delete = win.deleteLater

        def tracked_delete():
            nonlocal delete_calls
            delete_calls += 1
            return orig_delete()

        win.deleteLater = tracked_delete
        win.close()
        self.app.processEvents()
        self.assertEqual(delete_calls, 1)
        self.assertIsNone(popup.window)

    # ── #2: 64-bit ctypes hook signatures & High-DPI hit-test ───────────────
    def test_02_popup_win32_hook_64bit_signatures(self):
        import ui.qt.popup_window as pm

        self.assertEqual(ctypes.sizeof(pm.LRESULT), ctypes.sizeof(ctypes.c_void_p))
        self.assertEqual(pm.LowLevelMouseProc._restype_, pm.LRESULT)
        if sys.platform == "win32":
            user32 = ctypes.windll.user32
            self.assertEqual(user32.SetWindowsHookExW.restype, wintypes.HANDLE)
            self.assertEqual(len(user32.SetWindowsHookExW.argtypes), 4)
            self.assertEqual(user32.CallNextHookEx.restype, pm.LRESULT)
            self.assertEqual(len(user32.CallNextHookEx.argtypes), 4)
            self.assertEqual(user32.UnhookWindowsHookEx.restype, wintypes.BOOL)
            self.assertEqual(user32.UnhookWindowsHookEx.argtypes, [wintypes.HANDLE])
            self.assertEqual(user32.SetWinEventHook.restype, wintypes.HANDLE)
            self.assertEqual(len(user32.SetWinEventHook.argtypes), 7)
            self.assertEqual(user32.UnhookWinEvent.restype, wintypes.BOOL)
            self.assertEqual(user32.UnhookWinEvent.argtypes, [wintypes.HANDLE])

    def test_02_high_dpi_physical_click_inside_popup_and_picker_does_not_dismiss(self):
        import ui.qt.popup_window as pm

        popup = QtPopupWindow(config=self.config)
        popup.show(translated_text="Hello", target_lang="English", target_lang_code="en")
        popup._outside_click_grace_until = 0.0
        self.app.processEvents()

        fg = popup.window.frameGeometry()
        logical_cx, logical_cy = fg.center().x(), fg.center().y()
        # Simulate 150% DPI scaling: physical coords are 1.5x logical coords.
        phys_x = int(round(logical_cx * 1.5))
        phys_y = int(round(logical_cy * 1.5))

        with patch.object(pm, "_win32_rect_contains", return_value=None), patch.object(
            pm, "_widget_dpr", return_value=1.5
        ), patch.object(pm, "_popup_win32_hit_test", return_value=None):
            pm._handle_outside_click(phys_x, phys_y, is_physical=True)
            self.assertTrue(popup.window.isVisible())

            # Click inside a mock color picker at 150% DPI
            fake_picker = QWidget()
            fake_picker.setGeometry(QRect(100, 100, 200, 200))
            fake_picker.show()
            popup._color_picker = fake_picker
            self.app.processEvents()
            pm._handle_outside_click(int(round(150 * 1.5)), int(round(150 * 1.5)), is_physical=True)
            self.assertTrue(popup.window.isVisible())

            # Click well outside both popup and picker at 150% DPI -> dismisses
            pm._handle_outside_click(99999, 99999, is_physical=True)
            self.assertFalse(popup.window.isVisible())

        popup.close()

    # ── #3: win32_startup_splash 64-bit ctypes & get_last_error ─────────────
    def test_03_splash_64bit_ctypes_signatures(self):
        import win32_startup_splash as sp

        self.assertEqual(sp.kernel32.GetModuleHandleW.restype, wintypes.HMODULE)
        self.assertEqual(sp.kernel32.GetModuleHandleW.argtypes, [wintypes.LPCWSTR])
        self.assertEqual(sp.user32.CreateWindowExW.restype, wintypes.HWND)
        self.assertEqual(len(sp.user32.CreateWindowExW.argtypes), 12)
        self.assertEqual(sp.user32.BeginPaint.restype, wintypes.HDC)
        self.assertEqual(len(sp.user32.BeginPaint.argtypes), 2)
        self.assertEqual(sp.gdi32.CreateRoundRectRgn.restype, wintypes.HRGN)
        self.assertEqual(len(sp.gdi32.CreateRoundRectRgn.argtypes), 6)
        self.assertEqual(sp.user32.RegisterClassExW.restype, wintypes.ATOM)

    # ── #4 & #18: HotkeyDialog marshaling & done() unhook ───────────────────
    def test_04_hotkey_dialog_hook_marshals_stop_detect_to_main(self):
        captured_cb = {}
        fake_keyboard = SimpleNamespace(
            hook=lambda cb: (captured_cb.__setitem__("cb", cb) or "hook-123"),
            unhook=MagicMock(),
        )
        marshaled = []

        with patch.dict(sys.modules, {"keyboard": fake_keyboard}), patch(
            "ui.qt.hotkey_dialog.run_on_main", side_effect=lambda fn, *a, **kw: marshaled.append((fn, a, kw))
        ):
            dlg = HotkeyDialog(self.config, [])
            dlg._start_detect()
            cb = captured_cb["cb"]

            # Simulate key down + up from a background thread
            cb(SimpleNamespace(name="ctrl", event_type="down"))
            cb(SimpleNamespace(name="q", event_type="down"))
            cb(SimpleNamespace(name="q", event_type="up"))
            cb(SimpleNamespace(name="ctrl", event_type="up"))

            # Must NOT have called unhook synchronously on the hook thread;
            # instead _stop_detect must be queued via run_on_main.
            fake_keyboard.unhook.assert_not_called()
            self.assertFalse(dlg._detect["active"])
            self.assertTrue(any(fn == dlg._stop_detect for fn, _, _ in marshaled))

            # Executing the marshaled callback on GUI thread unhooks cleanly.
            for fn, a, kw in marshaled:
                fn(*a, **kw)
            fake_keyboard.unhook.assert_called_once_with("hook-123")
            dlg.close()

    def test_18_hotkey_dialog_done_always_unhooks(self):
        unhook_mock = MagicMock()
        fake_keyboard = SimpleNamespace(
            hook=lambda cb: "hook-456",
            unhook=unhook_mock,
        )
        with patch.dict(sys.modules, {"keyboard": fake_keyboard}):
            dlg = HotkeyDialog(self.config, [])
            dlg._start_detect()
            self.assertEqual(dlg._detect["hook_id"], "hook-456")

            # Reject (Cancel / Esc) goes through done(), not closeEvent()
            dlg.reject()
            unhook_mock.assert_called_once_with("hook-456")
            self.assertIsNone(dlg._detect["hook_id"])

    # ── #12: hotkey_manager VkKeyScanW c_short & WM_QUIT unregister ─────────
    def test_12_hotkey_manager_vkkeyscan_restype_and_unregister_on_quit(self):
        import hotkey_manager as hm_mod

        self.assertEqual(hm_mod.user32.VkKeyScanW.restype, ctypes.c_short)

        fake_user32 = MagicMock()
        fake_user32.PeekMessageW.return_value = 0
        fake_user32.RegisterHotKey.return_value = 1
        fake_user32.UnregisterHotKey.return_value = 1
        # Simulate GetMessageW immediately returning 0 (WM_QUIT)
        fake_user32.GetMessageW.return_value = 0

        with patch.object(hm_mod, "user32", fake_user32):
            mgr = hm_mod.HotkeyManager(self.config, lambda hk: None)
            mgr._thread.join(timeout=2.0)
            self.assertFalse(mgr._thread.is_alive())
            # Must have registered initial hotkeys AND unregistered them on WM_QUIT exit
            self.assertGreaterEqual(fake_user32.RegisterHotKey.call_count, 1)
            self.assertGreaterEqual(fake_user32.UnregisterHotKey.call_count, 1)

    # ── #17: ApiSection captures model on GUI thread before worker ──────────
    def test_17_api_section_captures_model_on_gui_thread(self):
        sec = ApiSection(self.config, None, lambda: "en")
        combo = sec._model_combos["gemini"]
        combo.clear()
        combo.addItem("gemini-2.5-flash")
        combo.setCurrentText("gemini-2.5-flash")

        main_thread_id = threading.get_ident()
        current_text_threads = []
        orig_current_text = combo.currentText

        def tracked_current_text():
            current_text_threads.append(threading.get_ident())
            return orig_current_text()

        combo.currentText = tracked_current_text

        done_evt = threading.Event()
        captured_model = {}

        def fake_translate(self_tr, text, target_name, target_code, **kwargs):
            captured_model["model"] = kwargs.get("model")
            done_evt.set()
            return "Xin chào"

        with patch("translator.GeminiTranslator.translate", fake_translate):
            sec._test_key(
                "gemini",
                "fake-key",
                sec._status_labels["gemini"],
                combo,
                sec._toolbar_fetch,
                sec._toolbar_save,
                sec._toolbar_test,
            )
            self.assertTrue(done_evt.wait(timeout=3.0))

        self.assertEqual(captured_model.get("model"), "gemini-2.5-flash")
        self.assertTrue(all(tid == main_thread_id for tid in current_text_threads))
        sec.close()

    # ── #19: shiboken6.isValid in _is_alive and timer cleanup ───────────────
    def test_19_is_alive_uses_shiboken_is_valid(self):
        sec = ApiSection(self.config, None, lambda: "vi")
        self.assertTrue(sec._is_alive())
        shiboken6.delete(sec)
        self.assertFalse(shiboken6.isValid(sec))

        popup = QtPopupWindow(config=self.config)
        popup.show(translated_text="Hi", target_lang="English", target_lang_code="en")
        self.app.processEvents()
        self.assertTrue(popup._is_alive())
        popup._copy()
        self.assertIsNotNone(popup._copy_reset_timer)
        popup.close()
        self.assertIsNone(popup._copy_reset_timer)
        self.assertFalse(popup._is_alive())

    # ── #20: err_api_key_msg in QtPopupWindow.TRANSLATIONS ──────────────────
    def test_20_popup_translations_include_err_api_key_msg(self):
        for lang in ("vi", "en", "ko", "zh", "ja"):
            self.assertIn(lang, QtPopupWindow.TRANSLATIONS)
            msg = QtPopupWindow.TRANSLATIONS[lang].get("err_api_key_msg")
            self.assertTrue(msg and msg.strip(), f"Missing err_api_key_msg for {lang}")

    # ── #21 & #37: Splash _destroy_fonts on teardown & no 2s busy-wait ──────
    def test_21_and_37_splash_early_close_fast_and_destroys_fonts(self):
        import win32_startup_splash as sp

        splash = sp.Win32StartupSplash()
        t0 = time.perf_counter()
        splash.close()
        elapsed = time.perf_counter() - t0
        # Previously spun for 2.0s (100 * 0.02s); must return immediately now
        self.assertLess(elapsed, 0.2)

        # Verify _destroy_fonts runs when _thread_main exits early
        splash2 = sp.Win32StartupSplash()
        splash2._closed = True
        with patch.object(splash2, "_destroy_fonts", wraps=splash2._destroy_fonts) as mock_df:
            splash2._thread_main()
            mock_df.assert_called_once()
        self.assertTrue(splash2._closed_event.is_set())

    # ── #31: HotkeyManageDialog QScrollArea & pause_translation_hotkeys ─────
    def test_31_hotkey_manage_dialog_scroll_area_and_deferred_reload(self):
        # Populate many hotkeys to verify scroll area and clamped height
        self.config.data["hotkeys"] = [
            {
                "id": f"hk-{i}",
                "key_combo": f"ctrl+shift+{i}",
                "target_language_code": "en",
                "target_language_name": "English",
                "mode": "popup",
            }
            for i in range(25)
        ]
        hm = MagicMock()
        dlg = HotkeyManageDialog(self.config, None, hm, lambda: "en")
        scrolls = dlg.findChildren(QScrollArea)
        self.assertEqual(len(scrolls), 1)
        self.assertLessEqual(dlg.height(), 420)

        # Deleting a hotkey while dialog is open must NOT call reload() immediately
        dlg._on_delete("hk-0")
        hm.reload.assert_not_called()

        # Closing dialog via done() triggers reload() once
        dlg.done(QDialog.DialogCode.Accepted)
        hm.reload.assert_called_once()

    # ── #36: TrayIcon closes icon file handle & locks timer on stop ─────────
    def test_36_tray_icon_file_handle_closed_and_timer_guarded(self):
        from PIL import Image
        import tray as tray_mod

        with tempfile.TemporaryDirectory() as td:
            img_path = os.path.join(td, "test_icon.png")
            Image.new("RGBA", (32, 32), (10, 20, 30, 255)).save(img_path)

            with patch.object(tray_mod.pystray, "Icon", return_value=MagicMock()), patch.object(
                tray_mod.TrayIcon, "_get_icon_path", return_value=img_path
            ):
                ti = tray_mod.TrayIcon(lambda: None, lambda: None, lambda: None)
                # On Windows, os.remove fails with PermissionError if the file handle is still open!
                os.remove(img_path)
                self.assertFalse(os.path.exists(img_path))

                # Timer guard on stop()
                ti._schedule_menu_refresh()
                self.assertIsNotNone(ti._menu_update_timer)
                ti.stop()
                self.assertIsNone(ti._menu_update_timer)
                # Scheduling after stop must be a no-op
                ti._schedule_menu_refresh()
                self.assertIsNone(ti._menu_update_timer)

    # ── #38: Khmer typo & localized updater dialog title ────────────────────
    def test_38_khmer_typo_fixed_and_updater_title_localized(self):
        km_entries = [name for name, code in LANGUAGES if code == "km"]
        self.assertEqual(km_entries, ["ភាសាខ្មែរ (Khmer)"])

        from ui.qt import updater_dialog

        self.config.data["ui_language"] = "vi"
        captured_titles = []

        def fake_exec(self_dlg):
            captured_titles.append(self_dlg.windowTitle())
            return 0

        with patch.object(QDialog, "exec", fake_exec):
            updater_dialog.show_update_dialog(self.config, "v9.9.9")

        self.assertEqual(len(captured_titles), 1)
        self.assertIn("Cập nhật mới", captured_titles[0])
        self.assertNotEqual(captured_titles[0], "DirectTrans Update")


if __name__ == "__main__":
    unittest.main()
