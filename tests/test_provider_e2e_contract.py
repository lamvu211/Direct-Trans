"""Mocked HTTP translate path — five provider IDs + Test-key path."""

from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

import requests

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from constants import (
    PROVIDER_COHERE,
    PROVIDER_DEEPSEEK,
    PROVIDER_GEMINI,
    PROVIDER_GOOGLE_FREE,
    PROVIDER_GROQ,
)
from provider_registry import all_provider_specs, get_provider_spec
from providers.adapters import build_translation_backends
from translation.parsed import parse_gemini_response
from translator import GroqTranslator, OpenAIChatTranslator, TranslationError


def _mock_session(mock_cls):
    session = MagicMock()
    mock_cls.return_value = session
    return session


def _mock_json_200(session, payload: dict | list) -> None:
    resp = MagicMock(status_code=200)
    resp.json.return_value = payload
    session.post.return_value = resp


def _mock_http_error(session, status_code: int, body: str) -> None:
    http_resp = MagicMock()
    http_resp.status_code = status_code
    http_resp.text = body

    def _raise() -> None:
        raise requests.exceptions.HTTPError(f"{status_code} Client Error", response=http_resp)

    http_resp.raise_for_status.side_effect = _raise
    session.post.return_value = http_resp


_OPENAI_CHAT_OK = {"choices": [{"message": {"content": "Xin chào"}}]}
_GEMINI_OK = {"candidates": [{"content": {"parts": [{"text": "Hola"}]}}]}
_GEMINI_THOUGHT = {
    "candidates": [
        {
            "content": {
                "parts": [
                    {"text": "SECRET_REASONING", "thought": True},
                    {"text": "Visible translation"},
                ]
            }
        }
    ]
}
_COHERE_OK = {
    "message": {
        "role": "assistant",
        "content": [{"type": "text", "text": "Xin chào"}],
    }
}
_GOOGLE_FREE_OK = [[["Xin chào", "Hello", None, None, 1]], None, "en"]

_SUCCESS_PAYLOADS: dict[str, dict | list] = {
    PROVIDER_GEMINI: _GEMINI_OK,
    PROVIDER_GROQ: _OPENAI_CHAT_OK,
    PROVIDER_COHERE: _COHERE_OK,
    PROVIDER_GOOGLE_FREE: _GOOGLE_FREE_OK,
    PROVIDER_DEEPSEEK: {
        "choices": [
            {
                "message": {
                    "content": "Hi",
                    "reasoning_content": "thinking...",
                }
            }
        ]
    },
}


class TestProviderRegistryBackends(unittest.TestCase):
    def test_registry_exposes_five_backends(self):
        backends = build_translation_backends()
        ids = {spec.id for spec in all_provider_specs()}
        self.assertEqual(len(ids), 5)
        self.assertEqual(set(backends.keys()), ids)


class TestProviderE2EContract(unittest.TestCase):
    @patch("translator.requests.Session")
    def test_all_five_providers_translate_success_mock(self, mock_cls):
        session = _mock_session(mock_cls)
        backends = build_translation_backends()
        for spec in all_provider_specs():
            with self.subTest(provider=spec.id):
                _mock_json_200(session, _SUCCESS_PAYLOADS[spec.id])
                backend = backends[spec.id]
                model = spec.default_model or "unused"
                kwargs = {"http_timeout": 5}
                if spec.needs_api_key:
                    kwargs["api_key"] = "test-key"
                    kwargs["model"] = model
                out = backend.translate("Hi", "Vietnamese", "vi", **kwargs)
                expected = "Hi" if spec.id == PROVIDER_DEEPSEEK else "Xin chào"
                if spec.id == PROVIDER_GEMINI:
                    expected = "Hola"
                self.assertEqual(out.text, expected)

    def test_gemini_parser_skips_thought_true_parts(self):
        parsed = parse_gemini_response(_GEMINI_THOUGHT)
        self.assertEqual(parsed.text, "Visible translation")
        self.assertNotIn("SECRET", parsed.text)

    @patch("translator.requests.Session")
    def test_gemini_adapter_skips_thought_parts(self, mock_cls):
        session = _mock_session(mock_cls)
        _mock_json_200(session, _GEMINI_THOUGHT)
        backend = build_translation_backends()[PROVIDER_GEMINI]
        out = backend.translate(
            "Hi", "Spanish", "es", api_key="k", model="gemini-flash-lite-latest"
        )
        self.assertEqual(out.text, "Visible translation")

    @patch("translator.requests.Session")
    def test_deepseek_ignores_reasoning_content_field(self, mock_cls):
        session = _mock_session(mock_cls)
        _mock_json_200(session, _SUCCESS_PAYLOADS[PROVIDER_DEEPSEEK])
        out = build_translation_backends()[PROVIDER_DEEPSEEK].translate(
            "Hi", "English", "en", api_key="k", model="deepseek-flash"
        )
        self.assertEqual(out.text, "Hi")
        self.assertNotIn("thinking", out.text)
        payload = session.post.call_args[1]["json"]
        self.assertEqual(payload.get("thinking"), {"type": "disabled"})

    @patch("translator.requests.Session")
    def test_groq_qwen3_disables_reasoning(self, mock_cls):
        session = _mock_session(mock_cls)
        _mock_json_200(session, _OPENAI_CHAT_OK)
        GroqTranslator().translate(
            "Hi", "Vietnamese", "vi", api_key="k", model="qwen/qwen3-32b"
        )
        payload = session.post.call_args[1]["json"]
        self.assertEqual(payload.get("reasoning_effort"), "none")

    @patch("translator.requests.Session")
    def test_groq_gpt_oss_omits_reasoning_effort(self, mock_cls):
        session = _mock_session(mock_cls)
        _mock_json_200(session, _OPENAI_CHAT_OK)
        GroqTranslator().translate(
            "Hi", "Vietnamese", "vi", api_key="k", model="openai/gpt-oss-120b"
        )
        payload = session.post.call_args[1]["json"]
        self.assertNotIn("reasoning_effort", payload)

    @patch("translator.requests.Session")
    def test_google_free_translate_mock(self, mock_cls):
        session = _mock_session(mock_cls)
        _mock_json_200(session, _GOOGLE_FREE_OK)
        out = build_translation_backends()[PROVIDER_GOOGLE_FREE].translate(
            "Hello", "Vietnamese", "vi"
        )
        self.assertEqual(out.text, "Xin chào")

    @patch("translator.requests.Session")
    def test_groq_404_model_unavailable_actionable(self, mock_cls):
        session = _mock_session(mock_cls)
        _mock_http_error(session, 404, '{"error":{"message":"model not found"}}')
        with self.assertRaises(TranslationError) as ctx:
            build_translation_backends()[PROVIDER_GROQ].translate(
                "Hi", "Vietnamese", "vi", api_key="k", model="missing-model"
            )
        self.assertEqual(ctx.exception.code, "HTTP_404")
        self.assertIn("Settings", str(ctx.exception))
        self.assertIn("Load models", str(ctx.exception))

    def test_missing_api_key_negative(self):
        backend = build_translation_backends()[PROVIDER_COHERE]
        with self.assertRaises(TranslationError) as ctx:
            backend.translate("Hi", "Vietnamese", "vi", api_key="", model="command-a-03-2025")
        self.assertEqual(ctx.exception.code, "NO_API_KEY")

    @patch("translator.requests.Session")
    def test_api_test_path_groq_positive(self, mock_cls):
        """Same backend.translate path ApiSection._test_key uses."""
        session = _mock_session(mock_cls)
        _mock_json_200(session, _OPENAI_CHAT_OK)
        spec = get_provider_spec(PROVIDER_GROQ)
        backend = build_translation_backends()[PROVIDER_GROQ]
        parsed = backend.translate(
            "Hi",
            "Vietnamese",
            "vi",
            api_key="gsk-test",
            model=spec.default_model,
            http_timeout=4.0,
        )
        self.assertTrue((parsed.text or "").strip())
        session.post.assert_called()

    @patch("translator.requests.Session")
    def test_cohere_translate_model_mock(self, mock_cls):
        session = _mock_session(mock_cls)
        _mock_json_200(session, _COHERE_OK)
        from constants import COHERE_TRANSLATE_MODEL

        out = build_translation_backends()[PROVIDER_COHERE].translate(
            "Hi",
            "Vietnamese",
            "vi",
            api_key="k",
            model=COHERE_TRANSLATE_MODEL,
        )
        self.assertEqual(out.text, "Xin chào")
        payload = session.post.call_args[1]["json"]
        self.assertEqual(payload.get("model"), COHERE_TRANSLATE_MODEL)
        self.assertNotIn("thinking", payload)



if __name__ == "__main__":
    unittest.main()