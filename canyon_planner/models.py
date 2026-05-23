from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel

# Shared type aliases — imported by canyons.py and used throughout the package.
# Using Literal instead of plain str gives static type checking and self-documents
# the full set of valid values without requiring a separate enum or comment.
ExperienceLevel = Literal["beginner", "intermediate", "expert"]
DangerRating = Literal["R", "X"]
FlashFloodRisk = Literal["low", "moderate", "high", "unknown"]


class UserConstraints(BaseModel):
    # experience is an explicit allowlist, not a ceiling — ["intermediate"] excludes beginners,
    # ["intermediate", "expert"] expresses a range. See DECISIONS.md.
    origin: str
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
    num_drops: int
    max_rappel_ft: int
    danger_rating: Optional[DangerRating]
    pothole: bool
    permit_required: bool
    permit_available: Optional[bool]
    flash_flood_risk: FlashFloodRisk
    flash_flood_notes: str
    conditions_summary: str
    conditions_source: str
    conditions_age_days: Optional[int]
    recommended: bool
    caveats: list[str]
    canyoneeringusa_url: Optional[str] = None
    roadtripwithryan_url: Optional[str] = None
    ropewiki_url: Optional[str] = None


class PlannerResponse(BaseModel):
    recommendations: list[CanyonRecommendation]
    flash_flood_outlook_url: Optional[str]
    generated_at: datetime
