"""Unit & integration tests for DirectTrans v3 app-update (Wave 4 T5)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from config import Config
import launch_health
import launcher
import update_coordinator
from update_service import (
    MAX_SETUP_BYTES,
    RETRY_BACKOFFS,
    UpdateService,
    parse_sha256sums,
    verify_manifest_and_checksums_data,
)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().lower()


def _make_release_bundle(
    version: str = "3.1.0",
    *,
    app_protocol: int = 1,
    launcher_protocol: int = 1,
    config_schema: int = 1,
    setup_bytes: bytes = b"setup-installer-payload-v3.1.0",
    app_bytes: bytes = b"app-binary-v3.1.0",
    launcher_bytes: bytes = b"launcher-binary-v3.1.0",
    setup_size_override: int | None = None,
) -> dict:
    setup_name = f"DirectTrans-Setup_v{version}.exe"
    app_name = f"DirectTrans_v{version}.exe"
    launcher_name = f"dtlauncher_v{version}.exe"
    manifest = {
        "schema": 1,
        "version": version,
        "app_protocol": app_protocol,
        "launcher_protocol": launcher_protocol,
        "config_schema": config_schema,
        "files": {
            "setup": {
                "name": setup_name,
                "sha256": _sha256(setup_bytes),
                "size": setup_size_override if setup_size_override is not None else len(setup_bytes),
            },
            "app": {
                "name": app_name,
                "sha256": _sha256(app_bytes),
                "size": len(app_bytes),
            },
            "launcher": {
                "name": launcher_name,
                "sha256": _sha256(launcher_bytes),
                "size": len(launcher_bytes),
            },
        },
    }
    manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    sums_lines = [
        f"{_sha256(setup_bytes)}  {setup_name}",
        f"{_sha256(app_bytes)}  {app_name}",
        f"{_sha256(launcher_bytes)}  {launcher_name}",
        f"{_sha256(manifest_bytes)}  release-manifest.json",
    ]
    sums_text = "\n".join(sums_lines) + "\n"
    return {
        "version": version,
        "setup_name": setup_name,
        "setup_bytes": setup_bytes,
        "app_bytes": app_bytes,
        "launcher_bytes": launcher_bytes,
        "manifest": manifest,
        "manifest_bytes": manifest_bytes,
        "checksums_text": sums_text,
    }


def _create_installed_generation(
    install_root: Path,
    gen_name: str,
    *,
    version: str = "3.0.0",
    app_bytes: bytes = b"app-v3.0.0",
    launcher_bytes: bytes = b"launcher-v3.0.0",
    app_protocol: int = 1,
    launcher_protocol: int = 1,
    config_schema: int = 1,
    previous_generation: str = "",
    write_current: bool = True,
) -> dict:
    gen_dir = install_root / "generations" / gen_name
    gen_dir.mkdir(parents=True, exist_ok=True)
    (gen_dir / "DirectTrans.exe").write_bytes(app_bytes)
    (gen_dir / "dtlauncher.exe").write_bytes(launcher_bytes)
    manifest = {
        "schema": 1,
        "generation": gen_name,
        "version": version,
        "app_protocol": app_protocol,
        "launcher_protocol": launcher_protocol,
        "config_schema": config_schema,
        "app_sha256": _sha256(app_bytes),
        "launcher_sha256": _sha256(launcher_bytes),
    }
    (gen_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if write_current:
        (install_root / "dtlauncher.exe").write_bytes(launcher_bytes)
        (install_root / "current.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "generation": gen_name,
                    "previous_generation": previous_generation,
                    "version": version,
                    "nonce": "init",
                    "app_sha256": manifest["app_sha256"],
                    "launcher_sha256": manifest["launcher_sha256"],
                    "app_protocol": app_protocol,
                    "launcher_protocol": launcher_protocol,
                    "config_schema": config_schema,
                }
            ),
            encoding="utf-8",
        )
    return manifest


class _FakeResp:
    def __init__(self, status_code: int, *, json_data=None, content: bytes = b"", headers: dict | None = None):
        self.status_code = status_code
        self._json = json_data
        self.content = content
        self.headers = headers or {}

    def json(self):
        return self._json

    def iter_content(self, chunk_size: int = 65536):
        for idx in range(0, len(self.content), chunk_size):
            yield self.content[idx : idx + chunk_size]

    def close(self):
        pass


class _FakeSession:
    def __init__(self, router):
        self._router = router
        self.calls: list[tuple[str, dict]] = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def get(self, url, headers=None, timeout=None, stream=False, allow_redirects=False):
        self.calls.append((url, dict(headers or {})))
        return self._router(url, headers or {})


class TestUpdateCheckAndAllowlist(unittest.TestCase):
    def _make_service(self, tmpdir: Path, router, *, current_version="2.0.19", install_root=None):
        cfg_path = tmpdir / "Local" / "DirectTrans" / "config.json"
        with patch("config.Config._resolve_config_path", return_value=str(cfg_path)):
            cfg = Config()
        sleeps = []
        svc = UpdateService(
            cfg,
            data_dir=str(tmpdir / "Local" / "DirectTrans"),
            install_root=str(install_root) if install_root else None,
            current_version=current_version,
            session_factory=lambda: _FakeSession(router),
            sleep_fn=lambda s: sleeps.append(s),
        )
        return svc, cfg, sleeps

    def test_ignores_draft_and_prerelease(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for payload in (
                {"tag_name": "v9.0.0", "draft": True, "prerelease": False, "assets": []},
                {"tag_name": "v9.0.0", "draft": False, "prerelease": True, "assets": []},
                {"tag_name": "v9.0.0-rc.1", "draft": False, "prerelease": False, "assets": []},
            ):
                svc, _, _ = self._make_service(
                    root, lambda url, h, p=payload: _FakeResp(200, json_data=p)
                )
                res = svc.check(force=True)
                self.assertEqual(res["status"], "up_to_date")
                self.assertEqual(svc.get_status().state, "idle")

    def test_allowlist_redirect_success_and_blocks_disallowed_host(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bundle = _make_release_bundle("3.1.0")
            api_payload = {
                "tag_name": "v3.1.0",
                "draft": False,
                "prerelease": False,
                "assets": [
                    {"name": bundle["setup_name"], "browser_download_url": f"https://github.com/lamvu211/Direct-Trans/releases/download/v3.1.0/{bundle['setup_name']}"},
                    {"name": "release-manifest.json", "browser_download_url": "https://github.com/lamvu211/Direct-Trans/releases/download/v3.1.0/release-manifest.json"},
                    {"name": "SHA256SUMS.txt", "browser_download_url": "https://github.com/lamvu211/Direct-Trans/releases/download/v3.1.0/SHA256SUMS.txt"},
                ],
            }

            def good_router(url, headers):
                if url.startswith("https://api.github.com/"):
                    return _FakeResp(200, json_data=api_payload)
                if url.startswith("https://github.com/") and "release-manifest.json" in url:
                    return _FakeResp(302, headers={"Location": "https://release-assets.githubusercontent.com/m/release-manifest.json"})
                if url.startswith("https://github.com/") and "SHA256SUMS.txt" in url:
                    return _FakeResp(302, headers={"Location": "https://release-assets.githubusercontent.com/m/SHA256SUMS.txt"})
                if url.startswith("https://github.com/") and bundle["setup_name"] in url:
                    return _FakeResp(302, headers={"Location": "https://release-assets.githubusercontent.com/m/setup.exe"})
                if url == "https://release-assets.githubusercontent.com/m/release-manifest.json":
                    return _FakeResp(200, content=bundle["manifest_bytes"])
                if url == "https://release-assets.githubusercontent.com/m/SHA256SUMS.txt":
                    return _FakeResp(200, content=bundle["checksums_text"].encode("utf-8"))
                if url == "https://release-assets.githubusercontent.com/m/setup.exe":
                    return _FakeResp(200, content=bundle["setup_bytes"])
                raise AssertionError(f"Unexpected URL: {url}")

            svc, _, _ = self._make_service(root, good_router)
            events = []
            svc.subscribe(lambda ev, data: events.append(ev))
            res = svc.check(force=True)
            self.assertEqual(res["status"], "ready")
            st = svc.get_status()
            self.assertEqual(st.state, "ready")
            self.assertEqual(st.ready_version, "3.1.0")
            self.assertTrue(st.apply_pending)
            self.assertEqual(st.final_host, "release-assets.githubusercontent.com")
            self.assertIn("update_available", events)
            self.assertIn("update_ready", events)

            # Disallowed redirect host must fail closed without contacting evil host
            visited = []

            def bad_redirect_router(url, headers):
                visited.append(url)
                if url.startswith("https://api.github.com/"):
                    return _FakeResp(200, json_data=api_payload)
                return _FakeResp(302, headers={"Location": "https://evil.example.com/payload.exe"})

            svc2, _, _ = self._make_service(root / "bad", bad_redirect_router)
            res2 = svc2.check(force=True)
            self.assertEqual(res2["status"], "error")
            self.assertEqual(res2["value"], "host_not_allowed")
            self.assertFalse(any("evil.example.com" in u for u in visited))

    def test_protocol_gate_blocks_before_download_and_sha_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            install_root = root / "Programs" / "DirectTrans"
            _create_installed_generation(install_root, "3.0.0-abc12345")

            # Incompatible protocol=2 -> unsupported, setup URL never fetched
            bad_proto_bundle = _make_release_bundle("4.0.0", app_protocol=2)
            setup_fetched = []

            def proto_router(url, headers):
                if "release-manifest.json" in url:
                    return _FakeResp(200, content=bad_proto_bundle["manifest_bytes"])
                if "SHA256SUMS.txt" in url:
                    return _FakeResp(200, content=bad_proto_bundle["checksums_text"].encode("utf-8"))
                if bad_proto_bundle["setup_name"] in url:
                    setup_fetched.append(url)
                    return _FakeResp(200, content=bad_proto_bundle["setup_bytes"])
                raise AssertionError(url)

            svc, _, _ = self._make_service(root, proto_router, current_version="3.0.0", install_root=install_root)
            res = svc.process_release_payload(
                {
                    "tag_name": "v4.0.0",
                    "assets": [
                        {"name": bad_proto_bundle["setup_name"], "browser_download_url": f"https://github.com/x/{bad_proto_bundle['setup_name']}"},
                        {"name": "release-manifest.json", "browser_download_url": "https://github.com/x/release-manifest.json"},
                        {"name": "SHA256SUMS.txt", "browser_download_url": "https://github.com/x/SHA256SUMS.txt"},
                    ],
                }
            )
            self.assertEqual(res, {"status": "error", "value": "unsupported"})
            self.assertEqual(setup_fetched, [])

            # Tampered checksums -> hash_mismatch
            ok_gate, reason, _ = verify_manifest_and_checksums_data(
                bad_proto_bundle["manifest_bytes"].replace(b'"app_protocol": 2', b'"app_protocol": 1'),
                bad_proto_bundle["checksums_text"],
                target_version="4.0.0",
            )
            self.assertFalse(ok_gate)
            self.assertEqual(reason, "hash_mismatch")

            # Over 300 MB size cap rejected
            huge_bundle = _make_release_bundle("3.2.0", setup_size_override=MAX_SETUP_BYTES)
            ok_huge, reason_huge, _ = verify_manifest_and_checksums_data(
                huge_bundle["manifest_bytes"],
                huge_bundle["checksums_text"],
                target_version="3.2.0",
            )
            self.assertFalse(ok_huge)
            self.assertEqual(reason_huge, "size_mismatch")


class TestDownloadResumeRetryAndReverify(unittest.TestCase):
    def test_range_resume_retry_backoff_and_reverify_before_execute(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            install_root = root / "Programs" / "DirectTrans"
            _create_installed_generation(install_root, "3.0.0-gen01", version="3.0.0")
            data_dir = root / "Local" / "DirectTrans"
            cfg_path = data_dir / "config.json"
            with patch("config.Config._resolve_config_path", return_value=str(cfg_path)):
                cfg = Config()

            setup_payload = b"ABCD" * 512
            bundle = _make_release_bundle("3.1.0", setup_bytes=setup_payload)

            # Seed partial .part with first 512 bytes
            staging_dir = data_dir / "updates" / "staging" / "3.1.0"
            staging_dir.mkdir(parents=True)
            part_path = staging_dir / f"{bundle['setup_name']}.part"
            part_path.write_bytes(setup_payload[:512])

            call_idx = {"n": 0}
            seen_ranges = []

            def resume_router(url, headers):
                call_idx["n"] += 1
                seen_ranges.append(headers.get("Range"))
                if call_idx["n"] == 1:
                    # Simulate transient 503 on first attempt -> triggers 5.0s retry backoff
                    return _FakeResp(503)
                # Second attempt resumes from byte 512 with 206 Partial Content
                return _FakeResp(
                    206,
                    content=setup_payload[512:],
                    headers={"Content-Range": f"bytes 512-{len(setup_payload)-1}/{len(setup_payload)}"},
                )

            sleeps = []
            svc = UpdateService(
                cfg,
                data_dir=str(data_dir),
                install_root=str(install_root),
                current_version="3.0.0",
                session_factory=lambda: _FakeSession(resume_router),
                sleep_fn=lambda s: sleeps.append(s),
            )
            ok = svc.start_download(
                {
                    "version": "3.1.0",
                    "tag": "v3.1.0",
                    "setup_url": f"https://github.com/x/{bundle['setup_name']}",
                    "manifest_bytes": bundle["manifest_bytes"],
                    "checksums_text": bundle["checksums_text"],
                    "manifest": bundle["manifest"],
                },
                blocking=True,
            )
            self.assertTrue(ok)
            self.assertEqual(seen_ranges, ["bytes=512-", "bytes=512-"])
            self.assertEqual(sleeps, [RETRY_BACKOFFS[0]])
            self.assertTrue(svc.get_status().apply_pending)

            # Re-verify before execute passes when clean
            ok_v, reason_v, verified = svc.verify_staged_for_execute()
            self.assertTrue(ok_v, reason_v)
            self.assertEqual(verified["version"], "3.1.0")

            # Tamper staged setup -> re-verify before execute fails closed!
            staged_exe = staging_dir / bundle["setup_name"]
            staged_exe.write_bytes(b"X" * len(setup_payload))
            ok_tamper, reason_tamper, _ = svc.verify_staged_for_execute()
            self.assertFalse(ok_tamper)
            self.assertEqual(reason_tamper, "hash_mismatch")

    def test_restart_vs_next_launch_autostart_vs_quit_no_apply(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            install_root = root / "Programs" / "DirectTrans"
            _create_installed_generation(install_root, "3.0.0-gen01", version="3.0.0")
            data_dir = root / "Local" / "DirectTrans"
            cfg_path = data_dir / "config.json"
            with patch("config.Config._resolve_config_path", return_value=str(cfg_path)):
                cfg = Config()

            bundle = _make_release_bundle("3.1.0")
            staging = data_dir / "updates" / "staging" / "3.1.0"
            staging.mkdir(parents=True)
            (staging / bundle["setup_name"]).write_bytes(bundle["setup_bytes"])
            (staging / "release-manifest.json").write_bytes(bundle["manifest_bytes"])
            (staging / "SHA256SUMS.txt").write_text(bundle["checksums_text"], encoding="utf-8")
            launch_health.update_state_bulletin(
                str(data_dir / "updates"),
                {"state": "ready", "ready_version": "3.1.0", "apply_on_next_start": True},
            )

            svc = UpdateService(cfg, data_dir=str(data_dir), install_root=str(install_root), current_version="3.0.0")

            # 1) Quit must NEVER apply or relaunch, and must keep apply_on_next_start=True
            import main as app_main

            fake_app = app_main.DirectTransApp.__new__(app_main.DirectTransApp)
            fake_app.config = cfg
            fake_app.hotkey_manager = None
            fake_app.tray = None
            fake_app.translator = None
            fake_app.qt_app = None
            fake_app._startup_splash = None
            fake_app._win32_startup_splash = None
            fake_app._launch_nonce = "q-nonce-1"
            fake_app._launch_generation = "3.0.0-gen01"
            fake_app._launch_started_monotonic = time.monotonic() - 2.0

            with patch.dict(os.environ, {"LOCALAPPDATA": str(root / "Local")}, clear=False), patch.object(
                app_main.os, "_exit", side_effect=SystemExit(0)
            ), patch(
                "update_coordinator.spawn_coordinator_for_apply"
            ) as mock_coord:
                with self.assertRaises(SystemExit):
                    fake_app._quit(exit_reason="user_quit")
            mock_coord.assert_not_called()
            exit_obj = json.loads((data_dir / "updates" / "launches" / "q-nonce-1" / "exit.json").read_text(encoding="utf-8"))
            self.assertEqual(exit_obj["reason"], "user_quit")
            self.assertTrue(svc.get_status().apply_pending)

            # 2) Next-launch (including --windows-autostart) spawns coordinator with autostart=True
            spawns = []
            ok_next = svc.apply_pending_at_startup(
                autostart=True,
                spawn_fn=lambda **kw: (spawns.append(kw) or True, ""),
            )
            self.assertTrue(ok_next)
            self.assertEqual(len(spawns), 1)
            self.assertTrue(spawns[0]["autostart"])
            self.assertEqual(spawns[0]["target_version"], "3.1.0")

            # 3) If target <= current on next launch, clears pending and does NOT apply
            svc_same = UpdateService(cfg, data_dir=str(data_dir), install_root=str(install_root), current_version="3.1.0")
            spawns_same = []
            self.assertFalse(
                svc_same.apply_pending_at_startup(
                    autostart=False,
                    spawn_fn=lambda **kw: (spawns_same.append(kw) or True, ""),
                )
            )
            self.assertEqual(spawns_same, [])
            self.assertFalse(svc_same.get_status().apply_pending)


class TestCoordinatorEpochFenceAndRecovery(unittest.TestCase):
    def test_coordinator_b2_b9_success_and_cleanup_keeps_previous(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            install_root = root / "Programs" / "DirectTrans"
            data_dir = root / "Local" / "DirectTrans"
            updates_dir = data_dir / "updates"

            _create_installed_generation(install_root, "2.9.0-ancient", version="2.9.0", write_current=False)
            _create_installed_generation(
                install_root,
                "3.0.0-cur",
                version="3.0.0",
                previous_generation="2.9.0-ancient",
                write_current=True,
            )
            # Mark 3.0.0-cur healthy
            cur_obj = json.loads((install_root / "current.json").read_text(encoding="utf-8"))
            launch_health.record_launch_healthy(
                str(data_dir), "h-cur", generation="3.0.0-cur", version="3.0.0", app_sha256=cur_obj["app_sha256"], uptime_s=12.0
            )

            bundle = _make_release_bundle("3.1.0")
            staging = updates_dir / "staging" / "3.1.0"
            staging.mkdir(parents=True)
            setup_path = staging / bundle["setup_name"]
            man_path = staging / "release-manifest.json"
            sum_path = staging / "SHA256SUMS.txt"
            setup_path.write_bytes(bundle["setup_bytes"])
            man_path.write_bytes(bundle["manifest_bytes"])
            sum_path.write_text(bundle["checksums_text"], encoding="utf-8")

            temp_dir = update_coordinator.create_exclusive_coordinator_temp_dir("test")
            a_name = f"Local\\DTCoordA_{os.getpid()}_{time.monotonic_ns()}"
            m_name = f"Local\\DTCoordM_{os.getpid()}_{time.monotonic_ns()}"

            class _FakeInstallerProc:
                def __init__(self, cmd):
                    self.cmd = cmd

                def wait(self, timeout=None):
                    kv = {}
                    for item in self.cmd[1:]:
                        if item.startswith("/") and "=" in item:
                            k, v = item[1:].split("=", 1)
                            kv[k] = v
                    # Verify coordinator holds A and released M before spawning installer
                    ha, _ = launch_health.acquire_named_mutex(a_name, 50)
                    hm, _ = launch_health.acquire_named_mutex(m_name, 50)
                    assert hm is not None, "M must be released before installer runs"
                    launch_health.release_and_close_mutex(hm)
                    if ha is not None:
                        launch_health.release_and_close_mutex(ha)

                    tgen = kv["TARGETGEN"]
                    _create_installed_generation(
                        install_root,
                        tgen,
                        version="3.1.0",
                        app_bytes=bundle["app_bytes"],
                        launcher_bytes=bundle["launcher_bytes"],
                        previous_generation="3.0.0-cur",
                        write_current=True,
                    )
                    res_obj = {
                        "schema": 1,
                        "nonce": kv["ATTEMPTNONCE"],
                        "epoch": int(kv["ATTEMPTEPOCH"]),
                        "target_version": "3.1.0",
                        "phase": "done",
                        "installer": {"pid": 98765, "start": "1:2"},
                        "before": {"app_sha256": cur_obj["app_sha256"], "launcher_sha256": cur_obj["launcher_sha256"]},
                        "after": {"app_sha256": _sha256(bundle["app_bytes"]), "launcher_sha256": _sha256(bundle["launcher_bytes"])},
                        "generation": tgen,
                        "current_json_written": True,
                        "error": "",
                        "at": launch_health.utc_now_iso(),
                    }
                    launch_health.write_json_atomic(kv["RESULTPATH"], res_obj)
                    return 0

            relaunched = []
            single_name = f"DTTestSingle_{os.getpid()}_{time.monotonic_ns()}"
            with patch.dict(
                os.environ,
                {"DT_APPLY_MUTEX": a_name, "DT_MUTATION_MUTEX": m_name, "DT_SINGLE_INSTANCE_MUTEX": single_name},
                clear=False,
            ):
                rc = update_coordinator.run_coordinator(
                    staged_manifest_path=str(man_path),
                    staged_setup_path=str(setup_path),
                    install_root=str(install_root),
                    data_dir=str(data_dir),
                    target_version="3.1.0",
                    temp_dir=temp_dir,
                    autostart=True,
                    installer_spawner=lambda cmd: _FakeInstallerProc(cmd),
                    relaunch_spawner=lambda exe, args, wd, env: (relaunched.append((exe, args)) or True, 321, 0),
                )

            self.assertEqual(rc, update_coordinator.EXIT_OK)
            self.assertFalse(os.path.exists(temp_dir))
            self.assertEqual(len(relaunched), 1)
            self.assertEqual(relaunched[0][1], ["--windows-autostart"])
            # 2.9.0-ancient cleaned up, 3.0.0-cur (previous) and new gen preserved
            self.assertFalse((install_root / "generations" / "2.9.0-ancient").exists())
            self.assertTrue((install_root / "generations" / "3.0.0-cur").exists())
            active = json.loads((updates_dir / "active.json").read_text(encoding="utf-8"))
            self.assertEqual(active["status"], "terminal")
            self.assertEqual(active["terminal"]["decision"], "success")
            # A & M must be released after coordinator finishes
            ha_end, _ = launch_health.acquire_named_mutex(a_name, 50)
            hm_end, _ = launch_health.acquire_named_mutex(m_name, 50)
            self.assertIsNotNone(ha_end)
            self.assertIsNotNone(hm_end)
            launch_health.release_and_close_mutex(hm_end)
            launch_health.release_and_close_mutex(ha_end)

    def test_coordinator_spawn_failed_and_stuck_timeout_never_kills(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            install_root = root / "Programs" / "DirectTrans"
            data_dir = root / "Local" / "DirectTrans"
            _create_installed_generation(install_root, "3.0.0-cur", version="3.0.0")
            bundle = _make_release_bundle("3.1.0")
            staging = data_dir / "updates" / "staging" / "3.1.0"
            staging.mkdir(parents=True)
            setup_path = staging / bundle["setup_name"]
            man_path = staging / "release-manifest.json"
            sum_path = staging / "SHA256SUMS.txt"
            setup_path.write_bytes(bundle["setup_bytes"])
            man_path.write_bytes(bundle["manifest_bytes"])
            sum_path.write_text(bundle["checksums_text"], encoding="utf-8")

            a_name = f"Local\\DTCoordFailA_{os.getpid()}_{time.monotonic_ns()}"
            m_name = f"Local\\DTCoordFailM_{os.getpid()}_{time.monotonic_ns()}"
            single_name = f"DTTestSingleFail_{os.getpid()}_{time.monotonic_ns()}"
            with patch.dict(
                os.environ,
                {"DT_APPLY_MUTEX": a_name, "DT_MUTATION_MUTEX": m_name, "DT_SINGLE_INSTANCE_MUTEX": single_name},
                clear=False,
            ):
                # 1) CreateProcess failure records intent.phase=spawn_failed
                rc1 = update_coordinator.run_coordinator(
                    staged_manifest_path=str(man_path),
                    staged_setup_path=str(setup_path),
                    install_root=str(install_root),
                    data_dir=str(data_dir),
                    target_version="3.1.0",
                    installer_spawner=lambda cmd: (_ for _ in ()).throw(OSError("CreateProcess failed")),
                    relaunch_spawner=lambda *a: (True, 1, 0),
                )
                self.assertEqual(rc1, update_coordinator.EXIT_INSTALLER_FAIL)
                active1 = json.loads((data_dir / "updates" / "active.json").read_text(encoding="utf-8"))
                self.assertEqual(active1["terminal"]["reason"], "spawn_failed")
                intent1 = json.loads(Path(active1["intent_path"]).read_text(encoding="utf-8"))
                self.assertEqual(intent1["phase"], "spawn_failed")

                # 2) Stuck installer timeout exits 13 and NEVER calls kill()
                stuck_proc = MagicMock()
                stuck_proc.wait.side_effect = subprocess.TimeoutExpired(cmd="setup", timeout=1)
                rc2 = update_coordinator.run_coordinator(
                    staged_manifest_path=str(man_path),
                    staged_setup_path=str(setup_path),
                    install_root=str(install_root),
                    data_dir=str(data_dir),
                    target_version="3.1.0",
                    installer_timeout_s=0.05,
                    installer_spawner=lambda cmd: stuck_proc,
                    relaunch_spawner=lambda *a: (True, 1, 0),
                )
                self.assertEqual(rc2, update_coordinator.EXIT_TIMEOUT_STUCK)
                stuck_proc.kill.assert_not_called()
                stuck_proc.terminate.assert_not_called()

    def test_recovery_reconciles_started_complete_and_restores_mixed_plus_rollback(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            install_root = root / "Programs" / "DirectTrans"
            data_dir = root / "Local" / "DirectTrans"
            updates = data_dir / "updates"

            m1 = _create_installed_generation(install_root, "3.0.0-g1", version="3.0.0", app_bytes=b"app1")
            launch_health.record_launch_healthy(
                str(data_dir), "h1", generation="3.0.0-g1", version="3.0.0", app_sha256=m1["app_sha256"], uptime_s=11.0
            )
            m2 = _create_installed_generation(
                install_root, "3.1.0-g2", version="3.1.0", app_bytes=b"app2", write_current=False
            )

            # Simulate coordinator crash after installer built 3.1.0-g2 and wrote result phase=started (before current.json)
            nonce = "rec-nonce-1"
            adir = updates / "attempts" / nonce
            adir.mkdir(parents=True)
            (adir / "intent.json").write_text(
                json.dumps({"schema": 1, "nonce": nonce, "epoch": 2, "generation": "3.1.0-g2", "expected": {"app": m2["app_sha256"]}}),
                encoding="utf-8",
            )
            (adir / "result.json").write_text(
                json.dumps({"schema": 1, "nonce": nonce, "epoch": 2, "phase": "started", "generation": "3.1.0-g2"}),
                encoding="utf-8",
            )
            (updates / "active.json").write_text(
                json.dumps({"schema": 1, "epoch": 2, "nonce": nonce, "target_version": "3.1.0", "status": "active"}),
                encoding="utf-8",
            )

            a_name = f"Local\\DTRecA_{os.getpid()}_{time.monotonic_ns()}"
            m_name = f"Local\\DTRecM_{os.getpid()}_{time.monotonic_ns()}"
            spawned = []
            with patch.dict(
                os.environ,
                {
                    "LOCALAPPDATA": str(root / "Local"),
                    "DIRECTTRANS_INSTALL_ROOT": str(install_root),
                    "DT_APPLY_MUTEX": a_name,
                    "DT_MUTATION_MUTEX": m_name,
                    "DT_LAUNCHER_NO_UI": "1",
                },
                clear=False,
            ), patch("launcher.spawn_app_nonblocking", side_effect=lambda exe, *a: (spawned.append(exe) or True, 99, 0)):
                rc = launcher.run_launcher([])

            self.assertEqual(rc, 0)
            self.assertIn("3.1.0-g2", spawned[0])
            cur_after = json.loads((install_root / "current.json").read_text(encoding="utf-8"))
            self.assertEqual(cur_after["generation"], "3.1.0-g2")
            self.assertEqual(cur_after["previous_generation"], "3.0.0-g1")

            # Service manual rollback switches back to 3.0.0-g1 and quarantines 3.1.0
            cfg_path = data_dir / "config.json"
            with patch("config.Config._resolve_config_path", return_value=str(cfg_path)):
                cfg = Config()
            svc = UpdateService(cfg, data_dir=str(data_dir), install_root=str(install_root), current_version="3.1.0")
            with patch.dict(os.environ, {"DT_APPLY_MUTEX": a_name, "DT_MUTATION_MUTEX": m_name}, clear=False):
                self.assertTrue(svc.rollback())
            cur_rb = json.loads((install_root / "current.json").read_text(encoding="utf-8"))
            self.assertEqual(cur_rb["generation"], "3.0.0-g1")
            self.assertTrue(launch_health.is_quarantined(str(updates), version="3.1.0"))

    def test_direct_launch_writes_no_health_and_ready_dialog_actions(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_dir = root / "Local" / "DirectTrans"
            with patch.dict(os.environ, {"DIRECTTRANS_LAUNCH_NONCE": ""}, clear=False):
                self.assertIsNone(launch_health.get_launch_nonce())
                self.assertIsNone(
                    launch_health.record_launch_identity(
                        str(data_dir), "", generation="g", version="3.0.0", app_sha256="0" * 64
                    )
                )
            self.assertFalse((data_dir / "updates" / "launches").exists())

            from PySide6.QtWidgets import QApplication, QDialog, QPushButton
            from ui.qt.updater_dialog import show_update_ready_dialog

            app = QApplication.instance() or QApplication([])
            cfg_path = data_dir / "config.json"
            with patch("config.Config._resolve_config_path", return_value=str(cfg_path)):
                cfg = Config()

            restarted = []

            def _click_restart(dlg):
                dlg.findChildren(QPushButton)[0].click()
                dlg.deleteLater()
                return 1

            with patch.object(QDialog, "exec", _click_restart):
                show_update_ready_dialog(cfg, "3.1.0", on_restart=lambda: restarted.append(True))
            self.assertEqual(restarted, [True])

            restarted2 = []
            later_called = []

            def _click_later(dlg):
                dlg.findChildren(QPushButton)[1].click()
                dlg.deleteLater()
                return 0

            with patch.object(QDialog, "exec", _click_later):
                show_update_ready_dialog(
                    cfg,
                    "3.1.0",
                    on_restart=lambda: restarted2.append(True),
                    on_later=lambda: later_called.append(True),
                )
            self.assertEqual(restarted2, [])
            self.assertEqual(later_called, [True])
            app.processEvents()
            import gc
            gc.collect()

    def test_apply_update_cli_boot_order_subprocess_skips_config_and_mutex(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            install_root = root / "Programs" / "DirectTrans"
            data_dir = root / "Local" / "DirectTrans"
            _create_installed_generation(install_root, "3.0.0-g1", version="3.0.0")
            res = subprocess.run(
                [
                    sys.executable,
                    os.path.abspath(os.path.join(os.path.dirname(__file__), "../src/bootstrap.py")),
                    "--apply-update",
                    "--staged-manifest",
                    str(root / "missing-manifest.json"),
                    "--staged-setup",
                    str(root / "missing-setup.exe"),
                    "--install-root",
                    str(install_root),
                    "--data-dir",
                    str(data_dir),
                    "--target-version",
                    "3.1.0",
                ],
                env={
                    **os.environ,
                    "LOCALAPPDATA": str(root / "Local"),
                    "APPDATA": str(root / "Roaming"),
                    "DT_SINGLE_INSTANCE_MUTEX": f"DTTestBoot_{os.getpid()}_{time.monotonic_ns()}",
                },
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, update_coordinator.EXIT_VERIFY_FAIL)
            # Contract §9: --apply-update must never read/write config.json
            self.assertFalse((data_dir / "config.json").exists())


if __name__ == "__main__":
    unittest.main()
