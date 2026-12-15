"""Regression tests for BE audit fixes (item #81)."""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
from requests import Response

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from config import (
    CONFIG_VERSION_V3,
    Config,
    _copy_migrate_source_to_local,
    _retire_roaming_secrets_if_needed,
    local_config_path,
)
from constants import (
    COHERE_TRANSLATE_MODEL,
    PROVIDER_COHERE,
    PROVIDER_GEMINI,
    PROVIDER_GROQ,
)
from translator import BaseHTTPTranslator, GroqTranslator, TranslationError
from update_service import UpdateService


class TestHttpRetryIdempotentOnly(unittest.TestCase):
    def test_adapter_status_retry_limited_to_get_head(self):
        adapter = BaseHTTPTranslator._build_http_adapter()
        retry = adapter.max_retries
        self.assertEqual(retry.allowed_methods, frozenset(["GET", "HEAD"]))
        self.assertEqual(retry.status_forcelist, (502, 503, 504))

    def test_post_503_is_not_retried(self):
        translator = GroqTranslator()
        calls = {"n": 0}

        def fake_send(_self, request, **_kwargs):
            calls["n"] += 1
            resp = Response()
            resp.status_code = 503
            resp._content = b"service unavailable"
            resp.url = request.url
            resp.request = request
            return resp

        with patch.object(requests.adapters.HTTPAdapter, "send", fake_send):
            with self.assertRaises(TranslationError):
                translator._make_request_with_retry(
                    "https://api.example.com/v1/chat/completions",
                    {"Content-Type": "application/json"},
                    json_payload={"model": "x"},
                    method="post",
                )
        self.assertEqual(calls["n"], 1)

    def test_get_503_eligible_for_status_retry_not_post(self):
        retry = BaseHTTPTranslator._build_http_adapter().max_retries
        self.assertTrue(retry._is_method_retryable("GET"))
        self.assertFalse(retry._is_method_retryable("POST"))
        self.assertIn(503, retry.status_forcelist)


class TestRoamingKeyMergeBeforeRetire(unittest.TestCase):
    def test_merges_when_local_empty_does_not_overwrite_local(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            local_dir = root / "Local" / "DirectTrans"
            roaming_dir = root / "Roaming" / "DirectTrans"
            local_dir.mkdir(parents=True)
            roaming_dir.mkdir(parents=True)
            local_cfg = local_dir / "config.json"
            roaming_cfg = roaming_dir / "config.json"
            local_gemini = "dpapi:localgemini"
            roaming_groq = "dpapi:roaminggroq"
            local_cfg.write_text(
                json.dumps(
                    {
                        "config_version": CONFIG_VERSION_V3,
                        "api_keys": {PROVIDER_GEMINI: local_gemini, PROVIDER_GROQ: ""},
                        "hotkeys": [],
                    }
                ),
                encoding="utf-8",
            )
            roaming_cfg.write_text(
                json.dumps(
                    {
                        "config_version": 0,
                        "api_keys": {
                            PROVIDER_GEMINI: "dpapi:roamingshouldnotwin",
                            PROVIDER_GROQ: roaming_groq,
                        },
                        "hotkeys": [],
                    }
                ),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {"LOCALAPPDATA": str(root / "Local"), "APPDATA": str(root / "Roaming")},
                clear=True,
            ):
                _retire_roaming_secrets_if_needed()
                local_after = json.loads(local_cfg.read_text(encoding="utf-8"))
                roaming_after = json.loads(roaming_cfg.read_text(encoding="utf-8"))

            self.assertEqual(local_after["api_keys"][PROVIDER_GEMINI], local_gemini)
            self.assertEqual(local_after["api_keys"][PROVIDER_GROQ], roaming_groq)
            self.assertEqual(roaming_after["api_keys"][PROVIDER_GROQ], "")
            self.assertTrue(roaming_after.get("_roaming_secrets_retired"))


class TestReadonlyMigrateSource(unittest.TestCase):
    def test_readonly_source_migrates_and_allows_schema_write(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            local_dir = root / "Local" / "DirectTrans"
            roaming_dir = root / "Roaming" / "DirectTrans"
            roaming_dir.mkdir(parents=True)
            roaming_cfg = roaming_dir / "config.json"
            roaming_cfg.write_text(
                json.dumps({"translation_provider": "gemini", "hotkeys": [], "api_keys": {}}),
                encoding="utf-8",
            )
            os.chmod(roaming_cfg, stat.S_IREAD)

            with patch.dict(
                os.environ,
                {"LOCALAPPDATA": str(root / "Local"), "APPDATA": str(root / "Roaming")},
                clear=True,
            ):
                _copy_migrate_source_to_local(str(roaming_cfg), source_kind="roaming")
                local_cfg = Path(local_config_path())
                self.assertTrue(local_cfg.is_file())
                data = json.loads(local_cfg.read_text(encoding="utf-8"))
                self.assertEqual(data.get("config_version"), CONFIG_VERSION_V3)
                mode = local_cfg.stat().st_mode
                self.assertTrue(mode & stat.S_IWRITE)


class TestSavedModelsNotResetOnLaunch(unittest.TestCase):
    def test_frozen_manual_launch_keeps_custom_models(self):
        custom = COHERE_TRANSLATE_MODEL
        with patch("config.Config._resolve_config_path") as resolve:
            td = Path(tempfile.mkdtemp(prefix="dt_model_keep_"))
            try:
                cfg_path = td / "config.json"
                cfg_path.write_text(
                    json.dumps(
                        {
                            "config_version": CONFIG_VERSION_V3,
                            "models": {PROVIDER_COHERE: custom},
                            "api_keys": {},
                            "hotkeys": [],
                        }
                    ),
                    encoding="utf-8",
                )
                resolve.return_value = str(cfg_path)
                with patch("config._retire_roaming_secrets_if_needed"):
                    with patch("config.sys.frozen", True, create=True):
                        with patch(
                            "config.is_windows_autostart_launch", return_value=False
                        ):
                            cfg = Config()
                self.assertEqual(cfg.get_provider_model(PROVIDER_COHERE), custom)
            finally:
                import shutil

                shutil.rmtree(td, ignore_errors=True)


class TestDuplicateDownloadGuard(unittest.TestCase):
    def test_second_start_same_version_while_downloading_returns_false(self):
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "data"
            data_dir.mkdir()
            cfg = type("C", (), {"is_version_skipped": lambda _s, _t: False})()
            svc = UpdateService(cfg, data_dir=str(data_dir), current_version="3.1.7")
            started = threading.Event()
            release = threading.Event()
            calls = {"n": 0}

            def slow_worker(_spec):
                calls["n"] += 1
                started.set()
                release.wait(timeout=5)
                return True

            spec = {
                "version": "3.1.8",
                "tag": "v3.1.8",
                "setup_url": "https://github.com/x/setup.exe",
                "manifest_bytes": b"{}",
                "checksums_text": "",
                "manifest": {"files": {"setup": {"name": "x", "sha256": "a" * 64, "size": 1}}},
            }
            with patch.object(svc, "_download_worker", side_effect=slow_worker):
                self.assertTrue(svc.start_download(spec, blocking=False))
                self.assertTrue(started.wait(timeout=2))
                with svc._lock:
                    svc._status.state = "downloading"
                    svc._status.latest_version = "3.1.8"
                self.assertFalse(svc.start_download(spec, blocking=False))
                release.set()
                time.sleep(0.05)
            self.assertEqual(calls["n"], 1)


if __name__ == "__main__":
    unittest.main()