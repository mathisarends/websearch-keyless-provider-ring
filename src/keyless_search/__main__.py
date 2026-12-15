import argparse
import asyncio
import logging

import httpx2
from pydantic import ValidationError

from keyless_search import ProviderError, SearchResult, WebSearch


async def _search(text: str, limit: int) -> SearchResult:
    async with httpx2.AsyncClient(
        headers={"User-Agent": "keyless-search"}
    ) as http_client:
        web_search = WebSearch(http_client)
        return await web_search.search(text, limit)


def _print_result(result: SearchResult) -> None:
    print(f"Answered by {result.provider}\n")
    for hit in result.hits:
        print(f"{hit.title or hit.url}\n  {hit.url}\n  {hit.snippet[:200]}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Search the web without API keys.")
    parser.add_argument("query")
    parser.add_argument("--limit", type=int, default=5, help="1 to 10 hits")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    try:
        result = asyncio.run(_search(args.query, args.limit))
    except (ProviderError, ValidationError) as error:
        raise SystemExit(str(error)) from error
    _print_result(result)


if __name__ == "__main__":
    main()
