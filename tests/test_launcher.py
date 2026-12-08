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
            with patch("launcher.get_final_path", side_effect=[r"C:\install\generations\3.0.0-escape", r"C:\evil\DirectTrans.exe", r"C:\install\generations\3.0.0-escape\dtlauncher.exe"]):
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
            self.assertFalse((updates / "active.json").exists())
            self.assertEqual(len(list(updates.glob("active.json.corrupt-*.bak"))), 1)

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
