"""One-off Cohere model benchmark (API key via COHERE_API_KEY env). Not run in CI."""

from __future__ import annotations

import json
import os
import statistics
import sys
import time
from dataclasses import dataclass

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from constants import COHERE_DEFAULT_MODEL, PROVIDER_COHERE
from provider_registry import get_provider_spec
from providers.adapters import build_translation_backends
from translator import TranslationError, clean_model_output

TRANSLATE_MODEL = "command-a-translate-08-2025"
MODELS = (COHERE_DEFAULT_MODEL, TRANSLATE_MODEL)
RUNS = 3

CASES: list[tuple[str, str, str, str]] = [
    ("short1", "en", "Vietnamese", "Ms. Elena Park met Mr. James O'Connor at Café Monmartre in Paris."),
    ("short2", "en", "Vietnamese", "Dr. Sarah Müller fixed a bug in the PostgreSQL replica for ACME Corp."),
    ("short3", "en", "Vietnamese", "Send the invoice to Mr. Nguyen Van A before Friday, 5 PM GMT."),
    (
        "long1",
        "en",
        "Vietnamese",
        (
            "Dear team,\n\n"
            "Please review the Q3 rollout plan for our mobile app. We need to finalize the API contract, "
            "update the onboarding screens, and confirm load testing for the payment service. "
            "If blockers appear, email me by Thursday so we can adjust the sprint scope.\n\n"
            "Thanks,\nMr. David Chen"
        ),
    ),
    (
        "long2",
        "en",
        "Vietnamese",
        (
            "The museum guide explained that the painting was restored in 2018 after water damage. "
            "Visitors should keep one meter from the glass and avoid flash photography. "
            "Audio tours are available in English, French, and Japanese at the front desk."
        ),
    ),
    (
        "tech1",
        "en",
        "Vietnamese",
        "Enable TLS 1.3 on the ingress controller and rotate the Kubernetes service account tokens every 90 days.",
    ),
    (
        "tech2",
        "en",
        "Vietnamese",
        "The idempotent consumer retries dead-letter queue messages with exponential backoff capped at five minutes.",
    ),
    ("vi1", "vi", "English", "Công ty TNHH ABC cần hoàn tất báo cáo thuế quý IV trước ngày 31 tháng 12."),
    (
        "vi2",
        "vi",
        "English",
        "Anh Nam xin nghỉ phép ba ngày để chăm sóc gia đình; vui lòng chuyển ticket Jira sang chị Lan.",
    ),
]

JUNK_PREFIXES = (
    "văn bản:",
    "van ban:",
    "text:",
    "here is the translation:",
    "bản dịch:",
    "translation:",
)


@dataclass
class RunResult:
    latency_s: float
    raw: str
    cleaned: str
    quality: float
    notes: list[str]


def _score_output(source: str, target_lang: str, text: str, raw: str) -> tuple[float, list[str]]:
    notes: list[str] = []
    score = 6.0
    low = raw.strip().lower()
    for p in JUNK_PREFIXES:
        if low.startswith(p):
            score -= 1.5
            notes.append(f"junk_prefix:{p}")
            break
    if "<text>" in raw.lower() or "</text>" in raw.lower():
        score -= 1.0
        notes.append("text_tags")
    if any(tag in raw.lower() for tag in ("<thinking>", "redacted_thinking")):
        score -= 2.0
        notes.append("reasoning_leak")
    if target_lang.lower().startswith("vietnamese"):
        if not any(c in text for c in "ăâđêôơưáàảãạ"):
            notes.append("low_vn_diacritics")
            score -= 0.5
    else:
        if any(c in text for c in "ăâđêôơư"):
            notes.append("vn_chars_in_en")
            score -= 0.5
    if "dear team" in source.lower() and "dear team" not in text.lower() and "team" not in text.lower():
        score -= 1.0
        notes.append("long_structure")
    return max(0.0, min(6.0, score)), notes


def _translate(backend, model: str, text: str, target_name: str, target_code: str, api_key: str) -> RunResult:
    t0 = time.perf_counter()
    parsed = None
    for attempt in range(6):
        try:
            parsed = backend.translate(
                text,
                target_name,
                target_code,
                api_key=api_key,
                model=model,
                http_timeout=60,
            )
            break
        except TranslationError as e:
            if getattr(e, "code", None) == "HTTP_429" and attempt < 5:
                time.sleep(4.0 * (attempt + 1))
                t0 = time.perf_counter()
                continue
            raise
    assert parsed is not None
    latency = time.perf_counter() - t0
    cleaned = clean_model_output(parsed.text)
    q, notes = _score_output(text, target_name, cleaned, parsed.text)
    return RunResult(latency, parsed.text, cleaned, q, notes)


def main() -> int:
    api_key = os.environ.get("COHERE_API_KEY", "").strip()
    if not api_key:
        print("Set COHERE_API_KEY", file=sys.stderr)
        return 1

    backends = build_translation_backends()
    backend = backends[PROVIDER_COHERE]

    lang_code = {"Vietnamese": "vi", "English": "en"}
    summary: dict[str, dict] = {}

    for model in MODELS:
        # Trial keys: 20 req/min for all models.
        pause = 3.5
        model_lat: list[float] = []
        model_q: list[float] = []
        details = []
        for case_id, _src_lang, target_name, text in CASES:
            target_code = lang_code[target_name]
            lats: list[float] = []
            qs: list[float] = []
            last: RunResult | None = None
            for _ in range(RUNS):
                try:
                    last = _translate(backend, model, text, target_name, target_code, api_key)
                except TranslationError as e:
                    print(f"ERROR {model} {case_id}: {e}", file=sys.stderr)
                    return 2
                lats.append(last.latency_s)
                qs.append(last.quality)
                time.sleep(pause)
            med_lat = statistics.median(lats)
            med_q = statistics.median(qs)
            model_lat.append(med_lat)
            model_q.append(med_q)
            details.append(
                {
                    "id": case_id,
                    "median_latency_s": round(med_lat, 3),
                    "median_quality": round(med_q, 2),
                    "sample_cleaned": (last.cleaned if last else "")[:200],
                    "notes": last.notes if last else [],
                }
            )
        summary[model] = {
            "median_latency_overall_s": round(statistics.median(model_lat), 3),
            "mean_quality_overall": round(statistics.mean(model_q), 2),
            "cases": details,
        }

    _ = get_provider_spec(PROVIDER_COHERE)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())