"""
provider_registry.py — v3.0.0 translation provider metadata (10 rows E2E).
Endpoints are desktop-client internal; never expose in user-facing strings.
"""

from __future__ import annotations

from dataclasses import dataclass
from constants import (
    DEFAULT_GEMINI_MODEL,
    NVIDIA_DEFAULT_MODEL,
    PROVIDER_ANTHROPIC,
    PROVIDER_DEEPSEEK,
    PROVIDER_GEMINI,
    PROVIDER_GOOGLE_FREE,
    PROVIDER_GROQ,
    PROVIDER_MISTRAL,
    PROVIDER_NVIDIA,
    PROVIDER_OPENAI,
    PROVIDER_OPENROUTER,
    PROVIDER_TOGETHER,
)


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    display_name: str
    adapter_family: str  # gemini_native | openai_chat | anthropic_messages | google_free
    endpoint_base: str
    default_model: str
    needs_api_key: bool
    get_api_key_url: str | None
    protocol_doc_url: str
    models_list_strategy: str  # remote_catalog | fixed_list
    chat_completions_path: str = "/chat/completions"

    def chat_completions_url(self) -> str:
        base = self.endpoint_base.rstrip("/")
        path = self.chat_completions_path.lstrip("/")
        return f"{base}/{path}"


def _openai_row(
    pid: str,
    display_name: str,
    endpoint_base: str,
    default_model: str,
    key_url: str,
    doc_url: str,
    *,
    chat_path: str = "/chat/completions",
) -> ProviderSpec:
    return ProviderSpec(
        id=pid,
        display_name=display_name,
        adapter_family="openai_chat",
        endpoint_base=endpoint_base,
        default_model=default_model,
        needs_api_key=True,
        get_api_key_url=key_url,
        protocol_doc_url=doc_url,
        models_list_strategy="remote_catalog",
        chat_completions_path=chat_path,
    )


PROVIDER_REGISTRY: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        id=PROVIDER_GEMINI,
        display_name="Gemini",
        adapter_family="gemini_native",
        endpoint_base="https://generativelanguage.googleapis.com",
        default_model=DEFAULT_GEMINI_MODEL,
        needs_api_key=True,
        get_api_key_url="https://aistudio.google.com/app/apikey",
        protocol_doc_url="https://ai.google.dev/gemini-api/docs",
        models_list_strategy="remote_catalog",
    ),
    _openai_row(
        PROVIDER_GROQ,
        "GroqCloud",
        "https://api.groq.com/openai/v1",
        "openai/gpt-oss-120b",
        "https://console.groq.com/keys",
        "https://console.groq.com/docs/openai",
    ),
    _openai_row(
        PROVIDER_NVIDIA,
        "NVIDIA NIM",
        "https://integrate.api.nvidia.com/v1",
        NVIDIA_DEFAULT_MODEL,
        "https://build.nvidia.com/settings/api-keys",
        "https://docs.api.nvidia.com/",
    ),
    ProviderSpec(
        id=PROVIDER_GOOGLE_FREE,
        display_name="Google Free",
        adapter_family="google_free",
        endpoint_base="https://translate.googleapis.com",
        default_model="",
        needs_api_key=False,
        get_api_key_url=None,
        protocol_doc_url="https://cloud.google.com/translate/docs",
        models_list_strategy="fixed_list",
    ),
    _openai_row(
        PROVIDER_OPENAI,
        "OpenAI",
        "https://api.openai.com/v1",
        "gpt-4.1-mini",
        "https://platform.openai.com/api-keys",
        "https://platform.openai.com/docs/models",
    ),
    ProviderSpec(
        id=PROVIDER_ANTHROPIC,
        display_name="Anthropic",
        adapter_family="anthropic_messages",
        endpoint_base="https://api.anthropic.com/v1",
        default_model="claude-sonnet-4-6",
        needs_api_key=True,
        get_api_key_url="https://console.anthropic.com/settings/keys",
        protocol_doc_url="https://docs.anthropic.com/en/api/messages",
        models_list_strategy="remote_catalog",
        chat_completions_path="/messages",
    ),
    _openai_row(
        PROVIDER_DEEPSEEK,
        "DeepSeek",
        "https://api.deepseek.com",
        "deepseek-flash",
        "https://platform.deepseek.com/api_keys",
        "https://api-docs.deepseek.com/",
    ),
    _openai_row(
        PROVIDER_OPENROUTER,
        "OpenRouter",
        "https://openrouter.ai/api/v1",
        "meta-llama/llama-3.3-70b-instruct",
        "https://openrouter.ai/keys",
        "https://openrouter.ai/docs/api-reference/overview",
    ),
    _openai_row(
        PROVIDER_MISTRAL,
        "Mistral",
        "https://api.mistral.ai/v1",
        "mistral-small-latest",
        "https://console.mistral.ai/api-keys/",
        "https://docs.mistral.ai/getting-started/models/models_overview/",
    ),
    _openai_row(
        PROVIDER_TOGETHER,
        "Together AI",
        "https://api.together.ai/v1",
        "meta-llama/Llama-3.3-70B-Instruct-Turbo",
        "https://api.together.ai/settings/api-keys",
        "https://docs.together.ai/reference/chat-completions",
    ),
)

_REGISTRY_BY_ID: dict[str, ProviderSpec] = {s.id: s for s in PROVIDER_REGISTRY}


def all_provider_specs() -> tuple[ProviderSpec, ...]:
    return PROVIDER_REGISTRY


def get_provider_spec(provider_id: str) -> ProviderSpec | None:
    return _REGISTRY_BY_ID.get(provider_id)


def provider_ids() -> tuple[str, ...]:
    return tuple(s.id for s in PROVIDER_REGISTRY)


def providers_needing_api_key() -> tuple[str, ...]:
    return tuple(s.id for s in PROVIDER_REGISTRY if s.needs_api_key)


def user_visible_repr(spec: ProviderSpec) -> str:
    """Repr safe for UI tests — must not contain endpoint host."""
    return f"ProviderSpec(id={spec.id!r}, display_name={spec.display_name!r})"