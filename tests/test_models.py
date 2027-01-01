from keyless_search import SearchHit


def test_long_snippet_is_cut_so_it_cannot_flood_a_context_window() -> None:
    hit = SearchHit(url="https://python.org", snippet="x" * 1001)
    assert hit.snippet == "x" * 1000
