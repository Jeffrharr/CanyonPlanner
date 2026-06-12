"""
Data quality tests — assert invariants on the live scraped data on disk.

These tests load real cache files and fail loudly if the data contains
inconsistencies that indicate a scraper bug or bad source data. They require
canyon-planner-scrape (and optionally canyon-planner-scrape-rtr) to have been
run at least once; if the files are missing, tests are skipped rather than
erroring so CI on a fresh machine doesn't break.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from canyon_planner.catalog import CANYONS

_SPEC_PATH = Path.home() / ".cache" / "canyon-planner" / "canyon_specs.json"

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def specs() -> dict:
    if not _SPEC_PATH.exists():
        pytest.skip("canyon_specs.json not found — run canyon-planner-scrape first")
    return json.loads(_SPEC_PATH.read_text())


# ---------------------------------------------------------------------------
# Spec cache invariants
# ---------------------------------------------------------------------------

def test_no_rappel_height_without_count(specs):
    """num_drops=None with max_rappel_ft set is a data inconsistency.

    If we know the maximum drop height, we must have at least some rappel data —
    a None count alongside a known height means the scraper failed to parse the
    count field. Every such entry needs manual verification against the source page.
    """
    bad = [
        name
        for name, s in specs.items()
        if s.get("num_drops") is None and s.get("max_rappel_ft") is not None
    ]
    assert bad == [], (
        f"{len(bad)} spec entries have max_rappel_ft set but num_drops=None "
        f"(inconsistent — check source pages): {bad}"
    )


def test_no_height_when_drops_known(specs):
    """num_drops > 0 with max_rappel_ft=0 or None is suspicious.

    A canyon with a known positive rappel count but no recorded height likely
    had its height field silently zeroed or omitted by the scraper.
    """
    bad = [
        (name, s["num_drops"], s.get("max_rappel_ft"))
        for name, s in specs.items()
        if s.get("num_drops") and not s.get("max_rappel_ft")
    ]
    assert bad == [], (
        f"{len(bad)} spec entries have num_drops > 0 but max_rappel_ft missing/zero: {bad}"
    )


def test_all_specs_have_technical_rating(specs):
    """Every spec entry must have a non-empty technical_rating string."""
    bad = [name for name, s in specs.items() if not s.get("technical_rating")]
    assert bad == [], f"{len(bad)} spec entries are missing technical_rating: {bad}"


# ---------------------------------------------------------------------------
# Catalog invariants (loaded from disk via catalog.CANYONS)
# ---------------------------------------------------------------------------

# Rough bounding box for Utah canyoneering country.
# Extends slightly into adjacent Nevada/Colorado/Arizona border areas.
_LAT_MIN, _LAT_MAX = 36.0, 42.5
_LON_MIN, _LON_MAX = -115.0, -108.5


def test_catalog_coordinates_within_utah_region():
    """Every canyon trailhead must be within the Utah canyoneering bounding box.

    Coordinates outside this range almost certainly indicate a geocoding error
    (Nominatim returned a wrong result or no result was found and a fallback
    region-centre was used incorrectly).
    """
    bad = [
        (c.name, c.trailhead_lat, c.trailhead_lon)
        for c in CANYONS
        if not (_LAT_MIN <= c.trailhead_lat <= _LAT_MAX)
        or not (_LON_MIN <= c.trailhead_lon <= _LON_MAX)
    ]
    assert bad == [], (
        f"{len(bad)} canyons have coordinates outside the expected Utah region: {bad}"
    )


def test_catalog_durations_positive():
    """Every catalog entry must have a positive typical_duration_hours."""
    bad = [(c.name, c.typical_duration_hours) for c in CANYONS if c.typical_duration_hours <= 0]
    assert bad == [], f"{len(bad)} canyons have non-positive duration: {bad}"


def test_catalog_experience_levels_valid():
    """Every catalog entry must have a valid ExperienceLevel value."""
    valid = {"beginner", "intermediate", "expert"}
    bad = [(c.name, c.experience_level) for c in CANYONS if c.experience_level not in valid]
    assert bad == [], f"{len(bad)} canyons have invalid experience_level: {bad}"


def test_catalog_names_nonempty():
    """No canyon entry should have a blank name."""
    bad = [c for c in CANYONS if not c.name or not c.name.strip()]
    assert bad == [], f"{len(bad)} catalog entries have empty names"
