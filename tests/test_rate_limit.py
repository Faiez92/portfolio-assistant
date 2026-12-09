"""Per-IP and global rate limits, and trusted-proxy client IP resolution."""

import pytest

from app import messages
from app.config import Settings
from app.security.client_ip import IPHasher, parse_networks, resolve_client_ip
from app.security.rate_limit import RateLimiter, RateLimitExceeded
from tests.fakes import FakeLLM, FakeModerator, build_app, make_client

from fastapi.testclient import TestClient
from pydantic import SecretStr

Q = {"question": "Quelles langues parle-t-il ?"}


class Clock:
    def __init__(self, now: float = 1_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


# --- limiter unit tests -------------------------------------------------------


def test_minute_limit_then_reset_next_window() -> None:
    clock = Clock(60 * 1000)  # start of a minute window
    limiter = RateLimiter(per_minute=2, per_day=100, global_daily_cap=100, clock=clock)
    limiter.hit_client("a")
    limiter.hit_client("a")
    with pytest.raises(RateLimitExceeded) as exc:
        limiter.hit_client("a")
    assert exc.value.scope == "client" and exc.value.retry_after == 60
    limiter.hit_client("b")  # other clients unaffected
    clock.now += 60
    limiter.hit_client("a")


def test_day_limit_and_rejected_hits_are_not_counted() -> None:
    clock = Clock(86_400 * 100)
    limiter = RateLimiter(per_minute=1, per_day=3, global_daily_cap=100, clock=clock)
    for _ in range(3):
        limiter.hit_client("a")
        with pytest.raises(RateLimitExceeded):
            limiter.hit_client("a")  # minute-limited: must not consume day quota
        clock.now += 60
    with pytest.raises(RateLimitExceeded) as exc:
        limiter.hit_client("a")
    assert exc.value.retry_after == 86_400 - 180
    clock.now = 86_400 * 101
    limiter.hit_client("a")


def test_global_cap() -> None:
    limiter = RateLimiter(per_minute=10, per_day=10, global_daily_cap=2, clock=Clock())
    limiter.consume_llm_call()
    limiter.ensure_llm_budget()
    limiter.consume_llm_call()
    with pytest.raises(RateLimitExceeded) as exc:
        limiter.ensure_llm_budget()
    assert exc.value.scope == "global"
    with pytest.raises(RateLimitExceeded):
        limiter.consume_llm_call()


# --- endpoint ---------------------------------------------------------------


def test_ask_returns_429_after_per_minute_limit() -> None:
    client = make_client(settings=Settings(rate_limit_per_minute=3))
    for _ in range(3):
        assert client.post("/ask", json=Q).status_code == 200
    response = client.post("/ask", json=Q)
    assert response.status_code == 429
    assert response.json() == {"detail": messages.CLIENT_RATE_LIMITED}
    assert 1 <= int(response.headers["Retry-After"]) <= 60
    # A different client IP still has its own quota.
    other = TestClient(client.app, client=("198.51.100.1", 1))
    assert other.post("/ask", json=Q).status_code == 200


def test_ask_returns_429_after_per_day_limit() -> None:
    client = make_client(settings=Settings(rate_limit_per_minute=100, rate_limit_per_day=2))
    assert [client.post("/ask", json=Q).status_code for _ in range(3)] == [200, 200, 429]


def test_global_llm_cap_applies_across_ips() -> None:
    llm = FakeLLM()
    app = build_app(llm, settings=Settings(global_daily_llm_cap=2))
    codes = [
        TestClient(app, client=(f"198.51.100.{i}", 1)).post("/ask", json=Q).status_code
        for i in range(3)
    ]
    assert codes == [200, 200, 429]
    assert len(llm.calls) == 2
    response = TestClient(app, client=("198.51.100.9", 1)).post("/ask", json=Q)
    assert response.json() == {"detail": messages.GLOBAL_CAP_REACHED}


def test_moderation_block_does_not_consume_global_cap() -> None:
    app = build_app(moderator=FakeModerator("flagged"), settings=Settings(global_daily_llm_cap=1))
    client = TestClient(app, client=("198.51.100.1", 1))
    for _ in range(3):
        assert client.post("/ask", json=Q).status_code == 200
    app.dependency_overrides.clear()
    ok = build_app(settings=Settings(global_daily_llm_cap=1))
    ok.state.rate_limiter = app.state.rate_limiter
    assert TestClient(ok, client=("198.51.100.1", 1)).post("/ask", json=Q).status_code == 200


def test_validation_errors_do_not_consume_quota() -> None:
    client = make_client(settings=Settings(rate_limit_per_minute=1))
    for _ in range(3):
        assert client.post("/ask", json={"question": ""}).status_code == 422
    assert client.post("/ask", json=Q).status_code == 200


def test_health_is_not_rate_limited() -> None:
    client = make_client(settings=Settings(rate_limit_per_minute=1))
    assert all(client.get("/health").status_code == 200 for _ in range(5))


# --- client IP / proxies ----------------------------------------------------

TRUSTED = parse_networks(["10.0.0.0/8"])


@pytest.mark.parametrize(
    ("peer", "xff", "expected"),
    [
        ("203.0.113.5", "1.2.3.4", "203.0.113.5"),  # untrusted peer: header ignored
        ("10.0.0.2", "1.2.3.4", "1.2.3.4"),  # trusted proxy
        ("10.0.0.2", "6.6.6.6, 1.2.3.4", "1.2.3.4"),  # spoofed left entry ignored
        ("10.0.0.2", "1.2.3.4, 10.0.0.9", "1.2.3.4"),  # chain of trusted proxies
        ("10.0.0.2", "garbage", "10.0.0.2"),  # malformed: fall back to peer
        ("10.0.0.2", None, "10.0.0.2"),
        (None, "1.2.3.4", "unknown"),
    ],
)
def test_resolve_client_ip(peer: str | None, xff: str | None, expected: str) -> None:
    assert resolve_client_ip(peer, xff, TRUSTED) == expected


def test_spoofed_forwarded_for_cannot_bypass_limit_without_trusted_proxy() -> None:
    client = make_client(settings=Settings(rate_limit_per_minute=2))
    codes = [
        client.post("/ask", json=Q, headers={"X-Forwarded-For": f"1.2.3.{i}"}).status_code
        for i in range(3)
    ]
    assert codes == [200, 200, 429]


def test_trusted_proxy_forwarded_for_is_used_for_limits() -> None:
    settings = Settings(rate_limit_per_minute=1, trusted_proxies=["10.0.0.0/8"])
    client = make_client(settings=settings, client_ip="10.0.0.2")
    assert client.post("/ask", json=Q, headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 200
    assert client.post("/ask", json=Q, headers={"X-Forwarded-For": "2.2.2.2"}).status_code == 200
    assert client.post("/ask", json=Q, headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 429


def test_ip_hasher_is_salted_and_stable() -> None:
    a, b = IPHasher(SecretStr("salt-one-123")), IPHasher(SecretStr("salt-two-456"))
    assert a("1.2.3.4") == a("1.2.3.4") != b("1.2.3.4")
    assert "1.2.3.4" not in a("1.2.3.4")


def test_invalid_trusted_proxy_rejected() -> None:
    with pytest.raises(ValueError):
        Settings(trusted_proxies=["not-an-ip"])
