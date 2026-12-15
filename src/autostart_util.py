"""Resolve and maintain Windows autostart registry entries for installed vs portable builds."""

from __future__ import annotations

import logging
import os
import re
import sys

RUN_REG_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_REG_VALUE = "DirectTrans"

_LEGACY_PORTABLE_EXE_RE = re.compile(r"^directtrans_v\d+.*\.exe$", re.IGNORECASE)


def parse_autostart_command(reg_value: str) -> tuple[str, str]:
    """Return (exe_path, remaining_args) from a Windows Run registry command line."""
    val = (reg_value or "").strip()
    if not val:
        return "", ""
    if val.startswith('"'):
        end = val.find('"', 1)
        if end != -1:
            return val[1:end], val[end + 1 :].strip()
        return val[1:].strip(), ""
    from constants import WINDOWS_AUTOSTART_ARG

    if WINDOWS_AUTOSTART_ARG in val:
        before, after = val.split(WINDOWS_AUTOSTART_ARG, 1)
        return before.strip(), f"{WINDOWS_AUTOSTART_ARG} {after}".strip()
    lower_val = val.lower()
    if lower_val.endswith(".exe"):
        return val, ""
    exe_idx = lower_val.find(".exe ")
    if exe_idx != -1:
        return val[: exe_idx + 4].strip(), val[exe_idx + 4 :].strip()
    parts = val.split(None, 1)
    return parts[0], (parts[1] if len(parts) > 1 else "")


def is_directtrans_run_value_name(name: str) -> bool:
    """True for HKCU Run value names belonging to DirectTrans (DirectTrans*)."""
    return (name or "").strip().lower().startswith("directtrans")


def is_legacy_portable_exe(exe_path: str) -> bool:
    """True when exe_path points to a versioned portable binary (DirectTrans_v*.exe)."""
    basename = os.path.basename((exe_path or "").strip())
    return bool(_LEGACY_PORTABLE_EXE_RE.match(basename))


def cleanup_legacy_autostart_in_key(
    key,
    *,
    exclude_exe: str | None = None,
) -> list[str]:
    """Delete HKCU Run entries named DirectTrans* pointing to DirectTrans_v*.exe."""
    import winreg

    norm_exclude = (
        os.path.normcase(os.path.normpath(exclude_exe))
        if exclude_exe
        else None
    )
    to_delete: list[str] = []
    idx = 0
    while True:
        try:
            item = winreg.EnumValue(key, idx)
        except (OSError, TypeError, ValueError):
            break
        idx += 1
        if not isinstance(item, tuple) or len(item) < 2:
            break
        val_name, val_data = item[0], item[1]
        val_type = item[2] if len(item) >= 3 else winreg.REG_SZ
        if val_type not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
            continue
        if not isinstance(val_name, str) or not isinstance(val_data, str):
            continue
        if not is_directtrans_run_value_name(val_name):
            continue
        exe_path, _ = parse_autostart_command(val_data)
        if not exe_path or not is_legacy_portable_exe(exe_path):
            continue
        if norm_exclude is not None:
            norm_exe = os.path.normcase(os.path.normpath(exe_path))
            if norm_exe == norm_exclude:
                continue
        to_delete.append(val_name)

    deleted: list[str] = []
    for val_name in to_delete:
        try:
            winreg.DeleteValue(key, val_name)
            deleted.append(val_name)
            logging.info("Removed legacy DirectTrans Run entry %r", val_name)
        except FileNotFoundError:
            pass
        except Exception as exc:
            logging.warning(
                "Failed to remove legacy DirectTrans Run entry %r: %s",
                val_name,
                exc,
            )
    return deleted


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
