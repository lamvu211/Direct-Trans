"""HWND-safe ctypes signatures for ctypes.windll.user32 (64-bit handles)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

_APPLIED = False


def ensure_user32_hwnd_signatures() -> None:
    global _APPLIED
    if _APPLIED:
        return
    u = ctypes.windll.user32
    u.GetForegroundWindow.argtypes = []
    u.GetForegroundWindow.restype = wintypes.HWND
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u.GetWindowThreadProcessId.restype = wintypes.DWORD
    _APPLIED = True