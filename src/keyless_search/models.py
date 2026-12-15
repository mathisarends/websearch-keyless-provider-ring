from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

# Keeps one verbose provider from flooding the caller, which is often an LLM's context window.
_MAX_SNIPPET_CHARS = 1000


class ProviderName(StrEnum):
    EXA = "exa"
    KEENABLE = "keenable"
    PARALLEL = "parallel"
    FIRECRAWL = "firecrawl"


class SearchQuery(BaseModel):
    """A validated request. Invalid input never reaches a provider, so it cannot trip a breaker."""

    model_config = ConfigDict(frozen=True)

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    limit: Annotated[int, Field(ge=1, le=10)] = 5


class SearchHit(BaseModel):
    url: str = Field(min_length=1)
    title: str = ""
    snippet: str = ""

    @field_validator("snippet")
    @classmethod
    def cap_snippet(cls, snippet: str) -> str:
        return snippet[:_MAX_SNIPPET_CHARS]


class SearchResult(BaseModel):
    provider: ProviderName
    hits: list[SearchHit]
