"""
Tests for canyon_planner/rtr_scraper.py — private parsing helpers.

These tests use the private _parse_rappels function directly; the underscore
prefix is a convention, not a hard boundary. Testing parsing logic in isolation
is faster and more precise than testing through the full scrape pipeline.
"""
from __future__ import annotations

import pytest

from canyon_planner.rtr_scraper import _parse_rappels


# ---------------------------------------------------------------------------
# _parse_rappels
# ---------------------------------------------------------------------------

def test_parse_rappels_standard():
    """Plain 'N to X m (Y ft.)' format returns (N, Y)."""
    assert _parse_rappels("3 to 25 m ( 83 ft. )") == (3, 83)


def test_parse_rappels_n_plus():
    """'N+ to X m (Y ft.)' format (Shenanigans-style) returns (N, Y), not (0, Y)."""
    assert _parse_rappels("2+ to 16 m ( 53 ft. )") == (2, 53)


def test_parse_rappels_up_to():
    """'Up to X m (Y ft.)' returns (None, Y) — max known but count unspecified.

    This is an inconsistent state: max_rappel_ft is known but num_drops is not.
    The calling code in _parse_trip_page logs a WARNING for this case so it can
    be manually reviewed against the source page.
    """
    num_drops, max_rappel_ft = _parse_rappels("Up to 15 m ( 50 ft. )")
    assert num_drops is None
    assert max_rappel_ft == 50


def test_parse_rappels_single_drop():
    """Single-drop canyon: count 1 is extracted correctly."""
    assert _parse_rappels("1 to 10 m ( 33 ft. )") == (1, 33)


def test_parse_rappels_empty_string():
    """Empty RAPPELS field → (None, None)."""
    assert _parse_rappels("") == (None, None)


def test_parse_rappels_no_ft():
    """String with count but no ft value → count parsed, max is None."""
    num_drops, max_rappel_ft = _parse_rappels("3 to 25 m")
    assert num_drops == 3
    assert max_rappel_ft is None


def test_parse_rappels_unrecognised():
    """Completely unrecognised string → (None, None)."""
    assert _parse_rappels("various technical sections") == (None, None)
