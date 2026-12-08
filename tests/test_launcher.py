import hashlib
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

import launcher


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().lower()


def _create_generation(
    install_root: Path,
    gen_name: str,
    *,
    version: str = "3.0.0",
    app_bytes: bytes = b"app-binary-v1",
    launcher_bytes: bytes = b"launcher-binary-v1",
    app_protocol: int = 1,
    launcher_protocol: int = 1,
    config_schema: int = 1,
) -> dict:
    gen_dir = install_root / "generations" / gen_name
    gen_dir.mkdir(parents=True, exist_ok=True)
    app_exe = gen_dir / "DirectTrans.exe"
    l_exe = gen_dir / "dtlauncher.exe"
    app_exe.write_bytes(app_bytes)
    l_exe.write_bytes(launcher_bytes)
    app_sha = _sha256_bytes(app_bytes)
    l_sha = _sha256_bytes(launcher_bytes)
    manifest = {
        "schema": 1,
        "generation": gen_name,
        "version": version,
        "app_protocol": app_protocol,
        "launcher_protocol": launcher_protocol,
        "config_schema": config_schema,
        "app_sha256": app_sha,
        "launcher_sha256": l_sha,
    }
    (gen_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return manifest


def _write_current(install_root: Path, manifest: dict, *, previous_generation: str = "") -> None:
    current = {
        "schema": 1,
        "generation": manifest["generation"],
        "previous_generation": previous_generation,
        "version": manifest["version"],
        "nonce": "test-nonce",
        "app_sha256": manifest["app_sha256"],
        "launcher_sha256": manifest["launcher_sha256"],
        "app_protocol": manifest["app_protocol"],
        "launcher_protocol": manifest["launcher_protocol"],
        "config_schema": manifest["config_schema"],
    }
    (install_root / "current.json").write_text(json.dumps(current), encoding="utf-8")


class TestLauncherGate(unittest.TestCase):
    def test_blocks_when_mutation_mutex_held_and_releases_apply_mutex(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "install"
            local = Path(td) / "local"
            root.mkdir()
            local.mkdir()
            m_name = f"Local\\DTTestM_{os.getpid()}_{time.monotonic_ns()}"
            a_name = f"Local\\DTTestA_{os.getpid()}_{time.monotonic_ns()}"

            h_m, w_m = launcher.acquire_named_mutex(m_name, 1000)
            self.assertIsNotNone(h_m)
            try:
                # Hold M from another thread because WaitForSingleObject on same thread is re-entrant!
                import threading

                hold_ready = threading.Event()
                release_ev = threading.Event()
                holder_err = []

                def hold_m():
                    hm2, _ = launcher.acquire_named_mutex(m_name, 1000)
                    if hm2 is None:
                        holder_err.append("failed")
                        hold_ready.set()
                        return
                    hold_ready.set()
                    release_ev.wait(timeout=5)
                    launcher.release_and_close_mutex(hm2)

                # Release on main thread first, let worker thread own M
                launcher.release_and_close_mutex(h_m)
                h_m = None
                t = threading.Thread(target=hold_m, daemon=True)
                t.start()
                hold_ready.wait(timeout=2)
                self.assertEqual(holder_err, [])

                with patch.dict(
                    os.environ,
                    {
                        "LOCALAPPDATA": str(local),
                        "DIRECTTRANS_INSTALL_ROOT": str(root),
                        "DT_APPLY_MUTEX": a_name,
                        "DT_MUTATION_MUTEX": m_name,
                        "DT_LAUNCHER_MUTEX_TIMEOUT_MS": "150",
                        "DT_LAUNCHER_NO_UI": "1",
                    },
                    clear=False,
                ):
                    rc = launcher.run_launcher([])

                release_ev.set()
                t.join(timeout=2)
                self.assertEqual(rc, 10)

                # A must have been released
                ha_check, _ = launcher.acquire_named_mutex(a_name, 100)
                self.assertIsNotNone(ha_check)
                launcher.release_and_close_mutex(ha_check)
            finally:
                if h_m:
                    launcher.release_and_close_mutex(h_m)

    def test_verify_generation_blocks_hash_protocol_and_containment(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "install"
            m = _create_generation(root, "3.0.0-abc12345")
            ok, reason, _ = launcher.verify_generation(root.as_posix(), "3.0.0-abc12345", expected_current=m)
            self.assertTrue(ok, reason)

            # Corrupt binary -> hash mismatch
            (root / "generations" / "3.0.0-abc12345" / "DirectTrans.exe").write_bytes(b"tampered")
            ok, reason, _ = launcher.verify_generation(str(root), "3.0.0-abc12345", expected_current=m)
            self.assertFalse(ok)
            self.assertIn("hash_mismatch", reason)

            # Protocol mismatch
            m2 = _create_generation(root, "3.0.0-proto99", app_protocol=2)
            ok, reason, _ = launcher.verify_generation(str(root), "3.0.0-proto99", expected_current=m2)
            self.assertFalse(ok)
            self.assertEqual(reason, "gate_protocol_mismatch")

            # Containment failure
            _create_generation(root, "3.0.0-escape")
            with patch("launcher.get_final_path", return_value=r"C:\install\generations\3.0.0-escape"), patch(
                "launcher.get_final_path_from_handle",
                side_effect=[r"C:\evil\DirectTrans.exe", r"C:\install\generations\3.0.0-escape\dtlauncher.exe"],
            ):
                ok, reason, _ = launcher.verify_generation(str(root), "3.0.0-escape")
            self.assertFalse(ok)
            self.assertEqual(reason, "containment_failed")

    def test_allows_verified_generation_writes_launch_json_and_forwards_args(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "install"
            local = Path(td) / "local"
            local.mkdir()
            m = _create_generation(root, "3.0.0-gen00001")
            _write_current(root, m)

            spawn_calls = []

            def fake_spawn(app_exe, forwarded_args, work_dir, extra_env):
                spawn_calls.append((app_exe, forwarded_args, work_dir, extra_env))
                return True, 43210, 0

            a_name = f"Local\\DTTestA_{os.getpid()}_{time.monotonic_ns()}"
            m_name = f"Local\\DTTestM_{os.getpid()}_{time.monotonic_ns()}"
            with patch.dict(
                os.environ,
                {
                    "LOCALAPPDATA": str(local),
                    "DIRECTTRANS_INSTALL_ROOT": str(root),
                    "DT_APPLY_MUTEX": a_name,
                    "DT_MUTATION_MUTEX": m_name,
                    "DT_LAUNCHER_NO_UI": "1",
                },
                clear=False,
            ), patch("launcher.spawn_app_nonblocking", side_effect=fake_spawn):
                rc = launcher.run_launcher(["--windows-autostart"])

            self.assertEqual(rc, 0)
            self.assertEqual(len(spawn_calls), 1)
            app_exe, f_args, _, extra_env = spawn_calls[0]
            self.assertTrue(app_exe.lower().endswith(os.path.join("3.0.0-gen00001", "directtrans.exe")))
            self.assertEqual(f_args, ["--windows-autostart"])
            self.assertEqual(extra_env["DIRECTTRANS_GENERATION"], "3.0.0-gen00001")

            launches = list((local / "DirectTrans" / "updates" / "launches").glob("*/launch.json"))
            self.assertEqual(len(launches), 1)
            launch_data = json.loads(launches[0].read_text(encoding="utf-8"))
            self.assertEqual(launch_data["generation"], "3.0.0-gen00001")
            self.assertTrue(launch_data["autostart"])

    def test_broken_current_falls_back_to_verified_previous_generation(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "install"
            local = Path(td) / "local"
            local.mkdir()
            m1 = _create_generation(root, "3.0.0-gen1", app_bytes=b"good-v1")
            m2 = _create_generation(root, "3.0.1-gen2", app_bytes=b"bad-v2")
            _write_current(root, m2, previous_generation="3.0.0-gen1")
            # Corrupt gen2 binary
            (root / "generations" / "3.0.1-gen2" / "DirectTrans.exe").write_bytes(b"corrupted!")

            spawned = []
            a_name = f"Local\\DTTestA_{os.getpid()}_{time.monotonic_ns()}"
            m_name = f"Local\\DTTestM_{os.getpid()}_{time.monotonic_ns()}"
            with patch.dict(
                os.environ,
                {
                    "LOCALAPPDATA": str(local),
                    "DIRECTTRANS_INSTALL_ROOT": str(root),
                    "DT_APPLY_MUTEX": a_name,
                    "DT_MUTATION_MUTEX": m_name,
                    "DT_LAUNCHER_NO_UI": "1",
                },
                clear=False,
            ), patch(
                "launcher.spawn_app_nonblocking",
                side_effect=lambda app_exe, *a, **kw: (spawned.append(app_exe) or True, 999, 0),
            ):
                rc = launcher.run_launcher([])

            self.assertEqual(rc, 0)
            self.assertEqual(len(spawned), 1)
            self.assertIn("3.0.0-gen1", spawned[0])
            cur_after = json.loads((root / "current.json").read_text(encoding="utf-8"))
            self.assertEqual(cur_after["generation"], "3.0.0-gen1")

    def test_corrupt_active_fences_orphans_and_launches_valid_current(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "install"
            local = Path(td) / "local"
            updates = local / "DirectTrans" / "updates"
            orphan = updates / "attempts" / "orphan-nonce-1"
            orphan.mkdir(parents=True)
            (orphan / "intent.json").write_text(json.dumps({"epoch": 4}), encoding="utf-8")
            (updates / "active.json").write_text("{corrupt_json", encoding="utf-8")

            m = _create_generation(root, "3.0.0-gen1")
            _write_current(root, m)

            a_name = f"Local\\DTTestA_{os.getpid()}_{time.monotonic_ns()}"
            m_name = f"Local\\DTTestM_{os.getpid()}_{time.monotonic_ns()}"
            with patch.dict(
                os.environ,
                {
                    "LOCALAPPDATA": str(local),
                    "DIRECTTRANS_INSTALL_ROOT": str(root),
                    "DT_APPLY_MUTEX": a_name,
                    "DT_MUTATION_MUTEX": m_name,
                    "DT_LAUNCHER_NO_UI": "1",
                },
                clear=False,
            ), patch("launcher.spawn_app_nonblocking", return_value=(True, 111, 0)):
                rc = launcher.run_launcher([])

            self.assertEqual(rc, 0)
            outcome = json.loads((orphan / "outcome.json").read_text(encoding="utf-8"))
            self.assertEqual(outcome["decision"], "superseded")
            self.assertEqual(outcome["reason"], "active_corrupt")
            active_tomb = json.loads((updates / "active.json").read_text(encoding="utf-8"))
            self.assertEqual(active_tomb["status"], "terminal")
            self.assertEqual(active_tomb["epoch"], 4)
            self.assertEqual(active_tomb["terminal"]["reason"], "active_corrupt")
            self.assertEqual(len(list(updates.glob("active.json.corrupt-*.bak"))), 1)

    def test_missing_active_fences_orphans_and_writes_tombstone(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "install"
            local = Path(td) / "local"
            updates = local / "DirectTrans" / "updates"
            orphan = updates / "attempts" / "orphan-missing-1"
            orphan.mkdir(parents=True)
            (orphan / "intent.json").write_text(json.dumps({"epoch": 7}), encoding="utf-8")

            m = _create_generation(root, "3.0.0-gen1")
            _write_current(root, m)

            a_name = f"Local\\DTTestA_{os.getpid()}_{time.monotonic_ns()}"
            m_name = f"Local\\DTTestM_{os.getpid()}_{time.monotonic_ns()}"
            with patch.dict(
                os.environ,
                {
                    "LOCALAPPDATA": str(local),
                    "DIRECTTRANS_INSTALL_ROOT": str(root),
                    "DT_APPLY_MUTEX": a_name,
                    "DT_MUTATION_MUTEX": m_name,
                    "DT_LAUNCHER_NO_UI": "1",
                },
                clear=False,
            ), patch("launcher.spawn_app_nonblocking", return_value=(True, 112, 0)):
                rc = launcher.run_launcher([])

            self.assertEqual(rc, 0)
            outcome = json.loads((orphan / "outcome.json").read_text(encoding="utf-8"))
            self.assertEqual(outcome["decision"], "superseded")
            self.assertEqual(outcome["reason"], "active_missing")
            active_tomb = json.loads((updates / "active.json").read_text(encoding="utf-8"))
            self.assertEqual(active_tomb["status"], "terminal")
            self.assertEqual(active_tomb["epoch"], 7)
            self.assertEqual(active_tomb["terminal"]["reason"], "active_missing")

    def test_anti_toctou_holds_file_share_read_across_spawn(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "install"
            local = Path(td) / "local"
            local.mkdir()
            m = _create_generation(root, "3.0.0-toctou")
            _write_current(root, m)
            app_exe = root / "generations" / "3.0.0-toctou" / "DirectTrans.exe"
            other_exe = Path(td) / "evil.exe"
            other_exe.write_bytes(b"evil")

            write_blocked_during_spawn = []
            replace_blocked_during_spawn = []

            def fake_spawn(exe_path, forwarded_args, work_dir, extra_env):
                try:
                    with open(app_exe, "wb") as f:
                        f.write(b"hijack")
                    write_blocked_during_spawn.append(False)
                except PermissionError:
                    write_blocked_during_spawn.append(True)
                try:
                    os.replace(other_exe, app_exe)
                    replace_blocked_during_spawn.append(False)
                except PermissionError:
                    replace_blocked_during_spawn.append(True)
                return True, 555, 0

            a_name = f"Local\\DTTestA_{os.getpid()}_{time.monotonic_ns()}"
            m_name = f"Local\\DTTestM_{os.getpid()}_{time.monotonic_ns()}"
            with patch.dict(
                os.environ,
                {
                    "LOCALAPPDATA": str(local),
                    "DIRECTTRANS_INSTALL_ROOT": str(root),
                    "DT_APPLY_MUTEX": a_name,
                    "DT_MUTATION_MUTEX": m_name,
                    "DT_LAUNCHER_NO_UI": "1",
                },
                clear=False,
            ), patch("launcher.spawn_app_nonblocking", side_effect=fake_spawn):
                rc = launcher.run_launcher([])

            self.assertEqual(rc, 0)
            self.assertEqual(write_blocked_during_spawn, [True])
            self.assertEqual(replace_blocked_during_spawn, [True])
            # Handles must be closed after spawn_app_nonblocking returns
            with open(app_exe, "ab") as f:
                f.write(b"")

    def test_launch_health_classification_and_threshold_auto_rollback(self):
        from datetime import datetime, timedelta, timezone
        import launch_health

        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "install"
            local = Path(td) / "local"
            updates = local / "DirectTrans" / "updates"
            updates.mkdir(parents=True)

            _create_generation(root, "3.0.0-gen1", version="3.0.0", app_bytes=b"good-v1")
            m2 = _create_generation(root, "3.1.0-gen2", version="3.1.0", app_bytes=b"bad-v2")
            _write_current(root, m2, previous_generation="3.0.0-gen1")

            # Seed 2s user_quit -> intentional_exit, NOT crash
            q_dir = updates / "launches" / "q1"
            q_dir.mkdir(parents=True)
            (q_dir / "launch.json").write_text(json.dumps({"generation": "3.1.0-gen2", "at": "2026-12-08T10:00:00Z"}), encoding="utf-8")
            (q_dir / "identity.json").write_text(json.dumps({"generation": "3.1.0-gen2", "pid": 999999, "start": "0:1", "at": "2026-12-08T10:00:00Z"}), encoding="utf-8")
            (q_dir / "exit.json").write_text(json.dumps({"generation": "3.1.0-gen2", "reason": "user_quit", "uptime_s": 2.0, "at": "2026-12-08T10:00:02Z"}), encoding="utf-8")
            cat_q, _ = launch_health.classify_launch_dir(str(q_dir))
            self.assertEqual(cat_q, "intentional_exit")

            # Seed 3 dead-identity crashes for 3.1.0-gen2
            for idx in range(3):
                c_dir = updates / "launches" / f"c{idx}"
                c_dir.mkdir(parents=True)
                ts = (datetime(2026, 12, 8, 10, 1, idx, tzinfo=timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
                (c_dir / "launch.json").write_text(json.dumps({"generation": "3.1.0-gen2", "app_sha256": m2["app_sha256"], "at": ts}), encoding="utf-8")
                (c_dir / "identity.json").write_text(json.dumps({"generation": "3.1.0-gen2", "app_sha256": m2["app_sha256"], "pid": 999990 + idx, "start": "1:2", "at": ts}), encoding="utf-8")

            # Also verify >=30s without identity classifies as launch_failure while <30s is inconclusive
            lf_dir = updates / "launches" / "lf1"
            lf_dir.mkdir(parents=True)
            old_ts = (datetime.now(timezone.utc) - timedelta(seconds=35)).strftime("%Y-%m-%dT%H:%M:%SZ")
            (lf_dir / "launch.json").write_text(json.dumps({"generation": "3.1.0-gen2", "at": old_ts}), encoding="utf-8")
            self.assertEqual(launch_health.classify_launch_dir(str(lf_dir))[0], "launch_failure")

            inc_dir = updates / "launches" / "inc1"
            inc_dir.mkdir(parents=True)
            new_ts = (datetime.now(timezone.utc) - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
            (inc_dir / "launch.json").write_text(json.dumps({"generation": "3.1.0-gen2", "at": new_ts}), encoding="utf-8")
            self.assertEqual(launch_health.classify_launch_dir(str(inc_dir))[0], "inconclusive")

            spawned = []
            a_name = f"Local\\DTTestA_{os.getpid()}_{time.monotonic_ns()}"
            m_name = f"Local\\DTTestM_{os.getpid()}_{time.monotonic_ns()}"
            with patch.dict(
                os.environ,
                {
                    "LOCALAPPDATA": str(local),
                    "DIRECTTRANS_INSTALL_ROOT": str(root),
                    "DT_APPLY_MUTEX": a_name,
                    "DT_MUTATION_MUTEX": m_name,
                    "DT_LAUNCHER_NO_UI": "1",
                },
                clear=False,
            ), patch("launcher.spawn_app_nonblocking", side_effect=lambda app_exe, *a, **kw: (spawned.append(app_exe) or True, 777, 0)):
                rc = launcher.run_launcher([])

            self.assertEqual(rc, 0)
            self.assertIn("3.0.0-gen1", spawned[0])
            cur_after = json.loads((root / "current.json").read_text(encoding="utf-8"))
            self.assertEqual(cur_after["generation"], "3.0.0-gen1")
            self.assertTrue(launch_health.is_quarantined(str(updates), version="3.1.0", app_sha256=m2["app_sha256"]))

    def test_auto_rollback_refused_on_protocol_mismatch_and_recovery_promote_requires_healthy(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "install"
            local = Path(td) / "local"
            updates = local / "DirectTrans" / "updates"
            updates.mkdir(parents=True)

            _create_generation(root, "2.9.0-prev", version="2.9.0", app_bytes=b"v2-prev", app_protocol=1)
            cur_cross = {
                "schema": 1,
                "generation": "4.0.0-bad",
                "previous_generation": "2.9.0-prev",
                "version": "4.0.0",
                "app_sha256": "0" * 64,
                "launcher_sha256": "0" * 64,
                "app_protocol": 2,
                "launcher_protocol": 1,
                "config_schema": 1,
            }
            logger = launcher._setup_logger(str(local / "DirectTrans"))
            restored, _ = launcher._restore_previous_generation(root.as_posix(), cur_cross, logger)
            self.assertFalse(restored)

            # Recovery promote check: gen1 NOT healthy-confirmed -> previous_generation stays old_prev
            m_old = _create_generation(root, "3.0.0-old", version="3.0.0", app_bytes=b"old")
            m_cur = _create_generation(root, "3.0.1-unhealthy", version="3.0.1", app_bytes=b"cur")
            m_new = _create_generation(root, "3.0.2-new", version="3.0.2", app_bytes=b"new")
            _write_current(root, m_cur, previous_generation="3.0.0-old")
            cur_obj = json.loads((root / "current.json").read_text(encoding="utf-8"))
            self.assertEqual(
                launcher._promote_previous_if_healthy(str(root), str(updates), cur_obj, m_new["generation"]),
                "3.0.0-old",
            )
            # Now add healthy.json for 3.0.1-unhealthy -> promotes to 3.0.1-unhealthy
            h_dir = updates / "launches" / "h1"
            h_dir.mkdir(parents=True)
            (h_dir / "healthy.json").write_text(
                json.dumps({"schema": 1, "generation": "3.0.1-unhealthy", "app_sha256": m_cur["app_sha256"]}),
                encoding="utf-8",
            )
            self.assertEqual(
                launcher._promote_previous_if_healthy(str(root), str(updates), cur_obj, m_new["generation"]),
                "3.0.1-unhealthy",
            )
            for h in list(logger.handlers):
                h.close()

    def test_migrate_config_flag_runs_hook_idempotently(self):
        with tempfile.TemporaryDirectory() as td:
            local = Path(td) / "Local"
            roaming = Path(td) / "Roaming" / "DirectTrans"
            roaming.mkdir(parents=True)
            (roaming / "config.json").write_text(
                json.dumps({"translation_provider": "groq", "auto_start": True, "hotkeys": []}),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {"LOCALAPPDATA": str(local), "APPDATA": str(Path(td) / "Roaming")},
                clear=True,
            ):
                rc1 = launcher.run_launcher(["--migrate-config"])
                rc2 = launcher.run_launcher(["--migrate-config"])

            self.assertEqual(rc1, 0)
            self.assertEqual(rc2, 0)
            migrated = json.loads((local / "DirectTrans" / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(migrated["config_version"], 1)
            self.assertTrue(migrated["auto_start"])
            self.assertEqual(migrated["translation_provider"], "groq")


if __name__ == "__main__":
    unittest.main()
