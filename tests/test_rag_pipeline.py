"""Ingest + retrieval with a deterministic fake embedder and a temp ChromaDB (no network)."""

import hashlib
import math
from collections.abc import Sequence
from pathlib import Path

from app.rag.ingest import COLLECTION_NAME, build_index, ensure_index, get_chroma_client
from app.rag.retriever import search

DIM = 64


def fake_vector(text: str) -> list[float]:
    """Bag-of-words hashed into DIM buckets, L2-normalised."""
    vec = [0.0] * DIM
    for word in text.lower().split():
        vec[int(hashlib.md5(word.encode()).hexdigest(), 16) % DIM] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def fake_embed(texts: Sequence[str]) -> list[list[float]]:
    return [fake_vector(t) for t in texts]


def write_profile(path: Path, extra: str = "") -> Path:
    path.write_text(
        "# P\n\n## Formation\n\nMaster informatique université\n\n"
        "## Langues\n\nFrançais anglais arabe\n\n"
        "## Projets\n\nAssistant portfolio RAG\n" + extra,
        encoding="utf-8",
    )
    return path


def test_rebuild_is_idempotent(tmp_path: Path) -> None:
    profile = write_profile(tmp_path / "p.md")
    store = tmp_path / "chroma"
    assert build_index(profile, store, fake_embed) == 3
    assert build_index(profile, store, fake_embed) == 3
    assert get_chroma_client(store).get_collection(COLLECTION_NAME).count() == 3


def test_rebuild_drops_removed_sections(tmp_path: Path) -> None:
    store = tmp_path / "chroma"
    build_index(write_profile(tmp_path / "p.md", "\n## Extra\n\nTemporaire\n"), store, fake_embed)
    assert get_chroma_client(store).get_collection(COLLECTION_NAME).count() == 4
    build_index(write_profile(tmp_path / "p.md"), store, fake_embed)
    assert get_chroma_client(store).get_collection(COLLECTION_NAME).count() == 3


def test_search_returns_text_section_score(tmp_path: Path) -> None:
    store = tmp_path / "chroma"
    build_index(write_profile(tmp_path / "p.md"), store, fake_embed)
    results = search("français anglais arabe", k=2, persist_dir=store, embed_fn=fake_vector)
    assert len(results) == 2
    assert set(results[0]) == {"text", "section", "score"}
    assert results[0]["section"] == "Langues"
    assert results[0]["score"] >= results[1]["score"]
    assert -1.0 <= results[1]["score"] <= 1.0


def test_search_default_k_and_empty_query(tmp_path: Path) -> None:
    store = tmp_path / "chroma"
    build_index(write_profile(tmp_path / "p.md"), store, fake_embed)
    # Only 3 chunks exist, so default k=4 returns all 3.
    assert len(search("master", persist_dir=store, embed_fn=fake_vector)) == 3
    assert search("   ", persist_dir=store, embed_fn=fake_vector) == []


# --- ensure_index (container startup) -----------------------------------------


class CountingEmbed:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        return fake_embed(texts)


def test_ensure_index_builds_when_missing_then_skips(tmp_path: Path) -> None:
    profile, store, embed = write_profile(tmp_path / "p.md"), tmp_path / "chroma", CountingEmbed()
    assert ensure_index(profile, store, embed, "model-a") == 3
    assert ensure_index(profile, store, embed, "model-a") is None
    assert embed.calls == 1


def test_ensure_index_rebuilds_when_profile_changes(tmp_path: Path) -> None:
    profile, store, embed = write_profile(tmp_path / "p.md"), tmp_path / "chroma", CountingEmbed()
    ensure_index(profile, store, embed, "model-a")
    write_profile(profile, "\n## Extra\n\nNouveau\n")
    assert ensure_index(profile, store, embed, "model-a") == 4
    assert embed.calls == 2


def test_ensure_index_rebuilds_when_embedding_model_changes(tmp_path: Path) -> None:
    profile, store, embed = write_profile(tmp_path / "p.md"), tmp_path / "chroma", CountingEmbed()
    ensure_index(profile, store, embed, "model-a")
    assert ensure_index(profile, store, embed, "model-b") == 3


def test_ensure_index_rebuilds_when_marker_present_but_collection_gone(tmp_path: Path) -> None:
    profile, store, embed = write_profile(tmp_path / "p.md"), tmp_path / "chroma", CountingEmbed()
    ensure_index(profile, store, embed, "model-a")
    get_chroma_client(store).delete_collection(COLLECTION_NAME)
    assert ensure_index(profile, store, embed, "model-a") == 3
