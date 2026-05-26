"""
catalog.py — canyon catalog loaded from the scraped JSON file.

Replaces the older canyons.py which carried a hardcoded _BUILTIN_CANYONS list.
The catalog is now produced exclusively by `canyon-planner-scrape`, which writes
to ~/.cache/canyon-planner/canyon_catalog.json. If that file is missing the app
cannot operate — there is no fallback list to substitute in, by design: keeping
two sources of truth (hardcoded + scraped) led to drift and silent staleness.

Contents:
- CanyonSpec   : dataclass shape used everywhere a canyon stub is passed around
- CANYONS      : module-level list, built once at import time from the catalog file
- filter_canyons() : pre-filter applied before sending candidates to the agent
"""

from __future__ import annotations

import json
import logging
import random
from dataclasses import dataclass
from pathlib import Path

from .models import ExperienceLevel

logger = logging.getLogger(__name__)

# Path written by canyon-planner-scrape. Loaded at import time.
_CATALOG_FILE = Path.home() / ".cache" / "canyon-planner" / "canyon_catalog.json"


@dataclass
class CanyonSpec:
    """Minimal canyon stub — full route specs are fetched live from canyoneeringusa.com by the agent."""
    name: str
    region: str
    trailhead_lat: float   # used only for OSRM drive time calculation
    trailhead_lon: float   # used only for OSRM drive time calculation
    experience_level: ExperienceLevel  # rough pre-filter
    typical_duration_hours: float  # rough pre-filter
    search_terms: list[str]
    watershed_regions: list[str]


# Exception raised at import time if the scraped catalog is missing or unusable.
# Surfaced as a clear "run canyon-planner-scrape first" message rather than a
# silent empty candidate list.
class CatalogMissingError(RuntimeError):
    pass


def _load_catalog() -> list[CanyonSpec]:
    """
    Load the scraped canyon catalog from JSON (written by canyon-planner-scrape).

    Raises CatalogMissingError if the file is absent, unreadable, or contains
    zero usable entries. Entries with missing trailhead coordinates are skipped
    silently — drive-time calculations require valid lat/lon.
    """
    if not _CATALOG_FILE.exists():
        raise CatalogMissingError(
            f"Canyon catalog not found at {_CATALOG_FILE}. "
            "Run `canyon-planner-scrape` to generate it."
        )
    try:
        data = json.loads(_CATALOG_FILE.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogMissingError(
            f"Canyon catalog at {_CATALOG_FILE} is unreadable ({exc}). "
            "Re-run `canyon-planner-scrape` to regenerate it."
        ) from exc

    canyons: list[CanyonSpec] = []
    for e in data.get("canyons", []):
        lat = e.get("trailhead_lat")
        lon = e.get("trailhead_lon")
        if lat is None or lon is None:
            continue
        canyons.append(CanyonSpec(
            name=e["name"],
            region=e["region"],
            trailhead_lat=float(lat),
            trailhead_lon=float(lon),
            experience_level=e["experience_level"],
            typical_duration_hours=float(e["typical_duration_hours"]),
            search_terms=e.get("search_terms", [e["name"] + " canyoneeringusa.com"]),
            watershed_regions=e.get("watershed_regions", [e["region"]]),
        ))

    if not canyons:
        raise CatalogMissingError(
            f"Canyon catalog at {_CATALOG_FILE} contained no usable entries. "
            "Re-run `canyon-planner-scrape` to regenerate it."
        )

    logger.info("Canyon catalog: loaded %d entries from %s", len(canyons), _CATALOG_FILE)
    return canyons


# Module-level canyon list — built once at import time from the scraped catalog.
# If the catalog is missing, importing this module will fail loudly: this is the
# intended behavior, since the app has no meaningful operation without canyons.
CANYONS: list[CanyonSpec] = _load_catalog()


def filter_canyons(
    max_duration: float,
    experience: list[ExperienceLevel],  # explicit allowlist — not a ceiling; see DECISIONS.md
    drive_times: dict[str, float] | None = None,
    max_drive_hours: float = 8.0,
    max_candidates: int = 8,
) -> list[CanyonSpec]:
    # Collect all canyons that pass the hard filters (duration, experience, drive time).
    # Ordering is intentionally random so repeated queries with short-circuit produce variety.
    # A weighted heuristic can replace this later — see DECISIONS.md.
    allowed = set(experience)

    result = []
    for canyon in CANYONS:
        # Rough duration pre-filter (generous: 1.5× to account for fast parties)
        if canyon.typical_duration_hours > max_duration * 1.5:
            continue
        if canyon.experience_level not in allowed:
            continue
        # Only exclude if drive time is *known* to exceed the limit
        dt = (drive_times or {}).get(canyon.name)
        if dt is not None and dt > max_drive_hours:
            continue
        result.append(canyon)

    random.shuffle(result)
    return result[:max_candidates]
