"""Moderation: blocking, category filtering, and fail-open behaviour."""

import logging
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

from app import messages
from app.config import Settings
from app.llm.moderation import Moderator
from tests.fakes import FakeLLM, FakeModerator, FakeRetriever, make_client

Q = {"question": "Quelles langues parle-t-il ?"}


class FakeClassifiers:
    def __init__(self, categories: dict[str, bool] | None = None, error: Exception | None = None):
        self.categories, self.error = categories, error
        self.kwargs: list[dict[str, Any]] = []

    def moderate(self, **kwargs: Any) -> Any:
        self.kwargs.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(results=[SimpleNamespace(categories=self.categories)])


def moderator(**kwargs: Any) -> tuple[Moderator, FakeClassifiers]:
    classifiers = FakeClassifiers(**kwargs)
    settings = Settings(mistral_api_key=SecretStr("sk-test-key-123456"))
    return Moderator(settings, sdk_client=SimpleNamespace(classifiers=classifiers)), classifiers


def test_harmful_category_is_flagged() -> None:
    mod, classifiers = moderator(categories={"violence_and_threats": True, "pii": False})
    assert mod.check("question") == "flagged"
    assert classifiers.kwargs[0] == {"model": "mistral-moderation-latest", "inputs": ["question"]}


@pytest.mark.parametrize("category", ["pii", "financial", "law", "health"])
def test_non_blocking_categories_pass(category: str) -> None:
    mod, _ = moderator(categories={category: True, "sexual": False})
    assert mod.check("What are his salary expectations?") == "ok"


def test_moderation_error_fails_open_with_warning(caplog: pytest.LogCaptureFixture) -> None:
    mod, _ = moderator(error=TimeoutError("timed out"))
    with caplog.at_level(logging.WARNING, logger="app.llm.moderation"):
        assert mod.check("question") == "error"
    assert "failing open" in caplog.text


def test_missing_api_key_fails_open() -> None:
    assert Moderator(Settings(mistral_api_key=None)).check("question") == "error"


def test_flagged_question_gets_polite_answer_without_llm_or_retrieval() -> None:
    llm, retriever = FakeLLM(), FakeRetriever()
    response = make_client(llm, retriever, FakeModerator("flagged")).post("/ask", json=Q)
    assert response.status_code == 200
    assert response.json() == {"answer": messages.BLOCKED, "sources": []}
    assert llm.calls == [] and retriever.calls == []


def test_endpoint_still_answers_when_moderation_fails(caplog: pytest.LogCaptureFixture) -> None:
    mod, _ = moderator(error=ConnectionError("down"))
    llm = FakeLLM()
    with caplog.at_level(logging.WARNING):
        response = make_client(llm, moderator=mod).post("/ask", json=Q)  # type: ignore[arg-type]
    assert response.status_code == 200
    assert response.json()["answer"] == llm.answer
    assert len(llm.calls) == 1
    assert any(
        r.levelno == logging.WARNING and "failing open" in r.getMessage() for r in caplog.records
    )
