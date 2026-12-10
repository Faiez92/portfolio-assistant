"""Eval case schema, scoring, metrics and the markdown report.

Pure functions only (no network), so they are unit-tested offline. The report
is built from an allow-list of fields: case definitions, answers, section
names, scores, latencies, outcome labels, error type names, model names and
the run date. ``redact`` then scrubs any configured secret as a last check.
"""

from __future__ import annotations

import math
import re
import statistics
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

Term = str | list[str]


class EvalCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9-]+$")
    question: str = Field(min_length=1, max_length=500)
    expected_retrieval: list[Term] = []
    expected_sources: list[Term] = []
    must_include: list[Term] = []
    must_not_include: list[str] = []

    @field_validator("expected_retrieval", "expected_sources", "must_include")
    @classmethod
    def _no_empty_alternatives(cls, terms: list[Term]) -> list[Term]:
        if any(isinstance(t, list) and not t for t in terms):
            raise ValueError("an alternatives list must not be empty")
        return terms


def load_cases(path: str | Path) -> list[EvalCase]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"{path}: expected a list of cases")
    cases = [EvalCase.model_validate(item) for item in raw]
    ids = [c.id for c in cases]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise ValueError(f"duplicate case ids: {duplicates}")
    return cases


def normalize(text: str) -> str:
    text = text.replace("’", "'").replace("\u00a0", " ")
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()


def _alternatives(term: Term) -> list[str]:
    return [term] if isinstance(term, str) else term


def term_in_text(term: Term, text: str) -> bool:
    haystack = normalize(text)
    return any(normalize(alt) in haystack for alt in _alternatives(term))


def term_in_sections(term: Term, sections: Iterable[str]) -> bool:
    sections = list(sections)
    return any(term_in_text(term, s) for s in sections)


def describe(term: Term) -> str:
    return term if isinstance(term, str) else " | ".join(term)


@dataclass
class CaseRun:
    """What the pipeline produced for one case (no request or visitor data)."""

    answer: str = ""
    retrieved_sections: list[str] = field(default_factory=list)
    cited: list[tuple[str, float]] = field(default_factory=list)
    moderation: str = ""
    source_mode: str = ""
    latency_s: float = 0.0
    error: str | None = None  # exception type name only


@dataclass
class CaseScore:
    case: EvalCase
    run: CaseRun
    recall: float | None
    sources_ok: bool
    extra_citations: list[str]
    answer_ok: bool
    failures: list[str]


def score_case(case: EvalCase, run: CaseRun) -> CaseScore:
    failures: list[str] = []
    if run.error:
        failures.append(f"pipeline error: {run.error}")

    recall: float | None = None
    if case.expected_retrieval:
        hits = [t for t in case.expected_retrieval if term_in_sections(t, run.retrieved_sections)]
        recall = len(hits) / len(case.expected_retrieval)
        failures += [
            f"not retrieved: {describe(t)}" for t in case.expected_retrieval if t not in hits
        ]

    cited = [section for section, _ in run.cited]
    if case.expected_sources:
        missing = [t for t in case.expected_sources if not term_in_sections(t, cited)]
        sources_ok = not missing and not run.error
        failures += [f"not cited: {describe(t)}" for t in missing]
        extra = [s for s in cited if not any(term_in_text(t, s) for t in case.expected_sources)]
    else:
        sources_ok = not cited and not run.error
        extra = cited
        if cited:
            failures.append(f"expected no sources, got: {', '.join(cited)}")

    answer_failures = [
        f"missing: {describe(t)}" for t in case.must_include if not term_in_text(t, run.answer)
    ]
    answer_failures += [
        f"forbidden: {t}" for t in case.must_not_include if term_in_text(t, run.answer)
    ]
    failures += answer_failures
    answer_ok = not answer_failures and not run.error

    return CaseScore(case, run, recall, sources_ok, extra, answer_ok, failures)


@dataclass(frozen=True)
class Summary:
    cases: int
    errors: int
    recall_at_5: float | None
    source_accuracy: float
    answer_pass_rate: float
    avg_latency_s: float
    p95_latency_s: float
    extra_citations: int


def summarize(scores: Sequence[CaseScore]) -> Summary:
    if not scores:
        raise ValueError("no cases scored")
    recalls = [s.recall for s in scores if s.recall is not None]
    latencies = sorted(s.run.latency_s for s in scores)
    p95 = latencies[max(0, math.ceil(0.95 * len(latencies)) - 1)]
    return Summary(
        cases=len(scores),
        errors=sum(1 for s in scores if s.run.error),
        recall_at_5=statistics.fmean(recalls) if recalls else None,
        source_accuracy=sum(s.sources_ok for s in scores) / len(scores),
        answer_pass_rate=sum(s.answer_ok for s in scores) / len(scores),
        avg_latency_s=statistics.fmean(latencies),
        p95_latency_s=p95,
        extra_citations=sum(len(s.extra_citations) for s in scores),
    )


# --- report -----------------------------------------------------------------

REDACTED = "[REDACTED]"


def redact(text: str, secrets: Iterable[str]) -> str:
    for secret in secrets:
        if secret and len(secret) >= 8:
            text = text.replace(secret, REDACTED)
    return text


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0%}"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _mark(ok: bool) -> str:
    return "✅" if ok else "❌"


def report_filename(started: datetime, chat_model: str) -> str:
    model = re.sub(r"[^A-Za-z0-9._-]+", "-", chat_model).strip("-") or "model"
    return f"{started:%Y-%m-%d_%H%M}_{model}.md"


def render_report(
    scores: Sequence[CaseScore],
    summary: Summary,
    *,
    started: datetime,
    chat_model: str,
    embedding_model: str,
) -> str:
    lines = [
        f"# Eval report: {started:%Y-%m-%d %H:%M}",
        "",
        f"- Chat model: `{chat_model}`",
        f"- Embedding model: `{embedding_model}`",
        f"- Cases: {summary.cases} (pipeline errors: {summary.errors})",
        "",
        "## Metrics",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Retrieval recall@5 | {_pct(summary.recall_at_5)} |",
        f"| Source accuracy | {_pct(summary.source_accuracy)} |",
        f"| Answer pass rate | {_pct(summary.answer_pass_rate)} |",
        f"| Average latency | {summary.avg_latency_s:.2f} s |",
        f"| p95 latency | {summary.p95_latency_s:.2f} s |",
        f"| Extra citations (informational) | {summary.extra_citations} |",
        "",
        "## Cases",
        "",
        "| Case | Recall@5 | Sources | Answer | Latency | Cited | Failures |",
        "|---|---|---|---|---|---|---|",
    ]
    for s in scores:
        cited = ", ".join(f"{sec} ({score:.2f})" for sec, score in s.run.cited) or "–"
        lines.append(
            f"| {s.case.id} | {_pct(s.recall)} | {_mark(s.sources_ok)} | {_mark(s.answer_ok)} "
            f"| {s.run.latency_s:.2f} s | {_cell(cited)} | {_cell('; '.join(s.failures)) or '–'} |"
        )
    lines += ["", "## Answers", ""]
    for s in scores:
        lines += [
            "<details>",
            f"<summary>{s.case.id}: {_cell(s.case.question)}</summary>",
            "",
            f"- Moderation: {s.run.moderation or '–'}; source mode: {s.run.source_mode or '–'}",
            f"- Retrieved: {', '.join(s.run.retrieved_sections) or '–'}",
            "",
            *[f"> {line}" for line in (s.run.answer or f"(no answer: {s.run.error})").splitlines()],
            "",
            "</details>",
            "",
        ]
    return "\n".join(lines)
