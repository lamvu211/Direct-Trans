# -*- mode: python ; coding: utf-8 -*-

import sys

from PyInstaller.utils.hooks import collect_data_files

sys.path.insert(0, "src")
from constants import APP_VERSION  # noqa: E402

_EXE_NAME = f"DirectTrans_v{APP_VERSION}"

a = Analysis(
    ['src\\bootstrap.py'],
    pathex=['src'],
    binaries=[],
    datas=[
        ('src\\assets', 'assets'),
        *collect_data_files('certifi'),
        *collect_data_files('charset_normalizer'),
    ],
    hiddenimports=[
        'pystray._win32',
        'win32clipboard', 'win32con', 'win32api', 'win32gui', 'win32process',
        'win32event', 'winerror', 'win32crypt', 'winreg',
        'pythoncom', 'win32com.client', 'pywintypes',
        'keyboard', 'shiboken6',
        'selection_util', 'input_util', 'clipboard_util', 'font_mapper',
        'provider_catalog', 'provider_registry', 'providers', 'providers.adapters',
        'translation', 'translation.layout', 'translation.parsed',
        'process_util', 'subprocess_util', 'feedback_util', 'autostart_util', 'launch_health',
        'update_service', 'update_coordinator',
        'win32_foreground', 'win32_startup_splash',
        'popup_window', 'settings_window',
        'ui.qt.dispatch', 'ui.qt.theme', 'ui.qt.updater_dialog',
        'ui.qt.popup_window', 'ui.qt.settings_window', 'ui.qt.startup_splash',
        'ui.qt.widgets', 'ui.qt.hotkey_dialog', 'ui.qt.hotkey_manage_dialog',
        'ui.qt.api_section', 'ui.qt.color_picker', 'ui.dpi_util',
        'PySide6.QtCore', 'PySide6.QtGui', 'PySide6.QtWidgets',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', '_tkinter'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=_EXE_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['src\\assets\\icon.ico'],
)
