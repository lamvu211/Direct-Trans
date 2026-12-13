"""Helpers to keep API keys and auth material out of logs."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_SENSITIVE_URL_RE = re.compile(r"([?&]key=)[^&\s\"']+", re.IGNORECASE)
_BEARER_RE = re.compile(r"(Bearer\s+)[^\s\"']+", re.IGNORECASE)
_X_API_KEY_RE = re.compile(
    r"((?:x-api-key|api[_-]?key)['\"]?\s*[:=]\s*)[^\s,\"'}\]]+",
    re.IGNORECASE,
)
_DPAPI_STORED_RE = re.compile(r"\b(dpapi:|b64:)[a-fA-F0-9+/=]+\b")

_HEADER_NAMES = frozenset(
    {
        "authorization",
        "x-api-key",
        "api-key",
        "apikey",
    }
)


def mask_secret(value: str | None, *, keep_tail: int = 0) -> str:
    if not value:
        return ""
    if keep_tail <= 0 or len(value) <= keep_tail:
        return "***"
    return f"***{value[-keep_tail:]}"


def scrub_secrets(text: str) -> str:
    """Redact common secret patterns from arbitrary log strings."""
    if not text:
        return text
    message = str(text)
    message = _SENSITIVE_URL_RE.sub(r"\1***", message)
    message = _BEARER_RE.sub(r"\1***", message)
    message = _X_API_KEY_RE.sub(r"\1***", message)
    message = _DPAPI_STORED_RE.sub("***", message)
    return message


def mask_headers(headers: Mapping[str, str] | None) -> dict[str, str]:
    if not headers:
        return {}
    masked: dict[str, str] = {}
    for key, value in headers.items():
        if key.lower() in _HEADER_NAMES:
            masked[key] = mask_secret(value)
        else:
            masked[key] = value
    return masked


def mask_api_keys_mapping(keys: Mapping[str, Any] | None) -> dict[str, str]:
    if not keys:
        return {}
    out: dict[str, str] = {}
    for provider, stored in keys.items():
        if isinstance(stored, str) and stored:
            out[str(provider)] = mask_secret(stored, keep_tail=4)
        else:
            out[str(provider)] = ""
    return out


def format_exception_for_log(exc: BaseException) -> str:
    return scrub_secrets(str(exc))