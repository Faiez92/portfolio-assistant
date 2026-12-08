"""Build the persistent ChromaDB index from the profile markdown.

Run with: ``python -m app.rag.ingest``

Rebuilding is idempotent: the ``profil`` collection is dropped and recreated
on each run, so the store always mirrors the current markdown exactly.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from pathlib import Path

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.rag.chunking import DEFAULT_PROFILE_PATH, load_chunks
from app.rag.embeddings import embed_texts

logger = logging.getLogger(__name__)

CHROMA_DIR = Path("./chroma")
COLLECTION_NAME = "profil"

EmbedFn = Callable[[Sequence[str]], list[list[float]]]


def get_chroma_client(persist_dir: str | Path = CHROMA_DIR) -> chromadb.ClientAPI:
    return chromadb.PersistentClient(
        path=str(persist_dir), settings=ChromaSettings(anonymized_telemetry=False)
    )


def build_index(
    profile_path: str | Path = DEFAULT_PROFILE_PATH,
    persist_dir: str | Path = CHROMA_DIR,
    embed_fn: EmbedFn = embed_texts,
) -> int:
    """(Re)build the collection and return the number of stored chunks."""
    chunks = load_chunks(profile_path)
    # Embed before touching the store so a failed API call leaves the old index intact.
    embeddings = embed_fn([c.text for c in chunks])

    client = get_chroma_client(persist_dir)
    if COLLECTION_NAME in {c.name for c in client.list_collections()}:
        client.delete_collection(COLLECTION_NAME)
    collection = client.create_collection(COLLECTION_NAME, metadata={"hnsw:space": "cosine"})
    if chunks:
        collection.add(
            ids=[c.id for c in chunks],
            documents=[c.text for c in chunks],
            embeddings=embeddings,
            metadatas=[{"section": c.section, "parent": c.parent or ""} for c in chunks],
        )
    return len(chunks)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    count = build_index()
    logger.info("Indexed %d chunks into collection %r at %s", count, COLLECTION_NAME, CHROMA_DIR)


if __name__ == "__main__":
    main()
