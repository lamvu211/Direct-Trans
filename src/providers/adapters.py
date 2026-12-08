"""Build TranslationBackend instances from provider registry specs."""

from __future__ import annotations

from constants import PROVIDER_DEEPSEEK, PROVIDER_GROQ, PROVIDER_NVIDIA, PROVIDER_OPENROUTER
from provider_registry import ProviderSpec, all_provider_specs
from translator import (
    AnthropicMessagesTranslator,
    GeminiTranslator,
    GoogleFreeTranslator,
    GroqTranslator,
    NvidiaTranslator,
    OpenAIChatTranslator,
    TranslationBackend,
)


def build_translation_backends() -> dict[str, TranslationBackend]:
    backends: dict[str, TranslationBackend] = {}
    for spec in all_provider_specs():
        backends[spec.id] = _adapter_for_spec(spec)
    return backends


def _adapter_for_spec(spec: ProviderSpec) -> TranslationBackend:
    family = spec.adapter_family
    if family == "gemini_native":
        return GeminiTranslator()
    if family == "google_free":
        return GoogleFreeTranslator()
    if spec.id == PROVIDER_GROQ:
        return GroqTranslator()
    if spec.id == PROVIDER_NVIDIA:
        return NvidiaTranslator()
    if family == "anthropic_messages":
        return AnthropicMessagesTranslator(
            spec.display_name,
            spec.chat_completions_url(),
            default_model=spec.default_model,
        )
    if family == "openai_chat":
        extra = {}
        if spec.id == PROVIDER_OPENROUTER:
            extra = {"HTTP-Referer": "https://directtrans.app", "X-Title": "DirectTrans"}
        return OpenAIChatTranslator(
            spec.id,
            spec.display_name,
            spec.chat_completions_url(),
            default_model=spec.default_model,
            extra_headers=extra or None,
            ignore_reasoning_content=spec.id == PROVIDER_DEEPSEEK,
            reasoning_effort_models=spec.id in (PROVIDER_GROQ, PROVIDER_NVIDIA),
        )
    raise ValueError(f"Unknown adapter family {family!r} for {spec.id}")