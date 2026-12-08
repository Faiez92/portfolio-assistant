"""Live Mistral integration test: skipped unless MISTRAL_API_KEY is set (env or .env)."""

from pathlib import Path

import pytest

from app.config import get_settings
from app.rag.ingest import build_index
from app.rag.retriever import search

_key = get_settings().mistral_api_key
pytestmark = pytest.mark.skipif(
    _key is None or not _key.get_secret_value().strip(),
    reason="MISTRAL_API_KEY not set",
)


def test_live_ingest_and_search(tmp_path: Path) -> None:
    store = tmp_path / "chroma"
    assert build_index(persist_dir=store) > 0
    results = search("Expérience chez Société Générale", k=4, persist_dir=store)
    assert len(results) == 4
    assert "Société Générale" in results[0]["section"]
    assert results[0]["score"] > 0
