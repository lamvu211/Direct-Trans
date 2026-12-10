"""Build TranslationBackend instances from provider registry specs."""

from __future__ import annotations

from constants import PROVIDER_DEEPSEEK, PROVIDER_GROQ
from provider_registry import ProviderSpec, all_provider_specs
from translator import (
    CohereV2ChatTranslator,
    GeminiTranslator,
    GoogleFreeTranslator,
    GroqTranslator,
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
    if family == "cohere_v2":
        return CohereV2ChatTranslator(
            spec.display_name,
            spec.chat_completions_url(),
            default_model=spec.default_model,
        )
    if family == "openai_chat":
        return OpenAIChatTranslator(
            spec.id,
            spec.display_name,
            spec.chat_completions_url(),
            default_model=spec.default_model,
            ignore_reasoning_content=spec.id == PROVIDER_DEEPSEEK,
            disable_deepseek_thinking=spec.id == PROVIDER_DEEPSEEK,
        )
    raise ValueError(f"Unknown adapter family {family!r} for {spec.id}")