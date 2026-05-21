"""
Tests for response parsing and prompt construction (orchestrator.py, prompts.py).

Avoids making real API calls — tests the pure-Python parsing and message-building
logic by constructing minimal stub objects.
"""
from __future__ import annotations

import json
from types import SimpleNamespace
from datetime import datetime, timezone

import pytest

from canyon_planner.orchestrator import _parse_response
from canyon_planner.prompts import build_user_message
from canyon_planner.models import UserConstraints
from canyon_planner.canyons import filter_canyons


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _minimal_rec(**overrides) -> dict:
    """Return a valid recommendation dict as Claude would emit it."""
    base = dict(
        canyon="Test Canyon",
        region="Test Region",
        description="A test canyon.",
        drive_time_hours=2.0,
        duration_hours=4.0,
        technical_rating="2B",
        num_drops=0,
        max_rappel_ft=0,
        danger_rating=None,
        pothole=False,
        permit_required=False,
        permit_available=None,
        flash_flood_risk="low",
        flash_flood_notes="No alerts.",
        conditions_summary="Dry approach.",
        conditions_source="Trip report",
        conditions_age_days=5,
        recommended=True,
        caveats=[],
    )
    base.update(overrides)
    return base


def _fake_message(text: str):
    """
    Construct a minimal stub that looks like anthropic.types.Message to
    _parse_response — only .content needs to behave like a list of text blocks.
    """
    block = SimpleNamespace(text=text)
    return SimpleNamespace(content=[block])


def _make_constraints(**overrides) -> UserConstraints:
    base = dict(
        origin="Salt Lake City, UT",
        date_range=("2026-05-24", "2026-05-25"),
        max_duration_hours=8.0,
        experience=["intermediate"],
        group_size=4,
        pothole_preference=False,
    )
    base.update(overrides)
    return UserConstraints(**base)


# ---------------------------------------------------------------------------
# _parse_response — JSON extraction
# ---------------------------------------------------------------------------

def test_parse_fenced_json():
    """Response wrapped in ```json ... ``` is parsed correctly."""
    payload = {"recommendations": [_minimal_rec()], "flash_flood_outlook_url": None}
    text = f"Here is my assessment:\n```json\n{json.dumps(payload)}\n```"
    result = _parse_response(_fake_message(text))
    assert len(result.recommendations) == 1
    assert result.recommendations[0].canyon == "Test Canyon"


def test_parse_bare_json():
    """Response with bare JSON object (no fences) is also accepted."""
    payload = {"recommendations": [_minimal_rec()], "flash_flood_outlook_url": None}
    result = _parse_response(_fake_message(json.dumps(payload)))
    assert result.recommendations[0].recommended is True


def test_parse_no_json_raises():
    """A response with no JSON raises ValueError."""
    with pytest.raises(ValueError, match="No JSON found"):
        _parse_response(_fake_message("Sorry, I could not find any canyons."))


def test_parse_empty_recommendations():
    """A valid response with zero recommendations is accepted."""
    payload = {"recommendations": [], "flash_flood_outlook_url": None}
    result = _parse_response(_fake_message(json.dumps(payload)))
    assert result.recommendations == []


def test_parse_flash_flood_url_preserved():
    payload = {
        "recommendations": [],
        "flash_flood_outlook_url": "https://www.weather.gov/slc/ffoutlook",
    }
    result = _parse_response(_fake_message(json.dumps(payload)))
    assert result.flash_flood_outlook_url == "https://www.weather.gov/slc/ffoutlook"


# ---------------------------------------------------------------------------
# _parse_response — conditions_age_days sanitisation
# ---------------------------------------------------------------------------

def test_parse_nulls_negative_age():
    """Negative conditions_age_days is zeroed out and recommended set to False."""
    rec = _minimal_rec(conditions_age_days=-5, recommended=True, caveats=[])
    payload = {"recommendations": [rec], "flash_flood_outlook_url": None}
    result = _parse_response(_fake_message(json.dumps(payload)))
    assert result.recommendations[0].conditions_age_days is None
    assert result.recommendations[0].recommended is False
    assert any("stale" in c.lower() for c in result.recommendations[0].caveats)


def test_parse_nulls_impossibly_large_age():
    """conditions_age_days > 730 is zeroed and flagged."""
    rec = _minimal_rec(conditions_age_days=999, recommended=True)
    payload = {"recommendations": [rec], "flash_flood_outlook_url": None}
    result = _parse_response(_fake_message(json.dumps(payload)))
    assert result.recommendations[0].conditions_age_days is None


def test_parse_valid_age_unchanged():
    """A reasonable conditions_age_days (e.g. 7) is left intact."""
    rec = _minimal_rec(conditions_age_days=7)
    payload = {"recommendations": [rec], "flash_flood_outlook_url": None}
    result = _parse_response(_fake_message(json.dumps(payload)))
    assert result.recommendations[0].conditions_age_days == 7


# ---------------------------------------------------------------------------
# build_user_message — max_results injection
# ---------------------------------------------------------------------------

def test_build_user_message_contains_max_results():
    """The closing instruction in the user message contains the max_results number."""
    constraints = _make_constraints(max_results=2)
    candidates = filter_canyons(8.0, ["intermediate"], max_candidates=3)
    msg = build_user_message(
        constraints, candidates, drive_times={}, nws_data={"alerts": [], "count": 0},
        max_results=2,
    )
    assert "2" in msg
    # Confirm the early-stop instruction is present
    assert "stop" in msg.lower()


def test_build_user_message_experience_display():
    """Experience list is rendered as 'X or Y' in the user message."""
    constraints = _make_constraints(experience=["intermediate", "expert"])
    candidates = filter_canyons(8.0, ["intermediate", "expert"], max_candidates=3)
    msg = build_user_message(
        constraints, candidates, drive_times={}, nws_data={"alerts": [], "count": 0},
    )
    assert "intermediate or expert" in msg


def test_build_user_message_includes_all_candidates():
    """Every candidate canyon name appears in the user message."""
    constraints = _make_constraints()
    candidates = filter_canyons(8.0, ["intermediate"], max_candidates=4)
    msg = build_user_message(
        constraints, candidates, drive_times={}, nws_data={"alerts": [], "count": 0},
    )
    for c in candidates:
        assert c.name in msg
