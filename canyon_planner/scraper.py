"""
scraper.py — Canyon catalog scraper for canyoneeringusa.com.

Crawls Utah region pages, extracts metadata for each canyon, and writes:
  - ~/.cache/canyon-planner/canyon_catalog.json — CanyonSpec stubs loaded by catalog.py
  - ~/.cache/canyon-planner/canyon_specs.json   — merged route detail cache

Run manually or schedule with cron/celery:
    canyon-planner-scrape              # scrape and save
    canyon-planner-scrape --dry-run    # parse and print, no writes
    canyon-planner-scrape -v           # verbose per-canyon progress

Why a separate job rather than on-demand fetching?
The site has ~64 pages. Fetching all of them at planning time would be unacceptably
slow. Instead, this job builds a local catalog that filter_canyons() reads at startup.
The catalog is the sole source of canyons — there is no hardcoded fallback, so this
job must be run at least once before the planner can operate. The spec cache
pre-warming means Phase 1 of the planning loop is skipped for any previously scraped
canyon, dramatically reducing planning latency on repeat queries.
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
from .models import ExperienceLevel
from .tools import geocode

logger = logging.getLogger(__name__)

_BASE_URL = "https://canyoneeringusa.com"
_CATALOG_FILE = Path.home() / ".cache" / "canyon-planner" / "canyon_catalog.json"

# Maximum concurrent page fetches. The site is on Squarespace (shared hosting) so
# keep this conservative — 5 concurrent workers is plenty and avoids overloading it.
_MAX_WORKERS = 5

# Seconds between Nominatim geocoding requests.
# Nominatim's ToS requires no more than 1 request/second; we respect that here.
# Page fetching is concurrent and not rate-limited to this delay.
_GEOCODE_DELAY = 1.1

# Regions available as HTML pages on canyoneeringusa.com.
# Format: {url_slug: display_name}
# The Swell region is PDF-only on the site and therefore not scraped — those
# canyons are simply absent from the catalog until a Swell-specific source is added.
_REGION_SLUGS: dict[str, str] = {
    "zion/technical": "Zion",
    "escalante": "Escalante",
    "cedar-mesa": "Cedar Mesa",
    "north-wash": "North Wash",
    "robbers-roost": "Robbers Roost",
}

# Approximate trailhead region centres — used as a last-resort coordinate
# fallback when Nominatim can't geocode a specific canyon name.
_REGION_CENTERS: dict[str, tuple[float, float]] = {
    "Zion": (37.30, -113.05),
    "Escalante": (37.78, -111.45),
    "Cedar Mesa": (37.50, -109.90),
    "North Wash": (37.60, -110.45),
    "Robbers Roost": (38.40, -110.30),
}

# Canyon page links whose last path segment matches these are NOT individual canyons.
_NON_CANYON_SLUGS = frozenset({
    "intro", "hikes", "off-trail", "technical",
    "wilderness-permits", "springdale",
})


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


def _extract_labels(soup: BeautifulSoup) -> dict[str, str]:
    """
    Extract structured label→value pairs from the page.

    canyoneeringusa.com encodes logistics fields as:
        <p>LABEL<br/>value</p>
    where LABEL is all-uppercase (e.g. RATING, TIME REQUIRED, PERMIT).
    Both singular (RATING) and plural (RATINGS) variants appear depending on region.
    """
    labels: dict[str, str] = {}
    for p in soup.find_all("p"):
        inner = p.decode_contents()
        if "<br" not in inner:
            continue
        parts = re.split(r"<br\s*/?>", inner, maxsplit=1)
        if len(parts) != 2:
            continue
        label = BeautifulSoup(parts[0], "html.parser").get_text(strip=True).rstrip(":").strip()
        value = BeautifulSoup(parts[1], "html.parser").get_text(strip=True)
        # Only treat it as a label if it's all-uppercase and short (avoids matching
        # ACA rating strings like "4A III (SLOT X)" which are also uppercase).
        if label and label.isupper() and len(label) <= 20:
            labels[label] = value
    return labels


def _aca_to_experience(rating: str) -> ExperienceLevel:
    """
    Map an ACA technical rating string to an ExperienceLevel.

    ACA ratings start with a digit 1–5 (technical difficulty):
        1–2  →  beginner     (walk-in or simple downclimbs)
        3    →  intermediate  (rappels, possibly water)
        4–5  →  expert        (serious technicality, commitment, or danger)
    """
    m = re.match(r"([1-5])", rating.strip())
    if not m:
        return "intermediate"
    level = int(m.group(1))
    if level <= 2:
        return "beginner"
    elif level == 3:
        return "intermediate"
    else:
        return "expert"


def _parse_duration(time_str: str) -> float:
    """
    Parse a duration string like "3-6 hours", "7-10 Hours", "About 8 hours" into a float.

    Takes the upper bound of a range so the pre-filter in filter_canyons() is
    conservative — a "3-6 hour" canyon won't be excluded for a user asking for
    6 hours just because the fast time is 3.
    """
    if not time_str:
        return 6.0
    if "minute" in time_str.lower():
        nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", time_str)]
        return round(max(nums) / 60, 1) if nums else 1.0
    nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", time_str)]
    return max(nums) if nums else 6.0


def _parse_canyon_page(
    url: str, region_name: str
) -> tuple[dict | None, dict | None]:
    """
    Fetch a canyon page and extract catalog and spec data.

    Returns (catalog_entry, spec_entry) where catalog_entry is a CanyonSpec-shaped
    dict (coordinates filled in later by the caller) and spec_entry matches the
    format expected by cache.save(). Returns (None, None) on fetch or parse failure.
    """
    soup = _fetch(url)
    if soup is None:
        return None, None

    # Strip nav chrome so it doesn't pollute body text searches
    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()

    labels = _extract_labels(soup)

    # Canyon name: from page title up to first comma (removes ", Zion National Park" etc.)
    title_elem = soup.find("title")
    if not title_elem:
        return None, None
    name = title_elem.get_text(strip=True).split(" - ")[0].split(",")[0].strip()
    if not name:
        return None, None

    # ACA rating — field is "RATING" on North Wash/Robbers Roost, "RATINGS" on Zion
    rating_raw = labels.get("RATING") or labels.get("RATINGS") or ""
    aca_match = re.match(r"([1-5][ABC](?:\s+[IVX]{1,4})?)", rating_raw)
    technical_rating = aca_match.group(1).strip() if aca_match else (rating_raw[:20].strip() or "unknown")
    experience_level = _aca_to_experience(technical_rating)

    # Danger rating: look for standalone R or X in the rating string
    danger_rating = None
    if re.search(r"\bX\b", rating_raw):
        danger_rating = "X"
    elif re.search(r"\bR\b", rating_raw):
        danger_rating = "R"

    # Duration
    time_raw = labels.get("TIME REQUIRED") or labels.get("TIME") or ""
    typical_duration_hours = _parse_duration(time_raw)

    # Permit
    permit_raw = (labels.get("PERMIT") or "").lower()
    permit_required = "required" in permit_raw and "not required" not in permit_raw

    # Longest rappel in feet
    rappel_raw = labels.get("LONGEST RAPPEL") or ""
    max_rappel_ft = 0
    m = re.search(r"(\d+)\s*(?:feet|ft)", rappel_raw, re.I)
    if m:
        max_rappel_ft = int(m.group(1))

    # Count numbered rappels (R1:, R2:, …) as an approximation of drop count
    full_text = soup.get_text()
    rappel_nums = re.findall(r"\bR(\d+)\s*:", full_text)
    num_drops = max(int(n) for n in rappel_nums) if rappel_nums else 0

    # Description: first body paragraph with real content (skip nav/header noise)
    description = ""
    for p in soup.find_all("p"):
        text = p.get_text(strip=True)
        if len(text) > 100 and text[0].isupper():
            description = text[:500]
            break

    pothole = "pothole" in full_text.lower()

    catalog_entry: dict = {
        "name": name,
        "region": region_name,
        "trailhead_lat": None,   # filled by caller after geocoding
        "trailhead_lon": None,
        "experience_level": experience_level,
        "typical_duration_hours": typical_duration_hours,
        "search_terms": [
            f"{name} canyoneeringusa.com",
            f"{name} trip report 2025 2026 site:roadtripwithryan.com",
        ],
        "watershed_regions": [region_name],
        "source_url": url,
    }

    spec_entry: dict = {
        "technical_rating": technical_rating,
        "num_drops": num_drops,
        "max_rappel_ft": max_rappel_ft,
        "danger_rating": danger_rating,
        "description": description,
        "pothole": pothole,
        "permit_required": permit_required,
        "cached_at": datetime.now(timezone.utc).isoformat(),
    }

    return catalog_entry, spec_entry


def _discover_canyon_urls(region_slug: str) -> list[str]:
    """
    Fetch a region index page and return absolute URLs to individual canyon pages.
    Skips non-canyon links (intro, hikes, off-trail, etc.).
    """
    soup = _fetch(f"{_BASE_URL}/{region_slug}")
    if soup is None:
        return []

    top_segment = region_slug.split("/")[0]
    seen: set[str] = set()
    urls: list[str] = []

    for a in soup.find_all("a", href=True):
        href: str = a["href"].rstrip("/")  # normalise: /region/canyon/ → /region/canyon
        if not href.startswith(f"/{top_segment}/"):
            continue
        slug = href.split("/")[-1]
        if slug in _NON_CANYON_SLUGS:
            continue
        if href not in seen:
            seen.add(href)
            urls.append(f"{_BASE_URL}{href}")

    return urls


def _load_existing_catalog() -> dict:
    """Load the existing catalog JSON, or return an empty structure."""
    if not _CATALOG_FILE.exists():
        return {"canyons": []}
    try:
        return json.loads(_CATALOG_FILE.read_text())
    except Exception as exc:
        logger.warning("Could not read existing catalog (%s) — starting fresh", exc)
        return {"canyons": []}


def _fetch_and_parse(url: str, region_name: str) -> tuple[str, dict | None, dict | None]:
    """
    Worker function for the thread pool: fetch and parse one canyon page.
    Returns (url, catalog_entry, spec_entry) so results can be matched back to URLs.
    """
    catalog_entry, spec_entry = _parse_canyon_page(url, region_name)
    return url, catalog_entry, spec_entry


def scrape_utah_canyons(dry_run: bool = False) -> dict[str, int]:
    """
    Crawl all known Utah regions on canyoneeringusa.com and build the canyon catalog.

    Page fetching is concurrent (_MAX_WORKERS threads) to keep total runtime reasonable.
    Geocoding is serial to respect Nominatim's 1-request/second rate limit.

    Idempotent: re-scraping updates existing entries rather than duplicating them.
    Skips pages that fail to fetch or parse — existing catalog entries are preserved.

    Returns a summary dict: {"discovered": N, "errors": N, "written": N}.
    """
    existing_catalog = _load_existing_catalog()
    existing_specs = spec_cache.load()

    # Phase 1: collect all canyon URLs across all regions (serial, fast)
    url_to_region: dict[str, str] = {}
    for region_slug, region_name in _REGION_SLUGS.items():
        logger.info("Discovering canyons in %s...", region_name)
        urls = _discover_canyon_urls(region_slug)
        logger.info("  Found %d pages in %s", len(urls), region_name)
        for url in urls:
            url_to_region[url] = region_name

    total_urls = len(url_to_region)
    logger.info("Total canyon pages to fetch: %d (using %d workers)", total_urls, _MAX_WORKERS)

    # Phase 2: fetch and parse all canyon pages concurrently
    # Results are unordered (as_completed), so we collect them all before geocoding.
    parsed: list[tuple[dict, dict | None]] = []  # (catalog_entry, spec_entry) pairs
    errors = 0

    with ThreadPoolExecutor(max_workers=_MAX_WORKERS) as pool:
        futures = {
            pool.submit(_fetch_and_parse, url, region): url
            for url, region in url_to_region.items()
        }
        for i, future in enumerate(as_completed(futures), 1):
            url, catalog_entry, spec_entry = future.result()
            if catalog_entry is None:
                logger.warning("  [%d/%d] Failed to parse %s", i, total_urls, url)
                errors += 1
            else:
                logger.info(
                    "  [%d/%d] Parsed: %s (%s, %s, %.1fh)",
                    i, total_urls,
                    catalog_entry["name"], catalog_entry["region"],
                    catalog_entry["experience_level"], catalog_entry["typical_duration_hours"],
                )
                parsed.append((catalog_entry, spec_entry))

    # Phase 3: geocode each canyon serially (Nominatim rate limit: 1 req/sec)
    logger.info("Geocoding %d canyons (serial, Nominatim rate-limited)...", len(parsed))
    new_entries: list[dict] = []
    new_specs: dict[str, dict] = {}

    for catalog_entry, spec_entry in parsed:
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
        new_entries.append(catalog_entry)

        if spec_entry and spec_entry.get("technical_rating") not in (None, "unknown", ""):
            new_specs[name] = spec_entry

    if dry_run:
        logger.info(
            "Dry run complete: %d scraped, %d errors, %d with spec data — nothing written",
            len(new_entries), errors, len(new_specs),
        )
        return {"discovered": len(new_entries), "errors": errors, "written": 0}

    # Phase 4: write outputs
    scraped_names = {e["name"] for e in new_entries}
    retained = [c for c in existing_catalog.get("canyons", []) if c["name"] not in scraped_names]
    merged_catalog: dict = {
        "scraped_at": datetime.now(timezone.utc).isoformat(),
        "source": "canyoneeringusa.com",
        "canyons": new_entries + retained,
    }
    _CATALOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    _CATALOG_FILE.write_text(json.dumps(merged_catalog, indent=2))
    logger.info(
        "Catalog saved: %d total (%d new/updated, %d retained) → %s",
        len(merged_catalog["canyons"]), len(new_entries), len(retained), _CATALOG_FILE,
    )

    merged_specs = {**existing_specs, **new_specs}
    spec_cache.save(merged_specs)
    logger.info(
        "Spec cache: %d total entries (%d new from scraper)",
        len(merged_specs), len(new_specs),
    )

    return {
        "discovered": len(new_entries),
        "errors": errors,
        "written": len(merged_catalog["canyons"]),
    }


@click.command()
@click.option("--dry-run", is_flag=True, help="Parse and log without writing any files")
@click.option("--verbose", "-v", is_flag=True, help="Show detailed per-canyon progress")
def main(dry_run: bool, verbose: bool) -> None:
    """
    Scrape Utah canyon metadata from canyoneeringusa.com and update the local catalog.

    Writes to ~/.cache/canyon-planner/canyon_catalog.json and pre-warms the spec
    cache at ~/.cache/canyon-planner/canyon_specs.json.

    Safe to run repeatedly — existing entries are updated, not duplicated.
    Suitable for cron/celery scheduling.
    """
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    summary = scrape_utah_canyons(dry_run=dry_run)
    click.echo(
        f"\nDone: {summary['discovered']} canyons scraped, "
        f"{summary['errors']} errors, "
        f"{summary['written']} written to catalog."
    )
