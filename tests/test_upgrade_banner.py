"""First-run-after-v2-upgrade notice banner in Settings (item #95)."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from config import CONFIG_VERSION_V3, Config
from constants import APP_VERSION
from ui.i18n import TRANSLATIONS, UPGRADE_BANNER_TRANSLATION_KEYS
from ui.qt.settings_window import QtSettingsWindow
from ui.qt.widgets import apply_premium_app


class UpgradeBannerConfigTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._root = Path(self._tmp.name)
        self._local = self._root / "Local"
        self._roaming = self._root / "Roaming"
        self._local.mkdir()
        self._roaming.mkdir()
        self._env_patch = patch.dict(
            os.environ,
            {"LOCALAPPDATA": str(self._local), "APPDATA": str(self._roaming)},
            clear=False,
        )
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
        self._cfg_path = self._local / "DirectTrans" / "config.json"
        self._cfg_path.parent.mkdir(parents=True, exist_ok=True)
        self._resolve_patch = patch(
            "config.Config._resolve_config_path", return_value=str(self._cfg_path)
        )
        self._resolve_patch.start()
        self.addCleanup(self._resolve_patch.stop)
        self.addCleanup(self._tmp.cleanup)

    def _write_config(self, extra: dict | None = None) -> None:
        data = dict(Config.DEFAULT_CONFIG)
        if extra:
            data.update(extra)
        self._cfg_path.write_text(json.dumps(data), encoding="utf-8")

    def test_fresh_install_does_not_show_notice(self):
        cfg = Config()
        self.assertTrue(cfg._was_created)
        self.assertFalse(cfg.should_show_v2_upgrade_notice())

    def test_migration_meta_triggers_notice_once(self):
        self._write_config()
        meta_path = self._cfg_path.parent / "migration.json"
        meta_path.write_text(
            json.dumps({"from_schema": 0, "to_schema": CONFIG_VERSION_V3}),
            encoding="utf-8",
        )
        cfg = Config()
        self.assertFalse(cfg._was_created)
        self.assertTrue(cfg.should_show_v2_upgrade_notice())
        cfg.mark_v2_upgrade_notice_shown(APP_VERSION)
        self.assertFalse(cfg.should_show_v2_upgrade_notice())

    def test_pre_bump_version_triggers_notice(self):
        self._write_config({"config_version": 0})
        cfg = Config()
        self.assertTrue(cfg.came_from_v2_migration())


class UpgradeBannerTranslationTests(unittest.TestCase):
    def test_upgrade_banner_key_parity_five_languages(self):
        langs = ("vi", "en", "ko", "zh", "ja")
        ref_keys = frozenset(UPGRADE_BANNER_TRANSLATION_KEYS)
        for lang in langs:
            with self.subTest(lang=lang):
                present = frozenset(
                    k for k in UPGRADE_BANNER_TRANSLATION_KEYS if k in TRANSLATIONS[lang]
                )
                self.assertEqual(present, ref_keys)
                for key in UPGRADE_BANNER_TRANSLATION_KEYS:
                    self.assertTrue(TRANSLATIONS[lang][key].strip(), f"{lang}.{key} empty")


class UpgradeBannerUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_premium_app(cls.app)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._root = Path(self._tmp.name)
        self._local = self._root / "Local"
        self._roaming = self._root / "Roaming"
        self._local.mkdir()
        self._roaming.mkdir()
        self._env_patch = patch.dict(
            os.environ,
            {"LOCALAPPDATA": str(self._local), "APPDATA": str(self._roaming)},
            clear=False,
        )
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
        self._cfg_path = self._local / "DirectTrans" / "config.json"
        self._cfg_path.parent.mkdir(parents=True, exist_ok=True)
        data = dict(Config.DEFAULT_CONFIG)
        self._cfg_path.write_text(json.dumps(data), encoding="utf-8")
        (self._cfg_path.parent / "migration.json").write_text(
            json.dumps({"from_schema": 0, "to_schema": CONFIG_VERSION_V3}),
            encoding="utf-8",
        )
        self._resolve_patch = patch(
            "config.Config._resolve_config_path", return_value=str(self._cfg_path)
        )
        self._resolve_patch.start()
        self.addCleanup(self._resolve_patch.stop)
        self.config = Config()
        if not self.config.get_hotkeys():
            self.config.data["hotkeys"] = list(Config.DEFAULT_CONFIG["hotkeys"])

    def tearDown(self):
        self._tmp.cleanup()

    def test_settings_shows_banner_and_dismiss_persists_flag(self):
        self.assertTrue(self.config.should_show_v2_upgrade_notice())
        win = QtSettingsWindow(self.config, None)
        win.show()
        self.app.processEvents()
        self.assertFalse(win._upgrade_banner.isHidden())
        self.assertIn("3", win._upgrade_banner_lines[0].text())

        win._dismiss_upgrade_banner()
        self.app.processEvents()
        self.assertTrue(win._upgrade_banner.isHidden())
        self.assertEqual(self.config.data.get(Config.UPGRADE_NOTICE_SHOWN_KEY), APP_VERSION)

        win2 = QtSettingsWindow(self.config, None)
        win2.show()
        self.app.processEvents()
        self.assertTrue(win2._upgrade_banner.isHidden())


if __name__ == "__main__":
    unittest.main()