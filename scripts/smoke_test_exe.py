"""Isolated smoke test for packaged DirectTrans exe."""
from __future__ import annotations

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


def _kill_directtrans_by_image() -> None:
    taskkill = _taskkill_exe()
    if not os.path.isfile(taskkill):
        return
    subprocess.run(
        [taskkill, "/IM", EXE.name, "/T", "/F"],
        check=False,
        capture_output=True,
    )


def _directtrans_still_running() -> bool:
    try:
        out = subprocess.run(
            [
                "tasklist",
                "/FI",
                f"IMAGENAME eq {EXE.name}",
                "/FO",
                "CSV",
                "/NH",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        return EXE.name.lower() in (out.stdout or "").lower()
    except OSError:
        return False


def _ensure_directtrans_stopped(extra_pid: int | None = None) -> None:
    if extra_pid:
        _kill_process_tree(extra_pid)
    _kill_directtrans_by_image()
    deadline = time.time() + 15.0
    while time.time() < deadline and _directtrans_still_running():
        _kill_directtrans_by_image()
        time.sleep(0.35)


def main() -> int:
    if not EXE.is_file():
        print("missing exe", EXE, file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as td:
        appdata = Path(td) / "Roaming"
        local = Path(td) / "Local"
        appdata.mkdir(parents=True)
        local.mkdir(parents=True)
        env = os.environ.copy()
        env["APPDATA"] = str(appdata)
        env["LOCALAPPDATA"] = str(local)
        log_path = local / "DirectTrans" / "logs" / "directtrans.log"
        proc = subprocess.Popen([str(EXE)], env=env, cwd=str(ROOT))
        deadline = time.time() + 25
        text = ""
        try:
            while time.time() < deadline:
                time.sleep(0.5)
                if log_path.is_file():
                    text = log_path.read_text(encoding="utf-8", errors="replace")
                    if "DirectTrans initialized and running" in text and (
                        "Registered hotkey via ctypes:" in text
                    ):
                        break
        finally:
            _ensure_directtrans_stopped(proc.pid)
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                _ensure_directtrans_stopped(proc.pid)
        bad = any(x in text for x in ("KeyError", "Traceback", "ImportError", "ArgumentError"))
        print("log_path", log_path)
        for line in text.splitlines():
            if "Registered hotkey via ctypes:" in line or "DirectTrans initialized and running" in line:
                print(line)
        if bad:
            print("FAIL: error strings in log", file=sys.stderr)
            return 1
        if "Registered hotkey via ctypes:" not in text or "DirectTrans initialized and running" not in text:
            print("FAIL: missing expected log lines", file=sys.stderr)
            return 1
        if _directtrans_still_running():
            print("FAIL: DirectTrans process still running after taskkill", file=sys.stderr)
            return 1
        print("smoke OK")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
