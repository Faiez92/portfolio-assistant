"""Semantic search over the ``profil`` ChromaDB collection."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TypedDict

from app.rag.embeddings import embed_query
from app.rag.ingest import CHROMA_DIR, COLLECTION_NAME, get_chroma_client


class SearchResult(TypedDict):
    text: str
    section: str
    score: float


def search(
    query: str,
    k: int = 4,
    *,
    persist_dir: str | Path = CHROMA_DIR,
    embed_fn: Callable[[str], list[float]] = embed_query,
) -> list[SearchResult]:
    """Return the ``k`` most similar chunks; ``score`` is cosine similarity (higher is better)."""
    if k <= 0 or not query.strip():
        return []
    collection = get_chroma_client(persist_dir).get_collection(COLLECTION_NAME)
    result = collection.query(
        query_embeddings=[embed_fn(query)],
        n_results=k,
        include=["documents", "metadatas", "distances"],
    )
    docs = result["documents"][0]
    metas = result["metadatas"][0]
    dists = result["distances"][0]
    return [
        SearchResult(text=doc, section=str(meta.get("section", "")), score=1.0 - float(dist))
        for doc, meta, dist in zip(docs, metas, dists, strict=True)
    ]
