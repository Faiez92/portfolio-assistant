"""Shared test doubles for the /ask pipeline (no network)."""

from collections.abc import Sequence
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.client import LLMError
from app.main import create_app, get_chat_client, get_moderator, get_retriever

CHUNKS = [
    {"text": "Python, FastAPI, Kubernetes.", "section": "Compétences techniques", "score": 0.81234},
    {"text": "Data engineer chez Société Générale.", "section": "Expérience : Société Générale", "score": 0.79},
    {"text": "Master informatique.", "section": "Formation", "score": 0.6},
]


class FakeLLM:
    def __init__(self, answer: str = "He has 7 years of Python experience.", error: Exception | None = None):
        self.answer, self.error = answer, error
        self.calls: list[list[dict[str, str]]] = []

    def complete(self, messages: Sequence[dict[str, str]]) -> str:
        self.calls.append(list(messages))
        if self.error:
            raise self.error
        return self.answer


class FakeRetriever:
    def __init__(self, chunks: list[dict[str, Any]] | None = None, error: Exception | None = None):
        self.chunks = CHUNKS if chunks is None else chunks
        self.error = error
        self.calls: list[tuple[str, int]] = []

    def __call__(self, query: str, k: int) -> list[dict[str, Any]]:
        self.calls.append((query, k))
        if self.error:
            raise self.error
        return self.chunks


class FakeModerator:
    def __init__(self, outcome: str = "ok"):
        self.outcome = outcome
        self.calls: list[str] = []

    def check(self, text: str) -> str:
        self.calls.append(text)
        return self.outcome


def build_app(
    llm: FakeLLM | None = None,
    retriever: FakeRetriever | None = None,
    moderator: FakeModerator | None = None,
    settings: Settings | None = None,
) -> FastAPI:
    app = create_app(settings)
    app.dependency_overrides[get_chat_client] = lambda: llm or FakeLLM()
    app.dependency_overrides[get_retriever] = lambda: retriever or FakeRetriever()
    app.dependency_overrides[get_moderator] = lambda: moderator or FakeModerator()
    return app


def make_client(*args: Any, client_ip: str = "203.0.113.7", **kwargs: Any) -> TestClient:
    return TestClient(build_app(*args, **kwargs), client=(client_ip, 50000))


__all__ = ["LLMError"]
