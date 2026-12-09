"""ChatClient retry/timeout behaviour against a fake SDK (no network)."""

import logging
from types import SimpleNamespace
from typing import Any

import httpx2
import pytest
from mistralai.client.errors import SDKError
from pydantic import SecretStr

import app.llm.client as client_mod
from app.config import Settings
from app.llm.client import ChatClient, LLMError

KEY = "sk-test-very-secret-key"
MESSAGES = [{"role": "user", "content": "hi"}]


def ok(text: str = "Answer.") -> Any:
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])


def http_error(status: int) -> SDKError:
    request = httpx2.Request("POST", "https://api.mistral.ai/v1/chat/completions")
    return SDKError("API error", httpx2.Response(status, text="body", request=request))


class FakeChat:
    def __init__(self, outcomes: list[Any]):
        self.outcomes = outcomes
        self.kwargs: list[dict[str, Any]] = []

    def complete(self, **kwargs: Any) -> Any:
        self.kwargs.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def make(outcomes: list[Any]) -> tuple[ChatClient, FakeChat]:
    chat = FakeChat(outcomes)
    settings = Settings(mistral_api_key=SecretStr(KEY), chat_model="test-model", llm_max_retries=1)
    return ChatClient(settings, sdk_client=SimpleNamespace(chat=chat)), chat


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_mod, "RETRY_BACKOFF_S", 0)


def test_success_uses_chat_model() -> None:
    client, chat = make([ok("  Hello.  ")])
    assert client.complete(MESSAGES) == "Hello."
    assert chat.kwargs[0]["model"] == "test-model"


def test_json_mode_requests_json_object_format() -> None:
    client, chat = make([ok('{"answer": "x", "used": []}'), ok()])
    client.complete(MESSAGES, json_mode=True)
    client.complete(MESSAGES)
    assert chat.kwargs[0]["response_format"] == {"type": "json_object"}
    assert "response_format" not in chat.kwargs[1]


def test_timeout_then_success_retries_once() -> None:
    client, chat = make([httpx2.ReadTimeout("timed out"), ok()])
    assert client.complete(MESSAGES) == "Answer."
    assert len(chat.kwargs) == 2


def test_two_failures_raise_llm_error() -> None:
    client, chat = make([http_error(503), http_error(503)])
    with pytest.raises(LLMError):
        client.complete(MESSAGES)
    assert len(chat.kwargs) == 2


def test_client_error_is_not_retried() -> None:
    client, chat = make([http_error(401), ok()])
    with pytest.raises(LLMError):
        client.complete(MESSAGES)
    assert len(chat.kwargs) == 1


def test_empty_answer_is_an_error() -> None:
    client, _ = make([ok("   ")])
    with pytest.raises(LLMError):
        client.complete(MESSAGES)


def test_missing_key_raises_llm_error() -> None:
    with pytest.raises(LLMError):
        ChatClient(Settings(mistral_api_key=None)).complete(MESSAGES)


def test_key_and_payload_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    client, _ = make([http_error(500), http_error(500)])
    with pytest.raises(LLMError) as excinfo:
        client.complete(MESSAGES)
    assert KEY not in caplog.text and KEY not in str(excinfo.value)
    assert "body" not in caplog.text
    assert "status 500" in caplog.text
