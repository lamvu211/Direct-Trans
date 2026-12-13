"""Capture Nord Snow UI screenshots per app UI language for user manuals.

Output: src/assets/manual/<lang>/screenshot_*.png (vi, en, zh, ja, ko).
Uses a demo config (no real API keys). Safe to commit resulting PNGs after visual review.
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SRC = os.path.join(ROOT, "src")
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, SRC)

from PySide6.QtWidgets import QApplication

from constants import MODE_POPUP
from screenshot_config import make_public_screenshot_config
from ui.qt.hotkey_dialog import HotkeyDialog
from ui.qt.hotkey_manage_dialog import HotkeyManageDialog
from ui.qt.popup_window import QtPopupWindow
from ui.qt.settings_window import QtSettingsWindow
from ui.qt.widgets import apply_premium_app

MANUAL_LANGS = ("vi", "en", "zh", "ja", "ko")

POPUP_SAMPLES = {
    "vi": "Dự thảo quy định về quản lý dữ liệu tập trung — bản dùng để minh họa hướng dẫn.",
    "en": "Sample paragraph for the user manual — regulations on unified data management.",
    "zh": "用户手册示例段落 — 关于集中统一管理数据的规定。",
    "ja": "ユーザーマニュアル用のサンプル文 — データを一元管理する規定の草案です。",
    "ko": "사용 설명서용 예시 문장 — 데이터 통합 관리 규정 초안입니다.",
}

POPUP_TARGET = {
    "vi": ("English", "en"),
    "en": ("Tiếng Việt", "vi"),
    "zh": ("English", "en"),
    "ja": ("English", "en"),
    "ko": ("English", "en"),
}

HOTKEY_ROWS = {
    "vi": [
        ("ctrl+shift+v", "vi", "Tiếng Việt"),
        ("ctrl+shift+e", "en", "Tiếng Anh"),
    ],
    "en": [
        ("ctrl+shift+v", "vi", "Vietnamese"),
        ("ctrl+shift+e", "en", "English"),
    ],
    "zh": [
        ("ctrl+shift+v", "vi", "越南语"),
        ("ctrl+shift+e", "en", "英语"),
    ],
    "ja": [
        ("ctrl+shift+v", "vi", "ベトナム語"),
        ("ctrl+shift+e", "en", "英語"),
    ],
    "ko": [
        ("ctrl+shift+v", "vi", "베트남어"),
        ("ctrl+shift+e", "en", "영어"),
    ],
}


def _out_dir(lang: str) -> str:
    path = os.path.join(SRC, "assets", "manual", lang)
    os.makedirs(path, exist_ok=True)
    return path


def _save(widget, path: str) -> str:
    widget.grab().save(path)
    return path


def _config_for_lang(lang: str):
    config = make_public_screenshot_config()
    config.data["ui_language"] = lang
    config.data["ui_theme"] = "nord_snow"
    hotkeys = []
    for i, (combo, code, name) in enumerate(HOTKEY_ROWS[lang], start=1):
        hotkeys.append(
            {
                "id": f"00000000-0000-4000-8000-{i:012d}",
                "key_combo": combo,
                "target_language_code": code,
                "target_language_name": name,
                "mode": MODE_POPUP,
            }
        )
    config.data["hotkeys"] = hotkeys
    return config


def capture_lang(app: QApplication, lang: str) -> list[str]:
    config = _config_for_lang(lang)
    out = _out_dir(lang)
    paths: list[str] = []
    tgt_name, tgt_code = POPUP_TARGET[lang]

    win = QtSettingsWindow(config, None, None, None)
    win.show()
    app.processEvents()
    paths.append(_save(win, os.path.join(out, "screenshot_settings.png")))

    popup = QtPopupWindow(config=config)
    popup.show(
        translated_text=POPUP_SAMPLES[lang],
        target_lang=tgt_name,
        target_lang_code=tgt_code,
        provider_key="gemini",
    )
    app.processEvents()
    paths.append(_save(popup.window, os.path.join(out, "screenshot_popup.png")))
    popup.close()

    hk = HotkeyDialog(config, config.get_hotkeys())
    hk.show()
    app.processEvents()
    paths.append(_save(hk, os.path.join(out, "screenshot_hotkey_dialog.png")))
    hk.close()

    hk_m = HotkeyManageDialog(config, None, None, lambda: lang)
    hk_m.show()
    app.processEvents()
    paths.append(_save(hk_m, os.path.join(out, "screenshot_hotkey_manage.png")))
    hk_m.close()

    win.close()
    return paths


def main() -> int:
    app = QApplication.instance() or QApplication([])
    apply_premium_app(app)
    from ui.qt.dispatch import set_qt_application

    set_qt_application(app)

    all_paths: list[str] = []
    for lang in MANUAL_LANGS:
        all_paths.extend(capture_lang(app, lang))

    print("Saved manual screenshots:")
    for p in all_paths:
        print(" ", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())