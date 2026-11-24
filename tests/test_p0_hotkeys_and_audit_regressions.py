"""P0 hotkey isolation/hardening and Wave 4 audit regression tests."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from config import Config
from constants import MODE_POPUP
from hotkey_manager import HotkeyManager
from clipboard_util import ClipboardUtil, RTFManipulator
from translator import TranslationError
from ui.qt.api_section import ApiSection
from updater import _fetch_latest_version


class TestP0ConfigSanitize(unittest.TestCase):
    def test_malformed_hotkeys_restored_to_defaults(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = os.path.join(td, "config.json")
            bad = {
                "translation_provider": "groq",
                "hotkeys": [
                    {"id": "hk-0", "key": "ctrl+shift+0", "target_lang": "vi", "mode": "popup"},
                    {"id": "hk-1", "key_combo": "", "target_language_code": "en", "mode": "popup"},
                ],
            }
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(bad, f)
            with patch("config.Config._resolve_config_path", return_value=cfg_path):
                cfg = Config()
            for hk in cfg.get_hotkeys():
                self.assertIn("key_combo", hk)
                self.assertIn("target_language_code", hk)
                self.assertIn(hk["mode"], (MODE_POPUP, "replace"))

    def test_legacy_key_target_lang_mapped(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = os.path.join(td, "config.json")
            raw = {
                "hotkeys": [
                    {
                        "id": "x",
                        "key": "ctrl+shift+9",
                        "target_lang": "ja",
                        "target_language_name": "JP",
                        "mode": MODE_POPUP,
                    }
                ]
            }
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(raw, f)
            with patch("config.Config._resolve_config_path", return_value=cfg_path):
                cfg = Config()
            self.assertEqual(cfg.get_hotkeys()[0]["key_combo"], "ctrl+shift+9")
            self.assertEqual(cfg.get_hotkeys()[0]["target_language_code"], "ja")


class TestP0HotkeyManager(unittest.TestCase):
    def test_malformed_entry_does_not_abort_register_all(self):
        cfg = MagicMock()
        cfg.get_hotkeys.return_value = [
            {"id": "bad", "key": "ctrl+shift+0", "target_lang": "vi", "mode": "popup"},
            {
                "id": "good",
                "key_combo": "ctrl+shift+a",
                "target_language_code": "en",
                "mode": MODE_POPUP,
            },
        ]
        registered = {}
        with patch.object(HotkeyManager, "_start_thread"), patch(
            "hotkey_manager.user32.RegisterHotKey", return_value=1
        ):
            hm = HotkeyManager(cfg, lambda _hk: None)
            hm._do_register_all(registered)
        self.assertEqual(len(registered), 1)
        self.assertIn(2, registered)


class TestProfileIsolation(unittest.TestCase):
    def test_pytest_appdata_points_at_tmp(self):
        if "PYTEST_CURRENT_TEST" not in os.environ:
            self.skipTest("pytest autouse APPDATA isolation")
        appdata = os.environ.get("APPDATA", "")
        self.assertIn("user_profile", appdata.replace("\\", "/"))


class TestAuditClipboard(unittest.TestCase):
    def test_linex_not_paragraph_break(self):
        self.assertFalse(RTFManipulator._is_rtf_paragraph_break(r"\linex0"))
        self.assertTrue(RTFManipulator._is_rtf_paragraph_break(r"\line "))

    def test_ansicpg_parsed_from_full_header(self):
        full = r"{\rtf1\ansi\ansicpg936\deff0{\fonttbl{\f0 Arial;}}\hello\'c4\'e3}"
        enc = RTFManipulator._ansicpg_encoding(full)
        self.assertIn(enc, ("cp936", "gbk"))
        body = full[full.find(r"\hello") :]
        tokens = RTFManipulator._tokenize_rtf(body, hex_encoding=enc)
        text = "".join(v for t, v in tokens if t == "text")
        self.assertIn("你", text)

    @patch("clipboard_util.ClipboardUtil._read_clipboard", return_value=({13: "bk"}, {}))
    @patch("input_util.send_ctrl_v_keybd")
    @patch("clipboard_util.time.sleep")
    def test_paste_restore_only_when_sequence_unchanged(self, _sleep, _v, _read):
        user32 = MagicMock()
        user32.GetClipboardSequenceNumber.side_effect = [10, 10]
        with patch("clipboard_util.ctypes.windll.user32", user32), patch.object(
            ClipboardUtil, "_write_clipboard"
        ) as write_cb:
            ClipboardUtil.replace_selected_text("hi", None, "vi", original_text="ho", target_hwnd=1)
            self.assertEqual(write_cb.call_count, 2)

        user32.GetClipboardSequenceNumber.side_effect = [10, 11]
        with patch("clipboard_util.ctypes.windll.user32", user32), patch.object(
            ClipboardUtil, "_write_clipboard"
        ) as write_cb:
            ClipboardUtil.replace_selected_text("hi", None, "vi", original_text="ho", target_hwnd=1)
            self.assertEqual(write_cb.call_count, 1)


class TestAuditUpdater(unittest.TestCase):
    @patch("updater.requests.get")
    def test_non_dict_json_returns_none(self, mock_get):
        resp = MagicMock(status_code=200)
        resp.json.return_value = ["not", "a", "dict"]
        mock_get.return_value = resp
        self.assertIsNone(_fetch_latest_version())


class TestAuditApiSection(unittest.TestCase):
    def test_timeout_uses_test_timeout_message(self):
        t = {"test_fail": "Fail", "test_timeout": "Timed out", "net_error": "Network"}
        msg = ApiSection._format_api_test_error(TranslationError("x", code="TIMEOUT"), t)
        self.assertEqual(msg, "Timed out")
        net = ApiSection._format_api_test_error(TranslationError("x", code="NETWORK"), t)
        self.assertEqual(net, "Network")