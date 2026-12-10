"""L3 content parse boundary — structured ParsedTranslation only."""

from __future__ import annotations

from dataclasses import dataclass, field, replace


_TRUNCATED_FINISH_REASONS = frozenset(
    {
        "length",
        "max_tokens",
        "model_context_window_exceeded",
    }
)


@dataclass
class ParsedTranslationMeta:
    finish_reason: str | None = None
    truncated: bool = False
    blocked: bool = False
    refusal: bool = False
    empty: bool = False
    layout_mismatch: bool = False


@dataclass
class ParsedTranslation:
    text: str
    warnings: list[str] = field(default_factory=list)
    meta: ParsedTranslationMeta = field(default_factory=ParsedTranslationMeta)


def _is_truncated_finish(reason: str | None) -> bool:
    if not reason:
        return False
    return reason.lower() in _TRUNCATED_FINISH_REASONS


def _empty_meta() -> ParsedTranslationMeta:
    return ParsedTranslationMeta(empty=True)


def parse_openai_chat_completion(
    data: dict,
    provider_label: str,
    *,
    ignore_reasoning_content: bool = False,
) -> ParsedTranslation:
    """Parse OpenAI-compatible chat/completions JSON into ParsedTranslation."""
    from translator import TranslationError

    choices = data.get("choices") or []
    if not choices:
        raise TranslationError(f"{provider_label} did not return a translation.")

    choice = choices[0]
    finish = choice.get("finish_reason")
    finish_lower = (finish or "").lower()

    if finish_lower == "content_filter":
        return ParsedTranslation(
            text="",
            meta=ParsedTranslationMeta(
                finish_reason=finish,
                blocked=True,
                refusal=True,
            ),
        )

    message = choice.get("message") or {}
    if ignore_reasoning_content:
        message.get("reasoning_content")  # intentionally discarded (DeepSeek)

    content = (message.get("content") or "").strip()
    truncated = _is_truncated_finish(finish)

    if not content:
        if truncated:
            return ParsedTranslation(
                text="",
                meta=ParsedTranslationMeta(
                    finish_reason=finish,
                    truncated=True,
                    empty=True,
                ),
            )
        model_hint = ""
        if truncated:
            model_hint = " Response may be truncated; try a shorter selection."
        raise TranslationError(
            f"{provider_label} returned an empty translation.{model_hint} "
            "Check the model name in Settings or use Load models.",
            code="PARSE",
        )

    return ParsedTranslation(
        text=content,
        meta=ParsedTranslationMeta(
            finish_reason=finish,
            truncated=truncated,
            empty=False,
        ),
    )


def parse_cohere_v2_chat(data: dict, provider_label: str) -> ParsedTranslation:
    from translator import TranslationError

    message = data.get("message") or {}
    content = message.get("content") or []
    chunks: list[str] = []
    for block in content:
        if isinstance(block, dict) and block.get("type") == "text":
            text_part = (block.get("text") or "").strip()
            if text_part:
                chunks.append(text_part)
    text = "".join(chunks).strip()
    finish = data.get("finish_reason")
    truncated = _is_truncated_finish(finish)
    if not text:
        raise TranslationError(
            f"{provider_label} returned an empty translation. "
            "Check the model name in Settings.",
            code="PARSE",
        )
    return ParsedTranslation(
        text=text,
        meta=ParsedTranslationMeta(
            finish_reason=finish,
            truncated=truncated,
            empty=False,
        ),
    )


def parse_anthropic_messages(data: dict, provider_label: str) -> ParsedTranslation:
    from translator import TranslationError

    stop_reason = data.get("stop_reason")
    blocks = data.get("content") or []
    chunks = [
        block.get("text", "")
        for block in blocks
        if isinstance(block, dict) and block.get("type") == "text" and block.get("text")
    ]
    text = "".join(chunks).strip()
    truncated = _is_truncated_finish(stop_reason)
    refusal = (stop_reason or "").lower() in {"end_turn"} and not text and False
    if not text:
        if truncated:
            return ParsedTranslation(
                text="",
                meta=ParsedTranslationMeta(
                    finish_reason=stop_reason,
                    truncated=True,
                    empty=True,
                ),
            )
        raise TranslationError(f"{provider_label} returned an empty translation.")
    return ParsedTranslation(
        text=text,
        meta=ParsedTranslationMeta(
            finish_reason=stop_reason,
            truncated=truncated,
            empty=False,
        ),
    )


def _gemini_part_is_thought(part: dict) -> bool:
    """Skip Gemini thought/reasoning parts (thought: true) from user-visible text."""
    if not isinstance(part, dict):
        return True
    thought = part.get("thought")
    if thought is True:
        return True
    if isinstance(thought, str) and thought.strip().lower() in ("true", "1", "yes"):
        return True
    return False


def parse_gemini_response(data: dict) -> ParsedTranslation:
    feedback = data.get("promptFeedback") or {}
    block_reason = feedback.get("blockReason")
    if block_reason:
        return ParsedTranslation(
            text="",
            meta=ParsedTranslationMeta(blocked=True, refusal=True),
        )

    candidates = data.get("candidates") or []
    if not candidates:
        return ParsedTranslation(
            text="",
            meta=ParsedTranslationMeta(blocked=True, empty=True),
        )

    candidate = candidates[0]
    finish = candidate.get("finishReason") or ""
    finish_upper = finish.upper()
    if finish_upper in ("SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT"):
        return ParsedTranslation(
            text="",
            meta=ParsedTranslationMeta(
                finish_reason=finish,
                blocked=True,
                refusal=True,
            ),
        )

    content = candidate.get("content") or {}
    parts = content.get("parts") or []
    chunks = [
        part.get("text", "")
        for part in parts
        if isinstance(part, dict)
        and part.get("text")
        and not _gemini_part_is_thought(part)
    ]
    text = "".join(chunks).strip()
    truncated = _is_truncated_finish(finish) or finish_upper == "MAX_TOKENS"
    if not text:
        from translator import TranslationError

        if truncated:
            return ParsedTranslation(
                text="",
                meta=ParsedTranslationMeta(
                    finish_reason=finish,
                    truncated=True,
                    empty=True,
                ),
            )
        raise TranslationError("Gemini returned an empty translation.")
    return ParsedTranslation(
        text=text,
        meta=ParsedTranslationMeta(
            finish_reason=finish,
            truncated=truncated,
            empty=False,
        ),
    )


def parse_simple_text(text: str) -> ParsedTranslation:
    """Plain text boundary (e.g. Google Free) — no transport metadata."""
    stripped = (text or "").strip()
    if not stripped:
        return ParsedTranslation(text="", meta=_empty_meta())
    return ParsedTranslation(text=stripped, meta=ParsedTranslationMeta(empty=False))


def clean_parsed(parsed: ParsedTranslation) -> ParsedTranslation:
    """L4 — strip reasoning/thinking tags from user-visible text."""
    from translator import clean_model_output

    cleaned = clean_model_output(parsed.text)
    empty = not (cleaned or "").strip()
    meta = replace(
        parsed.meta,
        empty=empty or parsed.meta.empty,
    )
    return ParsedTranslation(text=cleaned or "", warnings=list(parsed.warnings), meta=meta)


def require_non_empty(parsed: ParsedTranslation, provider_label: str) -> ParsedTranslation:
    """Raise TranslationError(EMPTY) for blocked/empty parsed responses."""
    from translator import TranslationError

    if parsed.meta.blocked or parsed.meta.refusal:
        raise TranslationError(
            f"{provider_label} blocked this text. Try different wording or another provider.",
            code="BLOCKED",
        )
    if parsed.meta.empty or not parsed.text.strip():
        hint = ""
        if parsed.meta.truncated:
            hint = " Response may be truncated; try a shorter selection."
        raise TranslationError(
            f"{provider_label} returned an empty translation.{hint} "
            "Check the model name in Settings or use Load models.",
            code="EMPTY" if parsed.meta.empty else "PARSE",
        )
    return parsed