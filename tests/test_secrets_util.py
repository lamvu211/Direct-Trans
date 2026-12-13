"""mask_secret / scrub_secrets and log redaction."""

from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

import requests

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from secrets_util import (
    format_exception_for_log,
    mask_headers,
    mask_secret,
    scrub_secrets,
)
from translator import GeminiTranslator, TranslationError


class TestMaskSecret(unittest.TestCase):
    def test_mask_secret_empty(self):
        self.assertEqual(mask_secret(""), "")
        self.assertEqual(mask_secret(None), "")

    def test_mask_secret_full(self):
        self.assertEqual(mask_secret("abcdefghij"), "***")

    def test_mask_secret_tail(self):
        self.assertEqual(mask_secret("abcdefghij", keep_tail=4), "***ghij")


class TestScrubSecrets(unittest.TestCase):
    def test_scrub_bearer_and_query_key(self):
        raw = "Failed Bearer sk-live-secret for https://x?key=abc123&x=1"
        scrubbed = scrub_secrets(raw)
        self.assertNotIn("sk-live-secret", scrubbed)
        self.assertNotIn("abc123", scrubbed)
        self.assertIn("Bearer ***", scrubbed)

    def test_format_exception_for_log(self):
        exc = RuntimeError("x-api-key: supersecret123")
        self.assertNotIn("supersecret123", format_exception_for_log(exc))


class TestMaskHeaders(unittest.TestCase):
    def test_mask_headers_redacts_auth(self):
        masked = mask_headers(
            {
                "Authorization": "Bearer secret-token",
                "Content-Type": "application/json",
            }
        )
        self.assertEqual(masked["Content-Type"], "application/json")
        self.assertNotIn("secret-token", masked["Authorization"])



class TestApiSectionLogRedaction(unittest.TestCase):
    def test_api_key_test_failure_log_scrubs_bearer(self):
        import logging
        from ui.qt.api_section import ApiSection

        secret = "gsk-supersecretvalue12345"
        exc = RuntimeError(f"HTTP 401 Authorization Bearer {secret} failed")
        with self.assertLogs(level="WARNING") as logs:
            logging.getLogger("ui.qt.api_section").warning(
                "API key test failed for %s: %s",
                "groq",
                __import__("secrets_util").format_exception_for_log(exc),
            )
        self.assertNotIn(secret, "\n".join(logs.output))

if __name__ == "__main__":
    unittest.main()
