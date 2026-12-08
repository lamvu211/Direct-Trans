"""Config path resolve + Roaming→Local migration (v3 Wave 1 T1b)."""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from config import (
    CONFIG_VERSION_V3,
    Config,
    local_config_path,
    roaming_config_path,
    run_config_migration_hook,
)


class TestConfigPathPriority(unittest.TestCase):
    def test_local_config_path_under_localappdata(self):
        with patch.dict(
            os.environ,
            {"LOCALAPPDATA": r"C:\Users\Me\AppData\Local"},
            clear=False,
        ):
            self.assertEqual(
                local_config_path(),
                r"C:\Users\Me\AppData\Local\DirectTrans\config.json",
            )

    def test_roaming_config_path_under_appdata(self):
        with patch.dict(
            os.environ,
            {"APPDATA": r"C:\Users\Me\AppData\Roaming"},
            clear=False,
        ):
            self.assertEqual(
                roaming_config_path(),
                r"C:\Users\Me\AppData\Roaming\DirectTrans\config.json",
            )


class TestRoamingToLocalMigration(unittest.TestCase):
    def _paths(self, root: Path):
        local = root / "Local" / "DirectTrans"
        roaming = root / "Roaming" / "DirectTrans"
        local.mkdir(parents=True, exist_ok=True)
        roaming.mkdir(parents=True, exist_ok=True)
        return local / "config.json", roaming / "config.json"

    def test_migrates_roaming_to_local_preserves_source(self):
        with patch.dict(os.environ, clear=True):
            root = Path(os.environ.get("TMP", ".")) / "dt_mig_test"
            if root.exists():
                import shutil

                shutil.rmtree(root, ignore_errors=True)
            root.mkdir(parents=True)
            local_cfg, roaming_cfg = self._paths(root)
            dpapi_blob = "dpapi:abcdef0123456789"
            roaming_payload = {
                "translation_provider": "groq",
                "ui_language": "en",
                "api_keys": {"groq": dpapi_blob, "gemini": ""},
                "hotkeys": [],
            }
            roaming_cfg.write_text(json.dumps(roaming_payload), encoding="utf-8")

            with patch.dict(
                os.environ,
                {
                    "LOCALAPPDATA": str(root / "Local"),
                    "APPDATA": str(root / "Roaming"),
                },
                clear=True,
            ):
                path = run_config_migration_hook()
                cfg = Config()

            self.assertEqual(path, str(local_cfg))
            self.assertTrue(local_cfg.is_file())
            self.assertTrue(roaming_cfg.is_file())
            roaming_after = json.loads(roaming_cfg.read_text(encoding="utf-8"))
            self.assertEqual(roaming_after["translation_provider"], "groq")
            self.assertEqual(roaming_after["api_keys"]["groq"], "")
            self.assertTrue(roaming_after.get("_roaming_secrets_retired"))
            self.assertTrue((roaming_cfg.parent / "roaming_keys_retired.json").is_file())
            self.assertEqual(cfg.data["config_version"], CONFIG_VERSION_V3)
            self.assertEqual(cfg.data["api_keys"]["groq"], dpapi_blob)
            self.assertEqual(cfg.get_api_key("groq"), "")  # hex invalid; blob preserved

    def test_second_run_is_no_op(self):
        import shutil
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            local_cfg, roaming_cfg = self._paths(root)
            roaming_cfg.write_text(
                json.dumps({"translation_provider": "gemini", "hotkeys": []}),
                encoding="utf-8",
            )

            env = {
                "LOCALAPPDATA": str(root / "Local"),
                "APPDATA": str(root / "Roaming"),
            }
            with patch.dict(os.environ, env, clear=True):
                run_config_migration_hook()
                cfg1 = Config()
                cfg1.data["ui_language"] = "ja"
                cfg1.save()
                roaming_cfg.write_text(
                    json.dumps({"translation_provider": "groq", "hotkeys": []}),
                    encoding="utf-8",
                )
                run_config_migration_hook()
                cfg2 = Config()

                self.assertEqual(cfg2.data["ui_language"], "ja")
                self.assertEqual(cfg2.data["translation_provider"], "gemini")

    def test_valid_local_not_overwritten_by_roaming(self):
        root = Path(os.environ["TMP"]) / "dt_mig_local_wins"
        import shutil

        shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True)
        local_cfg, roaming_cfg = self._paths(root)
        local_cfg.write_text(
            json.dumps(
                {
                    "config_version": CONFIG_VERSION_V3,
                    "translation_provider": "nvidia",
                    "hotkeys": [],
                }
            ),
            encoding="utf-8",
        )
        roaming_cfg.write_text(
            json.dumps({"translation_provider": "groq", "hotkeys": []}),
            encoding="utf-8",
        )
        with patch.dict(
            os.environ,
            {"LOCALAPPDATA": str(root / "Local"), "APPDATA": str(root / "Roaming")},
            clear=True,
        ):
            run_config_migration_hook()
            cfg = Config()
        self.assertEqual(cfg.data["translation_provider"], "nvidia")

    def test_roaming_preferred_over_beside_exe(self):
        root = Path(os.environ["TMP"]) / "dt_mig_prio"
        import shutil

        shutil.rmtree(root, ignore_errors=True)
        exe_dir = root / "Program" / "DirectTrans"
        exe_dir.mkdir(parents=True)
        local_dir = root / "Local" / "DirectTrans"
        roaming_dir = root / "Roaming" / "DirectTrans"
        local_dir.mkdir(parents=True)
        roaming_dir.mkdir(parents=True)
        (roaming_dir / "config.json").write_text(
            json.dumps({"translation_provider": "groq", "hotkeys": []}),
            encoding="utf-8",
        )
        (exe_dir / "config.json").write_text(
            json.dumps({"translation_provider": "gemini", "hotkeys": []}),
            encoding="utf-8",
        )
        fake_exe = exe_dir / "DirectTrans.exe"
        fake_exe.write_bytes(b"")

        with patch.dict(
            os.environ,
            {"LOCALAPPDATA": str(root / "Local"), "APPDATA": str(root / "Roaming")},
            clear=True,
        ), patch.object(sys, "frozen", True, create=True), patch.object(
            sys, "executable", str(fake_exe)
        ):
            run_config_migration_hook()
            cfg = Config()

        self.assertEqual(cfg.data["translation_provider"], "groq")

    def test_corrupt_roaming_skipped_valid_exe_migrates(self):
        root = Path(os.environ["TMP"]) / "dt_mig_corrupt_roam"
        import shutil

        shutil.rmtree(root, ignore_errors=True)
        exe_dir = root / "Program" / "DirectTrans"
        exe_dir.mkdir(parents=True)
        local_dir = root / "Local" / "DirectTrans"
        roaming_dir = root / "Roaming" / "DirectTrans"
        local_dir.mkdir(parents=True)
        roaming_dir.mkdir(parents=True)
        (roaming_dir / "config.json").write_text("{broken", encoding="utf-8")
        (exe_dir / "config.json").write_text(
            json.dumps({"translation_provider": "gemini", "hotkeys": []}),
            encoding="utf-8",
        )
        fake_exe = exe_dir / "DirectTrans.exe"
        fake_exe.write_bytes(b"")

        with patch.dict(
            os.environ,
            {"LOCALAPPDATA": str(root / "Local"), "APPDATA": str(root / "Roaming")},
            clear=True,
        ), patch.object(sys, "frozen", True, create=True), patch.object(
            sys, "executable", str(fake_exe)
        ):
            run_config_migration_hook()
            cfg = Config()

        self.assertEqual(
            (roaming_dir / "config.json").read_text(encoding="utf-8"), "{broken"
        )
        self.assertEqual(cfg.data["translation_provider"], "gemini")

    def test_corrupt_local_backed_up_then_roaming_migrated(self):
        root = Path(os.environ["TMP"]) / "dt_mig_corrupt_local"
        import shutil

        shutil.rmtree(root, ignore_errors=True)
        local_cfg, roaming_cfg = self._paths(root)
        local_cfg.write_text("{bad", encoding="utf-8")
        roaming_cfg.write_text(
            json.dumps({"translation_provider": "groq", "hotkeys": []}),
            encoding="utf-8",
        )
        with patch.dict(
            os.environ,
            {"LOCALAPPDATA": str(root / "Local"), "APPDATA": str(root / "Roaming")},
            clear=True,
        ):
            run_config_migration_hook()
            cfg = Config()

        corrupt_backups = list(local_cfg.parent.glob("config.json.corrupt*.bak"))
        self.assertGreaterEqual(len(corrupt_backups), 1)
        self.assertEqual(cfg.data["translation_provider"], "groq")
        self.assertEqual(cfg.data["config_version"], CONFIG_VERSION_V3)

    def test_config_version_bump_from_unversioned_v2(self):
        root = Path(os.environ["TMP"]) / "dt_mig_version"
        import shutil

        shutil.rmtree(root, ignore_errors=True)
        local_cfg, _ = self._paths(root)
        local_cfg.write_text(
            json.dumps({"translation_provider": "groq", "hotkeys": []}),
            encoding="utf-8",
        )
        with patch.dict(
            os.environ, {"LOCALAPPDATA": str(root / "Local")}, clear=True
        ):
            cfg = Config()

        self.assertEqual(cfg.data["config_version"], CONFIG_VERSION_V3)
        on_disk = json.loads(local_cfg.read_text(encoding="utf-8"))
        self.assertEqual(on_disk["config_version"], CONFIG_VERSION_V3)

    def test_migration_writes_migration_json(self):
        root = Path(os.environ["TMP"]) / "dt_mig_meta"
        import shutil

        shutil.rmtree(root, ignore_errors=True)
        _, roaming_cfg = self._paths(root)
        roaming_cfg.write_text(
            json.dumps({"translation_provider": "groq", "hotkeys": []}),
            encoding="utf-8",
        )
        with patch.dict(
            os.environ,
            {"LOCALAPPDATA": str(root / "Local"), "APPDATA": str(root / "Roaming")},
            clear=True,
        ):
            run_config_migration_hook()

        meta = root / "Local" / "DirectTrans" / "migration.json"
        local_dir = root / "Local" / "DirectTrans"
        self.assertTrue(meta.is_file())
        payload = json.loads(meta.read_text(encoding="utf-8"))
        self.assertEqual(payload.get("source_kind"), "roaming")
        self.assertEqual(payload.get("from_schema"), 0)
        self.assertEqual(payload.get("to_schema"), CONFIG_VERSION_V3)
        self.assertEqual(payload.get("config_version"), CONFIG_VERSION_V3)
        backup_path = payload.get("backup_path")
        self.assertIsInstance(backup_path, str)
        self.assertTrue(backup_path.endswith(".bak"))
        self.assertIn("pre-v3", os.path.basename(backup_path))
        self.assertTrue(os.path.isfile(backup_path))
        backups = list(local_dir.glob("config.json.pre-v3*.bak"))
        self.assertGreaterEqual(len(backups), 1)


if __name__ == "__main__":
    unittest.main()