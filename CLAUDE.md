# CanyonPlanner

Utah canyoneering trip advisor. Given a plain-English prompt, it picks candidate canyons, researches real-time conditions and flash flood risk via an agentic Claude loop, and returns ranked recommendations.

## Running

```bash
# Install
uv sync

# Basic usage
canyon-planner "Weekend trip from Denver, intermediate, 6 hours"

# Flags
canyon-planner -v "..."          # verbose: shows parsed constraints + tool calls
canyon-planner -n 5 "..."        # stop after 5 recommended canyons (default: 3)
```

Requires `ANTHROPIC_API_KEY` in `.env`. Copy `.env.example` to `.env` and fill in your values.

## LangSmith Tracing (optional)

Add these to `.env` to enable full observability into every agent run:

```
LANGSMITH_API_KEY=...
LANGSMITH_TRACING=true
LANGSMITH_PROJECT=canyon-planner
```

When enabled, every `client.messages.create` call — including each iteration of the agentic loop — is traced with token counts, latency, tool inputs/outputs, and the full message chain. `parse_constraints` and `run_planner` appear as named parent spans. Get a free key at https://smith.langchain.com.

## Frontend

React + TypeScript + Tailwind, scaffolded with Vite. Lives in `frontend/`.

```bash
# Install dependencies (first time)
cd frontend && npm install

# Start dev server (proxies /api/* to localhost:8000)
npm run dev       # → http://localhost:5173

# Production build
npm run build
```

Run the API and the dev server at the same time for full end-to-end dev.

The frontend requests browser geolocation on mount (silently ignored if denied) and sends
`origin_lat`/`origin_lon` in every plan request. The API uses these as a fallback when no
origin is mentioned in the prompt. Drive times are skipped entirely when no location is known.

**⚠ Type sync:** `frontend/src/types.ts` is a manual TypeScript mirror of the Python
Pydantic models. Any change to `models.py` (`CanyonRecommendation`, `PlannerResponse`)
must be mirrored in `types.ts` in the same commit. See `canyon_planner/DECISIONS.md`.

## Canyon Catalog Scraper

`canyon-planner-scrape` crawls canyoneeringusa.com and writes a local canyon catalog:

```bash
canyon-planner-scrape          # scrape and save (~3 min; geocoding is the bottleneck)
canyon-planner-scrape -v       # verbose per-canyon output
canyon-planner-scrape --dry-run  # parse and log without writing
```

Outputs:
- `~/.cache/canyon-planner/canyon_catalog.json` — loaded by `catalog.py` at startup. **This is the sole source of canyons** — there is no hardcoded fallback. The planner cannot run until the scraper has been executed at least once.
- `~/.cache/canyon-planner/canyon_specs.json` — spec cache pre-warmed from scraped data

Run once after setup, then periodically (cron/celery) to pick up new canyons. Safe to re-run — idempotent.

## Road Trip Ryan Scraper

`canyon-planner-scrape-rtr` enriches the catalog with data from roadtripryan.com:

```bash
canyon-planner-scrape-rtr          # enrich catalog + add new canyons
canyon-planner-scrape-rtr -v       # verbose per-canyon output
canyon-planner-scrape-rtr --dry-run  # parse and log without writing
canyon-planner-scrape-rtr --region moab --region capitol-reef  # add extra regions
```

Default regions: zion, escalante, cedar-mesa, north-wash, robbers-roost, san-rafael-swell.

For existing canyons (matched by fuzzy name): enriches the spec cache with `rtr_url`,
description (if missing), flash flood text, and water condition notes. **Never overwrites
CanyoneeringUSA catalog fields** — coordinates, ACA rating, and experience_level from
CanyoneeringUSA always take precedence.

For new canyons (not in the CanyoneeringUSA catalog): adds full entries with RTR-sourced
data including experience-level inference from ACA rating, page tags, and prose keywords.
Especially useful for San Rafael Swell, which is PDF-only on CanyoneeringUSA.

Run after `canyon-planner-scrape`. Safe to re-run — idempotent.

## Canyon Vector Index

`canyon-planner-embed` builds a local chromadb vector index for semantic candidate retrieval:

```bash
canyon-planner-embed          # build index from scraped catalog
canyon-planner-embed -v       # verbose output
```

Outputs: `~/.cache/canyon-planner/canyon_vectors/` — chromadb collection used by `hybrid_filter_canyons()` in `catalog.py`.

**Run order:** `canyon-planner-scrape` → `canyon-planner-scrape-rtr` → `canyon-planner-embed` → `canyon-planner`

The planner falls back to hard-filter-only mode (`filter_canyons`) if the vector index is absent. Embedding backend is auto-selected: CUDA sentence-transformers when available, fastembed (ONNX) otherwise.

## Tests

```bash
uv run pytest tests/ -v
```

Tests cover: candidate filtering (`test_catalog.py`), Literal type enforcement
(`test_models.py`), all three caches with TTL expiry (`test_cache.py`), response
parsing + prompt construction (`test_orchestrator.py`), vector index build/query
(`test_embeddings.py`), hybrid retrieval tier logic (`test_hybrid_catalog.py`),
and LLM evaluator scoring + failure modes (`test_evaluator.py`). No real API
calls or model downloads are made — all Claude interactions are stubbed.

`test_catalog.py` loads the real scraped catalog from disk, so it requires
`canyon-planner-scrape` to have been run at least once.

## Architecture

```
cli.py              CLI entry point (click). Parses flags, calls orchestrator.
orchestrator.py     Two-phase driver:
                      1. parse_constraints_from_prompt — fast Haiku call to extract
                         structured UserConstraints from natural language
                      2. run_planner — agentic loop: geocode, filter, drive times,
                         NWS alerts, then Claude researches candidates until it has
                         max_results recommended canyons and emits JSON
models.py           Pydantic models: UserConstraints, CanyonRecommendation, PlannerResponse,
                    EvalResult (low_confidence auto-computed from 4 dimension scores)
catalog.py          Canyon catalog loader (reads scraped JSON) + filter_canyons() pre-filter.
                    Raises CatalogMissingError if the scraper has not been run.
embeddings.py       Vector index build/query — canyon-planner-embed command, used by
                    hybrid_filter_canyons() for semantic candidate ranking.
                    Auto-selects GPU (sentence-transformers) or CPU (fastembed/ONNX) backend.
evaluator.py        Post-run LLM quality scoring (single Haiku call). Scores constraint
                    adherence, conditions grounding, recency, and coherence (0–10 each).
                    Low-confidence results (any score ≤ 4) get a warning caveat. Never raises.
prompts.py          SYSTEM_PROMPT (static, cached) + build_user_message() (dynamic)
tools.py            web_search, web_fetch, geocode, get_drive_time_hours, get_nws_flash_flood_alerts
cache.py            File-based JSON caches for specs, conditions, and flash flood assessments
scraper.py          canyon-planner-scrape — builds the canyon catalog from canyoneeringusa.com
rtr_scraper.py      canyon-planner-scrape-rtr — enriches catalog from roadtripryan.com;
                    adds San Rafael Swell + other canyons absent from CanyoneeringUSA
formatter.py        Rich terminal output
```

## Key Design Decisions

See `canyon_planner/DECISIONS.md`.

## Code Style

- **Concise but descriptive:** prefer clear naming over brevity; avoid unnecessary abstractions.
- **Prefer `Literal` types over plain `str`** for any field with a fixed set of valid values.
  Type aliases (`ExperienceLevel`, `DangerRating`, `FlashFloodRisk`) live in `models.py` and are
  imported where needed. Reserve bare `str` for genuinely free-form fields.
- **Verbose comments on all functions and classes:** every function and class gets a comment
  explaining *what it does*, *why it exists*, and any non-obvious behavior or constraints.
  One-liners are fine for trivial helpers, but anything with logic warrants a multi-line comment.
- **Update `CLAUDE.md` and `canyon_planner/DECISIONS.md` with every implementation.** If a change
  adds or alters a design decision, document it in `DECISIONS.md`. If it changes how the project is
  run, structured, or understood, update `CLAUDE.md`.

## Models Used

- `claude-haiku-4-5-20251001` — constraint extraction (fast, cheap, structured output)
- `claude-haiku-4-5-20251001` — main agentic loop (balance of capability and cost)

Both are set as constants in `orchestrator.py` (`PARSE_MODEL`, `MODEL`).

## Caching

Three separate JSON caches in the project root:
- `canyon_specs_cache.json` — route specs from canyoneeringusa.com (stable, long-lived)
- `canyon_conditions_cache.json` — trip reports (TTL managed by the agent via `conditions_age_days`)
- `canyon_flash_flood_cache.json` — flash flood assessments (short-lived; agent re-checks if stale)

Cached data is injected into the user message so Claude skips the corresponding research phase.

## Agentic Loop

The loop runs up to `MAX_ITERATIONS = 30` turns. Each turn either:
- Executes tool calls (`web_search`, `web_fetch`) and continues, or
- Reaches `end_turn` and returns a JSON code block with all researched canyons

The loop short-circuits as soon as Claude has `constraints.max_results` recommended canyons.
Candidates are shuffled randomly before being sent to the agent, so repeated queries surface different canyons.

## Experience Levels

`UserConstraints.experience` is a `list[ExperienceLevel]` (Literal["beginner", "intermediate", "expert"]).
`filter_canyons` includes only canyons whose `experience_level` is in that list — this is an explicit
allowlist, not a "at most X" ceiling. Single-level "intermediate" means only intermediate canyons;
"intermediate or expert" means both.
