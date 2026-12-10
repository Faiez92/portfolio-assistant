"""Mistral chat client with a per-request timeout and a bounded retry.

The API key is read from settings as a ``SecretStr`` and unwrapped only when
the SDK client is built. Logs and ``LLMError`` messages never include the key,
the request payload, or the SDK's exception text (which may echo the body).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from typing import Any

import httpx2

from app.config import Settings, get_settings
from app.rag.embeddings import MissingAPIKeyError

logger = logging.getLogger(__name__)

RETRY_BACKOFF_S = 0.5
_RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}

Message = dict[str, str]


class LLMError(RuntimeError):
    """Any failure to obtain a chat completion."""


def build_sdk_client(settings: Settings, timeout_s: float) -> Any:
    from mistralai.client import Mistral

    key = settings.mistral_api_key
    if key is None or not key.get_secret_value().strip():
        raise MissingAPIKeyError("MISTRAL_API_KEY is not set; add it to your environment or .env")
    # retry_config=None disables SDK-level retries: retries are counted here instead.
    return Mistral(
        api_key=key.get_secret_value(),
        timeout_ms=int(timeout_s * 1000),
        retry_config=None,
    )


def _is_retryable(exc: Exception) -> bool:
    from mistralai.client.errors import MistralError

    if isinstance(exc, httpx2.TransportError):  # timeouts, connection errors
        return True
    if isinstance(exc, MistralError):
        return exc.status_code in _RETRYABLE_STATUS
    return False


def describe_error(exc: Exception) -> str:
    """Safe, payload-free description of an error for logs."""
    status = getattr(exc, "status_code", None)
    return f"{type(exc).__name__}" + (f" (status {status})" if status is not None else "")


def _extract_text(response: Any) -> str:
    content = response.choices[0].message.content
    if isinstance(content, list):  # content chunks
        content = "".join(getattr(part, "text", "") or "" for part in content)
    return (content or "").strip()


class ChatClient:
    def __init__(self, settings: Settings | None = None, sdk_client: Any | None = None) -> None:
        self._settings = settings or get_settings()
        self._sdk = sdk_client
        self._retries = max(0, self._settings.llm_max_retries)

    @property
    def sdk(self) -> Any:
        if self._sdk is None:
            try:
                self._sdk = build_sdk_client(self._settings, self._settings.llm_timeout_s)
            except MissingAPIKeyError as exc:
                raise LLMError("LLM is not configured") from exc
        return self._sdk

    def complete(self, messages: Sequence[Message], *, json_mode: bool = False) -> str:
        """Return the reply text. ``json_mode`` asks Mistral to emit a single JSON object."""
        model = self._settings.chat_model
        extra: dict[str, Any] = {"response_format": {"type": "json_object"}} if json_mode else {}
        attempts = self._retries + 1
        for attempt in range(1, attempts + 1):
            try:
                response = self.sdk.chat.complete(
                    model=model,
                    messages=list(messages),
                    temperature=0.2,
                    max_tokens=500,
                    **extra,
                )
                text = _extract_text(response)
                if not text:
                    raise LLMError("LLM returned an empty answer")
                return text
            except LLMError:
                raise
            except Exception as exc:
                retry = attempt < attempts and _is_retryable(exc)
                logger.warning(
                    "Chat completion failed (model=%s, attempt %d/%d): %s%s",
                    model,
                    attempt,
                    attempts,
                    describe_error(exc),
                    "; retrying" if retry else "",
                )
                if not retry:
                    raise LLMError("Chat completion failed") from None
                time.sleep(RETRY_BACKOFF_S)
        raise LLMError("Chat completion failed")  # unreachable; keeps type checkers happy
