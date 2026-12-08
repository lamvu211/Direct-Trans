"""Resolve Windows autostart target executable for installed vs portable builds."""

from __future__ import annotations

import os
import sys


def resolve_autostart_target(executable_path: str | None = None) -> str:
    """Return root dtlauncher.exe when running inside an installed generation dir.

    Layout: <install_root>/generations/<gen>/DirectTrans.exe -> <install_root>/dtlauncher.exe.
    Falls back to the given executable path for portable builds or dev/test runs.
    """
    exe = os.path.abspath(executable_path or sys.executable)

    env_root = os.environ.get("DIRECTTRANS_INSTALL_ROOT", "").strip()
    if env_root:
        env_launcher = os.path.join(os.path.abspath(env_root), "dtlauncher.exe")
        if os.path.isfile(env_launcher):
            return env_launcher

    gen_dir = os.path.dirname(exe)
    generations_parent = os.path.dirname(gen_dir)
    if os.path.basename(generations_parent).lower() == "generations":
        install_root = os.path.dirname(generations_parent)
        root_launcher = os.path.join(install_root, "dtlauncher.exe")
        if os.path.isfile(root_launcher):
            return root_launcher

    return exe
