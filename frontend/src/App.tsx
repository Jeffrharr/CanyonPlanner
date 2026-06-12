/**
 * App.tsx — the root UI component.
 *
 * In React, a "component" is just a function that returns JSX (the HTML-like
 * syntax). React calls this function whenever state changes and re-renders
 * whatever the function returns. There's no class hierarchy, no lifecycle
 * methods to implement — just a function.
 *
 * State: React tracks certain variables as "state" via the useState() hook.
 * When state changes, React re-runs the component function and updates the DOM.
 * Regular variables don't trigger re-renders — only state does.
 */

import { useState } from 'react'
import type { PlannerResponse } from './types'
import { ResultsPanel } from './ResultsPanel'

const STORAGE_KEY_RESULTS = 'canyon-planner-results'
const STORAGE_KEY_PROMPT  = 'canyon-planner-prompt'

// ---------------------------------------------------------------------------
// Progress status helpers
// ---------------------------------------------------------------------------

/**
 * Payload shape emitted by the backend's on_progress callback.
 * Fields other than stage are optional — only present for certain stages.
 */
interface ProgressData {
  stage: string
  count?: number
  canyon?: string
  query?: string
  url?: string
  origin?: string
  semantic?: boolean
}

/**
 * Convert a raw progress payload into a human-readable status string for
 * display while the planning loop is running. Returns '' for unknown stages.
 */
function formatStatus(d: ProgressData): string {
  switch (d.stage) {
    case 'parsed':      return 'Parsing request...'
    case 'geocoded':    return `Finding canyons near ${d.origin ?? ''}...`
    case 'candidates':  return `Found ${d.count} candidates...`
    case 'ranked':      return d.semantic ? 'Ranking by relevance...' : 'Filtering candidates...'
    case 'drive_times': return 'Calculating drive times...'
    case 'nws':         return 'Checking flash flood alerts...'
    case 'researching': return 'Researching conditions...'
    case 'searching':          return `Searching: ${d.query ?? ''}...`
    case 'fetching':           return `Reading: ${d.url ?? ''}...`
    case 'searching_catalog':  return `Looking up: ${d.query ?? ''}...`
    case 'found':       return `Found ${d.count} recommended canyon${d.count === 1 ? '' : 's'}...`
    default:            return ''
  }
}

// ---------------------------------------------------------------------------
// App component
// ---------------------------------------------------------------------------

export default function App() {
  // useState<T>(initialValue) returns [currentValue, setterFunction].
  // When you call the setter, React re-renders the component with the new value.
  // The generic <T> tells TypeScript what type the value is.
  //
  // Lazy initializers (the () => ... form) run once on mount instead of on
  // every render — important here because JSON.parse is non-trivial work.
  // Restoring the prompt lets the user see what query produced the saved results.
  const [prompt, setPrompt] = useState<string>(() =>
    localStorage.getItem(STORAGE_KEY_PROMPT) ?? ''
  )
  const [loading, setLoading] = useState<boolean>(false)
  const [status, setStatus] = useState<string>('')
  const [error, setError] = useState<string | null>(null)
  const [geoCoords, setGeoCoords] = useState<{ lat: number; lon: number } | null>(null)
  const [results, setResults] = useState<PlannerResponse | null>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY_RESULTS)
      return saved ? (JSON.parse(saved) as PlannerResponse) : null
    } catch {
      return null
    }
  })

  // Request geolocation once on mount — silently, no prompt if denied.
  // Stored in state and sent with every plan request as a fallback origin.
  useState(() => {
    if ('geolocation' in navigator) {
      navigator.geolocation.getCurrentPosition(
        pos => setGeoCoords({ lat: pos.coords.latitude, lon: pos.coords.longitude }),
        () => {},  // denied or unavailable — that's fine, drive time just won't show
        { timeout: 5000 },
      )
    }
  })

  // Event handler — called when the user submits the form.
  // In TypeScript, React form events have explicit types like React.FormEvent.
  async function handleSubmit(e: React.FormEvent) {
    // Prevent the browser's default form behaviour (which would reload the page).
    // This is the same as e.preventDefault() in vanilla JS — you've likely seen it.
    e.preventDefault()

    setLoading(true)
    setStatus('')
    setError(null)
    setResults(null)

    try {
      // We POST to the SSE endpoint and read the response body as a stream.
      // EventSource doesn't support POST bodies, so we use fetch + ReadableStream
      // and parse the SSE wire format manually.
      const response = await fetch('/api/plan/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          prompt,
          ...(geoCoords && { origin_lat: geoCoords.lat, origin_lon: geoCoords.lon }),
        }),
      })

      if (!response.ok) {
        const data = await response.json()
        throw new Error(data.detail ?? `Server error ${response.status}`)
      }

      const reader = response.body!.getReader()
      const decoder = new TextDecoder()
      let buf = ''

      // Parse the SSE stream line-by-line. The wire format is:
      //   event: <kind>\n
      //   data: <json>\n
      //   \n
      // We accumulate incomplete chunks in buf and process complete lines.
      while (true) {
        const { value, done } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        const lines = buf.split('\n')
        buf = lines.pop()!   // keep the incomplete trailing line for the next chunk

        let eventType = 'message'
        for (const line of lines) {
          if (line.startsWith('event: ')) {
            eventType = line.slice(7).trim()
            continue
          }
          if (line.startsWith('data: ')) {
            const data = JSON.parse(line.slice(6))
            if (eventType === 'progress') {
              const msg = formatStatus(data as ProgressData)
              if (msg) setStatus(msg)
            }
            if (eventType === 'result') {
              setResults(data as PlannerResponse)
              setStatus('')
              localStorage.setItem(STORAGE_KEY_RESULTS, JSON.stringify(data))
              localStorage.setItem(STORAGE_KEY_PROMPT, prompt)
            }
            if (eventType === 'error') {
              throw new Error((data as { message: string }).message)
            }
            // Reset for the next SSE frame
            eventType = 'message'
          }
        }
      }
    } catch (err) {
      // err is typed as unknown in TypeScript — you have to narrow it before use.
      setError(err instanceof Error ? err.message : 'Something went wrong')
      setStatus('')
    } finally {
      // finally runs whether the try succeeded or failed — same as Python.
      setLoading(false)
    }
  }

  // JSX looks like HTML but it's JavaScript. A few key differences:
  // - class → className (because "class" is a reserved word in JS)
  // - Expressions go in {curly braces}
  // - Event handlers are camelCase: onClick, onChange, onSubmit
  // - Self-closing tags must have a slash: <input />
  return (
    <div className="min-h-screen bg-slate-50">

      {/* Header */}
      <header className="bg-white border-b border-slate-200 px-6 py-4">
        <h1 className="text-2xl font-bold text-slate-800">Canyon Planner</h1>
        <p className="text-slate-500 text-sm mt-1">
          AI-powered Utah canyoneering trip advisor
        </p>
      </header>

      <main className="max-w-3xl mx-auto px-6 py-8">

        {/* Search form */}
        <form onSubmit={handleSubmit} className="flex gap-3">
          <input
            type="text"
            value={prompt}
            // onChange fires on every keystroke. e.target.value is the current
            // input value. We store it in state so the input stays in sync.
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="Weekend trip from Denver, intermediate, 6 hours..."
            disabled={loading}
            className="flex-1 px-4 py-2 border border-slate-300 rounded-lg
                       focus:outline-none focus:ring-2 focus:ring-blue-500
                       disabled:bg-slate-100 disabled:text-slate-400"
          />
          <button
            type="submit"
            disabled={loading || prompt.trim() === ''}
            className="px-5 py-2 bg-blue-600 text-white rounded-lg font-medium
                       hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed
                       transition-colors"
          >
            {/* Ternary in JSX — same as Python's inline if expression */}
            {loading ? 'Searching...' : 'Plan Trip'}
          </button>
        </form>

        {/* Live status — shown while the SSE stream is active.
            The spinning indicator uses Tailwind's animate-spin class.
            We use the Unicode COMBINING ENCLOSING CIRCLE BACKSLASH character as
            a simple spinner that doesn't need extra dependencies. */}
        {status && (
          <div className="mt-4 flex items-center gap-2 text-sm text-slate-500">
            <span className="inline-block animate-spin select-none">&#10227;</span>
            <span>{status}</span>
          </div>
        )}

        {/* Error message — only rendered when error is non-null.
            In JSX, {condition && <element />} renders the element only when
            condition is truthy. It's the JSX equivalent of an if-block. */}
        {error && (
          <div className="mt-4 p-4 bg-red-50 border border-red-200 rounded-lg text-red-700">
            {error}
          </div>
        )}

        {/* Results — only rendered when we have data */}
        {results && <ResultsPanel response={results} />}

      </main>
    </div>
  )
}
