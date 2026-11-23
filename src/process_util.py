"""Find and terminate other DirectTrans processes (versioned exe names)."""

from __future__ import annotations

import csv
import io
import logging
import os
import re
import time

from subprocess_util import run_hidden

_DIRECTTRANS_EXE_RE = re.compile(
    r"^directtrans(?:_v\d+(?:\.\d+)*)?\.exe$",
    re.IGNORECASE,
)


def _system32_exe(name: str) -> str:
    return os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"),
        "System32",
        name,
    )


def _is_directtrans_image(image_name: str) -> bool:
    return bool(_DIRECTTRANS_EXE_RE.match(image_name.strip().strip('"')))


def iter_directtrans_pids(exclude_pid: int | None = None) -> list[int]:
    """PIDs whose image name is DirectTrans.exe or DirectTrans_vX.Y.Z.exe."""
    try:
        result = run_hidden(
            [_system32_exe("tasklist.exe"), "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=10,
        )
    except Exception as e:
        logging.warning("tasklist failed while enumerating DirectTrans: %s", e)
        return []

    if result.returncode != 0:
        logging.warning(
            "tasklist exited with code %s: %s",
            result.returncode,
            (result.stderr or "").strip(),
        )
        return []

    pids: list[int] = []
    for row in csv.reader(io.StringIO(result.stdout or "")):
        if len(row) < 2:
            continue
        if not _is_directtrans_image(row[0]):
            continue
        try:
            pid = int(row[1].strip().strip('"'))
        except ValueError:
            continue
        if exclude_pid is not None and pid == exclude_pid:
            continue
        pids.append(pid)
    return pids


def kill_other_directtrans_processes(
    exclude_pid: int | None = None,
    wait_seconds: float = 3.0,
) -> bool:
    """Force-kill other DirectTrans instances; wait until they exit. Returns True if any were killed."""
    pids = iter_directtrans_pids(exclude_pid)
    if not pids:
        return False

    killed_any = False
    taskkill_exe = _system32_exe("taskkill.exe")
    for pid in pids:
        try:
            res = run_hidden(
                [taskkill_exe, "/PID", str(pid), "/F"],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=10,
            )
            if res.returncode == 0:
                logging.info("Terminated stale DirectTrans process PID %s", pid)
                killed_any = True
            else:
                logging.warning(
                    "taskkill PID %s exited with code %s: %s",
                    pid,
                    res.returncode,
                    (res.stderr or res.stdout or "").strip(),
                )
        except Exception as e:
            logging.warning("taskkill PID %s failed: %s", pid, e)

    if not killed_any:
        return False

    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if not iter_directtrans_pids(exclude_pid):
            break
        time.sleep(0.1)
    return True
