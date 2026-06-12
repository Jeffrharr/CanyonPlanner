from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .models import CanyonRecommendation

logger = logging.getLogger(__name__)

_CACHE_DIR = Path.home() / ".cache" / "canyon-planner"
CACHE_FILE = _CACHE_DIR / "canyon_specs.json"
CONDITIONS_CACHE_FILE = _CACHE_DIR / "canyon_conditions.json"
FLASH_FLOOD_CACHE_FILE = _CACHE_DIR / "canyon_flash_flood.json"
HISTORY_FILE = _CACHE_DIR / "conditions_history.json"

TTL_DAYS = 180             # route specs are stable; re-fetch after 180 days
CONDITIONS_TTL_HOURS = 48  # conditions reports
FLASH_FLOOD_TTL_HOURS = 12 # flash flood risk assessment
MAX_HISTORY = 5            # max per-canyon history entries in conditions_history.json


def load() -> dict[str, dict]:
    """Return cached specs that haven't expired, keyed by canyon name."""
    if not CACHE_FILE.exists():
        logger.debug("Spec cache: no file at %s", CACHE_FILE)
        return {}
    try:
        data = json.loads(CACHE_FILE.read_text())
        cutoff = datetime.now(timezone.utc) - timedelta(days=TTL_DAYS)
        valid = {
            name: spec
            for name, spec in data.items()
            if datetime.fromisoformat(spec["cached_at"]) > cutoff
        }
        expired = len(data) - len(valid)
        logger.info("Spec cache: %d valid, %d expired (TTL %d days)", len(valid), expired, TTL_DAYS)
        return valid
    except Exception as exc:
        logger.warning("Spec cache unreadable (%s) — starting empty", exc)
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
    added = 0
    for rec in recommendations:
        # Only cache if we got real data (not placeholder values)
        if rec.technical_rating and rec.technical_rating != "unknown":
            is_new = rec.canyon not in cache
            cache[rec.canyon] = {
                "technical_rating": rec.technical_rating,
                "num_drops": rec.num_drops,
                "max_rappel_ft": rec.max_rappel_ft,
                "danger_rating": rec.danger_rating,
                "description": rec.description,
                "pothole": rec.pothole,
                "permit_required": rec.permit_required,
                "canyoneeringusa_url": rec.canyoneeringusa_url,
                "ropewiki_url": rec.ropewiki_url,
                "cached_at": now,
            }
            if is_new:
                added += 1
    if added:
        logger.info("Spec cache: saved %d new entry(ies)", added)
    return cache


# --- Conditions cache (48-hour TTL; flash flood risk is never cached) ---

def load_conditions() -> dict[str, dict]:
    """Return cached conditions that haven't expired, keyed by canyon name."""
    if not CONDITIONS_CACHE_FILE.exists():
        logger.debug("Conditions cache: no file at %s", CONDITIONS_CACHE_FILE)
        return {}
    try:
        data = json.loads(CONDITIONS_CACHE_FILE.read_text())
        cutoff = datetime.now(timezone.utc) - timedelta(hours=CONDITIONS_TTL_HOURS)
        valid = {
            name: entry
            for name, entry in data.items()
            if datetime.fromisoformat(entry["cached_at"]) > cutoff
        }
        expired = len(data) - len(valid)
        logger.info("Conditions cache: %d valid, %d expired (TTL %dh)", len(valid), expired, CONDITIONS_TTL_HOURS)
        return valid
    except Exception as exc:
        logger.warning("Conditions cache unreadable (%s) — starting empty", exc)
        return {}


def save_conditions(cache: dict[str, dict]) -> None:
    CONDITIONS_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONDITIONS_CACHE_FILE.write_text(json.dumps(cache, indent=2, default=str))


def update_conditions_from_recommendations(
    cache: dict[str, dict],
    recommendations: list[CanyonRecommendation],
) -> dict[str, dict]:
    """Extract conditions data from Claude's output. Flash flood fields are NOT stored.

    Also persists conditions_reports (structured per-report list) so that cached runs
    can still return individual reports without re-fetching from the web.
    """
    now = datetime.now(timezone.utc).isoformat()
    added = 0
    for rec in recommendations:
        # Only cache if conditions were actually found (not the "no reports" placeholder)
        if rec.conditions_summary and rec.conditions_summary != "No recent reports found":
            is_new = rec.canyon not in cache
            entry: dict = {
                "conditions_summary": rec.conditions_summary,
                "conditions_source": rec.conditions_source,
                "conditions_age_days": rec.conditions_age_days,
                "roadtripwithryan_url": rec.roadtripwithryan_url,
                "cached_at": now,
            }
            # Persist structured reports so they survive into the next cached run
            if rec.conditions_reports:
                entry["conditions_reports"] = [
                    {"date": r.date, "source": r.source, "summary": r.summary}
                    for r in rec.conditions_reports
                ]
            cache[rec.canyon] = entry
            if is_new:
                added += 1
    if added:
        logger.info("Conditions cache: saved %d new entry(ies)", added)
    return cache


# --- Conditions history (no TTL — persistent across runs) ---

def load_history() -> dict[str, list[dict]]:
    """Load per-canyon conditions history. Never expires — entries accumulate across runs."""
    if not HISTORY_FILE.exists():
        return {}
    try:
        return json.loads(HISTORY_FILE.read_text())
    except Exception as exc:
        logger.warning("Conditions history unreadable (%s) — starting empty", exc)
        return {}


def save_history(history: dict[str, list[dict]]) -> None:
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_FILE.write_text(json.dumps(history, indent=2, default=str))


def update_history_from_recommendations(
    history: dict[str, list[dict]],
    recommendations: list[CanyonRecommendation],
) -> dict[str, list[dict]]:
    """Merge agent-found conditions_reports into the persistent per-canyon history.

    Deduplicates by (date, source) so re-running the same query doesn't double-count.
    Newest entries first. Trims to MAX_HISTORY per canyon.
    """
    now = datetime.now(timezone.utc).isoformat()
    for rec in recommendations:
        if not rec.conditions_reports:
            continue
        existing = history.get(rec.canyon, [])
        existing_keys = {(e["date"], e["source"]) for e in existing}
        new_entries = [
            {"date": r.date, "source": r.source, "summary": r.summary, "cached_at": now}
            for r in rec.conditions_reports
            if (r.date, r.source) not in existing_keys
        ]
        history[rec.canyon] = (new_entries + existing)[:MAX_HISTORY]
    return history


# --- Flash flood cache (12-hour TTL) ---

def load_flash_flood() -> dict[str, dict]:
    """Return cached flash flood assessments that haven't expired, keyed by canyon name."""
    if not FLASH_FLOOD_CACHE_FILE.exists():
        logger.debug("Flash flood cache: no file at %s", FLASH_FLOOD_CACHE_FILE)
        return {}
    try:
        data = json.loads(FLASH_FLOOD_CACHE_FILE.read_text())
        cutoff = datetime.now(timezone.utc) - timedelta(hours=FLASH_FLOOD_TTL_HOURS)
        valid = {
            name: entry
            for name, entry in data.items()
            if datetime.fromisoformat(entry["cached_at"]) > cutoff
        }
        expired = len(data) - len(valid)
        logger.info("Flash flood cache: %d valid, %d expired (TTL %dh)", len(valid), expired, FLASH_FLOOD_TTL_HOURS)
        return valid
    except Exception as exc:
        logger.warning("Flash flood cache unreadable (%s) — starting empty", exc)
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
    added = 0
    for rec in recommendations:
        if rec.flash_flood_risk and rec.flash_flood_risk != "unknown":
            is_new = rec.canyon not in cache
            cache[rec.canyon] = {
                "flash_flood_risk": rec.flash_flood_risk,
                "flash_flood_notes": rec.flash_flood_notes,
                "cached_at": now,
            }
            if is_new:
                added += 1
    if added:
        logger.info("Flash flood cache: saved %d new entry(ies)", added)
    return cache
