"""The question-answering pipeline shared by the API and the eval harness.

moderation -> retrieval -> LLM (JSON mode) -> parse reply and cited sources.
HTTP concerns (validation, rate limits, status codes) stay in ``app.main``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from app import messages
from app.llm.moderation import ModerationOutcome
from app.rag.answer import parse_reply
from app.rag.prompt import build_messages
from app.rag.retriever import SearchResult

TOP_K = 5

Retriever = Callable[[str, int], list[SearchResult]]


class ChatLLM(Protocol):
    def complete(self, messages: Any, *, json_mode: bool = False) -> str: ...


class ModeratorLike(Protocol):
    def check(self, text: str) -> ModerationOutcome: ...


class RetrievalError(RuntimeError):
    """Embedding API or vector store failure."""


@dataclass(frozen=True)
class PipelineResult:
    answer: str
    sources: list[Mapping[str, Any]]
    moderation: ModerationOutcome
    source_mode: Literal["cited", "fallback", "blocked"]
    chunks: list[SearchResult] = field(default_factory=list)


def answer_question(
    question: str,
    *,
    retriever: Retriever,
    llm: ChatLLM,
    moderator: ModeratorLike,
    before_llm_call: Callable[[], None] | None = None,
) -> PipelineResult:
    """Raises ``RetrievalError`` or ``LLMError`` (and whatever ``before_llm_call`` raises)."""
    moderation = moderator.check(question)
    if moderation == "flagged":
        return PipelineResult(messages.BLOCKED, [], moderation, "blocked")

    try:
        chunks = retriever(question, TOP_K)
    except Exception as exc:
        raise RetrievalError(type(exc).__name__) from exc

    if before_llm_call is not None:
        before_llm_call()
    raw = llm.complete(build_messages(question, chunks), json_mode=True)
    parsed = parse_reply(raw, chunks)
    return PipelineResult(parsed.answer, parsed.sources, moderation, parsed.mode, chunks)
