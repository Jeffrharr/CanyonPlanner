from __future__ import annotations

import json
import logging
import random
from dataclasses import dataclass
from pathlib import Path

from .models import ExperienceLevel

logger = logging.getLogger(__name__)

# Path where canyon-planner-scrape writes the scraped catalog.
# Loaded at import time; if absent the hardcoded _BUILTIN_CANYONS list is used.
_CATALOG_FILE = Path.home() / ".cache" / "canyon-planner" / "canyon_catalog.json"


@dataclass
class CanyonSpec:
    """Minimal stub — route specs are fetched live from canyoneeringusa.com by the agent."""
    name: str
    region: str
    trailhead_lat: float   # used only for OSRM drive time calculation
    trailhead_lon: float   # used only for OSRM drive time calculation
    experience_level: ExperienceLevel  # rough pre-filter
    typical_duration_hours: float  # rough pre-filter
    search_terms: list[str]
    watershed_regions: list[str]


_BUILTIN_CANYONS: list[CanyonSpec] = [
    CanyonSpec(
        name="Little Wild Horse",
        region="San Rafael Swell",
        trailhead_lat=38.6347,
        trailhead_lon=-110.8764,
        experience_level="beginner",
        typical_duration_hours=4.0,
        search_terms=[
            "Little Wild Horse canyon canyoneeringusa.com",
            "Little Wild Horse canyon trip report 2025 2026 site:roadtripwithryan.com",
            "Little Wild Horse slot canyon conditions recent",
        ],
        watershed_regions=["San Rafael River", "Eastern Utah"],
    ),
    CanyonSpec(
        name="Bell Canyon",
        region="San Rafael Swell",
        trailhead_lat=38.6300,
        trailhead_lon=-110.8900,
        experience_level="beginner",
        typical_duration_hours=4.0,
        search_terms=[
            "Bell Canyon San Rafael Swell canyoneeringusa.com",
            "Bell Canyon San Rafael trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["San Rafael River", "Eastern Utah"],
    ),
    CanyonSpec(
        name="Crack Canyon",
        region="San Rafael Swell",
        trailhead_lat=38.7400,
        trailhead_lon=-110.5440,
        experience_level="beginner",
        typical_duration_hours=3.0,
        search_terms=[
            "Crack Canyon San Rafael Swell canyoneeringusa.com",
            "Crack Canyon Utah trip report 2025 2026",
        ],
        watershed_regions=["San Rafael River", "Eastern Utah"],
    ),
    CanyonSpec(
        name="Ding & Dang Canyons",
        region="San Rafael Swell",
        trailhead_lat=38.7500,
        trailhead_lon=-110.5500,
        experience_level="beginner",
        typical_duration_hours=4.0,
        search_terms=[
            "Ding Dang Canyon San Rafael Swell canyoneeringusa.com",
            "Ding Dang canyon Utah trip report 2025 2026",
        ],
        watershed_regions=["San Rafael River", "Eastern Utah"],
    ),
    CanyonSpec(
        name="Leprechaun Canyon",
        region="Hanksville",
        trailhead_lat=38.3600,
        trailhead_lon=-110.5800,
        experience_level="beginner",
        typical_duration_hours=3.0,
        search_terms=[
            "Leprechaun Canyon Utah canyoneeringusa.com",
            "Leprechaun Canyon Hanksville trip report 2025 2026",
        ],
        watershed_regions=["Dirty Devil River", "Eastern Utah"],
    ),
    CanyonSpec(
        name="Peek-a-boo Gulch",
        region="Escalante",
        trailhead_lat=37.7700,
        trailhead_lon=-111.4900,
        experience_level="beginner",
        typical_duration_hours=4.0,
        search_terms=[
            "Peek-a-boo Gulch Escalante canyoneeringusa.com",
            "Peekaboo Dry Fork Escalante trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Escalante River", "Grand Staircase"],
    ),
    CanyonSpec(
        name="Spooky Gulch",
        region="Escalante",
        trailhead_lat=37.7700,
        trailhead_lon=-111.4900,
        experience_level="beginner",
        typical_duration_hours=3.0,
        search_terms=[
            "Spooky Gulch Escalante canyoneeringusa.com",
            "Spooky Gulch canyon trip report 2025 2026",
        ],
        watershed_regions=["Escalante River", "Grand Staircase"],
    ),
    CanyonSpec(
        name="Zebra Slot",
        region="Escalante",
        trailhead_lat=37.7800,
        trailhead_lon=-111.4800,
        experience_level="beginner",
        typical_duration_hours=4.0,
        search_terms=[
            "Zebra Slot canyon Escalante canyoneeringusa.com",
            "Zebra Slot canyon trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Escalante River", "Grand Staircase"],
    ),
    CanyonSpec(
        name="Willis Creek",
        region="Bryce Canyon area",
        trailhead_lat=37.5600,
        trailhead_lon=-112.1200,
        experience_level="beginner",
        typical_duration_hours=3.0,
        search_terms=[
            "Willis Creek slot canyon Utah canyoneeringusa.com",
            "Willis Creek canyon trip report 2025 2026",
        ],
        watershed_regions=["Paria River", "Southern Utah"],
    ),
    CanyonSpec(
        name="Buckskin Gulch",
        region="Paria Plateau",
        trailhead_lat=37.0800,
        trailhead_lon=-112.0200,
        experience_level="intermediate",
        typical_duration_hours=11.0,
        search_terms=[
            "Buckskin Gulch canyoneeringusa.com",
            "Buckskin Gulch trip report 2025 2026 site:roadtripwithryan.com",
            "Buckskin Gulch conditions potholes Wire Pass",
        ],
        watershed_regions=["Paria River", "Southern Utah"],
    ),
    CanyonSpec(
        name="The Narrows (bottom-up)",
        region="Zion National Park",
        trailhead_lat=37.2980,
        trailhead_lon=-112.9474,
        experience_level="beginner",
        typical_duration_hours=6.0,
        search_terms=[
            "Zion Narrows bottom up canyoneeringusa.com",
            "Zion Narrows trip report water level 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Virgin River", "Zion", "Southern Utah"],
    ),
    CanyonSpec(
        name="Kanarra Creek",
        region="Kolob Canyon",
        trailhead_lat=37.5380,
        trailhead_lon=-113.1760,
        experience_level="beginner",
        typical_duration_hours=4.0,
        search_terms=[
            "Kanarra Creek canyon canyoneeringusa.com",
            "Kanarra Creek trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Virgin River", "Southern Utah"],
    ),
    CanyonSpec(
        name="Pine Creek Canyon",
        region="Zion National Park",
        trailhead_lat=37.2100,
        trailhead_lon=-112.9450,
        experience_level="intermediate",
        typical_duration_hours=4.0,
        search_terms=[
            "Pine Creek Canyon Zion canyoneeringusa.com",
            "Pine Creek Canyon Zion trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Virgin River", "Zion", "Southern Utah"],
    ),
    CanyonSpec(
        name="The Subway",
        region="Zion National Park",
        trailhead_lat=37.3600,
        trailhead_lon=-113.0600,
        experience_level="intermediate",
        typical_duration_hours=8.5,
        search_terms=[
            "Zion Subway Left Fork canyoneeringusa.com",
            "Zion Subway trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Virgin River", "Zion", "Southern Utah"],
    ),
    CanyonSpec(
        name="Mystery Canyon",
        region="Zion National Park",
        trailhead_lat=37.3050,
        trailhead_lon=-112.9400,
        experience_level="intermediate",
        typical_duration_hours=6.5,
        search_terms=[
            "Mystery Canyon Zion canyoneeringusa.com",
            "Mystery Canyon Zion trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Virgin River", "Zion", "Southern Utah"],
    ),
    CanyonSpec(
        name="Neon Canyon",
        region="Escalante",
        trailhead_lat=37.7900,
        trailhead_lon=-111.2700,
        experience_level="intermediate",
        typical_duration_hours=6.5,
        search_terms=[
            "Neon Canyon Golden Cathedral Escalante canyoneeringusa.com",
            "Neon Canyon Escalante trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Escalante River", "Grand Staircase"],
    ),
    CanyonSpec(
        name="Choprock Canyon",
        region="Escalante",
        trailhead_lat=37.8100,
        trailhead_lon=-111.3400,
        experience_level="intermediate",
        typical_duration_hours=8.0,
        search_terms=[
            "Choprock Canyon Escalante canyoneeringusa.com",
            "Choprock Canyon trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Escalante River", "Grand Staircase"],
    ),
    CanyonSpec(
        name="Coyote Gulch",
        region="Escalante",
        trailhead_lat=37.5900,
        trailhead_lon=-111.4000,
        experience_level="intermediate",
        typical_duration_hours=9.0,
        search_terms=[
            "Coyote Gulch Escalante canyoneeringusa.com",
            "Coyote Gulch trip report 2025 2026 site:roadtripwithryan.com",
        ],
        watershed_regions=["Escalante River", "Grand Staircase"],
    ),
    CanyonSpec(
        name="Sandthrax",
        region="San Rafael Swell",
        trailhead_lat=38.5900,
        trailhead_lon=-110.7600,
        experience_level="intermediate",
        typical_duration_hours=5.5,
        search_terms=[
            "Sandthrax canyon San Rafael Swell canyoneeringusa.com",
            "Sandthrax canyon trip report 2025 2026",
        ],
        watershed_regions=["San Rafael River", "Eastern Utah"],
    ),
    CanyonSpec(
        name="Death Hollow",
        region="Escalante",
        trailhead_lat=37.8200,
        trailhead_lon=-111.6000,
        experience_level="expert",
        typical_duration_hours=11.0,
        search_terms=[
            "Death Hollow Escalante canyoneeringusa.com",
            "Death Hollow Escalante trip report 2025 2026",
        ],
        watershed_regions=["Escalante River", "Grand Staircase"],
    ),
    CanyonSpec(
        name="Black Box of the San Rafael",
        region="San Rafael Swell",
        trailhead_lat=38.9000,
        trailhead_lon=-110.8000,
        experience_level="expert",
        typical_duration_hours=12.0,
        search_terms=[
            "Black Box San Rafael River canyoneeringusa.com",
            "Black Box San Rafael trip report 2025 2026",
        ],
        watershed_regions=["San Rafael River", "Eastern Utah"],
    ),
]


def _load_catalog() -> list[CanyonSpec]:
    """
    Load the scraped canyon catalog from JSON (written by canyon-planner-scrape).

    Returns an empty list if the catalog file doesn't exist yet or is unreadable,
    so the caller falls back to _BUILTIN_CANYONS without raising.
    Entries with missing coordinates are skipped because drive-time calculations
    require valid lat/lon values.
    """
    if not _CATALOG_FILE.exists():
        logger.debug("Canyon catalog not found at %s — using builtin list", _CATALOG_FILE)
        return []
    try:
        data = json.loads(_CATALOG_FILE.read_text())
        canyons = []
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
        logger.info("Canyon catalog: loaded %d entries from %s", len(canyons), _CATALOG_FILE)
        return canyons
    except Exception as exc:
        logger.warning("Canyon catalog unreadable (%s) — using builtin list", exc)
        return []


def _build_canyon_list() -> list[CanyonSpec]:
    """
    Merge the scraped catalog with the builtin list.

    Scraped entries take priority (they have richer, site-sourced data).
    Builtin entries whose names don't appear in the catalog are appended as
    fallback — this keeps Swell canyons (PDF-only on the site, not scraped)
    in the candidate pool.
    """
    catalog = _load_catalog()
    if not catalog:
        return list(_BUILTIN_CANYONS)
    scraped_names = {c.name for c in catalog}
    fallbacks = [c for c in _BUILTIN_CANYONS if c.name not in scraped_names]
    if fallbacks:
        logger.debug(
            "Canyon list: %d scraped + %d builtin fallbacks (%s)",
            len(catalog), len(fallbacks),
            ", ".join(c.name for c in fallbacks),
        )
    return catalog + fallbacks


# Module-level canyon list — used by filter_canyons() and the orchestrator.
# Built once at import time from the scraped catalog (if available) plus builtins.
CANYONS: list[CanyonSpec] = _build_canyon_list()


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
