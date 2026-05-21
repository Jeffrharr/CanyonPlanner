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
  const [error, setError] = useState<string | null>(null)
  const [results, setResults] = useState<PlannerResponse | null>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY_RESULTS)
      return saved ? (JSON.parse(saved) as PlannerResponse) : null
    } catch {
      return null
    }
  })

  // Event handler — called when the user submits the form.
  // In TypeScript, React form events have explicit types like React.FormEvent.
  async function handleSubmit(e: React.FormEvent) {
    // Prevent the browser's default form behaviour (which would reload the page).
    // This is the same as e.preventDefault() in vanilla JS — you've likely seen it.
    e.preventDefault()

    setLoading(true)
    setError(null)
    setResults(null)

    try {
      // fetch() is the browser's built-in HTTP client — no axios needed for
      // something this simple. We call /api/plan which Vite proxies to
      // http://localhost:8000/plan (configured in vite.config.ts).
      const response = await fetch('/api/plan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ prompt }),
      })

      if (!response.ok) {
        // FastAPI returns { "detail": "..." } for HTTPException errors.
        const data = await response.json()
        throw new Error(data.detail ?? `Server error ${response.status}`)
      }

      const data: PlannerResponse = await response.json()
      setResults(data)
      localStorage.setItem(STORAGE_KEY_RESULTS, JSON.stringify(data))
      localStorage.setItem(STORAGE_KEY_PROMPT, prompt)
    } catch (err) {
      // err is typed as unknown in TypeScript — you have to narrow it before use.
      setError(err instanceof Error ? err.message : 'Something went wrong')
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

        {/* Error message — only rendered when error is non-null.
            In JSX, {condition && <element />} renders the element only when
            condition is truthy. It's the JSX equivalent of an if-block. */}
        {error && (
          <div className="mt-4 p-4 bg-red-50 border border-red-200 rounded-lg text-red-700">
            {error}
          </div>
        )}

        {/* Loading state */}
        {loading && (
          <div className="mt-8 text-center text-slate-500">
            <p>Researching canyons — this takes 30–90 seconds...</p>
          </div>
        )}

        {/* Results — only rendered when we have data */}
        {results && <ResultsPanel response={results} />}

      </main>
    </div>
  )
}
