"""Build the persistent ChromaDB index from the profile markdown.

Run with: ``python -m app.rag.ingest`` (always rebuilds) or
``python -m app.rag.ingest --if-needed`` (container startup: rebuilds only when
the index is missing, or when the profile or embedding model changed).

Rebuilding is idempotent: the ``profil`` collection is dropped and recreated
on each run, so the store always mirrors the current markdown exactly.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
from collections.abc import Callable, Sequence
from pathlib import Path

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.config import get_settings
from app.logging_config import configure_logging
from app.rag.chunking import DEFAULT_PROFILE_PATH, load_chunks
from app.rag.embeddings import MissingAPIKeyError, embed_texts

logger = logging.getLogger(__name__)

CHROMA_DIR = Path("./chroma")
COLLECTION_NAME = "profil"
FINGERPRINT_FILE = "profile.sha256"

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


def index_fingerprint(profile_path: str | Path, embedding_model: str) -> str:
    """Changes whenever the profile text or the embedding model changes."""
    digest = hashlib.sha256(Path(profile_path).read_bytes())
    digest.update(b"\0" + embedding_model.encode())
    return digest.hexdigest()


def index_is_current(persist_dir: str | Path, fingerprint: str) -> bool:
    marker = Path(persist_dir) / FINGERPRINT_FILE
    if not marker.is_file() or marker.read_text().strip() != fingerprint:
        return False
    try:
        return get_chroma_client(persist_dir).get_collection(COLLECTION_NAME).count() > 0
    except Exception:
        return False


def ensure_index(
    profile_path: str | Path = DEFAULT_PROFILE_PATH,
    persist_dir: str | Path = CHROMA_DIR,
    embed_fn: EmbedFn = embed_texts,
    embedding_model: str | None = None,
    *,
    force: bool = False,
) -> int | None:
    """Build the index if ``force``, missing or stale. Returns chunk count if built, else None."""
    model = embedding_model or get_settings().embedding_model
    fingerprint = index_fingerprint(profile_path, model)
    if not force and index_is_current(persist_dir, fingerprint):
        return None
    count = build_index(profile_path, persist_dir, embed_fn)
    (Path(persist_dir) / FINGERPRINT_FILE).write_text(fingerprint + "\n")
    return count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the profile vector index.")
    parser.add_argument(
        "--if-needed",
        action="store_true",
        help="skip if the index exists and matches the current profile and embedding model",
    )
    args = parser.parse_args(argv)
    configure_logging(get_settings())
    try:
        count = ensure_index(force=not args.if_needed)
    except MissingAPIKeyError as exc:
        logger.error("Cannot build the index: %s", exc)
        return 1
    except Exception as exc:
        logger.error("Cannot build the index: %s", type(exc).__name__)
        return 1
    if count is None:
        logger.info("Index is up to date; skipping rebuild", extra={"path": str(CHROMA_DIR)})
    else:
        logger.info("Indexed profile", extra={"chunks": count, "path": str(CHROMA_DIR)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
