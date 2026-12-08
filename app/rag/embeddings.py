"""Text embeddings via the official Mistral SDK.

The API key is read from settings as a ``SecretStr`` and unwrapped only when
the client is built. It is never logged nor included in error messages.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

BATCH_SIZE = 32


class MissingAPIKeyError(RuntimeError):
    pass


def get_client(settings: Settings | None = None) -> Any:
    from mistralai.client import Mistral

    settings = settings or get_settings()
    key = settings.mistral_api_key
    if key is None or not key.get_secret_value().strip():
        raise MissingAPIKeyError("MISTRAL_API_KEY is not set; add it to your environment or .env")
    return Mistral(api_key=key.get_secret_value())


def embed_texts(
    texts: Sequence[str],
    *,
    client: Any | None = None,
    settings: Settings | None = None,
    batch_size: int = BATCH_SIZE,
) -> list[list[float]]:
    """Return one embedding vector per input text, in order."""
    if not texts:
        return []
    settings = settings or get_settings()
    client = client or get_client(settings)
    model = settings.embedding_model

    vectors: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        batch = list(texts[start : start + batch_size])
        response = client.embeddings.create(model=model, inputs=batch)
        data = sorted(response.data, key=lambda d: d.index if d.index is not None else 0)
        vectors.extend(list(d.embedding) for d in data)
    logger.debug("Embedded %d texts with model %s", len(vectors), model)
    return vectors


def embed_query(text: str, **kwargs: Any) -> list[float]:
    return embed_texts([text], **kwargs)[0]
