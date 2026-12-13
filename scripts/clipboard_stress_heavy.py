"""
Probability stress for clipboard heap races (run locally; not CI).
"""
from __future__ import annotations

import random
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import win32con

from clipboard_util import CF_RTF, ClipboardUtil

SAMPLES = [
    {win32con.CF_UNICODETEXT: "Plain English"},
    {win32con.CF_UNICODETEXT: "Tiếng Việt có dấu và emoji 😀"},
    {win32con.CF_UNICODETEXT: "X" * 4200},
    {win32con.CF_UNICODETEXT: "Browser-ish\n" * 40, win32con.CF_TEXT: b"ansi\x00"},
    {win32con.CF_UNICODETEXT: "Word-ish", CF_RTF: b"{\\rtf1\\ansi plain \\par}"},
]


def _round_once(payload, lock):
    # Hold the same lock across write+read (matches main._clipboard_lock scope).
    with lock:
        ClipboardUtil._write_clipboard(payload)
        data = None
        hints = {}
        for attempt in range(30):
            data, hints = ClipboardUtil._read_clipboard()
            if data is not None:
                break
            time.sleep(0.02)
        if data is None:
            raise RuntimeError(hints)
    uni = payload.get(win32con.CF_UNICODETEXT)
    if uni is not None and data.get(win32con.CF_UNICODETEXT) != uni:
        raise RuntimeError("unicode mismatch")


def _worker(wid, rounds, lock, errors):
    rng = random.Random(wid)
    for i in range(rounds):
        try:
            p = dict(rng.choice(SAMPLES))
            if win32con.CF_UNICODETEXT in p:
                p[win32con.CF_UNICODETEXT] = f"{p[win32con.CF_UNICODETEXT]} #{wid}-{i}"
            _round_once(p, lock)
        except Exception as e:
            errors.append((wid, i, e))
            return


def main():
    rpt = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    lock = threading.Lock()
    errors = []
    t0 = time.monotonic()
    threads = [
        threading.Thread(target=_worker, args=(t, rpt, lock, errors), daemon=True)
        for t in range(workers)
    ]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    total = rpt * workers
    line = f"total={total} errors={len(errors)} elapsed={time.monotonic()-t0:.2f}s\n"
    if errors:
        line += f"first_error={errors[0]}\n"
    Path("clipboard_stress_heavy.txt").write_text(line, encoding="utf-8")
    print(line.strip())
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())