"""Allocate Win32 clipboard global memory and hand ownership to SetClipboardData."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

GMEM_MOVEABLE = 0x0002

_kernel32 = ctypes.windll.kernel32
_user32 = ctypes.windll.user32

_kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
_kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalLock.restype = ctypes.c_void_p
_kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalUnlock.restype = wintypes.BOOL
_kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalFree.restype = wintypes.HGLOBAL
_user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
_user32.SetClipboardData.restype = wintypes.HANDLE


def set_clipboard_data_owned(fmt: int, payload: bytes) -> None:
    """Copy payload into global memory; Windows owns the handle after SetClipboardData."""
    if not payload:
        raise ValueError("clipboard payload must not be empty")
    size = len(payload)
    handle = _kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
    if not handle:
        raise OSError("GlobalAlloc failed for clipboard data")
    locked = _kernel32.GlobalLock(handle)
    if not locked:
        _kernel32.GlobalFree(handle)
        raise OSError("GlobalLock failed for clipboard data")
    try:
        ctypes.memmove(locked, payload, size)
    finally:
        _kernel32.GlobalUnlock(handle)
    if not _user32.SetClipboardData(fmt, handle):
        _kernel32.GlobalFree(handle)
        raise OSError(f"SetClipboardData failed for format {fmt}")