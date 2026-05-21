"""
Tests for the three file-based caches: specs, conditions, and flash flood (cache.py).

Covers: load/save round-trips, TTL expiry, update_from_recommendations filtering,
and graceful handling of missing or corrupt cache files.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

import canyon_planner.cache as cache_module
from canyon_planner.cache import (
    load,
    load_conditions,
    load_flash_flood,
    save,
    save_conditions,
    save_flash_flood,
    update_conditions_from_recommendations,
    update_flash_flood_from_recommendations,
    update_from_recommendations,
    TTL_DAYS,
    CONDITIONS_TTL_HOURS,
    FLASH_FLOOD_TTL_HOURS,
)
from canyon_planner.models import CanyonRecommendation


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ts(offset_hours: float = 0.0) -> str:
    """Return an ISO timestamp offset_hours from now (negative = in the past)."""
    return (datetime.now(timezone.utc) + timedelta(hours=offset_hours)).isoformat()


def _make_rec(**overrides) -> CanyonRecommendation:
    """Build a minimal CanyonRecommendation with sensible defaults."""
    base = dict(
        canyon="Neon Canyon",
        region="Escalante",
        description="Golden Cathedral.",
        drive_time_hours=3.0,
        duration_hours=6.5,
        technical_rating="3B III",
        num_drops=3,
        max_rappel_ft=60,
        danger_rating=None,
        pothole=True,
        permit_required=False,
        permit_available=None,
        flash_flood_risk="low",
        flash_flood_notes="No active alerts.",
        conditions_summary="Potholes waist-deep as of May 15.",
        conditions_source="RoadTrip Ryan, May 15 2026",
        conditions_age_days=5,
        recommended=True,
        caveats=[],
    )
    base.update(overrides)
    return CanyonRecommendation(**base)


# ---------------------------------------------------------------------------
# Fixtures: redirect cache paths to tmp_path
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    """
    Redirect all three cache file paths to a temporary directory so tests
    never touch the real user cache and don't interfere with each other.
    """
    monkeypatch.setattr(cache_module, "CACHE_FILE", tmp_path / "specs.json")
    monkeypatch.setattr(cache_module, "CONDITIONS_CACHE_FILE", tmp_path / "conditions.json")
    monkeypatch.setattr(cache_module, "FLASH_FLOOD_CACHE_FILE", tmp_path / "flash_flood.json")


# ---------------------------------------------------------------------------
# Specs cache
# ---------------------------------------------------------------------------

def test_load_returns_empty_when_no_file():
    assert load() == {}


def test_save_and_load_roundtrip():
    entry = {"technical_rating": "3B", "num_drops": 2, "max_rappel_ft": 40,
             "danger_rating": None, "description": "Nice.", "pothole": True,
             "permit_required": False, "cached_at": _ts()}
    save({"Neon Canyon": entry})
    result = load()
    assert "Neon Canyon" in result
    assert result["Neon Canyon"]["technical_rating"] == "3B"


def test_load_excludes_expired_specs():
    """Entries older than TTL_DAYS are not returned."""
    old_ts = _ts(offset_hours=-(TTL_DAYS * 24 + 1))
    entry = {"technical_rating": "3B", "num_drops": 2, "max_rappel_ft": 40,
             "danger_rating": None, "description": "Old.", "pothole": False,
             "permit_required": False, "cached_at": old_ts}
    save({"Old Canyon": entry})
    assert load() == {}


def test_load_includes_fresh_specs():
    """Entries within TTL_DAYS are returned."""
    fresh_ts = _ts(offset_hours=-1)
    entry = {"technical_rating": "2B", "num_drops": 0, "max_rappel_ft": 0,
             "danger_rating": None, "description": "Fresh.", "pothole": False,
             "permit_required": False, "cached_at": fresh_ts}
    save({"Fresh Canyon": entry})
    assert "Fresh Canyon" in load()


def test_load_handles_corrupt_file(tmp_path, monkeypatch):
    """A corrupt cache file returns an empty dict rather than raising."""
    f = tmp_path / "bad_specs.json"
    f.write_text("not valid json{{{")
    monkeypatch.setattr(cache_module, "CACHE_FILE", f)
    assert load() == {}


def test_update_from_recommendations_stores_real_data():
    rec = _make_rec()
    result = update_from_recommendations({}, [rec])
    assert "Neon Canyon" in result
    assert result["Neon Canyon"]["technical_rating"] == "3B III"
    assert "cached_at" in result["Neon Canyon"]


def test_update_from_recommendations_skips_unknown_rating():
    """Recs with technical_rating='unknown' or empty are not cached."""
    rec_unknown = _make_rec(technical_rating="unknown")
    rec_empty = _make_rec(canyon="Other Canyon", technical_rating="")
    result = update_from_recommendations({}, [rec_unknown, rec_empty])
    assert result == {}


def test_update_from_recommendations_does_not_overwrite_existing_with_bad():
    """Existing valid cache entry is preserved when new rec has unknown rating."""
    existing = {"Neon Canyon": {"technical_rating": "3B III", "cached_at": _ts()}}
    rec = _make_rec(technical_rating="unknown")
    result = update_from_recommendations(existing, [rec])
    assert result["Neon Canyon"]["technical_rating"] == "3B III"


# ---------------------------------------------------------------------------
# Conditions cache
# ---------------------------------------------------------------------------

def test_conditions_load_returns_empty_when_no_file():
    assert load_conditions() == {}


def test_conditions_save_and_load_roundtrip():
    entry = {"conditions_summary": "Dry.", "conditions_source": "Ryan",
             "conditions_age_days": 3, "cached_at": _ts()}
    save_conditions({"Neon Canyon": entry})
    result = load_conditions()
    assert "Neon Canyon" in result
    assert result["Neon Canyon"]["conditions_summary"] == "Dry."


def test_conditions_load_excludes_expired():
    """Entries older than CONDITIONS_TTL_HOURS are not returned."""
    old_ts = _ts(offset_hours=-(CONDITIONS_TTL_HOURS + 1))
    entry = {"conditions_summary": "Old.", "conditions_source": "Ryan",
             "conditions_age_days": 10, "cached_at": old_ts}
    save_conditions({"Stale Canyon": entry})
    assert load_conditions() == {}


def test_conditions_load_includes_fresh():
    fresh_ts = _ts(offset_hours=-1)
    entry = {"conditions_summary": "Fresh.", "conditions_source": "Ryan",
             "conditions_age_days": 2, "cached_at": fresh_ts}
    save_conditions({"Fresh Canyon": entry})
    assert "Fresh Canyon" in load_conditions()


def test_update_conditions_stores_real_reports():
    rec = _make_rec()
    result = update_conditions_from_recommendations({}, [rec])
    assert "Neon Canyon" in result
    assert result["Neon Canyon"]["conditions_summary"] == "Potholes waist-deep as of May 15."


def test_update_conditions_skips_no_reports_placeholder():
    """'No recent reports found' is not worth caching."""
    rec = _make_rec(conditions_summary="No recent reports found")
    result = update_conditions_from_recommendations({}, [rec])
    assert result == {}


def test_update_conditions_skips_empty_summary():
    rec = _make_rec(conditions_summary="")
    result = update_conditions_from_recommendations({}, [rec])
    assert result == {}


# ---------------------------------------------------------------------------
# Flash flood cache
# ---------------------------------------------------------------------------

def test_flash_flood_load_returns_empty_when_no_file():
    assert load_flash_flood() == {}


def test_flash_flood_save_and_load_roundtrip():
    entry = {"flash_flood_risk": "low", "flash_flood_notes": "Clear.",
             "cached_at": _ts()}
    save_flash_flood({"Neon Canyon": entry})
    result = load_flash_flood()
    assert "Neon Canyon" in result
    assert result["Neon Canyon"]["flash_flood_risk"] == "low"


def test_flash_flood_load_excludes_expired():
    """Entries older than FLASH_FLOOD_TTL_HOURS are not returned."""
    old_ts = _ts(offset_hours=-(FLASH_FLOOD_TTL_HOURS + 1))
    entry = {"flash_flood_risk": "moderate", "flash_flood_notes": "Old watch.",
             "cached_at": old_ts}
    save_flash_flood({"Old Canyon": entry})
    assert load_flash_flood() == {}


def test_flash_flood_load_includes_fresh():
    fresh_ts = _ts(offset_hours=-1)
    entry = {"flash_flood_risk": "low", "flash_flood_notes": "All clear.",
             "cached_at": fresh_ts}
    save_flash_flood({"Fresh Canyon": entry})
    assert "Fresh Canyon" in load_flash_flood()


def test_update_flash_flood_stores_known_risk():
    rec = _make_rec(flash_flood_risk="low", flash_flood_notes="No watches.")
    result = update_flash_flood_from_recommendations({}, [rec])
    assert "Neon Canyon" in result
    assert result["Neon Canyon"]["flash_flood_risk"] == "low"


def test_update_flash_flood_skips_unknown_risk():
    """'unknown' flash flood risk is not worth caching."""
    rec = _make_rec(flash_flood_risk="unknown", flash_flood_notes="")
    result = update_flash_flood_from_recommendations({}, [rec])
    assert result == {}


def test_flash_flood_ttl_shorter_than_conditions():
    """Flash flood TTL must be shorter than conditions TTL — it's more time-sensitive."""
    assert FLASH_FLOOD_TTL_HOURS < CONDITIONS_TTL_HOURS
