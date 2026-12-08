"""Shared stdlib-only update/launch health, mutex, and atomic JSON primitives.

Used by both dtlauncher.exe (src/launcher.py) and DirectTrans.exe (src/main.py,
src/update_service.py, src/update_coordinator.py). Must stay strictly stdlib-only
so installer/launcher.spec does not pull UI or HTTP dependencies.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import hashlib
import json
import os
import shutil
import uuid

APP_PROTOCOL = 1
LAUNCHER_PROTOCOL = 1
CONFIG_SCHEMA = 1

DEFAULT_APPLY_MUTEX = r"Local\DirectTransApplyMutex"
DEFAULT_MUTATION_MUTEX = r"Local\DirectTransMutationMutex"

WAIT_OBJECT_0 = 0x00000000
WAIT_ABANDONED = 0x00000080
WAIT_TIMEOUT = 0x00000102
WAIT_FAILED = 0xFFFFFFFF

GENERIC_READ = 0x80000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
FILE_SHARE_DELETE = 0x00000004
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x00000080
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
FILE_BEGIN = 0
INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value

MOVEFILE_REPLACE_EXISTING = 0x00000001
MOVEFILE_WRITE_THROUGH = 0x00000008

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE_CODE = 259

CRASH_ROLLBACK_THRESHOLD = 3
LAUNCH_FAILURE_ROLLBACK_THRESHOLD = 3
INCONCLUSIVE_SECONDS = 30.0
HEALTHY_UPTIME_SECONDS = 10.0
MAX_RETAINED_LAUNCHES = 5

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", wintypes.DWORD),
        ("dwHighDateTime", wintypes.DWORD),
    ]


_kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateMutexW.restype = wintypes.HANDLE
_kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel32.WaitForSingleObject.restype = wintypes.DWORD
_kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
_kernel32.ReleaseMutex.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.GetCurrentProcessId.argtypes = []
_kernel32.GetCurrentProcessId.restype = wintypes.DWORD
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_kernel32.GetExitCodeProcess.restype = wintypes.BOOL
_kernel32.GetProcessTimes.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(FILETIME),
    ctypes.POINTER(FILETIME),
    ctypes.POINTER(FILETIME),
    ctypes.POINTER(FILETIME),
]
_kernel32.GetProcessTimes.restype = wintypes.BOOL
_kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.LPVOID,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HANDLE,
]
_kernel32.CreateFileW.restype = wintypes.HANDLE
_kernel32.GetFinalPathNameByHandleW.argtypes = [
    wintypes.HANDLE,
    wintypes.LPWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
]
_kernel32.GetFinalPathNameByHandleW.restype = wintypes.DWORD
_kernel32.ReadFile.argtypes = [
    wintypes.HANDLE,
    wintypes.LPVOID,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    wintypes.LPVOID,
]
_kernel32.ReadFile.restype = wintypes.BOOL
_kernel32.SetFilePointerEx.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int64,
    ctypes.POINTER(ctypes.c_int64),
    wintypes.DWORD,
]
_kernel32.SetFilePointerEx.restype = wintypes.BOOL
_kernel32.MoveFileExW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
_kernel32.MoveFileExW.restype = wintypes.BOOL


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc_iso(value: str | None) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def resolve_data_dir() -> str:
    local_appdata = (
        os.environ.get("LOCALAPPDATA")
        or os.environ.get("APPDATA")
        or os.path.expanduser("~")
    )
    return os.path.join(local_appdata, "DirectTrans")


def resolve_updates_dir(data_dir: str | None = None) -> str:
    return os.path.join(data_dir or resolve_data_dir(), "updates")


def acquire_named_mutex(name: str, timeout_ms: int) -> tuple[int | None, int]:
    """Create/open named mutex and wait up to timeout_ms. Returns (handle_or_None, wait_result)."""
    handle = _kernel32.CreateMutexW(None, False, name)
    if not handle:
        return None, WAIT_FAILED
    wait_res = _kernel32.WaitForSingleObject(handle, timeout_ms)
    if wait_res in (WAIT_OBJECT_0, WAIT_ABANDONED):
        return int(handle), int(wait_res)
    _kernel32.CloseHandle(handle)
    return None, int(wait_res)


def release_and_close_mutex(handle: int | None) -> None:
    if handle:
        try:
            _kernel32.ReleaseMutex(wintypes.HANDLE(handle))
        finally:
            _kernel32.CloseHandle(wintypes.HANDLE(handle))


def get_own_process_identity() -> tuple[int, str]:
    pid = int(_kernel32.GetCurrentProcessId())
    ctime_str = "0:0"
    h_proc = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if h_proc:
        try:
            ct, et, kt, ut = FILETIME(), FILETIME(), FILETIME(), FILETIME()
            if _kernel32.GetProcessTimes(
                h_proc, ctypes.byref(ct), ctypes.byref(et), ctypes.byref(kt), ctypes.byref(ut)
            ):
                ctime_str = f"{ct.dwHighDateTime}:{ct.dwLowDateTime}"
        finally:
            _kernel32.CloseHandle(h_proc)
    return pid, ctime_str


def is_process_identity_alive(pid: int | None, expected_start: str | None) -> bool:
    """Return True iff process pid is still running and matches expected creation time."""
    if not isinstance(pid, int) or pid <= 0 or not expected_start:
        return False
    h_proc = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h_proc:
        return False
    try:
        exit_code = wintypes.DWORD(0)
        if not _kernel32.GetExitCodeProcess(h_proc, ctypes.byref(exit_code)):
            return False
        if int(exit_code.value) != STILL_ACTIVE_CODE:
            return False
        ct, et, kt, ut = FILETIME(), FILETIME(), FILETIME(), FILETIME()
        if not _kernel32.GetProcessTimes(
            h_proc, ctypes.byref(ct), ctypes.byref(et), ctypes.byref(kt), ctypes.byref(ut)
        ):
            return False
        actual_start = f"{ct.dwHighDateTime}:{ct.dwLowDateTime}"
        return actual_start == str(expected_start).strip()
    finally:
        _kernel32.CloseHandle(h_proc)


def get_final_path_from_handle(h_file: int | None) -> str | None:
    """Resolve real path from an already-open Win32 file/dir handle."""
    if not h_file or h_file == INVALID_HANDLE_VALUE:
        return None
    buf = ctypes.create_unicode_buffer(1024)
    length = _kernel32.GetFinalPathNameByHandleW(wintypes.HANDLE(h_file), buf, 1024, 0)
    if length == 0:
        return None
    if length >= 1024:
        buf = ctypes.create_unicode_buffer(length + 2)
        length = _kernel32.GetFinalPathNameByHandleW(wintypes.HANDLE(h_file), buf, length + 2, 0)
        if length == 0:
            return None
    final_p = buf.value
    if final_p.startswith("\\\\?\\UNC\\"):
        final_p = "\\\\" + final_p[8:]
    elif final_p.startswith("\\\\?\\"):
        final_p = final_p[4:]
    return final_p


def get_final_path(path: str) -> str | None:
    """Resolve real path via CreateFileW + GetFinalPathNameByHandleW."""
    h_file = _kernel32.CreateFileW(
        path,
        GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
        None,
        OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS,
        None,
    )
    if not h_file or h_file == INVALID_HANDLE_VALUE:
        return None
    try:
        return get_final_path_from_handle(int(h_file))
    finally:
        _kernel32.CloseHandle(h_file)


def open_read_locked_file(path: str) -> int | None:
    """Open file with GENERIC_READ and FILE_SHARE_READ only (blocks write/delete TOCTOU)."""
    h_file = _kernel32.CreateFileW(
        path,
        GENERIC_READ,
        FILE_SHARE_READ,
        None,
        OPEN_EXISTING,
        FILE_ATTRIBUTE_NORMAL,
        None,
    )
    if not h_file or h_file == INVALID_HANDLE_VALUE:
        return None
    return int(h_file)


def close_win32_handle(handle: int | None) -> None:
    if handle and handle != INVALID_HANDLE_VALUE:
        _kernel32.CloseHandle(wintypes.HANDLE(handle))


def compute_sha256_from_handle(h_file: int) -> str:
    """Compute SHA256 directly from an open Win32 file handle (no reopen by path)."""
    new_pos = ctypes.c_int64(0)
    if not _kernel32.SetFilePointerEx(wintypes.HANDLE(h_file), 0, ctypes.byref(new_pos), FILE_BEGIN):
        raise OSError(f"SetFilePointerEx failed: {ctypes.get_last_error()}")
    h = hashlib.sha256()
    buf = (ctypes.c_ubyte * 65536)()
    bytes_read = wintypes.DWORD(0)
    while True:
        ok = _kernel32.ReadFile(wintypes.HANDLE(h_file), buf, 65536, ctypes.byref(bytes_read), None)
        if not ok:
            raise OSError(f"ReadFile failed: {ctypes.get_last_error()}")
        n = int(bytes_read.value)
        if n == 0:
            break
        h.update(memoryview(buf)[:n])
    return h.hexdigest().lower()


def compute_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def write_json_atomic(target_path: str, data: dict) -> None:
    parent = os.path.dirname(os.path.abspath(target_path))
    os.makedirs(parent, exist_ok=True)
    tmp_path = f"{target_path}.{uuid.uuid4().hex[:8]}.new"
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        if not _kernel32.MoveFileExW(
            tmp_path, target_path, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH
        ):
            os.replace(tmp_path, target_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def read_json_object(path: str) -> dict | None:
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def get_launch_nonce() -> str | None:
    """Return launcher-provided nonce, or None for direct launches (Invariant I10)."""
    nonce = os.environ.get("DIRECTTRANS_LAUNCH_NONCE", "").strip()
    return nonce or None


def record_launch_identity(
    data_dir: str,
    nonce: str,
    *,
    generation: str,
    version: str,
    app_sha256: str,
    autostart: bool = False,
) -> str | None:
    if not nonce:
        return None
    pid, ctime = get_own_process_identity()
    path = os.path.join(data_dir, "updates", "launches", nonce, "identity.json")
    write_json_atomic(
        path,
        {
            "schema": 1,
            "nonce": nonce,
            "generation": generation,
            "version": version,
            "app_sha256": app_sha256.lower(),
            "pid": pid,
            "start": ctime,
            "autostart": bool(autostart),
            "at": utc_now_iso(),
        },
    )
    return path


def record_launch_healthy(
    data_dir: str,
    nonce: str,
    *,
    generation: str,
    version: str,
    app_sha256: str,
    uptime_s: float,
) -> str | None:
    if not nonce:
        return None
    pid, ctime = get_own_process_identity()
    path = os.path.join(data_dir, "updates", "launches", nonce, "healthy.json")
    write_json_atomic(
        path,
        {
            "schema": 1,
            "nonce": nonce,
            "generation": generation,
            "version": version,
            "app_sha256": app_sha256.lower(),
            "pid": pid,
            "start": ctime,
            "uptime_s": round(max(0.0, float(uptime_s)), 3),
            "at": utc_now_iso(),
        },
    )
    return path


def record_launch_exit(
    data_dir: str,
    nonce: str,
    *,
    generation: str,
    reason: str,
    uptime_s: float,
) -> str | None:
    if not nonce:
        return None
    pid, ctime = get_own_process_identity()
    path = os.path.join(data_dir, "updates", "launches", nonce, "exit.json")
    write_json_atomic(
        path,
        {
            "schema": 1,
            "nonce": nonce,
            "generation": generation,
            "reason": reason,
            "uptime_s": round(max(0.0, float(uptime_s)), 3),
            "pid": pid,
            "start": ctime,
            "at": utc_now_iso(),
        },
    )
    return path


def is_generation_healthy_confirmed(
    install_root: str,
    updates_dir: str,
    generation: str,
    expected_app_sha: str,
) -> bool:
    """True iff generation manifest + binary hashes match and a matching healthy.json exists."""
    if not generation or not expected_app_sha:
        return False
    gen_dir = os.path.join(install_root, "generations", generation)
    manifest = read_json_object(os.path.join(gen_dir, "manifest.json"))
    app_exe = os.path.join(gen_dir, "DirectTrans.exe")
    launcher_exe = os.path.join(gen_dir, "dtlauncher.exe")
    if not manifest or not os.path.isfile(app_exe) or not os.path.isfile(launcher_exe):
        return False

    real_app_sha = compute_sha256(app_exe)
    real_launcher_sha = compute_sha256(launcher_exe)
    if real_app_sha != expected_app_sha.lower():
        return False
    if real_app_sha != str(manifest.get("app_sha256", "")).lower():
        return False
    if real_launcher_sha != str(manifest.get("launcher_sha256", "")).lower():
        return False

    launches_dir = os.path.join(updates_dir, "launches")
    if not os.path.isdir(launches_dir):
        return False
    try:
        entries = os.listdir(launches_dir)
    except OSError:
        return False
    for nonce in entries:
        healthy = read_json_object(os.path.join(launches_dir, nonce, "healthy.json"))
        if not healthy:
            continue
        if (
            healthy.get("generation") == generation
            and str(healthy.get("app_sha256", "")).lower() == real_app_sha
        ):
            return True
    return False


def classify_launch_dir(
    launch_dir: str,
    now_utc: datetime | None = None,
) -> tuple[str, dict | None]:
    """Classify a single per-nonce launch directory per update-contract §7."""
    launch_data = read_json_object(os.path.join(launch_dir, "launch.json"))
    identity_data = read_json_object(os.path.join(launch_dir, "identity.json"))
    healthy_data = read_json_object(os.path.join(launch_dir, "healthy.json"))
    exit_data = read_json_object(os.path.join(launch_dir, "exit.json"))

    if healthy_data is not None:
        return "healthy", healthy_data

    if exit_data is not None:
        reason = str(exit_data.get("reason", "")).lower()
        if reason in ("user_quit", "apply"):
            return "intentional_exit", exit_data
        if reason == "second_instance":
            return "second_instance", exit_data

    if identity_data is not None:
        pid = identity_data.get("pid")
        start = identity_data.get("start")
        if is_process_identity_alive(pid, start):
            return "second_instance", identity_data
        return "crash", identity_data

    if launch_data is not None:
        ref_now = now_utc or datetime.now(timezone.utc)
        launched_at = parse_utc_iso(launch_data.get("at"))
        if launched_at is not None:
            elapsed = (ref_now - launched_at).total_seconds()
            if elapsed >= INCONCLUSIVE_SECONDS:
                return "launch_failure", launch_data
        return "inconclusive", launch_data

    return "invalid", None


def _launch_sort_key(launch_dir: str) -> tuple[str, str]:
    for name in ("healthy.json", "exit.json", "identity.json", "launch.json"):
        obj = read_json_object(os.path.join(launch_dir, name))
        if obj and isinstance(obj.get("at"), str):
            return (obj["at"], os.path.basename(launch_dir))
    try:
        return (f"{os.path.getmtime(launch_dir):020.6f}", os.path.basename(launch_dir))
    except OSError:
        return ("", os.path.basename(launch_dir))


def evaluate_generation_health(
    updates_dir: str,
    generation: str,
    app_sha256: str | None = None,
    now_utc: datetime | None = None,
) -> dict:
    """Count crashes & launch failures for generation since its latest healthy launch."""
    summary = {
        "healthy_count": 0,
        "crash_count": 0,
        "launch_failure_count": 0,
        "intentional_exit_count": 0,
        "second_instance_count": 0,
        "inconclusive_count": 0,
        "total": 0,
    }
    launches_dir = os.path.join(updates_dir, "launches")
    if not generation or not os.path.isdir(launches_dir):
        return summary

    records: list[tuple[tuple[str, str], str]] = []
    try:
        entries = os.listdir(launches_dir)
    except OSError:
        return summary

    exp_sha = (app_sha256 or "").lower()
    for nonce in entries:
        ldir = os.path.join(launches_dir, nonce)
        if not os.path.isdir(ldir):
            continue
        launch_obj = read_json_object(os.path.join(ldir, "launch.json"))
        ident_obj = read_json_object(os.path.join(ldir, "identity.json"))
        healthy_obj = read_json_object(os.path.join(ldir, "healthy.json"))
        rec_gen = (
            (launch_obj or {}).get("generation")
            or (ident_obj or {}).get("generation")
            or (healthy_obj or {}).get("generation")
        )
        if rec_gen != generation:
            continue
        if exp_sha:
            rec_sha = str(
                (launch_obj or {}).get("app_sha256")
                or (ident_obj or {}).get("app_sha256")
                or (healthy_obj or {}).get("app_sha256")
                or ""
            ).lower()
            if rec_sha and rec_sha != exp_sha:
                continue
        cat, _ = classify_launch_dir(ldir, now_utc=now_utc)
        if cat == "invalid":
            continue
        records.append((_launch_sort_key(ldir), cat))

    records.sort(key=lambda item: item[0])
    # Count failure streaks since the latest healthy confirmation (older crashes before
    # a confirmed healthy session do not trigger rollback).
    last_healthy_idx = -1
    for idx, (_, cat) in enumerate(records):
        if cat == "healthy":
            last_healthy_idx = idx
            summary["healthy_count"] += 1

    relevant = records[last_healthy_idx + 1 :]
    for _, cat in relevant:
        summary["total"] += 1
        key = f"{cat}_count"
        if key in summary:
            summary[key] += 1
    return summary


def prune_launch_history(
    updates_dir: str,
    current_generation: str | None = None,
    keep: int = MAX_RETAINED_LAUNCHES,
) -> None:
    """Keep the most recent `keep` launch dirs and at least one healthy record for current_generation."""
    launches_dir = os.path.join(updates_dir, "launches")
    if not os.path.isdir(launches_dir):
        return
    try:
        entries = [
            os.path.join(launches_dir, name)
            for name in os.listdir(launches_dir)
            if os.path.isdir(os.path.join(launches_dir, name))
        ]
    except OSError:
        return
    if len(entries) <= keep:
        return

    entries.sort(key=_launch_sort_key, reverse=True)
    protected: set[str] = set(entries[:keep])

    if current_generation:
        for ldir in entries:
            healthy = read_json_object(os.path.join(ldir, "healthy.json"))
            if healthy and healthy.get("generation") == current_generation:
                protected.add(ldir)
                break

    for ldir in entries:
        if ldir in protected:
            continue
        cat, _ = classify_launch_dir(ldir)
        if cat == "inconclusive":
            continue
        shutil.rmtree(ldir, ignore_errors=True)


def load_quarantine(updates_dir: str) -> dict:
    path = os.path.join(updates_dir, "quarantine.json")
    data = read_json_object(path)
    if data and data.get("schema") == 1 and isinstance(data.get("entries"), list):
        return data
    return {"schema": 1, "entries": []}


def add_quarantine_entry(
    updates_dir: str,
    *,
    version: str = "",
    generation: str = "",
    app_sha256: str = "",
    setup_sha256: str = "",
    reason: str = "",
) -> None:
    data = load_quarantine(updates_dir)
    entries = list(data.get("entries", []))
    norm_ver = (version or "").strip().lstrip("vV")
    norm_app = (app_sha256 or "").lower()
    norm_setup = (setup_sha256 or "").lower()

    for item in entries:
        if (
            isinstance(item, dict)
            and (norm_ver and item.get("version") == norm_ver)
            and (not norm_app or item.get("app_sha256") == norm_app)
            and (not norm_setup or item.get("setup_sha256") == norm_setup)
        ):
            item["reason"] = reason or item.get("reason", "")
            item["updated_at"] = utc_now_iso()
            write_json_atomic(os.path.join(updates_dir, "quarantine.json"), {"schema": 1, "entries": entries})
            return

    entries.append(
        {
            "version": norm_ver,
            "generation": generation,
            "app_sha256": norm_app,
            "setup_sha256": norm_setup,
            "reason": reason,
            "at": utc_now_iso(),
        }
    )
    write_json_atomic(os.path.join(updates_dir, "quarantine.json"), {"schema": 1, "entries": entries})


def is_quarantined(
    updates_dir: str,
    *,
    version: str = "",
    app_sha256: str = "",
    setup_sha256: str = "",
) -> bool:
    data = load_quarantine(updates_dir)
    norm_ver = (version or "").strip().lstrip("vV")
    norm_app = (app_sha256 or "").lower()
    norm_setup = (setup_sha256 or "").lower()
    for item in data.get("entries", []):
        if not isinstance(item, dict):
            continue
        if norm_setup and item.get("setup_sha256") and item.get("setup_sha256") == norm_setup:
            return True
        if norm_app and item.get("app_sha256") and item.get("app_sha256") == norm_app:
            return True
        if norm_ver and item.get("version") and item.get("version") == norm_ver:
            return True
    return False


def update_state_bulletin(updates_dir: str, patch: dict) -> dict:
    """Atomically merge fields into updates/state.json (bulletin only, never authority)."""
    state_path = os.path.join(updates_dir, "state.json")
    cur = read_json_object(state_path) or {"schema": 1}
    cur["schema"] = 1
    cur.update(patch)
    cur["updated_at"] = utc_now_iso()
    write_json_atomic(state_path, cur)
    return cur
