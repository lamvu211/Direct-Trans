"""
Capture and restore text selection in the focused control (standard Edit/RichEdit).
"""

import ctypes
import logging
import time
from ctypes import wintypes

import win32api
import win32con
import win32gui
import win32process

from win32_user32_hwnd import ensure_user32_hwnd_signatures

_EM_EDIT_CLASS_PREFIXES = ("Edit", "RichEdit", "RICHEDIT")

_WECHAT_PROCESS_NAMES = frozenset({"wechat.exe", "weixin.exe"})
_OFFICE_PROCESS_NAMES = frozenset({"excel.exe", "winword.exe", "powerpnt.exe"})

_SMTO_ABORTIFHUNG = 0x0002
_SENDMESSAGE_TIMEOUT_MS = 1000


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


ensure_user32_hwnd_signatures()
user32 = ctypes.windll.user32
user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(GUITHREADINFO)]
user32.GetGUIThreadInfo.restype = wintypes.BOOL


def _window_thread_id(hwnd: int) -> int:
    pid = wintypes.DWORD()
    return int(user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)))


def hwnd_process_basename(hwnd: int | None) -> str | None:
    if not hwnd or not win32gui.IsWindow(hwnd):
        return None
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if not pid:
            return None
        handle = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        try:
            path = win32process.GetModuleFileNameEx(handle, 0)
        finally:
            win32api.CloseHandle(handle)
        return path.rsplit("\\", 1)[-1].lower()
    except Exception:
        return None


def is_wechat_process(name: str | None) -> bool:
    return name in _WECHAT_PROCESS_NAMES if name else False


def is_office_process(name: str | None) -> bool:
    """Excel/Word/PowerPoint: WM_COPY on their Edit surfaces triggers OLE print stubs."""
    return name in _OFFICE_PROCESS_NAMES if name else False


def is_em_edit_hwnd(hwnd: int | None) -> bool:
    """True only for classic Edit/RichEdit controls that honor EM_GETSEL/EM_SETSEL."""
    if not hwnd or not win32gui.IsWindow(hwnd):
        return False
    if is_wechat_process(hwnd_process_basename(hwnd)):
        return False
    try:
        cls = win32gui.GetClassName(hwnd) or ""
    except Exception:
        return False
    if cls in _EM_EDIT_CLASS_PREFIXES:
        return True
    return any(cls.startswith(prefix) for prefix in _EM_EDIT_CLASS_PREFIXES)


def foreground_process_basename() -> str | None:
    """Lowercase exe name of the foreground window's process (e.g. wechat.exe)."""
    try:
        fg = ctypes.windll.user32.GetForegroundWindow()
        if not fg:
            return None
        _, pid = win32process.GetWindowThreadProcessId(fg)
        if not pid:
            return None
        handle = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        try:
            path = win32process.GetModuleFileNameEx(handle, 0)
        finally:
            win32api.CloseHandle(handle)
        return path.rsplit("\\", 1)[-1].lower()
    except Exception:
        return None


def is_wechat_foreground() -> bool:
    return is_wechat_process(foreground_process_basename())


def _foreground_focus_hwnd() -> int | None:
    fg = user32.GetForegroundWindow()
    if not fg:
        return None
    tid = _window_thread_id(int(fg))
    gti = GUITHREADINFO()
    gti.cbSize = ctypes.sizeof(GUITHREADINFO)
    if not user32.GetGUIThreadInfo(tid, ctypes.byref(gti)):
        return None
    focus = gti.hwndFocus
    return int(focus) if focus else None


user32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
    wintypes.UINT,
    wintypes.UINT,
    ctypes.POINTER(ctypes.c_ulonglong),
]
user32.SendMessageTimeoutW.restype = ctypes.c_longlong


def _send_message_timeout(hwnd: int, msg: int, wparam=0, lparam=0) -> int | None:
    """SendMessage with timeout so hung targets do not block the caller indefinitely."""
    result = ctypes.c_ulonglong(0)
    user32 = ctypes.windll.user32
    ret = user32.SendMessageTimeoutW(
        hwnd,
        msg,
        wparam,
        lparam,
        _SMTO_ABORTIFHUNG,
        _SENDMESSAGE_TIMEOUT_MS,
        ctypes.byref(result),
    )
    if not ret:
        return None
    return int(result.value)


def _parse_em_getsel(result) -> tuple[int, int]:
    if isinstance(result, tuple) and len(result) >= 2:
        return int(result[0]), int(result[1])
    value = int(result)
    return value & 0xFFFF, (value >> 16) & 0xFFFF


def hwnd_log(hwnd: int | None) -> str:
    if not hwnd:
        return "None"
    try:
        return hex(int(hwnd) & 0xFFFFFFFFFFFFFFFF)
    except Exception:
        return str(hwnd)


def capture_focus_hint() -> dict | None:
    """Remember the focused control for paste (WeChat/Zalo), without EM selection."""
    hwnd = _foreground_focus_hwnd()
    if not hwnd or not win32gui.IsWindow(hwnd):
        return None
    return {
        "focus_hwnd": hwnd,
        "em_selection": False,
        "fg_process": foreground_process_basename(),
    }


def capture_selection(focus_hwnd: int | None = None) -> dict | None:
    """Return selection anchors for restore before paste, or None if unsupported."""
    hwnd = focus_hwnd or _foreground_focus_hwnd()
    if not is_em_edit_hwnd(hwnd):
        return None
    try:
        start_dword = ctypes.c_ulong(0)
        end_dword = ctypes.c_ulong(0)
        _send_message_timeout(
            hwnd,
            win32con.EM_GETSEL,
            ctypes.addressof(start_dword),
            ctypes.addressof(end_dword),
        )
        start, end = int(start_dword.value), int(end_dword.value)
        if end <= start:
            return None
        return {
            "focus_hwnd": hwnd,
            "sel_start": start,
            "sel_end": end,
            "em_selection": True,
            "fg_process": foreground_process_basename(),
        }
    except Exception as e:
        logging.debug("capture_selection failed: %s", e)
        return None


def restore_selection(state: dict | None) -> bool:
    if not state or not state.get("em_selection"):
        return False
    hwnd = state.get("focus_hwnd")
    if not is_em_edit_hwnd(hwnd):
        return False
    try:
        start = int(state["sel_start"])
        end = int(state["sel_end"])
        if end <= start:
            return False
        if _send_message_timeout(hwnd, win32con.EM_SETSEL, start, end) is None:
            return False
        return True
    except Exception as e:
        logging.debug("restore_selection failed: %s", e)
        return False


def prepare_text_selection_for_paste(
    state: dict | None,
    original_text: str | None,
) -> str:
    """
    Re-select source text before paste when EM_SETSEL is supported (classic Edit/RichEdit).
    Modern UI apps (WeChat, Zalo, browsers) retain their active selection naturally.
    Returns method used: em | none.
    """
    if restore_selection(state):
        return "em"

    return "none"


def focus_window_for_paste(
    target_hwnd: int | None,
    preferred_focus: int | None = None,
    fg_process: str | None = None,
) -> int | None:
    """
    Best-effort foreground focus before paste; returns focus control hwnd for logging.
    Skips AttachThreadInput for WeChat (crash-prone with CEF).
    """
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    focus = preferred_focus if preferred_focus and win32gui.IsWindow(preferred_focus) else None

    proc = fg_process
    if not proc and target_hwnd:
        proc = hwnd_process_basename(target_hwnd)
    use_attach = not is_wechat_process(proc)

    if target_hwnd and win32gui.IsWindow(target_hwnd):
        fg = user32.GetForegroundWindow()
        already_foreground = (
            bool(fg)
            and (int(fg) & 0xFFFFFFFF) == (int(target_hwnd) & 0xFFFFFFFF)
            and not win32gui.IsIconic(target_hwnd)
        )
        if not already_foreground:
            try:
                user32.AllowSetForegroundWindow(ctypes.c_uint(-1).value)
            except Exception:
                pass
            try:
                if win32gui.IsIconic(target_hwnd):
                    win32gui.ShowWindow(target_hwnd, 9)  # SW_RESTORE
            except Exception:
                pass

            cur_tid = kernel32.GetCurrentThreadId()
            target_tid = _window_thread_id(target_hwnd)
            attached = False
            try:
                if use_attach and focus and is_em_edit_hwnd(focus):
                    if target_tid and target_tid != cur_tid:
                        attached = bool(user32.AttachThreadInput(cur_tid, target_tid, True))
                    user32.SetForegroundWindow(target_hwnd)
                    user32.SetFocus(focus)
                else:
                    user32.SetForegroundWindow(target_hwnd)
            except Exception:
                try:
                    user32.SetForegroundWindow(target_hwnd)
                except Exception:
                    pass
            finally:
                if attached:
                    try:
                        user32.AttachThreadInput(cur_tid, target_tid, False)
                    except Exception:
                        pass
            time.sleep(0.12)

    if not focus:
        focus = _foreground_focus_hwnd()
    return focus
