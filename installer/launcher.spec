# -*- mode: python ; coding: utf-8 -*-

import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(SPEC), ".."))
_SRC = os.path.join(_ROOT, "src")
sys.path.insert(0, _SRC)
from constants import APP_VERSION  # noqa: E402

_EXE_NAME = f"dtlauncher_v{APP_VERSION}"

a = Analysis(
    [os.path.join(_SRC, "launcher.py")],
    pathex=[_SRC],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "ui",
        "win32crypt",
        "PySide6",
        "shiboken6",
        "PIL",
        "pystray",
        "requests",
        "urllib3",
        "certifi",
        "charset_normalizer",
        "keyboard",
        "tkinter",
        "_tkinter",
        "unittest",
        "pytest",
    ],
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
    icon=[os.path.join(_SRC, "assets", "icon.ico")],
)
