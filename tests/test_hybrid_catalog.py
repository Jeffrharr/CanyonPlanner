"""
Tests for hybrid_filter_canyons() in catalog.py.

All tests inject a controlled _canyon_pool so they never touch the real scraped
catalog on disk. index_exists and query_similar are monkeypatched at the
canyon_planner.catalog level (where they're imported) to return deterministic
values without any chromadb or model involvement.
"""

from __future__ import annotations

import pytest

from canyon_planner.catalog import CanyonSpec


# ---------------------------------------------------------------------------
# Shared test data
# ---------------------------------------------------------------------------

def _make_canyon(
    name: str,
    experience_level: str = "intermediate",
    duration: float = 4.0,
) -> CanyonSpec:
    return CanyonSpec(
        name=name,
        region="Zion",
        trailhead_lat=37.2,
        trailhead_lon=-112.9,
        experience_level=experience_level,
        typical_duration_hours=duration,
        search_terms=[f"{name} canyoneeringusa.com"],
        watershed_regions=["Zion"],
    )


# 5 intermediate canyons — all pass hard filters when experience=["intermediate"]
_INTER = [_make_canyon(f"I-{n}") for n in ["Alpha", "Beta", "Gamma", "Delta", "Epsilon"]]

# 5 expert canyons — all fail experience filter when experience=["intermediate"]
_EXPERT = [_make_canyon(f"E-{n}", experience_level="expert") for n in
           ["Zeta", "Eta", "Theta", "Iota", "Kappa"]]

_ALL_TEN = _INTER + _EXPERT

# Semantic ranking returned by the mock: intermediates and experts interleaved.
# Walking this order, Tier 1 = [I-Alpha, I-Beta, I-Gamma, I-Delta, I-Epsilon],
# Tier 2 = [E-Zeta, E-Eta, E-Theta, E-Iota, E-Kappa].
_INTERLEAVED = [
    "I-Alpha", "E-Zeta", "I-Beta", "E-Eta", "I-Gamma",
    "E-Theta", "I-Delta", "E-Iota", "I-Epsilon", "E-Kappa",
]

# Standard call kwargs used across most tests
_HARD_PARAMS = dict(
    prompt="technical slot canyon",
    max_duration=6.0,
    experience=["intermediate"],
    drive_times={},
    max_drive_hours=8.0,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _names(canyons: list[CanyonSpec]) -> list[str]:
    return [c.name for c in canyons]


# ---------------------------------------------------------------------------
# Fallback behaviour (index absent)
# ---------------------------------------------------------------------------

def test_falls_back_when_no_index(monkeypatch):
    """When the vector index doesn't exist, returns hard-filter results only."""
    import canyon_planner.catalog as catalog

    monkeypatch.setattr(catalog, "index_exists", lambda: False)

    from canyon_planner.catalog import hybrid_filter_canyons

    result = hybrid_filter_canyons(
        **_HARD_PARAMS,
        max_candidates=5,
        n_wildcards=2,
        _canyon_pool=_ALL_TEN,
    )

    assert result.medium_matches == []
    # Fallback runs the hard filter — all intermediates pass
    assert all(c.experience_level == "intermediate" for c in result.candidates)


def test_fallback_medium_matches_empty(monkeypatch):
    """medium_matches is always [] when falling back to hard-filter mode."""
    import canyon_planner.catalog as catalog

    monkeypatch.setattr(catalog, "index_exists", lambda: False)

    from canyon_planner.catalog import hybrid_filter_canyons

    result = hybrid_filter_canyons(
        **_HARD_PARAMS,
        _canyon_pool=_ALL_TEN,
    )
    assert result.medium_matches == []


# ---------------------------------------------------------------------------
# Tier 1 — hard-filtered candidates
# ---------------------------------------------------------------------------

def test_tier1_fills_main_pool(monkeypatch):
    """When ≥ max_candidates hard matches exist, candidates contains only Tier 1."""
    import canyon_planner.catalog as catalog

    monkeypatch.setattr(catalog, "index_exists", lambda: True)
    monkeypatch.setattr(catalog, "query_similar", lambda p, n_results: _INTERLEAVED)

    from canyon_planner.catalog import hybrid_filter_canyons

    result = hybrid_filter_canyons(
        **_HARD_PARAMS,
        max_candidates=5,
        n_wildcards=2,
        _canyon_pool=_ALL_TEN,
    )

    assert len(result.candidates) == 5
    assert all(c.experience_level == "intermediate" for c in result.candidates)


def test_respects_max_candidates_cap(monkeypatch):
    """candidates never exceeds max_candidates even with many hard matches."""
    import canyon_planner.catalog as catalog

    monkeypatch.setattr(catalog, "index_exists", lambda: True)
    monkeypatch.setattr(catalog, "query_similar", lambda p, n_results: _INTERLEAVED)

    from canyon_planner.catalog import hybrid_filter_canyons

    result = hybrid_filter_canyons(
        **_HARD_PARAMS,
        max_candidates=3,
        n_wildcards=0,
        _canyon_pool=_ALL_TEN,
    )

    assert len(result.candidates) == 3


def test_semantic_order_preserved_within_tier1(monkeypatch):
    """Tier 1 candidates follow the semantic ranking order."""
    import canyon_planner.catalog as catalog

    monkeypatch.setattr(catalog, "index_exists", lambda: True)
    monkeypatch.setattr(catalog, "query_similar", lambda p, n_results: _INTERLEAVED)

    from canyon_planner.catalog import hybrid_filter_canyons

    result = hybrid_filter_canyons(
        **_HARD_PARAMS,
        max_candidates=5,
        n_wildcards=0,
        _canyon_pool=_ALL_TEN,
    )

    # Tier 1 canyons appear in the same relative order as in _INTERLEAVED
    assert _names(result.candidates) == ["I-Alpha", "I-Beta", "I-Gamma", "I-Delta", "I-Epsilon"]


# ---------------------------------------------------------------------------
# Tier 2 — gap-filling from semantic near-misses
# ---------------------------------------------------------------------------

def test_tier2_fills_gap_when_few_hard_matches(monkeypatch):
    """When hard matches < max_candidates, Tier 2 fills the remainder."""
    import canyon_planner.catalog as catalog

    # Only 3 intermediates in the pool
    three_inter = _INTER[:3] + _EXPERT
    order = [
        "I-Alpha", "E-Zeta", "I-Beta", "E-Eta", "I-Gamma",
        "E-Theta", "E-Iota", "E-Kappa",
    ]

    monkeypatch.setattr(catalog, "index_exists", lambda: True)
    monkeypatch.setattr(catalog, "query_similar", lambda p, n_results: order)

    from canyon_planner.catalog import hybrid_filter_canyons

    result = hybrid_filter_canyons(
        **_HARD_PARAMS,
        max_candidates=5,
        n_wildcards=2,
        _canyon_pool=three_inter,
    )

    # Pool filled to 5: 3 from Tier 1 + 2 from Tier 2
    assert len(result.candidates) == 5
    tier1_names = {"I-Alpha", "I-Beta", "I-Gamma"}
    tier2_names = {"E-Zeta", "E-Eta"}
    assert tier1_names <= set(_names(result.candidates))
    assert tier2_names <= set(_names(result.candidates))


def test_tier1_comes_before_tier2_in_candidates(monkeypatch):
    """All Tier 1 canyons appear before any Tier 2 fills in candidates."""
    import canyon_planner.catalog as catalog

    three_inter = _INTER[:3] + _EXPERT
    order = [
        "I-Alpha", "E-Zeta", "I-Beta", "E-Eta", "I-Gamma",
        "E-Theta", "E-Iota", "E-Kappa",
    ]

    monkeypatch.setattr(catalog, "index_exists", lambda: True)
    monkeypatch.setattr(catalog, "query_similar", lambda p, n_results: order)

    from canyon_planner.catalog import hybrid_filter_canyons

    result = hybrid_filter_canyons(
        **_HARD_PARAMS,
        max_candidates=5,
        n_wildcards=0,
        _canyon_pool=three_inter,
    )

    names = _names(result.candidates)
    # First 3 must all be intermediate (Tier 1)
    assert all(result.candidates[i].experience_level == "intermediate" for i in range(3))
    # Remaining slots are Tier 2
    assert all(result.candidates[i].experience_level == "expert" for i in range(3, len(names)))


def test_empty_hard_filter_fills_candidates_from_tier2(monkeypatch):
    """If zero canyons pass hard filters, candidates are filled entirely from Tier 2."""
    import canyon_planner.catalog as catalog

    experts_only = _EXPERT  # no intermediates
    order = ["E-Zeta", "E-Eta", "E-Theta", "E-Iota", "E-Kappa"]

    monkeypatch.setattr(catalog, "index_exists", lambda: True)
    monkeypatch.setattr(catalog, "query_similar", lambda p, n_results: order)

    from canyon_planner.catalog import hybrid_filter_canyons

    result = hybrid_filter_canyons(
        **_HARD_PARAMS,
        max_candidates=3,
        n_wildcards=0,
        _canyon_pool=experts_only,
    )

    assert len(result.candidates) == 3
    assert all(c.experience_level == "expert" for c in result.candidates)


# ---------------------------------------------------------------------------
# Medium matches (semantic-only extras)
# ---------------------------------------------------------------------------

def test_medium_matches_returned_separately(monkeypatch):
    """Semantic-only extras appear in medium_matches, not in candidates."""
    import canyon_planner.catalog as catalog

    monkeypatch.setattr(catalog, "index_exists", lambda: True)
    monkeypatch.setattr(catalog, "query_similar", lambda p, n_results: _INTERLEAVED)

    from canyon_planner.catalog import hybrid_filter_canyons

    result = hybrid_filter_canyons(
        **_HARD_PARAMS,
        max_candidates=5,
        n_wildcards=2,
        _canyon_pool=_ALL_TEN,
    )

    assert len(result.medium_matches) == 2
    candidate_names = set(_names(result.candidates))
    assert all(c.name not in candidate_names for c in result.medium_matches)


def test_medium_matches_dont_duplicate_candidates(monkeypatch):
    """No canyon name appears in both candidates and medium_matches."""
    import canyon_planner.catalog as catalog

    monkeypatch.setattr(catalog, "index_exists", lambda: True)
    monkeypatch.setattr(catalog, "query_similar", lambda p, n_results: _INTERLEAVED)

    from canyon_planner.catalog import hybrid_filter_canyons

    result = hybrid_filter_canyons(
        **_HARD_PARAMS,
        max_candidates=5,
        n_wildcards=2,
        _canyon_pool=_ALL_TEN,
    )

    candidate_names = set(_names(result.candidates))
    medium_names = set(_names(result.medium_matches))
    assert candidate_names.isdisjoint(medium_names)


def test_no_duplicates_within_candidates(monkeypatch):
    """candidates list contains unique canyon names."""
    import canyon_planner.catalog as catalog

    monkeypatch.setattr(catalog, "index_exists", lambda: True)
    monkeypatch.setattr(catalog, "query_similar", lambda p, n_results: _INTERLEAVED)

    from canyon_planner.catalog import hybrid_filter_canyons

    result = hybrid_filter_canyons(
        **_HARD_PARAMS,
        max_candidates=5,
        n_wildcards=2,
        _canyon_pool=_ALL_TEN,
    )

    names = _names(result.candidates)
    assert len(names) == len(set(names))


def test_n_wildcards_zero_gives_empty_medium_matches(monkeypatch):
    """n_wildcards=0 always produces medium_matches=[]."""
    import canyon_planner.catalog as catalog

    monkeypatch.setattr(catalog, "index_exists", lambda: True)
    monkeypatch.setattr(catalog, "query_similar", lambda p, n_results: _INTERLEAVED)

    from canyon_planner.catalog import hybrid_filter_canyons

    result = hybrid_filter_canyons(
        **_HARD_PARAMS,
        max_candidates=5,
        n_wildcards=0,
        _canyon_pool=_ALL_TEN,
    )

    assert result.medium_matches == []


def test_n_wildcards_caps_medium_matches(monkeypatch):
    """medium_matches length never exceeds n_wildcards."""
    import canyon_planner.catalog as catalog

    monkeypatch.setattr(catalog, "index_exists", lambda: True)
    monkeypatch.setattr(catalog, "query_similar", lambda p, n_results: _INTERLEAVED)

    from canyon_planner.catalog import hybrid_filter_canyons

    for n in (0, 1, 2, 3):
        result = hybrid_filter_canyons(
            **_HARD_PARAMS,
            max_candidates=5,
            n_wildcards=n,
            _canyon_pool=_ALL_TEN,
        )
        assert len(result.medium_matches) <= n
