/**
 * ResultsPanel.tsx — renders the list of canyon recommendations.
 *
 * This is a child component — it receives data from App.tsx via "props"
 * (short for properties). Props are React's way of passing data down the
 * component tree. They work like function arguments, because that's literally
 * what they are.
 *
 * The pattern:
 *   Parent holds state → passes it down as props → child renders it
 *
 * Children never modify props directly. If a child needs to change parent
 * state, the parent passes a setter function as a prop too. We don't need
 * that here since ResultsPanel is purely display.
 */

import { useState } from 'react'
import type { CanyonRecommendation, ConditionsReport, EvalResult, PlannerResponse, RecommendationRating } from './types'

// ---------------------------------------------------------------------------
// Props types
// ---------------------------------------------------------------------------

// In TypeScript, we define the shape of props as an interface.
// This gives you autocomplete and compile-time checking when you use the component.
interface ResultsPanelProps {
  response: PlannerResponse
}

interface CanyonCardProps {
  rec: CanyonRecommendation
}

// ---------------------------------------------------------------------------
// Recommendation helpers — badge and card style for each of the 4 tiers
// ---------------------------------------------------------------------------

function ratingGroup(rec: CanyonRecommendation): 'top' | 'consider' | 'not' {
  // Determines which display section a card belongs to.
  // Legacy cached results (recommendation=null) fall back to the recommended bool.
  if (rec.recommendation === 'somewhat_recommended') return 'consider'
  if (rec.recommendation === 'not_recommended') return 'not'
  if (rec.recommendation === 'highly_recommended' || rec.recommendation === 'recommended') return 'top'
  return rec.recommended ? 'top' : 'not'
}

function cardStyle(rating: RecommendationRating | null, recommended: boolean): string {
  switch (rating) {
    case 'highly_recommended':   return 'bg-white border-green-200 shadow-sm'
    case 'recommended':          return 'bg-white border-slate-200 shadow-sm'
    case 'somewhat_recommended': return 'bg-amber-50 border-amber-100'
    case 'not_recommended':      return 'bg-slate-50 border-slate-200 opacity-75'
    default:
      // Legacy cached result
      return recommended
        ? 'bg-white border-slate-200 shadow-sm'
        : 'bg-slate-50 border-slate-200 opacity-75'
  }
}

function RecommendationBadge({ rating, recommended }: { rating: RecommendationRating | null; recommended: boolean }) {
  const base = 'shrink-0 text-xs font-medium px-2 py-1 rounded-full'
  switch (rating) {
    case 'highly_recommended':
      return <span className={`${base} bg-green-600 text-white`}>★ Highly Recommended</span>
    case 'recommended':
      return <span className={`${base} bg-green-100 text-green-800`}>✓ Recommended</span>
    case 'somewhat_recommended':
      return <span className={`${base} bg-amber-100 text-amber-800`}>~ Worth Considering</span>
    case 'not_recommended':
      return <span className={`${base} bg-slate-100 text-slate-600`}>Not Recommended</span>
    default:
      return recommended
        ? <span className={`${base} bg-green-100 text-green-800`}>✓ Recommended</span>
        : <span className={`${base} bg-slate-100 text-slate-600`}>Not Recommended</span>
  }
}

// ---------------------------------------------------------------------------
// EvalScores — collapsible quality score section shown at the bottom of each card
// ---------------------------------------------------------------------------

function EvalScores({ eval: e }: { eval: EvalResult }) {
  const [open, setOpen] = useState(false)

  // Color each score cell: green ≥ 8, yellow 5–7, red ≤ 4 (matching the low_confidence threshold)
  const cellColor = (score: number) =>
    score >= 8 ? 'text-green-700 bg-green-50 border-green-200' :
    score >= 5 ? 'text-yellow-700 bg-yellow-50 border-yellow-200' :
                 'text-red-700 bg-red-50 border-red-200'

  const dims = [
    { label: 'Constraints', score: e.constraint_adherence },
    { label: 'Grounding',   score: e.conditions_grounding },
    { label: 'Recency',     score: e.recency },
    { label: 'Coherence',   score: e.recommendation_coherence },
  ]

  return (
    <div className="mt-3 border-t border-slate-100 pt-2">
      <button
        onClick={() => setOpen(o => !o)}
        className={`flex items-center gap-1 text-xs ${
          e.low_confidence
            ? 'text-amber-600 hover:text-amber-800'
            : 'text-slate-400 hover:text-slate-600'
        }`}
      >
        {e.low_confidence && <span>⚠</span>}
        Quality scores
        <span className="text-[10px]">{open ? '▲' : '▼'}</span>
      </button>

      {open && (
        <div className="mt-2 space-y-2">
          <div className="grid grid-cols-4 gap-1.5">
            {dims.map(({ label, score }) => (
              <div key={label} className={`rounded border px-2 py-1.5 text-center ${cellColor(score)}`}>
                <div className="text-sm font-semibold">{score}/10</div>
                <div className="text-[10px] leading-tight">{label}</div>
              </div>
            ))}
          </div>
          {e.notes && (
            <p className="text-xs text-slate-500 italic">{e.notes}</p>
          )}
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// ConditionsHistory — collapsible list of up to 3 raw trip reports
// ---------------------------------------------------------------------------

function ConditionsHistory({ reports }: { reports: ConditionsReport[] }) {
  const [open, setOpen] = useState(false)
  if (reports.length === 0) return null

  return (
    <div className="mt-1">
      <button
        onClick={() => setOpen(o => !o)}
        className="flex items-center gap-1 text-xs text-slate-400 hover:text-slate-600"
      >
        Trip reports ({reports.length})
        <span className="text-[10px]">{open ? '▲' : '▼'}</span>
      </button>

      {open && (
        <ul className="mt-1.5 space-y-1.5">
          {reports.map((r, i) => (
            <li key={i} className="text-xs text-slate-500 border-l-2 border-slate-200 pl-2">
              <span className="font-medium text-slate-600">{r.date}</span>
              <span className="mx-1 text-slate-300">·</span>
              <span className="text-slate-400">{r.source}</span>
              <span className="block mt-0.5">{r.summary}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// CanyonCard — one card per canyon recommendation
// ---------------------------------------------------------------------------

function CanyonCard({ rec }: CanyonCardProps) {
  // Destructuring in the parameter list: { rec } pulls `rec` out of the props
  // object. Same as Python's def f(props): rec = props.rec, just inline.

  const riskColor: Record<string, string> = {
    low:      'text-green-700 bg-green-50 border-green-200',
    moderate: 'text-yellow-700 bg-yellow-50 border-yellow-200',
    high:     'text-red-700 bg-red-50 border-red-200',
    unknown:  'text-slate-600 bg-slate-50 border-slate-200',
  }

  return (
    <div className={`rounded-xl border p-5 ${cardStyle(rec.recommendation, rec.recommended)}`}>
      {/* Canyon name + region */}
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-slate-800">{rec.canyon}</h2>
          <p className="text-sm text-slate-500">{rec.region}</p>
        </div>

        <RecommendationBadge rating={rec.recommendation} recommended={rec.recommended} />
      </div>

      {/* Description */}
      <p className="mt-2 text-sm text-slate-600">{rec.description}</p>

      {/* Rationale — why this canyon fits this specific request */}
      {rec.rationale && (
        <p className="mt-1.5 text-sm italic text-slate-500">{rec.rationale}</p>
      )}

      {/* Stats row — a grid of quick-read facts */}
      <div className="mt-3 grid grid-cols-2 gap-x-6 gap-y-1 text-sm">
        <Stat label="Drive"       value={rec.drive_time_hours != null ? `${rec.drive_time_hours}hr` : 'unknown'} />
        <Stat label="Duration"    value={`~${rec.duration_hours}hr`} />
        <Stat label="Rating"      value={rec.technical_rating} />
        <Stat label="Rappels"     value={
          rec.num_drops === null
            ? (rec.max_rappel_ft != null ? `unknown (max ${rec.max_rappel_ft}ft)` : 'unknown')
            : rec.num_drops === 0
              ? 'none'
              : `${rec.num_drops}${rec.num_drops_minimum ? '+' : ''} (max ${rec.max_rappel_ft != null ? rec.max_rappel_ft + 'ft' : 'unknown'})`
        } />
        <Stat label="Potholes"    value={rec.pothole ? 'yes' : 'no'} />
        <Stat label="Permit"      value={rec.permit_required ? 'required' : 'none'} />
        {rec.danger_rating &&
          <Stat label="Danger" value={rec.danger_rating} danger />
        }
      </div>

      {/* Flash flood risk */}
      <div className={`mt-3 text-xs px-3 py-2 rounded-lg border ${riskColor[rec.flash_flood_risk]}`}>
        <span className="font-medium">Flash flood: {rec.flash_flood_risk}</span>
        {rec.flash_flood_notes && ` — ${rec.flash_flood_notes}`}
      </div>

      {/* Conditions */}
      <div className="mt-2 text-xs text-slate-500">
        <span className="font-medium">Conditions: </span>
        {rec.conditions_summary}
        {rec.conditions_age_days !== null &&
          <span className="ml-1 text-slate-400">({rec.conditions_age_days}d ago)</span>
        }
        <ConditionsHistory reports={rec.conditions_reports ?? []} />
      </div>

      {/* Beta links — external research sources */}
      {(rec.canyoneeringusa_url || rec.roadtripwithryan_url || rec.ropewiki_url) && (
        <div className="mt-2 text-xs text-slate-500">
          <span className="font-medium">Beta: </span>
          {[
            rec.canyoneeringusa_url && { label: 'CanyoneeringUSA', url: rec.canyoneeringusa_url },
            rec.roadtripwithryan_url && { label: 'RoadTrip Ryan', url: rec.roadtripwithryan_url },
            rec.ropewiki_url        && { label: 'Ropewiki',       url: rec.ropewiki_url },
          ].filter(Boolean).map((link, i, arr) => (
            <span key={(link as {label: string; url: string}).url}>
              <a
                href={(link as {label: string; url: string}).url}
                target="_blank"
                rel="noreferrer"
                className="text-blue-500 hover:underline"
              >
                {(link as {label: string; url: string}).label}
              </a>
              {i < arr.length - 1 && <span className="mx-1 text-slate-300">·</span>}
            </span>
          ))}
        </div>
      )}

      {/* Caveats */}
      {rec.caveats.length > 0 && (
        <ul className="mt-2 space-y-1">
          {rec.caveats.map((caveat, i) => (
            <li key={i} className="text-xs text-amber-700 bg-amber-50 px-3 py-1 rounded">
              ⚠ {caveat}
            </li>
          ))}
        </ul>
      )}

      {/* Quality scores — collapsed by default; amber toggle when low_confidence */}
      {rec.eval && <EvalScores eval={rec.eval} />}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Stat — small label/value pair used inside CanyonCard
// ---------------------------------------------------------------------------

// This is a tiny "presentational" component — no state, just formatting.
// Breaking it out avoids repeating the label/value markup 6 times in CanyonCard.
function Stat({ label, value, danger = false }: { label: string; value: string; danger?: boolean }) {
  return (
    <div className="flex gap-1">
      <span className="text-slate-400">{label}:</span>
      <span className={danger ? 'font-semibold text-red-600' : 'text-slate-700'}>{value}</span>
    </div>
  )
}

// ---------------------------------------------------------------------------
// ResultsPanel — the exported top-level component
// ---------------------------------------------------------------------------

export function ResultsPanel({ response }: ResultsPanelProps) {
  const top = response.recommendations.filter(r => ratingGroup(r) === 'top')
  const consider = response.recommendations.filter(r => ratingGroup(r) === 'consider')
  const skip = response.recommendations.filter(r => ratingGroup(r) === 'not')

  return (
    <div className="mt-8 space-y-4">
      <p className="text-sm text-slate-500">
        {top.length} recommended · {consider.length > 0 ? `${consider.length} worth considering · ` : ''}{skip.length} not recommended
      </p>

      {/* Top-tier canyons — highly recommended + recommended */}
      {top.map(rec => (
        <CanyonCard key={rec.canyon} rec={rec} />
      ))}

      {/* Worth Considering — somewhat_recommended */}
      {consider.length > 0 && (
        <>
          <p className="text-xs font-medium text-amber-500 uppercase tracking-wide mt-6">
            Worth Considering
          </p>
          {consider.map(rec => (
            <CanyonCard key={rec.canyon} rec={rec} />
          ))}
        </>
      )}

      {/* Not-recommended canyons, collapsed visually */}
      {skip.length > 0 && (
        <>
          <p className="text-xs font-medium text-slate-400 uppercase tracking-wide mt-6">
            Also researched — not recommended
          </p>
          {skip.map(rec => (
            <CanyonCard key={rec.canyon} rec={rec} />
          ))}
        </>
      )}

      {/* Flash flood outlook link */}
      {response.flash_flood_outlook_url && (
        <p className="text-xs text-slate-400 mt-4">
          Flash flood outlook:{' '}
          <a
            href={response.flash_flood_outlook_url}
            target="_blank"
            rel="noreferrer"
            className="text-blue-500 hover:underline"
          >
            {response.flash_flood_outlook_url}
          </a>
        </p>
      )}
    </div>
  )
}
