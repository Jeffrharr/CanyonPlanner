"""
Tests for canyon_planner/evaluator.py.

All tests stub the Anthropic client — no real API calls are made.
The evaluator is exercised by constructing minimal PlannerResponse/UserConstraints
objects and injecting a mock client that returns controlled JSON payloads.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from canyon_planner.models import (
    CanyonRecommendation,
    EvalResult,
    PlannerResponse,
    UserConstraints,
)


# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------

def _minimal_rec(**overrides) -> dict:
    """Return a valid recommendation dict as the planner would emit it."""
    base = dict(
        canyon="Test Canyon",
        region="Zion",
        description="A narrow technical slot.",
        drive_time_hours=2.5,
        duration_hours=5.0,
        technical_rating="3C",
        num_drops=5,
        max_rappel_ft=80,
        danger_rating="R",
        pothole=False,
        permit_required=False,
        permit_available=None,
        flash_flood_risk="low",
        flash_flood_notes="No alerts.",
        conditions_summary="Dry, good conditions.",
        conditions_source="Trip report May 2026",
        conditions_age_days=7,
        recommended=True,
        caveats=[],
    )
    base.update(overrides)
    return base


@pytest.fixture()
def sample_response() -> PlannerResponse:
    """Two recommendations: one with fresh conditions, one with stale."""
    return PlannerResponse(
        recommendations=[
            CanyonRecommendation(**_minimal_rec(canyon="Good Canyon")),
            CanyonRecommendation(**_minimal_rec(canyon="Sketchy Canyon", conditions_age_days=90)),
        ],
        flash_flood_outlook_url=None,
        generated_at=datetime.now(timezone.utc),
    )


@pytest.fixture()
def sample_constraints() -> UserConstraints:
    return UserConstraints(
        origin="Salt Lake City, UT",
        date_range=("2026-06-14", "2026-06-15"),
        max_duration_hours=8.0,
        experience=["intermediate"],
        group_size=4,
        pothole_preference=False,
    )


def _fake_message(text: str):
    """Minimal stub that matches the interface used by the evaluator (content[0].text)."""
    block = SimpleNamespace(text=text)
    return SimpleNamespace(content=[block])


def _mock_client(payload: dict):
    """Mock anthropic.Anthropic whose messages.create returns payload as JSON."""
    msg = _fake_message(json.dumps(payload))
    return SimpleNamespace(messages=SimpleNamespace(create=lambda **kwargs: msg))


def _good_payload(canyon_names: list[str]) -> dict:
    """All-high-confidence eval payload for the given canyon names."""
    return {
        "evaluations": [
            {
                "canyon": name,
                "constraint_adherence": 9,
                "conditions_grounding": 8,
                "recency": 9,
                "recommendation_coherence": 10,
                "notes": "Solid match.",
            }
            for name in canyon_names
        ]
    }


# ---------------------------------------------------------------------------
# EvalResult model — low_confidence computation
# ---------------------------------------------------------------------------

def test_eval_result_low_confidence_when_any_score_le_4():
    """low_confidence is True when any single dimension scores ≤ 4."""
    result = EvalResult(
        constraint_adherence=4,
        conditions_grounding=9,
        recency=9,
        recommendation_coherence=9,
        notes="borderline constraint match",
    )
    assert result.low_confidence is True


def test_eval_result_high_confidence_when_all_scores_above_4():
    """low_confidence is False when all four dimensions score > 4."""
    result = EvalResult(
        constraint_adherence=5,
        conditions_grounding=8,
        recency=7,
        recommendation_coherence=9,
        notes="solid",
    )
    assert result.low_confidence is False


def test_eval_result_low_confidence_at_zero():
    """Score of 0 on any dimension triggers low_confidence."""
    result = EvalResult(
        constraint_adherence=10,
        conditions_grounding=0,
        recency=10,
        recommendation_coherence=10,
        notes="no conditions data",
    )
    assert result.low_confidence is True


def test_eval_result_boundary_5_is_not_low_confidence():
    """Score of exactly 5 does NOT trigger low_confidence."""
    result = EvalResult(
        constraint_adherence=5,
        conditions_grounding=5,
        recency=5,
        recommendation_coherence=5,
        notes="all borderline",
    )
    assert result.low_confidence is False


# ---------------------------------------------------------------------------
# evaluate_response — happy path
# ---------------------------------------------------------------------------

def test_evaluate_response_attaches_eval_to_each_rec(sample_response, sample_constraints):
    """After evaluate_response, every recommendation has a non-None eval field."""
    from canyon_planner.evaluator import evaluate_response

    client = _mock_client(_good_payload(["Good Canyon", "Sketchy Canyon"]))
    result = evaluate_response(sample_response, sample_constraints, client=client)

    for rec in result.recommendations:
        assert rec.eval is not None, f"{rec.canyon!r} is missing eval"


def test_evaluate_response_scores_match_payload(sample_response, sample_constraints):
    """Scores from the LLM payload are accurately transferred to EvalResult fields."""
    from canyon_planner.evaluator import evaluate_response

    payload = {
        "evaluations": [
            {
                "canyon": "Good Canyon",
                "constraint_adherence": 9,
                "conditions_grounding": 8,
                "recency": 9,
                "recommendation_coherence": 10,
                "notes": "Fresh conditions, good match.",
            },
            {
                "canyon": "Sketchy Canyon",
                "constraint_adherence": 8,
                "conditions_grounding": 3,
                "recency": 2,
                "recommendation_coherence": 7,
                "notes": "Conditions are very stale.",
            },
        ]
    }
    client = _mock_client(payload)
    result = evaluate_response(sample_response, sample_constraints, client=client)

    good = next(r for r in result.recommendations if r.canyon == "Good Canyon")
    assert good.eval.constraint_adherence == 9
    assert good.eval.recency == 9
    assert good.eval.low_confidence is False

    sketchy = next(r for r in result.recommendations if r.canyon == "Sketchy Canyon")
    assert sketchy.eval.conditions_grounding == 3
    assert sketchy.eval.recency == 2
    assert sketchy.eval.low_confidence is True


def test_evaluate_response_adds_caveat_for_low_confidence(sample_response, sample_constraints):
    """A low-confidence recommendation gets a warning caveat appended to its caveats list."""
    from canyon_planner.evaluator import evaluate_response

    payload = {
        "evaluations": [
            {"canyon": "Good Canyon", "constraint_adherence": 9, "conditions_grounding": 8, "recency": 9, "recommendation_coherence": 10, "notes": ""},
            {"canyon": "Sketchy Canyon", "constraint_adherence": 8, "conditions_grounding": 3, "recency": 2, "recommendation_coherence": 7, "notes": "Stale."},
        ]
    }
    client = _mock_client(payload)
    result = evaluate_response(sample_response, sample_constraints, client=client)

    sketchy = next(r for r in result.recommendations if r.canyon == "Sketchy Canyon")
    assert len(sketchy.caveats) > 0
    assert any("confidence" in c.lower() or "quality" in c.lower() for c in sketchy.caveats)


def test_evaluate_response_no_caveat_for_high_confidence(sample_response, sample_constraints):
    """High-confidence evaluations do not add extra caveats."""
    from canyon_planner.evaluator import evaluate_response

    client = _mock_client(_good_payload(["Good Canyon", "Sketchy Canyon"]))
    result = evaluate_response(sample_response, sample_constraints, client=client)

    for rec in result.recommendations:
        assert len(rec.caveats) == 0, f"{rec.canyon!r} unexpectedly has caveats: {rec.caveats}"


def test_evaluate_response_notes_stored_on_eval(sample_response, sample_constraints):
    """The notes field from the LLM payload is preserved on EvalResult."""
    from canyon_planner.evaluator import evaluate_response

    payload = {
        "evaluations": [
            {"canyon": "Good Canyon", "constraint_adherence": 9, "conditions_grounding": 8, "recency": 9, "recommendation_coherence": 10, "notes": "Excellent conditions this week."},
            {"canyon": "Sketchy Canyon", "constraint_adherence": 8, "conditions_grounding": 6, "recency": 6, "recommendation_coherence": 8, "notes": "Conditions report is older."},
        ]
    }
    client = _mock_client(payload)
    result = evaluate_response(sample_response, sample_constraints, client=client)

    good = next(r for r in result.recommendations if r.canyon == "Good Canyon")
    assert good.eval.notes == "Excellent conditions this week."


# ---------------------------------------------------------------------------
# evaluate_response — failure modes
# ---------------------------------------------------------------------------

def test_evaluate_response_graceful_failure_returns_none_eval(sample_response, sample_constraints):
    """When the LLM returns non-JSON prose, eval stays None and no exception is raised."""
    from canyon_planner.evaluator import evaluate_response

    bad_client = SimpleNamespace(
        messages=SimpleNamespace(
            create=lambda **kwargs: _fake_message("Sorry, I cannot evaluate these canyons.")
        )
    )
    result = evaluate_response(sample_response, sample_constraints, client=bad_client)

    for rec in result.recommendations:
        assert rec.eval is None


def test_evaluate_response_preserves_recs_on_failure(sample_response, sample_constraints):
    """On evaluator failure, recommendations are returned intact (no data loss)."""
    from canyon_planner.evaluator import evaluate_response

    bad_client = SimpleNamespace(
        messages=SimpleNamespace(create=lambda **kwargs: _fake_message("{{{bad json"))
    )
    result = evaluate_response(sample_response, sample_constraints, client=bad_client)

    assert len(result.recommendations) == len(sample_response.recommendations)
    assert result.recommendations[0].canyon == "Good Canyon"
    assert result.recommendations[0].caveats == []


def test_evaluate_response_handles_missing_canyon_in_payload(sample_response, sample_constraints):
    """If the LLM omits a canyon, that recommendation's eval is None; others are populated."""
    from canyon_planner.evaluator import evaluate_response

    # Only evaluates Good Canyon, skips Sketchy Canyon
    payload = {
        "evaluations": [
            {"canyon": "Good Canyon", "constraint_adherence": 9, "conditions_grounding": 8, "recency": 9, "recommendation_coherence": 10, "notes": ""},
        ]
    }
    client = _mock_client(payload)
    result = evaluate_response(sample_response, sample_constraints, client=client)

    good = next(r for r in result.recommendations if r.canyon == "Good Canyon")
    missing = next(r for r in result.recommendations if r.canyon == "Sketchy Canyon")
    assert good.eval is not None
    assert missing.eval is None


def test_evaluate_response_empty_response_returns_unchanged():
    """An empty PlannerResponse (no recs) is returned as-is without an API call."""
    from canyon_planner.evaluator import evaluate_response

    empty = PlannerResponse(
        recommendations=[],
        flash_flood_outlook_url=None,
        generated_at=datetime.now(timezone.utc),
    )
    constraints = UserConstraints(
        origin="Denver, CO",
        date_range=("2026-06-14", "2026-06-15"),
        max_duration_hours=6.0,
        experience=["beginner"],
        group_size=2,
        pothole_preference=False,
    )
    # No client passed — would raise if create() were called
    result = evaluate_response(empty, constraints)
    assert result.recommendations == []
