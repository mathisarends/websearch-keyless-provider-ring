"""Adapters for search APIs that need no API key.

Each adapter maps a SearchQuery onto one vendor API and reports failures through
the ring's error contract: ProviderUnavailableError for an outage, a quota limit
or a malformed answer, RequestRejectedError for a request the vendor refuses.
"""

from .exa import Exa
from .firecrawl import Firecrawl
from .keenable import Keenable
from .parallel import Parallel

__all__ = ["Exa", "Firecrawl", "Keenable", "Parallel"]
