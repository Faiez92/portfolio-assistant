"""Live /ask against Mistral: skipped unless MISTRAL_API_KEY is set (env or .env)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import create_app, get_retriever
from app.rag.ingest import build_index
from app.rag.retriever import search

_key = get_settings().mistral_api_key
pytestmark = pytest.mark.skipif(
    _key is None or not _key.get_secret_value().strip(),
    reason="MISTRAL_API_KEY not set",
)


def test_live_ask(tmp_path: Path) -> None:
    store = tmp_path / "chroma"
    assert build_index(persist_dir=store) > 0
    app = create_app()
    app.dependency_overrides[get_retriever] = lambda: lambda q, k: search(q, k=k, persist_dir=store)

    response = TestClient(app).post("/ask", json={"question": "Quelles langues parle-t-il ?"})

    assert response.status_code == 200
    body = response.json()
    assert body["answer"].strip()
    assert 1 <= len(body["sources"]) <= 5
