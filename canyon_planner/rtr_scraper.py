"""
rtr_scraper.py — Canyon catalog enrichment from roadtripryan.com.

Complements the CanyoneeringUSA scraper by:
  1. Enriching existing catalog entries with RTR descriptions, flash flood risk text,
     water condition notes, and a direct rtr_url in the spec cache so the agent has
     a reliable page to fetch for trip reports.
  2. Adding new technical canyons found on RTR that are absent from the
     CanyoneeringUSA catalog (e.g. San Rafael Swell, which is PDF-only there).

CanyoneeringUSA data takes precedence — catalog fields (coordinates, ACA rating,
experience_level) are never overwritten for existing entries. RTR data only fills
gaps and adds the rtr_url pointer.

Run order:
    canyon-planner-scrape → canyon-planner-scrape-rtr → canyon-planner-embed → canyon-planner

Experience-level inference uses three signals in priority order:
  1. ACA rating in RATING field (same mapping as CanyoneeringUSA scraper)
  2. <a class="modern-tag"> elements ("beginner", "intermediate", "expert")
  3. Prose keywords in the description ("beginner canyon", "expert only", etc.)
"""

from __future__ import annotations

import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import click
import httpx
from bs4 import BeautifulSoup

from . import cache as spec_cache
from .models import ExperienceLevel, FlashFloodRisk
from .scraper import _aca_to_experience, _parse_duration
from .tools import geocode

logger = logging.getLogger(__name__)

_BASE_URL = "https://www.roadtripryan.com"
_CATALOG_FILE = Path.home() / ".cache" / "canyon-planner" / "canyon_catalog.json"

# Match CanyoneeringUSA scraper settings for politeness and throughput
_MAX_WORKERS = 5
_GEOCODE_DELAY = 1.1

# Default regions to scrape: the areas that overlap with CanyoneeringUSA coverage
# plus San Rafael Swell, which is PDF-only on CanyoneeringUSA and absent from its catalog.
_RTR_REGIONS: dict[str, str] = {
    "zion":             "Zion",
    "escalante":        "Escalante",
    "cedar-mesa":       "Cedar Mesa",
    "north-wash":       "North Wash",
    "robbers-roost":    "Robbers Roost",
    "san-rafael-swell": "San Rafael Swell",
}

# Fallback coordinates when Nominatim geocoding fails — region approximate centres.
# Includes San Rafael Swell which is absent from scraper.py's _REGION_CENTERS.
_REGION_CENTERS: dict[str, tuple[float, float]] = {
    "Zion":             (37.30, -113.05),
    "Escalante":        (37.78, -111.45),
    "Cedar Mesa":       (37.50, -109.90),
    "North Wash":       (37.60, -110.45),
    "Robbers Roost":    (38.40, -110.30),
    "San Rafael Swell": (38.80, -110.70),
    "Moab":             (38.57, -109.55),
    "Capitol Reef":     (38.20, -111.15),
}


# ---------------------------------------------------------------------------
# HTTP fetch
# ---------------------------------------------------------------------------

def _fetch(url: str) -> BeautifulSoup | None:
    """GET a URL and return parsed HTML, or None on any error."""
    try:
        headers = {"User-Agent": "Mozilla/5.0 (compatible; CanyonPlanner/1.0)"}
        resp = httpx.get(url, headers=headers, timeout=20, follow_redirects=True)
        resp.raise_for_status()
        return BeautifulSoup(resp.text, "html.parser")
    except Exception as exc:
        logger.warning("Fetch failed for %s: %s", url, exc)
        return None


# ---------------------------------------------------------------------------
# Field extraction from trip pages
# ---------------------------------------------------------------------------

def _extract_overview(soup: BeautifulSoup) -> dict[str, str]:
    """Extract structured label→value pairs from a Road Trip Ryan trip page.

    RTR encodes logistics fields as:
        <strong class="overviewLabel">LABEL:</strong>
    where the label and its value are siblings inside a parent element.
    Both are captured by reading the parent's full text and stripping the label prefix.
    """
    labels: dict[str, str] = {}
    for strong in soup.find_all("strong", class_="overviewLabel"):
        label = strong.get_text(strip=True).rstrip(":")
        if not label:
            continue
        parent_text = strong.parent.get_text(strip=True)
        prefix = label + ":"
        value = parent_text[len(prefix):].strip() if parent_text.startswith(prefix) else parent_text.strip()
        labels[label] = value
    return labels


def _is_technical(overview: dict[str, str]) -> bool:
    """Return True when the RATING field contains a valid ACA technical rating (1–5 + A/B/C).

    Hikes, backpacks, and scrambles either have no RATING or a non-ACA value such as
    "Class 3" or "easy". Only ACA-rated canyons are relevant for the planner.
    """
    return bool(re.match(r"[1-5][ABC]", overview.get("RATING", "").strip()))


def _parse_rappels(rappels_str: str) -> tuple[int | None, int | None, bool]:
    """Parse RTR's RAPPELS field into (num_drops, max_rappel_ft, is_minimum).

    is_minimum=True signals the count is a lower bound, not exact — shown as "N+" in the UI.
    Returns None for values that genuinely can't be determined:
      "3 to 25 m ( 83 ft. )"   → (3, 83, False)  — exact count
      "2+ to 16 m ( 53 ft. )"  → (2, 53, True)   — "at least 2"
      "Up to 15 m ( 50 ft. )"  → (1, 50, True)   — "at least 1" implied by known height
      "" or no match            → (None, None, False)
    """
    count_match = re.match(r"(\d+)(\+?)\s*to", rappels_str.strip(), re.IGNORECASE)
    ft_match = re.search(r"(\d+)\s*ft", rappels_str, re.IGNORECASE)

    max_rappel_ft: int | None = int(ft_match.group(1)) if ft_match else None
    is_minimum = False

    if count_match:
        num_drops: int | None = int(count_match.group(1))
        is_minimum = count_match.group(2) == "+"
    elif max_rappel_ft is not None:
        # "Up to X m" — height is known so at least one rappel exists
        num_drops = 1
        is_minimum = True
    else:
        num_drops = None

    return num_drops, max_rappel_ft, is_minimum


def _parse_flashflood(ff_str: str) -> FlashFloodRisk:
    """Map an RTR FLASHFLOOD field value to the canonical FlashFloodRisk literal.

    RTR uses free-form strings — the risk level is always the first word.
    "HIGH", "Moderate risk...", "Low chance..." all map correctly.
    """
    ff = ff_str.lower().strip()
    if ff.startswith("high"):
        return "high"
    if ff.startswith("moderate"):
        return "moderate"
    if ff.startswith("low"):
        return "low"
    return "unknown"


def _infer_experience(
    overview: dict[str, str],
    soup: BeautifulSoup,
    description: str,
) -> ExperienceLevel:
    """Infer experience level from three signals in decreasing reliability order.

    1. ACA rating in the RATING field — most authoritative (same mapping as CanyoneeringUSA)
    2. Page tags (<a class="modern-tag">) — RTR explicitly labels canyons "beginner" etc.
    3. Prose keywords in the description — catches phrasings like "good beginner canyon"
    4. Default: "intermediate" if no signal found

    This inference is only used for RTR-sourced catalog entries. Existing CanyoneeringUSA
    entries are never overwritten.
    """
    # 1. ACA rating
    rating = overview.get("RATING", "").strip()
    if re.match(r"[1-5][ABC]", rating):
        return _aca_to_experience(rating)

    # 2. Explicit page tags
    tags = {a.get_text(strip=True).lower() for a in soup.find_all("a", class_="modern-tag")}
    if "expert" in tags:
        return "expert"
    if "intermediate" in tags:
        return "intermediate"
    if "beginner" in tags:
        return "beginner"

    # 3. Prose keywords
    text = description.lower()
    expert_phrases = ["expert only", "experts only", "expert canyoneer", "advanced only", "serious canyoneer"]
    beginner_phrases = [
        "beginner canyon", "good beginner", "great beginner", "perfect beginner",
        "suitable for beginners", "beginners canyon", "beginner canyoneer",
        "introduction to canyoneering", "quintessential beginner",
    ]
    intermediate_phrases = ["intermediate canyon", "intermediate canyoneer"]

    if any(p in text for p in expert_phrases):
        return "expert"
    if any(p in text for p in beginner_phrases):
        return "beginner"
    if any(p in text for p in intermediate_phrases):
        return "intermediate"

    return "intermediate"


# ---------------------------------------------------------------------------
# Name normalisation and catalog matching
# ---------------------------------------------------------------------------

def _normalize_name(name: str) -> str:
    """Normalise a canyon name for fuzzy matching between RTR and CanyoneeringUSA.

    Lowercases, strips possessives, collapses whitespace, and removes leading "the"
    and trailing "canyon" since these vary between sources
    (e.g. "Behunin" vs "Behunin Canyon" vs "Behunin's Canyon").
    """
    name = name.lower()
    name = re.sub(r"'s\b", "", name)
    name = re.sub(r"\s+", " ", name).strip()
    name = re.sub(r"\s+canyon$", "", name)
    name = re.sub(r"^the\s+", "", name)
    return name.strip()


def _match_catalog(rtr_name: str, catalog_canyons: list[dict]) -> dict | None:
    """Find a catalog entry that likely corresponds to the given RTR canyon name.

    Tries exact normalized match first, then substring containment as a fallback.
    Returns the first confident match or None if no match is found.
    """
    norm_rtr = _normalize_name(rtr_name)
    # Pass 1: exact match after normalization
    for entry in catalog_canyons:
        if _normalize_name(entry["name"]) == norm_rtr:
            return entry
    # Pass 2: one is a substring of the other (e.g. "orderville" ↔ "orderville canyon")
    for entry in catalog_canyons:
        norm_cat = _normalize_name(entry["name"])
        if norm_rtr in norm_cat or norm_cat in norm_rtr:
            return entry
    return None


# ---------------------------------------------------------------------------
# Trip page parser
# ---------------------------------------------------------------------------

def _parse_trip_page(url: str, region_name: str) -> tuple[dict | None, dict | None]:
    """Fetch an RTR trip page and extract catalog + spec data.

    Returns (catalog_entry, spec_entry) for technical canyons, (None, None) for
    non-technical trips (hikes, scrambles) or on fetch/parse failure.

    catalog_entry matches the CanyonSpec dict shape; trailhead coords are left None
    and filled by the caller's geocoding pass.
    spec_entry matches the spec cache format, augmented with rtr_url, flashflood_text,
    and water_text for downstream use by the agent.
    """
    soup = _fetch(url)
    if soup is None:
        return None, None

    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()

    overview = _extract_overview(soup)
    if not _is_technical(overview):
        return None, None

    # Name: h1 text before the first | separator ("Keyhole Canyon | Zion Main Canyon")
    h1 = soup.find("h1")
    if not h1:
        return None, None
    name = h1.get_text(separator="|", strip=True).split("|")[0].strip()
    if not name:
        return None, None

    # Description: first substantial paragraph
    description = ""
    for p in soup.find_all("p"):
        text = p.get_text(strip=True)
        if len(text) > 120 and text[0].isupper():
            description = text[:500]
            break

    technical_rating = overview.get("RATING", "unknown").split()[0][:10].strip()
    experience_level = _infer_experience(overview, soup, description)
    typical_duration_hours = _parse_duration(overview.get("LENGTH", ""))
    num_drops, max_rappel_ft, num_drops_minimum = _parse_rappels(overview.get("RAPPELS", ""))
    if num_drops is None and max_rappel_ft is not None:
        logger.warning(
            "Data inconsistency for %r: max_rappel_ft=%s but num_drops unknown — "
            "RAPPELS field was %r. Check source page.",
            url, max_rappel_ft, overview.get("RAPPELS", ""),
        )
    flashflood_text = overview.get("FLASHFLOOD", "")
    water_text = overview.get("WATER", "")

    # Danger rating embedded in the ACA rating string (e.g. "3B R-" or "4A X")
    rating_raw = overview.get("RATING", "")
    danger_rating = None
    if re.search(r"\bX\b", rating_raw):
        danger_rating = "X"
    elif re.search(r"\bR\b", rating_raw):
        danger_rating = "R"

    full_text = soup.get_text().lower()
    permit_required = "permit is required" in full_text
    pothole = "pothole" in overview.get("GEAR", "").lower()

    catalog_entry: dict = {
        "name": name,
        "region": region_name,
        "trailhead_lat": None,
        "trailhead_lon": None,
        "experience_level": experience_level,
        "typical_duration_hours": typical_duration_hours,
        "search_terms": [
            f"{name} roadtripryan.com",
            f"{name} trip report 2025 2026 site:roadtripryan.com",
        ],
        "watershed_regions": [region_name],
        "source_url": url,
    }

    spec_entry: dict = {
        # Core fields — identical shape to scraper.py's spec_entry so prompts.py
        # can access all fields without KeyError regardless of source.
        "technical_rating": technical_rating,
        "num_drops": num_drops,
        "max_rappel_ft": max_rappel_ft,
        "num_drops_minimum": num_drops_minimum,
        "danger_rating": danger_rating,
        "description": description,
        "pothole": pothole,
        "permit_required": permit_required,
        "cached_at": datetime.now(timezone.utc).isoformat(),
        # RTR-specific extras consumed by the agent prompt
        "rtr_url": url,
        "flashflood_text": flashflood_text,
        "water_text": water_text,
    }

    return catalog_entry, spec_entry


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

def _discover_trip_urls(region_slug: str) -> list[str]:
    """Fetch a region area page and return all absolute trip page URLs it links to.

    RTR region index pages at /go/a/utah/{slug} embed all trip hrefs directly in
    their HTML — no pagination or JS rendering needed. Returns [] on fetch failure.
    """
    soup = _fetch(f"{_BASE_URL}/go/a/utah/{region_slug}")
    if soup is None:
        return []

    seen: set[str] = set()
    urls: list[str] = []

    for a in soup.find_all("a", href=True):
        href: str = a["href"]
        # Match only trip paths (not area index or other pages)
        if re.match(r"^/go/t/utah/[a-z0-9-]+/[a-z0-9-]+$", href) and href not in seen:
            seen.add(href)
            urls.append(f"{_BASE_URL}{href}")

    return urls


# ---------------------------------------------------------------------------
# Catalog I/O
# ---------------------------------------------------------------------------

def _load_existing_catalog() -> dict:
    """Load the existing catalog JSON, or return an empty structure."""
    if not _CATALOG_FILE.exists():
        return {"canyons": []}
    try:
        return json.loads(_CATALOG_FILE.read_text())
    except Exception as exc:
        logger.warning("Could not read existing catalog (%s) — starting fresh", exc)
        return {"canyons": []}


# ---------------------------------------------------------------------------
# Main scrape function
# ---------------------------------------------------------------------------

def scrape_rtr(
    regions: dict[str, str] | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    """Scrape RTR and merge results into the existing canyon catalog.

    Phase 1 — Discover: concurrently fetch each region area page to collect trip URLs.
    Phase 2 — Parse: concurrently fetch and parse trip pages, keeping only technical canyons.
    Phase 3 — Match: match RTR canyons against the existing catalog by normalized name.
               Matched → enrich spec cache (rtr_url, description gap-fill, ff/water text).
               Unmatched → stage for geocoding and addition as new catalog entry.
    Phase 4 — Geocode: geocode new canyons serially (Nominatim 1 req/s rate limit).
    Phase 5 — Write: update catalog + spec cache on disk (skipped when dry_run=True).

    Returns a summary dict: {"found": N, "matched": N, "new": N, "errors": N}.
    """
    if regions is None:
        regions = _RTR_REGIONS

    existing_catalog = _load_existing_catalog()
    existing_specs = spec_cache.load()
    catalog_canyons: list[dict] = existing_catalog.get("canyons", [])

    # --- Phase 1: discover trip URLs ---
    url_to_region: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
        region_futures = {
            pool.submit(_discover_trip_urls, slug): (slug, name)
            for slug, name in regions.items()
        }
        for future in as_completed(region_futures):
            slug, region_name = region_futures[future]
            urls = future.result()
            logger.info("  %s: %d trip URLs discovered", region_name, len(urls))
            for url in urls:
                url_to_region[url] = region_name

    logger.info(
        "Discovery complete: %d URLs across %d regions", len(url_to_region), len(regions)
    )

    # --- Phase 2: fetch and parse trip pages ---
    parsed: list[tuple[dict, dict]] = []
    errors = 0

    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
        page_futures = {
            pool.submit(_parse_trip_page, url, url_to_region[url]): url
            for url in url_to_region
        }
        total = len(page_futures)
        for i, future in enumerate(as_completed(page_futures), 1):
            url = page_futures[future]
            try:
                catalog_entry, spec_entry = future.result()
            except Exception as exc:
                logger.warning("[%d/%d] Error parsing %s: %s", i, total, url, exc)
                errors += 1
                continue
            if catalog_entry is not None:
                logger.debug(
                    "[%d/%d] Technical: %s (%s)",
                    i, total, catalog_entry["name"], catalog_entry["region"],
                )
                parsed.append((catalog_entry, spec_entry))

    logger.info("Parsed %d technical canyons (%d errors)", len(parsed), errors)

    # --- Phase 3: match against existing catalog ---
    updated_specs = dict(existing_specs)
    new_entries: list[tuple[dict, dict]] = []
    matched = 0

    for catalog_entry, spec_entry in parsed:
        rtr_name = catalog_entry["name"]
        match = _match_catalog(rtr_name, catalog_canyons)

        if match:
            # Enrich spec cache — never overwrite catalog fields; CanyoneeringUSA takes precedence
            canonical = match["name"]
            entry = dict(updated_specs.get(canonical, {}))
            entry["rtr_url"] = spec_entry["rtr_url"]
            if not entry.get("description"):
                entry["description"] = spec_entry["description"]
            if not entry.get("flashflood_text"):
                entry["flashflood_text"] = spec_entry["flashflood_text"]
            if not entry.get("water_text"):
                entry["water_text"] = spec_entry["water_text"]
            updated_specs[canonical] = entry
            matched += 1
            logger.debug("  Matched: RTR %r → catalog %r", rtr_name, canonical)
        else:
            new_entries.append((catalog_entry, spec_entry))
            logger.debug("  New canyon: %r (%s)", rtr_name, catalog_entry["region"])

    # --- Phase 4: geocode new canyons ---
    geocoded: list[tuple[dict, dict]] = []
    logger.info("Geocoding %d new canyons...", len(new_entries))

    for catalog_entry, spec_entry in new_entries:
        name = catalog_entry["name"]
        region_name = catalog_entry["region"]

        coords = geocode(f"{name} trailhead Utah")
        time.sleep(_GEOCODE_DELAY)
        if coords is None:
            coords = geocode(f"{name} canyon Utah")
            time.sleep(_GEOCODE_DELAY)
        if coords is None:
            coords = _REGION_CENTERS.get(region_name, (38.5, -111.0))
            logger.debug("  Geocode fallback for %s → region centre %s", name, coords)

        catalog_entry["trailhead_lat"] = coords[0]
        catalog_entry["trailhead_lon"] = coords[1]
        geocoded.append((catalog_entry, spec_entry))

    if dry_run:
        logger.info(
            "Dry run complete: %d technical, %d matched, %d new — nothing written",
            len(parsed), matched, len(new_entries),
        )
        return {"found": len(parsed), "matched": matched, "new": len(new_entries), "errors": errors}

    # --- Phase 5: write outputs ---
    existing_names = {c["name"] for c in catalog_canyons}
    truly_new = [(ce, se) for ce, se in geocoded if ce["name"] not in existing_names]

    for ce, se in truly_new:
        updated_specs[ce["name"]] = se

    merged_catalog: dict = {
        "scraped_at": existing_catalog.get("scraped_at", datetime.now(timezone.utc).isoformat()),
        "rtr_scraped_at": datetime.now(timezone.utc).isoformat(),
        "source": "canyoneeringusa.com + roadtripryan.com",
        "canyons": catalog_canyons + [ce for ce, _ in truly_new],
    }
    _CATALOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    _CATALOG_FILE.write_text(json.dumps(merged_catalog, indent=2))

    spec_cache.save(updated_specs)

    logger.info(
        "RTR scrape complete — %d technical canyons, %d matched/enriched, %d new added",
        len(parsed), matched, len(truly_new),
    )
    return {"found": len(parsed), "matched": matched, "new": len(truly_new), "errors": errors}


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

@click.command()
@click.option("--dry-run", is_flag=True, help="Parse and log without writing any files")
@click.option("--verbose", "-v", is_flag=True, help="Show detailed per-canyon progress")
@click.option(
    "--region",
    "extra_regions",
    multiple=True,
    help="Add an extra region slug beyond the defaults (e.g. moab, capitol-reef)",
)
def main(dry_run: bool, verbose: bool, extra_regions: tuple[str, ...]) -> None:
    """Scrape Road Trip Ryan and enrich the canyon catalog.

    Enriches existing CanyoneeringUSA entries with RTR descriptions, flash flood
    text, and rtr_url. Adds new technical canyons found only on RTR (e.g. San
    Rafael Swell canyons that are PDF-only on CanyoneeringUSA).

    Run after canyon-planner-scrape:

    \b
      canyon-planner-scrape
      canyon-planner-scrape-rtr
      canyon-planner-embed
      canyon-planner
    """
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    regions = dict(_RTR_REGIONS)
    for slug in extra_regions:
        regions[slug] = slug.replace("-", " ").title()

    summary = scrape_rtr(regions=regions, dry_run=dry_run)
    click.echo(
        f"\nDone: {summary['found']} technical canyons found, "
        f"{summary['matched']} matched/enriched, "
        f"{summary['new']} new added to catalog, "
        f"{summary['errors']} errors."
    )
