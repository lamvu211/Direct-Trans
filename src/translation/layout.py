"""L5 line layout — plain text alignment without RTF."""

from __future__ import annotations

import re

from translation.parsed import ParsedTranslation, ParsedTranslationMeta

# Split on sentence punctuation + space, but not after numbered markers ("1. Item").
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。！？])(?<!\d\.)\s+")
# Keep each numbered item as its own chunk when a merged line contains "1. ... 2. ...".
_LIST_ITEM_SPLIT_RE = re.compile(r"\s+(?=\d{1,3}[.)]\s)")

_LAYOUT_HEAL_WARNING = (
    "Line count differed from source; applied sentence-aware line split."
)
_LAYOUT_MISMATCH_WARNING = (
    "Translated line count does not match source; layout may look uneven."
)


def _split_logical_lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _join_logical_lines(lines: list[str], original_text: str) -> str:
    if "\r\n" in original_text:
        return "\r\n".join(lines)
    return "\n".join(lines)


def split_into_sentences(text: str) -> list[str]:
    """Split merged prose into sentence-sized chunks (deterministic)."""
    stripped = text.strip()
    if not stripped:
        return []
    chunks: list[str] = []
    for sentence in _SENTENCE_SPLIT_RE.split(stripped):
        sentence = sentence.strip()
        if not sentence:
            continue
        for item in _LIST_ITEM_SPLIT_RE.split(sentence):
            item = item.strip()
            if item:
                chunks.append(item)
    return chunks


def _distribute_sentences_to_orig(orig: list[str], sentences: list[str]) -> list[str]:
    out: list[str] = []
    si = 0
    for line in orig:
        if not line.strip():
            out.append("")
            continue
        if si < len(sentences):
            out.append(sentences[si])
            si += 1
        else:
            out.append("")
    return out


def align_translated_line_structure_with_meta(
    original_text: str, translated_text: str
) -> tuple[str, bool]:
    """
    Align translated lines to original structure.
    Returns (aligned_text, layout_mismatch).
    """
    if not original_text:
        return translated_text, False

    orig = _split_logical_lines(original_text)
    trans = _split_logical_lines(translated_text)
    if len(orig) == len(trans):
        return translated_text, False

    orig_nonempty_count = sum(1 for line in orig if line.strip())
    trans_nonempty = [line for line in trans if line.strip()]

    # Heal model-merged paragraphs: 1 translated line → N source sentences.
    if len(trans_nonempty) == 1 and orig_nonempty_count > 1:
        sentences = split_into_sentences(trans_nonempty[0])
        if len(sentences) == orig_nonempty_count:
            healed = _distribute_sentences_to_orig(orig, sentences)
            return _join_logical_lines(healed, original_text), True

    if 0 < len(trans_nonempty) < orig_nonempty_count:
        merged = " ".join(trans_nonempty)
        sentences = split_into_sentences(merged)
        if len(sentences) == orig_nonempty_count:
            healed = _distribute_sentences_to_orig(orig, sentences)
            return _join_logical_lines(healed, original_text), True

    # Legacy 1:1 nonempty mapping (blank lines from source preserved).
    out: list[str] = []
    ti = 0
    for line in orig:
        if not line.strip():
            out.append("")
            continue
        if ti < len(trans_nonempty):
            out.append(trans_nonempty[ti])
            ti += 1
        else:
            out.append("")

    layout_mismatch = True
    if ti < len(trans_nonempty):
        for j in range(len(out) - 1, -1, -1):
            if out[j]:
                out[j] = out[j] + "\n" + "\n".join(trans_nonempty[ti:])
                break
        else:
            out.append("\n".join(trans_nonempty[ti:]))

    return _join_logical_lines(out, original_text), layout_mismatch


def apply_line_layout(
    original_text: str, parsed: ParsedTranslation
) -> ParsedTranslation:
    """Run L5 on parsed translation text; update meta.layout_mismatch."""
    aligned, mismatch = align_translated_line_structure_with_meta(
        original_text, parsed.text
    )
    warnings = list(parsed.warnings)
    if mismatch:
        if any(_LAYOUT_HEAL_WARNING in w for w in warnings):
            pass
        elif len(_split_logical_lines(original_text)) != len(
            _split_logical_lines(parsed.text)
        ):
            if split_into_sentences(parsed.text.replace("\n", " ").strip()):
                warnings.append(_LAYOUT_HEAL_WARNING)
            else:
                warnings.append(_LAYOUT_MISMATCH_WARNING)
    meta = ParsedTranslationMeta(
        finish_reason=parsed.meta.finish_reason,
        truncated=parsed.meta.truncated,
        blocked=parsed.meta.blocked,
        refusal=parsed.meta.refusal,
        empty=parsed.meta.empty,
        layout_mismatch=mismatch or parsed.meta.layout_mismatch,
    )
    return ParsedTranslation(text=aligned, warnings=warnings, meta=meta)


def finalize_translation_output(
    original_text: str,
    *,
    text: str,
    provider: str,
    truncated: bool = False,
    warnings: tuple[str, ...] = (),
    preserve_excel_layout: bool = False,
) -> tuple[str, bool, bool, tuple[str, ...]]:
    """
    Apply L5 (or Excel coerce). Returns
    (display_text, truncated, layout_mismatch, warnings).
    """
    if preserve_excel_layout:
        from clipboard_util import ClipboardUtil

        return (
            ClipboardUtil.coerce_excel_paste_text(text, original_text),
            truncated,
            False,
            warnings,
        )

    parsed = ParsedTranslation(
        text=text,
        warnings=list(warnings),
        meta=ParsedTranslationMeta(truncated=truncated),
    )
    laid_out = apply_line_layout(original_text, parsed)
    return (
        laid_out.text,
        laid_out.meta.truncated,
        laid_out.meta.layout_mismatch,
        tuple(laid_out.warnings),
    )