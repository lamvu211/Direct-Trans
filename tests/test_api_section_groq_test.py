"""Regression: Groq API Test in ApiSection."""

import os, sys, tempfile, threading, time, unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from config import Config
from constants import PROVIDER_GROQ
from translator import TranslationError
from ui.qt.api_section import ApiSection
from ui.qt.dispatch import set_qt_application


class TestApiSectionGroqKeyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        set_qt_application(cls.app)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._cfg_path = os.path.join(self._tmp.name, "config.json")
        self._patcher = patch("config.Config._resolve_config_path", return_value=self._cfg_path)
        self._patcher.start()
        self.config = Config()

    def tearDown(self):
        self._patcher.stop()
        self._tmp.cleanup()

    def _spin_until(self, predicate, timeout=8.0):
        t0 = time.time()
        while time.time() - t0 < timeout:
            self.app.processEvents()
            if predicate():
                return True
            time.sleep(0.02)
        return predicate()

    def test_groq_test_pass_persists_key_on_main_thread(self):
        main_id = threading.get_ident()
        threads = []
        sec = ApiSection(self.config, None, lambda: "en")
        sec.set_provider(PROVIDER_GROQ)
        sec._key_entries["groq"].setText("gsk-test")
        self.config.data["groq_model"] = "openai/gpt-oss-120b"

        from translation.parsed import parse_simple_text

        def fake_translate(self_tr, *a, **k):
            return parse_simple_text("Hi")

        def track_save(provider, key):
            threads.append(threading.get_ident())

        with patch("translator.GroqTranslator.translate", fake_translate), patch.object(self.config, "set_api_key", side_effect=track_save):
            sec._toolbar_test_clicked()
            self.assertTrue(self._spin_until(lambda: sec._toolbar_status.property("statusKind") == "pass"))
        self.assertTrue(threads and all(t == main_id for t in threads))
        sec.close()

    def test_groq_test_fail_shows_ui(self):
        sec = ApiSection(self.config, None, lambda: "en")
        sec.set_provider(PROVIDER_GROQ)
        sec._key_entries["groq"].setText("bad")

        def boom(self_tr, *a, **k):
            raise TranslationError("401", code="HTTP_401")

        with patch("translator.GroqTranslator.translate", boom):
            sec._toolbar_test_clicked()
            self.assertTrue(self._spin_until(lambda: sec._toolbar_status.property("statusKind") == "fail"))
        self.assertEqual(sec._toolbar_status.text(), "Fail")
        sec.close()
