/**
 * RangeBand — Phase 5 accessible range visualisation.
 *
 * Shows p10/p50/p90 range quantiles, manufacturer claimed range, and a clearly
 * labelled required-distance marker without relying on colour alone.
 */
export default function RangeBand({ claimed, predicted, required }) {
  const max = Math.max(claimed, predicted.p90, required ?? 0, 1) * 1.1
  const pctNum = (v) => Math.min(Math.max((v / max) * 100, 0), 100)
  const pct = (v) => `${pctNum(v).toFixed(1)}%`

  let coverageStatus = null
  if (required != null) {
    if (predicted.p10 >= required) {
      coverageStatus = `✓ P10 covers required ${required} km`
    } else if (predicted.p50 >= required) {
      coverageStatus = `⚡ Only median P50 covers required ${required} km`
    } else {
      coverageStatus = `✗ Below required ${required} km`
    }
  }

  const accessibleSummary =
    `On a bad day about ${predicted.p10} km (P10), typical ${predicted.p50} km (P50), ` +
    `best case ${predicted.p90} km (P90); claimed ${claimed} km.` +
    (required != null ? ` Required distance: ${required} km. ${coverageStatus}.` : '')

  return (
    <div className="space-y-3" role="region" aria-label={`Range band summary: ${accessibleSummary}`}>
      <p className="sr-only">{accessibleSummary}</p>

      {/* Predicted band */}
      <div>
        <div className="flex flex-wrap justify-between gap-2 text-xs text-slate-300 mb-1">
          <span>Real-world range estimate</span>
          <span className="text-rangeiq-100 font-medium">{predicted.p50} km (median P50)</span>
        </div>

        {/* Required-distance marker explicit text label above track */}
        {required != null && (
          <div className="relative h-5 mb-1 text-[11px]" aria-hidden="true">
            <span
              className="absolute -translate-x-1/2 whitespace-nowrap px-1.5 py-0.5 rounded bg-amber-950/90 border border-amber-500/70 text-amber-200 font-medium"
              style={{ left: pct(required) }}
            >
              Req: {required} km ▼
            </span>
          </div>
        )}

        <div className="relative h-7 bg-slate-900 rounded-full overflow-hidden border border-slate-700/80">
          {/* p10–p90 band */}
          <div
            className="absolute top-0 bottom-0 bg-rangeiq-600/45 border-x border-rangeiq-500/70 rounded-full"
            style={{
              left: pct(predicted.p10),
              width: `${Math.max(((predicted.p90 - predicted.p10) / max) * 100, 1)}%`,
            }}
          />
          {/* p50 median line */}
          <div
            className="absolute top-0.5 bottom-0.5 w-1 bg-rangeiq-100 rounded"
            style={{ left: pct(predicted.p50) }}
          />
          {/* required marker line */}
          {required != null && (
            <div
              className="absolute top-0 bottom-0 w-0.5 border-l-2 border-dashed border-amber-300"
              style={{ left: pct(required) }}
            />
          )}
        </div>

        <div className="flex flex-wrap justify-between gap-2 text-xs text-slate-300 mt-1.5">
          <span>
            <strong>{predicted.p10} km</strong>{' '}
            <span className="text-slate-400">(bad day P10)</span>
          </span>
          <span>
            <strong>{predicted.p90} km</strong>{' '}
            <span className="text-slate-400">(optimistic P90)</span>
          </span>
        </div>
      </div>

      {/* Claimed bar */}
      <div>
        <div className="flex justify-between text-xs text-slate-300 mb-1">
          <span>Manufacturer claimed</span>
          <span className="text-amber-300 font-medium">{claimed} km</span>
        </div>
        <div className="relative h-3 bg-slate-900 rounded-full overflow-hidden border border-slate-700/80">
          <div
            className="absolute top-0 bottom-0 left-0 bg-amber-600/50 rounded-full"
            style={{ width: pct(claimed) }}
          />
        </div>
      </div>

      {required != null && (
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-300">
          <span>
            <span aria-hidden="true" className="font-mono text-amber-300 mr-1">┃</span>
            Required: <strong>{required} km</strong> (trip + reserve)
          </span>
          <span className="text-slate-200 font-medium">{coverageStatus}</span>
        </div>
      )}
    </div>
  )
}
