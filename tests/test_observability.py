"""JSON logs, request ids, secret redaction, security headers and CORS."""

import io
import json
import logging
from collections.abc import Iterator

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.llm.client import LLMError
from app.logging_config import REDACTED, JSONFormatter, secrets_from
from tests.fakes import FakeLLM, make_client

API_KEY = "sk-live-THIS-MUST-NEVER-APPEAR-123"
SALT = "pepper-salt-value-987"
CLIENT_IP = "203.0.113.77"
QUESTION = "Quelles sont ses compétences en Kubernetes ?"


@pytest.fixture
def settings() -> Settings:
    return Settings(mistral_api_key=SecretStr(API_KEY), ip_hash_salt=SecretStr(SALT))


@pytest.fixture
def json_logs(settings: Settings) -> Iterator[io.StringIO]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JSONFormatter(secrets_from(settings)))
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    yield stream
    root.removeHandler(handler)
    root.setLevel(old_level)


def records(stream: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_logs_are_json_with_request_id_and_no_sensitive_data(
    settings: Settings, json_logs: io.StringIO
) -> None:
    client = make_client(settings=settings, client_ip=CLIENT_IP)
    response = client.post(
        "/ask", json={"question": QUESTION}, headers={"X-Request-ID": "req-abc_123"}
    )
    assert response.headers["X-Request-ID"] == "req-abc_123"

    logs = records(json_logs)
    ask = next(r for r in logs if r["msg"] == "ask answered")
    access = next(r for r in logs if r["logger"] == "app.access")
    assert ask["request_id"] == access["request_id"] == "req-abc_123"
    assert ask["question_length"] == len(QUESTION)
    assert access["status"] == 200 and len(str(access["ip_hash"])) == 16

    raw = json_logs.getvalue()
    for secret in (QUESTION, CLIENT_IP, API_KEY, SALT):
        assert secret not in raw


def test_invalid_request_id_is_replaced(settings: Settings) -> None:
    response = make_client(settings=settings).get(
        "/health", headers={"X-Request-ID": "bad id\n<x>"}
    )
    assert response.headers["X-Request-ID"] != "bad id\n<x>"
    assert len(response.headers["X-Request-ID"]) == 32


def test_api_key_never_logged_even_on_failures(settings: Settings, json_logs: io.StringIO) -> None:
    # An error that (wrongly) carries the key must still not leak it to logs or the client.
    llm = FakeLLM(error=LLMError(f"auth failed for {API_KEY}"))
    response = make_client(llm, settings=settings).post("/ask", json={"question": QUESTION})
    assert response.status_code == 503
    logging.getLogger("test").error("explicit leak attempt %s", API_KEY)
    raw = json_logs.getvalue()
    assert API_KEY not in raw and API_KEY not in response.text
    assert REDACTED in raw


def test_security_headers_on_all_responses(settings: Settings) -> None:
    client = make_client(settings=Settings(rate_limit_per_minute=1))
    for response in (
        client.get("/health"),
        client.post("/ask", json={"question": ""}),  # 422
        client.post("/ask", json={"question": "a"}),  # 200
        client.post("/ask", json={"question": "a"}),  # 429
    ):
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert "default-src 'none'" in response.headers["Content-Security-Policy"]
        assert "Strict-Transport-Security" not in response.headers


def test_production_adds_hsts_and_disables_docs() -> None:
    client = make_client(settings=Settings(environment="production"))
    assert "max-age=" in client.get("/health").headers["Strict-Transport-Security"]
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_cors_preflight_allowed_and_rejected_origins() -> None:
    client = make_client()
    headers = {
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type",
    }
    ok = client.options("/ask", headers={**headers, "Origin": "https://faiez92.github.io"})
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == "https://faiez92.github.io"
    bad = client.options("/ask", headers={**headers, "Origin": "https://evil.example"})
    assert bad.status_code == 400
    assert "access-control-allow-origin" not in bad.headers


def test_wildcard_cors_origin_rejected() -> None:
    with pytest.raises(ValueError):
        Settings(cors_origins=["*"])
