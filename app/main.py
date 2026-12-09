"""FastAPI application entrypoint."""

import logging
from collections.abc import Callable
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import messages
from app.config import Settings, get_settings
from app.llm.client import ChatClient, LLMError
from app.llm.moderation import Moderator
from app.logging_config import configure_logging
from app.middleware import install_middleware
from app.rag.prompt import build_messages
from app.rag.retriever import SearchResult, search
from app.rag.sources import select_sources
from app.schemas import AskRequest, AskResponse, Source
from app.security.client_ip import IPHasher
from app.security.rate_limit import RateLimiter, RateLimitExceeded

logger = logging.getLogger(__name__)

TOP_K = 5
UNAVAILABLE_MESSAGE = messages.UNAVAILABLE  # kept for backwards-compatible imports

Retriever = Callable[[str, int], list[SearchResult]]


def get_retriever() -> Retriever:
    return lambda query, k: search(query, k=k)


@lru_cache
def get_chat_client() -> ChatClient:
    return ChatClient()


@lru_cache
def get_moderator() -> Moderator:
    return Moderator()


def get_rate_limiter(request: Request) -> RateLimiter:
    return request.app.state.rate_limiter


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    docs = not settings.is_production
    app = FastAPI(
        title=settings.app_name,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.rate_limiter = RateLimiter(
        per_minute=settings.rate_limit_per_minute,
        per_day=settings.rate_limit_per_day,
        global_daily_cap=settings.global_daily_llm_cap,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
        expose_headers=["X-Request-ID", "Retry-After"],
    )
    # Added last so it wraps CORS: every response (incl. preflight and 429) gets headers + logs.
    install_middleware(app, settings, IPHasher(settings.ip_hash_salt))

    @app.exception_handler(RateLimitExceeded)
    async def rate_limited(request: Request, exc: RateLimitExceeded) -> JSONResponse:
        logger.warning("Rate limit exceeded", extra={"scope": exc.scope})
        detail = messages.CLIENT_RATE_LIMITED if exc.scope == "client" else messages.GLOBAL_CAP_REACHED
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={"detail": detail},
            headers={"Retry-After": str(exc.retry_after)},
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post(
        "/ask",
        response_model=AskResponse,
        responses={429: {"description": "Rate limited"}, 503: {"description": "LLM unavailable"}},
    )
    def ask(
        body: AskRequest,
        request: Request,
        retriever: Annotated[Retriever, Depends(get_retriever)],
        llm: Annotated[ChatClient, Depends(get_chat_client)],
        moderator: Annotated[Moderator, Depends(get_moderator)],
        limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
    ) -> AskResponse:
        limiter.hit_client(request.state.ip_hash)
        limiter.ensure_llm_budget()

        log = {"question_length": len(body.question)}
        moderation = moderator.check(body.question)
        log["moderation"] = moderation
        if moderation == "flagged":
            logger.info("ask blocked", extra=log)
            return AskResponse(answer=messages.BLOCKED, sources=[])

        try:
            chunks = retriever(body.question, TOP_K)
        except Exception as exc:  # embedding API or vector store failure
            logger.error("Retrieval failed", extra={**log, "error": type(exc).__name__})
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, messages.UNAVAILABLE) from None

        limiter.consume_llm_call()
        try:
            answer = llm.complete(build_messages(body.question, chunks))
        except LLMError:
            logger.error("ask failed: LLM unavailable", extra=log)
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, messages.UNAVAILABLE) from None

        sources = select_sources(chunks)
        logger.info(
            "ask answered",
            extra={
                **log,
                "chunks": len(chunks),
                "top_score": round(chunks[0]["score"], 3) if chunks else None,
                "sources_returned": len(sources),
                "answer_length": len(answer),
            },
        )
        return AskResponse(
            answer=answer,
            sources=[Source(section=c["section"], score=round(c["score"], 3)) for c in sources],
        )

    return app


configure_logging(get_settings())
app = create_app()
