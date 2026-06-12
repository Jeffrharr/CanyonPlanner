from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone

import anthropic
from langsmith import traceable
from langsmith.wrappers import wrap_anthropic

from . import cache as spec_cache
from .catalog import filter_canyons, hybrid_filter_canyons, search_catalog
from .evaluator import evaluate_response
from .models import CanyonRecommendation, PlannerResponse, RecommendationRating, UserConstraints
from .prompts import SYSTEM_PROMPT, build_user_message
from .tools import geocode, get_drive_time_hours, get_nws_flash_flood_alerts, web_fetch, web_search

logger = logging.getLogger(__name__)

MODEL = "claude-haiku-4-5-20251001"
PARSE_MODEL = "claude-haiku-4-5-20251001"
MAX_ITERATIONS = 60
MAX_DRIVE_HOURS = 8.0

TOOL_DEFS = [
    {
        "name": "web_search",
        "description": (
            "Search the web for canyon route information, trip reports, and weather. "
            "Use targeted queries like '[canyon name] canyoneeringusa.com' for route specs "
            "or '[canyon name] trip report 2026 site:roadtripwithryan.com' for conditions."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search query"},
                "max_results": {
                    "type": "integer",
                    "description": "Number of results to return (default 5)",
                    "default": 5,
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "web_fetch",
        "description": (
            "Fetch and read the full text content of a specific URL — use for canyoneeringusa.com "
            "route pages, roadtripwithryan.com trip reports, or NWS weather pages."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "URL to fetch"},
            },
            "required": ["url"],
        },
    },
    {
        "name": "search_catalog",
        "description": (
            "Search the local canyon catalog by name or natural language query. "
            "Returns spec data (rating, rappels, pothole, permit), cached conditions, "
            "flash flood risk, and drive time for each match. "
            "Use this when the user asks about a specific canyon by name, or to discover "
            "canyons beyond the initial candidates list. Cached data may allow you to answer "
            "without any web_search or web_fetch calls."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Canyon name, region, or natural language description (e.g. 'Leprechaun Canyon', 'technical slot Zion')",
                },
            },
            "required": ["query"],
        },
        # Cache the tool definitions along with the system prompt
        "cache_control": {"type": "ephemeral"},
    },
]


def _make_client() -> anthropic.Anthropic:
    # wrap_anthropic patches messages.create/stream so every API call is auto-traced in LangSmith.
    # It's a no-op when LANGSMITH_TRACING is not set — safe to always call, no conditional needed.
    return wrap_anthropic(anthropic.Anthropic())


def _make_executor(
    cached_specs: dict,
    cached_conditions: dict,
    cached_flash_flood: dict,
    drive_times: dict[str, float],
    origin_lat: float | None,
    origin_lon: float | None,
):
    """Build a tool executor closure with access to caches and origin coords.

    Returns a callable(name, inputs) -> str that dispatches tool calls.
    search_catalog is wired here (not as a module-level function) because it
    needs the live caches and origin coords that only exist inside run_planner.
    """
    def execute(name: str, inputs: dict) -> str:
        if name == "web_search":
            return web_search(inputs["query"], inputs.get("max_results", 5))
        if name == "web_fetch":
            return web_fetch(inputs["url"])
        if name == "search_catalog":
            return search_catalog(
                query=inputs["query"],
                cached_specs=cached_specs,
                cached_conditions=cached_conditions,
                cached_flash_flood=cached_flash_flood,
                drive_times=drive_times,
                origin_lat=origin_lat,
                origin_lon=origin_lon,
            )
        return json.dumps({"error": f"unknown tool: {name}"})
    return execute


def _parse_response(response: anthropic.types.Message) -> PlannerResponse:
    text = "".join(
        block.text for block in response.content if hasattr(block, "text")
    )

    # Try fenced JSON block first, then bare object
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if not m:
        m = re.search(r"(\{.*\})", text, re.DOTALL)
    if not m:
        raise ValueError(f"No JSON found in Claude response:\n{text[:500]}")

    data = json.loads(m.group(1))

    recs = []
    for r in data.get("recommendations", []):
        age = r.get("conditions_age_days")
        caveats: list[str] = r.get("caveats") or []

        # Guard against miscalculated ages: negative or impossibly large (> 2 years)
        # are zeroed out as arithmetic errors, distinct from the > 60 staleness rule.
        if age is not None and (age < 0 or age > 730):
            r["conditions_age_days"] = None
            age = None
            if not any("stale" in c.lower() for c in caveats):
                caveats.append("Conditions data age could not be verified — treat as stale")
            r["caveats"] = caveats

        # Derive recommended bool from the 4-tier recommendation field when present.
        # Falls back to the legacy bool field for responses from older prompts.
        rating = r.get("recommendation")
        if rating:
            r["recommended"] = (rating != "not_recommended")
        elif "recommended" not in r:
            r["recommended"] = False

        # Hard cutoffs — override the agent's tier regardless of score.
        # These are absolute safety rules, not quality judgments.
        if r.get("flash_flood_risk") == "high":
            r["recommendation"] = "not_recommended"
            r["recommended"] = False
        if age is None or (isinstance(age, int) and age > 60):
            r["recommendation"] = "not_recommended"
            r["recommended"] = False
            if isinstance(age, int) and age > 60:
                if not any("stale" in c.lower() for c in caveats):
                    caveats.append(
                        f"Conditions are {age} days old — too stale to recommend; verify independently"
                    )
                r["caveats"] = caveats

        # Normalize danger_rating: Claude sometimes emits "R-" or "X-rated" instead of "R"/"X"
        dr = r.get("danger_rating")
        if isinstance(dr, str):
            dr = dr.strip().upper()
            if dr.startswith("R"):
                r["danger_rating"] = "R"
            elif dr.startswith("X"):
                r["danger_rating"] = "X"
            else:
                r["danger_rating"] = None
        recs.append(CanyonRecommendation(**r))

    recommendations = recs
    return PlannerResponse(
        recommendations=recommendations,
        flash_flood_outlook_url=data.get("flash_flood_outlook_url"),
        generated_at=datetime.now(timezone.utc),
    )


_EVAL_WEIGHTS: dict[str, float] = {
    "recency": 0.30,              # freshness of conditions — primary safety signal
    "conditions_grounding": 0.25, # are summaries sourced from real trip reports?
    "constraint_adherence": 0.25, # does it match the user's experience/duration/drive?
    "recommendation_coherence": 0.20,  # is the tier logical given the data?
}


def _apply_eval_weights(result: PlannerResponse) -> PlannerResponse:
    """Adjust recommendation tiers using weighted evaluator scores.

    Runs after evaluate_response(). For each canyon that has an eval result and a
    passing recommendation (not already "not_recommended" from a hard cutoff), computes
    a weighted quality score and maps it to a tier:
      ≥ 8.0 → highly_recommended
      6.0–7.9 → recommended
      4.0–5.9 → somewhat_recommended
      < 4.0  → not_recommended

    Canyons at "not_recommended" from hard cutoffs are never upgraded.
    Canyons with eval=None (evaluator failed) are left unchanged.
    """
    updated_recs = []
    for rec in result.recommendations:
        if rec.eval is None or rec.recommendation is None or rec.recommendation == "not_recommended":
            updated_recs.append(rec)
            continue

        score = sum(
            getattr(rec.eval, dim) * w
            for dim, w in _EVAL_WEIGHTS.items()
        )

        if score >= 8.0:
            tier: RecommendationRating = "highly_recommended"
        elif score >= 6.0:
            tier = "recommended"
        elif score >= 4.0:
            tier = "somewhat_recommended"
        else:
            tier = "not_recommended"

        updated_recs.append(rec.model_copy(update={
            "recommendation": tier,
            "recommended": tier != "not_recommended",
        }))
        logger.debug(
            "%s: eval score %.2f → %s (was %s)", rec.canyon, score, tier, rec.recommendation
        )

    logger.info(
        "Eval weights applied — tiers: %s",
        {r.canyon: r.recommendation for r in updated_recs},
    )
    return result.model_copy(update={"recommendations": updated_recs})


_CONSTRAINT_SYSTEM = """\
Extract Utah canyoneering trip constraints from the user's message.
Today's date is {today}. If no date is mentioned, assume the next upcoming weekend.
If duration is not mentioned, assume 6 hours.
If group size is not mentioned, assume 4.

For origin: extract only if the user explicitly mentions a city or starting location
(e.g. "from Denver", "leaving SLC", "near Moab"). If no origin is mentioned, set to null.

For experience, output a JSON array of allowed levels from ["beginner", "intermediate", "expert"].
Examples:
- "beginner" → ["beginner"]
- "intermediate" → ["intermediate"]
- "expert" → ["expert"]
- "intermediate or expert" / "intermediate to expert" / "intermediate+" → ["intermediate", "expert"]
- "beginner or intermediate" → ["beginner", "intermediate"]
- "all levels" / "any experience" → ["beginner", "intermediate", "expert"]
- Not mentioned → ["intermediate"]
- Query is about a specific named canyon (e.g. "tell me about Leprechaun Canyon") → ["beginner", "intermediate", "expert"]

For max_results: if the user requests a specific number of options or recommendations
(e.g. "give me 5 options", "I want 4 choices", "show me 2 canyons"), set max_results to
that number. If the query is about a single specific named canyon, set max_results to 1.
Otherwise default to 3.

Always reply with ONLY a valid JSON object — no prose, no explanation, even if the query
seems unusual. Use defaults for any field not mentioned:
{{
  "origin": "City, State or null",
  "start_date": "YYYY-MM-DD",
  "end_date": "YYYY-MM-DD",
  "max_duration_hours": 6.0,
  "experience": ["beginner"|"intermediate"|"expert", ...],
  "group_size": 4,
  "pothole_preference": false,
  "max_results": 3
}}
"""


@traceable(name="parse_constraints", run_type="chain")
def parse_constraints_from_prompt(prompt: str, verbose: bool = False) -> UserConstraints:
    """Use a fast Claude model to extract structured constraints from natural language."""
    client = _make_client()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    if verbose:
        print("Parsing trip constraints from prompt...")

    response = client.messages.create(
        model=PARSE_MODEL,
        max_tokens=256,
        system=_CONSTRAINT_SYSTEM.format(today=today),
        messages=[{"role": "user", "content": prompt}],
    )

    text = response.content[0].text.strip()
    # Strip markdown fences if present
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        logger.warning("Constraint extraction returned non-JSON %r — using defaults", text[:120])
        data = {}

    experience_raw = data.get("experience", ["intermediate"])
    experience: list[str] = (
        experience_raw if isinstance(experience_raw, list) else [experience_raw]
    )

    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    raw_origin = data.get("origin")
    origin = raw_origin if isinstance(raw_origin, str) and raw_origin.strip() else None
    return UserConstraints(
        origin=origin,
        date_range=(data.get("start_date", today_str), data.get("end_date", today_str)),
        max_duration_hours=float(data.get("max_duration_hours", 6.0)),
        experience=experience,
        group_size=int(data.get("group_size", 4)),
        pothole_preference=bool(data.get("pothole_preference", False)),
        max_results=int(data.get("max_results", 3)),
    )


@traceable(name="run_planner", run_type="chain")
def run_planner(
    constraints: UserConstraints,
    verbose: bool = False,
    prompt: str = "",
    on_progress=None,
    browser_coords: tuple[float, float] | None = None,
) -> PlannerResponse:
    """
    Main planning loop. The optional on_progress callback is called at each key stage
    so callers (e.g. the SSE endpoint) can stream live status updates to the client.
    Signature: on_progress(stage: str, data: dict) → None.
    All on_progress calls are guarded so the CLI path and existing tests work unchanged.

    Origin resolution priority:
      1. constraints.origin (extracted from prompt by Haiku) — geocoded to coords
      2. browser_coords (lat/lon sent by the frontend) — used directly, no geocode
      3. Neither available — drive times and distance filtering are skipped entirely
    """
    client = _make_client()

    # --- Resolve origin coordinates ---
    origin_lat: float | None = None
    origin_lon: float | None = None
    origin_label: str = "unknown"

    if constraints.origin:
        if verbose:
            print(f"Geocoding {constraints.origin!r}...")
        coords = geocode(constraints.origin)
        if not coords:
            raise ValueError(f"Could not geocode origin: {constraints.origin!r}")
        origin_lat, origin_lon = coords
        origin_label = constraints.origin
    elif browser_coords:
        origin_lat, origin_lon = browser_coords
        origin_label = f"{origin_lat:.3f},{origin_lon:.3f}"
        if verbose:
            print(f"Using browser location: {origin_label}")

    if on_progress:
        on_progress("geocoded", {"origin": origin_label if origin_lat is not None else None})

    # First pass: broad filter without drive times to get geocoding targets
    pre_candidates = filter_canyons(
        max_duration=constraints.max_duration_hours,
        experience=constraints.experience,
    )
    if not pre_candidates:
        raise ValueError("No canyons match your constraints — try relaxing duration or experience.")

    if on_progress:
        on_progress("candidates", {"count": len(pre_candidates)})

    drive_times: dict[str, float] = {}
    if origin_lat is not None and origin_lon is not None:
        if verbose:
            print(f"Calculating drive times for {len(pre_candidates)} candidates...")
        for canyon in pre_candidates:
            dt = get_drive_time_hours(origin_lat, origin_lon, canyon.trailhead_lat, canyon.trailhead_lon)
            if dt is not None:
                drive_times[canyon.name] = dt

    if on_progress:
        on_progress("drive_times", {})

    # Second pass: hybrid retrieval with drive times known — semantic ranking + hard filters
    filter_result = hybrid_filter_canyons(
        prompt=prompt,
        max_duration=constraints.max_duration_hours,
        experience=constraints.experience,
        drive_times=drive_times,
        max_drive_hours=MAX_DRIVE_HOURS,
        max_candidates=5,
        n_wildcards=2,
    )
    candidates = filter_result.candidates
    medium_matches = filter_result.medium_matches

    # Report whether semantic ranking was used (vector index present) or fell back to hard-filter
    if on_progress:
        on_progress("ranked", {"count": len(candidates), "semantic": filter_result.semantic_used})

    if not candidates:
        if origin_lat is not None:
            raise ValueError(
                f"No canyons within {MAX_DRIVE_HOURS}hr drive of {origin_label}. "
                "Try a different origin."
            )
        raise ValueError("No canyons match your constraints — try relaxing duration or experience.")

    if verbose:
        print("Fetching NWS flash flood alerts...")
    nws_data = get_nws_flash_flood_alerts()

    if on_progress:
        on_progress("nws", {})

    # --- Load spec + conditions + flash flood caches ---
    cached_specs = spec_cache.load()
    cached_conditions = spec_cache.load_conditions()
    cached_flash_flood = spec_cache.load_flash_flood()
    all_surfaced = candidates + medium_matches
    cached_spec_hit = sum(1 for c in all_surfaced if c.name in cached_specs)
    cached_cond_hit = sum(1 for c in all_surfaced if c.name in cached_conditions)
    cached_ff_hit = sum(1 for c in all_surfaced if c.name in cached_flash_flood)
    logger.info(
        "Candidates: %d primary, %d medium matches — cache hits: specs %d, conditions %d, ff %d",
        len(candidates), len(medium_matches), cached_spec_hit, cached_cond_hit, cached_ff_hit,
    )

    # --- Build initial message ---
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    user_message = build_user_message(
        constraints, candidates, drive_times, nws_data,
        today=today, cached_specs=cached_specs, cached_conditions=cached_conditions,
        cached_flash_flood=cached_flash_flood,
        max_results=constraints.max_results,
        medium_matches=medium_matches,
        user_prompt=prompt,
    )
    messages: list[dict] = [{"role": "user", "content": user_message}]

    if on_progress:
        on_progress("researching", {})

    execute_tool = _make_executor(
        cached_specs, cached_conditions, cached_flash_flood,
        drive_times, origin_lat, origin_lon,
    )

    # --- Agentic loop ---
    n_found = 0  # tracks how many canyons have been confirmed recommended so far
    for iteration in range(MAX_ITERATIONS):
        if verbose:
            print(f"Claude turn {iteration + 1}...")

        response = client.messages.create(
            model=MODEL,
            max_tokens=16384,
            system=[
                {
                    "type": "text",
                    "text": SYSTEM_PROMPT,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            tools=TOOL_DEFS,
            messages=messages,
        )

        if response.stop_reason == "end_turn":
            result = _parse_response(response)

            # Emit a "found" event for each recommended canyon so the frontend
            # can show a running count as the result is parsed.
            if on_progress:
                for rec in result.recommendations:
                    if rec.recommended:
                        n_found += 1
                        on_progress("found", {"canyon": rec.canyon, "count": n_found})

            # Persist newly discovered specs and conditions for future runs
            updated_specs = spec_cache.update_from_recommendations(cached_specs, result.recommendations)
            spec_cache.save(updated_specs)
            updated_conds = spec_cache.update_conditions_from_recommendations(cached_conditions, result.recommendations)
            spec_cache.save_conditions(updated_conds)
            updated_ff = spec_cache.update_flash_flood_from_recommendations(cached_flash_flood, result.recommendations)
            spec_cache.save_flash_flood(updated_ff)
            new_specs = len(updated_specs) - len(cached_specs)
            new_conds = len(updated_conds) - len(cached_conditions)
            new_ff = len(updated_ff) - len(cached_flash_flood)
            logger.info(
                "Cache saved after run — new specs: %d, conditions: %d, flash flood: %d",
                new_specs, new_conds, new_ff,
            )
            # Post-run quality scoring — a single Haiku call that scores each recommendation
            # on 4 dimensions and appends a caveat for low-confidence results. Never raises.
            result = evaluate_response(result, constraints, prompt=prompt, client=client)
            # Adjust recommendation tiers using weighted evaluator scores. Never raises —
            # canyons with eval=None or hard-cutoff "not_recommended" are left unchanged.
            result = _apply_eval_weights(result)
            return result

        if response.stop_reason == "tool_use":
            messages.append({"role": "assistant", "content": response.content})

            tool_results = []
            for block in response.content:
                if block.type == "tool_use":
                    if verbose:
                        arg_preview = json.dumps(block.input)[:80]
                        print(f"  → {block.name}({arg_preview})")
                    # Emit per-tool progress events so the frontend can show what
                    # the agent is currently fetching or searching.
                    if on_progress:
                        if block.name == "web_search":
                            on_progress("searching", {"query": block.input.get("query", "")[:60]})
                        elif block.name == "web_fetch":
                            on_progress("fetching", {"url": block.input.get("url", "")[:80]})
                        elif block.name == "search_catalog":
                            on_progress("searching_catalog", {"query": block.input.get("query", "")[:60]})
                    result = execute_tool(block.name, block.input)
                    tool_results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": result,
                        }
                    )
            messages.append({"role": "user", "content": tool_results})
            continue

        # max_tokens or other unexpected stop
        raise RuntimeError(f"Unexpected stop_reason: {response.stop_reason!r}")

    raise RuntimeError(f"Exceeded {MAX_ITERATIONS} iterations without a result.")
