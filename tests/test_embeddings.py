"""Embedding tests with a mocked Mistral client (no network)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.config import Settings
from app.rag import embeddings
from app.rag.embeddings import MissingAPIKeyError, embed_texts, get_client

FAKE_KEY = "sk-test-not-a-real-key-123"


def make_settings(key: str | None = FAKE_KEY) -> Settings:
    return Settings(_env_file=None, mistral_api_key=key, embedding_model="mistral-embed")


def fake_client() -> MagicMock:
    def create(*, model: str, inputs: list[str]) -> SimpleNamespace:
        # Return out of order to check we sort by index.
        data = [
            SimpleNamespace(index=i, embedding=[float(len(t)), float(i)])
            for i, t in enumerate(inputs)
        ]
        return SimpleNamespace(data=list(reversed(data)))

    client = MagicMock()
    client.embeddings.create.side_effect = create
    return client


def test_embed_texts_uses_settings_model_and_batches() -> None:
    client = fake_client()
    vectors = embed_texts(["a", "bb", "ccc"], client=client, settings=make_settings(), batch_size=2)
    assert vectors == [[1.0, 0.0], [2.0, 1.0], [3.0, 0.0]]
    assert client.embeddings.create.call_count == 2
    for call in client.embeddings.create.call_args_list:
        assert call.kwargs["model"] == "mistral-embed"


def test_empty_input_makes_no_call() -> None:
    client = fake_client()
    assert embed_texts([], client=client, settings=make_settings()) == []
    client.embeddings.create.assert_not_called()


@pytest.mark.parametrize("key", [None, "", "   "])
def test_missing_key_raises(key: str | None) -> None:
    with pytest.raises(MissingAPIKeyError):
        get_client(make_settings(key))


def test_client_receives_key(monkeypatch: pytest.MonkeyPatch) -> None:
    captured = {}

    class FakeMistral:
        def __init__(self, api_key: str) -> None:
            captured["api_key"] = api_key

    import mistralai.client

    monkeypatch.setattr(mistralai.client, "Mistral", FakeMistral)
    get_client(make_settings())
    assert captured["api_key"] == FAKE_KEY


def test_key_never_appears_in_repr_or_logs(caplog: pytest.LogCaptureFixture) -> None:
    settings = make_settings()
    assert FAKE_KEY not in repr(settings)
    assert FAKE_KEY not in str(settings.model_dump())
    caplog.set_level("DEBUG", logger=embeddings.__name__)
    embed_texts(["hello"], client=fake_client(), settings=settings)
    assert FAKE_KEY not in caplog.text
