"""One adapter for each search API that works without a key.

An adapter turns a SearchQuery into one vendor request and the answer into
SearchHits. It sends and parses through ``http`` and ``mcp``, so its failures
already follow the ring's error contract.
"""

from .exa import Exa
from .firecrawl import Firecrawl
from .keenable import Keenable
from .parallel import Parallel

__all__ = ["Exa", "Firecrawl", "Keenable", "Parallel"]
