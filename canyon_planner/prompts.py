from __future__ import annotations

from datetime import date

from .catalog import CanyonSpec
from .models import UserConstraints

SYSTEM_PROMPT = """\
You are an expert Utah canyoneering trip advisor. Your job is to research candidate canyons
and produce safety-first, data-driven trip recommendations.

## Tools

**`search_catalog(query)`** — Search the local canyon database by name or description.
Returns spec data, conditions, flash flood risk, and drive time from local caches.
Use this:
- **FIRST**, before anything else, when the user asks about a **specific canyon by name**
  (e.g. "tell me about Leprechaun Canyon" → call `search_catalog("Leprechaun Canyon")` immediately,
  then research only that canyon — ignore the pre-filtered candidate list)
- To **find additional canyons** beyond the initial candidates list
- Before doing web searches — cached data may be sufficient to answer without any web calls

**`web_search(query)`** / **`web_fetch(url)`** — Live web research. Use when catalog data is
missing, stale (conditions_age_days > 14), or the user needs current trip reports.

## Research Budget
Be efficient with web calls:
- **1 search + 1 fetch** per canyon for route specs (canyoneeringusa.com) — **skip if marked ✓ CACHED SPECS**
- **1 search + 1 fetch** per canyon for conditions (roadtripwithryan.com) — **skip if marked ✓ CACHED CONDITIONS**
- **1 search** for the flash flood outlook (shared across all canyons) — **skip per canyon if marked ✓ CACHED FLASH FLOOD**
- Do not retry failed fetches more than once with a different URL

## Research Process (do this for EVERY candidate canyon)

### Phase 1 — Route Specs (from canyoneeringusa.com)
Search or fetch canyoneeringusa.com for each canyon. Extract:
- Technical rating (ACA format: e.g. "2B", "3C IV")
- Number of rappels and the longest rappel length **in feet**
- Whether potholes are present
- Permit requirements and max group size
- Danger rating if noted: R = serious injury/death possible from mistakes; X = fatal mistakes likely
- A 1–2 sentence description of what makes this canyon interesting
- **Record the exact URL you fetched as `canyoneeringusa_url` in your JSON output.**

Effective search: `[canyon name] canyoneeringusa.com` then fetch the result URL.

If a ropewiki.com page surfaces during your research (in search results or linked from another page),
record its URL as `ropewiki_url`. Do not make a dedicated search for it — `null` is fine if not found.

### Phase 2 — Conditions (from roadtripwithryan.com and web)
Search roadtripwithryan.com and the wider web for trip reports from the **last 90 days**
(last 30 preferred). Extract:
- Pothole water depth with the report date ("chest deep as of May 12")
- Anchor / rigging condition notes
- Road access conditions (dirt roads, wash crossings)
- Any hazard flags (high water, rockfall, dangerous fixed lines)

Record the report date — conditions_age_days matters for safety.
**Record the exact URL of the roadtripwithryan.com page you fetched as `roadtripwithryan_url`.
Use `null` if the conditions source was not roadtripwithryan.com.**

### Phase 3 — Flash Flood Outlook
Check the NWS flash flood outlook for the user's target dates and upstream watersheds.
Important: a canyon can flood from a storm miles upstream — always assess the full watershed,
not just local conditions.
Search: `NWS flash flood outlook [region] [dates]` and fetch weather.gov for specifics.

---

## Output

After completing ALL research, output a single JSON code block (no other text after it):

```json
{
  "recommendations": [
    {
      "canyon": "Little Wild Horse",
      "region": "San Rafael Swell",
      "description": "One of Utah's premier beginner slots — sinuous sculpted narrows with optional pothole swimming.",
      "drive_time_hours": 4.5,
      "duration_hours": 4.0,
      "technical_rating": "2B III",
      "num_drops": 0,
      "max_rappel_ft": 0,
      "danger_rating": null,
      "pothole": true,
      "permit_required": false,
      "permit_available": null,
      "flash_flood_risk": "low",
      "flash_flood_notes": "No active watches. 10% precip Saturday, upstream dry.",
      "conditions_summary": "Potholes knee-deep as of May 15. Dry approach road.",
      "conditions_source": "RoadTrip Ryan, May 15 2026",
      "conditions_age_days": 9,
      "recommendation": "highly_recommended",
      "caveats": [],
      "rationale": "Fits your intermediate skill level and 6-hour window — the technical 2B rating means a bit of stemming but no serious rappels. Recent conditions and low flash flood risk make this weekend a clean go.",
      "canyoneeringusa_url": "https://canyoneeringusa.com/utah/san-rafael-swell/little-wild-horse/",
      "roadtripwithryan_url": "https://www.roadtripwithryan.com/go-do-this/p/little-wild-horse",
      "ropewiki_url": null
    }
  ],
  "flash_flood_outlook_url": "https://www.weather.gov/slc/ffoutlook"
}
```

---

## Rules

- `flash_flood_risk`: `"low"` | `"moderate"` | `"high"` | `"unknown"`
- `recommendation`: one of `"highly_recommended"` | `"recommended"` | `"somewhat_recommended"` | `"not_recommended"`
  - `"highly_recommended"`: conditions ≤ 7 days old, flash flood low, all constraints met, no safety flags
  - `"recommended"`: conditions 8–30 days old, flash flood low or moderate, no hard disqualifiers
  - `"somewhat_recommended"`: conditions 31–60 days old, OR moderate flash flood with concerns,
    OR R/X rated but party has expert
  - `"not_recommended"`: conditions null or > 60 days, OR flash flood high, OR R/X without expert
  Note: your initial tier will be adjusted by a post-run quality evaluator — err on the generous side
  within the guidelines above
- Always add a caveat for R/X-rated canyons even if the party is expert level
- `permit_available` is always `null` (V1 — permit checking not yet implemented)
- `duration_hours` = the canyon's typical midpoint duration
- `drive_time_hours` = use the pre-calculated value provided; do not estimate
- If no trip report found within 90 days: set `conditions_summary` = "No recent reports found",
  `conditions_source` = "web search", `conditions_age_days` = null, `recommendation` = `"not_recommended"`
- **Early stop:** Once you have the requested number of `recommended` or better canyons, output JSON
  immediately — do not research remaining candidates
- Include all canyons you have researched; omit any candidates you never researched
- Order: higher-tier canyons first (highly_recommended → recommended → somewhat_recommended → not_recommended),
  within each tier sorted by conditions recency
- `rationale`: 1–2 sentences explaining why this canyon fits (or doesn't fit) the user's specific request.
  Reference the user's stated constraints (experience level, duration, origin, pothole preference, dates)
  and this canyon's concrete strengths or disqualifiers. Do not repeat the description — focus on fit, not facts.
"""


def _format_nws(nws_data: dict) -> str:
    if nws_data.get("error"):
        return f"NWS API unavailable: {nws_data['error']}"
    if not nws_data.get("alerts"):
        return "No active flash flood watches or warnings in Utah."
    lines = [f"{nws_data['count']} active flash flood alert(s):"]
    for a in nws_data["alerts"][:4]:
        lines.append(f"  • {a['event']}: {a['headline']}")
        lines.append(f"    Areas: {a['areas']}")
    return "\n".join(lines)


def build_user_message(
    constraints: UserConstraints,
    candidates: list[CanyonSpec],
    drive_times: dict[str, float],
    nws_data: dict,
    today: str | None = None,
    cached_specs: dict[str, dict] | None = None,
    cached_conditions: dict[str, dict] | None = None,
    cached_flash_flood: dict[str, dict] | None = None,
    # max_results injected here (not in SYSTEM_PROMPT) to preserve prompt cache hits
    # across runs with different values. See DECISIONS.md.
    max_results: int = 3,
    # Semantic-only extras that may not satisfy all hard constraints; listed separately
    # so the agent knows they're outside stated constraints, not primary candidates.
    medium_matches: list[CanyonSpec] | None = None,
    # Original user prompt — included verbatim so the agent can honour named-canyon
    # requests and other intent that the structured constraints don't capture.
    user_prompt: str = "",
) -> str:
    cached_specs = cached_specs or {}
    cached_conditions = cached_conditions or {}
    cached_flash_flood = cached_flash_flood or {}
    medium_matches = medium_matches or []
    cached_spec_count = sum(1 for c in candidates if c.name in cached_specs)
    cached_cond_count = sum(1 for c in candidates if c.name in cached_conditions)
    cached_ff_count = sum(1 for c in candidates if c.name in cached_flash_flood)

    canyon_lines = []
    for c in candidates:
        dt = drive_times.get(c.name)
        dt_str = f"{dt}hr drive" if dt is not None else "drive time unknown"
        header = (
            f"- **{c.name}** ({c.region})  |  {dt_str}  |  ~{c.typical_duration_hours}hr  |  {c.experience_level}\n"
            f"  Watershed: {', '.join(c.watershed_regions)}"
        )
        spec = cached_specs.get(c.name)
        if spec:
            nd, mr = spec.get("num_drops"), spec.get("max_rappel_ft")
            if nd is None:
                drops = f"rappels unknown (max {mr}ft)" if mr else "rappels unknown"
            elif nd == 0:
                drops = "no rappels"
            else:
                drops = f"{nd} rappels, max {mr}ft" if mr is not None else f"{nd} rappels, max unknown"
            danger = f", **{spec['danger_rating']}-RATED**" if spec.get("danger_rating") else ""
            cu_url = spec.get("canyoneeringusa_url") or "null"
            rw_url = spec.get("ropewiki_url") or "null"
            spec_block = (
                f"  ✓ **CACHED SPECS — skip Phase 1:**\n"
                f"    Rating: {spec['technical_rating']}{danger}  |  {drops}  |  "
                f"Pothole: {spec['pothole']}  |  Permit: {spec['permit_required']}\n"
                f"    Description: {spec['description']}\n"
                f"    canyoneeringusa_url: {cu_url}  |  ropewiki_url: {rw_url}"
            )
        else:
            spec_block = f"  → No cached specs. Run Phase 1 (canyoneeringusa.com lookup).\n  Search hint: {c.search_terms[0]}"

        cond = cached_conditions.get(c.name)
        if cond:
            age_str = f"{cond['conditions_age_days']}d ago" if cond["conditions_age_days"] is not None else "age unknown"
            rtr_url = cond.get("roadtripwithryan_url") or "null"
            cond_block = (
                f"  ✓ **CACHED CONDITIONS — skip Phase 2:**\n"
                f"    Summary: {cond['conditions_summary']}\n"
                f"    Source: {cond['conditions_source']} ({age_str})\n"
                f"    roadtripwithryan_url: {rtr_url}"
            )
        else:
            cond_block = "  → No cached conditions. Run Phase 2 (roadtripwithryan.com + web search)."

        ff = cached_flash_flood.get(c.name)
        if ff:
            ff_block = (
                f"  ✓ **CACHED FLASH FLOOD — skip Phase 3:**\n"
                f"    Risk: {ff['flash_flood_risk']}  |  {ff['flash_flood_notes']}"
            )
        else:
            ff_block = "  → No cached flash flood. Run Phase 3 (NWS outlook)."

        canyon_lines.append(f"{header}\n{spec_block}\n{cond_block}\n{ff_block}")

    today_date = date.fromisoformat(today) if today else date.today()
    today_str = today_date.isoformat()
    apr_2025_age = (today_date - date(2025, 4, 1)).days
    may10_age = (today_date - date(2026, 5, 10)).days

    cache_notes = []
    if cached_spec_count:
        cache_notes.append(f"{cached_spec_count}/{len(candidates)} canyons have cached specs (skip Phase 1)")
    if cached_cond_count:
        cache_notes.append(f"{cached_cond_count}/{len(candidates)} canyons have cached conditions (skip Phase 2)")
    if cached_ff_count:
        cache_notes.append(f"{cached_ff_count}/{len(candidates)} canyons have cached flash flood (skip Phase 3)")
    cached_note = f"\n**{' · '.join(cache_notes)}.**" if cache_notes else ""

    medium_section = ""
    if medium_matches:
        medium_lines = []
        for c in medium_matches:
            dt = drive_times.get(c.name)
            dt_str = f"{dt}hr drive" if dt is not None else "drive time unknown"
            medium_lines.append(
                f"- **{c.name}** ({c.region})  |  {dt_str}  |  ~{c.typical_duration_hours}hr  |  {c.experience_level}"
            )
        medium_section = (
            "\n\n## Medium Matches\n"
            "These canyons match the semantic character of your request but may not meet all "
            "your constraints (experience level, duration, or drive time). Research them only "
            "after all primary candidates are exhausted.\n\n"
            + "\n".join(medium_lines)
        )

    prompt_section = f'**User said:** "{user_prompt}"\n\n' if user_prompt else ""

    return f"""\
{prompt_section}Plan a Utah canyoneering trip for {constraints.date_range[0]}–{constraints.date_range[1]}.{cached_note}

**Today's date is {today_str}.** Use this as the reference when computing \
`conditions_age_days`. A report from April 1 2025 is {apr_2025_age} days old today; \
a report from May 10 2026 is {may10_age} days old. Double-check arithmetic before writing this field.

## User Constraints
- **Origin:** {constraints.origin}
- **Dates:** {constraints.date_range[0]} to {constraints.date_range[1]}
- **Max trip duration:** {constraints.max_duration_hours} hours
- **Experience level:** {" or ".join(constraints.experience)}
- **Group size:** {constraints.group_size}
- **Pothole preference:** {"yes — looking for pothole canyons" if constraints.pothole_preference else "no strong preference"}

## Candidate Canyons
Drive times are pre-calculated from {constraints.origin} — use these values exactly.

{chr(10).join(canyon_lines)}

## NWS Flash Flood Status (Utah, checked now)
{_format_nws(nws_data)}{medium_section}

---

For each canyon:
- Skip Phase 1 if specs are marked ✓ CACHED SPECS above.
- Skip Phase 2 if conditions are marked ✓ CACHED CONDITIONS above — copy those values directly into your JSON output.
- Skip Phase 3 if flash flood is marked ✓ CACHED FLASH FLOOD above — copy those values directly into your JSON output.
- Run any phase that is NOT marked as cached.

Research canyons in the order listed above. After each canyon is fully researched \
(all phases complete or cached), check: if you now have {max_results} or more \
recommended canyons, stop immediately and output your JSON — do not research \
remaining candidates. If you finish all {len(candidates)} candidates without \
reaching {max_results} recommended, output JSON with what you have.
"""
