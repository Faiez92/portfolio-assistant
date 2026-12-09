"""FastAPI application entrypoint."""

import logging
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware

from app.config import Settings, get_settings
from app.llm.client import ChatClient, LLMError
from app.rag.prompt import build_messages
from app.rag.retriever import SearchResult, search
from app.schemas import AskRequest, AskResponse, Source

logger = logging.getLogger(__name__)

TOP_K = 5
UNAVAILABLE_MESSAGE = "The assistant is temporarily unavailable. Please try again later."

Retriever = Callable[[str, int], list[SearchResult]]


def get_retriever() -> Retriever:
    return lambda query, k: search(query, k=k)


def get_chat_client() -> ChatClient:
    return ChatClient()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    app = FastAPI(title=settings.app_name)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/ask", response_model=AskResponse)
    def ask(
        body: AskRequest,
        retriever: Annotated[Retriever, Depends(get_retriever)],
        llm: Annotated[ChatClient, Depends(get_chat_client)],
    ) -> AskResponse:
        try:
            chunks = retriever(body.question, TOP_K)
        except Exception as exc:  # embedding API or vector store failure
            logger.error("Retrieval failed: %s", type(exc).__name__)
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE_MESSAGE) from None

        try:
            answer = llm.complete(build_messages(body.question, chunks))
        except LLMError:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, UNAVAILABLE_MESSAGE) from None

        return AskResponse(
            answer=answer,
            sources=[Source(section=c["section"], score=round(c["score"], 3)) for c in chunks],
        )

    return app


app = create_app()
