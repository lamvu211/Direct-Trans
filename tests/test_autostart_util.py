import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from autostart_util import resolve_autostart_target
from config import Config
from constants import WINDOWS_AUTOSTART_ARG
import main


class TestAutostartConfigDefaults(unittest.TestCase):
    def test_first_run_defaults_auto_start_on_and_writes_registry(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            fake_key = MagicMock()
            fake_key.__enter__.return_value = fake_key
            with patch("config.Config._resolve_config_path", return_value=str(cfg_path)), patch(
                "winreg.OpenKey", return_value=fake_key
            ), patch("winreg.SetValueEx") as set_val:
                cfg = Config()

            self.assertTrue(cfg.is_first_run())
            self.assertTrue(cfg.is_auto_start())
            saved = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertTrue(saved["auto_start"])
            set_val.assert_called_once()

    def test_existing_auto_start_false_is_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            cfg_path.write_text(
                json.dumps(
                    {
                        "config_version": 3,
                        "translation_provider": "groq",
                        "auto_start": False,
                        "hotkeys": [],
                    }
                ),
                encoding="utf-8",
            )
            with patch("config.Config._resolve_config_path", return_value=str(cfg_path)), patch(
                "winreg.OpenKey"
            ) as open_key:
                cfg = Config()

            self.assertFalse(cfg.is_first_run())
            self.assertFalse(cfg.is_auto_start())
            open_key.assert_not_called()

    def test_legacy_config_without_auto_start_key_defaults_on_without_registry(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            cfg_path.write_text(
                json.dumps(
                    {
                        "config_version": 1,
                        "translation_provider": "groq",
                        "hotkeys": [],
                    }
                ),
                encoding="utf-8",
            )
            with patch("config.Config._resolve_config_path", return_value=str(cfg_path)), patch(
                "winreg.OpenKey"
            ) as open_key:
                cfg = Config()

            self.assertFalse(cfg.is_first_run())
            self.assertTrue(cfg.is_auto_start())
            open_key.assert_not_called()


class TestAutostartUtil(unittest.TestCase):
    def test_generation_exe_resolves_to_root_dtlauncher(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "Programs" / "DirectTrans"
            gen_dir = root / "generations" / "3.0.0-abc12345"
            gen_dir.mkdir(parents=True)
            root_launcher = root / "dtlauncher.exe"
            root_launcher.write_bytes(b"launcher")
            gen_app = gen_dir / "DirectTrans.exe"
            gen_app.write_bytes(b"app")

            with patch.dict(os.environ, {"DIRECTTRANS_INSTALL_ROOT": ""}, clear=False):
                resolved = resolve_autostart_target(str(gen_app))
            self.assertEqual(os.path.normcase(resolved), os.path.normcase(str(root_launcher)))

    def test_portable_exe_keeps_executable_path(self):
        with tempfile.TemporaryDirectory() as td:
            portable_exe = Path(td) / "Portable" / "DirectTrans_v2.0.19.exe"
            portable_exe.parent.mkdir(parents=True)
            portable_exe.write_bytes(b"app")

            with patch.dict(os.environ, {"DIRECTTRANS_INSTALL_ROOT": ""}, clear=False):
                resolved = resolve_autostart_target(str(portable_exe))
            self.assertEqual(os.path.normcase(resolved), os.path.normcase(str(portable_exe)))

    def test_set_auto_start_uses_root_dtlauncher_when_installed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "Programs" / "DirectTrans"
            gen_dir = root / "generations" / "3.0.0-deadbeef"
            gen_dir.mkdir(parents=True)
            root_launcher = root / "dtlauncher.exe"
            root_launcher.write_bytes(b"launcher")
            gen_app = gen_dir / "DirectTrans.exe"
            gen_app.write_bytes(b"app")

            cfg_path = Path(td) / "Local" / "DirectTrans" / "config.json"
            with patch("config.Config._resolve_config_path", return_value=str(cfg_path)):
                cfg = Config()

            fake_key = MagicMock()
            fake_key.__enter__.return_value = fake_key
            with patch.object(sys, "frozen", True, create=True), patch.object(
                sys, "executable", str(gen_app)
            ), patch.dict(os.environ, {"DIRECTTRANS_INSTALL_ROOT": ""}, clear=False), patch(
                "winreg.OpenKey", return_value=fake_key
            ), patch("winreg.SetValueEx") as set_val:
                ok = cfg.set_auto_start(True)

            self.assertTrue(ok)
            set_val.assert_called_once_with(
                fake_key,
                "DirectTrans",
                0,
                unittest.mock.ANY,
                f'"{root_launcher}" {WINDOWS_AUTOSTART_ARG}',
            )

    def test_heal_auto_start_accepts_root_dtlauncher(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "Programs" / "DirectTrans"
            gen_dir = root / "generations" / "3.0.0-deadbeef"
            gen_dir.mkdir(parents=True)
            root_launcher = root / "dtlauncher.exe"
            root_launcher.write_bytes(b"launcher")
            gen_app = gen_dir / "DirectTrans.exe"
            gen_app.write_bytes(b"app")

            app = main.DirectTransApp.__new__(main.DirectTransApp)
            app.config = MagicMock()
            app.config.is_auto_start.return_value = True

            fake_key = MagicMock()
            fake_key.__enter__.return_value = fake_key
            reg_val = f'"{root_launcher}" {WINDOWS_AUTOSTART_ARG}'
            with patch.object(sys, "frozen", True, create=True), patch.object(
                sys, "executable", str(gen_app)
            ), patch.dict(os.environ, {"DIRECTTRANS_INSTALL_ROOT": ""}, clear=False), patch(
                "winreg.OpenKey", return_value=fake_key
            ), patch("winreg.QueryValueEx", return_value=(reg_val, 1)):
                app._heal_auto_start_path()

            app.config.set_auto_start.assert_not_called()

    def test_parse_autostart_command_handles_unquoted_spaces(self):
        from autostart_util import (
            is_directtrans_run_value_name,
            is_legacy_portable_exe,
            parse_autostart_command,
        )

        exe, rem = parse_autostart_command(r"C:\My Folder\DirectTrans_v2.0.19.exe /tray")
        self.assertEqual(exe, r"C:\My Folder\DirectTrans_v2.0.19.exe")
        self.assertEqual(rem, "/tray")

        exe2, rem2 = parse_autostart_command(r"C:\My Folder\DirectTrans_v2.0.19.exe")
        self.assertEqual(exe2, r"C:\My Folder\DirectTrans_v2.0.19.exe")
        self.assertEqual(rem2, "")

        self.assertTrue(is_directtrans_run_value_name("DirectTrans"))
        self.assertTrue(is_directtrans_run_value_name("DirectTrans_v2.0.19"))
        self.assertFalse(is_directtrans_run_value_name("OneDrive"))
        self.assertFalse(is_directtrans_run_value_name("MyDirectTrans"))

        self.assertTrue(is_legacy_portable_exe(r"C:\Downloads\DirectTrans_v2.0.19.exe"))
        self.assertTrue(is_legacy_portable_exe(r"DirectTrans_v2.0.18.exe"))
        self.assertFalse(is_legacy_portable_exe(r"C:\Programs\DirectTrans\dtlauncher.exe"))
        self.assertFalse(is_legacy_portable_exe(r"C:\Programs\DirectTrans\DirectTrans.exe"))

    @staticmethod
    def _make_fake_winreg_patches(store: dict[str, tuple[str, int]]):
        import winreg

        fake_key = MagicMock()
        fake_key.__enter__.return_value = fake_key

        def fake_enum_value(_key, idx):
            items = list(store.items())
            if idx < 0 or idx >= len(items):
                raise OSError(259, "No more data is available")
            name, (val, rtype) = items[idx]
            return (name, val, rtype)

        def fake_query_value_ex(_key, name):
            if name not in store:
                raise FileNotFoundError(name)
            return store[name]

        def fake_set_value_ex(_key, name, _reserved, rtype, val):
            store[name] = (val, rtype)

        def fake_delete_value(_key, name):
            if name not in store:
                raise FileNotFoundError(name)
            del store[name]

        return (
            patch("winreg.OpenKey", return_value=fake_key),
            patch("winreg.EnumValue", side_effect=fake_enum_value),
            patch("winreg.QueryValueEx", side_effect=fake_query_value_ex),
            patch("winreg.SetValueEx", side_effect=fake_set_value_ex),
            patch("winreg.DeleteValue", side_effect=fake_delete_value),
            patch.object(winreg, "REG_SZ", 1, create=True),
        )

    def test_heal_auto_start_clears_legacy_portable_when_auto_start_false(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "Programs" / "DirectTrans"
            gen_dir = root / "generations" / "3.1.8-deadbeef"
            gen_dir.mkdir(parents=True)
            (root / "dtlauncher.exe").write_bytes(b"launcher")
            gen_app = gen_dir / "DirectTrans.exe"
            gen_app.write_bytes(b"app")

            store = {
                "DirectTrans": (r'"C:\Users\u\Downloads\DirectTrans_v2.0.19.exe" --windows-autostart', 1),
                "DirectTrans_v2.0.18": (r'"C:\Users\u\Desktop\DirectTrans_v2.0.18.exe"', 1),
                "OtherApp": (r'"C:\Program Files\Other\OtherApp.exe"', 1),
            }

            app = main.DirectTransApp.__new__(main.DirectTransApp)
            app.config = MagicMock()
            app.config.is_auto_start.return_value = False

            patches = self._make_fake_winreg_patches(store)
            with patch.object(sys, "frozen", True, create=True), patch.object(
                sys, "executable", str(gen_app)
            ), patch.dict(os.environ, {"DIRECTTRANS_INSTALL_ROOT": ""}, clear=False), patches[0], patches[1], patches[2], patches[3], patches[4], patches[5]:
                app._heal_auto_start_path()

            self.assertNotIn("DirectTrans", store)
            self.assertNotIn("DirectTrans_v2.0.18", store)
            self.assertIn("OtherApp", store)
            app.config.set_auto_start.assert_not_called()

    def test_heal_auto_start_replaces_legacy_portable_when_auto_start_true(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "Programs" / "DirectTrans"
            gen_dir = root / "generations" / "3.1.8-deadbeef"
            gen_dir.mkdir(parents=True)
            root_launcher = root / "dtlauncher.exe"
            root_launcher.write_bytes(b"launcher")
            gen_app = gen_dir / "DirectTrans.exe"
            gen_app.write_bytes(b"app")

            cfg_path = Path(td) / "Local" / "DirectTrans" / "config.json"
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            cfg_path.write_text(
                json.dumps({"config_version": 1, "translation_provider": "groq", "auto_start": True, "hotkeys": []}),
                encoding="utf-8",
            )
            with patch("config.Config._resolve_config_path", return_value=str(cfg_path)):
                cfg = Config()

            store = {
                "DirectTrans": (r'"C:\Users\u\Downloads\DirectTrans_v2.0.19.exe" --windows-autostart', 1),
                "DirectTrans_v2.0.18": (r'"C:\Users\u\Desktop\DirectTrans_v2.0.18.exe"', 1),
                "OtherApp": (r'"C:\Program Files\Other\OtherApp.exe"', 1),
            }

            app = main.DirectTransApp.__new__(main.DirectTransApp)
            app.config = cfg

            patches = self._make_fake_winreg_patches(store)
            with patch.object(sys, "frozen", True, create=True), patch.object(
                sys, "executable", str(gen_app)
            ), patch.dict(os.environ, {"DIRECTTRANS_INSTALL_ROOT": ""}, clear=False), patches[0], patches[1], patches[2], patches[3], patches[4], patches[5]:
                app._heal_auto_start_path()

            self.assertNotIn("DirectTrans_v2.0.18", store)
            self.assertIn("OtherApp", store)
            self.assertEqual(store["DirectTrans"][0], f'"{root_launcher}" {WINDOWS_AUTOSTART_ARG}')

    def test_set_auto_start_false_cleans_extra_legacy_portable_entries(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "Local" / "DirectTrans" / "config.json"
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            cfg_path.write_text(
                json.dumps({"config_version": 1, "translation_provider": "groq", "auto_start": True, "hotkeys": []}),
                encoding="utf-8",
            )
            with patch("config.Config._resolve_config_path", return_value=str(cfg_path)):
                cfg = Config()

            store = {
                "DirectTrans": (r'"C:\Users\u\Downloads\DirectTrans_v2.0.19.exe" --windows-autostart', 1),
                "DirectTrans_v2.0.18": (r'"C:\Users\u\Desktop\DirectTrans_v2.0.18.exe"', 1),
                "OtherApp": (r'"C:\Program Files\Other\OtherApp.exe"', 1),
            }
            patches = self._make_fake_winreg_patches(store)
            with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5]:
                ok = cfg.set_auto_start(False)

            self.assertTrue(ok)
            self.assertNotIn("DirectTrans", store)
            self.assertNotIn("DirectTrans_v2.0.18", store)
            self.assertIn("OtherApp", store)


if __name__ == "__main__":
    unittest.main()
