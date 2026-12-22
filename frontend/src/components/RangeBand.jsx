/**
 * RangeBand — Honest uncertainty visualization.
 *
 * - Min–max band (bad day → best case) with subtle hatch pattern so it reads without colour
 * - Dashed marker for the trip distance + safety buffer
 * - Plain sentence first: "On a bad day about X km"
 * - Screen-reader summary with complete numbers
 * - Keeps "P10/P50/P90" off the main bar; technical labels live inside "See details"
 */
export default function RangeBand({ claimed, predicted, required }) {
  const max = Math.max(claimed || 0, predicted.p90 || 0, required || 0, 1) * 1.12
  const pctNum = (v) => Math.min(Math.max((v / max) * 100, 0), 100)
  const pct = (v) => `${pctNum(v).toFixed(1)}%`

  const markerLeft = required != null ? Math.min(Math.max(pctNum(required), 10), 90) : 0

  let coverageText = null
  let coverageClass = 'text-muted'
  if (required != null) {
    if (predicted.p10 >= required) {
      coverageText = `Covers ${required} km even on a bad day`
      coverageClass = 'text-accent-deep'
    } else if (predicted.p50 >= required) {
      coverageText = `Covers ${required} km on a typical day, but not a bad day`
      coverageClass = 'text-caution-text'
    } else {
      coverageText = `Falls short of ${required} km on a typical day`
      coverageClass = 'text-danger-text'
    }
  }

  const accessibleSummary =
    `On a bad day about ${predicted.p10} km, typical day about ${predicted.p50} km, ` +
    `best case about ${predicted.p90} km; manufacturer claimed ${claimed} km.` +
    (required != null ? ` Distance needed including safety buffer: ${required} km. ${coverageText}.` : '')

  return (
    <div
      className="space-y-3"
      role="region"
      aria-label={`Range estimate: ${accessibleSummary}`}
    >
      <p className="sr-only">{accessibleSummary}</p>

      {/* Plain-language lead sentence */}
      <p className="text-sm text-ink">
        On a bad day about{' '}
        <strong className="font-semibold text-ink">{predicted.p10} km</strong>
        <span className="text-muted"> (up to {predicted.p90} km on an easy day)</span>
      </p>

      {/* Real-world band track */}
      <div>
        {required != null && (
          <div className="relative mb-1.5 h-6" aria-hidden="true">
            <span
              className="absolute -translate-x-1/2 whitespace-nowrap rounded-chip border border-ink bg-surface px-2 py-0.5 text-[11px] font-semibold text-ink"
              style={{ left: `${markerLeft}%` }}
            >
              Need {required} km ↓
            </span>
          </div>
        )}

        <div className="relative h-8 overflow-hidden rounded-full border border-line bg-ground">
          {/* Hatched min-max band for colour-blind readability */}
          <div
            className="absolute bottom-0 top-0 rounded-full border-x-2 border-accent"
            style={{
              left: pct(predicted.p10),
              width: `${Math.max(((predicted.p90 - predicted.p10) / max) * 100, 2)}%`,
              backgroundImage:
                'repeating-linear-gradient(135deg, rgba(14,122,95,0.22) 0px, rgba(14,122,95,0.22) 5px, rgba(14,122,95,0.10) 5px, rgba(14,122,95,0.10) 10px)',
            }}
          />

          {/* Typical day median marker */}
          <div
            className="absolute bottom-0.5 top-0.5 w-1 -translate-x-1/2 rounded bg-accent-deep"
            style={{ left: pct(predicted.p50) }}
          />

          {/* Dashed trip requirement marker */}
          {required != null && (
            <div
              className="absolute bottom-0 top-0 w-0 border-l-2 border-dashed border-ink"
              style={{ left: pct(required) }}
            />
          )}
        </div>

        <div className="mt-1.5 flex flex-wrap justify-between gap-2 text-xs text-muted">
          <span>
            <strong className="font-semibold text-ink">{predicted.p10} km</strong> bad day
          </span>
          <span>
            <strong className="font-semibold text-accent-deep">{predicted.p50} km</strong> typical
          </span>
          <span>
            <strong className="font-semibold text-ink">{predicted.p90} km</strong> best day
          </span>
        </div>
      </div>

      {/* Manufacturer claimed bar (muted contrast so it doesn't dominate reality) */}
      <div className="space-y-1">
        <div className="flex justify-between text-xs text-muted">
          <span>Manufacturer lab claim (often optimistic)</span>
          <span className="font-medium text-ink">{claimed} km</span>
        </div>
        <div className="relative h-2.5 overflow-hidden rounded-full border border-line bg-ground">
          <div
            className="absolute bottom-0 left-0 top-0 rounded-full border-r border-caution bg-caution-tint"
            style={{ width: pct(claimed) }}
          />
        </div>
      </div>

      {coverageText && (
        <p className={`text-xs font-medium ${coverageClass}`}>{coverageText}</p>
      )}
    </div>
  )
}
