"""Pick which retrieved chunks to expose as sources in the API response."""

from collections.abc import Iterable, Mapping
from typing import Any

SCORE_MARGIN = 0.05
MAX_SOURCES = 3


def select_sources(
    chunks: Iterable[Mapping[str, Any]],
    margin: float = SCORE_MARGIN,
    max_sources: int = MAX_SOURCES,
) -> list[Mapping[str, Any]]:
    """Chunks scoring within ``margin`` of the best one, best first, at most ``max_sources``."""
    ranked = sorted(chunks, key=lambda c: c["score"], reverse=True)
    if not ranked:
        return []
    floor = ranked[0]["score"] - margin
    return [c for c in ranked if c["score"] >= floor][:max_sources]
