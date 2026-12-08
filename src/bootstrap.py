"""
PyInstaller entry: show Win32 loading bar before importing the rest of the app.
"""

import os
import sys

if not getattr(sys, "frozen", False):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if "--apply-update" in sys.argv:
    from update_coordinator import run_apply_update_cli

    raise SystemExit(run_apply_update_cli(sys.argv[1:]))

_win32_splash = None
if getattr(sys, "frozen", False):
    from ui.dpi_util import enable_process_dpi_awareness

    enable_process_dpi_awareness()
    from constants import WINDOWS_AUTOSTART_ARG

    if WINDOWS_AUTOSTART_ARG not in sys.argv:
        from win32_startup_splash import Win32StartupSplash

        _win32_splash = Win32StartupSplash()
        _win32_splash.start()

from main import run_app

if __name__ == "__main__":
    run_app(_win32_splash)
