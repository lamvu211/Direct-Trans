"""update_coordinator.py — DirectTrans v3 `--apply-update` coordinator (Contract B2–B9, §9).

Spawned from a unique temp copy (%TEMP%/DirectTrans-<nonce>-<rand>/dt-update-coordinator.exe)
with `--apply-update`. Executes BEFORE app mutex, kill_old_processes, config load, UI,
tray, hotkeys, or update checks, and never reads/writes config.json.
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

from launch_health import (
    APP_PROTOCOL,
    CONFIG_SCHEMA,
    DEFAULT_APPLY_MUTEX,
    DEFAULT_MUTATION_MUTEX,
    LAUNCHER_PROTOCOL,
    acquire_named_mutex,
    add_quarantine_entry,
    compute_sha256,
    get_own_process_identity,
    is_process_identity_alive,
    is_quarantined,
    read_json_object,
    release_and_close_mutex,
    update_state_bulletin,
    utc_now_iso,
    write_json_atomic,
)
from launcher import (
    _restore_previous_generation,
    _supersede_orphan_attempts,
    spawn_app_nonblocking,
    verify_generation,
)
from update_service import verify_manifest_and_checksums_data

EXIT_OK = 0
EXIT_BUSY = 10
EXIT_VERIFY_FAIL = 11
EXIT_INSTALLER_FAIL = 12
EXIT_TIMEOUT_STUCK = 13
EXIT_RELAUNCH_FAIL = 14

APP_SINGLE_MUTEX_NAME = "DirectTrans_SingleInstance_Mutex"
SYNCHRONIZE_ACCESS = 0x00100000
MOVEFILE_DELAY_UNTIL_REBOOT = 0x00000004

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.OpenMutexW.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.MoveFileExW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
_kernel32.MoveFileExW.restype = wintypes.BOOL


def _setup_coordinator_logger(data_dir: str) -> logging.Logger:
    log_dir = os.path.join(data_dir, "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, "dt-coordinator.log")
    logger = logging.getLogger("DirectTrans.coordinator")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
    logger.addHandler(fh)
    return logger


def _is_single_instance_mutex_held() -> bool:
    mutex_name = os.environ.get("DT_SINGLE_INSTANCE_MUTEX", APP_SINGLE_MUTEX_NAME)
    h = _kernel32.OpenMutexW(SYNCHRONIZE_ACCESS, False, mutex_name)
    if h:
        _kernel32.CloseHandle(h)
        return True
    return False


def wait_for_old_app_exit(
    app_pid: int | None,
    app_start: str | None,
    *,
    timeout_s: float = 15.0,
) -> bool:
    """Wait until old app identity exits and DirectTrans_SingleInstance_Mutex is released."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        pid_alive = bool(app_pid and app_start and is_process_identity_alive(app_pid, app_start))
        mutex_held = _is_single_instance_mutex_held()
        if not pid_alive and not mutex_held:
            return True
        time.sleep(0.1)
    return not _is_single_instance_mutex_held()


def create_exclusive_coordinator_temp_dir(nonce_hint: str = "") -> str:
    """Create unique %TEMP%/DirectTrans-<nonce>-<rand> directory with owner.json."""
    tag = (nonce_hint or uuid.uuid4().hex)[:8]
    rand = uuid.uuid4().hex[:8]
    base_tmp = tempfile.gettempdir()
    temp_dir = os.path.abspath(os.path.join(base_tmp, f"DirectTrans-{tag}-{rand}"))
    os.makedirs(temp_dir, exist_ok=False)
    pid, start = get_own_process_identity()
    write_json_atomic(
        os.path.join(temp_dir, "owner.json"),
        {
            "schema": 1,
            "temp_dir": temp_dir,
            "owner_pid": pid,
            "owner_start": start,
            "created_at": utc_now_iso(),
        },
    )
    return temp_dir


def cleanup_own_temp_dir(temp_dir: str | None) -> None:
    """Remove only our own exclusive temp dir verified via owner.json."""
    if not temp_dir or not os.path.isdir(temp_dir):
        return
    owner = read_json_object(os.path.join(temp_dir, "owner.json"))
    if not owner or os.path.abspath(str(owner.get("temp_dir", ""))) != os.path.abspath(temp_dir):
        return
    try:
        shutil.rmtree(temp_dir, ignore_errors=False)
    except OSError:
        # Running coordinator exe cannot delete itself directly while running; best-effort cleanup
        for root, dirs, files in os.walk(temp_dir, topdown=False):
            for f in files:
                fp = os.path.join(root, f)
                try:
                    os.remove(fp)
                except OSError:
                    _kernel32.MoveFileExW(fp, None, MOVEFILE_DELAY_UNTIL_REBOOT)
            for d in dirs:
                try:
                    os.rmdir(os.path.join(root, d))
                except OSError:
                    pass
        try:
            os.rmdir(temp_dir)
        except OSError:
            _kernel32.MoveFileExW(temp_dir, None, MOVEFILE_DELAY_UNTIL_REBOOT)


def spawn_coordinator_for_apply(
    *,
    staged_manifest_path: str,
    staged_setup_path: str,
    install_root: str,
    data_dir: str,
    target_version: str,
    autostart: bool = False,
) -> tuple[bool, str]:
    """Copy app binary to temp coordinator dir (when frozen) and spawn `--apply-update`."""
    temp_dir = create_exclusive_coordinator_temp_dir()
    pid, ctime = get_own_process_identity()
    cli_args = [
        "--apply-update",
        "--staged-manifest",
        staged_manifest_path,
        "--staged-setup",
        staged_setup_path,
        "--install-root",
        install_root,
        "--data-dir",
        data_dir,
        "--target-version",
        target_version,
        "--app-pid",
        str(pid),
        "--app-start",
        ctime,
        "--temp-dir",
        temp_dir,
    ]
    if autostart:
        cli_args.append("--windows-autostart")

    if getattr(sys, "frozen", False):
        coord_exe = os.path.join(temp_dir, "dt-update-coordinator.exe")
        shutil.copy2(sys.executable, coord_exe)
        ok, _, err = spawn_app_nonblocking(coord_exe, cli_args, temp_dir, os.environ.copy())
        if not ok:
            cleanup_own_temp_dir(temp_dir)
            return False, f"spawn_coordinator_failed:{err}"
        return True, ""

    # Non-frozen dev/test invocation
    coord_script = os.path.abspath(__file__)
    ok, _, err = spawn_app_nonblocking(
        sys.executable, [coord_script] + cli_args, temp_dir, os.environ.copy()
    )
    if not ok:
        cleanup_own_temp_dir(temp_dir)
        return False, f"spawn_coordinator_failed:{err}"
    return True, ""


def cleanup_orphan_generations(install_root: str, updates_dir: str, logger: logging.Logger) -> None:
    """Delete generations not in {current, previous} and not referenced by open attempts."""
    gens_dir = os.path.join(install_root, "generations")
    if not os.path.isdir(gens_dir):
        return
    current_data = read_json_object(os.path.join(install_root, "current.json")) or {}
    protected: set[str] = set()
    for key in ("generation", "previous_generation"):
        val = str(current_data.get(key, "") or "").strip()
        if val:
            protected.add(val)

    attempts_dir = os.path.join(updates_dir, "attempts")
    if os.path.isdir(attempts_dir):
        for nonce in os.listdir(attempts_dir):
            adir = os.path.join(attempts_dir, nonce)
            if not os.path.isdir(adir) or os.path.exists(os.path.join(adir, "outcome.json")):
                continue
            intent = read_json_object(os.path.join(adir, "intent.json")) or {}
            res = read_json_object(os.path.join(adir, "result.json")) or {}
            for g in (intent.get("generation"), res.get("generation")):
                if isinstance(g, str) and g:
                    protected.add(g)

    for entry in os.listdir(gens_dir):
        if entry in protected:
            continue
        full = os.path.join(gens_dir, entry)
        if os.path.isdir(full):
            try:
                shutil.rmtree(full)
                logger.info("Cleaned up unused generation %s", entry)
            except OSError as exc:
                logger.warning("Could not delete old generation %s: %s", entry, exc)


def _compute_max_known_epoch(updates_dir: str, active: dict | None) -> int:
    max_ep = 0
    if active and isinstance(active.get("epoch"), int) and active["epoch"] > max_ep:
        max_ep = active["epoch"]
    attempts_dir = os.path.join(updates_dir, "attempts")
    if os.path.isdir(attempts_dir):
        for nonce in os.listdir(attempts_dir):
            intent = read_json_object(os.path.join(attempts_dir, nonce, "intent.json"))
            if intent and isinstance(intent.get("epoch"), int) and intent["epoch"] > max_ep:
                max_ep = intent["epoch"]
    return max_ep


def _verify_staged_inputs(
    *,
    staged_manifest_path: str,
    staged_setup_path: str,
    target_version: str,
    install_root: str,
    updates_dir: str,
) -> tuple[bool, str, dict | None]:
    if not os.path.isfile(staged_manifest_path) or not os.path.isfile(staged_setup_path):
        return False, "asset_missing", None
    checksums_path = os.path.join(os.path.dirname(staged_manifest_path), "SHA256SUMS.txt")
    if not os.path.isfile(checksums_path):
        return False, "hash_missing", None
    try:
        with open(staged_manifest_path, "rb") as f:
            man_bytes = f.read()
        with open(checksums_path, "r", encoding="utf-8") as f:
            sum_text = f.read()
    except OSError:
        return False, "asset_missing", None

    installed_current = read_json_object(os.path.join(install_root, "current.json"))
    ok_gate, reason, manifest = verify_manifest_and_checksums_data(
        man_bytes,
        sum_text,
        target_version=target_version,
        installed_current=installed_current,
    )
    if not ok_gate or manifest is None:
        return False, reason, None

    setup_meta = manifest["files"]["setup"]
    app_meta = manifest["files"]["app"]
    if is_quarantined(
        updates_dir,
        version=target_version,
        app_sha256=app_meta["sha256"],
        setup_sha256=setup_meta["sha256"],
    ):
        return False, "quarantined", None

    if os.path.getsize(staged_setup_path) != int(setup_meta["size"]):
        return False, "size_mismatch", None

    if compute_sha256(staged_setup_path) != str(setup_meta["sha256"]).lower():
        return False, "hash_mismatch", None

    return True, "ok", manifest


def _default_spawn_installer(cmd: list[str]) -> subprocess.Popen:
    return subprocess.Popen(cmd, close_fds=True)


def run_coordinator(
    *,
    staged_manifest_path: str,
    staged_setup_path: str,
    install_root: str,
    data_dir: str,
    target_version: str,
    app_pid: int | None = None,
    app_start: str | None = None,
    temp_dir: str | None = None,
    autostart: bool = False,
    installer_timeout_s: float = 180.0,
    mutex_timeout_ms: int = 5000,
    installer_spawner=None,
    relaunch_spawner=None,
) -> int:
    """Execute full B2–B9 coordinator flow and return Spec §6 exit code."""
    updates_dir = os.path.join(data_dir, "updates")
    os.makedirs(updates_dir, exist_ok=True)
    logger = _setup_coordinator_logger(data_dir)
    spawner = installer_spawner or _default_spawn_installer
    relaunch = relaunch_spawner or spawn_app_nonblocking

    try:
        if not wait_for_old_app_exit(app_pid, app_start):
            logger.error("Old app did not exit before apply deadline")
            return EXIT_BUSY

        # B2 copy-hash invariant when running as frozen temp copy
        if getattr(sys, "frozen", False):
            cur = read_json_object(os.path.join(install_root, "current.json"))
            if cur and cur.get("app_sha256"):
                own_sha = compute_sha256(sys.executable)
                if own_sha != str(cur["app_sha256"]).lower():
                    logger.error("Coordinator copy hash mismatch against current.json")
                    return EXIT_VERIFY_FAIL

        ok_stage, stage_reason, manifest = _verify_staged_inputs(
            staged_manifest_path=staged_manifest_path,
            staged_setup_path=staged_setup_path,
            target_version=target_version,
            install_root=install_root,
            updates_dir=updates_dir,
        )
        if not ok_stage or manifest is None:
            logger.error("Staged re-verification failed before apply: %s", stage_reason)
            update_state_bulletin(
                updates_dir,
                {"state": "failed", "last_error": stage_reason, "apply_on_next_start": False},
            )
            return EXIT_VERIFY_FAIL

        apply_mutex_name = os.environ.get("DT_APPLY_MUTEX", DEFAULT_APPLY_MUTEX)
        mutation_mutex_name = os.environ.get("DT_MUTATION_MUTEX", DEFAULT_MUTATION_MUTEX)

        h_a, _ = acquire_named_mutex(apply_mutex_name, mutex_timeout_ms)
        if not h_a:
            logger.warning("Coordinator busy: could not acquire ApplyMutex A")
            return EXIT_BUSY

        coord_pid, coord_ctime = get_own_process_identity()
        active_path = os.path.join(updates_dir, "active.json")
        nonce = uuid.uuid4().hex
        attempt_dir = os.path.join(updates_dir, "attempts", nonce)
        os.makedirs(attempt_dir, exist_ok=True)
        intent_path = os.path.join(attempt_dir, "intent.json")
        result_path = os.path.join(attempt_dir, "result.json")
        outcome_path = os.path.join(attempt_dir, "outcome.json")
        target_gen = f"{target_version}-{nonce[:8]}"

        exp_app_sha = str(manifest["files"]["app"]["sha256"]).lower()
        exp_launcher_sha = str(manifest["files"]["launcher"]["sha256"]).lower()
        exp_setup_sha = str(manifest["files"]["setup"]["sha256"]).lower()
        exp_app_proto = int(manifest["app_protocol"])
        exp_launcher_proto = int(manifest["launcher_protocol"])
        exp_cfg_schema = int(manifest["config_schema"])

        # B2: Acquire M under A (A -> M) to write active.json + intent.json
        h_m, _ = acquire_named_mutex(mutation_mutex_name, mutex_timeout_ms)
        if not h_m:
            logger.warning("Coordinator busy: could not acquire MutationMutex M")
            release_and_close_mutex(h_a)
            return EXIT_BUSY

        try:
            active_cur = read_json_object(active_path)
            if os.path.exists(active_path) and (
                active_cur is None
                or active_cur.get("schema") != 1
                or not isinstance(active_cur.get("epoch"), int)
                or active_cur.get("status") not in ("active", "terminal", "superseded")
            ):
                _supersede_orphan_attempts(updates_dir, coord_pid, coord_ctime, "coordinator_active_corrupt", logger)
            elif active_cur and active_cur.get("status") == "active":
                old_nonce = str(active_cur.get("nonce", "") or "")
                old_epoch = active_cur.get("epoch", 0)
                if old_nonce:
                    old_outcome = os.path.join(updates_dir, "attempts", old_nonce, "outcome.json")
                    if not os.path.exists(old_outcome):
                        old_result = read_json_object(
                            os.path.join(updates_dir, "attempts", old_nonce, "result.json")
                        )
                        if isinstance(old_result, dict) and old_result.get("phase") == "done":
                            outcome_payload = {
                                "schema": 1,
                                "nonce": old_nonce,
                                "epoch": old_epoch,
                                "decision": "success",
                                "reason": "reconciled_done_on_supersede",
                                "by": {"pid": coord_pid, "start": coord_ctime},
                                "at": utc_now_iso(),
                            }
                        else:
                            outcome_payload = {
                                "schema": 1,
                                "nonce": old_nonce,
                                "epoch": old_epoch,
                                "decision": "superseded",
                                "reason": "superseded_by_new_attempt",
                                "by": {"pid": coord_pid, "start": coord_ctime},
                                "at": utc_now_iso(),
                            }
                        write_json_atomic(old_outcome, outcome_payload)
                active_cur["status"] = "superseded"
                active_cur["updated_at"] = utc_now_iso()
                write_json_atomic(active_path, active_cur)

            new_epoch = _compute_max_known_epoch(updates_dir, active_cur) + 1
            now_iso = utc_now_iso()

            intent_payload = {
                "schema": 1,
                "nonce": nonce,
                "epoch": new_epoch,
                "target_version": target_version,
                "generation": target_gen,
                "staged_path": staged_setup_path,
                "expected": {
                    "setup": exp_setup_sha,
                    "app": exp_app_sha,
                    "launcher": exp_launcher_sha,
                },
                "protocols": {
                    "app": exp_app_proto,
                    "launcher": exp_launcher_proto,
                    "config_schema": exp_cfg_schema,
                },
                "result_path": result_path,
                "phase": "spawn_pending",
                "coordinator": {"pid": coord_pid, "start": coord_ctime},
                "installer": None,
                "at": now_iso,
            }
            write_json_atomic(intent_path, intent_payload)

            active_payload = {
                "schema": 1,
                "epoch": new_epoch,
                "nonce": nonce,
                "target_version": target_version,
                "status": "active",
                "intent_path": intent_path,
                "result_path": result_path,
                "created_at": now_iso,
                "updated_at": now_iso,
                "coordinator": {"pid": coord_pid, "start": coord_ctime},
                "installer": None,
                "terminal": None,
            }
            write_json_atomic(active_path, active_payload)
            update_state_bulletin(
                updates_dir,
                {"state": "applying", "epoch": new_epoch, "nonce": nonce, "last_error": ""},
            )
        finally:
            # Release M BEFORE spawning installer; keep A!
            release_and_close_mutex(h_m)

        # B3: Spawn installer while holding A
        installer_log = os.path.join(data_dir, "logs", f"installer-{nonce[:8]}.log")
        installer_cmd = [
            staged_setup_path,
            "/VERYSILENT",
            "/SUPPRESSMSGBOXES",
            "/NORESTART",
            "/SILENTUPDATE=1",
            f"/DIR={install_root}",
            f"/ATTEMPTNONCE={nonce}",
            f"/ATTEMPTEPOCH={new_epoch}",
            f"/INTENTPATH={intent_path}",
            f"/RESULTPATH={result_path}",
            "/RESULTSCHEMA=1",
            f"/EXPECTEDEXESHA256={exp_app_sha}",
            f"/EXPECTEDLAUNCHERSHA256={exp_launcher_sha}",
            f"/EXPECTEDAPPPROTOCOL={exp_app_proto}",
            f"/EXPECTEDLAUNCHERPROTOCOL={exp_launcher_proto}",
            f"/EXPECTEDCONFIGSCHEMA={exp_cfg_schema}",
            f"/COORDINATORPID={coord_pid}",
            f"/COORDINATORSTART={coord_ctime}",
            f"/TARGETGEN={target_gen}",
            f"/LOGFILE={installer_log}",
        ]

        try:
            proc = spawner(installer_cmd)
        except Exception as spawn_exc:
            logger.error("Installer CreateProcess failed: %s", spawn_exc)
            h_m2, _ = acquire_named_mutex(mutation_mutex_name, mutex_timeout_ms)
            try:
                fail_iso = utc_now_iso()
                intent_payload["phase"] = "spawn_failed"
                intent_payload["error"] = str(spawn_exc)
                write_json_atomic(intent_path, intent_payload)
                write_json_atomic(
                    outcome_path,
                    {
                        "schema": 1,
                        "nonce": nonce,
                        "epoch": new_epoch,
                        "decision": "failed",
                        "reason": "spawn_failed",
                        "by": {"pid": coord_pid, "start": coord_ctime},
                        "at": fail_iso,
                    },
                )
                active_now = read_json_object(active_path)
                if active_now and active_now.get("nonce") == nonce and active_now.get("epoch") == new_epoch:
                    active_now["status"] = "terminal"
                    active_now["updated_at"] = fail_iso
                    active_now["terminal"] = {"decision": "failed", "reason": "spawn_failed", "at": fail_iso}
                    write_json_atomic(active_path, active_now)
                update_state_bulletin(
                    updates_dir,
                    {"state": "failed", "last_error": "apply_failed", "apply_on_next_start": False},
                )
            finally:
                if h_m2:
                    release_and_close_mutex(h_m2)
                release_and_close_mutex(h_a)
            return EXIT_INSTALLER_FAIL

        try:
            installer_rc = proc.wait(timeout=installer_timeout_s)
        except subprocess.TimeoutExpired:
            # AC-U13: Never kill stuck installer, never spawn a second one!
            logger.error("Installer timed out after %.1fs; leaving installer running and releasing A", installer_timeout_s)
            update_state_bulletin(
                updates_dir,
                {"state": "failed", "last_error": "installer_stuck"},
            )
            release_and_close_mutex(h_a)
            return EXIT_TIMEOUT_STUCK

        # B9: Reacquire M (while holding A) to validate result + close authority
        decision = "failed"
        reason = "apply_failed"
        h_m3, _ = acquire_named_mutex(mutation_mutex_name, mutex_timeout_ms)
        if not h_m3:
            release_and_close_mutex(h_a)
            return EXIT_BUSY
        try:
            result = read_json_object(result_path)
            current_data = read_json_object(os.path.join(install_root, "current.json"))
            result_ok = (
                result is not None
                and result.get("schema") == 1
                and result.get("nonce") == nonce
                and result.get("epoch") == new_epoch
                and isinstance(result.get("installer"), dict)
                and bool(result["installer"].get("pid"))
                and result.get("phase") == "done"
                and bool(result.get("current_json_written"))
            )

            verified_ok = False
            if result_ok:
                res_gen = str(result.get("generation", "") or "")
                after = result.get("after") if isinstance(result.get("after"), dict) else {}
                ok_gen, _, gen_info = verify_generation(install_root, res_gen, expected_current=current_data)
                root_launcher = os.path.join(install_root, "dtlauncher.exe")
                root_l_sha = compute_sha256(root_launcher) if os.path.isfile(root_launcher) else ""
                if (
                    ok_gen
                    and gen_info is not None
                    and current_data is not None
                    and current_data.get("generation") == res_gen
                    and gen_info["app_sha256"] == exp_app_sha
                    and gen_info["launcher_sha256"] == exp_launcher_sha
                    and str(after.get("app_sha256", "")).lower() == exp_app_sha
                    and str(after.get("launcher_sha256", "")).lower() == exp_launcher_sha
                    and root_l_sha == exp_launcher_sha
                ):
                    verified_ok = True

            if verified_ok:
                decision = "success"
                reason = "ok"
                cleanup_orphan_generations(install_root, updates_dir, logger)
                update_state_bulletin(
                    updates_dir,
                    {
                        "state": "idle",
                        "last_error": "",
                        "ready_version": "",
                        "apply_on_next_start": False,
                        "current_version": target_version,
                    },
                )
            else:
                res_phase = (result or {}).get("phase", "")
                res_err = str((result or {}).get("error", "") or "")
                if res_phase == "aborted" and res_err == "superseded":
                    decision = "superseded"
                    reason = "superseded"
                else:
                    cur_gen = str((current_data or {}).get("generation", "") or "")
                    ok_cur, _, _ = verify_generation(install_root, cur_gen, expected_current=current_data) if cur_gen else (False, "no_cur", None)
                    if not ok_cur:
                        restored, _ = _restore_previous_generation(
                            install_root,
                            current_data,
                            logger,
                            updates_dir=updates_dir,
                            reason=res_err or f"installer_exit_{installer_rc}",
                        )
                        decision = "restored_previous" if restored else "failed"
                        reason = res_err or "restored_previous"
                    else:
                        decision = "failed"
                        reason = res_err or f"installer_exit_{installer_rc}"
                    if res_err in ("payload_hash_mismatch", "launcher_hash_mismatch", "generation_build_failed", "commit_failed"):
                        add_quarantine_entry(
                            updates_dir,
                            version=target_version,
                            generation=target_gen,
                            app_sha256=exp_app_sha,
                            setup_sha256=exp_setup_sha,
                            reason=reason,
                        )
                    update_state_bulletin(
                        updates_dir,
                        {
                            "state": "rolled_back" if decision == "restored_previous" else "failed",
                            "last_error": "apply_failed" if decision != "restored_previous" else "rolled_back",
                            "apply_on_next_start": False,
                            "ready_version": "",
                        },
                    )

            done_iso = utc_now_iso()
            write_json_atomic(
                outcome_path,
                {
                    "schema": 1,
                    "nonce": nonce,
                    "epoch": new_epoch,
                    "decision": decision,
                    "reason": reason,
                    "by": {"pid": coord_pid, "start": coord_ctime},
                    "at": done_iso,
                },
            )
            active_now = read_json_object(active_path)
            if active_now and active_now.get("nonce") == nonce and active_now.get("epoch") == new_epoch:
                active_now["status"] = "terminal"
                active_now["updated_at"] = done_iso
                active_now["terminal"] = {"decision": decision, "reason": reason, "at": done_iso}
                write_json_atomic(active_path, active_now)
        finally:
            release_and_close_mutex(h_m3)

        # Relaunch root dtlauncher.exe non-blocking, then release A immediately (Contract B9)
        root_launcher = os.path.join(install_root, "dtlauncher.exe")
        launch_args = ["--windows-autostart"] if autostart else []
        relaunch_ok, _, relaunch_err = relaunch(
            root_launcher, launch_args, install_root, os.environ.copy()
        )
        release_and_close_mutex(h_a)

        if not relaunch_ok:
            logger.error("Failed relaunching root dtlauncher.exe: %s", relaunch_err)
            return EXIT_RELAUNCH_FAIL

        return EXIT_OK if decision == "success" else EXIT_INSTALLER_FAIL
    finally:
        cleanup_own_temp_dir(temp_dir)
        for handler in list(logger.handlers):
            try:
                handler.flush()
                handler.close()
            except Exception:
                pass


def run_apply_update_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--apply-update", action="store_true")
    parser.add_argument("--staged-manifest", required=True)
    parser.add_argument("--staged-setup", required=True)
    parser.add_argument("--install-root", required=True)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--target-version", required=True)
    parser.add_argument("--app-pid", type=int, default=0)
    parser.add_argument("--app-start", default="")
    parser.add_argument("--temp-dir", default="")
    parser.add_argument("--windows-autostart", action="store_true")
    args, _ = parser.parse_known_args(argv)

    return run_coordinator(
        staged_manifest_path=args.staged_manifest,
        staged_setup_path=args.staged_setup,
        install_root=args.install_root,
        data_dir=args.data_dir,
        target_version=args.target_version,
        app_pid=args.app_pid or None,
        app_start=args.app_start or None,
        temp_dir=args.temp_dir or None,
        autostart=args.windows_autostart,
    )


if __name__ == "__main__":
    raise SystemExit(run_apply_update_cli(sys.argv[1:]))
