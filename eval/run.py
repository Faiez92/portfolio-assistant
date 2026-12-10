"""Run the eval cases against the real pipeline and write a markdown report.

Usage (after `python -m app.rag.ingest`; costs ~3 API calls per case):
    python -m eval.run
    python -m eval.run --chat-model mistral-medium-latest
    python -m eval.run --case salary-fr --case rust-fr

Not part of the test suite or CI: pytest only collects ``tests/``.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

from app.config import get_settings
from app.llm.client import ChatClient
from app.llm.moderation import Moderator
from app.logging_config import secrets_from
from app.pipeline import answer_question
from app.rag.ingest import CHROMA_DIR, COLLECTION_NAME, get_chroma_client
from app.rag.retriever import SearchResult, search
from eval.scoring import (
    REDACTED,
    CaseRun,
    load_cases,
    redact,
    render_report,
    report_filename,
    score_case,
    summarize,
)

EVAL_DIR = Path(__file__).resolve().parent
DEFAULT_CASES = EVAL_DIR / "cases.yaml"
DEFAULT_REPORTS = EVAL_DIR / "reports"


def _index_ready() -> bool:
    try:
        return get_chroma_client(CHROMA_DIR).get_collection(COLLECTION_NAME).count() > 0
    except Exception:
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate the portfolio assistant pipeline.")
    parser.add_argument("--chat-model", help="override CHAT_MODEL for this run")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument(
        "--case", action="append", default=[], metavar="ID", help="run only these ids"
    )
    parser.add_argument("--reports-dir", type=Path, default=DEFAULT_REPORTS)
    args = parser.parse_args(argv)

    settings = get_settings()
    if args.chat_model:
        settings = settings.model_copy(update={"chat_model": args.chat_model})
    key = settings.mistral_api_key
    if key is None or not key.get_secret_value().strip():
        print("MISTRAL_API_KEY is not set; the eval needs the real API.", file=sys.stderr)
        return 1
    if not _index_ready():
        print("Vector index not found: run `python -m app.rag.ingest` first.", file=sys.stderr)
        return 1

    cases = load_cases(args.cases)
    if args.case:
        unknown = set(args.case) - {c.id for c in cases}
        if unknown:
            print(f"Unknown case id(s): {', '.join(sorted(unknown))}", file=sys.stderr)
            return 1
        cases = [c for c in cases if c.id in args.case]

    llm, moderator = ChatClient(settings), Moderator(settings)
    started = datetime.now().astimezone()
    print(f"Running {len(cases)} case(s) with chat model {settings.chat_model}\n")

    scores = []
    for case in cases:
        retrieved: list[SearchResult] = []

        # Default arg binds this iteration's list (records chunks for recall@5).
        def retriever(
            query: str, k: int, _out: list[SearchResult] = retrieved
        ) -> list[SearchResult]:
            _out[:] = search(query, k=k)
            return _out

        run = CaseRun()
        t0 = time.perf_counter()
        try:
            result = answer_question(
                case.question, retriever=retriever, llm=llm, moderator=moderator
            )
            run.answer = result.answer
            run.cited = [(str(c["section"]), float(c["score"])) for c in result.sources]
            run.moderation, run.source_mode = result.moderation, result.source_mode
        except Exception as exc:
            run.error = type(exc).__name__
        run.latency_s = time.perf_counter() - t0
        run.retrieved_sections = [r["section"] for r in retrieved]

        score = score_case(case, run)
        scores.append(score)
        status = "ok " if score.sources_ok and score.answer_ok else "FAIL"
        print(f"  [{status}] {case.id:<18} {run.latency_s:5.2f}s  {'; '.join(score.failures)}")

    summary = summarize(scores)
    report = render_report(
        scores,
        summary,
        started=started,
        chat_model=settings.chat_model,
        embedding_model=settings.embedding_model,
    )
    report = redact(report, secrets_from(settings))
    if REDACTED in report:
        print("warning: a secret value appeared in the report and was redacted", file=sys.stderr)

    args.reports_dir.mkdir(parents=True, exist_ok=True)
    path = args.reports_dir / report_filename(started, settings.chat_model)
    path.write_text(report, encoding="utf-8")

    recall = "n/a" if summary.recall_at_5 is None else f"{summary.recall_at_5:.0%}"
    print(
        f"\nRetrieval recall@5: {recall}   Source accuracy: {summary.source_accuracy:.0%}   "
        f"Answer pass rate: {summary.answer_pass_rate:.0%}   "
        f"Latency avg/p95: {summary.avg_latency_s:.2f}s / {summary.p95_latency_s:.2f}s"
    )
    print(f"Report: {path}")
    return 2 if summary.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
