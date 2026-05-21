from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import CanyonRecommendation

_CACHE_DIR = Path.home() / ".cache" / "canyon-planner"
CACHE_FILE = _CACHE_DIR / "canyon_specs.json"
CONDITIONS_CACHE_FILE = _CACHE_DIR / "canyon_conditions.json"
FLASH_FLOOD_CACHE_FILE = _CACHE_DIR / "canyon_flash_flood.json"

TTL_DAYS = 180             # route specs are stable; re-fetch after 180 days
CONDITIONS_TTL_HOURS = 48  # conditions reports
FLASH_FLOOD_TTL_HOURS = 12 # flash flood risk assessment


def load() -> dict[str, dict]:
    """Return cached specs that haven't expired, keyed by canyon name."""
    if not CACHE_FILE.exists():
        return {}
    try:
        data = json.loads(CACHE_FILE.read_text())
        cutoff = datetime.now(timezone.utc) - timedelta(days=TTL_DAYS)
        return {
            name: spec
            for name, spec in data.items()
            if datetime.fromisoformat(spec["cached_at"]) > cutoff
        }
    except Exception:
        return {}


def save(cache: dict[str, dict]) -> None:
    CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(json.dumps(cache, indent=2, default=str))


def update_from_recommendations(
    cache: dict[str, dict],
    recommendations: list[CanyonRecommendation],
) -> dict[str, dict]:
    """Extract route specs from Claude's output and store them for future runs."""
    now = datetime.now(timezone.utc).isoformat()
    for rec in recommendations:
        # Only cache if we got real data (not placeholder values)
        if rec.technical_rating and rec.technical_rating != "unknown":
            cache[rec.canyon] = {
                "technical_rating": rec.technical_rating,
                "num_drops": rec.num_drops,
                "max_rappel_ft": rec.max_rappel_ft,
                "danger_rating": rec.danger_rating,
                "description": rec.description,
                "pothole": rec.pothole,
                "permit_required": rec.permit_required,
                "cached_at": now,
            }
    return cache


# --- Conditions cache (48-hour TTL; flash flood risk is never cached) ---

def load_conditions() -> dict[str, dict]:
    """Return cached conditions that haven't expired, keyed by canyon name."""
    if not CONDITIONS_CACHE_FILE.exists():
        return {}
    try:
        data = json.loads(CONDITIONS_CACHE_FILE.read_text())
        cutoff = datetime.now(timezone.utc) - timedelta(hours=CONDITIONS_TTL_HOURS)
        return {
            name: entry
            for name, entry in data.items()
            if datetime.fromisoformat(entry["cached_at"]) > cutoff
        }
    except Exception:
        return {}


def save_conditions(cache: dict[str, dict]) -> None:
    CONDITIONS_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONDITIONS_CACHE_FILE.write_text(json.dumps(cache, indent=2, default=str))


def update_conditions_from_recommendations(
    cache: dict[str, dict],
    recommendations: list[CanyonRecommendation],
) -> dict[str, dict]:
    """Extract conditions data from Claude's output. Flash flood fields are NOT stored."""
    now = datetime.now(timezone.utc).isoformat()
    for rec in recommendations:
        # Only cache if conditions were actually found (not the "no reports" placeholder)
        if rec.conditions_summary and rec.conditions_summary != "No recent reports found":
            cache[rec.canyon] = {
                "conditions_summary": rec.conditions_summary,
                "conditions_source": rec.conditions_source,
                "conditions_age_days": rec.conditions_age_days,
                "cached_at": now,
            }
    return cache


# --- Flash flood cache (12-hour TTL) ---

def load_flash_flood() -> dict[str, dict]:
    """Return cached flash flood assessments that haven't expired, keyed by canyon name."""
    if not FLASH_FLOOD_CACHE_FILE.exists():
        return {}
    try:
        data = json.loads(FLASH_FLOOD_CACHE_FILE.read_text())
        cutoff = datetime.now(timezone.utc) - timedelta(hours=FLASH_FLOOD_TTL_HOURS)
        return {
            name: entry
            for name, entry in data.items()
            if datetime.fromisoformat(entry["cached_at"]) > cutoff
        }
    except Exception:
        return {}


def save_flash_flood(cache: dict[str, dict]) -> None:
    FLASH_FLOOD_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    FLASH_FLOOD_CACHE_FILE.write_text(json.dumps(cache, indent=2, default=str))


def update_flash_flood_from_recommendations(
    cache: dict[str, dict],
    recommendations: list[CanyonRecommendation],
) -> dict[str, dict]:
    """Extract per-canyon flash flood assessments from Claude's output."""
    now = datetime.now(timezone.utc).isoformat()
    for rec in recommendations:
        if rec.flash_flood_risk and rec.flash_flood_risk != "unknown":
            cache[rec.canyon] = {
                "flash_flood_risk": rec.flash_flood_risk,
                "flash_flood_notes": rec.flash_flood_notes,
                "cached_at": now,
            }
    return cache
