"""Security blockers B1/B3/B5 — config.py migration, DPAPI, roaming retention."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from config import (
    CONFIG_VERSION_V3,
    Config,
    ConfigEncryptionError,
    delete_user_data_directories,
    run_config_migration_hook,
)
from constants import DEFAULT_PROVIDER, PROVIDER_COHERE, PROVIDER_GEMINI


class TestB1LegacyProviderKeys(unittest.TestCase):
    def test_retired_provider_keys_stripped_on_load(self):
        with unittest.mock.patch("config.Config._resolve_config_path") as resolve:
            with unittest.mock.patch("config._retire_roaming_secrets_if_needed"):
                td = Path(os.environ["TEMP"]) / "dt_sec_b1_v31"
                import shutil

                shutil.rmtree(td, ignore_errors=True)
                td.mkdir(parents=True)
                cfg_path = td / "config.json"
                payload = {
                    "config_version": CONFIG_VERSION_V3,
                    "translation_provider": "openrouter",
                    "api_keys": {
                        "mistral": "dpapi:aa11",
                        "openrouter": "dpapi:bb22",
                        "nvidia": "",
                        PROVIDER_GEMINI: "dpapi:gg",
                    },
                    "models": {"nvidia": "x"},
                    "hotkeys": [],
                }
                cfg_path.write_text(json.dumps(payload), encoding="utf-8")
                resolve.return_value = str(cfg_path)

                cfg = Config()
                self.assertEqual(cfg.get_provider(), DEFAULT_PROVIDER)
                self.assertNotIn("openrouter", cfg.data["api_keys"])
                self.assertNotIn("mistral", cfg.data["api_keys"])
                self.assertNotIn("nvidia", cfg.data["api_keys"])
                self.assertIn(PROVIDER_GEMINI, cfg.data["api_keys"])

    def test_retired_provider_selection_migrates_to_default(self):
        with unittest.mock.patch("config.Config._resolve_config_path") as resolve:
            with unittest.mock.patch("config._retire_roaming_secrets_if_needed"):
                td = Path(os.environ["TEMP"]) / "dt_sec_b1_retired_prov"
                import shutil

                shutil.rmtree(td, ignore_errors=True)
                td.mkdir(parents=True)
                cfg_path = td / "config.json"
                cfg_path.write_text(
                    json.dumps(
                        {
                            "config_version": CONFIG_VERSION_V3,
                            "translation_provider": "nvidia",
                            "api_keys": {PROVIDER_GEMINI: ""},
                            "hotkeys": [],
                        }
                    ),
                    encoding="utf-8",
                )
                resolve.return_value = str(cfg_path)
                cfg = Config()
                self.assertEqual(cfg.get_provider(), PROVIDER_GEMINI)

    def test_cohere_key_persists_save_reload(self):
        with unittest.mock.patch("config.Config._resolve_config_path") as resolve:
            with unittest.mock.patch("config._retire_roaming_secrets_if_needed"):
                with unittest.mock.patch.object(
                    Config, "_encrypt_key", side_effect=lambda plain: f"enc:{plain}"
                ):
                    td = Path(os.environ["TEMP"]) / "dt_sec_b1_cohere"
                    import shutil

                    shutil.rmtree(td, ignore_errors=True)
                    td.mkdir(parents=True)
                    cfg_path = td / "config.json"
                    cfg_path.write_text(
                        json.dumps(
                            {
                                "config_version": CONFIG_VERSION_V3,
                                "translation_provider": PROVIDER_GEMINI,
                                "api_keys": {PROVIDER_COHERE: ""},
                                "hotkeys": [],
                            }
                        ),
                        encoding="utf-8",
                    )
                    resolve.return_value = str(cfg_path)

                    cfg = Config()
                    cfg.set_provider(PROVIDER_COHERE)
                    cfg.set_api_key(PROVIDER_COHERE, "cohere-secret")
                    cfg.save()

                    cfg2 = Config()
                    self.assertEqual(cfg2.get_provider(), PROVIDER_COHERE)
                    self.assertEqual(
                        cfg2.data["api_keys"].get(PROVIDER_COHERE),
                        "enc:cohere-secret",
                    )

    def test_legacy_v2_mistral_migrates_to_gemini(self):
        with unittest.mock.patch("config.Config._resolve_config_path") as resolve:
            with unittest.mock.patch("config._retire_roaming_secrets_if_needed"):
                td = Path(os.environ["TEMP"]) / "dt_sec_b1_v2"
                import shutil

                shutil.rmtree(td, ignore_errors=True)
                td.mkdir(parents=True)
                cfg_path = td / "config.json"
                cfg_path.write_text(
                    json.dumps(
                        {
                            "config_version": 0,
                            "translation_provider": "mistral",
                            "api_keys": {"mistral": "dpapi:legacy-m"},
                            "hotkeys": [],
                        }
                    ),
                    encoding="utf-8",
                )
                resolve.return_value = str(cfg_path)
                cfg = Config()
                self.assertEqual(cfg.get_provider(), PROVIDER_GEMINI)


class TestB3DpapiFailClosed(unittest.TestCase):
    def test_encrypt_fail_closed_when_dpapi_unavailable(self):
        with unittest.mock.patch("config.Config._resolve_config_path") as resolve:
            td = Path(os.environ["TEMP"]) / "dt_sec_b3"
            import shutil

            shutil.rmtree(td, ignore_errors=True)
            td.mkdir(parents=True)
            cfg_path = td / "config.json"
            cfg_path.write_text(
                json.dumps({"config_version": CONFIG_VERSION_V3, "hotkeys": []}),
                encoding="utf-8",
            )
            resolve.return_value = str(cfg_path)

            cfg = Config()
            with patch.dict(sys.modules, {"win32crypt": None}):
                with self.assertRaises(ConfigEncryptionError):
                    cfg.set_api_key("gemini", "must-not-persist")

            on_disk = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertNotEqual(on_disk.get("api_keys", {}).get("gemini"), "must-not-persist")


class TestB4MigrationMeta(unittest.TestCase):
    def test_migration_json_records_backup_path_and_schema(self):
        root = Path(os.environ["TEMP"]) / "dt_sec_b4_meta"
        import shutil

        shutil.rmtree(root, ignore_errors=True)
        local_dir = root / "Local" / "DirectTrans"
        roaming_dir = root / "Roaming" / "DirectTrans"
        local_dir.mkdir(parents=True)
        roaming_dir.mkdir(parents=True)
        roaming_cfg = roaming_dir / "config.json"
        roaming_cfg.write_text(
            json.dumps(
                {
                    "config_version": 0,
                    "translation_provider": "groq",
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
            run_config_migration_hook()

        meta_path = local_dir / "migration.json"
        payload = json.loads(meta_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["from_schema"], 0)
        self.assertEqual(payload["to_schema"], CONFIG_VERSION_V3)
        backup = payload["backup_path"]
        self.assertTrue(os.path.isfile(backup))
        backup_data = json.loads(Path(backup).read_text(encoding="utf-8"))
        self.assertEqual(backup_data.get("config_version", 0), 0)


class TestB5RoamingRetention(unittest.TestCase):
    def test_roaming_secrets_retired_after_local_schema1(self):
        root = Path(os.environ["TEMP"]) / "dt_sec_b5_roam"
        import shutil

        shutil.rmtree(root, ignore_errors=True)
        local_dir = root / "Local" / "DirectTrans"
        roaming_dir = root / "Roaming" / "DirectTrans"
        local_dir.mkdir(parents=True)
        roaming_dir.mkdir(parents=True)
        roaming_cfg = roaming_dir / "config.json"
        roaming_cfg.write_text(
            json.dumps(
                {
                    "translation_provider": "groq",
                    "api_keys": {"groq": "dpapi:roam-secret", "gemini": ""},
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
            run_config_migration_hook()
            Config()

        roaming_data = json.loads(roaming_cfg.read_text(encoding="utf-8"))
        self.assertEqual(roaming_data.get("api_keys", {}).get("groq"), "")
        marker = roaming_dir / "roaming_keys_retired.json"
        self.assertTrue(marker.is_file())

    def test_backup_pruning_keeps_max_five(self):
        from config import MAX_CONFIG_BACKUPS, _backup_file, _prune_config_backups

        with tempfile.TemporaryDirectory() as td:
            base = Path(td) / "config.json"
            base.write_text("{}", encoding="utf-8")
            for i in range(8):
                alt = Path(td) / f"config.json.prune-{i}.bak"
                alt.write_text(str(i), encoding="utf-8")
            _prune_config_backups(td)
            remaining = list(Path(td).glob("config.json.*.bak"))
            self.assertLessEqual(len(remaining), MAX_CONFIG_BACKUPS)

    def test_delete_user_data_removes_local_and_roaming(self):
        root = Path(os.environ["TEMP"]) / "dt_sec_b5_del"
        import shutil

        shutil.rmtree(root, ignore_errors=True)
        local_dir = root / "Local" / "DirectTrans"
        roaming_dir = root / "Roaming" / "DirectTrans"
        local_dir.mkdir(parents=True)
        roaming_dir.mkdir(parents=True)
        (local_dir / "config.json").write_text("{}", encoding="utf-8")
        (roaming_dir / "config.json").write_text("{}", encoding="utf-8")

        with patch.dict(
            os.environ,
            {"LOCALAPPDATA": str(root / "Local"), "APPDATA": str(root / "Roaming")},
            clear=True,
        ):
            result = delete_user_data_directories()
            self.assertTrue(result.get("local"))
            self.assertTrue(result.get("roaming"))
            self.assertFalse(local_dir.exists())
            self.assertFalse(roaming_dir.exists())


class TestB64ToDpapiMigration(unittest.TestCase):
    def test_b64_api_key_migrated_to_dpapi_on_load(self):
        import base64

        secret = "legacy-plain-key"
        b64_stored = "b64:" + base64.b64encode(secret.encode("utf-8")).decode("ascii")
        with unittest.mock.patch("config.Config._resolve_config_path") as resolve:
            with unittest.mock.patch("config._retire_roaming_secrets_if_needed"):
                td = Path(os.environ["TEMP"]) / "dt_sec_b64_migrate"
                import shutil

                shutil.rmtree(td, ignore_errors=True)
                td.mkdir(parents=True)
                cfg_path = td / "config.json"
                cfg_path.write_text(
                    json.dumps(
                        {
                            "config_version": CONFIG_VERSION_V3,
                            "translation_provider": PROVIDER_GEMINI,
                            "api_keys": {PROVIDER_GEMINI: b64_stored},
                            "hotkeys": [],
                        }
                    ),
                    encoding="utf-8",
                )
                resolve.return_value = str(cfg_path)

                fake_cipher = b"cipherv1"

                class _FakeWin32:
                    @staticmethod
                    def CryptProtectData(data, *a, **k):
                        return fake_cipher + data

                    @staticmethod
                    def CryptUnprotectData(data, *a, **k):
                        return (None, data[len(fake_cipher) :])

                with patch.dict(sys.modules, {"win32crypt": _FakeWin32}):
                    cfg = Config()
                    stored = cfg.data["api_keys"].get(PROVIDER_GEMINI, "")
                    self.assertTrue(stored.startswith("dpapi:"))
                    self.assertEqual(cfg.get_api_key(PROVIDER_GEMINI), secret)

    def test_b64_key_kept_when_dpapi_unavailable(self):
        import base64

        secret = "legacy-plain-key"
        b64_stored = "b64:" + base64.b64encode(secret.encode("utf-8")).decode("ascii")
        with unittest.mock.patch("config.Config._resolve_config_path") as resolve:
            with unittest.mock.patch("config._retire_roaming_secrets_if_needed"):
                td = Path(os.environ["TEMP"]) / "dt_sec_b64_keep"
                import shutil

                shutil.rmtree(td, ignore_errors=True)
                td.mkdir(parents=True)
                cfg_path = td / "config.json"
                cfg_path.write_text(
                    json.dumps(
                        {
                            "config_version": CONFIG_VERSION_V3,
                            "api_keys": {PROVIDER_GEMINI: b64_stored},
                            "hotkeys": [],
                        }
                    ),
                    encoding="utf-8",
                )
                resolve.return_value = str(cfg_path)
                with patch.dict(sys.modules, {"win32crypt": None}):
                    cfg = Config()
                self.assertEqual(cfg.data["api_keys"].get(PROVIDER_GEMINI), b64_stored)
                self.assertEqual(cfg.get_api_key(PROVIDER_GEMINI), secret)


class TestCohereModelConfig(unittest.TestCase):
    def test_cohere_model_save_reload(self):
        from constants import COHERE_TRANSLATE_MODEL, PROVIDER_COHERE

        with unittest.mock.patch("config.Config._resolve_config_path") as resolve:
            with unittest.mock.patch("config._retire_roaming_secrets_if_needed"):
                with unittest.mock.patch.object(
                    Config, "_encrypt_key", side_effect=lambda plain: f"enc:{plain}"
                ):
                    td = Path(os.environ["TEMP"]) / "dt_sec_cohere_model"
                    import shutil

                    shutil.rmtree(td, ignore_errors=True)
                    td.mkdir(parents=True)
                    cfg_path = td / "config.json"
                    cfg_path.write_text(
                        json.dumps(
                            {
                                "config_version": CONFIG_VERSION_V3,
                                "translation_provider": PROVIDER_GEMINI,
                                "hotkeys": [],
                            }
                        ),
                        encoding="utf-8",
                    )
                    resolve.return_value = str(cfg_path)
                    cfg = Config()
                    cfg.set_provider_model(PROVIDER_COHERE, COHERE_TRANSLATE_MODEL)
                    cfg.save()
                    cfg2 = Config()
                    self.assertEqual(
                        cfg2.get_provider_model(PROVIDER_COHERE), COHERE_TRANSLATE_MODEL
                    )
                    self.assertEqual(
                        cfg2.data["models"].get(PROVIDER_COHERE), COHERE_TRANSLATE_MODEL
                    )


if __name__ == "__main__":
    unittest.main()