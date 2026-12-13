/**
 * HistoryPage — Phase 5
 *
 * Lists past prediction scans scoped to this browser session and links directly
 * to shareable /results/:scanId pages.
 */
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getHistory } from '../api/client'
import { formatApiError } from '../api/errors'
import { HistorySkeleton } from '../components/Skeletons'

const VERDICT_COLOR = {
  'Suitable':     'text-emerald-300',
  'Marginal':     'text-amber-300',
  'Not suitable': 'text-red-300',
}

export default function HistoryPage() {
  const [scans,   setScans]   = useState([])
  const [loading, setLoading] = useState(true)
  const [error,   setError]   = useState('')

  useEffect(() => {
    getHistory(20)
      .then(setScans)
      .catch((err) => setError(formatApiError(err, 'Could not load history — is the backend running?')))
      .finally(() => setLoading(false))
  }, [])

  if (loading) return <HistorySkeleton />
  if (error)   return <p role="alert" aria-live="assertive" className="text-red-300">{error}</p>

  if (!scans.length) {
    return (
      <div className="text-center py-16">
        <h2 className="text-2xl font-bold mb-2">Prediction History</h2>
        <p className="text-slate-300 mb-4">No saved predictions in this browser session yet.</p>
        <Link to="/" className="text-rangeiq-100 hover:underline">Run your first search</Link>
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <h2 className="text-2xl sm:text-3xl font-bold">Prediction History</h2>
      <div className="space-y-3">
        {scans.map((scan) => {
          const inp = scan.input  ?? {}
          const out = scan.output ?? {}

          const feasible   = out.feasible_count
          const topVerdict = out.top_verdict
          const firstPred  = out.predictions?.[0]
          const hasShareableRecs = Array.isArray(out.recommendations)

          return (
            <div
              key={scan.id}
              className="bg-slate-800/60 rounded-xl p-4 border border-slate-700 flex flex-wrap justify-between items-center gap-3"
            >
              <div>
                <p className="font-medium text-sm text-white">Scan #{scan.id}</p>
                <p className="text-xs text-slate-300">{new Date(scan.created_at).toLocaleString()}</p>
                {inp.route && (
                  <p className="text-xs text-slate-300 mt-1">
                    ({inp.route.start_lat?.toFixed(3)}, {inp.route.start_lon?.toFixed(3)}) →
                    ({inp.route.end_lat?.toFixed(3)},   {inp.route.end_lon?.toFixed(3)})
                  </p>
                )}
                <p className="text-xs text-slate-300 mt-0.5">
                  Style: {inp.driving_style ?? '—'} · {inp.num_passengers ?? '—'} pax ·
                  AC {inp.ac_on ? 'on' : 'off'}
                  {inp.round_trip ? ' · round trip' : ''}
                  {scan.model_version ? ` · model ${scan.model_version}` : ''}
                </p>
              </div>

              <div className="text-right space-y-1">
                {topVerdict != null && (
                  <p className={`font-bold text-sm ${VERDICT_COLOR[topVerdict] ?? 'text-slate-200'}`}>
                    {topVerdict}
                  </p>
                )}
                {feasible != null && (
                  <p className="text-xs text-slate-300">{feasible} EV(s) suitable</p>
                )}
                {firstPred?.predicted_range && (
                  <>
                    <p className="text-rangeiq-100 font-bold text-sm">
                      {firstPred.predicted_range.p10}–{firstPred.predicted_range.p90} km
                    </p>
                    <p className="text-xs text-slate-300">median {firstPred.predicted_range.p50} km</p>
                  </>
                )}
                {hasShareableRecs && (
                  <Link
                    to={`/results/${scan.id}`}
                    className="inline-block text-xs text-rangeiq-100 hover:underline pt-1"
                  >
                    Open results →
                  </Link>
                )}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
