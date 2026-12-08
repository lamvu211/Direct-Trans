"""Remote model catalog fetchers for provider-registry Settings UI."""

from __future__ import annotations

import logging

import requests

from constants import PROVIDER_GEMINI, PROVIDER_NVIDIA
from nvidia_models import list_nvidia_model_choices
from provider_registry import ProviderSpec, get_provider_spec

logger = logging.getLogger(__name__)


def list_remote_models(provider_id: str, api_key: str, *, timeout: float = 10) -> list[str]:
    spec = get_provider_spec(provider_id)
    if not spec:
        return []
    if spec.models_list_strategy == "fixed_list":
        if provider_id == PROVIDER_NVIDIA:
            return list_nvidia_model_choices()
        return [spec.default_model] if spec.default_model else []
    if not api_key:
        return []
    if spec.adapter_family == "gemini_native":
        return _gemini_models(api_key, timeout=timeout)
    if spec.adapter_family == "anthropic_messages":
        return _anthropic_models(api_key, timeout=timeout)
    if spec.adapter_family == "openai_chat":
        return _openai_compatible_models(spec, api_key, timeout=timeout)
    return []


def _gemini_models(api_key: str, *, timeout: float) -> list[str]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
    resp = requests.get(url, timeout=timeout)
    if resp.status_code != 200:
        return []
    return [
        m["name"].replace("models/", "")
        for m in resp.json().get("models", [])
        if "generateContent" in m.get("supportedGenerationMethods", [])
    ]


def _anthropic_models(api_key: str, *, timeout: float) -> list[str]:
    resp = requests.get(
        "https://api.anthropic.com/v1/models",
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
        timeout=timeout,
    )
    if resp.status_code != 200:
        return []
    data = resp.json()
    items = data.get("data") or data.get("models") or []
    out: list[str] = []
    for item in items:
        if isinstance(item, dict):
            mid = item.get("id") or item.get("name")
            if mid:
                out.append(str(mid))
        elif isinstance(item, str):
            out.append(item)
    return out


def _openai_compatible_models(spec: ProviderSpec, api_key: str, *, timeout: float) -> list[str]:
    base = spec.endpoint_base.rstrip("/")
    url = f"{base}/models"
    headers = {"Authorization": f"Bearer {api_key}", "User-Agent": "DirectTrans/3.0"}
    if spec.id == "openrouter":
        headers["HTTP-Referer"] = "https://directtrans.app"
        headers["X-Title"] = "DirectTrans"
    resp = requests.get(url, headers=headers, timeout=timeout)
    if resp.status_code != 200:
        logger.debug("Model list failed for %s: %s", spec.id, resp.status_code)
        return []
    payload = resp.json()
    rows = payload.get("data") or payload.get("models") or []
    ids: list[str] = []
    for row in rows:
        if isinstance(row, dict):
            mid = row.get("id") or row.get("name")
            if mid:
                ids.append(str(mid))
    return ids