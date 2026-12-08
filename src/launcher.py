"""dtlauncher.exe — DirectTrans v3 single-point launcher gate & recovery.

Follows v3.0.0-update-contract.md sections 2, 6, 7, 8:
1. Acquire DirectTransApplyMutex (A) -> DirectTransMutationMutex (M) in strict order.
2. Check/reconcile updates/active.json under A+M (fence pending or corrupt authority).
3. Verify current.json + generation manifest + SHA256 + protocol/schema + handle containment.
   On broken current generation, attempt atomic pointer rollback to verified previous_generation.
4. Write updates/launches/<nonce>/launch.json under A+M.
5. Spawn generations/<gen>/DirectTrans.exe via CreateProcessW (non-blocking) under A+M.
6. Immediately close child handles, release M -> release A, and exit 0.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime, timezone
import logging
import os
import sys
import uuid

from config import run_config_migration_hook
from launch_health import (
    APP_PROTOCOL,
    CONFIG_SCHEMA,
    CRASH_ROLLBACK_THRESHOLD,
    DEFAULT_APPLY_MUTEX,
    DEFAULT_MUTATION_MUTEX as DEFAULT_MUTEX_MUTATION,
    LAUNCHER_PROTOCOL,
    acquire_named_mutex,
    add_quarantine_entry,
    close_win32_handle,
    compute_sha256,
    compute_sha256_from_handle,
    evaluate_generation_health,
    get_final_path,
    get_final_path_from_handle,
    get_own_process_identity,
    is_generation_healthy_confirmed,
    open_read_locked_file,
    prune_launch_history,
    read_json_object,
    release_and_close_mutex,
    resolve_data_dir,
    update_state_bulletin,
    utc_now_iso as _utc_now_iso,
    write_json_atomic,
)

DEFAULT_MUTEX_TIMEOUT_MS = 3000

FILE_TYPE_UNKNOWN = 0x0000
INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value
STD_OUTPUT_HANDLE = -11
STD_ERROR_HANDLE = -12

CREATE_NEW_PROCESS_GROUP = 0x00000200
DETACHED_PROCESS = 0x00000008
CREATE_UNICODE_ENVIRONMENT = 0x00000400

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.POINTER(ctypes.c_byte)),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


_kernel32.CreateProcessW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.LPWSTR,
    wintypes.LPVOID,
    wintypes.LPVOID,
    wintypes.BOOL,
    wintypes.DWORD,
    wintypes.LPVOID,
    wintypes.LPCWSTR,
    ctypes.POINTER(STARTUPINFOW),
    ctypes.POINTER(PROCESS_INFORMATION),
]
_kernel32.CreateProcessW.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.GetStdHandle.argtypes = [wintypes.DWORD]
_kernel32.GetStdHandle.restype = wintypes.HANDLE
_kernel32.GetFileType.argtypes = [wintypes.HANDLE]
_kernel32.GetFileType.restype = wintypes.DWORD


def resolve_install_root(argv: list[str] | None = None) -> tuple[str, list[str]]:
    """Return (install_root, remaining_args_to_forward)."""
    args = list(sys.argv[1:] if argv is None else argv)
    forwarded: list[str] = []
    explicit_root = os.environ.get("DIRECTTRANS_INSTALL_ROOT", "").strip()

    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--install-root" and i + 1 < len(args):
            explicit_root = args[i + 1]
            i += 2
            continue
        if arg.startswith("--install-root="):
            explicit_root = arg.split("=", 1)[1]
            i += 1
            continue
        if arg == "--no-ui":
            i += 1
            continue
        forwarded.append(arg)
        i += 1

    if explicit_root:
        return os.path.abspath(explicit_root), forwarded
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable)), forwarded
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__))), forwarded


def _setup_logger(data_dir: str) -> logging.Logger:
    log_dir = os.path.join(data_dir, "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, "dtlauncher.log")
    logger = logging.getLogger("dtlauncher")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    try:
        if os.path.isfile(log_path) and os.path.getsize(log_path) > 1_048_576:
            backup = log_path + ".1"
            if os.path.isfile(backup):
                os.remove(backup)
            os.replace(log_path, backup)
    except OSError:
        pass
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
    logger.addHandler(fh)
    return logger


def _close_held_handles(info: dict | None) -> None:
    if not info:
        return
    handles = info.pop("_held_handles", None)
    if handles:
        for h in handles:
            close_win32_handle(h)


def verify_generation(
    install_root: str,
    generation: str,
    expected_current: dict | None = None,
    *,
    hold_handles: bool = False,
) -> tuple[bool, str, dict | None]:
    """Verify generation dir, manifest, protocol/schema, handle containment, and SHA256.

    Opens DirectTrans.exe and dtlauncher.exe with FILE_SHARE_READ only (no write/delete share)
    and verifies final path + SHA256 directly on the open handles to prevent TOCTOU swaps.
    When hold_handles=True, keeps the read-locked handles open in info["_held_handles"] until
    the caller closes them after CreateProcessW.
    """
    if not generation or any(c in generation for c in ("/", "\\", "..")):
        return False, "invalid_generation_name", None

    gen_dir = os.path.join(install_root, "generations", generation)
    manifest_path = os.path.join(gen_dir, "manifest.json")
    app_exe = os.path.join(gen_dir, "DirectTrans.exe")
    launcher_exe = os.path.join(gen_dir, "dtlauncher.exe")

    if not os.path.isdir(gen_dir) or not os.path.isfile(app_exe) or not os.path.isfile(launcher_exe):
        return False, "generation_files_missing", None

    manifest = read_json_object(manifest_path)
    if not manifest or manifest.get("schema") != 1:
        return False, "manifest_invalid", None
    if manifest.get("generation") != generation:
        return False, "manifest_generation_mismatch", None
    if (
        manifest.get("app_protocol") != APP_PROTOCOL
        or manifest.get("launcher_protocol") != LAUNCHER_PROTOCOL
        or manifest.get("config_schema") != CONFIG_SCHEMA
    ):
        return False, "gate_protocol_mismatch", None

    if expected_current is not None:
        if (
            expected_current.get("app_protocol") != APP_PROTOCOL
            or expected_current.get("launcher_protocol") != LAUNCHER_PROTOCOL
            or expected_current.get("config_schema") != CONFIG_SCHEMA
        ):
            return False, "current_protocol_mismatch", None

    final_gen = get_final_path(gen_dir)
    if not final_gen:
        return False, "containment_handle_failed", None

    h_app = open_read_locked_file(app_exe)
    h_launcher = open_read_locked_file(launcher_exe)
    keep_handles = False
    try:
        if not h_app or not h_launcher:
            return False, "containment_handle_failed", None

        final_app = get_final_path_from_handle(h_app)
        final_launcher = get_final_path_from_handle(h_launcher)
        if not final_app or not final_launcher:
            return False, "containment_handle_failed", None

        prefix = os.path.normcase(final_gen.rstrip("\\/") + os.sep)
        if not os.path.normcase(final_app).startswith(prefix) or not os.path.normcase(final_launcher).startswith(prefix):
            return False, "containment_failed", None

        real_app_sha = compute_sha256_from_handle(h_app)
        real_launcher_sha = compute_sha256_from_handle(h_launcher)
        if real_app_sha != str(manifest.get("app_sha256", "")).lower():
            return False, "manifest_app_hash_mismatch", None
        if real_launcher_sha != str(manifest.get("launcher_sha256", "")).lower():
            return False, "manifest_launcher_hash_mismatch", None

        if expected_current is not None:
            if real_app_sha != str(expected_current.get("app_sha256", "")).lower():
                return False, "current_app_hash_mismatch", None
            cur_l_sha = str(expected_current.get("launcher_sha256", "")).lower()
            if cur_l_sha and real_launcher_sha != cur_l_sha:
                return False, "current_launcher_hash_mismatch", None

        info = {
            "generation": generation,
            "version": str(manifest.get("version", "")),
            "app_sha256": real_app_sha,
            "launcher_sha256": real_launcher_sha,
            "app_exe": final_app,
            "launcher_exe": final_launcher,
        }
        if hold_handles:
            info["_held_handles"] = (h_app, h_launcher)
            keep_handles = True
        return True, "ok", info
    finally:
        if not keep_handles:
            close_win32_handle(h_app)
            close_win32_handle(h_launcher)


def _supersede_orphan_attempts(updates_dir: str, pid: int, ctime: str, reason: str, logger: logging.Logger) -> int:
    attempts_dir = os.path.join(updates_dir, "attempts")
    max_epoch = 0
    if not os.path.isdir(attempts_dir):
        return max_epoch
    try:
        entries = os.listdir(attempts_dir)
    except OSError:
        return max_epoch
    for nonce in entries:
        attempt_dir = os.path.join(attempts_dir, nonce)
        if not os.path.isdir(attempt_dir):
            continue
        intent = read_json_object(os.path.join(attempt_dir, "intent.json")) or {}
        epoch = intent.get("epoch", -1)
        if isinstance(epoch, int) and epoch > max_epoch:
            max_epoch = epoch
        outcome_path = os.path.join(attempt_dir, "outcome.json")
        if os.path.exists(outcome_path):
            continue
        try:
            write_json_atomic(
                outcome_path,
                {
                    "schema": 1,
                    "nonce": nonce,
                    "epoch": epoch,
                    "decision": "superseded",
                    "reason": reason,
                    "by": {"pid": pid, "start": ctime},
                    "at": _utc_now_iso(),
                },
            )
            logger.info("Superseded orphan attempt nonce=%s reason=%s", nonce, reason)
        except Exception as exc:
            logger.warning("Failed superseding orphan attempt %s: %s", nonce, exc)
    return max_epoch


def _protocols_match_current(prev_manifest: dict, current_data: dict | None) -> bool:
    """Enforce Contract §8: auto-rollback only when app_protocol, launcher_protocol, config_schema match current."""
    if not current_data:
        return True
    for key in ("app_protocol", "launcher_protocol", "config_schema"):
        cur_val = current_data.get(key)
        if cur_val is not None and prev_manifest.get(key) != cur_val:
            return False
    return True


def _restore_previous_generation(
    install_root: str,
    current_data: dict | None,
    logger: logging.Logger,
    *,
    updates_dir: str | None = None,
    reason: str = "rollback",
    hold_handles: bool = False,
) -> tuple[bool, dict | None]:
    if not current_data:
        return False, None
    prev_gen = str(current_data.get("previous_generation", "") or "").strip()
    cur_gen = str(current_data.get("generation", "") or "").strip()
    if not prev_gen or prev_gen == cur_gen:
        return False, None

    ok, v_reason, info = verify_generation(install_root, prev_gen, expected_current=None, hold_handles=hold_handles)
    if not ok or info is None:
        logger.error("Cannot restore previous_generation=%s: %s", prev_gen, v_reason)
        return False, None

    prev_manifest = read_json_object(os.path.join(install_root, "generations", prev_gen, "manifest.json")) or {}
    if not _protocols_match_current(prev_manifest, current_data):
        _close_held_handles(info)
        logger.error(
            "Refusing auto-rollback from %s to %s: protocol/config_schema mismatch (cross-major)",
            cur_gen,
            prev_gen,
        )
        return False, None

    new_current = {
        "schema": 1,
        "generation": prev_gen,
        "previous_generation": "",
        "version": info["version"],
        "nonce": "launcher_rollback",
        "app_sha256": info["app_sha256"],
        "launcher_sha256": info["launcher_sha256"],
        "app_protocol": int(prev_manifest.get("app_protocol", APP_PROTOCOL)),
        "launcher_protocol": int(prev_manifest.get("launcher_protocol", LAUNCHER_PROTOCOL)),
        "config_schema": int(prev_manifest.get("config_schema", CONFIG_SCHEMA)),
        "installed_at": _utc_now_iso(),
    }
    write_json_atomic(os.path.join(install_root, "current.json"), new_current)
    logger.warning("Rolled back current.json from %s to previous_generation=%s (%s)", cur_gen, prev_gen, reason)

    if updates_dir:
        bad_ver = str(current_data.get("version", "") or "")
        bad_app_sha = str(current_data.get("app_sha256", "") or "")
        if bad_ver or bad_app_sha:
            add_quarantine_entry(
                updates_dir,
                version=bad_ver,
                generation=cur_gen,
                app_sha256=bad_app_sha,
                reason=reason,
            )
        update_state_bulletin(
            updates_dir,
            {
                "state": "rolled_back",
                "last_error": "apply_failed" if reason != "rollback_failed" else "rollback_failed",
                "apply_on_next_start": False,
                "ready_version": "",
                "rolled_back_from": bad_ver,
                "current_version": info["version"],
            },
        )
    return True, info


def _write_fenced_active_tombstone(
    active_path: str,
    *,
    epoch: int,
    decision: str,
    reason: str,
) -> None:
    now_iso = _utc_now_iso()
    write_json_atomic(
        active_path,
        {
            "schema": 1,
            "epoch": max(0, int(epoch)),
            "nonce": f"fence-{uuid.uuid4().hex[:8]}",
            "target_version": "",
            "status": "terminal",
            "created_at": now_iso,
            "updated_at": now_iso,
            "terminal": {"decision": decision, "reason": reason, "at": now_iso},
        },
    )


def _promote_previous_if_healthy(
    install_root: str,
    updates_dir: str,
    current_data: dict | None,
    target_gen: str,
) -> str:
    """Promote current generation to previous_generation ONLY if healthy-confirmed."""
    if not current_data:
        return ""
    cur_gen = str(current_data.get("generation", "") or "")
    old_prev = str(current_data.get("previous_generation", "") or "")
    if not cur_gen or cur_gen == target_gen:
        return old_prev
    cur_app_sha = str(current_data.get("app_sha256", "") or "")
    if is_generation_healthy_confirmed(install_root, updates_dir, cur_gen, cur_app_sha):
        return cur_gen
    return old_prev


def _reconcile_active_attempt(
    install_root: str,
    updates_dir: str,
    active_path: str,
    pid: int,
    ctime: str,
    logger: logging.Logger,
) -> tuple[bool, str]:
    """Reconcile updates/active.json under A+M. Returns (safe_to_launch, reason)."""
    if not os.path.exists(active_path):
        logger.info("active.json missing; fencing orphan attempts and writing tombstone under A+M")
        max_epoch = _supersede_orphan_attempts(updates_dir, pid, ctime, "active_missing", logger)
        _write_fenced_active_tombstone(
            active_path,
            epoch=max_epoch,
            decision="active_missing_fenced",
            reason="active_missing",
        )
        return True, "active_missing_fenced"

    active = read_json_object(active_path)
    valid_active = (
        active is not None
        and active.get("schema") == 1
        and isinstance(active.get("epoch"), int)
        and active["epoch"] >= 0
        and isinstance(active.get("nonce"), str)
        and bool(active["nonce"])
        and active.get("status") in ("active", "terminal", "superseded")
    )
    if not valid_active:
        logger.error("active.json corrupt/invalid; fencing orphan attempts under A+M")
        max_epoch = _supersede_orphan_attempts(updates_dir, pid, ctime, "active_corrupt", logger)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        backup = os.path.join(updates_dir, f"active.json.corrupt-{ts}.bak")
        try:
            os.replace(active_path, backup)
        except OSError:
            pass
        _write_fenced_active_tombstone(
            active_path,
            epoch=max_epoch,
            decision="active_corrupt_fenced",
            reason="active_corrupt",
        )
        return True, "active_corrupt_fenced"

    status = active["status"]
    if status in ("terminal", "superseded"):
        return True, f"active_{status}"

    # status == "active": reconcile only matching nonce/epoch attempt
    nonce = active["nonce"]
    epoch = active["epoch"]
    attempt_dir = os.path.join(updates_dir, "attempts", nonce)
    intent = read_json_object(os.path.join(attempt_dir, "intent.json"))
    result = read_json_object(os.path.join(attempt_dir, "result.json"))
    outcome_path = os.path.join(attempt_dir, "outcome.json")
    current_path = os.path.join(install_root, "current.json")
    current_data = read_json_object(current_path)

    decision = "failed"
    reason = "unknown_interrupted"
    clear_pending = True

    if result is not None:
        res_valid = (
            result.get("schema") == 1
            and result.get("nonce") == nonce
            and result.get("epoch") == epoch
        )
        if not res_valid:
            decision = "failed"
            reason = "result_identity_or_schema_invalid"
        else:
            phase = result.get("phase")
            if phase == "done":
                target_gen = str(result.get("generation", "") or "")
                after = result.get("after") if isinstance(result.get("after"), dict) else {}
                ok, v_reason, info = verify_generation(install_root, target_gen, expected_current=None)
                if ok and info and info["app_sha256"] == str(after.get("app_sha256", "")).lower():
                    if not current_data or current_data.get("generation") != target_gen:
                        prev = _promote_previous_if_healthy(install_root, updates_dir, current_data, target_gen)
                        write_json_atomic(
                            current_path,
                            {
                                "schema": 1,
                                "generation": target_gen,
                                "previous_generation": prev,
                                "version": info["version"],
                                "nonce": nonce,
                                "app_sha256": info["app_sha256"],
                                "launcher_sha256": info["launcher_sha256"],
                                "app_protocol": APP_PROTOCOL,
                                "launcher_protocol": LAUNCHER_PROTOCOL,
                                "config_schema": CONFIG_SCHEMA,
                                "installed_at": _utc_now_iso(),
                            },
                        )
                    decision = "success"
                    reason = "reconciled_done"
                else:
                    restored, _ = _restore_previous_generation(
                        install_root,
                        current_data,
                        logger,
                        updates_dir=updates_dir,
                        reason=f"done_verify_failed:{v_reason}",
                    )
                    decision = "restored_previous" if restored else "failed"
                    reason = f"done_verify_failed:{v_reason}"
            elif phase == "started":
                target_gen = str(result.get("generation") or (intent or {}).get("generation") or "")
                ok_new, _, info_new = verify_generation(install_root, target_gen, expected_current=None) if target_gen else (False, "no_gen", None)
                expected_hashes = (intent or {}).get("expected") if isinstance((intent or {}).get("expected"), dict) else {}
                exp_app = str(expected_hashes.get("app", "") or "").lower()
                if ok_new and info_new and (not exp_app or info_new["app_sha256"] == exp_app):
                    if not current_data or current_data.get("generation") != target_gen:
                        prev = _promote_previous_if_healthy(install_root, updates_dir, current_data, target_gen)
                        write_json_atomic(
                            current_path,
                            {
                                "schema": 1,
                                "generation": target_gen,
                                "previous_generation": prev,
                                "version": info_new["version"],
                                "nonce": nonce,
                                "app_sha256": info_new["app_sha256"],
                                "launcher_sha256": info_new["launcher_sha256"],
                                "app_protocol": APP_PROTOCOL,
                                "launcher_protocol": LAUNCHER_PROTOCOL,
                                "config_schema": CONFIG_SCHEMA,
                                "installed_at": _utc_now_iso(),
                            },
                        )
                    decision = "success"
                    reason = "reconciled_started_complete"
                else:
                    cur_gen = str((current_data or {}).get("generation", "") or "")
                    ok_cur, _, _ = verify_generation(install_root, cur_gen, expected_current=current_data) if cur_gen else (False, "no_cur", None)
                    if ok_cur:
                        decision = "failed"
                        reason = "interrupted_before_commit"
                        clear_pending = False
                    else:
                        restored, _ = _restore_previous_generation(
                            install_root,
                            current_data,
                            logger,
                            updates_dir=updates_dir,
                            reason="interrupted_mixed_restored",
                        )
                        decision = "restored_previous" if restored else "failed"
                        reason = "interrupted_mixed_restored"
            elif phase == "aborted":
                decision = "superseded" if result.get("error") == "superseded" else "failed"
                reason = str(result.get("error") or "aborted")
            else:
                decision = "failed"
                reason = str(result.get("error") or f"installer_{phase}")
    else:
        if intent and intent.get("phase") == "spawn_failed":
            decision = "failed"
            reason = "spawn_failed"
        else:
            cur_gen = str((current_data or {}).get("generation", "") or "")
            ok_cur, _, _ = verify_generation(install_root, cur_gen, expected_current=current_data) if cur_gen else (False, "no_cur", None)
            if ok_cur:
                decision = "unknown_interrupted"
                reason = "no_result_current_intact"
            else:
                restored, _ = _restore_previous_generation(
                    install_root,
                    current_data,
                    logger,
                    updates_dir=updates_dir,
                    reason="no_result_restored",
                )
                decision = "restored_previous" if restored else "unknown_interrupted"
                reason = "no_result_restored" if restored else "no_result_current_broken"

    now_iso = _utc_now_iso()
    write_json_atomic(
        outcome_path,
        {
            "schema": 1,
            "nonce": nonce,
            "epoch": epoch,
            "decision": decision,
            "reason": reason,
            "by": {"pid": pid, "start": ctime},
            "at": now_iso,
        },
    )
    active["status"] = "terminal"
    active["updated_at"] = now_iso
    active["terminal"] = {"decision": decision, "reason": reason, "at": now_iso}
    write_json_atomic(active_path, active)
    if clear_pending:
        state_patch = {"apply_on_next_start": False}
        if decision == "success":
            state_patch.update({"state": "idle", "last_error": "", "ready_version": ""})
        elif decision == "restored_previous":
            state_patch.update({"state": "rolled_back", "last_error": "apply_failed", "ready_version": ""})
        elif decision == "failed":
            state_patch.update({"state": "failed", "last_error": "apply_failed", "ready_version": ""})
        update_state_bulletin(updates_dir, state_patch)
    logger.info("Reconciled active attempt nonce=%s epoch=%s -> %s (%s)", nonce, epoch, decision, reason)
    return True, f"reconciled_{decision}"


def _build_environment_block(extra: dict[str, str]) -> ctypes.c_wchar_p | None:
    merged = os.environ.copy()
    merged.update(extra)
    items = [f"{k}={v}" for k, v in sorted(merged.items()) if "=" not in k]
    block = "\0".join(items) + "\0\0"
    return ctypes.create_unicode_buffer(block)


def _quote_windows_arg(arg: str) -> str:
    if not arg or any(ch in arg for ch in (' ', '\t', '"')):
        escaped = arg.replace('"', '\\"')
        return f'"{escaped}"'
    return arg


def spawn_app_nonblocking(app_exe: str, forwarded_args: list[str], work_dir: str, extra_env: dict[str, str]) -> tuple[bool, int, int]:
    """Spawn DirectTrans.exe via CreateProcessW without waiting; immediately close handles."""
    cmdline_parts = [_quote_windows_arg(app_exe)] + [_quote_windows_arg(a) for a in forwarded_args]
    cmdline = " ".join(cmdline_parts)

    si = STARTUPINFOW()
    si.cb = ctypes.sizeof(STARTUPINFOW)
    pi = PROCESS_INFORMATION()

    env_buf = _build_environment_block(extra_env)
    flags = CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS | CREATE_UNICODE_ENVIRONMENT

    ok = _kernel32.CreateProcessW(
        app_exe,
        cmdline,
        None,
        None,
        False,
        flags,
        ctypes.cast(env_buf, wintypes.LPVOID),
        work_dir,
        ctypes.byref(si),
        ctypes.byref(pi),
    )
    if not ok:
        err = ctypes.get_last_error()
        return False, 0, int(err)

    child_pid = int(pi.dwProcessId)
    if pi.hThread:
        _kernel32.CloseHandle(pi.hThread)
    if pi.hProcess:
        _kernel32.CloseHandle(pi.hProcess)
    return True, child_pid, 0


def _should_show_ui_dialog(forwarded_args: list[str]) -> bool:
    if os.environ.get("DT_LAUNCHER_NO_UI") == "1" or os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    if "--windows-autostart" in forwarded_args or "--no-ui" in sys.argv:
        return False
    # If stdout or stderr is redirected to a pipe/file (e.g. test runner), do not pop up a modal box.
    for std_id in (STD_OUTPUT_HANDLE, STD_ERROR_HANDLE):
        h = _kernel32.GetStdHandle(std_id)
        if h and h != INVALID_HANDLE_VALUE:
            if _kernel32.GetFileType(h) != FILE_TYPE_UNKNOWN:
                return False
    return True


def _show_error_dialog(title: str, message: str, forwarded_args: list[str]) -> None:
    if not _should_show_ui_dialog(forwarded_args):
        return
    try:
        ctypes.windll.user32.MessageBoxW(None, message, title, 0x00000010)
    except Exception:
        pass


def _run_config_migration(logger: logging.Logger) -> str | None:
    try:
        migrated_path = run_config_migration_hook()
        logger.info("config_migration_hook: path=%s", migrated_path)
        return migrated_path
    except Exception as exc:
        logger.warning("config_migration_hook failed: %s", exc)
        return None


def run_launcher(argv: list[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    data_dir = resolve_data_dir()
    os.makedirs(data_dir, exist_ok=True)
    logger = _setup_logger(data_dir)

    if "--migrate-config" in raw_args:
        try:
            migrated_path = run_config_migration_hook()
            logger.info("config_migration_hook (--migrate-config): path=%s", migrated_path)
            return 0
        except Exception as exc:
            logger.error("config_migration_hook (--migrate-config) failed: %s", exc)
            return 1
        finally:
            for handler in list(logger.handlers):
                try:
                    handler.flush()
                    handler.close()
                except Exception:
                    pass

    install_root, forwarded_args = resolve_install_root(raw_args)
    updates_dir = os.path.join(data_dir, "updates")

    apply_mutex_name = os.environ.get("DT_APPLY_MUTEX", DEFAULT_APPLY_MUTEX)
    mutation_mutex_name = os.environ.get("DT_MUTATION_MUTEX", DEFAULT_MUTEX_MUTATION)
    timeout_ms = int(os.environ.get("DT_LAUNCHER_MUTEX_TIMEOUT_MS", str(DEFAULT_MUTEX_TIMEOUT_MS)))

    h_a, wait_a = acquire_named_mutex(apply_mutex_name, timeout_ms)
    if not h_a:
        logger.warning("gate_decision=blocked_busy_A wait=%s mutex=%s", wait_a, apply_mutex_name)
        _show_error_dialog(
            "DirectTrans",
            "DirectTrans is currently updating. Please try again in a moment.",
            forwarded_args,
        )
        return 10

    h_m = None
    info = None
    try:
        h_m, wait_m = acquire_named_mutex(mutation_mutex_name, timeout_ms)
        if not h_m:
            logger.warning("gate_decision=blocked_busy_M wait=%s mutex=%s", wait_m, mutation_mutex_name)
            _show_error_dialog(
                "DirectTrans",
                "DirectTrans update is in progress. Please try again in a moment.",
                forwarded_args,
            )
            return 10

        pid, ctime = get_own_process_identity()
        active_path = os.path.join(updates_dir, "active.json")
        safe, active_reason = _reconcile_active_attempt(install_root, updates_dir, active_path, pid, ctime, logger)
        if not safe:
            logger.error("gate_decision=blocked_active reason=%s", active_reason)
            return 11

        current_path = os.path.join(install_root, "current.json")
        current_data = read_json_object(current_path)
        if not current_data or current_data.get("schema") != 1:
            logger.error("gate_decision=blocked_current_invalid path=%s", current_path)
            _show_error_dialog(
                "DirectTrans Recovery Error",
                "DirectTrans installation pointer (current.json) is missing or corrupted. Please reinstall DirectTrans.",
                forwarded_args,
            )
            return 12

        gen = str(current_data.get("generation", "") or "").strip()
        ok, v_reason, info = verify_generation(install_root, gen, expected_current=current_data, hold_handles=True)
        if not ok or info is None:
            logger.error("Current generation verification failed (%s: %s); trying previous_generation", gen, v_reason)
            restored, prev_info = _restore_previous_generation(
                install_root,
                current_data,
                logger,
                updates_dir=updates_dir,
                reason=f"verify_failed:{v_reason}",
                hold_handles=True,
            )
            if not restored or prev_info is None:
                logger.error("gate_decision=blocked_recovery_failed gen=%s reason=%s", gen, v_reason)
                _show_error_dialog(
                    "DirectTrans Recovery Error",
                    "DirectTrans could not verify the installed version or recover a previous version. Please reinstall DirectTrans.",
                    forwarded_args,
                )
                return 13
            info = prev_info
        else:
            # Evaluate per-nonce launch health for current generation and trigger B11 auto-rollback at threshold 3
            health = evaluate_generation_health(updates_dir, gen, app_sha256=info["app_sha256"])
            if (
                health["crash_count"] >= CRASH_ROLLBACK_THRESHOLD
                or health["launch_failure_count"] >= CRASH_ROLLBACK_THRESHOLD
            ):
                rb_reason = (
                    "crash_threshold"
                    if health["crash_count"] >= CRASH_ROLLBACK_THRESHOLD
                    else "launch_failure_threshold"
                )
                logger.error(
                    "Generation %s hit health threshold (crashes=%d, launch_failures=%d); attempting auto-rollback",
                    gen,
                    health["crash_count"],
                    health["launch_failure_count"],
                )
                restored, prev_info = _restore_previous_generation(
                    install_root,
                    current_data,
                    logger,
                    updates_dir=updates_dir,
                    reason=rb_reason,
                    hold_handles=True,
                )
                if restored and prev_info is not None:
                    _close_held_handles(info)
                    info = prev_info
                else:
                    logger.warning("Auto-rollback unavailable for %s (no compatible previous_generation)", gen)

        prune_launch_history(updates_dir, current_generation=info["generation"])

        _run_config_migration(logger)

        launch_nonce = uuid.uuid4().hex
        launch_path = os.path.join(updates_dir, "launches", launch_nonce, "launch.json")
        write_json_atomic(
            launch_path,
            {
                "schema": 1,
                "nonce": launch_nonce,
                "generation": info["generation"],
                "version": info["version"],
                "app_sha256": info["app_sha256"],
                "launcher_pid": pid,
                "launcher_ctime": ctime,
                "autostart": "--windows-autostart" in forwarded_args,
                "at": _utc_now_iso(),
            },
        )

        extra_env = {
            "DIRECTTRANS_LAUNCH_NONCE": launch_nonce,
            "DIRECTTRANS_GENERATION": info["generation"],
            "DIRECTTRANS_INSTALL_ROOT": install_root,
        }
        spawn_ok, child_pid, spawn_err = spawn_app_nonblocking(
            info["app_exe"], forwarded_args, os.path.dirname(info["app_exe"]), extra_env
        )
        _close_held_handles(info)
        if not spawn_ok:
            logger.error("gate_decision=spawn_failed err=%s app=%s", spawn_err, info["app_exe"])
            _show_error_dialog(
                "DirectTrans",
                f"Failed to start DirectTrans (error {spawn_err}).",
                forwarded_args,
            )
            return 14

        logger.info(
            "gate_decision=allowed generation=%s child_pid=%s launch_nonce=%s",
            info["generation"],
            child_pid,
            launch_nonce,
        )
        return 0
    finally:
        _close_held_handles(info)
        # Strict reverse release order: M -> A
        if h_m:
            release_and_close_mutex(h_m)
        if h_a:
            release_and_close_mutex(h_a)
        for handler in list(logger.handlers):
            try:
                handler.flush()
                handler.close()
            except Exception:
                pass


if __name__ == "__main__":
    raise SystemExit(run_launcher())
