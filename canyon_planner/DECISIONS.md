# Design Decisions

Rationale for non-obvious choices in CanyonPlanner.

---

## TypeScript types in `frontend/src/types.ts` are a manual mirror of Python models

**Decision:** The frontend's TypeScript interfaces (`CanyonRecommendation`, `PlannerResponse`, etc.) are hand-written copies of the Pydantic models in `models.py`. There is no automatic sync between the two.

**Why:** For a project this size, manual mirroring is fast to set up and easy to understand. The alternative — auto-generating TypeScript from the FastAPI OpenAPI schema using `openapi-typescript` — requires a running server at code-gen time and adds tooling complexity.

**Tradeoff:** Silent drift. If you add a field to `CanyonRecommendation` in Python and forget to add it to `types.ts`, the frontend compiles fine but the new field is invisible to TypeScript. At runtime the data is there (JSON doesn't enforce types), but you won't get autocomplete or type errors pointing you to the bug.

**Rule:** Any change to `models.py` that touches `CanyonRecommendation` or `PlannerResponse` must include a matching update to `frontend/src/types.ts` in the same commit.

**Future path:** When the API stabilizes, replace manual types with `npx openapi-typescript http://localhost:8000/openapi.json -o frontend/src/api.d.ts` and import from there instead.

---

## Prefer `Literal` types over plain `str` for constrained fields

**Decision:** Any field with a fixed set of valid string values uses a `Literal` type alias (e.g. `ExperienceLevel`, `DangerRating`, `FlashFloodRisk`) defined in `models.py` and imported where needed. Plain `str` is reserved for genuinely free-form fields (names, descriptions, URLs, ACA technical ratings).

**Why:** `Literal` types are checked by mypy/pyright, self-document the full value set without a separate comment, and let IDEs autocomplete valid values. The old pattern of `str  # "R" | "X"` comments is fragile — the comment can go stale and isn't checked by any tool.

**Tradeoff:** Pydantic validates `Literal` fields at runtime, so LLM-generated JSON that produces an unexpected value will raise a `ValidationError` rather than silently passing through. This is the desired behavior — fail loudly rather than propagate a bad value into downstream logic.

---

## Candidate ordering is randomized, not sorted

**Decision:** `filter_canyons()` shuffles eligible candidates with `random.shuffle()` before truncating to `max_candidates`. There is no sort by drive time or experience match.

**Why:** With the short-circuit feature stopping at the first N recommended canyons, a deterministic sort always surfaces the same canyons. Randomization ensures variety across repeated queries with identical constraints.

**Tradeoff:** A closer canyon is not guaranteed to appear before a distant one. A weighted heuristic (drive time, experience match, region diversity) would give better average results — deferred until there's a reason to tune it.

---

## Experience as an explicit allowlist (`list[ExperienceLevel]`), not a ceiling

**Decision:** `UserConstraints.experience` is `list[Literal["beginner","intermediate","expert"]]` — an explicit set of allowed levels. `filter_canyons` checks `canyon.experience_level in allowed`.

**Why not a single ceiling string ("at most X")?**  
The original design used a ceiling: "intermediate" meant beginner+intermediate canyons were included. But users saying "intermediate" don't want to be shown beginner canyons (too easy); users saying "intermediate or expert" want a range with a floor. A ceiling can't express a floor. An allowlist expresses both: `["intermediate"]` = only intermediate, `["intermediate","expert"]` = both.

**Tradeoff:** Single-level queries now return fewer candidates. Mitigated by `filter_canyons` capping at 5 and the sort key preferring canyons closest to the top of the allowed range.

---

## `max_results` lives in `UserConstraints`, not as a loop counter in `run_planner`

**Decision:** `max_results: int = 3` is a field on the model, not a local variable in the orchestrator.

**Why?** The value needs to flow through three layers: CLI flag → model → `build_user_message` → Claude. Putting it on the model keeps the data flow explicit and lets `parse_constraints_from_prompt` extract it from natural language too ("give me 5 options").

**CLI wins over NLP:** `model_copy(update={"max_results": n})` after NLP extraction ensures the explicit flag always overrides a natural-language mention.

---

## Short-circuit is prompt-driven, not Python-driven

**Decision:** The early-stop logic is an instruction to Claude in the user message ("stop after N recommended"), not a Python check that interrupts the loop.

**Why?** The Python side cannot know when a canyon is "fully recommended" mid-loop — tool call URLs are opaque, and Claude's internal reasoning is invisible between turns. The only reliable hook is `end_turn`. Giving Claude the threshold in the prompt lets it make the call with full context (it knows which canyons passed all three phases). The Python loop is unchanged.

**Tradeoff:** Relies on model instruction-following. Claude could over-research, but given the explicit "stop immediately" wording and the research-budget framing, this is reliable in practice.

---

## `SYSTEM_PROMPT` is static; `max_results` lives in the user message

**Decision:** The system prompt contains a general "stop once you have the requested number" rule. The specific integer is injected only in the per-request user message via `build_user_message(max_results=...)`.

**Why?** The system prompt is marked `cache_control: ephemeral` — it's cached across turns within a session. If `max_results` were embedded in the system prompt, every run with a different value would bust the cache. Putting the number in the user message (which is never cached) preserves cache hits on the expensive system prompt.

---

## Two separate Claude calls: constraint extraction + agentic loop

**Decision:** `parse_constraints_from_prompt` uses a separate fast Haiku call (256 max tokens) before the main agentic loop starts.

**Why?** Structured extraction (JSON with known fields) is a much simpler task than multi-step research. Using a fast model here avoids spending the main loop's context budget on NLP parsing. It also keeps the constraint extraction testable in isolation.

---

## Canyon catalog is scraped — no hardcoded fallback

**Decision:** `canyon-planner-scrape` crawls canyoneeringusa.com Utah region pages and writes a JSON catalog to `~/.cache/canyon-planner/canyon_catalog.json`. `catalog.py` loads it at import time. There is no hardcoded fallback list — if the catalog file is missing or unreadable, `catalog.py` raises `CatalogMissingError` with a message telling the user to run `canyon-planner-scrape`.

**Why a separate job?** The site has ~58 HTML pages. Fetching all of them at planning time would be too slow. A periodic job builds the catalog locally; the planning loop reads it instantly.

**Why no built-in fallback?** Earlier versions kept a hardcoded `_BUILTIN_CANYONS` list in `canyons.py` (alongside scraped data) for Swell canyons that are PDF-only on the site. Maintaining two sources of truth led to drift: the hardcoded list went stale, duplicated names across sources, and silently substituted into runs after a failed scrape — masking the real problem. Removing it makes the failure mode explicit: missing catalog → loud error pointing to the scrape command.

**Concurrency model:** Page fetches run concurrently (`ThreadPoolExecutor`, 5 workers). Geocoding is serial after all pages are fetched to respect Nominatim's 1-request/second rate limit.

**Idempotent:** Re-running updates existing entries by name. PDF-only Swell canyons are simply absent from the catalog until a Swell-specific source is added.

**Scheduling:** Register as a cron job or Celery beat task: `canyon-planner-scrape` (no flags) for a silent run, or `canyon-planner-scrape -v` for verbose output.

**ACA rating → ExperienceLevel mapping:** ACA tech level 1–2 → `beginner`, 3 → `intermediate`, 4–5 → `expert`. The field is labelled `RATING` on some region pages and `RATINGS` on others — both are handled.

---

## Cache observability uses Python `logging`, not `verbose` prints

**Decision:** Cache load stats (valid/expired entry counts), cache hits per candidate, and new entries saved after a run are always emitted via `logger.info()` in `cache.py` and `orchestrator.py`. They are not gated behind `verbose`.

**Why:** The API never passes `verbose=True`, so any diagnostic gated on that flag is invisible in server output. The cache is the main performance lever — knowing whether it was used is essential for diagnosing slow requests. Python `logging` lets the caller control visibility (log level) without changing library code.

**How it's wired:**
- `cache.py` and `orchestrator.py` use `logging.getLogger(__name__)`.
- `api.py` attaches a `StreamHandler` directly to the `canyon_planner` logger at INFO level, with `propagate=False`. uvicorn sets the root logger to WARNING, so without this, INFO records would be swallowed.
- `cli.py` calls `logging.basicConfig(level=INFO if verbose else WARNING)` so cache logs appear under `-v` but are silent in normal CLI runs.

---

## Semantic canyon retrieval: dense embeddings + chromadb

**Decision:** Canyon candidates are ranked by cosine similarity to the user's raw prompt using
`sentence-transformers/all-MiniLM-L6-v2` (384-dim dense embeddings) stored in a local chromadb
collection at `~/.cache/canyon-planner/canyon_vectors/`. Hard filters (duration, experience,
drive time) still apply; semantic ranking determines ordering within and between tiers.

**Three-tier retrieval in `hybrid_filter_canyons`:**
1. **Tier 1** — canyons passing all hard filters, ranked by semantic similarity → fills main pool first
2. **Tier 2** — semantically close canyons failing ≥1 hard filter → fills main pool if Tier 1 < `max_candidates`
3. **Medium matches** — semantic-only extras listed separately in the agent prompt → 1-2 canyons beyond the main pool

The agent receives medium matches in a labeled section ("may not meet all constraints") so it can decide whether to research them rather than treating them as full candidates.

**Dual embedding backend (auto-selected at runtime):**
- CUDA available → `sentence-transformers` on GPU (fast)
- CPU only → `fastembed` via ONNX Runtime (lighter runtime, no CUDA dependency)
- Fallback → `sentence-transformers` on CPU

The `_get_encoder()` helper encapsulates this selection and is the sole patch point in tests.

**Hybrid BM25 + dense with Reciprocal Rank Fusion:**
Both signals are run at query time and fused with RRF (`score(d) = Σ 1/(60 + rank_i(d))`):
- **Dense** handles semantic intent — "technical slot canyon" surfaces canyons described as
  narrow rappelling routes even without shared keywords.
- **BM25** handles keyword precision — exact canyon names, region names, and experience-level
  terms that dense embeddings can under-weight.
- **RRF** promotes canyons that rank highly on both signals without requiring score
  normalisation. The k=60 constant is the standard from Cormack et al. (2009).
- When BM25 scores are all zero (no token overlap), the fused result falls back to the
  dense ranking transparently.

The BM25 corpus is saved as `canyon_vectors/bm25_corpus.json` by `build_index`, keyed by
canyon name → embedding document text. Built and rebuilt with the chromadb collection;
no separate build step needed.

**Idempotency:** `build_index()` deletes and recreates the chromadb collection on every call.
This keeps re-runs clean without requiring diff logic on the catalog.

**Run order:** `canyon-planner-scrape` → `canyon-planner-embed` → `canyon-planner`.

---

## LangSmith tracing via `wrap_anthropic` + `@traceable`

**Decision:** All Anthropic client creation goes through a `_make_client()` helper in `orchestrator.py` that wraps the client with `langsmith.wrappers.wrap_anthropic`. Both `parse_constraints_from_prompt` and `run_planner` are decorated with `@traceable`.

**Why `wrap_anthropic` over manual tracing?** It auto-traces every `client.messages.create` call, including each iteration of the agentic loop, with token counts, latency, tool inputs/outputs, and the full message chain — all without touching the call sites. `@traceable` creates named parent spans so each function appears as a named run in the LangSmith UI with its inputs and outputs captured.

**Why not LangGraph?** The existing hand-rolled loop is ~60 clean lines. LangGraph adds a graph abstraction and execution engine that would wrap identical behavior in framework overhead without meaningful benefit. The raw Anthropic SDK loop is already fully observable with `wrap_anthropic`.

**No-op when unset:** `wrap_anthropic` is a no-op when `LANGSMITH_TRACING` is not set in the environment. The helper needs no conditional logic — it always calls `wrap_anthropic`, which simply returns the unwrapped client when tracing is disabled.

**Env vars:** `LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY`, and `LANGSMITH_PROJECT=canyon-planner`. All three are documented in `.env.example`.

---

## Cache is write-through after every successful run

**Decision:** `spec_cache.save()`, `save_conditions()`, `save_flash_flood()` are called unconditionally after every `end_turn` result.

**Why?** Any canyon that was researched in this run — even one that came back `recommended=false` — has valid spec and conditions data worth caching. Future runs skip Phase 1/2/3 for those canyons entirely, saving tool calls regardless of recommendation status.

**Edge case:** Flash flood data is time-sensitive. The conditions cache stores `conditions_age_days`, so the agent can re-evaluate freshness on the next run. Stale conditions (`age_days > 14` or `null`) cause `recommended=false` to be set, so the agent will re-fetch on the next run when that canyon is a candidate again.

---

## LLM evaluator runs after cache write, not before

**Decision:** `evaluate_response` is called after all three caches are persisted, not before.

**Why?** The evaluator scores the same data the user will see. Running it before the cache write would mean scoring a response that could be altered by `_parse_response` sanitisation, then caching the un-evaluated version. Post-cache placement is simpler and ensures the cached data and the displayed data are identical.

**Failure mode:** The evaluator never raises — all exceptions are caught and the unscored response is returned. The planner output is never blocked by an evaluator failure.

---

## LLM evaluator is a single batched Haiku call, not one call per canyon

**Decision:** `evaluate_response` makes one `client.messages.create` call that evaluates all recommendations at once by serializing them into the user message.

**Why?** API latency dominates evaluation cost. One call with N recommendations costs roughly the same as one call for one recommendation (plus slightly more input tokens). Separate calls would add N × round-trip latency with no quality benefit.

**Tradeoff:** The model may occasionally drop one recommendation from its response if the list is very long. `evaluate_response` handles this gracefully — missing canyons get `eval=None` rather than causing an error.

---

## Dual-source catalog: CanyoneeringUSA (primary) + Road Trip Ryan (additive)

**Decision:** `canyon-planner-scrape-rtr` enriches the catalog from roadtripryan.com but never overwrites CanyoneeringUSA data. The merge rule is: if a canyon already exists in the catalog (matched by fuzzy name normalization), RTR data updates the spec cache only — `rtr_url`, description (if blank), flash flood text, and water notes. Catalog fields (coordinates, ACA rating, `experience_level`) are left unchanged. For unmatched canyons, a full new catalog entry is created from RTR data.

**Why additive, not authoritative?** CanyoneeringUSA has structured, consistent fields across all canyons (ACA ratings, precise drop counts, geocoded coordinates). RTR's strength is prose — richer descriptions, flash flood risk callouts, water condition notes, and coverage of San Rafael Swell (PDF-only on CanyoneeringUSA). Neither source is strictly superior; using both gives denser coverage without duplicating entries.

**Why fuzzy name matching?** Canyon names are inconsistently formatted across sources ("Keyhole Canyon" vs. "Keyhole"). Exact match rejects too many real duplicates; substring containment after normalizing (lowercase, strip possessives, strip trailing "canyon", strip leading "the") catches the common variants without false positives.

**Experience inference for RTR-only entries:** Three-signal cascade — (1) ACA rating in `RATING` field → `_aca_to_experience()`, (2) `<a class="modern-tag">` page tags, (3) prose keywords in the description ("beginner canyon", "expert only", etc.). Defaults to `"intermediate"` when all three signals are absent.

**Technical canyon filter:** Only pages with `RATING` matching `[1-5][ABC]` (ACA format) are included. Hikes, backpacks, and scrambles either have no `RATING` or a non-ACA value and are skipped.

**Run order:** `canyon-planner-scrape` → `canyon-planner-scrape-rtr` → `canyon-planner-embed` → `canyon-planner`

---

## Origin resolution: prompt extraction → browser geolocation → skip drive times

**Decision:** `UserConstraints.origin` is `Optional[str] = None`. `run_planner` resolves the user's starting location in priority order:
1. **Prompt-extracted origin** — if Haiku parses a city/location from the natural language prompt (e.g. "from Denver"), geocode it and use the resulting lat/lon.
2. **Browser geolocation** — if no origin was in the prompt but `browser_coords` was supplied (via `PlanRequest.origin_lat/origin_lon`), use those coordinates directly.
3. **No origin** — if neither is available, drive times are skipped entirely. The planner still runs; candidates are selected by duration and experience only.

**Why optional, not required?** Forcing users to state an origin before they can query removes utility from natural queries like "tell me about Leprechaun Canyon" that have no travel context. Drive time is nice-to-have; omitting it is always better than rejecting the request.

**Browser geolocation UX:** The frontend calls `navigator.geolocation.getCurrentPosition()` silently on mount. If the user denies permission or the call times out, the coordinate fields are simply omitted from the POST body — no prompt, no error. The API treats missing coords as "no location provided" and falls back to path (3) above.

**Why not always derive coords from browser?** The browser location is a coarse fallback — it's the user's physical location, not their intended departure city. If the user says "from Denver" from their house in Moab, Haiku's extracted origin is more useful than the browser's GPS. Prompt extraction takes priority.

---

## 4-tier recommendation rating weighted by evaluator scores

**Decision:** `CanyonRecommendation.recommendation` is a `Literal["highly_recommended", "recommended", "somewhat_recommended", "not_recommended"]` field that replaces the binary `recommended: bool` as the primary quality signal. `recommended: bool` is retained as a derived field (`True` when `recommendation != "not_recommended"`) for backward compatibility and section grouping.

**Two-phase tier assignment:**
1. The agent produces an initial tier based on soft guidelines in the system prompt (conditions freshness thresholds: ≤7 days → `highly_recommended`, 8–30 → `recommended`, 31–60 → `somewhat_recommended`, null or > 60 → `not_recommended`).
2. `_apply_eval_weights()` in `orchestrator.py` runs after the evaluator and adjusts the tier using a weighted average of the four `EvalResult` dimensions:
   - `recency` × 0.30, `conditions_grounding` × 0.25, `constraint_adherence` × 0.25, `recommendation_coherence` × 0.20
   - Score ≥ 8.0 → `highly_recommended`; 6.0–7.9 → `recommended`; 4.0–5.9 → `somewhat_recommended`; < 4.0 → `not_recommended`

**Hard cutoffs (Python-enforced, never overridden by evaluator scores):**
- Flash flood risk `"high"` → `not_recommended`
- `conditions_age_days` null, > 60, or impossible (< 0 or > 730) → `not_recommended`
- (R/X without expert is enforced via the agent prompt, not Python)

**Why keep `recommended: bool`?** Existing localStorage-cached results have `recommendation=null` and `recommended: bool`. The frontend badge component falls back to the bool for these results, avoiding a breaking change for users with cached data.

**Frontend display:** 3 sections — "Recommended" (highly + regular), "Worth Considering" (somewhat), "Not Recommended". Cards get tier-appropriate borders and badge colours.

---

## `rationale` is agent-generated and query-specific

**Decision:** `CanyonRecommendation.rationale` is an `Optional[str]` field populated by the agent, not derived from any fixed formula or post-processing step. It is a 1–2 sentence explanation of why the canyon fits (or doesn't fit) the user's specific request — referencing the user's stated constraints (experience level, duration, origin, pothole preference) and the canyon's concrete strengths or disqualifiers.

**Distinct from `description`**: `description` answers "what is this canyon?" (general prose about character and highlights). `rationale` answers "why this canyon for your trip?" (personalized fit assessment). The agent is instructed not to repeat description content in the rationale.

**Optional for backward compatibility**: Existing cached results that predate this field deserialize cleanly with `rationale=None`. The frontend renders it conditionally — absent rationale simply omits the italic line rather than erroring.

**Not a replacement for `caveats`**: `caveats` carries safety warnings and hard disqualifiers (R-rated, stale conditions). `rationale` carries positive fit reasoning. Both can be present simultaneously.

---

## `low_confidence` is computed by Python, not produced by the LLM

**Decision:** `EvalResult.low_confidence` is set by a Pydantic `model_validator` from the four integer scores, not requested from the LLM.

**Why?** The LLM might compute it inconsistently (calling something "low confidence" while scoring all dimensions ≥ 7). Python computes it deterministically as `any(score ≤ 4)` — the threshold is in one place and can be changed without touching the prompt.
