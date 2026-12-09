"""Request/response models for the public API."""

from pydantic import BaseModel, ConfigDict, Field


class AskRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=1, max_length=500)


class Source(BaseModel):
    section: str
    score: float


class AskResponse(BaseModel):
    answer: str
    sources: list[Source]
