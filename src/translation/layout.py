"""L5 line layout — plain text alignment without RTF."""

from __future__ import annotations

import re

from translation.parsed import ParsedTranslation, ParsedTranslationMeta

# Split on sentence punctuation + space, but not after numbered markers ("1. Item").
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。！？])(?<!\d\.)\s+")
# Keep each numbered item as its own chunk when a merged line contains "1. ... 2. ...".
_LIST_ITEM_SPLIT_RE = re.compile(r"\s+(?=\d{1,3}[.)]\s)")
_NUMBERED_LIST_LINE_RE = re.compile(r"^(?P<num>\d{1,3})[.)]\s+")
_ORIG_LINE_CONTINUATION_RE = re.compile(r"[,，、]$")
_POSTFIX_TAIL_RE = re.compile(
    r"\s+("
    r"Trân trọng\.?"
    r"|That is all\.?"
    r"|Best regards,?\.?"
    r"|Sincerely,?\.?"
    r"|Regards,?\.?"
    r")\s*$",
    re.IGNORECASE,
)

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


def _numbered_list_line_indices(lines: list[str]) -> list[int]:
    """Indices of a leading 1..N numbered list block (at least two items)."""
    indices: list[int] = []
    expected = 1
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            if indices:
                break
            continue
        match = _NUMBERED_LIST_LINE_RE.match(stripped)
        if not match:
            if indices:
                break
            continue
        num = int(match.group("num"))
        if num == expected:
            indices.append(i)
            expected += 1
        elif num == 1 and not indices:
            indices = [i]
            expected = 2
        else:
            break
    return indices if len(indices) >= 2 else []


def _trans_nonempty_numbered_items(trans_nonempty: list[str]) -> list[str]:
    return [
        line
        for line in trans_nonempty
        if _NUMBERED_LIST_LINE_RE.match(line.strip())
    ]


def _looks_like_postfix_closing(sentence: str) -> bool:
    s = sentence.strip()
    if not s or len(s) > 80:
        return False
    if _NUMBERED_LIST_LINE_RE.match(s):
        return False
    return bool(re.search(r"[.!?。！？]$", s))


def _split_merged_postfix_from_numbered_line(
    numbered_line: str, *, expect_postfix: bool
) -> tuple[str, str | None]:
    """When the model appends the closing line to the last list item, peel it off."""
    if not expect_postfix:
        return numbered_line, None
    stripped = numbered_line.strip()
    match = _NUMBERED_LIST_LINE_RE.match(stripped)
    if not match:
        return numbered_line, None
    prefix = stripped[: match.end()]
    body = stripped[match.end() :].strip()
    if not body:
        return numbered_line, None

    tail = _POSTFIX_TAIL_RE.search(body)
    if tail:
        item_part = body[: tail.start()].rstrip()
        if item_part:
            return f"{prefix}{item_part}".rstrip(), tail.group(1).strip()

    sentences = split_into_sentences(body)
    if len(sentences) >= 2 and _looks_like_postfix_closing(sentences[-1]):
        item_part = " ".join(sentences[:-1]).strip()
        if item_part:
            return f"{prefix}{item_part}".rstrip(), sentences[-1].strip()
    return numbered_line, None


def _group_soft_wrapped_orig_lines(
    orig: list[str], orig_indices: list[int]
) -> list[list[int]]:
    """Treat comma-wrapped source lines as one logical line for mapping."""
    if not orig_indices:
        return []
    groups: list[list[int]] = []
    i = 0
    while i < len(orig_indices):
        group = [orig_indices[i]]
        while i + 1 < len(orig_indices):
            cur = orig[orig_indices[i]].rstrip()
            if _ORIG_LINE_CONTINUATION_RE.search(cur):
                i += 1
                group.append(orig_indices[i])
            else:
                break
        groups.append(group)
        i += 1
    return groups


def _place_trans_lines_on_orig_slots(
    out: list[str],
    slot_groups: list[list[int]],
    trans_lines: list[str],
    orig: list[str],
) -> bool:
    if not slot_groups:
        return not trans_lines
    if len(trans_lines) == len(slot_groups):
        for group, tline in zip(slot_groups, trans_lines):
            if len(group) == 1:
                out[group[0]] = tline
                continue
            sentences = split_into_sentences(tline.strip())
            if len(sentences) == len(group):
                for idx, sentence in zip(group, sentences):
                    out[idx] = sentence
            else:
                _assign_trans_line_to_group(out, group, tline)
        return True
    flat_idx = [i for group in slot_groups for i in group]
    if len(trans_lines) == len(flat_idx):
        for idx, tline in zip(flat_idx, trans_lines):
            out[idx] = tline
        return True
    sentences = split_into_sentences(" ".join(trans_lines))
    flat_lines = [orig[i] for i in flat_idx]
    if len(sentences) == len(flat_lines):
        filled = _distribute_sentences_to_orig(flat_lines, sentences)
        for idx, tline in zip(flat_idx, filled):
            out[idx] = tline
        return True
    return False


def _assign_trans_line_to_group(out: list[str], group: list[int], tline: str) -> None:
    if len(group) == 1:
        out[group[0]] = tline
        return
    sentences = split_into_sentences(tline.strip())
    if len(sentences) == len(group):
        for idx, sentence in zip(group, sentences):
            out[idx] = sentence
        return
    if len(sentences) > len(group):
        for idx, sentence in zip(group[:-1], sentences[: len(group) - 1]):
            out[idx] = sentence
        out[group[-1]] = " ".join(sentences[len(group) - 1 :])
        return
    if len(group) == 2 and len(sentences) == 1:
        split_at = re.search(r"[.!?。！？]\s+", tline)
        if split_at:
            out[group[0]] = tline[: split_at.end()].rstrip()
            out[group[1]] = tline[split_at.end() :].strip()
            return
    out[group[0]] = tline


def _flexible_place_trans_on_orig_region(
    out: list[str],
    orig: list[str],
    orig_indices: list[int],
    trans_lines: list[str],
) -> None:
    """Map translated header/footer lines onto fixed original slots (count may differ)."""
    if not orig_indices or not trans_lines:
        return
    groups = _group_soft_wrapped_orig_lines(orig, orig_indices)
    flat_idx = [i for group in groups for i in group]

    if len(trans_lines) == len(groups):
        for group, tline in zip(groups, trans_lines):
            _assign_trans_line_to_group(out, group, tline)
        return

    if len(trans_lines) == len(flat_idx):
        for idx, tline in zip(flat_idx, trans_lines):
            out[idx] = tline
        return

    sentences = split_into_sentences(" ".join(trans_lines))
    if len(sentences) == len(flat_idx):
        for idx, sentence in zip(flat_idx, sentences):
            out[idx] = sentence
        return
    if len(sentences) == len(groups):
        for group, sentence in zip(groups, sentences):
            _assign_trans_line_to_group(out, group, sentence)
        return

    if len(trans_lines) > len(flat_idx):
        packed = list(trans_lines)
        while len(packed) > len(flat_idx):
            packed[-2] = f"{packed[-2]} {packed[-1]}".strip()
            packed.pop()
        for idx, tline in zip(flat_idx, packed):
            out[idx] = tline
        return

    if len(trans_lines) > len(groups):
        for gi in range(len(groups) - 1):
            _assign_trans_line_to_group(out, groups[gi], trans_lines[gi])
        _assign_trans_line_to_group(
            out, groups[-1], " ".join(trans_lines[len(groups) - 1 :])
        )
        return

    for gi, tline in enumerate(trans_lines):
        if gi < len(groups):
            _assign_trans_line_to_group(out, groups[gi], tline)


def _try_align_numbered_list_anchors(
    orig: list[str], trans_nonempty: list[str]
) -> list[str] | None:
    """
    Map translated text onto original line slots when both share a 1..N list block.
    Fixes blank-line drift when the model merges header lines but keeps list items.
    """
    list_orig_idx = _numbered_list_line_indices(orig)
    if not list_orig_idx:
        return None

    trans_list = list(_trans_nonempty_numbered_items(trans_nonempty))
    if len(trans_list) != len(list_orig_idx):
        return None

    for orig_i, tline in zip(list_orig_idx, trans_list):
        om = _NUMBERED_LIST_LINE_RE.match(orig[orig_i].strip())
        tm = _NUMBERED_LIST_LINE_RE.match(tline.strip())
        if not om or not tm or om.group("num") != tm.group("num"):
            return None

    first_list = list_orig_idx[0]
    last_list = list_orig_idx[-1]
    prefix_orig_idx = [i for i in range(first_list) if orig[i].strip()]
    postfix_orig_idx = [i for i in range(last_list + 1, len(orig)) if orig[i].strip()]

    list_start_t = trans_nonempty.index(trans_list[0])
    list_end_t = trans_nonempty.index(trans_list[-1]) + 1
    prefix_trans = trans_nonempty[:list_start_t]
    postfix_trans = trans_nonempty[list_end_t:]

    if postfix_orig_idx and not postfix_trans:
        trimmed_last, closing = _split_merged_postfix_from_numbered_line(
            trans_list[-1], expect_postfix=True
        )
        if closing:
            trans_list[-1] = trimmed_last
            postfix_trans = [closing]

    out: list[str] = [""] * len(orig)

    for oi, tline in zip(list_orig_idx, trans_list):
        out[oi] = tline

    _flexible_place_trans_on_orig_region(out, orig, prefix_orig_idx, prefix_trans)
    _flexible_place_trans_on_orig_region(out, orig, postfix_orig_idx, postfix_trans)

    return out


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
    trans_nonempty = [line for line in trans if line.strip()]

    if _numbered_list_line_indices(orig):
        anchored = _try_align_numbered_list_anchors(orig, trans_nonempty)
        if anchored is not None:
            aligned = _join_logical_lines(anchored, original_text)
            if aligned != translated_text:
                return aligned, True

    if len(orig) == len(trans):
        return translated_text, False

    orig_nonempty_count = sum(1 for line in orig if line.strip())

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

    anchored = _try_align_numbered_list_anchors(orig, trans_nonempty)
    if anchored is not None:
        return _join_logical_lines(anchored, original_text), True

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