/**
 * HistoryPage — Revisit previous anonymous searches from this browser session.
 *
 * - List cards showing route, date, top VerdictBadge, re-open link, and hide/remove button
 * - Note: backend has no delete endpoint yet, so "Remove" hides the card from this browser view
 * - Clear privacy note explaining anonymous session storage
 */
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getHistory } from '../api/client'
import { formatApiError } from '../api/errors'
import VerdictBadge from '../components/VerdictBadge'
import { HistorySkeleton } from '../components/Skeletons'

const HIDDEN_KEY = 'rangeiq_hidden_scans'

function loadHiddenIds() {
  try {
    const raw = localStorage.getItem(HIDDEN_KEY)
    const parsed = raw ? JSON.parse(raw) : []
    return Array.isArray(parsed) ? parsed : []
  } catch {
    return []
  }
}

export default function HistoryPage() {
  const [scans, setScans] = useState([])
  const [hiddenIds, setHiddenIds] = useState(loadHiddenIds)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    getHistory(20)
      .then(setScans)
      .catch((err) => setError(formatApiError(err, 'Could not load your past searches right now.')))
      .finally(() => setLoading(false))
  }, [])

  const handleRemove = (scanId) => {
    const next = [...new Set([...hiddenIds, scanId])]
    setHiddenIds(next)
    try {
      localStorage.setItem(HIDDEN_KEY, JSON.stringify(next))
    } catch {
      // ignore storage errors
    }
  }

  if (loading) return <HistorySkeleton />

  if (error) {
    return (
      <div className="mx-auto max-w-lg space-y-4 py-8">
        <div role="alert" aria-live="assertive" className="rounded-card border border-danger bg-danger-tint p-4 text-sm font-medium text-danger-text">
          {error}
        </div>
        <Link
          to="/"
          className="inline-flex min-h-[44px] items-center rounded-control bg-accent px-5 text-sm font-semibold text-white hover:bg-accent-deep"
        >
          Plan a new route
        </Link>
      </div>
    )
  }

  const visibleScans = scans.filter((s) => !hiddenIds.includes(s.id))

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <header className="space-y-2">
        <h1 className="font-display text-2xl font-bold text-ink md:text-3xl">Past searches</h1>
        <p className="text-sm text-muted">
          Anonymous history stored only for this browser session — no account or login needed.
        </p>
      </header>

      {visibleScans.length === 0 ? (
        <section className="rounded-modal border border-line bg-surface p-8 text-center">
          <h2 className="font-display text-xl font-bold text-ink">No saved searches yet</h2>
          <p className="mt-2 text-sm text-muted">
            Once you check a daily route, it will show up here so you can reopen or share it later.
          </p>
          <Link
            to="/"
            className="mt-6 inline-flex min-h-[44px] items-center justify-center rounded-control bg-accent px-5 text-sm font-semibold text-white hover:bg-accent-deep"
          >
            Plan my route
          </Link>
        </section>
      ) : (
        <ul className="space-y-3">
          {visibleScans.map((scan) => {
            const inp = scan.input ?? {}
            const out = scan.output ?? {}
            const topVerdict = out.top_verdict
            const feasible = out.feasible_count
            const hasShareableRecs = Array.isArray(out.recommendations)
            const routeText = inp.route
              ? `${inp.route.start_lat?.toFixed(2)}, ${inp.route.start_lon?.toFixed(2)} → ${inp.route.end_lat?.toFixed(2)}, ${inp.route.end_lon?.toFixed(2)}`
              : `Search #${scan.id}`

            return (
              <li
                key={scan.id}
                className="flex flex-col gap-3 rounded-card border border-line bg-surface p-4 sm:flex-row sm:items-center sm:justify-between md:p-5"
              >
                <div className="min-w-0 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-display text-base font-semibold text-ink">
                      {out.route_distance_km != null ? `${out.route_distance_km} km route` : `Route #${scan.id}`}
                    </span>
                    {inp.round_trip && (
                      <span className="rounded-chip bg-ground px-2 py-0.5 text-xs font-medium text-muted">
                        Round trip
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-muted">
                    {new Date(scan.created_at).toLocaleString('en-IN', {
                      dateStyle: 'medium',
                      timeStyle: 'short',
                    })}
                    {' · '}
                    {routeText}
                  </p>
                  {feasible != null && (
                    <p className="text-xs font-medium text-ink">
                      {feasible} comfortable EV{feasible === 1 ? '' : 's'}
                    </p>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2 sm:justify-end">
                  {topVerdict && <VerdictBadge verdict={topVerdict} size="sm" />}
                  {hasShareableRecs && (
                    <Link
                      to={`/results/${scan.id}`}
                      className="inline-flex min-h-[44px] items-center rounded-control border border-line bg-ground px-3.5 text-sm font-medium text-ink transition hover:border-accent hover:bg-accent-tint hover:text-accent-deep"
                    >
                      Open →
                    </Link>
                  )}
                  <button
                    type="button"
                    onClick={() => handleRemove(scan.id)}
                    aria-label={`Remove search ${scan.id} from list`}
                    className="inline-flex min-h-[44px] items-center rounded-control px-3 text-xs font-medium text-muted transition hover:bg-danger-tint hover:text-danger-text"
                  >
                    Remove
                  </button>
                </div>
              </li>
            )
          })}
        </ul>
      )}

      <p className="text-xs leading-relaxed text-muted">
        Privacy: saved searches (including route coordinates) are anonymous, isolated to this browser session,
        never linked to your name, email, or phone, and automatically purged after 30 days.
        &ldquo;Remove&rdquo; hides a search from this browser view immediately.
      </p>
    </div>
  )
}
