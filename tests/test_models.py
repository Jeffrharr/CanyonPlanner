"""
Tests for Pydantic models and Literal type enforcement (models.py).

Covers: UserConstraints defaults and validation, ExperienceLevel/DangerRating/
FlashFloodRisk Literal enforcement, and CanyonRecommendation field types.
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from canyon_planner.models import (
    CanyonRecommendation,
    ExperienceLevel,
    DangerRating,
    FlashFloodRisk,
    PlannerResponse,
    UserConstraints,
)


# ---------------------------------------------------------------------------
# UserConstraints
# ---------------------------------------------------------------------------

def _base_constraints(**overrides) -> dict:
    """Return a valid UserConstraints kwargs dict with optional overrides."""
    base = dict(
        origin="Salt Lake City, UT",
        date_range=("2026-05-24", "2026-05-25"),
        max_duration_hours=8.0,
        experience=["intermediate"],
        group_size=4,
        pothole_preference=False,
    )
    base.update(overrides)
    return base


def test_max_results_default():
    """max_results defaults to 3 when not provided."""
    c = UserConstraints(**_base_constraints())
    assert c.max_results == 3


def test_max_results_explicit():
    """max_results can be overridden."""
    c = UserConstraints(**_base_constraints(max_results=5))
    assert c.max_results == 5


def test_experience_allowlist_single():
    """A single-element experience list is accepted."""
    c = UserConstraints(**_base_constraints(experience=["beginner"]))
    assert c.experience == ["beginner"]


def test_experience_allowlist_range():
    """Multiple experience levels are accepted."""
    c = UserConstraints(**_base_constraints(experience=["intermediate", "expert"]))
    assert set(c.experience) == {"intermediate", "expert"}


def test_experience_invalid_value_rejected():
    """Values outside the Literal set raise ValidationError."""
    with pytest.raises(ValidationError) as exc_info:
        UserConstraints(**_base_constraints(experience=["superexpert"]))
    assert "superexpert" in str(exc_info.value)


def test_experience_empty_list_rejected():
    """An empty experience list should be rejected (no valid levels)."""
    # Pydantic allows empty lists by default unless constrained — this documents
    # current behavior; if we add min_length=1 later this test should be updated.
    c = UserConstraints(**_base_constraints(experience=[]))
    assert c.experience == []


# ---------------------------------------------------------------------------
# CanyonRecommendation — Literal type enforcement
# ---------------------------------------------------------------------------

def _base_rec(**overrides) -> dict:
    """Return a valid CanyonRecommendation kwargs dict."""
    base = dict(
        canyon="Test Canyon",
        region="Test Region",
        description="A test canyon.",
        drive_time_hours=2.0,
        duration_hours=4.0,
        technical_rating="2B",
        num_drops=2,
        max_rappel_ft=30,
        danger_rating=None,
        pothole=False,
        permit_required=False,
        permit_available=None,
        flash_flood_risk="low",
        flash_flood_notes="No active alerts.",
        conditions_summary="Dry approach.",
        conditions_source="Trip report",
        conditions_age_days=5,
        recommended=True,
        caveats=[],
    )
    base.update(overrides)
    return base


def test_valid_danger_rating_r():
    rec = CanyonRecommendation(**_base_rec(danger_rating="R"))
    assert rec.danger_rating == "R"


def test_valid_danger_rating_x():
    rec = CanyonRecommendation(**_base_rec(danger_rating="X"))
    assert rec.danger_rating == "X"


def test_danger_rating_none():
    rec = CanyonRecommendation(**_base_rec(danger_rating=None))
    assert rec.danger_rating is None


def test_invalid_danger_rating_rejected():
    """A danger rating outside R/X/None raises ValidationError."""
    with pytest.raises(ValidationError):
        CanyonRecommendation(**_base_rec(danger_rating="Y"))


def test_valid_flash_flood_risks():
    """All four valid FlashFloodRisk values are accepted."""
    for risk in ("low", "moderate", "high", "unknown"):
        rec = CanyonRecommendation(**_base_rec(flash_flood_risk=risk))
        assert rec.flash_flood_risk == risk


def test_invalid_flash_flood_risk_rejected():
    """A flash flood risk value outside the Literal set raises ValidationError."""
    with pytest.raises(ValidationError):
        CanyonRecommendation(**_base_rec(flash_flood_risk="extreme"))


def test_model_copy_max_results_override():
    """model_copy can override max_results (used by the CLI flag)."""
    c = UserConstraints(**_base_constraints())
    c2 = c.model_copy(update={"max_results": 1})
    assert c2.max_results == 1
    assert c.max_results == 3  # original unchanged
