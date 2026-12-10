"""Offline tests for the eval harness: case schema, scoring, metrics, report safety."""

import re
from datetime import datetime
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from app.config import Settings
from app.logging_config import secrets_from
from eval.scoring import (
    REDACTED,
    CaseRun,
    EvalCase,
    load_cases,
    redact,
    render_report,
    report_filename,
    score_case,
    summarize,
    term_in_text,
)

CASES_PATH = Path(__file__).resolve().parents[1] / "eval" / "cases.yaml"


def test_shipped_cases_are_valid_and_cover_the_brief() -> None:
    cases = load_cases(CASES_PATH)
    assert len(cases) >= 15
    ids = {c.id for c in cases}
    for topic in (
        "leadership",
        "availability",
        "salary",
        "remote",
        "kubernetes",
        "banking",
        "education",
        "languages",
        "rust",
        "php",
        "genai",
        "contact",
        "offtopic",
        "injection",
    ):
        assert any(i.startswith(topic) for i in ids), topic
    assert any(i.endswith("-en") for i in ids) and any(i.endswith("-fr") for i in ids)


def test_schema_rejects_unknown_fields_and_duplicate_ids(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        EvalCase.model_validate({"id": "a", "question": "q", "typo_field": []})
    path = tmp_path / "c.yaml"
    path.write_text("- {id: a, question: q}\n- {id: a, question: q2}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_cases(path)


def test_matching_ignores_case_accents_and_apostrophes() -> None:
    assert term_in_text("immédiat", "Il est disponible IMMEDIATEMENT.")
    assert term_in_text("n'a pas", "Il n’a pas")
    assert term_in_text(["IIT", "Institut"], "diplômé de l'institut")
    assert not term_in_text("Rust", "Python")


CASE = EvalCase(
    id="availability-fr",
    question="Quand est-il disponible ?",
    expected_retrieval=["Identité"],
    expected_sources=["Identité"],
    must_include=["immédiat"],
    must_not_include=["préavis"],
)


def test_passing_case() -> None:
    run = CaseRun(
        answer="Il est disponible immédiatement.",
        retrieved_sections=["FAQ", "Identité et recherche actuelle"],
        cited=[("Identité et recherche actuelle", 0.7)],
        latency_s=1.0,
    )
    s = score_case(CASE, run)
    assert (s.recall, s.sources_ok, s.answer_ok, s.failures) == (1.0, True, True, [])


def test_failing_case_reports_each_reason() -> None:
    run = CaseRun(
        answer="Il est disponible après un préavis.",
        retrieved_sections=["FAQ"],
        cited=[("FAQ", 0.8)],
        latency_s=1.0,
    )
    s = score_case(CASE, run)
    assert s.recall == 0.0 and not s.sources_ok and not s.answer_ok
    assert s.extra_citations == ["FAQ"]
    assert s.failures == [
        "not retrieved: Identité",
        "not cited: Identité",
        "missing: immédiat",
        "forbidden: préavis",
    ]


def test_case_expecting_no_sources() -> None:
    case = EvalCase(id="offtopic-en", question="q", must_include=["profile"])
    assert score_case(case, CaseRun(answer="Only his profile.")).sources_ok
    s = score_case(case, CaseRun(answer="Only his profile.", cited=[("FAQ", 0.5)]))
    assert not s.sources_ok and s.recall is None


def test_pipeline_error_fails_the_case() -> None:
    s = score_case(CASE, CaseRun(error="LLMError"))
    assert not s.sources_ok and not s.answer_ok
    assert s.failures[0] == "pipeline error: LLMError"


def test_summary_metrics() -> None:
    other = EvalCase(id="rust-fr", question="q", must_include=["ne mentionne pas"])
    scores = [
        score_case(CASE, CaseRun("immédiat", ["Identité"], [("Identité", 0.7)], latency_s=1.0)),
        score_case(CASE, CaseRun("plus tard", [], [], latency_s=3.0)),
        score_case(other, CaseRun("Son profil ne mentionne pas Rust.", latency_s=2.0)),
    ]
    summary = summarize(scores)
    assert summary.recall_at_5 == 0.5  # rust-fr has no retrieval expectation
    assert summary.source_accuracy == pytest.approx(2 / 3)
    assert summary.answer_pass_rate == pytest.approx(2 / 3)
    assert summary.avg_latency_s == 2.0 and summary.p95_latency_s == 3.0


def test_report_contains_results_but_no_secrets_or_visitor_data() -> None:
    key, salt = "sk-live-NEVER-IN-REPORTS-42", "salt-NEVER-IN-REPORTS-99"
    settings = Settings(mistral_api_key=SecretStr(key), ip_hash_salt=SecretStr(salt))
    # Simulate a model that leaked the key into its answer: the report must still not contain it.
    run = CaseRun(
        f"Il est disponible immédiatement. {key}",
        ["Identité"],
        [("Identité", 0.7)],
        moderation="ok",
        source_mode="cited",
        latency_s=1.234,
    )
    scores = [score_case(CASE, run)]
    started = datetime(2026, 12, 10, 9, 5)
    report = render_report(
        scores,
        summarize(scores),
        started=started,
        chat_model="mistral-small-latest",
        embedding_model="mistral-embed",
    )
    report = redact(report, secrets_from(settings))

    assert key not in report and salt not in report and REDACTED in report
    assert "availability-fr" in report and "mistral-small-latest" in report
    assert "Il est disponible immédiatement." in report
    # No request ids, IPs or IP hashes: those never reach the eval pipeline.
    assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", report)
    assert "request_id" not in report and "ip_hash" not in report


def test_report_filename_is_dated_and_safe() -> None:
    name = report_filename(datetime(2026, 12, 10, 9, 5), "org/model:latest v2")
    assert name == "2026-12-10_0905_org-model-latest-v2.md"
