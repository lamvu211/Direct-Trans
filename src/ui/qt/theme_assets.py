"""Generated UI pixmap paths for QSS (checkbox checkmarks, lock switches)."""

from __future__ import annotations

import os
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap

_CACHE: dict[str, str] = {}


def _cache_dir() -> str:
    base = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "assets", "ui", "generated")
    os.makedirs(base, exist_ok=True)
    return base


def _qss_path(path: str) -> str:
    return path.replace("\\", "/")


def checkmark_image_path(color_hex: str) -> str:
    key = f"check:{color_hex.lower()}"
    if key in _CACHE:
        return _CACHE[key]
    safe = color_hex.lstrip("#").lower()
    out = os.path.join(_cache_dir(), f"check_{safe}.png")
    if os.path.isfile(out):
        _CACHE[key] = _qss_path(out)
        return _CACHE[key]
    pm = QPixmap(16, 16)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color_hex))
    pen.setWidthF(2.2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.drawLine(3, 8, 6, 11)
    p.drawLine(6, 11, 13, 4)
    p.end()
    pm.save(out, "PNG")
    _CACHE[key] = _qss_path(out)
    return _CACHE[key]


def toggle_switch_image_path(*, on: bool, accent_hex: str, track_off_hex: str = "#5c5c6a") -> str:
    key = f"switch:{on}:{accent_hex.lower()}:{track_off_hex.lower()}"
    if key in _CACHE:
        return _CACHE[key]
    state = "on" if on else "off"
    safe = f"{accent_hex}_{track_off_hex}".replace("#", "").lower()
    out = os.path.join(_cache_dir(), f"switch_{state}_{safe}.png")
    if os.path.isfile(out):
        _CACHE[key] = _qss_path(out)
        return _CACHE[key]
    w, h = 40, 22
    pm = QPixmap(w, h)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    track = QColor(accent_hex if on else track_off_hex)
    p.setBrush(track)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(0, 0, w - 1, h - 1, h / 2, h / 2)
    knob = QColor("#ffffff")
    p.setBrush(knob)
    margin = 2
    knob_d = h - 2 * margin
    knob_x = (w - knob_d - margin) if on else margin
    p.drawEllipse(knob_x, margin, knob_d, knob_d)
    p.end()
    pm.save(out, "PNG")
    _CACHE[key] = _qss_path(out)
    return _CACHE[key]


_THEME_SWITCH_ACCENTS = {
    "midnight_gold": "#d4af37",
    "aurora_glass": "#8b5cf6",
    "rose_champagne": "#be185d",
    "nord_snow": "#5E81AC",
}

_THEME_CHECKMARK = {
    "midnight_gold": "#f0d78c",
    "aurora_glass": "#a5f3fc",
    "rose_champagne": "#be185d",
    "nord_snow": "#5E81AC",
}


def resolve_qss_assets(qss: str, theme_id: str) -> str:
    accent = _THEME_SWITCH_ACCENTS.get(theme_id, "#3b82f6")
    mark = _THEME_CHECKMARK.get(theme_id, "#ffffff")
    off_path = toggle_switch_image_path(on=False, accent_hex=accent)
    on_path = toggle_switch_image_path(on=True, accent_hex=accent)
    check_path = checkmark_image_path(mark)
    replaced = qss.replace("@UI_CHECKMARK@", check_path)
    replaced = replaced.replace("@UI_SWITCH_OFF@", off_path)
    replaced = replaced.replace("@UI_SWITCH_ON@", on_path)
    if "@UI_" in replaced:
        raise ValueError(f"Unresolved UI asset placeholder in theme {theme_id!r}")
    return replaced