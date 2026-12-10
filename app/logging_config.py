"""Structured JSON logging with a per-request id and secret redaction.

Every record is emitted as one JSON object carrying ``request_id`` from a
context variable set by the request middleware, plus any ``extra=`` fields.
Configured secrets (API key, IP salt) are scrubbed from the final output as a
last line of defence. Uvicorn's access log is disabled because it logs raw
client IPs; the app's own access log records a salted IP hash instead.
"""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Iterable
from contextvars import ContextVar
from datetime import UTC, datetime

from app.config import Settings

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

REDACTED = "[REDACTED]"
_RESERVED = set(vars(logging.makeLogRecord({}))) | {
    "message",
    "asctime",
    "taskName",
    "color_message",
}


class JSONFormatter(logging.Formatter):
    def __init__(self, secrets: Iterable[str] = ()) -> None:
        super().__init__()
        # Ignore trivially short values so redaction cannot mangle ordinary text.
        self._secrets = [s for s in secrets if s and len(s) >= 8]

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": request_id_var.get(),
        }
        payload.update({k: v for k, v in vars(record).items() if k not in _RESERVED})
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        text = json.dumps(payload, default=str, ensure_ascii=False)
        for secret in self._secrets:
            text = text.replace(secret, REDACTED)
        return text


def secrets_from(settings: Settings) -> list[str]:
    return [
        s.get_secret_value()
        for s in (settings.mistral_api_key, settings.ip_hash_salt)
        if s is not None
    ]


def configure_logging(settings: Settings, level: int = logging.INFO) -> None:
    root = logging.getLogger()
    for handler in [h for h in root.handlers if getattr(h, "_app_json", False)]:
        root.removeHandler(handler)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JSONFormatter(secrets_from(settings)))
    handler._app_json = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(level)

    # Route uvicorn's own loggers through the JSON handler; drop its raw-IP access log.
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True
    for noisy in ("httpx", "httpx2", "httpcore", "chromadb"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
