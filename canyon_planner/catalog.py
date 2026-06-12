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
from dataclasses import dataclass, field
from pathlib import Path

from .models import ExperienceLevel

# Deferred imports to avoid a circular dependency: embeddings.py imports
# CanyonSpec from this module, so we can't import from embeddings at the
# top level. These are resolved at call-time inside hybrid_filter_canyons().
# The names are re-exported here so tests can monkeypatch them at the
# canyon_planner.catalog level without touching the embeddings module.
from .embeddings import index_exists, query_similar  # noqa: E402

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


@dataclass
class FilterResult:
    """Return type of hybrid_filter_canyons — separates the main candidate pool
    from semantic-only extras so callers can present them differently to the agent.

    semantic_used: True when the vector index was queried for ranking; False when
    the code fell back to hard-filter-only mode (index not yet built). Exposed so
    callers can report the active retrieval path in progress callbacks.
    """
    candidates: list[CanyonSpec] = field(default_factory=list)
    medium_matches: list[CanyonSpec] = field(default_factory=list)
    semantic_used: bool = False


def _passes_hard_filter(
    canyon: CanyonSpec,
    max_duration: float,
    experience: set[str],
    drive_times: dict[str, float],
    max_drive_hours: float,
) -> bool:
    """Return True if canyon satisfies all hard constraints.

    Mirrors the filter logic in filter_canyons() applied to a single canyon,
    extracted here so hybrid_filter_canyons() can classify each canyon while
    walking the semantic ranking without rebuilding the set of allowed canyons.
    """
    if canyon.typical_duration_hours > max_duration * 1.5:
        return False
    if canyon.experience_level not in experience:
        return False
    dt = drive_times.get(canyon.name)
    if dt is not None and dt > max_drive_hours:
        return False
    return True


def hybrid_filter_canyons(
    prompt: str,
    max_duration: float,
    experience: list[ExperienceLevel],
    drive_times: dict[str, float] | None = None,
    max_drive_hours: float = 8.0,
    max_candidates: int = 5,
    n_wildcards: int = 2,
    _canyon_pool: list[CanyonSpec] | None = None,
) -> FilterResult:
    """Hybrid retrieval: hard filters first, semantic ranking second.

    Walks the semantic ranking from query_similar() and splits canyons into:
      Tier 1 — pass all hard constraints (duration, experience, drive time)
      Tier 2 — semantically close but fail ≥1 hard constraint

    Builds the main candidate pool (up to max_candidates) from Tier 1 first,
    then Tier 2 if needed. Appends up to n_wildcards medium matches from the
    remaining Tier 2 entries — returned separately so the agent prompt can
    label them clearly as outside the stated constraints.

    Falls back to filter_canyons() (hard-filter-only) when the vector index
    hasn't been built yet, with medium_matches=[].

    _canyon_pool: override the module-level CANYONS list; used in tests to
    inject a controlled set of canyons without touching disk.
    """
    pool = _canyon_pool if _canyon_pool is not None else CANYONS
    drive_times = drive_times or {}
    allowed = set(experience)

    if not index_exists():
        logger.warning("Vector index not found — falling back to hard-filter-only mode")
        hard_passed = [
            c for c in pool
            if _passes_hard_filter(c, max_duration, allowed, drive_times, max_drive_hours)
        ]
        random.shuffle(hard_passed)
        return FilterResult(candidates=hard_passed[:max_candidates], medium_matches=[], semantic_used=False)

    ranked_names = query_similar(prompt, n_results=len(pool))
    canyon_by_name = {c.name: c for c in pool}

    tier1: list[CanyonSpec] = []
    tier2: list[CanyonSpec] = []
    for name in ranked_names:
        canyon = canyon_by_name.get(name)
        if canyon is None:
            continue
        if _passes_hard_filter(canyon, max_duration, allowed, drive_times, max_drive_hours):
            tier1.append(canyon)
        else:
            tier2.append(canyon)

    # Build main pool: Tier 1 fills first, Tier 2 makes up any shortfall
    candidates: list[CanyonSpec] = []
    candidates.extend(tier1[:max_candidates])
    if len(candidates) < max_candidates:
        remaining_slots = max_candidates - len(candidates)
        candidates.extend(tier2[:remaining_slots])

    # Medium matches: next n_wildcards Tier 2 entries not already in the pool
    candidate_names = {c.name for c in candidates}
    tier2_remaining = [c for c in tier2 if c.name not in candidate_names]
    medium_matches = tier2_remaining[:n_wildcards]

    return FilterResult(candidates=candidates, medium_matches=medium_matches, semantic_used=True)


def search_catalog(
    query: str,
    cached_specs: dict,
    cached_conditions: dict,
    cached_flash_flood: dict,
    drive_times: dict[str, float],
    origin_lat: float | None = None,
    origin_lon: float | None = None,
    max_results: int = 5,
) -> str:
    """Fuzzy-name + semantic catalog search, enriched with all cached data.

    Returns a JSON string containing up to max_results canyons. Each entry
    includes spec data (rating, drops, pothole, permit), conditions (summary,
    source, age), flash flood risk, and drive time — all from local caches so
    the agent can often answer a named-canyon query without any web calls.

    Search order:
      1. Case-insensitive substring match on canyon name (fast, precise)
      2. Semantic vector search via query_similar (catches synonym/description queries)
    Drive time is taken from the pre-computed drive_times dict when available;
    computed live via OSRM for catalog hits that weren't in the original candidate set.
    """
    import json as _json

    # --- Name match ---
    q = query.lower().strip()
    matches: list[CanyonSpec] = [c for c in CANYONS if q in c.name.lower() or c.name.lower() in q]

    # --- Semantic fallback ---
    if not matches:
        try:
            if index_exists():
                canyon_by_name = {c.name: c for c in CANYONS}
                names = query_similar(query, n_results=max_results)
                matches = [canyon_by_name[n] for n in names if n in canyon_by_name]
        except Exception:
            pass

    if not matches:
        return _json.dumps({"results": [], "message": f"No canyons found matching {query!r}"})

    results = []
    for c in matches[:max_results]:
        entry: dict = {
            "name": c.name,
            "region": c.region,
            "experience_level": c.experience_level,
            "typical_duration_hours": c.typical_duration_hours,
        }

        # Drive time — prefer pre-computed; compute live if missing and origin is known
        if c.name in drive_times:
            entry["drive_time_hours"] = drive_times[c.name]
        elif origin_lat is not None and origin_lon is not None:
            try:
                from .tools import get_drive_time_hours
                entry["drive_time_hours"] = get_drive_time_hours(
                    origin_lat, origin_lon, c.trailhead_lat, c.trailhead_lon
                )
            except Exception:
                entry["drive_time_hours"] = None

        # Spec cache
        spec = cached_specs.get(c.name)
        if spec:
            entry.update({
                "technical_rating": spec.get("technical_rating"),
                "num_drops": spec.get("num_drops"),
                "max_rappel_ft": spec.get("max_rappel_ft"),
                "danger_rating": spec.get("danger_rating"),
                "pothole": spec.get("pothole"),
                "permit_required": spec.get("permit_required"),
                "description": spec.get("description"),
                "canyoneeringusa_url": spec.get("canyoneeringusa_url"),
                "rtr_url": spec.get("rtr_url"),
                "ropewiki_url": spec.get("ropewiki_url"),
            })

        # Conditions cache
        cond = cached_conditions.get(c.name)
        if cond:
            entry.update({
                "conditions_summary": cond.get("conditions_summary"),
                "conditions_source": cond.get("conditions_source"),
                "conditions_age_days": cond.get("conditions_age_days"),
                "roadtripwithryan_url": cond.get("roadtripwithryan_url"),
            })

        # Flash flood cache
        ff = cached_flash_flood.get(c.name)
        if ff:
            entry.update({
                "flash_flood_risk": ff.get("flash_flood_risk"),
                "flash_flood_notes": ff.get("flash_flood_notes"),
            })

        results.append(entry)

    return _json.dumps({"results": results}, indent=2)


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
