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
from constants import (
    PROVIDER_GEMINI,
    PROVIDER_MISTRAL,
    PROVIDER_NVIDIA,
    PROVIDER_OPENROUTER,
)


class TestB1LegacyProviderKeys(unittest.TestCase):
    def test_v3_mistral_openrouter_keys_survive_two_loads(self):
        with unittest.mock.patch("config.Config._resolve_config_path") as resolve:
            with unittest.mock.patch("config._retire_roaming_secrets_if_needed"):
                td = Path(os.environ["TEMP"]) / "dt_sec_b1_v3"
                import shutil

                shutil.rmtree(td, ignore_errors=True)
                td.mkdir(parents=True)
                cfg_path = td / "config.json"
                payload = {
                    "config_version": CONFIG_VERSION_V3,
                    "translation_provider": PROVIDER_OPENROUTER,
                    "api_keys": {
                        PROVIDER_MISTRAL: "dpapi:aa11",
                        PROVIDER_OPENROUTER: "dpapi:bb22",
                        PROVIDER_NVIDIA: "",
                    },
                    "models": {},
                    "hotkeys": [],
                }
                cfg_path.write_text(json.dumps(payload), encoding="utf-8")
                resolve.return_value = str(cfg_path)

                cfg1 = Config()
                cfg2 = Config()

                self.assertEqual(cfg2.data["api_keys"][PROVIDER_MISTRAL], "dpapi:aa11")
                self.assertEqual(cfg2.data["api_keys"][PROVIDER_OPENROUTER], "dpapi:bb22")
                self.assertEqual(cfg2.data["api_keys"][PROVIDER_NVIDIA], "")

    def test_v3_does_not_copy_mistral_to_nvidia(self):
        with unittest.mock.patch("config.Config._resolve_config_path") as resolve:
            with unittest.mock.patch("config._retire_roaming_secrets_if_needed"):
                td = Path(os.environ["TEMP"]) / "dt_sec_b1_nvidia"
                import shutil

                shutil.rmtree(td, ignore_errors=True)
                td.mkdir(parents=True)
                cfg_path = td / "config.json"
                cfg_path.write_text(
                    json.dumps(
                        {
                            "config_version": CONFIG_VERSION_V3,
                            "translation_provider": PROVIDER_MISTRAL,
                            "api_keys": {PROVIDER_MISTRAL: "dpapi:secret-m", PROVIDER_NVIDIA: ""},
                            "hotkeys": [],
                        }
                    ),
                    encoding="utf-8",
                )
                resolve.return_value = str(cfg_path)
                cfg = Config()
                self.assertEqual(cfg.get_provider(), PROVIDER_MISTRAL)
                self.assertNotEqual(cfg.data["api_keys"].get(PROVIDER_NVIDIA), "dpapi:secret-m")

    def test_v3_mistral_provider_persists_save_reload(self):
        with unittest.mock.patch("config.Config._resolve_config_path") as resolve:
            with unittest.mock.patch("config._retire_roaming_secrets_if_needed"):
                with unittest.mock.patch.object(
                    Config, "_encrypt_key", side_effect=lambda plain: f"enc:{plain}"
                ):
                    td = Path(os.environ["TEMP"]) / "dt_sec_b1_mistral_persist"
                    import shutil

                    shutil.rmtree(td, ignore_errors=True)
                    td.mkdir(parents=True)
                    cfg_path = td / "config.json"
                    cfg_path.write_text(
                        json.dumps(
                            {
                                "config_version": CONFIG_VERSION_V3,
                                "translation_provider": PROVIDER_GEMINI,
                                "api_keys": {PROVIDER_MISTRAL: ""},
                                "hotkeys": [],
                            }
                        ),
                        encoding="utf-8",
                    )
                    resolve.return_value = str(cfg_path)

                    cfg = Config()
                    cfg.set_provider(PROVIDER_MISTRAL)
                    cfg.set_api_key(PROVIDER_MISTRAL, "mistral-secret-key")
                    cfg.save()

                    on_disk = json.loads(cfg_path.read_text(encoding="utf-8"))
                    self.assertEqual(on_disk["translation_provider"], PROVIDER_MISTRAL)
                    self.assertEqual(
                        on_disk["api_keys"][PROVIDER_MISTRAL],
                        "enc:mistral-secret-key",
                    )

                    cfg2 = Config()
                    self.assertEqual(cfg2.get_provider(), PROVIDER_MISTRAL)
                    self.assertEqual(
                        cfg2.data["api_keys"].get(PROVIDER_MISTRAL),
                        "enc:mistral-secret-key",
                    )
                    self.assertEqual(
                        cfg2.data["api_keys"].get(PROVIDER_OPENROUTER, ""),
                        "",
                    )

    def test_legacy_v2_copies_mistral_to_openrouter_not_nvidia(self):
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
                self.assertEqual(cfg.get_provider(), PROVIDER_OPENROUTER)
                self.assertEqual(cfg.data["api_keys"].get("mistral"), "dpapi:legacy-m")
                self.assertEqual(cfg.data["api_keys"].get(PROVIDER_OPENROUTER), "dpapi:legacy-m")
                self.assertNotEqual(cfg.data["api_keys"].get(PROVIDER_NVIDIA), "dpapi:legacy-m")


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


if __name__ == "__main__":
    unittest.main()