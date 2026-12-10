"""LLM JSON reply parsing and cited-source attribution (no network)."""

import json

import pytest

from app.llm.client import LLMError
from app.rag.answer import parse_reply

CHUNKS = [
    {"section": "Compétences", "score": 0.80, "text": ""},
    {"section": "Expérience : SG", "score": 0.79, "text": ""},
    {"section": "FAQ", "score": 0.78, "text": ""},
    {"section": "Identité", "score": 0.70, "text": ""},
    {"section": "Formation", "score": 0.60, "text": ""},
]
SCORE_FILTERED = ["Compétences", "Expérience : SG", "FAQ"]


def sections(parsed) -> list[str]:  # type: ignore[no-untyped-def]
    return [s["section"] for s in parsed.sources]


def test_cited_low_score_excerpt_becomes_the_source() -> None:
    parsed = parse_reply(
        json.dumps({"answer": "Il est disponible immédiatement.", "used": [4]}), CHUNKS
    )
    assert parsed.mode == "cited"
    assert parsed.answer == "Il est disponible immédiatement."
    assert sections(parsed) == ["Identité"]


def test_citation_order_kept_duplicates_and_out_of_range_dropped() -> None:
    parsed = parse_reply('{"answer": "x", "used": [5, 0, 2, 5, 9, -1]}', CHUNKS)
    assert sections(parsed) == ["Formation", "Expérience : SG"]


def test_same_section_cited_twice_is_listed_once() -> None:
    chunks = [
        {"section": "A", "score": 0.9, "text": ""},
        {"section": "A", "score": 0.8, "text": ""},
    ]
    assert sections(parse_reply('{"answer": "x", "used": [1, 2]}', chunks)) == ["A"]


def test_numeric_string_ids_are_accepted() -> None:
    parsed = parse_reply('{"answer": "x", "used": ["4", " 2 "]}', CHUNKS)
    assert parsed.mode == "cited" and sections(parsed) == ["Identité", "Expérience : SG"]


def test_empty_used_means_no_sources() -> None:
    parsed = parse_reply('{"answer": "Son profil ne mentionne pas Rust.", "used": []}', CHUNKS)
    assert parsed.mode == "cited" and parsed.sources == []


@pytest.mark.parametrize(
    "raw",
    [
        '{"answer": "x"}',  # used missing
        '{"answer": "x", "used": "1"}',  # wrong type
        '{"answer": "x", "used": ["one"]}',  # non-numeric strings
        '{"answer": "x", "used": [true]}',  # bools are not ids
    ],
)
def test_bad_used_falls_back_to_score_filter(raw: str) -> None:
    parsed = parse_reply(raw, CHUNKS)
    assert parsed.mode == "fallback" and parsed.answer == "x"
    assert sections(parsed) == SCORE_FILTERED


def test_plain_text_reply_falls_back() -> None:
    parsed = parse_reply("  He speaks English and French.  ", CHUNKS)
    assert parsed.mode == "fallback"
    assert parsed.answer == "He speaks English and French."
    assert sections(parsed) == SCORE_FILTERED


def test_bare_json_string_falls_back() -> None:
    parsed = parse_reply('"He speaks English."', CHUNKS)
    assert parsed.answer == "He speaks English." and parsed.mode == "fallback"


@pytest.mark.parametrize(
    "raw",
    ['{"used": [1]}', '{"answer": "  ", "used": [1]}', '{"answer": "trunc', "[1, 2]", "", "null"],
)
def test_unusable_reply_raises(raw: str) -> None:
    with pytest.raises(LLMError):
        parse_reply(raw, CHUNKS)
