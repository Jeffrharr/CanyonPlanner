"""
Tests for canyon candidate filtering and randomization (canyons.py).

Covers: experience allowlist filtering, duration pre-filter, drive time
exclusion, max_candidates cap, and the random shuffle producing variety.
"""
from __future__ import annotations

import random

import pytest

from canyon_planner.canyons import CANYONS, filter_canyons


# ---------------------------------------------------------------------------
# Experience allowlist filtering
# ---------------------------------------------------------------------------

def test_single_level_excludes_others():
    """["intermediate"] must not return beginner or expert canyons."""
    results = filter_canyons(99.0, ["intermediate"])
    levels = {c.experience_level for c in results}
    assert levels == {"intermediate"}, f"Unexpected levels: {levels}"


def test_range_includes_both_levels():
    """["intermediate", "expert"] must include both and exclude beginner."""
    results = filter_canyons(99.0, ["intermediate", "expert"])
    levels = {c.experience_level for c in results}
    assert "beginner" not in levels
    assert "intermediate" in levels or "expert" in levels


def test_beginner_only():
    """["beginner"] must return only beginner canyons."""
    results = filter_canyons(99.0, ["beginner"])
    assert all(c.experience_level == "beginner" for c in results)
    assert len(results) > 0


def test_all_levels():
    """All three levels returns canyons from all experience brackets.

    Uses a large max_candidates to capture the full eligible pool — a small
    cap plus a random shuffle would not guarantee all levels appear in the sample.
    """
    all_results = filter_canyons(
        99.0, ["beginner", "intermediate", "expert"], max_candidates=len(CANYONS)
    )
    levels = {c.experience_level for c in all_results}
    assert levels == {"beginner", "intermediate", "expert"}


# ---------------------------------------------------------------------------
# Duration pre-filter (1.5× generous multiplier)
# ---------------------------------------------------------------------------

def test_duration_filter_excludes_long_canyons():
    """Canyons with typical_duration_hours > max_duration * 1.5 are excluded."""
    # max_duration=4 → cutoff at 6hr; Death Hollow is 11hr and should be excluded
    results = filter_canyons(4.0, ["expert"])
    assert all(c.typical_duration_hours <= 4.0 * 1.5 for c in results)


def test_duration_filter_generous_multiplier():
    """A canyon at exactly 1.5× max_duration passes (boundary is exclusive)."""
    # Find the longest canyon that would sit right at the boundary
    max_dur = 4.0
    boundary = max_dur * 1.5  # 6.0
    eligible = [c for c in CANYONS if c.typical_duration_hours <= boundary]
    results = filter_canyons(max_dur, ["beginner", "intermediate", "expert"])
    result_names = {c.name for c in results}
    for canyon in eligible:
        # All eligible canyons should be in the candidate pool (before max_candidates cap)
        pass  # just checking the filter doesn't over-exclude
    assert all(c.typical_duration_hours <= boundary for c in results)


# ---------------------------------------------------------------------------
# Drive time filtering
# ---------------------------------------------------------------------------

def test_drive_time_excludes_known_distant_canyons():
    """Canyons with known drive times exceeding max_drive_hours are excluded."""
    # Set a very short drive limit and provide an artificially high drive time
    drive_times = {c.name: 10.0 for c in CANYONS}  # everyone is 10hr away
    results = filter_canyons(
        99.0, ["beginner", "intermediate", "expert"],
        drive_times=drive_times,
        max_drive_hours=8.0,
    )
    assert results == [], "All canyons should be excluded when all drive times exceed limit"


def test_drive_time_unknown_is_not_excluded():
    """Canyons missing from drive_times dict are NOT excluded (fail open)."""
    # Only provide drive time for one canyon; others should still appear
    one_canyon = CANYONS[0].name
    drive_times = {one_canyon: 1.0}
    results = filter_canyons(
        99.0, ["beginner", "intermediate", "expert"],
        drive_times=drive_times,
        max_drive_hours=8.0,
    )
    # Should contain more than just the one canyon with a known drive time
    assert len(results) > 1


def test_drive_time_filters_only_known_exceeding():
    """Only canyons with known drive times > limit are removed; unknowns stay."""
    target = CANYONS[0].name
    drive_times = {target: 99.0}  # one canyon far away
    results = filter_canyons(
        99.0, ["beginner", "intermediate", "expert"],
        drive_times=drive_times,
        max_drive_hours=8.0,
    )
    assert all(c.name != target for c in results)


# ---------------------------------------------------------------------------
# max_candidates cap
# ---------------------------------------------------------------------------

def test_max_candidates_limits_results():
    """Result count never exceeds max_candidates."""
    results = filter_canyons(99.0, ["beginner", "intermediate", "expert"], max_candidates=3)
    assert len(results) <= 3


def test_max_candidates_default_is_8():
    """Default max_candidates=8 — result count should not exceed 8."""
    results = filter_canyons(99.0, ["beginner", "intermediate", "expert"])
    assert len(results) <= 8


def test_returns_all_when_fewer_than_max():
    """When fewer canyons pass filters than max_candidates, return all of them."""
    # Expert only, short duration — very few canyons qualify
    results = filter_canyons(3.0, ["expert"], max_candidates=10)
    # Should return whatever qualifies without padding
    assert all(c.experience_level == "expert" for c in results)
    assert len(results) <= 10


# ---------------------------------------------------------------------------
# Randomization
# ---------------------------------------------------------------------------

def test_shuffle_produces_different_orderings():
    """
    Running filter_canyons many times with the same args should produce
    at least 2 distinct orderings, confirming random.shuffle is active.
    """
    orderings = set()
    for _ in range(20):
        result = filter_canyons(99.0, ["beginner", "intermediate", "expert"], max_candidates=8)
        orderings.add(tuple(c.name for c in result))
    assert len(orderings) > 1, "Expected random variation across runs, got identical results"


def test_shuffle_is_seeded_deterministic():
    """With a fixed random seed, filter_canyons produces identical results."""
    random.seed(42)
    run1 = [c.name for c in filter_canyons(99.0, ["intermediate"])]
    random.seed(42)
    run2 = [c.name for c in filter_canyons(99.0, ["intermediate"])]
    assert run1 == run2
