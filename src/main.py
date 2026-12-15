"""
main.py - Entry point for DirectTrans application.
Orchestrates all components: config, tray, hotkeys, translation, clipboard, popup, settings.
"""

import sys
import os

if "--apply-update" in sys.argv:
    _base = sys._MEIPASS if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
    if _base not in sys.path:
        sys.path.insert(0, _base)
    from update_coordinator import run_apply_update_cli

    raise SystemExit(run_apply_update_cli(sys.argv[1:]))

import time
import win32event
import win32api
import winerror
import threading
import logging

def _resolve_log_dir() -> str:
    if getattr(sys, 'frozen', False):
        local_appdata = (
            os.environ.get('LOCALAPPDATA')
            or os.environ.get('APPDATA')
            or os.path.expanduser('~')
        )
        log_dir = os.path.join(local_appdata, 'DirectTrans', 'logs')
        os.makedirs(log_dir, exist_ok=True)
        return log_dir
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# Define LOG_DIR early for single instance signaling and logging
LOG_DIR = _resolve_log_dir()


def _boot_trace(msg: str) -> None:
    """Append startup diagnostics (frozen builds) before logging is configured."""
    if not getattr(sys, "frozen", False):
        return
    try:
        path = os.path.join(LOG_DIR, "boot_trace.txt")
        with open(path, "a", encoding="utf-8") as f:
            f.write(msg + "\n")
    except Exception:
        pass


_boot_trace("boot: interpreter started")

# Redirect stdout and stderr to prevent crash in --noconsole mode
if getattr(sys, 'frozen', False):
    class DummyWriter:
        def write(self, x): pass
        def flush(self): pass
    if sys.stdout is None:
        sys.stdout = DummyWriter()
    if sys.stderr is None:
        sys.stderr = DummyWriter()

def kill_old_processes():
    """Kill other DirectTrans* processes so a newly launched exe can take over."""
    from process_util import kill_other_directtrans_processes

    try:
        kill_other_directtrans_processes(exclude_pid=os.getpid(), wait_seconds=3.0)
    except Exception as e:
        logging.warning("kill_old_processes failed: %s", e)


def _discard_startup_signal_file() -> None:
    """Remove stale single-instance signal without opening Settings."""
    signal_file = os.path.join(LOG_DIR, "directtrans.signal")
    try:
        if os.path.exists(signal_file):
            os.remove(signal_file)
    except OSError as e:
        logging.debug("Could not remove signal file: %s", e)


def _record_second_instance_exit_if_launcher() -> None:
    try:
        from launch_health import get_launch_nonce, record_launch_exit, resolve_data_dir

        nonce = get_launch_nonce()
        if nonce:
            record_launch_exit(
                resolve_data_dir(),
                nonce,
                generation=os.environ.get("DIRECTTRANS_GENERATION", ""),
                reason="second_instance",
                uptime_s=0.0,
            )
    except Exception:
        pass


def _signal_existing_instance_and_exit() -> None:
    """Second instance (dev): ask the running copy to show Settings, then exit."""
    _boot_trace("boot: check_single_instance another instance, exiting")
    _record_second_instance_exit_if_launcher()
    signal_file = os.path.join(LOG_DIR, "directtrans.signal")
    try:
        with open(signal_file, "w", encoding="utf-8") as f:
            f.write("SHOW")
    except OSError:
        pass
    try:
        win32api.CloseHandle(sys.app_mutex)
    except Exception:
        pass
    sys.exit(0)


def check_single_instance():
    """Single-instance mutex. Packaged exe kills stale processes instead of signaling them."""
    _boot_trace("boot: check_single_instance enter")
    sys.app_mutex = win32event.CreateMutex(None, 1, "DirectTrans_SingleInstance_Mutex")
    err = win32api.GetLastError()
    _boot_trace(f"boot: check_single_instance GetLastError={err}")
    if err == winerror.ERROR_ALREADY_EXISTS or err == winerror.ERROR_ACCESS_DENIED:
        if getattr(sys, "frozen", False):
            logging.warning("Mutex still held; retrying stale DirectTrans cleanup")
            kill_old_processes()
            try:
                win32api.CloseHandle(sys.app_mutex)
            except Exception:
                pass
            sys.app_mutex = win32event.CreateMutex(None, 1, "DirectTrans_SingleInstance_Mutex")
            err = win32api.GetLastError()
            _boot_trace(f"boot: check_single_instance retry GetLastError={err}")
            if err not in (winerror.ERROR_ALREADY_EXISTS, winerror.ERROR_ACCESS_DENIED):
                _discard_startup_signal_file()
                _boot_trace("boot: check_single_instance acquired mutex after retry")
                return
            logging.error("Cannot start: another DirectTrans instance is still running")
            _record_second_instance_exit_if_launcher()
            try:
                win32api.CloseHandle(sys.app_mutex)
            except Exception:
                pass
            sys.exit(1)
        _signal_existing_instance_and_exit()
    _discard_startup_signal_file()
    _boot_trace("boot: check_single_instance acquired mutex")

import logging.handlers

# Setup logging
log_file = os.path.join(LOG_DIR, 'directtrans.log')
handler = logging.handlers.TimedRotatingFileHandler(
    log_file, when="H", interval=1, backupCount=1, encoding="utf-8"
)
handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - [%(module)s] %(message)s', '%Y-%m-%d %H:%M:%S'))
logging.getLogger().setLevel(logging.INFO)
logging.getLogger().addHandler(handler)
_boot_trace("boot: logging configured")
logging.info("=== DirectTrans Starting ===")

# Add src directory to path for imports
if getattr(sys, 'frozen', False):
    BASE_DIR = sys._MEIPASS
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

from config import Config
from constants import APP_VERSION, MODE_POPUP, MODE_REPLACE, PROVIDERS_NEED_API_KEY
from launch_health import (
    HEALTHY_UPTIME_SECONDS,
    compute_sha256,
    get_launch_nonce,
    record_launch_exit,
    record_launch_healthy,
    record_launch_identity,
    resolve_data_dir,
)
from tray import TrayIcon
from hotkey_manager import HotkeyManager
from translator import TranslationManager
from translation_errors import format_translation_error_title
from clipboard_util import ClipboardUtil
from popup_window import PopupWindow
from settings_window import SettingsWindow
from updater import check_for_updates_in_background, schedule_daily_update_check
from update_service import UpdateService


class DirectTransApp:
    def __init__(self):
        self.config = Config()
        self._heal_auto_start_path()
        self.translator = TranslationManager(self.config)
        self.update_service = UpdateService(self.config)
        self._ready_prompt_shown_for: str = ""
        self.enabled = True
        self._gui_ready = False
        self.tray = None
        self.hotkey_manager = None
        self.settings_window = None
        self._startup_splash = None
        self._win32_startup_splash = None
        self.translation_thread = None
        self._gen_lock = threading.Lock()
        self._clipboard_lock = threading.Lock()
        self._hotkey_debounce_s = 0.4
        self._hotkey_schedule_lock = threading.Lock()
        self._pending_hotkey: dict | None = None
        self._pending_hotkey_timer: threading.Timer | None = None
        self._current_generation = 0
        self._launch_started_monotonic = time.monotonic()
        self._launch_nonce = get_launch_nonce()
        self._launch_generation = os.environ.get("DIRECTTRANS_GENERATION", "").strip()
        self._launch_app_sha256 = self._resolve_own_app_sha256()
        self._healthy_recorded = False
        self.config._theme_listener = self._on_ui_theme_changed

    @staticmethod
    def _resolve_own_app_sha256() -> str:
        if getattr(sys, "frozen", False) and os.path.isfile(sys.executable):
            try:
                return compute_sha256(sys.executable)
            except Exception:
                return ""
        return ""

    def _record_launch_identity_if_managed(self) -> None:
        if not self._launch_nonce:
            return
        try:
            from config import is_windows_autostart_launch

            record_launch_identity(
                resolve_data_dir(),
                self._launch_nonce,
                generation=self._launch_generation,
                version=APP_VERSION,
                app_sha256=self._launch_app_sha256,
                autostart=is_windows_autostart_launch(),
            )
        except Exception as e:
            logging.warning("Failed recording launch identity: %s", e)

    def _record_launch_healthy(self) -> None:
        if not getattr(self, "_launch_nonce", None) or getattr(self, "_healthy_recorded", False):
            return
        try:
            uptime_s = time.monotonic() - getattr(self, "_launch_started_monotonic", time.monotonic())
            record_launch_healthy(
                resolve_data_dir(),
                self._launch_nonce,
                generation=getattr(self, "_launch_generation", ""),
                version=APP_VERSION,
                app_sha256=getattr(self, "_launch_app_sha256", ""),
                uptime_s=uptime_s,
            )
            self._healthy_recorded = True
            logging.info(
                "Recorded launch healthy marker (nonce=%s, generation=%s, uptime=%.2fs)",
                self._launch_nonce,
                self._launch_generation,
                uptime_s,
            )
        except Exception as e:
            logging.warning("Failed recording launch healthy marker: %s", e)

    def _record_launch_exit_if_managed(self, reason: str = "user_quit") -> None:
        nonce = getattr(self, "_launch_nonce", None)
        if not nonce:
            return
        try:
            uptime_s = time.monotonic() - getattr(self, "_launch_started_monotonic", time.monotonic())
            record_launch_exit(
                resolve_data_dir(),
                nonce,
                generation=getattr(self, "_launch_generation", ""),
                reason=reason,
                uptime_s=uptime_s,
            )
        except Exception as e:
            logging.warning("Failed recording launch exit (%s): %s", reason, e)

    def _next_generation(self) -> int:
        with self._gen_lock:
            self._current_generation += 1
            return self._current_generation

    def _is_current_generation(self, generation: int) -> bool:
        with self._gen_lock:
            return generation == self._current_generation

    def cancel_ongoing_translations(self) -> None:
        """Invalidate in-flight hotkey/popup translations (e.g. before API Test)."""
        self._next_generation()
        try:
            from ui.qt.popup_window import QtPopupWindow

            for popup in list(QtPopupWindow.open_popups):
                try:
                    popup.cancel_in_flight_work()
                except Exception:
                    logging.exception("Failed to cancel popup in-flight work")
        except Exception:
            pass

    def _sync_settings_provider(self, provider_key: str) -> None:
        settings = getattr(self, "settings_window", None)
        if settings is not None and settings.is_open():
            try:
                settings.sync_provider(provider_key)
            except Exception:
                logging.exception("Failed to sync provider to Settings")

    def _wire_popup(self, popup) -> None:
        popup.set_provider_change_callback(
            lambda p, key: self._on_popup_provider_changed(p, key)
        )
        popup.set_clipboard_lock(self._clipboard_lock)
        popup.set_generation_invalidator(self._next_generation)

    def _create_popup_for_translation(
        self,
        popup_holder: dict,
        *,
        loading: bool = False,
        target_lang: str = "",
        original_rtf=None,
        target_lang_code: str | None = None,
        original_hwnd=None,
        original_text: str | None = None,
        clipboard_hints: dict | None = None,
        selection_state: dict | None = None,
        translated_text: str | None = None,
        provider_key: str | None = None,
    ) -> None:
        from ui.qt.popup_window import QtPopupWindow

        if loading and self.config.get_popup_lock_enabled():
            existing = QtPopupWindow.find_lock_reuse_target()
            if existing is not None:
                self._wire_popup(existing)
                existing.reuse_for_new_translation(
                    target_lang=target_lang,
                    original_rtf=original_rtf,
                    target_lang_code=target_lang_code,
                    original_hwnd=original_hwnd,
                    original_text=original_text,
                    clipboard_hints=clipboard_hints,
                    selection_state=selection_state,
                )
                popup_holder["popup"] = existing
                return

        p = PopupWindow(self.config)
        self._wire_popup(p)
        p.show(
            loading=loading,
            translated_text=translated_text,
            target_lang=target_lang,
            original_rtf=original_rtf,
            target_lang_code=target_lang_code,
            original_hwnd=original_hwnd,
            original_text=original_text,
            provider_key=provider_key,
            clipboard_hints=clipboard_hints,
            selection_state=selection_state,
        )
        popup_holder["popup"] = p

    def _on_popup_provider_changed(self, popup, provider_key: str) -> None:
        """User changed provider in translation popup — sync config and optionally retranslate."""
        if not self.config or not popup:
            return
        if not isinstance(provider_key, str):
            logging.warning("Ignored popup provider change with invalid key: %r", provider_key)
            return

        work_generation = self._next_generation()

        self.config.set_provider(provider_key)
        self._sync_settings_provider(provider_key)
        popup.sync_provider_from_config(provider_key)

        if (
            provider_key in PROVIDERS_NEED_API_KEY
            and not self.config.get_api_key(provider_key)
        ):
            return

        original = popup.original_text
        if not original or not str(original).strip():
            return

        target_name = popup.target_lang_name or popup.target_lang_code or ""
        target_code = popup.target_lang_code or ""
        preserve_excel = bool(
            popup.clipboard_hints and popup.clipboard_hints.get("excel")
        )
        token = popup.begin_retranslate()

        def work():
            from ui.i18n import TRANSLATIONS

            ui_lang = self.config.data.get("ui_language", "vi")
            msgs = TRANSLATIONS.get(ui_lang, TRANSLATIONS["en"])
            try:
                translation = self.translator.translate_with_provider(
                    provider_key,
                    original,
                    target_name,
                    target_code,
                    preserve_excel_layout=preserve_excel,
                )
                from translation.layout import finalize_translation_output

                translated, truncated, _, warnings = finalize_translation_output(
                    original,
                    text=translation.text,
                    provider=translation.provider,
                    truncated=translation.truncated,
                    warnings=translation.warnings,
                    preserve_excel_layout=preserve_excel,
                )

                def finish_ok():
                    if not self._is_current_generation(work_generation):
                        return
                    if not popup._is_alive():
                        return
                    popup.finish_retranslate(
                        token,
                        translated,
                        translation.provider,
                        truncated=truncated,
                    )

                self._run_on_main(finish_ok)
            except Exception as e:
                err = format_translation_error_title(e, ui_lang)

                def finish_err():
                    if not self._is_current_generation(work_generation):
                        return
                    if not popup._is_alive():
                        return
                    popup.finish_retranslate(token, None, provider_key, error_msg=err)

                self._run_on_main(finish_err)

        threading.Thread(target=work, daemon=True).start()

    def _on_ui_theme_changed(self, theme_id: str):
        """Keep Settings and any open translation popups in sync with config.ui_theme."""

        def apply_theme_ui():
            settings = getattr(self, "settings_window", None)
            if settings is not None and settings.is_open():
                try:
                    settings.set_theme(theme_id)
                except Exception:
                    logging.exception("Failed to sync theme to Settings")

            try:
                from ui.qt.popup_window import QtPopupWindow

                for popup in list(QtPopupWindow.open_popups):
                    try:
                        popup.sync_theme_display(theme_id)
                    except Exception:
                        logging.exception("Failed to sync theme to popup")
            except Exception:
                pass

        run_on_main = getattr(self, "_run_on_main", None)
        if run_on_main:
            run_on_main(apply_theme_ui)
        else:
            apply_theme_ui()

    def run(self):
        """Start the application on the main thread."""
        self._run_qt()

    def _run_qt(self):
        """Qt main loop (settings, popup, updater dialogs)."""
        from PySide6.QtWidgets import QApplication
        from ui.dpi_util import enable_process_dpi_awareness
        from ui.qt.dispatch import run_on_main, schedule_ms, set_qt_application
        from ui.qt.widgets import apply_premium_app

        enable_process_dpi_awareness()
        import ctypes
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DirectTrans.App.2.0.0")
        except Exception:
            pass
        self.qt_app = QApplication(sys.argv)
        self.qt_app.setQuitOnLastWindowClosed(False)
        apply_premium_app(self.qt_app)
        from PySide6.QtGui import QIcon
        app_icon_path = os.path.join(os.path.dirname(__file__), "assets", "icon.ico")
        if os.path.exists(app_icon_path):
            self.qt_app.setWindowIcon(QIcon(app_icon_path))
        set_qt_application(self.qt_app)

        if not getattr(self, "_win32_startup_splash", None) and self.config.needs_setup():
            from ui.qt.startup_splash import StartupSplash

            self._startup_splash = StartupSplash()
            self._startup_splash.show_and_pulse()
        self._run_on_main = run_on_main
        self._schedule_ms = schedule_ms
        self._gui_ready = True

        self.tray = TrayIcon(
            on_settings=self._safe_show_settings,
            on_toggle=self._safe_toggle_enabled,
            on_quit=self._safe_quit,
            config=self.config,
            is_enabled=lambda: self.enabled,
        )
        logging.info("Starting tray icon on background thread.")
        threading.Thread(target=self.tray.run, daemon=True).start()

        self.hotkey_manager = HotkeyManager(self.config, self._on_hotkey)
        self.hotkey_manager.set_registration_enabled(lambda: self.enabled)
        self.hotkey_manager.register_all()

        if self._launch_nonce:
            try:
                healthy_delay_ms = int(
                    os.environ.get("DT_HEALTHY_DELAY_MS", str(int(HEALTHY_UPTIME_SECONDS * 1000)))
                )
            except ValueError:
                healthy_delay_ms = int(HEALTHY_UPTIME_SECONDS * 1000)
            self._schedule_ms(max(0, healthy_delay_ms), self._record_launch_healthy)

        # Start single-instance listener using filesystem poll
        self._start_single_instance_listener()

        # Packaged exe: always show Settings on startup so users see the app after install
        from config import is_windows_autostart_launch

        if getattr(sys, "frozen", False) and not is_windows_autostart_launch():
            logging.info("Opening settings window on startup (packaged build).")
            self._schedule_ms(300, self._show_settings)
        elif self.config.needs_setup():
            logging.info("Opening settings window on startup (first run or missing API key).")
            self._schedule_ms(1000, self._show_settings)
        else:
            self._dismiss_startup_splash()

        self.update_service.subscribe(self._on_update_event)
        self._schedule_ms(
            5000,
            lambda: check_for_updates_in_background(
                None,
                self.config,
                update_service=self.update_service,
                on_restart_to_update=self._restart_to_apply_update,
            ),
        )
        schedule_daily_update_check(
            self._schedule_ms,
            self.config,
            hour=9,
            minute=0,
            update_service=self.update_service,
            on_restart_to_update=self._restart_to_apply_update,
        )

        print("DirectTrans is running. Use system tray icon to access settings.")
        logging.info("DirectTrans initialized and running.")

        self.qt_app.exec()

    def _start_single_instance_listener(self):
        """Poll the signal file for SHOW command from other instances."""
        signal_file = os.path.join(LOG_DIR, 'directtrans.signal')
        if os.path.exists(signal_file):
            try:
                os.remove(signal_file)
            except Exception as e:
                logging.error("Cannot delete signal file %s: %s", signal_file, e)
            else:
                logging.info("Received SHOW signal from filesystem watch.")
                for handler in logging.root.handlers:
                    try:
                        handler.flush()
                    except Exception:
                        pass
                self._show_settings()
        
        # Schedule the next check in 2000ms (restore window doesn't need sub-second responsiveness)
        if getattr(self, "_schedule_ms", None):
            self._schedule_ms(2000, self._start_single_instance_listener)

    def _safe_show_settings(self):
        if getattr(self, "_run_on_main", None):
            self._run_on_main(self._show_settings)

    def _safe_toggle_enabled(self):
        if getattr(self, "_run_on_main", None):
            self._run_on_main(self._toggle_enabled)

    def _safe_quit(self):
        if getattr(self, "_run_on_main", None):
            self._run_on_main(self._quit)

    def _on_hotkey(self, hotkey_config: dict):
        """Debounce rapid hotkeys; latest config wins after debounce window."""
        with self._hotkey_schedule_lock:
            self._pending_hotkey = dict(hotkey_config)
            if self._pending_hotkey_timer is not None:
                self._pending_hotkey_timer.cancel()
            self._pending_hotkey_timer = threading.Timer(
                self._hotkey_debounce_s,
                self._dispatch_debounced_hotkey,
            )
            self._pending_hotkey_timer.daemon = True
            self._pending_hotkey_timer.start()

    def _dispatch_debounced_hotkey(self):
        with self._hotkey_schedule_lock:
            hotkey_config = self._pending_hotkey
            self._pending_hotkey = None
            self._pending_hotkey_timer = None
        if not hotkey_config:
            return
        with self._gen_lock:
            if not self.enabled:
                logging.info("Hotkey pressed but app is paused.")
                return
            if not self._gui_ready:
                return
            self._current_generation += 1
            generation = self._current_generation

        logging.info(
            "Hotkey triggered for language: %s (Mode: %s)",
            hotkey_config.get("target_language_code"),
            hotkey_config.get("mode"),
        )
        threading.Thread(
            target=self._process_translation,
            args=(hotkey_config, generation),
            daemon=True,
        ).start()

    def _show_error_popup(
        self,
        message: str,
        target_lang_name: str,
        target_lang_code: str | None = None,
    ):
        """Helper to display error message in a popup window."""
        if not self._gui_ready:
            return

        def show():
            p = PopupWindow(self.config)
            self._wire_popup(p)
            p.show(
                target_lang=target_lang_name,
                target_lang_code=target_lang_code,
            )
            p.show_error(message)
        self._run_on_main(show)

    def _show_result_popup(
        self,
        translated: str,
        target_lang_name: str,
        target_lang_code: str,
        selected_rtf,
        original_hwnd,
        selected_text: str,
        provider_used: str,
        clipboard_hints: dict | None = None,
        selection_state: dict | None = None,
        truncated: bool = False,
    ):
        def show():
            p = PopupWindow(self.config)
            self._wire_popup(p)
            p.show(
                translated_text=translated,
                target_lang=target_lang_name,
                target_lang_code=target_lang_code,
                original_rtf=selected_rtf,
                original_hwnd=original_hwnd,
                original_text=selected_text,
                provider_key=provider_used,
                clipboard_hints=clipboard_hints,
                selection_state=selection_state,
                truncated=truncated,
            )
        self._run_on_main(show)

    def _process_translation(self, hotkey_config: dict, generation: int):
        """Main translation processing logic."""
        mode = hotkey_config['mode']
        target_lang_code = hotkey_config['target_language_code']
        target_lang_name = hotkey_config['target_language_name']

        from ui.i18n import TRANSLATIONS
        ui_lang = self.config.data.get('ui_language', 'vi')
        msgs = TRANSLATIONS.get(ui_lang, TRANSLATIONS['en'])

        import win32gui
        from win32_user32_hwnd import normalize_hwnd

        try:
            original_hwnd = normalize_hwnd(win32gui.GetForegroundWindow())
        except Exception:
            original_hwnd = None

        # 1. Get selected text (serialized so overlapping hotkeys cannot clobber clipboard)
        with self._clipboard_lock:
            if not self._is_current_generation(generation):
                return
            try:
                selected_text, selected_rtf, clipboard_hints, selection_state = (
                    ClipboardUtil.get_selected_text()
                )
            except Exception as e:
                if not self._is_current_generation(generation):
                    return
                logging.error(f"Failed to get selected text from clipboard: {e}")
                self._show_error_popup(
                    msgs.get('err_clipboard_msg', 'Không thể lấy văn bản từ clipboard.'),
                    target_lang_name,
                    target_lang_code,
                )
                return

        if not self._is_current_generation(generation):
            return

        if not selected_text or not selected_text.strip():
            logging.warning("Selected text is empty or only whitespace.")
            self._show_error_popup(
                msgs.get(
                    'err_clipboard_empty_msg',
                    'Hãy bôi đen đoạn cần dịch, rồi bấm phím tắt dịch.',
                ),
                target_lang_name,
                target_lang_code,
            )
            return

        # 2. If popup mode, show loading popup (API runs in parallel with UI build)
        popup_holder: dict = {"popup": None}

        def _close_stale_popup():
            p = popup_holder.get("popup")
            if p is not None and p._is_alive():
                try:
                    p.close()
                except Exception:
                    pass

        if mode == MODE_POPUP:
            if not self._is_current_generation(generation):
                return
            logging.info("Spawning translation popup window.")

            def create_popup():
                if not self._is_current_generation(generation):
                    return
                self._create_popup_for_translation(
                    popup_holder,
                    loading=True,
                    target_lang=target_lang_name,
                    original_rtf=selected_rtf,
                    target_lang_code=target_lang_code,
                    original_hwnd=original_hwnd,
                    original_text=selected_text,
                    clipboard_hints=clipboard_hints,
                    selection_state=selection_state,
                )

            self._run_on_main(create_popup)

        if not self._is_current_generation(generation):
            if mode == MODE_POPUP:
                self._run_on_main(_close_stale_popup)
            return

        # 3. Translate
        try:
            logging.info(f"Starting translation process to {target_lang_name} ({target_lang_code})...")
            translation = self.translator.translate(
                selected_text,
                target_lang_name,
                target_lang_code,
                preserve_excel_layout=bool(clipboard_hints.get("excel")),
            )
            from translation.layout import finalize_translation_output

            translated, truncated, _, _warnings = finalize_translation_output(
                selected_text,
                text=translation.text,
                provider=translation.provider,
                truncated=translation.truncated,
                warnings=translation.warnings,
                preserve_excel_layout=bool(clipboard_hints.get("excel")),
            )
            provider_used = translation.provider
            logging.info("Translation process completed successfully.")
        except Exception as e:
            if not self._is_current_generation(generation):
                if mode == MODE_POPUP:
                    self._run_on_main(_close_stale_popup)
                return
            err_msg = format_translation_error_title(e, ui_lang)
            logging.error(f"Translation failed: {err_msg}")

            def show_trans_error():
                p = popup_holder.get("popup")
                if not self._is_current_generation(generation):
                    if p is not None and p._is_alive():
                        try:
                            p.close()
                        except Exception:
                            pass
                    return
                if p is not None:
                    if p._is_alive():
                        p.show_error(err_msg)
                else:
                    self._show_error_popup(
                        err_msg,
                        target_lang_name,
                        target_lang_code,
                    )

            if mode == MODE_POPUP:
                self._run_on_main(show_trans_error)
            else:
                self._show_error_popup(
                    err_msg,
                    target_lang_name,
                    target_lang_code,
                )
            return

        if not self._is_current_generation(generation):
            if mode == MODE_POPUP:
                self._run_on_main(_close_stale_popup)
            return

        # 4. Output result
        if mode == MODE_POPUP:
            def _finish_popup():
                p = popup_holder.get("popup")
                if not self._is_current_generation(generation):
                    if p is not None and p._is_alive():
                        try:
                            p.close()
                        except Exception:
                            pass
                    return
                if p is not None:
                    if not p._is_alive():
                        return
                    p.update_text(
                        translated,
                        provider_key=provider_used,
                        truncated=truncated,
                    )
                else:
                    self._show_result_popup(
                        translated,
                        target_lang_name,
                        target_lang_code,
                        selected_rtf,
                        original_hwnd,
                        selected_text,
                        provider_used,
                        clipboard_hints,
                        selection_state,
                        truncated=truncated,
                    )

            if not self._is_current_generation(generation):
                self._run_on_main(_close_stale_popup)
                return
            self._run_on_main(_finish_popup)
        elif mode == MODE_REPLACE:
            if truncated:
                def show_truncated_replace_fallback():
                    if not self._is_current_generation(generation):
                        return
                    p = PopupWindow(self.config)
                    self._wire_popup(p)
                    p.show(
                        translated_text=translated,
                        target_lang=target_lang_name,
                        original_rtf=selected_rtf,
                        target_lang_code=target_lang_code,
                        original_hwnd=original_hwnd,
                        original_text=selected_text,
                        provider_key=provider_used,
                        clipboard_hints=clipboard_hints,
                        selection_state=selection_state,
                        truncated=truncated,
                    )

                self._run_on_main(show_truncated_replace_fallback)
                return
            with self._clipboard_lock:
                if not self._is_current_generation(generation):
                    return
                try:
                    ClipboardUtil.replace_selected_text(
                        translated,
                        selected_rtf,
                        target_lang_code,
                        original_text=selected_text,
                        target_hwnd=original_hwnd,
                        clipboard_hints=clipboard_hints,
                        selection_state=selection_state,
                        align_lines=not clipboard_hints.get("excel"),
                    )
                except Exception as e:
                    logging.exception("Replace paste failed: %s", e)
                    def show_fallback():
                        if not self._is_current_generation(generation):
                            return
                        p = PopupWindow(self.config)
                        self._wire_popup(p)
                        p.show(
                            translated_text=translated,
                            target_lang=target_lang_name,
                            original_rtf=selected_rtf,
                            target_lang_code=target_lang_code,
                            original_hwnd=original_hwnd,
                            original_text=selected_text,
                            provider_key=provider_used,
                            clipboard_hints=clipboard_hints,
                            selection_state=selection_state,
                        )
                    self._run_on_main(show_fallback)

    def _dismiss_startup_splash(self) -> None:
        win32_splash = getattr(self, "_win32_startup_splash", None)
        if win32_splash is not None:
            self._win32_startup_splash = None
            try:
                win32_splash.close()
                win32_splash.wait_until_closed(0.75)
            except Exception:
                logging.exception("Failed to close Win32 startup splash")

        splash = self._startup_splash
        if splash is None:
            return
        self._startup_splash = None
        try:
            splash.finish()
        except Exception:
            logging.exception("Failed to close startup splash")

    def _focus_settings_window(self) -> None:
        if self.settings_window and self.settings_window.is_open():
            self.settings_window.restore_and_focus()

    def _schedule_startup_settings_focus(self) -> None:
        """Packaged exe: splash close and foreground token are async — retry focus."""
        if not getattr(self, "_schedule_ms", None):
            return
        if getattr(sys, "frozen", False):
            for delay in (80, 250, 550):
                self._schedule_ms(delay, self._focus_settings_window)
        else:
            self._schedule_ms(80, self._focus_settings_window)

    def _show_settings(self):
        """Open settings window."""
        if not self._gui_ready:
            return

        try:
            # Close topmost Win32/Qt splash before focusing Settings (packaged exe).
            self._dismiss_startup_splash()
            qt_app = getattr(self, "qt_app", None)
            if qt_app is not None:
                qt_app.processEvents()

            # Reuse existing window (visible, minimized, or hidden to tray)
            if self.settings_window and self.settings_window.is_open():
                logging.info("Settings window already exists. Restoring and focusing.")
                self.settings_window.restore_and_focus()
                self._schedule_startup_settings_focus()
                return

            def on_settings_closed():
                self.settings_window = None

            self.settings_window = SettingsWindow(
                None,
                self.config,
                self._on_settings_saved,
                on_settings_closed,
                self.hotkey_manager,
                on_before_api_test=self.cancel_ongoing_translations,
                on_ui_language_changed=self._refresh_tray_menu,
                update_service=self.update_service,
                on_restart_to_update=self._restart_to_apply_update,
            )
            self.settings_window.show()
            self._schedule_startup_settings_focus()
            logging.info("Settings window opened.")
        except Exception as e:
            logging.exception("Failed to open settings window: %s", e)
        finally:
            self._dismiss_startup_splash()

    @staticmethod
    def _parse_autostart_command(reg_value: str) -> tuple[str, str]:
        """Return (exe_path, remaining_args) from a Windows Run registry command line."""
        from autostart_util import parse_autostart_command

        return parse_autostart_command(reg_value)

    def _heal_auto_start_path(self):
        """Clean legacy portable Run entries and keep installed autostart path healthy."""
        if not getattr(sys, 'frozen', False):
            return
        auto_start_enabled = bool(self.config.is_auto_start())
        try:
            import winreg
            from autostart_util import (
                RUN_REG_SUBKEY,
                RUN_REG_VALUE,
                cleanup_legacy_autostart_in_key,
                is_legacy_portable_exe,
                resolve_autostart_target,
            )
            from constants import WINDOWS_AUTOSTART_ARG

            expected_exe = resolve_autostart_target(sys.executable)
            exclude_exe = expected_exe if auto_start_enabled else None

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                RUN_REG_SUBKEY,
                0,
                winreg.KEY_READ | winreg.KEY_SET_VALUE,
            ) as key:
                cleanup_legacy_autostart_in_key(key, exclude_exe=exclude_exe)
                if not auto_start_enabled:
                    try:
                        current_val, _ = winreg.QueryValueEx(key, RUN_REG_VALUE)
                    except FileNotFoundError:
                        return
                    registered_path, _ = self._parse_autostart_command(current_val)
                    if registered_path and (
                        os.path.normcase(os.path.normpath(registered_path))
                        == os.path.normcase(os.path.normpath(expected_exe))
                        or is_legacy_portable_exe(registered_path)
                    ):
                        try:
                            winreg.DeleteValue(key, RUN_REG_VALUE)
                            logging.info(
                                "Removed stale auto-start registry entry while auto_start=False."
                            )
                        except FileNotFoundError:
                            pass
                    return

                current_val, _ = winreg.QueryValueEx(key, RUN_REG_VALUE)

            registered_path, remainder = self._parse_autostart_command(current_val)
            needs_flag = WINDOWS_AUTOSTART_ARG not in remainder.split()
            path_mismatch = (
                not registered_path
                or os.path.normcase(os.path.normpath(registered_path))
                != os.path.normcase(os.path.normpath(expected_exe))
            )
            if path_mismatch or needs_flag:
                logging.info(
                    "Auto-start registry outdated (%s), rewriting with %s.",
                    current_val,
                    WINDOWS_AUTOSTART_ARG,
                )
                self.config.set_auto_start(True)
        except FileNotFoundError:
            if auto_start_enabled:
                logging.info("Auto-start registry entry missing, re-creating.")
                self.config.set_auto_start(True)
        except Exception as e:
            logging.warning(f"Failed to heal auto-start path: {e}")

    def _refresh_tray_menu(self) -> None:
        if self.tray:
            try:
                self.tray._schedule_menu_refresh()
            except Exception:
                pass

    def _on_settings_saved(self):
        """Callback after settings are saved."""
        if self.hotkey_manager and self.enabled:
            self.hotkey_manager.reload()

    def _toggle_enabled(self):
        """Toggle translation on/off."""
        self.enabled = not self.enabled
        if self.hotkey_manager:
            if self.enabled:
                self.hotkey_manager.register_all()
            else:
                self.hotkey_manager.unregister_all()

    def _on_update_event(self, event_name: str, payload: dict) -> None:
        if event_name != "update_ready":
            return
        ver = str(payload.get("version", "") or "")
        if not ver or ver == self._ready_prompt_shown_for:
            return
        self._ready_prompt_shown_for = ver

        def _prompt():
            from ui.qt.updater_dialog import show_update_ready_dialog

            show_update_ready_dialog(
                self.config,
                ver,
                on_restart=self._restart_to_apply_update,
            )

        run_on_main = getattr(self, "_run_on_main", None)
        if run_on_main:
            run_on_main(_prompt)

    def _restart_to_apply_update(self) -> None:
        from config import is_windows_autostart_launch

        if self.update_service.request_apply_on_restart(autostart=is_windows_autostart_launch()):
            self._quit(exit_reason="apply")

    def _quit(self, exit_reason: str = "user_quit"):
        """
        Quit the application. 
        Note: os._exit(0) is used to forcefully terminate all threads, 
        including the Windows message loop in HotkeyManager and systray loop,
        preventing the app from hanging in the background.
        """
        logging.info("=== DirectTrans Shutting Down (%s) ===", exit_reason)
        self._record_launch_exit_if_managed(reason=exit_reason)
        self._dismiss_startup_splash()
        if self.hotkey_manager:
            self.hotkey_manager.stop()
        if self.tray:
            self.tray.stop()
        if getattr(self, "translator", None):
            try:
                self.translator.close()
            except Exception:
                logging.exception("Failed to close translation HTTP sessions")
        if hasattr(sys, 'app_mutex') and sys.app_mutex:
            try:
                win32api.CloseHandle(sys.app_mutex)
            except Exception:
                pass
        if getattr(self, "qt_app", None):
            self.qt_app.quit()
        # Wait for any in-flight config write to complete before forceful exit
        cfg_lock = getattr(getattr(self, "config", None), "_lock", None)
        if cfg_lock is not None:
            try:
                with cfg_lock:
                    pass
            except Exception:
                pass
        for handler in list(logging.root.handlers):
            try:
                handler.flush()
            except Exception:
                pass
        try:
            logging.shutdown()
        except Exception:
            pass
        os._exit(0)


def run_app(win32_startup_splash=None) -> None:
    """Entry from bootstrap.py (exe) or ``python main.py`` (dev)."""
    if getattr(sys, "frozen", False):
        _boot_trace("boot: before kill_old_processes")
        kill_old_processes()
        _boot_trace("boot: after kill_old_processes")
    check_single_instance()
    _boot_trace("boot: after check_single_instance")

    app = DirectTransApp()
    app._record_launch_identity_if_managed()
    app._win32_startup_splash = win32_startup_splash

    from config import is_windows_autostart_launch

    if app.update_service.apply_pending_at_startup(autostart=is_windows_autostart_launch()):
        app._record_launch_exit_if_managed(reason="apply")
        app._dismiss_startup_splash()
        if hasattr(sys, "app_mutex") and sys.app_mutex:
            try:
                win32api.CloseHandle(sys.app_mutex)
            except Exception:
                pass
        os._exit(0)

    app.run()


if __name__ == "__main__":
    run_app()
