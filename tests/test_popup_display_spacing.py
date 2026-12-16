"""Popup display spacing for list lines with marker + tab (Word/PPT)."""

import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from PySide6.QtWidgets import QApplication

from config import Config
from ui.qt.popup_window import QtPopupWindow, format_popup_display_text


class FormatPopupDisplayTextTests(unittest.TestCase):
    def test_bullet_tab_becomes_single_space(self):
        raw = "•\tThe quick brown fox"
        self.assertEqual(format_popup_display_text(raw), "• The quick brown fox")

    def test_numbered_tab_becomes_single_space(self):
        raw = "1.\tVerify setup steps"
        self.assertEqual(format_popup_display_text(raw), "1. Verify setup steps")

    def test_multiline_list_only_normalizes_marker_lines(self):
        raw = "•\tOne\n2.\tTwo\nPlain\tline with tab"
        self.assertEqual(
            format_popup_display_text(raw),
            "• One\n2. Two\nPlain\tline with tab",
        )

    def test_text_without_tab_unchanged(self):
        raw = "Hello\nWorld"
        self.assertIs(format_popup_display_text(raw), raw)


class PopupDisplaySpacingIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._env_patch = patch.dict(
            os.environ,
            {
                "LOCALAPPDATA": os.path.join(self._tmp.name, "Local"),
                "APPDATA": os.path.join(self._tmp.name, "Roaming"),
            },
            clear=False,
        )
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)
        self.config = Config()
        QtPopupWindow.open_popups.clear()

    def tearDown(self):
        for popup in list(QtPopupWindow.open_popups):
            try:
                popup.close(invalidate_async=False)
            except Exception:
                pass
        QtPopupWindow.open_popups.clear()

    def test_popup_shows_normalized_list_text_but_keeps_raw_for_replace(self):
        raw = "•\tThe quick\n1.\tVerify"
        popup = QtPopupWindow(config=self.config)
        popup.show(
            translated_text=raw,
            target_lang="EN",
            target_lang_code="en",
            original_hwnd=0x1000,
        )
        self.app.processEvents()
        shown = popup.text_widget.toPlainText()
        self.assertNotIn("•\t", shown)
        self.assertIn("• The quick", shown)
        self.assertIn("1. Verify", shown)
        self.assertEqual(popup.translated_text, raw)

    def test_update_text_applies_display_normalization(self):
        popup = QtPopupWindow(config=self.config)
        popup.show(translated_text="x", target_lang="EN", target_lang_code="en")
        self.app.processEvents()
        raw = "•\tItem"
        popup.update_text(raw)
        self.app.processEvents()
        self.assertEqual(popup.text_widget.toPlainText(), "• Item")
        self.assertEqual(popup.translated_text, raw)


if __name__ == "__main__":
    unittest.main()