"""Isolated smoke test for packaged DirectTrans exe."""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from constants import APP_VERSION

EXE = ROOT / "dist" / f"DirectTrans_v{APP_VERSION}.exe"

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259


def _taskkill_exe() -> str:
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    return os.path.join(sysroot, "System32", "taskkill.exe")


def _kill_process_tree(pid: int) -> None:
    taskkill = _taskkill_exe()
    if os.path.isfile(taskkill):
        subprocess.run(
            [taskkill, "/PID", str(pid), "/T", "/F"],
            check=False,
            capture_output=True,
        )


def _pid_alive(pid: int) -> bool:
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    code = ctypes.c_ulong()
    try:
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return int(code.value) == _STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def _child_pids(parent_pid: int) -> list[int]:
    try:
        out = subprocess.run(
            [
                "wmic",
                "process",
                "where",
                f"ParentProcessId={parent_pid}",
                "get",
                "ProcessId",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    pids: list[int] = []
    for line in (out.stdout or "").splitlines():
        line = line.strip()
        if line.isdigit():
            pids.append(int(line))
    return pids


def _descendant_pids(root: int) -> set[int]:
    found: set[int] = set()
    stack = [root]
    while stack:
        pid = stack.pop()
        if pid in found:
            continue
        found.add(pid)
        stack.extend(_child_pids(pid))
    return found


def _stop_tracked_pids(known: set[int], proc: subprocess.Popen, timeout: float = 30.0) -> bool:
    """Tree-kill only tracked PIDs from the spawned test run."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is None:
            known |= _descendant_pids(proc.pid)
        live = [pid for pid in known if _pid_alive(pid)]
        if not live:
            return True
        for pid in live:
            _kill_process_tree(pid)
        time.sleep(0.35)
    return not any(_pid_alive(pid) for pid in known)


def main() -> int:
    if not EXE.is_file():
        print("missing exe", EXE, file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        appdata = Path(td) / "Roaming"
        local = Path(td) / "Local"
        appdata.mkdir(parents=True)
        local.mkdir(parents=True)
        env = os.environ.copy()
        env["APPDATA"] = str(appdata)
        env["LOCALAPPDATA"] = str(local)
        log_path = local / "DirectTrans" / "logs" / "directtrans.log"
        proc = subprocess.Popen([str(EXE)], env=env, cwd=str(ROOT))
        known_pids: set[int] = {proc.pid}
        deadline = time.time() + 25
        text = ""
        try:
            while time.time() < deadline:
                time.sleep(0.5)
                known_pids |= _descendant_pids(proc.pid)
                if log_path.is_file():
                    text = log_path.read_text(encoding="utf-8", errors="replace")
                    if "DirectTrans initialized and running" in text and (
                        "Registered hotkey via ctypes:" in text
                    ):
                        break
        finally:
            if not _stop_tracked_pids(known_pids, proc):
                print(
                    "FAIL: spawned exe process tree still alive after PID taskkill",
                    file=sys.stderr,
                )
                return 1
        bad = any(
            x in text
            for x in ("KeyError", "Traceback", "ImportError", "ArgumentError")
        )
        print("log_path", log_path)
        for line in text.splitlines():
            if "Registered hotkey via ctypes:" in line or (
                "DirectTrans initialized and running" in line
            ):
                print(line)
        if bad:
            print("FAIL: error strings in log", file=sys.stderr)
            return 1
        if "Registered hotkey via ctypes:" not in text or (
            "DirectTrans initialized and running" not in text
        ):
            print("FAIL: missing expected log lines", file=sys.stderr)
            return 1
        print("smoke OK")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())