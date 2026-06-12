from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, model_validator

# Shared type aliases — imported by catalog.py and used throughout the package.
# Using Literal instead of plain str gives static type checking and self-documents
# the full set of valid values without requiring a separate enum or comment.
ExperienceLevel = Literal["beginner", "intermediate", "expert"]
DangerRating = Literal["R", "X"]
FlashFloodRisk = Literal["low", "moderate", "high", "unknown"]
RecommendationRating = Literal["highly_recommended", "recommended", "somewhat_recommended", "not_recommended"]


class EvalResult(BaseModel):
    """Quality scores for a single canyon recommendation, produced by a post-run LLM evaluator.

    Four dimensions are scored 0–10 by a Haiku call after the main planner loop completes.
    low_confidence is computed automatically: True when any dimension scores ≤ 4, which
    triggers a warning caveat on the recommendation to alert the user.
    """
    constraint_adherence: int   # did the canyon match experience/duration/drive constraints?
    conditions_grounding: int   # are conditions summaries based on cited real sources?
    recency: int                # how fresh is the conditions data?
    recommendation_coherence: int  # does the recommended/caveats logic hold given the data?
    notes: str                  # one-sentence explanation from the evaluator
    low_confidence: bool = False  # computed: any dimension ≤ 4

    @model_validator(mode="after")
    def _compute_low_confidence(self) -> EvalResult:
        self.low_confidence = any(
            s <= 4
            for s in [
                self.constraint_adherence,
                self.conditions_grounding,
                self.recency,
                self.recommendation_coherence,
            ]
        )
        return self


class UserConstraints(BaseModel):
    # experience is an explicit allowlist, not a ceiling — ["intermediate"] excludes beginners,
    # ["intermediate", "expert"] expresses a range. See DECISIONS.md.
    origin: Optional[str] = None   # None when not mentioned and no browser coords available
    date_range: tuple[str, str]
    max_duration_hours: float
    experience: list[ExperienceLevel]
    group_size: int
    pothole_preference: bool
    # max_results lives here (not in the orchestrator) so it flows through NLP extraction
    # and can be overridden by the CLI flag. See DECISIONS.md.
    max_results: int = 3


class CanyonRecommendation(BaseModel):
    canyon: str
    region: str
    description: str
    drive_time_hours: Optional[float]
    duration_hours: float
    technical_rating: str  # free-form ACA format, e.g. "2B", "3C IV" — not a fixed set
    num_drops: Optional[int] = None      # None = unknown (RTR "Up to" format or no data)
    max_rappel_ft: Optional[int] = None  # None = unknown
    danger_rating: Optional[DangerRating]
    pothole: bool
    permit_required: bool
    permit_available: Optional[bool]
    flash_flood_risk: FlashFloodRisk
    flash_flood_notes: str
    conditions_summary: str
    conditions_source: str
    conditions_age_days: Optional[int]
    recommended: bool                              # True when recommendation != "not_recommended"
    recommendation: Optional[RecommendationRating] = None  # None for pre-migration cached results
    caveats: list[str]
    rationale: Optional[str] = None  # 1–2 sentences: why this canyon fits this specific request
    canyoneeringusa_url: Optional[str] = None
    roadtripwithryan_url: Optional[str] = None
    ropewiki_url: Optional[str] = None
    eval: Optional[EvalResult] = None


class PlannerResponse(BaseModel):
    recommendations: list[CanyonRecommendation]
    flash_flood_outlook_url: Optional[str]
    generated_at: datetime
