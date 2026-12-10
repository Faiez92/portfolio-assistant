"""Parse the LLM's JSON reply and map the excerpts it cites to response sources.

The model is asked for ``{"answer": str, "used": [int]}`` where ids refer to
the numbered excerpts in the prompt (1-based, in retrieval order). Cited
excerpts become the sources, so attribution follows what the answer actually
relies on rather than retrieval score. If the reply cannot be trusted for
attribution, sources fall back to the score filter in ``select_sources``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, field_validator

from app.llm.client import LLMError
from app.rag.sources import select_sources

SourceMode = Literal["cited", "fallback"]


class LLMReply(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    answer: str = Field(min_length=1)
    used: list[StrictInt]

    @field_validator("used", mode="before")
    @classmethod
    def _numeric_strings_to_ids(cls, value: Any) -> Any:
        # Models sometimes echo the quoted id attribute ("5"); accept digits only, never bools.
        if isinstance(value, list):
            return [int(v) if isinstance(v, str) and v.strip().isdigit() else v for v in value]
        return value


@dataclass(frozen=True)
class ParsedReply:
    answer: str
    sources: list[Mapping[str, Any]]
    mode: SourceMode


def cited_sources(
    used: Sequence[int], chunks: Sequence[Mapping[str, Any]]
) -> list[Mapping[str, Any]]:
    """Chunks for valid 1-based ids, in citation order, one per section."""
    seen: set[str] = set()
    sources: list[Mapping[str, Any]] = []
    for i in used:
        if 1 <= i <= len(chunks):
            chunk = chunks[i - 1]
            if chunk["section"] not in seen:
                seen.add(chunk["section"])
                sources.append(chunk)
    return sources


def parse_reply(raw: str, chunks: Sequence[Mapping[str, Any]]) -> ParsedReply:
    text = raw.strip()
    is_json = True
    try:
        data: Any = json.loads(text)
    except ValueError:
        is_json, data = False, None

    if isinstance(data, dict):
        try:
            reply = LLMReply.model_validate(data)
        except ValidationError:
            answer = data.get("answer")
            if isinstance(answer, str) and answer.strip():
                return ParsedReply(answer.strip(), select_sources(chunks), "fallback")
            raise LLMError("LLM reply has no usable answer") from None
        return ParsedReply(reply.answer, cited_sources(reply.used, chunks), "cited")

    if isinstance(data, str) and data.strip():  # a bare JSON string
        return ParsedReply(data.strip(), select_sources(chunks), "fallback")
    if is_json or not text or text.startswith(("{", "[")):
        # Broken or non-object JSON: nothing safe to show a visitor.
        raise LLMError("LLM reply is not usable")
    return ParsedReply(text, select_sources(chunks), "fallback")
