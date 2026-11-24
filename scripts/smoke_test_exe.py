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
        while time.time() < deadline:
            time.sleep(0.5)
            if log_path.is_file():
                text = log_path.read_text(encoding="utf-8", errors="replace")
                if "DirectTrans initialized and running" in text and "Registered hotkey via ctypes:" in text:
                    break
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        bad = any(x in text for x in ("KeyError", "Traceback", "ImportError"))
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
        print("smoke OK")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())