# Canyon Planner

AI-powered Utah canyoneering trip advisor. Describe your trip in plain English and get
safety-first, data-driven canyon recommendations with real-time conditions, flash flood
risk, and drive times.

## Quick start

```bash
git clone <repo>
cd CanyonPlanner
bash scripts/init.sh    # installs Python + frontend deps, creates .env
```

Add your Anthropic API key to `.env`, then:

```bash
# Terminal 1 — API (http://localhost:8000)
canyon-planner-api

# Terminal 2 — UI (http://localhost:5173)
cd frontend && npm run dev
```

Or use the CLI directly:

```bash
canyon-planner "Weekend trip from Denver, intermediate, 6 hours"
canyon-planner -v -n 5 "Expert canyoneers from Las Vegas, big day out"
```

## How it works

1. Your natural-language prompt is parsed into structured constraints (origin, dates,
   experience level, duration) by a fast Claude call.
2. Candidate canyons are filtered by experience level and duration, then randomly
   shuffled so results vary across runs.
3. An agentic Claude loop researches each canyon — route specs from canyoneeringusa.com,
   trip reports from roadtripwithryan.com, and NWS flash flood outlook — stopping once
   it has found enough recommended canyons (`--max-results`, default 3).
4. Results are cached (specs: 180 days, conditions: 48 hours, flash flood: 12 hours)
   so repeated queries are faster.

## Requirements

- Python 3.11+
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- Node.js 18+ (for the web UI)
- An [Anthropic API key](https://console.anthropic.com/)

## CLI options

```
canyon-planner [OPTIONS] [PROMPT]

Options:
  -v, --verbose     Show agent progress and tool calls
  -n, --max-results Stop after N recommended canyons (default: 3)
```

## Project layout

```
canyon_planner/     Python package (API, CLI, agent loop, models, cache)
  DECISIONS.md      Design decision log — read this before making changes
frontend/           React + TypeScript + Tailwind web UI
scripts/
  init.sh           First-time setup script
CLAUDE.md           Architecture notes and code style guide for AI assistants
```

## Design highlights

A few non-obvious choices worth understanding before diving in:

**Two-phase LLM usage.** A fast Haiku call (256 tokens, structured JSON output) parses
the natural-language prompt into a typed `UserConstraints` object before the main agent
loop starts. Separation keeps the expensive research loop focused on research, keeps
constraint extraction independently testable, and avoids burning the main context window
on NLP parsing.

**Hand-rolled agentic loop, not a framework.** The agent is a plain `while` loop over
`client.messages.create` calls. No LangGraph, no LangChain — the raw SDK loop is ~60
lines, fully observable via `wrap_anthropic`, and easier to reason about than a graph
abstraction. LangSmith tracing is wired via `@traceable` + `wrap_anthropic` and is a
no-op when `LANGSMITH_TRACING` is unset.

**Short-circuit is prompt-driven, not Python-driven.** Python can't know when a canyon
is "fully researched" mid-loop — tool call content is opaque and Claude's reasoning is
invisible between turns. The instruction "stop once you have N recommended canyons" goes
into the user message; Claude makes the call with full context. The Python loop only
exits on `end_turn`.

**Hybrid retrieval: BM25 + dense embeddings fused with Reciprocal Rank Fusion.** Candidates
are ranked by cosine similarity to the raw user prompt (384-dim sentence-transformers, stored
in chromadb), then fused with BM25 keyword scores using RRF (`score = Σ 1/(60 + rank)`).
Dense handles semantic intent ("technical slot canyon"); BM25 handles exact names and region
terms. Falls back gracefully to hard-filter-only mode when the vector index is absent.

**Prompt caching via static system prompt + dynamic user message.** The system prompt is
marked `cache_control: ephemeral` — Anthropic caches it across turns. Any per-request
variable (especially `max_results`) lives only in the user message, which is never cached.
This keeps the expensive system prompt cached even across runs with different result counts.

**Hard safety cutoffs in Python; soft guidelines in the prompt.** Flash flood `"high"` and
stale conditions (`age_days > 60` or `null`) force `not_recommended` in `_parse_response`
regardless of what the agent said. Softer judgment calls (R/X-rated canyons, experience
mismatch) are handled by the agent prompt. The split is deliberate: deterministic Python
for binary safety rules, LLM reasoning for nuanced quality calls.

**LLM evaluator as a post-processing tier adjuster.** A second Haiku call after the main
loop scores each recommendation on four dimensions (recency, conditions grounding, constraint
adherence, coherence) and `_apply_eval_weights` maps the weighted average to a
`highly_recommended / recommended / somewhat_recommended / not_recommended` tier.
The evaluator never raises — a failure leaves the agent's original tier unchanged.
`low_confidence` is computed by Python (`any(score ≤ 4)`), not requested from the LLM,
so the threshold is deterministic and in one place.

**Write-through cache after every successful run.** Any canyon the agent researched — even
one it rated `not_recommended` — gets its specs and conditions cached. Future runs skip
those fetch phases entirely for those canyons. Flash flood data is cached separately with
a 12-hour TTL; conditions have a 48-hour TTL; route specs are stable and last 180 days.

**No hardcoded canyon fallback.** The canyon catalog is built by a scraper
(`canyon-planner-scrape`) and loaded at startup. If the file is missing, `catalog.py`
raises `CatalogMissingError` and tells the user to run the scraper. Removing the earlier
hardcoded fallback list made the failure mode explicit — silent degradation to a stale
built-in list was masking real problems.

---

## Development

```bash
uv run pytest tests/ -v     # run backend tests
cd frontend && npm run build # type-check + production build
```

See `CLAUDE.md` for architecture details and `canyon_planner/DECISIONS.md` for
design rationale.
