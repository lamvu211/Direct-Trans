"""Mocked HTTP translate path per adapter family."""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from constants import (
    PROVIDER_ANTHROPIC,
    PROVIDER_DEEPSEEK,
    PROVIDER_GEMINI,
    PROVIDER_OPENAI,
)
from providers.adapters import build_translation_backends
from translator import TranslationError


def _mock_session(mock_cls):
    session = MagicMock()
    mock_cls.return_value = session
    return session


class TestProviderE2EContract(unittest.TestCase):
    @patch("translator.requests.Session")
    def test_openai_chat_adapter(self, mock_cls):
        session = _mock_session(mock_cls)
        resp = MagicMock(status_code=200)
        resp.json.return_value = {"choices": [{"message": {"content": "Xin chào"}}]}
        session.post.return_value = resp
        backend = build_translation_backends()[PROVIDER_OPENAI]
        out = backend.translate(
            "Hi", "Vietnamese", "vi", api_key="k", model="gpt-4.1-mini"
        )
        self.assertEqual(out.text, "Xin chào")

    @patch("translator.requests.Session")
    def test_deepseek_ignores_reasoning_content(self, mock_cls):
        session = _mock_session(mock_cls)
        resp = MagicMock(status_code=200)
        resp.json.return_value = {
            "choices": [
                {
                    "message": {
                        "content": "Hi",
                        "reasoning_content": "thinking...",
                    }
                }
            ]
        }
        session.post.return_value = resp
        backend = build_translation_backends()[PROVIDER_DEEPSEEK]
        out = backend.translate("Hi", "English", "en", api_key="k", model="deepseek-flash")
        self.assertEqual(out.text, "Hi")
        self.assertNotIn("thinking", out.text)

    @patch("translator.requests.Session")
    def test_anthropic_messages_adapter(self, mock_cls):
        session = _mock_session(mock_cls)
        resp = MagicMock(status_code=200)
        resp.json.return_value = {
            "content": [{"type": "text", "text": "Bonjour"}],
        }
        session.post.return_value = resp
        backend = build_translation_backends()[PROVIDER_ANTHROPIC]
        out = backend.translate("Hi", "French", "fr", api_key="k", model="claude-sonnet-4-6")
        self.assertEqual(out.text, "Bonjour")

    @patch("translator.requests.Session")
    def test_gemini_native_adapter(self, mock_cls):
        session = _mock_session(mock_cls)
        resp = MagicMock(status_code=200)
        resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "Hola"}]}}]
        }
        session.post.return_value = resp
        backend = build_translation_backends()[PROVIDER_GEMINI]
        out = backend.translate("Hi", "Spanish", "es", api_key="k", model="gemini-flash-lite-latest")
        self.assertEqual(out.text, "Hola")

    @patch("translator.requests.Session")
    def test_openai_empty_raises_actionable(self, mock_cls):
        session = _mock_session(mock_cls)
        resp = MagicMock(status_code=200)
        resp.json.return_value = {"choices": [{"message": {"content": ""}}]}
        session.post.return_value = resp
        backend = build_translation_backends()[PROVIDER_OPENAI]
        with self.assertRaises(TranslationError) as ctx:
            backend.translate("Hi", "Vietnamese", "vi", api_key="k", model="bad-model")
        self.assertIn("Settings", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()