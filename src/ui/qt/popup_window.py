"""Translation result popup (Qt, themed)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import os
import re
import sys
import threading
import time

import shiboken6
from PySide6.QtCore import QEvent, Qt, QTimer, QPoint
from PySide6.QtGui import QCursor, QFont, QGuiApplication, QIcon, QColor, QIntValidator, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from constants import (
    POPUP_WINDOW_MIN_HEIGHT,
    POPUP_WINDOW_MIN_WIDTH,
    PROVIDERS_NEED_API_KEY,
)
from font_mapper import FontMapper
from ui.i18n import PROVIDERS, provider_display_name, theme_label_for
from ui.qt.dispatch import run_on_main
from ui.qt.theme import qss_for, THEME_IDS
from ui.qt.widgets import apply_premium_app, fit_combo_to_contents
from win32_user32_hwnd import ensure_user32_hwnd_signatures

STATE_LOADING = "loading"
STATE_READY = "ready"
STATE_ERROR = "error"

POPUP_FONT_SIZE_MIN = 9
POPUP_FONT_SIZE_MAX = 36
POPUP_WINDOW_DEFAULT_WIDTH = 810
POPUP_WINDOW_DEFAULT_HEIGHT = 546

WM_ENTERSIZEMOVE = 0x0231
WM_EXITSIZEMOVE = 0x0232
HTNOWHERE = 0
EVENT_SYSTEM_FOREGROUND = 0x0003
WINEVENT_OUTOFCONTEXT = 0x0000
WH_MOUSE_LL = 14
WM_LBUTTONDOWN = 0x0201
WM_RBUTTONDOWN = 0x0204
WM_MBUTTONDOWN = 0x0207
_OUTSIDE_CLICK_GRACE_SEC = 0.25

_foreground_watch_timer: QTimer | None = None
_win_event_hook_handle = None
_win_event_proc_ref = None
_mouse_hook_handle = None
_mouse_hook_proc_ref = None
_click_poll_timer: QTimer | None = None
_left_button_was_down = False
_OUR_PROCESS_ID = os.getpid()

LRESULT = ctypes.c_ssize_t
LowLevelMouseProc = ctypes.WINFUNCTYPE(
    LRESULT,
    ctypes.c_int,
    wintypes.WPARAM,
    wintypes.LPARAM,
)
WinEventProc = ctypes.WINFUNCTYPE(
    None,
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.HWND,
    wintypes.LONG,
    wintypes.LONG,
    wintypes.DWORD,
    wintypes.DWORD,
)


def _configure_win32_hook_signatures() -> None:
    if sys.platform != "win32":
        return
    try:
        ensure_user32_hwnd_signatures()
        user32 = ctypes.windll.user32
        user32.SetWindowsHookExW.argtypes = [
            ctypes.c_int,
            LowLevelMouseProc,
            wintypes.HINSTANCE,
            wintypes.DWORD,
        ]
        user32.SetWindowsHookExW.restype = wintypes.HANDLE
        user32.CallNextHookEx.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.CallNextHookEx.restype = LRESULT
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
        user32.UnhookWindowsHookEx.restype = wintypes.BOOL
        user32.SetWinEventHook.argtypes = [
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HMODULE,
            WinEventProc,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        user32.SetWinEventHook.restype = wintypes.HANDLE
        user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
        user32.UnhookWinEvent.restype = wintypes.BOOL
        user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        user32.GetAsyncKeyState.restype = ctypes.c_short
    except Exception:
        logging.debug("Failed to configure Win32 hook signatures", exc_info=True)


_configure_win32_hook_signatures()


def _is_qt_valid(obj) -> bool:
    return obj is not None and shiboken6.isValid(obj)


# List lines from Word/PPT often use "\t" after the marker; QTextEdit default tab stops are very wide.
_LIST_MARKER_TAB_RE = re.compile(
    r"(?m)^( *)([•\u2022\u25E6\u25AA\u25CF\-*+]|\d{1,3}[.)])\t",
)


def format_popup_display_text(text: str) -> str:
    """Display-only: tighten marker + tab gaps in the popup without changing stored translation."""

    if not text or "\t" not in text:
        return text

    def _marker_tab_to_space(match: re.Match[str]) -> str:
        return f"{match.group(1)}{match.group(2)} "

    return _LIST_MARKER_TAB_RE.sub(_marker_tab_to_space, text)


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", _POINT),
        ("mouseData", ctypes.c_ulong),
        ("flags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


def _hwnd_int(hwnd) -> int:
    if not hwnd:
        return 0
    try:
        return int(hwnd)
    except (TypeError, ValueError):
        return 0


def _hwnd_process_id(hwnd: int | None) -> int | None:
    if not hwnd:
        return None
    try:
        import win32gui
        import win32process

        hwnd = _hwnd_int(hwnd)
        if not hwnd or not win32gui.IsWindow(hwnd):
            return None
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        return int(pid) if pid else None
    except Exception:
        return None


def _root_hwnd(hwnd: int | None) -> int | None:
    hwnd = _hwnd_int(hwnd)
    if not hwnd:
        return None
    try:
        import win32con
        import win32gui

        if not win32gui.IsWindow(hwnd):
            return None
        root = win32gui.GetAncestor(hwnd, win32con.GA_ROOT)
        return _hwnd_int(root) if root else None
    except Exception:
        return None


def _current_foreground_hwnd() -> int:
    try:
        import ctypes

        return _hwnd_int(ctypes.windll.user32.GetForegroundWindow())
    except Exception:
        return 0


def _any_popup_visible() -> bool:
    return any(_is_qt_valid(p.window) and p.window.isVisible() for p in QtPopupWindow.open_popups)


def _any_popup_in_size_move() -> bool:
    return any(getattr(p, "_in_size_move", False) for p in QtPopupWindow.open_popups)


def _screen_lparam(screen_x: int, screen_y: int) -> int:
    x = int(screen_x) & 0xFFFF
    y = int(screen_y) & 0xFFFF
    return x | (y << 16)


def _widget_dpr(widget: QWidget | None) -> float:
    if _is_qt_valid(widget):
        try:
            dpr = float(widget.devicePixelRatioF() or 1.0)
            if dpr > 0:
                return dpr
        except Exception:
            pass
    screen = QGuiApplication.primaryScreen()
    if screen is not None:
        try:
            dpr = float(screen.devicePixelRatio() or 1.0)
            if dpr > 0:
                return dpr
        except Exception:
            pass
    return 1.0


def _physical_to_logical_point(phys_x: int, phys_y: int, widget: QWidget | None = None) -> QPoint:
    dpr = _widget_dpr(widget)
    return QPoint(int(round(phys_x / dpr)), int(round(phys_y / dpr)))


def _win32_rect_contains(widget: QWidget, phys_x: int, phys_y: int) -> bool | None:
    """Return True/False if widget has a real Win32 HWND, else None to fall back to Qt geometry."""
    try:
        import win32gui

        hwnd = _hwnd_int(widget.winId())
        if not hwnd or not win32gui.IsWindow(hwnd):
            return None
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        return left <= phys_x < right and top <= phys_y < bottom
    except Exception:
        return None


def _widget_contains_screen_point(
    widget: QWidget,
    screen_x: int,
    screen_y: int,
    *,
    is_physical: bool = False,
) -> bool:
    if not _is_qt_valid(widget) or not widget.isVisible():
        return False
    if is_physical:
        native_hit = _win32_rect_contains(widget, int(screen_x), int(screen_y))
        if native_hit is not None:
            return native_hit
        logical_pt = _physical_to_logical_point(int(screen_x), int(screen_y), widget)
        return widget.frameGeometry().contains(logical_pt)
    return widget.frameGeometry().contains(QPoint(int(screen_x), int(screen_y)))


def _popup_win32_hit_test(popup: "QtPopupWindow", screen_x: int, screen_y: int) -> int | None:
    win = popup.window
    if not _is_qt_valid(win) or not win.isVisible():
        return None
    try:
        import win32con
        import win32gui

        hwnd = int(win.winId())
        if not win32gui.IsWindow(hwnd):
            return None
        return int(
            win32gui.SendMessage(
                hwnd,
                win32con.WM_NCHITTEST,
                0,
                _screen_lparam(screen_x, screen_y),
            )
        )
    except Exception:
        return None


def _screen_point_hits_popup_ui(
    screen_x: int,
    screen_y: int,
    *,
    is_physical: bool = False,
) -> bool:
    """Hit-test popup & color picker; handles both Qt logical and Win32 physical coords."""
    if _any_popup_in_size_move():
        return True
    for popup in QtPopupWindow.open_popups:
        win = popup.window
        if _is_qt_valid(win) and win.isVisible():
            if _widget_contains_screen_point(win, screen_x, screen_y, is_physical=is_physical):
                return True
            if is_physical:
                phys_x, phys_y = int(screen_x), int(screen_y)
            else:
                dpr = _widget_dpr(win)
                phys_x = int(round(screen_x * dpr))
                phys_y = int(round(screen_y * dpr))
            ht = _popup_win32_hit_test(popup, phys_x, phys_y)
            if ht is not None and ht != HTNOWHERE:
                return True
        picker = getattr(popup, "_color_picker", None)
        if _is_qt_valid(picker) and picker.isVisible():
            if _widget_contains_screen_point(picker, screen_x, screen_y, is_physical=is_physical):
                return True
    return False




def _popup_window_hwnd(popup: "QtPopupWindow") -> int | None:
    if not _is_qt_valid(popup.window):
        return None
    try:
        return _hwnd_int(popup.window.winId())
    except Exception:
        return None


def resolve_popup_show_targets(
    original_hwnd: int | None, open_popups: list
) -> tuple[int | None, int | None, bool]:
    """If translating from inside another popup, inherit source root and drop replace HWND."""
    inherited_source = None
    from_popup = False
    if original_hwnd:
        oh = _hwnd_int(original_hwnd)
        for pop in open_popups:
            pw = _popup_window_hwnd(pop)
            if pw and (oh == pw or _root_hwnd(oh) == pw):
                inherited_source = pop._source_root_hwnd
                from_popup = True
                break
    if from_popup:
        return None, inherited_source, True
    return original_hwnd, (_root_hwnd(original_hwnd) if original_hwnd else None), False


def _apply_foreground_to_popups(fg_hwnd: int) -> None:
    if not fg_hwnd or not QtPopupWindow.open_popups or not _any_popup_visible():
        return
    for popup in list(QtPopupWindow.open_popups):
        if not _is_qt_valid(popup.window) or not popup.window.isVisible():
            continue
        if popup._should_keep_visible_for_foreground(fg_hwnd):
            continue
        logging.info(
            "Hiding translation popup: foreground left source window (fg=%#x)",
            fg_hwnd,
        )
        popup.dismiss()


def _check_popup_foreground() -> None:
    if not QtPopupWindow.open_popups:
        _stop_foreground_watch()
        return
    if not _any_popup_visible():
        return
    _apply_foreground_to_popups(_current_foreground_hwnd())


def _handle_outside_click(screen_x: int, screen_y: int, *, is_physical: bool = False) -> None:
    if not _any_popup_visible():
        return
    if _any_popup_in_size_move():
        return
    now = time.monotonic()
    if _screen_point_hits_popup_ui(screen_x, screen_y, is_physical=is_physical):
        return
    for popup in list(QtPopupWindow.open_popups):
        if not _is_qt_valid(popup.window) or not popup.window.isVisible():
            continue
        if now < getattr(popup, "_outside_click_grace_until", 0.0):
            continue
        logging.info("Hiding translation popup: click outside")
        popup.dismiss()
        return


def _poll_mouse_for_outside_click() -> None:
    global _left_button_was_down
    if not _any_popup_visible():
        _left_button_was_down = False
        return
    down = bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
    if down and not _left_button_was_down:
        pos = QCursor.pos()
        _handle_outside_click(pos.x(), pos.y(), is_physical=False)
    _left_button_was_down = down


def _mouse_hook_callback(nCode, wParam, lParam):
    try:
        if nCode >= 0 and wParam in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN):
            info = ctypes.cast(lParam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
            x, y = info.pt.x, info.pt.y
            run_on_main(lambda px=x, py=y: _handle_outside_click(px, py, is_physical=True))
    except Exception:
        logging.exception("Low-level mouse hook failed")
    try:
        return ctypes.windll.user32.CallNextHookEx(_mouse_hook_handle, nCode, wParam, lParam)
    except Exception:
        return 0


def _ensure_mouse_hook() -> None:
    global _mouse_hook_handle, _mouse_hook_proc_ref
    if _mouse_hook_handle:
        return
    try:
        _mouse_hook_proc_ref = LowLevelMouseProc(_mouse_hook_callback)
        _mouse_hook_handle = ctypes.windll.user32.SetWindowsHookExW(
            WH_MOUSE_LL,
            _mouse_hook_proc_ref,
            None,
            0,
        )
        if not _mouse_hook_handle:
            logging.warning("SetWindowsHookExW(WH_MOUSE_LL) failed")
    except Exception:
        logging.exception("Failed to install outside-click mouse hook")


def _win_event_callback(hWinEventHook, event, hwnd, idObject, idChild, dwEventThread, dwmsEventTime):
    try:
        fg = _hwnd_int(hwnd)
        if fg:
            run_on_main(lambda h=fg: _apply_foreground_to_popups(h))
    except Exception:
        logging.exception("WinEvent foreground callback failed")


def _ensure_win_event_hook() -> None:
    global _win_event_hook_handle, _win_event_proc_ref
    if _win_event_hook_handle:
        return
    try:
        _win_event_proc_ref = WinEventProc(_win_event_callback)
        _win_event_hook_handle = ctypes.windll.user32.SetWinEventHook(
            EVENT_SYSTEM_FOREGROUND,
            EVENT_SYSTEM_FOREGROUND,
            None,
            _win_event_proc_ref,
            0,
            0,
            WINEVENT_OUTOFCONTEXT,
        )
        if not _win_event_hook_handle:
            logging.warning("SetWinEventHook(EVENT_SYSTEM_FOREGROUND) failed; timer fallback only")
    except Exception:
        logging.exception("Failed to install foreground WinEvent hook")


def _start_foreground_watch() -> None:
    global _foreground_watch_timer, _click_poll_timer
    _ensure_win_event_hook()
    _ensure_mouse_hook()
    app = QApplication.instance()
    if app is None:
        return
    if _foreground_watch_timer is None:
        _foreground_watch_timer = QTimer(app)
        _foreground_watch_timer.setInterval(400)
        _foreground_watch_timer.timeout.connect(_check_popup_foreground)
    _foreground_watch_timer.start()
    if _click_poll_timer is None:
        _click_poll_timer = QTimer(app)
        _click_poll_timer.setInterval(50)
        _click_poll_timer.timeout.connect(_poll_mouse_for_outside_click)
    _click_poll_timer.start()


def _schedule_stop_foreground_watch() -> None:
    """Defer hook teardown so WH_MOUSE_LL / WinEvent callbacks can finish safely."""
    if _any_popup_visible():
        return
    app = QApplication.instance()
    if app is None:
        _stop_foreground_watch()
        return

    def _maybe_stop() -> None:
        if not _any_popup_visible():
            _stop_foreground_watch()

    QTimer.singleShot(0, _maybe_stop)


def _stop_foreground_watch() -> None:
    global _foreground_watch_timer, _win_event_hook_handle, _mouse_hook_handle, _click_poll_timer
    if _foreground_watch_timer is not None:
        _foreground_watch_timer.stop()
        try:
            _foreground_watch_timer.deleteLater()
        except Exception:
            pass
        _foreground_watch_timer = None
    if _click_poll_timer is not None:
        _click_poll_timer.stop()
        try:
            _click_poll_timer.deleteLater()
        except Exception:
            pass
        _click_poll_timer = None
    if _win_event_hook_handle:
        try:
            ctypes.windll.user32.UnhookWinEvent(_win_event_hook_handle)
        except Exception:
            logging.exception("UnhookWinEvent failed")
        _win_event_hook_handle = None
    if _mouse_hook_handle:
        try:
            ctypes.windll.user32.UnhookWindowsHookEx(_mouse_hook_handle)
        except Exception:
            logging.exception("UnhookWindowsHookEx failed")
        _mouse_hook_handle = None


class _ThemedPopupWidget(QWidget):
    """Top-level popup widget with Esc key dismiss (after user clicks into the popup)."""

    def __init__(self, owner, parent=None, flags=Qt.WindowType.Widget):
        super().__init__(parent, flags)
        self.owner = owner

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.MouseButtonPress:
            focus_target = obj if isinstance(obj, QWidget) else None
            self.owner.engage_popup_focus(focus_target)
        return False

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            if self.owner.is_popup_focus_engaged() and not self.owner.is_popup_lock_enabled():
                self.owner.close()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        if self.owner is not None and not getattr(self.owner, "_closing", False):
            self.owner.close()
        event.accept()

    def nativeEvent(self, eventType, message):
        if eventType in (b"windows_generic_MSG", "windows_generic_MSG"):
            try:
                import ctypes.wintypes

                msg = ctypes.wintypes.MSG.from_address(int(message))
                if msg.message == WM_ENTERSIZEMOVE:
                    self.owner._in_size_move = True
                elif msg.message == WM_EXITSIZEMOVE:
                    self.owner._in_size_move = False
                    self.owner._clamp_window_size()
                    self.owner._save_popup_window_size()
            except Exception:
                logging.debug("nativeEvent size-move handling failed", exc_info=True)
        return super().nativeEvent(eventType, message)


def _install_popup_click_focus(root: QWidget) -> None:
    """Any click on the popup engages keyboard focus without stealing it on initial show."""
    if not isinstance(root, _ThemedPopupWidget):
        return
    root.installEventFilter(root)
    for child in root.findChildren(QWidget):
        child.installEventFilter(root)


def _make_swatch_icon(color_hex: str, size: int = 14) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(color_hex))
    p.setPen(QPen(QColor(255, 255, 255, 90), 1))
    p.drawRoundedRect(0, 0, size - 1, size - 1, 3, 3)
    p.end()
    return QIcon(pm)

class QtPopupWindow:
    open_popups: list[QtPopupWindow] = []

    TRANSLATIONS = {
        "vi": {
            "title_prefix": "Dịch",
            "replace_btn": "✏ Thay thế",
            "copy_btn": "📋 Copy",
            "copied_feedback": "✓ Đã copy!",
            "loading": "⏳ Đang dịch...",
            "replace_error": "Lỗi thay thế:",
            "status_by": "Dịch bởi {provider}",
            "font_style_label": "Màu & cỡ chữ",
            "color_picker_tip": "Chọn màu chữ kết quả dịch",
            "font_decrease_tip": "Giảm cỡ chữ",
            "font_increase_tip": "Tăng cỡ chữ",
            "font_size_edit_tip": "Nhấp để gõ cỡ chữ (9–36)",
            "err_api_key_msg": "Vui lòng mở Settings để nhập API Key.",
            "truncated_banner": (
                "⚠ Bản dịch có thể bị cắt ngắn (truncated). "
                "Replace bị tắt — bạn vẫn có thể Copy."
            ),
            "lock_btn": "Khóa popup",
            "lock_tip_on": "Giữ popup đến khi bạn bấm đóng (✕)",
            "lock_tip_off": "Tự ẩn khi click ngoài hoặc đổi cửa sổ",
        },
        "en": {
            "title_prefix": "Translate",
            "replace_btn": "✏ Replace",
            "copy_btn": "📋 Copy",
            "copied_feedback": "✓ Copied!",
            "loading": "Translating...",
            "replace_error": "Replacement error:",
            "status_by": "Translated by {provider}",
            "font_style_label": "Font color & size",
            "color_picker_tip": "Choose result text color",
            "font_decrease_tip": "Decrease font size",
            "font_increase_tip": "Increase font size",
            "font_size_edit_tip": "Click to type font size (9–36)",
            "err_api_key_msg": "Please open Settings to enter your API Key.",
            "truncated_banner": (
                "⚠ Translation may be incomplete (truncated). "
                "Replace is disabled — you can still Copy."
            ),
            "lock_btn": "Lock Popup",
            "lock_tip_on": "Keep popup open until you close it (✕)",
            "lock_tip_off": "Auto-hide on outside click or app switch",
        },
        "ko": {
            "title_prefix": "번역",
            "replace_btn": "✏ 바꾸기",
            "copy_btn": "📋 복사",
            "copied_feedback": "✓ 복사됨!",
            "loading": "⏳ 번역 중...",
            "replace_error": "교체 오류:",
            "status_by": "{provider}로 번역됨",
            "font_style_label": "글자 색·크기",
            "color_picker_tip": "번역 결과 글자 색 선택",
            "font_decrease_tip": "글자 크기 줄이기",
            "font_increase_tip": "글자 크기 늘리기",
            "font_size_edit_tip": "클릭하여 글자 크기 입력 (9–36)",
            "err_api_key_msg": "설정에서 API 키를 입력해 주세요.",
            "truncated_banner": (
                "⚠ 번역이 잘릴 수 있습니다 (truncated). "
                "바꾸기는 비활성화됩니다 — 복사는 가능합니다."
            ),
            "lock_btn": "팝업 잠금",
            "lock_tip_on": "닫기(✕)를 누를 때까지 팝업 유지",
            "lock_tip_off": "바깥 클릭 또는 앱 전환 시 자동 숨김",
        },
        "zh": {
            "title_prefix": "翻译",
            "replace_btn": "✏ 替换",
            "copy_btn": "📋 复制",
            "copied_feedback": "✓ 已复制!",
            "loading": "⏳ 正在翻译...",
            "replace_error": "替换错误:",
            "status_by": "由 {provider} 翻译",
            "font_style_label": "字体颜色与大小",
            "color_picker_tip": "选择译文文字颜色",
            "font_decrease_tip": "减小字号",
            "font_increase_tip": "增大字号",
            "font_size_edit_tip": "点击输入字号 (9–36)",
            "err_api_key_msg": "请打开设置输入您的 API 密钥。",
            "truncated_banner": (
                "⚠ 译文可能不完整（已截断）。"
                "替换已禁用 — 您仍可复制。"
            ),
            "lock_btn": "锁定弹窗",
            "lock_tip_on": "保持弹窗直到您点击关闭 (✕)",
            "lock_tip_off": "点击外部或切换应用时自动隐藏",
        },
        "ja": {
            "title_prefix": "翻訳",
            "replace_btn": "✏ 置換",
            "copy_btn": "📋 コピー",
            "copied_feedback": "✓ コピー完了!",
            "loading": "⏳ 翻訳中...",
            "replace_error": "置換エラー:",
            "status_by": "{provider} で翻訳",
            "font_style_label": "文字色とサイズ",
            "color_picker_tip": "翻訳結果の文字色を選択",
            "font_decrease_tip": "文字サイズを小さく",
            "font_increase_tip": "文字サイズを大きく",
            "font_size_edit_tip": "クリックしてサイズ入力 (9–36)",
            "err_api_key_msg": "設定画面で API キーを入力してください。",
            "truncated_banner": (
                "⚠ 翻訳が途中で切れている可能性があります (truncated)。"
                "置換は無効です — コピーはできます。"
            ),
            "lock_btn": "ポップアップをロック",
            "lock_tip_on": "閉じる (✕) までポップアップを表示",
            "lock_tip_off": "外側クリックやアプリ切替で自動的に隠す",
        },
    }

    def __init__(self, root=None, config=None):
        if config is None and root is not None and hasattr(root, "data"):
            config = root
            root = None
        self.config = config
        self.window: QWidget | None = None
        self.text_widget: QTextEdit | None = None
        self.original_rtf = None
        self.original_text = None
        self.target_lang_code = None
        self.target_lang_name = None
        self.translated_text = None
        self.provider_key = None
        self.provider_combo: QComboBox | None = None
        self._provider_map: dict[str, str] = {}
        self._provider_rev: dict[str, str] = {}
        self._provider_notice: QLabel | None = None
        self._provider_change_callback = None
        self._clipboard_lock = None
        self._retranslate_token = 0
        self.copy_btn: QPushButton | None = None
        self.replace_btn: QPushButton | None = None
        self.color_btn: QPushButton | None = None
        self.size_input: QLineEdit | None = None
        self._color_picker = None
        self._current_font_color = "#B1B9E5"
        self._current_font_size = 12
        self.original_hwnd = None
        self.clipboard_hints = None
        self.selection_state = None
        self._copy_reset_timer: QTimer | None = None
        self._error_message: str | None = None
        self._truncated = False
        self._state = STATE_READY
        self._popup_focus_engaged = False
        self._source_root_hwnd: int | None = None
        self._outside_click_grace_until = 0.0
        self._in_size_move = False
        self._closing = False
        self._replace_closing = False
        self._replace_in_progress = False
        self._lock_label: QLabel | None = None
        self._lock_switch: QCheckBox | None = None
        self._generation_invalidator = None

    def set_generation_invalidator(self, callback) -> None:
        self._generation_invalidator = callback

    def is_popup_lock_enabled(self) -> bool:
        if not self.config:
            return False
        return self.config.get_popup_lock_enabled()

    @classmethod
    def find_lock_reuse_target(cls) -> "QtPopupWindow | None":
        for popup in list(cls.open_popups):
            if popup.has_reusable_window():
                return popup
        return None

    def has_reusable_window(self) -> bool:
        return _is_qt_valid(self.window)

    def _ui_lang(self) -> str:
        return self.config.data.get("ui_language", "vi") if self.config else "vi"

    def _t(self):
        return self.TRANSLATIONS.get(self._ui_lang(), self.TRANSLATIONS["en"])

    @classmethod
    def popup_translation_languages(cls) -> tuple[str, ...]:
        return tuple(cls.TRANSLATIONS.keys())

    @classmethod
    def popup_translation_keys(cls, lang: str) -> frozenset[str]:
        return frozenset(cls.TRANSLATIONS[lang].keys())

    def _notify_replace_failure(self, detail: str, *, replace_error_prefix: str) -> None:
        """User-visible error when popup is already closed (Lock ON + Replace fail)."""
        message = f"{replace_error_prefix} {detail}".strip()
        logging.error("Replace failed (popup dismissed): %s", message)
        try:
            from PySide6.QtWidgets import QMessageBox

            title = replace_error_prefix.rstrip(":：").strip() or "Replace"
            QMessageBox.warning(None, title, message)
        except Exception:
            logging.exception("Could not show replace failure dialog")

    def _ensure_app(self):
        if QApplication.instance() is None:
            app = QApplication([])
            apply_premium_app(app)

    def show(
        self,
        translated_text: str = None,
        loading: bool = False,
        source_lang: str = "",
        target_lang: str = "",
        original_rtf: bytes = None,
        target_lang_code: str = None,
        original_hwnd: int = None,
        original_text: str = None,
        provider_key: str = None,
        clipboard_hints: dict | None = None,
        selection_state: dict | None = None,
        truncated: bool = False,
    ):
        self._ensure_app()
        self._closing = False
        self._replace_closing = False
        self._replace_in_progress = False
        self._error_message = None
        self._truncated = bool(truncated)
        self._popup_focus_engaged = False
        self._outside_click_grace_until = time.monotonic() + _OUTSIDE_CLICK_GRACE_SEC
        self.original_rtf = original_rtf
        self.original_text = original_text
        self.clipboard_hints = clipboard_hints
        self.selection_state = selection_state
        self.target_lang_code = target_lang_code
        self.target_lang_name = target_lang or ""
        self.translated_text = translated_text
        self.provider_key = provider_key
        resolved_hwnd, resolved_root, _from_popup = resolve_popup_show_targets(
            original_hwnd, list(QtPopupWindow.open_popups)
        )

        for p in list(QtPopupWindow.open_popups):
            p.close(invalidate_async=False)
        QtPopupWindow.open_popups.clear()

        self.original_hwnd = resolved_hwnd
        self._source_root_hwnd = resolved_root

        t = self._t()
        ui_lang = self._ui_lang()
        ui_font_family = FontMapper.get_font(ui_lang)
        content_font_family = FontMapper.get_font(target_lang_code if target_lang_code else "en")

        win = _ThemedPopupWidget(
            self,
            None,
            Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint,
        )
        win.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        win.setObjectName("popupRoot")
        win.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        theme_id = self.config.get_ui_theme() if self.config else "midnight_gold"
        win.setStyleSheet(qss_for(theme_id))

        target_lang_display = self._localized_target_name(ui_lang, target_lang, target_lang_code)
        title = f"{t['title_prefix']} → {target_lang_display}" if target_lang_display else "DirectTrans"
        win.setWindowTitle(title)
        screen_for_min = self._screen_at_cursor()
        if screen_for_min is not None:
            avail_min = screen_for_min.availableGeometry()
            win.setMinimumSize(
                min(POPUP_WINDOW_MIN_WIDTH, avail_min.width()),
                min(POPUP_WINDOW_MIN_HEIGHT, avail_min.height()),
            )
        else:
            win.setMinimumSize(POPUP_WINDOW_MIN_WIDTH, POPUP_WINDOW_MIN_HEIGHT)

        self._apply_popup_window_size(win)

        icon_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "assets", "icon.ico"
        )
        if os.path.exists(icon_path):
            win.setWindowIcon(QIcon(icon_path))

        main = QVBoxLayout(win)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)

        popup_style = self.config.get_popup_style(theme_id) if self.config else {"color": "#B1B9E5", "size": 12}
        self._current_font_color = popup_style.get("color", "#B1B9E5")
        self._current_font_size = popup_style.get("size", 12)

        header_container = QWidget()
        header_container.setObjectName("popupHeaderContainer")
        header = QHBoxLayout(header_container)
        header.setContentsMargins(12, 10, 12, 10)
        header.setSpacing(6)
        from PySide6.QtWidgets import QSizePolicy

        self.provider_combo = QComboBox()
        self.provider_combo.setObjectName("themeCombo")
        self.provider_combo.setFixedHeight(24)
        self.provider_combo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._provider_map = {label: key for label, key in PROVIDERS}
        self._provider_rev = {key: label for label, key in PROVIDERS}
        for label, _key in PROVIDERS:
            self.provider_combo.addItem(label, _key)
        cur_provider = self.provider_key or (
            self.config.get_provider() if self.config else PROVIDERS[0][1]
        )
        idx = self.provider_combo.findData(cur_provider)
        if idx < 0:
            idx = 0
        self.provider_combo.setCurrentIndex(idx)
        self.provider_key = self.provider_combo.currentData()
        self.provider_combo.currentIndexChanged.connect(self._on_provider_combo_changed)
        if hasattr(self.provider_combo, "view") and self.provider_combo.view():
            self.provider_combo.view().setTextElideMode(Qt.TextElideMode.ElideNone)
        fit_combo_to_contents(self.provider_combo, padding=28)
        header.addWidget(self.provider_combo, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addSpacing(6)

        lock_row = QWidget()
        lock_row.setObjectName("lockControl")
        lock_row_layout = QHBoxLayout(lock_row)
        lock_row_layout.setContentsMargins(0, 0, 0, 0)
        lock_row_layout.setSpacing(6)
        self._lock_label = QLabel(t.get("lock_btn", "Lock Popup"))
        self._lock_label.setObjectName("lockLabel")
        self._lock_switch = QCheckBox()
        self._lock_switch.setObjectName("popupLockSwitch")
        self._lock_switch.setCursor(Qt.CursorShape.PointingHandCursor)
        self._lock_switch.toggled.connect(self._on_lock_toggled)
        lock_row_layout.addWidget(self._lock_label, 0, Qt.AlignmentFlag.AlignVCenter)
        lock_row_layout.addWidget(self._lock_switch, 0, Qt.AlignmentFlag.AlignVCenter)
        self._sync_lock_button()
        header.addWidget(lock_row, 0, Qt.AlignmentFlag.AlignVCenter)

        header.addStretch(1)

        # 1. ComboBox chọn Theme (nằm bên trái "Font color & size", độ cao 24px)
        self.theme_combo = QComboBox()
        self.theme_combo.setObjectName("themeCombo")
        self.theme_combo.setFixedHeight(24)
        self.theme_combo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        for tid in THEME_IDS:
            self.theme_combo.addItem(theme_label_for(ui_lang, tid), tid)
        cur_t_idx = self.theme_combo.findData(theme_id)
        if cur_t_idx >= 0:
            self.theme_combo.setCurrentIndex(cur_t_idx)
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        if hasattr(self.theme_combo, "view") and self.theme_combo.view():
            self.theme_combo.view().setTextElideMode(Qt.TextElideMode.ElideNone)
        fit_combo_to_contents(self.theme_combo, padding=28)
        header.addWidget(self.theme_combo, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addSpacing(6)

        # 2. Cụm Font color & size: text có màu giống Translated by... (statusBy)
        style_lbl = QLabel(t.get("font_style_label", "Font color & size"))
        style_lbl.setObjectName("statusBy")
        header.addWidget(style_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addSpacing(4)

        # Box chọn màu (90x24px)
        clean_hex = self._current_font_color.lstrip("#")
        self.color_btn = QPushButton(f"# {clean_hex}")
        self.color_btn.setObjectName("colorBtn")
        self.color_btn.setFixedSize(90, 30)
        self.color_btn.setIcon(_make_swatch_icon(self._current_font_color))
        self.color_btn.setToolTip(t.get("color_picker_tip", "Choose result text color"))
        self.color_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.color_btn.clicked.connect(self._open_color_picker)
        header.addWidget(self.color_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addSpacing(4)

        # Box font size (90x24px - bằng kích thước với box chọn màu)
        size_box = QFrame()
        size_box.setObjectName("fontSizeBox")
        size_box.setFixedSize(90, 30)
        size_lay = QHBoxLayout(size_box)
        size_lay.setContentsMargins(4, 0, 4, 0)
        size_lay.setSpacing(2)

        minus_btn = QPushButton("−")
        minus_btn.setObjectName("sizeBtn")
        minus_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        minus_btn.setToolTip(t.get("font_decrease_tip", "Decrease font size"))
        minus_btn.clicked.connect(self._on_decrease_font_size)
        size_lay.addWidget(minus_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        self.size_input = QLineEdit(str(self._current_font_size))
        self.size_input.setObjectName("sizeEdit")
        self.size_input.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.size_input.setFixedHeight(22)
        self.size_input.setValidator(
            QIntValidator(POPUP_FONT_SIZE_MIN, POPUP_FONT_SIZE_MAX, self.size_input)
        )
        self.size_input.setToolTip(t.get("font_size_edit_tip", "Click to type font size (9–36)"))
        self.size_input.setCursor(Qt.CursorShape.IBeamCursor)
        self.size_input.editingFinished.connect(self._on_font_size_edited)
        self.size_input.returnPressed.connect(self._on_font_size_edited)
        size_lay.addWidget(self.size_input, 1, Qt.AlignmentFlag.AlignVCenter)

        plus_btn = QPushButton("+")
        plus_btn.setObjectName("sizeBtn")
        plus_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        plus_btn.setToolTip(t.get("font_increase_tip", "Increase font size"))
        plus_btn.clicked.connect(self._on_increase_font_size)
        size_lay.addWidget(plus_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        header.addWidget(size_box, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addSpacing(8)

        # 3. Actions: Replace & Copy (độ cao 24px)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        if self.target_lang_code:
            self.replace_btn = QPushButton(t["replace_btn"])
            self.replace_btn.setObjectName("ctaSmall")
            self.replace_btn.setFixedHeight(24)
            self.replace_btn.setToolTip(t["replace_btn"])
            self.replace_btn.setAccessibleName(t["replace_btn"])
            self.replace_btn.clicked.connect(self._replace)
            actions.addWidget(self.replace_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        else:
            self.replace_btn = None

        self.copy_btn = QPushButton(t["copy_btn"])
        self.copy_btn.setObjectName("cta")
        self.copy_btn.setFixedHeight(24)
        self.copy_btn.setToolTip(t["copy_btn"])
        self.copy_btn.setAccessibleName(t["copy_btn"])
        self.copy_btn.clicked.connect(self._copy)
        actions.addWidget(self.copy_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        header.addLayout(actions)
        main.addWidget(header_container)

        self._provider_notice = QLabel("")
        self._provider_notice.setObjectName("providerNotice")
        self._provider_notice.setWordWrap(True)
        self._provider_notice.setContentsMargins(12, 4, 12, 4)
        self._provider_notice.hide()
        main.addWidget(self._provider_notice)

        self.divider = QFrame()
        self.divider.setObjectName("popupDivider")
        self.divider.setFixedHeight(1)
        self.divider.setFrameShape(QFrame.Shape.HLine)
        self.divider.setFrameShadow(QFrame.Shadow.Plain)
        main.addWidget(self.divider)

        text_container = QWidget()
        text_container.setObjectName("popupTextContainer")
        text_lay = QVBoxLayout(text_container)
        text_lay.setContentsMargins(12, 10, 12, 10)
        text_lay.setSpacing(0)

        self.text_widget = QTextEdit()
        self.text_widget.setObjectName("popupText")
        self.text_widget.setFont(QFont(content_font_family, self._current_font_size))
        self.text_widget.setReadOnly(True)
        self.text_widget.setAccessibleName("Translation result")
        self.text_widget.setFrameShape(QFrame.Shape.NoFrame)
        self._apply_output_style(self._current_font_color, self._current_font_size, save=False)
        text_lay.addWidget(self.text_widget, 1)
        main.addWidget(text_container, 1)

        win.setFont(QFont(ui_font_family, 9))
        if self._state == STATE_READY and self.translated_text:
            self.text_widget.setPlainText(format_popup_display_text(self.translated_text))
        elif self._state == STATE_ERROR and self._error_message:
            self.text_widget.setPlainText(f"❌ {self._error_message}")
        elif loading:
            self._state = STATE_LOADING
            self.text_widget.setPlainText(t["loading"])
        elif translated_text:
            self._state = STATE_READY
            self.text_widget.setPlainText(format_popup_display_text(translated_text))
        else:
            self._state = STATE_READY

        self._sync_provider_notice()
        self._sync_action_buttons()
        self.window = win
        _install_popup_click_focus(win)
        QtPopupWindow.open_popups.append(self)
        self._clamp_window_size()
        win.show()
        self._center_on_work_area(win)
        QTimer.singleShot(
            0,
            lambda w=win: self._center_on_work_area(w)
            if self.window is w and _is_qt_valid(w)
            else None,
        )
        win.raise_()
        _start_foreground_watch()

    def is_popup_focus_engaged(self) -> bool:
        return self._popup_focus_engaged

    def engage_popup_focus(self, focus_widget: QWidget | None = None) -> None:
        """
        After the user clicks the popup, accept keyboard focus (font size, Esc).
        Initial show uses WA_ShowWithoutActivating so the source app keeps selection.
        """
        win = self.window
        if not win:
            return
        if not self._popup_focus_engaged:
            self._popup_focus_engaged = True
            win.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
            win.activateWindow()
        win.raise_()
        if (
            focus_widget is not None
            and focus_widget.focusPolicy() != Qt.FocusPolicy.NoFocus
            and not focus_widget.hasFocus()
        ):
            focus_widget.setFocus(Qt.FocusReason.MouseFocusReason)

    @staticmethod
    def _clamp_font_size(size: int) -> int:
        return max(POPUP_FONT_SIZE_MIN, min(POPUP_FONT_SIZE_MAX, size))

    def _apply_output_style(self, color_hex: str, font_size: int, save: bool = True):
        self._current_font_color = color_hex.upper()
        self._current_font_size = self._clamp_font_size(font_size)
        if self.text_widget:
            self.text_widget.setFont(QFont(self.text_widget.font().family(), self._current_font_size))
            self.text_widget.setStyleSheet(
                f"QTextEdit#popupText {{ color: {self._current_font_color}; font-size: {self._current_font_size}pt; border: none; background: transparent; padding: 4px 8px; }}"
            )
        if self.color_btn:
            clean = self._current_font_color.lstrip("#")
            self.color_btn.setIcon(_make_swatch_icon(self._current_font_color))
            self.color_btn.setText(f"# {clean}")
        if self.size_input:
            self.size_input.blockSignals(True)
            self.size_input.setText(str(self._current_font_size))
            self.size_input.blockSignals(False)

        if save and self.config:
            theme_id = self.config.get_ui_theme()
            self.config.set_popup_style(theme_id, color=self._current_font_color, size=self._current_font_size)

    def _on_decrease_font_size(self):
        new_size = self._clamp_font_size(self._current_font_size - 1)
        self._apply_output_style(self._current_font_color, new_size)

    def _on_increase_font_size(self):
        new_size = self._clamp_font_size(self._current_font_size + 1)
        self._apply_output_style(self._current_font_color, new_size)

    def _on_font_size_edited(self):
        if not self.size_input:
            return
        raw = self.size_input.text().strip()
        if not raw:
            self.size_input.setText(str(self._current_font_size))
            return
        try:
            value = int(raw)
        except ValueError:
            self.size_input.setText(str(self._current_font_size))
            return
        self._apply_output_style(self._current_font_color, value)

    def sync_theme_display(self, theme_id: str) -> None:
        """Refresh popup QSS, theme combo, and font defaults without writing config."""
        if not theme_id or not self.window:
            return
        self.window.setStyleSheet(qss_for(theme_id))
        if hasattr(self, "theme_combo") and self.theme_combo:
            idx = self.theme_combo.findData(theme_id)
            if idx >= 0 and self.theme_combo.currentIndex() != idx:
                self.theme_combo.blockSignals(True)
                self.theme_combo.setCurrentIndex(idx)
                self.theme_combo.blockSignals(False)
        popup_style = self.config.get_popup_style(theme_id) if self.config else {"color": "#B1B9E5", "size": 12}
        self._current_font_color = popup_style.get("color", "#B1B9E5")
        self._current_font_size = popup_style.get("size", 12)
        self._apply_output_style(self._current_font_color, self._current_font_size, save=False)
        if hasattr(self, "_color_picker") and self._color_picker:
            self._color_picker.close()
            self._color_picker = None

    def _on_theme_changed(self, index: int):
        if not hasattr(self, "theme_combo") or not self.theme_combo or not self.window:
            return
        theme_id = self.theme_combo.itemData(index)
        if not theme_id:
            return
        if self.config:
            self.config.set_ui_theme(theme_id)
        else:
            self.sync_theme_display(theme_id)

    def _open_color_picker(self):
        if not self.color_btn or not self.window:
            return
        theme_id = self.config.get_ui_theme() if self.config else "midnight_gold"
        if not hasattr(self, "_color_picker") or self._color_picker is None:
            from ui.qt.color_picker import ColorPickerPopup
            self._color_picker = ColorPickerPopup(self._current_font_color, parent=self.window, theme_id=theme_id)
            self._color_picker.colorSelected.connect(
                lambda hex_c: self._apply_output_style(hex_c, self._current_font_size)
            )
        self._color_picker.set_color(self._current_font_color)
        pos = self.color_btn.mapToGlobal(QPoint(0, self.color_btn.height() + 4))
        self._color_picker.move(pos)
        self._color_picker.show()

    def _localized_target_name(self, ui_lang: str, target_lang: str, target_lang_code: str | None) -> str:
        if not target_lang_code:
            return target_lang
        common_langs = {
            "vi": {"vi": "Tiếng Việt", "en": "Tiếng Anh", "ko": "Tiếng Hàn", "zh": "Tiếng Trung", "ja": "Tiếng Nhật"},
            "en": {"vi": "Vietnamese", "en": "English", "ko": "Korean", "zh": "Chinese", "ja": "Japanese"},
            "ko": {"vi": "베트남어", "en": "영어", "ko": "한국어", "zh": "중국어", "ja": "일본어"},
            "zh": {"vi": "越南语", "en": "英语", "ko": "韩语", "zh": "中文", "ja": "日语"},
            "ja": {"vi": "ベトナム語", "en": "英語", "ko": "韓国語", "zh": "中国語", "ja": "日本語"},
        }
        if ui_lang in common_langs and target_lang_code in common_langs[ui_lang]:
            return common_langs[ui_lang][target_lang_code]
        return target_lang

    def _screen_at_cursor(self):
        pos = QCursor.pos()
        return QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()

    def _popup_dimensions(self, avail_w: int, avail_h: int) -> tuple[int, int]:
        popup_w = min(1020, max(720, int(avail_w * 0.45)))
        popup_h = min(740, max(507, int(avail_h * 0.50)))
        return popup_w, popup_h

    def set_clipboard_lock(self, lock) -> None:
        self._clipboard_lock = lock

    def set_provider_change_callback(self, callback) -> None:
        self._provider_change_callback = callback

    def _apply_popup_window_size(self, win: QWidget) -> None:
        """Use saved config size or default for this monitor."""
        saved = self.config.get_popup_window_size() if self.config else None
        if saved:
            w = max(POPUP_WINDOW_MIN_WIDTH, int(saved["width"]))
            h = max(POPUP_WINDOW_MIN_HEIGHT, int(saved["height"]))
            win.resize(w, h)
            return
        screen = self._screen_at_cursor()
        if screen is None:
            win.resize(POPUP_WINDOW_DEFAULT_WIDTH, POPUP_WINDOW_DEFAULT_HEIGHT)
            return
        avail = screen.availableGeometry()
        popup_w, popup_h = self._popup_dimensions(avail.width(), avail.height())
        win.resize(popup_w, popup_h)

    def _clamp_window_size(self) -> None:
        if not self.window:
            return
        w = self.window.width()
        h = self.window.height()
        screen = self._screen_at_cursor()
        if screen is not None:
            avail = screen.availableGeometry()
            min_w = min(POPUP_WINDOW_MIN_WIDTH, avail.width())
            min_h = min(POPUP_WINDOW_MIN_HEIGHT, avail.height())
            w = max(min_w, min(w, avail.width()))
            h = max(min_h, min(h, avail.height()))
        else:
            w = max(POPUP_WINDOW_MIN_WIDTH, w)
            h = max(POPUP_WINDOW_MIN_HEIGHT, h)
        if w != self.window.width() or h != self.window.height():
            self.window.resize(w, h)

    def _save_popup_window_size(self) -> None:
        if not self.config or not self.window:
            return
        self._clamp_window_size()
        w, h = self.window.width(), self.window.height()
        self.config.set_popup_window_size(w, h)

    def sync_provider_from_config(self, provider_key: str | None = None) -> None:
        """Update combo when provider changes from Settings (no retranslate)."""
        if not _is_qt_valid(self.provider_combo):
            return
        key = provider_key or (self.config.get_provider() if self.config else None)
        if not key:
            return
        idx = self.provider_combo.findData(key)
        if idx < 0:
            return
        self.provider_combo.blockSignals(True)
        self.provider_combo.setCurrentIndex(idx)
        self.provider_combo.blockSignals(False)
        self.provider_key = key
        self._sync_provider_notice()

    def _on_provider_combo_changed(self, _index: int) -> None:
        if not self.provider_combo:
            return
        if self._state == STATE_LOADING:
            self.sync_provider_from_config(self.provider_key)
            return
        key = self.provider_combo.currentData()
        if not key or key == self.provider_key:
            return
        self.provider_key = key
        self._sync_provider_notice()
        if self._provider_change_callback:
            try:
                self._provider_change_callback(self, key)
            except Exception:
                logging.exception("Popup provider change callback failed")

    def _sync_provider_notice(self) -> None:
        if not self._provider_notice:
            return
        if self._truncated and self._state == STATE_READY and self.translated_text:
            t = self._t()
            self._provider_notice.setText(t.get("truncated_banner", ""))
            self._provider_notice.show()
            return
        key = self.provider_key or (self.config.get_provider() if self.config else None)
        needs_key = (
            key in PROVIDERS_NEED_API_KEY
            and self.config
            and not self.config.get_api_key(key)
        )
        if needs_key:
            t = self._t()
            self._provider_notice.setText(t.get("err_api_key_msg", "Please open Settings to enter your API Key."))
            self._provider_notice.show()
        else:
            self._provider_notice.hide()

    def _apply_lock_switch_visual(self, enabled: bool) -> None:
        if not self._lock_switch:
            return
        t = self._t()
        self._lock_switch.blockSignals(True)
        self._lock_switch.setChecked(enabled)
        tip = t.get("lock_tip_on" if enabled else "lock_tip_off", "")
        if self._lock_label:
            self._lock_label.setToolTip(tip)
        self._lock_switch.setToolTip(tip)
        self._lock_switch.setAccessibleName(t.get("lock_btn", "Lock Popup"))
        self._lock_switch.setAccessibleDescription(tip)
        self._lock_switch.setProperty("lockActive", enabled)
        self._lock_switch.blockSignals(False)
        self._lock_switch.style().unpolish(self._lock_switch)
        self._lock_switch.style().polish(self._lock_switch)
        self._lock_switch.update()

    def _sync_lock_button(self) -> None:
        self._apply_lock_switch_visual(self.is_popup_lock_enabled())

    def _on_lock_toggled(self, checked: bool) -> None:
        self._apply_lock_switch_visual(checked)
        if self.config:
            self.config.set_popup_lock_enabled(checked)
        if not checked:
            fg = _current_foreground_hwnd()
            if fg and not self._should_keep_visible_for_foreground(fg):
                self.dismiss()

    def reuse_for_new_translation(
        self,
        *,
        target_lang: str = "",
        original_rtf: bytes = None,
        target_lang_code: str = None,
        original_hwnd: int = None,
        original_text: str = None,
        clipboard_hints: dict | None = None,
        selection_state: dict | None = None,
    ) -> None:
        """Lock ON: update the same popup for a new hotkey translation."""
        self.cancel_in_flight_work()
        self._closing = False
        self._replace_closing = False
        self._replace_in_progress = False
        self._error_message = None
        self._truncated = False
        self._popup_focus_engaged = False
        self._outside_click_grace_until = time.monotonic() + _OUTSIDE_CLICK_GRACE_SEC
        self.original_rtf = original_rtf
        self.original_text = original_text
        self.clipboard_hints = clipboard_hints
        self.selection_state = selection_state
        self.target_lang_code = target_lang_code
        self.target_lang_name = target_lang or ""
        resolved_hwnd, resolved_root, _from_popup = resolve_popup_show_targets(
            original_hwnd, [self]
        )
        self.original_hwnd = resolved_hwnd
        self._source_root_hwnd = resolved_root
        ui_lang = self._ui_lang()
        t = self._t()
        target_lang_display = self._localized_target_name(ui_lang, target_lang, target_lang_code)
        title = f"{t['title_prefix']} → {target_lang_display}" if target_lang_display else "DirectTrans"
        if self.window:
            self.window.setWindowTitle(title)
        self.sync_provider_from_config()
        self.begin_retranslate()
        if self.window and _is_qt_valid(self.window):
            win = self.window
            self._clamp_window_size()
            if not win.isVisible():
                win.show()
            self._clamp_popup_position_in_work_area(win)
            QTimer.singleShot(
                0,
                lambda w=win: self._clamp_popup_position_in_work_area(w)
                if self.window is w and _is_qt_valid(w)
                else None,
            )
            win.raise_()
            _start_foreground_watch()

    def cancel_in_flight_work(self) -> None:
        self._retranslate_token += 1

    def begin_retranslate(self) -> int:
        """Switch popup to loading while re-translating after provider change."""
        self._retranslate_token += 1
        token = self._retranslate_token
        self._state = STATE_LOADING
        t = self._t()
        if _is_qt_valid(self.text_widget):
            self.text_widget.setPlainText(t["loading"])
        self._sync_action_buttons()
        return token

    def finish_retranslate(
        self,
        token: int,
        translated_text: str | None,
        provider_key: str | None,
        error_msg: str | None = None,
        truncated: bool = False,
    ) -> None:
        if token != self._retranslate_token:
            return
        if error_msg:
            self.show_error(error_msg)
            self._sync_provider_notice()
            return
        if translated_text is not None:
            self.update_text(
                translated_text,
                provider_key=provider_key,
                truncated=truncated,
            )
        self._sync_provider_notice()

    def _place_on_monitor(self, win: QWidget):
        """Legacy hook; sizing handled in _apply_popup_window_size."""
        self._apply_popup_window_size(win)

    def _clamp_popup_position_in_work_area(self, win: QWidget) -> None:
        """Keep popup frame inside the current work area without re-centering."""
        screen = QGuiApplication.screenAt(win.frameGeometry().center()) or self._screen_at_cursor()
        if screen is None:
            return
        avail = screen.availableGeometry()
        fg = win.frameGeometry()
        x = max(avail.left(), min(fg.x(), avail.right() - fg.width() + 1))
        y = max(avail.top(), min(fg.y(), avail.bottom() - fg.height() + 1))
        if x != fg.x() or y != fg.y():
            win.move(x, y)

    def _center_on_work_area(self, win: QWidget):
        """Center after show() so frameGeometry includes decorations and layout is applied."""
        screen = QGuiApplication.screenAt(win.frameGeometry().center()) or self._screen_at_cursor()
        if screen is None:
            return
        avail = screen.availableGeometry()
        fg = win.frameGeometry()
        fg.moveCenter(avail.center())
        x = max(avail.left(), min(fg.x(), avail.right() - fg.width() + 1))
        y = max(avail.top(), min(fg.y(), avail.bottom() - fg.height() + 1))
        win.move(x, y)

    def _is_alive(self) -> bool:
        return _is_qt_valid(self.window) and self.window.isVisible()

    def _popup_ui_hwnds(self) -> list[int]:
        hwnds: list[int] = []
        if self.window is not None and self.window.isVisible():
            try:
                hwnds.append(_hwnd_int(self.window.winId()))
            except Exception:
                pass
        picker = getattr(self, "_color_picker", None)
        if picker is not None and picker.isVisible():
            try:
                hwnds.append(_hwnd_int(picker.winId()))
            except Exception:
                pass
        return hwnds

    def _should_keep_visible_for_foreground(self, fg_hwnd: int) -> bool:
        """Keep popup while user stays in DirectTrans or the same top-level source window."""
        # Never dismiss while loading translation
        if self._state == STATE_LOADING:
            return True


        fg_hwnd = _hwnd_int(fg_hwnd)
        if not fg_hwnd:
            return False
        fg_pid = _hwnd_process_id(fg_hwnd)
        if fg_pid is None:
            return False
        if fg_pid == _OUR_PROCESS_ID:
            return True


        source_root = self._source_root_hwnd
        if not source_root and self.original_hwnd:
            source_root = _root_hwnd(int(self.original_hwnd))
            self._source_root_hwnd = source_root
        if not source_root:
            return True

        orig = _hwnd_int(self.original_hwnd)
        if fg_hwnd == orig or fg_hwnd == source_root:
            return True
        fg_root = _root_hwnd(fg_hwnd)
        return bool(fg_root and fg_root == source_root)

    def _sync_action_buttons(self) -> None:
        can_copy = self._state == STATE_READY and bool(self.translated_text)
        can_replace = (
            can_copy
            and bool(self.target_lang_code)
            and bool(self.original_hwnd)
            and not self._truncated
        )
        if _is_qt_valid(self.copy_btn):
            self.copy_btn.setEnabled(can_copy)
        if _is_qt_valid(self.replace_btn):
            self.replace_btn.setEnabled(can_replace)
        if _is_qt_valid(self.provider_combo):
            can_change_provider = self._state in (STATE_READY, STATE_ERROR)
            self.provider_combo.setEnabled(can_change_provider)

    def update_text(
        self,
        translated_text: str,
        provider_key: str = None,
        truncated: bool = False,
    ):
        self.translated_text = translated_text
        self._truncated = bool(truncated)
        self._state = STATE_READY
        if provider_key:
            self.provider_key = provider_key
            self.sync_provider_from_config(provider_key)
        if not _is_qt_valid(self.text_widget) or not _is_qt_valid(self.window):
            return
        self.text_widget.setPlainText(format_popup_display_text(translated_text))
        self._sync_provider_notice()
        self._sync_action_buttons()

    def show_error(self, error_msg: str):
        self.translated_text = None
        self._truncated = False
        self._error_message = error_msg
        self._state = STATE_ERROR
        if not _is_qt_valid(self.text_widget) or not _is_qt_valid(self.window):
            return
        self._sync_action_buttons()
        self.text_widget.setPlainText(f"❌ {error_msg}")
        self._sync_provider_notice()
        self._sync_action_buttons()

    def _stop_copy_reset_timer(self) -> None:
        timer = self._copy_reset_timer
        self._copy_reset_timer = None
        if _is_qt_valid(timer):
            try:
                timer.stop()
            except Exception:
                pass

    def _copy(self):
        if self._state != STATE_READY or not self.translated_text or not _is_qt_valid(self.copy_btn):
            return
        t = self._t()
        from contextlib import nullcontext

        import win32con
        from clipboard_util import ClipboardUtil

        lock = self._clipboard_lock
        ctx = lock if lock is not None else nullcontext()
        with ctx:
            ClipboardUtil._write_clipboard(
                {win32con.CF_UNICODETEXT: self.translated_text}
            )
        self.copy_btn.setText(t["copied_feedback"])
        self._stop_copy_reset_timer()
        parent = self.window if _is_qt_valid(self.window) else (
            self.text_widget if _is_qt_valid(self.text_widget) else None
        )
        self._copy_reset_timer = QTimer(parent)
        self._copy_reset_timer.setSingleShot(True)

        def _reset_copy_btn():
            if _is_qt_valid(self.copy_btn):
                self.copy_btn.setText(t["copy_btn"])

        self._copy_reset_timer.timeout.connect(_reset_copy_btn)
        self._copy_reset_timer.start(1500)

    def _replace(self):
        if self._replace_in_progress:
            return
        if not self.translated_text or not self.target_lang_code or not self.original_hwnd:
            return
        from clipboard_util import ClipboardUtil

        lock_on = self.is_popup_lock_enabled()
        self._replace_in_progress = True
        if _is_qt_valid(self.replace_btn):
            self.replace_btn.setEnabled(False)
        self._replace_closing = lock_on
        if _is_qt_valid(self.window):
            self.window.hide()
        closed_for_lock = False
        if lock_on:
            self.close(invalidate_async=True)
            closed_for_lock = True

        paste_text = self.translated_text or ""
        target_hwnd = self.original_hwnd
        original_text = self.original_text
        original_rtf = self.original_rtf
        target_lang_code = self.target_lang_code
        clipboard_hints = self.clipboard_hints
        selection_state = self.selection_state
        clipboard_lock = self._clipboard_lock
        t = self._t()
        replace_error_prefix = t["replace_error"]
        replace_closing = lock_on

        def perform_paste():
            time.sleep(0.08)
            hints = clipboard_hints or {}
            replace_kwargs = dict(
                original_text=original_text,
                target_hwnd=target_hwnd,
                clipboard_hints=clipboard_hints,
                selection_state=selection_state,
                align_lines=not hints.get("excel"),
            )
            try:
                if clipboard_lock is not None:
                    with clipboard_lock:
                        ClipboardUtil.replace_selected_text(
                            paste_text,
                            original_rtf,
                            target_lang_code,
                            **replace_kwargs,
                        )
                else:
                    ClipboardUtil.replace_selected_text(
                        paste_text,
                        original_rtf,
                        target_lang_code,
                        **replace_kwargs,
                    )
            except Exception as e:
                logging.exception("Error replacing text from popup")
                err_msg = str(e)

                def restore_and_error():
                    if replace_closing:
                        self._notify_replace_failure(err_msg, replace_error_prefix=replace_error_prefix)
                        return
                    if _is_qt_valid(self.window):
                        self.restore_visible()
                    self.show_error(f"{replace_error_prefix} {err_msg}")
                    self._replace_in_progress = False
                    self._sync_action_buttons()

                run_on_main(restore_and_error)
                return

            def finish_success():
                self._replace_in_progress = False
                if not closed_for_lock:
                    self.close()

            run_on_main(finish_success)

        threading.Thread(target=perform_paste, daemon=True).start()

    def dismiss(self) -> None:
        """Hide popup when user clicks away or switches apps; next hotkey creates a new popup."""
        if self.is_popup_lock_enabled():
            return
        self._stop_copy_reset_timer()
        if getattr(self, "_color_picker", None):
            picker = self._color_picker
            self._color_picker = None
            try:
                if _is_qt_valid(picker):
                    picker.close()
            except Exception:
                pass
        if _is_qt_valid(self.window):
            try:
                self.window.hide()
            except Exception:
                pass
        _schedule_stop_foreground_watch()

    def close(self, *, invalidate_async: bool = True):
        if self._closing:
            return
        self._closing = True
        self.cancel_in_flight_work()
        if invalidate_async:
            invalidator = self._generation_invalidator
            self._generation_invalidator = None
            if invalidator:
                try:
                    invalidator()
                except Exception:
                    logging.exception("Popup generation invalidator failed")
        try:
            if self in QtPopupWindow.open_popups:
                QtPopupWindow.open_popups.remove(self)
            self._stop_copy_reset_timer()
            if getattr(self, "_color_picker", None):
                picker = self._color_picker
                self._color_picker = None
                try:
                    if _is_qt_valid(picker):
                        picker.close()
                        picker.deleteLater()
                except Exception:
                    pass
            self.copy_btn = None
            self.replace_btn = None
            self.provider_combo = None
            self._lock_label = None
            self._lock_switch = None
            win = self.window
            self.window = None
            if _is_qt_valid(win):
                try:
                    win.close()
                except Exception:
                    pass
                try:
                    if _is_qt_valid(win):
                        win.deleteLater()
                except Exception:
                    pass
            _schedule_stop_foreground_watch()
        except Exception:
            logging.exception("Popup close failed")

    def restore_visible(self) -> None:
        """Show hidden popup again (e.g. after failed Replace)."""
        if getattr(self, "_replace_closing", False):
            return
        if self.window is not None:
            self.window.show()
            self.window.raise_()
            _start_foreground_watch()
