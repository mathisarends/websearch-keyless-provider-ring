from pydantic import AliasChoices, BaseModel, Field

from keyless_search.models import SearchHit


class VendorHit(BaseModel):
    """The hit shape that Keenable, Parallel and Firecrawl share, apart from the snippet's field name."""

    url: str = Field(min_length=1)
    title: str = ""
    snippet: str = Field(
        default="", validation_alias=AliasChoices("snippet", "description")
    )
    excerpts: list[str] = Field(default_factory=list)


class VendorResults(BaseModel):
    results: list[VendorHit]


def to_search_hits(vendor_hits: list[VendorHit], limit: int) -> list[SearchHit]:
    return [
        SearchHit(
            url=hit.url,
            title=hit.title,
            snippet=hit.snippet or " ".join(hit.excerpts),
        )
        for hit in vendor_hits[:limit]
    ]
