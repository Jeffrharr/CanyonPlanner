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

## Development

```bash
uv run pytest tests/ -v     # run backend tests
cd frontend && npm run build # type-check + production build
```

See `CLAUDE.md` for architecture details and `canyon_planner/DECISIONS.md` for
design rationale.
