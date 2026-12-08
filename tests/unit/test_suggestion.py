from __future__ import annotations

import pytest

from domain.suggestion import Suggestion


def test_suggestion_construct_and_compare() -> None:
    """Suggestion value objects store fields, compare by value, and are immutable."""
    comp = {
        "prefix_match": 1.0,
        "scope_relevance": 0.8,
        "symbol_similarity": 0.9,
        "syntax_compatibility": 1.0,
        "reference_proximity": 0.5,
    }
    s1 = Suggestion(
        text="tition(arr, low, high)",
        full="partition(arr, low, high)",
        provenance_file="sort_ref.c",
        provenance_line=15,
        reason="Matched function signature `partition(` in this scope",
        score=0.87,
        components=comp,
    )
    s2 = Suggestion(
        text="tition(arr, low, high)",
        full="partition(arr, low, high)",
        provenance_file="sort_ref.c",
        provenance_line=15,
        reason="Matched function signature `partition(` in this scope",
        score=0.87,
        components=dict(comp),
    )
    assert s1 == s2
    assert s1.text == "tition(arr, low, high)"
    assert s1.provenance_line == 15

    with pytest.raises(AttributeError):
        s1.score = 0.5  # type: ignore[misc]
