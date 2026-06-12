"""
evaluator.py — LLM-as-judge quality scoring for canyon recommendations.

After the main planner loop produces a PlannerResponse, evaluate_response makes a
single fast Haiku call that scores every recommendation on four quality dimensions:

  constraint_adherence  — did the canyon match experience/duration/drive constraints?
  conditions_grounding  — are conditions summaries based on cited real sources?
  recency               — how fresh is the conditions data?
  recommendation_coherence — does the recommended/caveats logic hold given the data?

Each dimension is scored 0–10. EvalResult.low_confidence is automatically True when
any score ≤ 4, which triggers a warning caveat on that recommendation.

The evaluator never raises — all errors are caught and the original response is returned
unchanged (eval stays None on each recommendation). This ensures the main planner path
is never blocked by evaluation failures.
"""

from __future__ import annotations

import json
import logging
import re

import anthropic

from .models import EvalResult, PlannerResponse, UserConstraints

logger = logging.getLogger(__name__)

EVAL_MODEL = "claude-haiku-4-5-20251001"

_LOW_CONFIDENCE_CAVEAT = (
    "Quality evaluation flagged low confidence on one or more dimensions — "
    "verify conditions independently before committing to this trip."
)

_EVAL_SYSTEM = """\
You are a quality evaluator for Utah canyoneering trip recommendations.
Score each recommendation on exactly these four dimensions (integers 0–10):

  constraint_adherence  — Does the canyon's experience level, duration, and drive
                          time match what the user asked for?
  conditions_grounding  — Are the conditions/flash flood summaries based on cited
                          real sources (trip reports, NWS alerts), not guessed?
  recency               — How fresh are the conditions data?
                          (10 = <7 days, 7 = ~14 days, 5 = ~30 days,
                           2 = >60 days, 0 = unknown/null)
  recommendation_coherence — Does the recommendation tier and caveats list make
                              logical sense given the data presented?

Reply with ONLY a JSON object — no prose, no markdown fences:
{
  "evaluations": [
    {
      "canyon": "<exact canyon name>",
      "constraint_adherence": <0-10>,
      "conditions_grounding": <0-10>,
      "recency": <0-10>,
      "recommendation_coherence": <0-10>,
      "notes": "<one sentence explanation>"
    }
  ]
}
"""


def evaluate_response(
    response: PlannerResponse,
    constraints: UserConstraints,
    prompt: str = "",
    client: anthropic.Anthropic | None = None,
) -> PlannerResponse:
    """Score each recommendation on 4 quality dimensions via a single Haiku call.

    Returns a new PlannerResponse with eval populated on each recommendation.
    Low-confidence recommendations (any dimension ≤ 4) also get a warning caveat.

    On any failure (API error, JSON parse error, missing keys), returns the original
    response unchanged — eval stays None on all recommendations.

    client can be injected for testing; defaults to a new anthropic.Anthropic().
    """
    if not response.recommendations:
        return response

    if client is None:
        client = anthropic.Anthropic()

    recs_data = [
        {
            "canyon": r.canyon,
            "region": r.region,
            "drive_time_hours": r.drive_time_hours,
            "duration_hours": r.duration_hours,
            "flash_flood_risk": r.flash_flood_risk,
            "flash_flood_notes": r.flash_flood_notes,
            "conditions_summary": r.conditions_summary,
            "conditions_source": r.conditions_source,
            "conditions_age_days": r.conditions_age_days,
            "recommendation": r.recommendation,
            "caveats": r.caveats,
        }
        for r in response.recommendations
    ]

    user_message = (
        f"Original user request: {prompt!r}\n"
        f"User constraints: experience={constraints.experience}, "
        f"max_duration={constraints.max_duration_hours}h, "
        f"origin={constraints.origin!r}\n\n"
        "Recommendations to evaluate:\n"
        + json.dumps(recs_data, indent=2)
    )

    try:
        api_response = client.messages.create(
            model=EVAL_MODEL,
            max_tokens=1024,
            system=_EVAL_SYSTEM,
            messages=[{"role": "user", "content": user_message}],
        )
        text = api_response.content[0].text.strip()
        # Strip markdown fences if the model disobeys the "no fences" instruction
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL).strip()
        data = json.loads(text)
    except Exception as exc:
        logger.warning("Evaluator call failed (%s) — skipping quality scoring", exc)
        return response

    # Build name → EvalResult from the LLM output, skipping malformed entries
    eval_map: dict[str, EvalResult] = {}
    for entry in data.get("evaluations", []):
        try:
            eval_map[entry["canyon"]] = EvalResult(
                constraint_adherence=int(entry["constraint_adherence"]),
                conditions_grounding=int(entry["conditions_grounding"]),
                recency=int(entry["recency"]),
                recommendation_coherence=int(entry["recommendation_coherence"]),
                notes=str(entry.get("notes", "")),
            )
        except Exception as exc:
            logger.warning("Skipping malformed eval entry for %r: %s", entry.get("canyon"), exc)

    # Attach evals and append a caveat for any low-confidence result
    updated_recs = []
    for rec in response.recommendations:
        eval_result = eval_map.get(rec.canyon)
        new_caveats = list(rec.caveats)
        if eval_result is not None and eval_result.low_confidence:
            already_warned = any(
                "confidence" in c.lower() or "quality" in c.lower() for c in new_caveats
            )
            if not already_warned:
                new_caveats.append(_LOW_CONFIDENCE_CAVEAT)
        updated_recs.append(
            rec.model_copy(update={"eval": eval_result, "caveats": new_caveats})
        )

    logger.info(
        "Evaluator complete: %d/%d recs scored, %d low-confidence",
        len(eval_map),
        len(response.recommendations),
        sum(1 for e in eval_map.values() if e.low_confidence),
    )
    return response.model_copy(update={"recommendations": updated_recs})
