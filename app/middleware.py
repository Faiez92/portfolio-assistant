"""Request id, access logging, client IP hashing and security headers."""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

from app.config import Settings
from app.logging_config import request_id_var
from app.security.client_ip import IPHasher, parse_networks, resolve_client_ip

access_logger = logging.getLogger("app.access")

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")

BASE_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cache-Control": "no-store",
}
STRICT_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
HSTS = "max-age=31536000; includeSubDomains"


def install_middleware(app: FastAPI, settings: Settings, hasher: IPHasher) -> None:
    trusted = parse_networks(settings.trusted_proxies)

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get("x-request-id", "")
        request_id = incoming if _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        peer = request.client.host if request.client else None
        ip = resolve_client_ip(peer, request.headers.get("x-forwarded-for"), trusted)
        request.state.ip_hash = hasher(ip)
        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers["X-Request-ID"] = request_id
            response.headers.update(BASE_SECURITY_HEADERS)
            # Swagger UI needs scripts/styles; only reachable outside production.
            if not request.url.path.startswith(DOCS_PATHS):
                response.headers["Content-Security-Policy"] = STRICT_CSP
            if settings.is_production:
                response.headers["Strict-Transport-Security"] = HSTS
            return response
        finally:
            access_logger.info(
                "request",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": status_code,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                    "ip_hash": request.state.ip_hash,
                },
            )
            request_id_var.reset(token)
