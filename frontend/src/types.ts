/**
 * TypeScript mirror of the Pydantic models in canyon_planner/models.py.
 *
 * ⚠ DRIFT RISK: These types are maintained manually and will silently go out of
 * sync if the Python models change. There is no compile-time enforcement between
 * the two languages. See canyon_planner/DECISIONS.md for the full tradeoff note
 * and the recommended path to auto-generation via openapi-typescript.
 *
 * Rule: any change to models.py that adds, removes, or renames a field on
 * CanyonRecommendation or PlannerResponse must be mirrored here immediately.
 */

export type DangerRating = 'R' | 'X'
export type FlashFloodRisk = 'low' | 'moderate' | 'high' | 'unknown'
export type ExperienceLevel = 'beginner' | 'intermediate' | 'expert'
export type RecommendationRating = 'highly_recommended' | 'recommended' | 'somewhat_recommended' | 'not_recommended'

export interface ConditionsReport {
  date: string
  source: string
  summary: string
}

export interface EvalResult {
  constraint_adherence: number   // 0-10
  conditions_grounding: number   // 0-10
  recency: number                // 0-10
  recommendation_coherence: number  // 0-10
  notes: string
  low_confidence: boolean
}

export interface CanyonRecommendation {
  canyon: string
  region: string
  description: string
  drive_time_hours: number | null
  duration_hours: number
  technical_rating: string
  num_drops: number | null
  max_rappel_ft: number | null
  num_drops_minimum: boolean
  danger_rating: DangerRating | null
  pothole: boolean
  permit_required: boolean
  permit_available: boolean | null
  flash_flood_risk: FlashFloodRisk
  flash_flood_notes: string
  conditions_summary: string
  conditions_source: string
  conditions_age_days: number | null
  conditions_reports: ConditionsReport[]
  recommended: boolean
  recommendation: RecommendationRating | null
  caveats: string[]
  rationale: string | null
  canyoneeringusa_url: string | null
  roadtripwithryan_url: string | null
  ropewiki_url: string | null
  eval: EvalResult | null
}

export interface PlannerResponse {
  recommendations: CanyonRecommendation[]
  flash_flood_outlook_url: string | null
  generated_at: string  // ISO datetime string from Python
}
