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
    u.IsIconic.argtypes = [wintypes.HWND]
    u.IsIconic.restype = wintypes.BOOL
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u.ShowWindow.restype = wintypes.BOOL
    u.SetForegroundWindow.argtypes = [wintypes.HWND]
    u.SetForegroundWindow.restype = wintypes.BOOL
    u.BringWindowToTop.argtypes = [wintypes.HWND]
    u.BringWindowToTop.restype = wintypes.BOOL
    u.SetFocus.argtypes = [wintypes.HWND]
    u.SetFocus.restype = wintypes.HWND
    _APPLIED = True


def normalize_hwnd(hwnd) -> int | None:
    """Return a full-width HWND int for Win64 (never truncate to 32 bits)."""
    if hwnd is None:
        return None
    try:
        value = int(hwnd)
    except (TypeError, ValueError):
        return None
    if value == 0:
        return None
    return value & 0xFFFFFFFFFFFFFFFF