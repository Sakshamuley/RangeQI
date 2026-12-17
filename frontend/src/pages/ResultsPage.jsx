/**
 * ResultsPage — Phase 5
 *
 * - Shareable via /results/:scanId (fetches via GET /api/v1/scan/:scanId when opened in a fresh tab)
 * - No sessionStorage reliance
 * - Top-3 summary cards
 * - Sort & filter (verdict, max price, search)
 * - Side-by-side compare table for 2–3 EVs
 * - Prominent "Estimated route" label near verdict when upstream fallbacks were used
 * - Plain-language band explanation ("On a bad day about X km...")
 * - Assumption warnings & data_quality per EV
 * - Lazy-loaded RouteMap and EnergyChart components
 */
import { lazy, Suspense, useEffect, useMemo, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { getScan } from '../api/client'
import { formatApiError } from '../api/errors'
import RangeBand from '../components/RangeBand'
import CarbonCallout from '../components/CarbonCallout'
import VerdictBadge from '../components/VerdictBadge'
import { ChartSkeleton, ResultsSkeleton } from '../components/Skeletons'

const EnergyChart = lazy(() => import('../components/EnergyChart'))
const RouteMap    = lazy(() => import('../components/RouteMap'))

const VERDICT_ORDER = { Suitable: 0, Marginal: 1, 'Not suitable': 2 }

const RANK_LABELS = {
  margin: 'Conservative P10 margin',
  energy: 'Trip energy (Suitable EVs)',
  price:  'Ex-showroom price (Suitable EVs)',
}

const QUALITY_BADGE_STYLES = {
  high:   'bg-emerald-950/70 border-emerald-600/60 text-emerald-200',
  medium: 'bg-amber-950/70 border-amber-500/60 text-amber-200',
  low:    'bg-amber-950/80 border-amber-500/80 text-amber-100',
}

function WarningBanner({ warnings }) {
  if (!warnings?.length) return null
  return (
    <div className="bg-amber-950/50 border border-amber-500/50 rounded-lg p-4 text-sm text-amber-100 space-y-1">
      <p className="font-medium text-amber-200">⚠ Data-quality notices</p>
      {warnings.map((w, i) => <p key={i} className="text-xs">{w}</p>)}
    </div>
  )
}

function MetaBar({ data, hasFallbacks }) {
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-2 text-xs text-slate-300 items-center">
      <span>🛣 Route: <strong className="text-white">{data.route_distance_km} km</strong></span>
      {data.round_trip && <span>🔄 Round trip: <strong className="text-white">{data.trip_distance_km} km</strong></span>}
      <span>🌡 {data.temperature_c}°C</span>
      <span>⬆ {data.elevation_gain_m} m gain</span>
      <span>⬇ {data.elevation_loss_m} m loss</span>
      <span>🎯 Required: <strong className="text-white">{data.required_km} km</strong></span>
      <span className="text-slate-300">Scan #{data.scan_id}</span>
      {hasFallbacks && (
        <span className="px-2 py-0.5 rounded-full bg-amber-950/80 border border-amber-500/60 text-amber-200 font-medium">
          Estimated route (fallbacks used)
        </span>
      )}
    </div>
  )
}

function TopThreeSummary({ items, hasFallbacks }) {
  if (!items?.length) return null
  const top3 = items.slice(0, 3)
  return (
    <section aria-label="Top 3 EV summary" className="space-y-3">
      <h3 className="text-sm font-semibold uppercase tracking-wide text-slate-300">
        Top {top3.length} Summary
      </h3>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        {top3.map((rec, idx) => (
          <div
            key={rec.ev_model_id}
            className="bg-slate-800/70 border border-slate-700 rounded-xl p-4 space-y-2"
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <span className="text-xs text-slate-300 font-mono">#{idx + 1}</span>
                <h4 className="font-semibold text-base text-white">{rec.model_name}</h4>
              </div>
              <VerdictBadge verdict={rec.verdict} />
            </div>
            {hasFallbacks && (
              <p className="text-[11px] text-amber-200 font-medium">Estimated route</p>
            )}
            <p className="text-xs text-slate-200">
              On a bad day about <strong>{rec.predicted_range.p10} km</strong> (typical {rec.predicted_range.p50} km)
            </p>
            <div className="flex flex-wrap justify-between text-xs text-slate-300 pt-1 border-t border-slate-700/70">
              <span>P10 margin: {rec.range_margin_km >= 0 ? '+' : ''}{rec.range_margin_km} km</span>
              <span>{rec.trip_energy_kwh} kWh</span>
              <span>{rec.ex_showroom_price_lakh != null ? `₹${rec.ex_showroom_price_lakh}L` : 'Price N/A'}</span>
            </div>
          </div>
        ))}
      </div>
    </section>
  )
}

function CompareTable({ selectedItems, onClear }) {
  if (selectedItems.length < 2) return null
  return (
    <section
      aria-label="Side-by-side EV comparison"
      className="bg-slate-800/80 border border-rangeiq-600/60 rounded-xl p-4 sm:p-5 space-y-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-base font-semibold text-white">
          Side-by-Side Compare ({selectedItems.length} EVs)
        </h3>
        <button
          type="button"
          onClick={onClear}
          className="text-xs px-2.5 py-1 rounded bg-slate-700 hover:bg-slate-600 text-slate-200"
        >
          Clear comparison
        </button>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-xs text-left">
          <thead>
            <tr className="border-b border-slate-700 text-slate-300">
              <th className="py-2 pr-4">Metric</th>
              {selectedItems.map((ev) => (
                <th key={ev.ev_model_id} className="py-2 pr-4 text-white font-semibold">
                  {ev.model_name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800 text-slate-200">
            <tr>
              <td className="py-2 pr-4 text-slate-300">Verdict</td>
              {selectedItems.map((ev) => (
                <td key={ev.ev_model_id} className="py-2 pr-4">
                  <VerdictBadge verdict={ev.verdict} />
                </td>
              ))}
            </tr>
            <tr>
              <td className="py-2 pr-4 text-slate-300">Bad day / Typical / Best (P10 / P50 / P90)</td>
              {selectedItems.map((ev) => (
                <td key={ev.ev_model_id} className="py-2 pr-4">
                  {ev.predicted_range.p10} / {ev.predicted_range.p50} / {ev.predicted_range.p90} km
                </td>
              ))}
            </tr>
            <tr>
              <td className="py-2 pr-4 text-slate-300">P10 Margin</td>
              {selectedItems.map((ev) => (
                <td key={ev.ev_model_id} className="py-2 pr-4">
                  {ev.range_margin_km >= 0 ? '+' : ''}{ev.range_margin_km} km ({ev.range_margin_pct}%)
                </td>
              ))}
            </tr>
            <tr>
              <td className="py-2 pr-4 text-slate-300">Trip Energy</td>
              {selectedItems.map((ev) => (
                <td key={ev.ev_model_id} className="py-2 pr-4">{ev.trip_energy_kwh} kWh</td>
              ))}
            </tr>
            <tr>
              <td className="py-2 pr-4 text-slate-300">Ex-showroom Price</td>
              {selectedItems.map((ev) => (
                <td key={ev.ev_model_id} className="py-2 pr-4">
                  {ev.ex_showroom_price_lakh != null ? `₹${ev.ex_showroom_price_lakh}L` : 'Unpublished'}
                </td>
              ))}
            </tr>
            <tr>
              <td className="py-2 pr-4 text-slate-300">Claimed Range</td>
              {selectedItems.map((ev) => (
                <td key={ev.ev_model_id} className="py-2 pr-4">
                  {ev.claimed_range_km} km ({ev.claimed_cycle})
                </td>
              ))}
            </tr>
            <tr>
              <td className="py-2 pr-4 text-slate-300">Spec Confidence</td>
              {selectedItems.map((ev) => (
                <td key={ev.ev_model_id} className="py-2 pr-4 capitalize">
                  {ev.data_quality?.level ?? '—'}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  )
}

function EVCard({
  rec,
  required_km,
  showTieBadge,
  hasFallbacks,
  isSelected,
  disableCompare,
  onToggleCompare,
}) {
  const [expanded, setExpanded] = useState(false)

  const marginColor = rec.verdict === 'Suitable'
    ? 'text-emerald-300'
    : rec.verdict === 'Marginal'
    ? 'text-amber-300'
    : 'text-red-300'

  return (
    <div className="bg-slate-800/60 border border-slate-700 rounded-xl overflow-hidden">
      <div className="p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3 mb-4">
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <h3 className="font-semibold text-lg text-white">{rec.model_name}</h3>
              {rec.variant && <span className="text-xs bg-slate-700 rounded px-2 py-0.5 text-slate-200">{rec.variant}</span>}
              <span className="text-xs bg-slate-700 rounded px-2 py-0.5 text-slate-200 capitalize">{rec.body_type}</span>
              {rec.verified && (
                <span className="text-xs bg-emerald-950/70 border border-emerald-600/60 rounded px-2 py-0.5 text-emerald-200">
                  Verified specs
                </span>
              )}
              {showTieBadge && (
                <span className="text-xs bg-indigo-950/80 border border-indigo-600/60 rounded px-2 py-0.5 text-indigo-200">
                  Roughly equal · Group #{rec.tie_group + 1}
                </span>
              )}
              {rec.is_closest && (
                <span className="text-xs bg-amber-950/80 border border-amber-500/60 rounded px-2 py-0.5 text-amber-200">
                  Closest option
                </span>
              )}
            </div>
            <p className="text-xs text-slate-300 mt-1">
              {rec.claimed_range_km} km claimed ({rec.claimed_cycle})
              {rec.ex_showroom_price_lakh != null
                ? ` · ₹${rec.ex_showroom_price_lakh}L${rec.price_date ? ` (${rec.price_date})` : ''}`
                : rec.price_assumed
                ? ' · price unpublished'
                : ''}
            </p>
          </div>

          <div className="flex flex-col items-end gap-1.5">
            <div className="flex items-center gap-2 flex-wrap justify-end">
              {hasFallbacks && (
                <span className="text-xs px-2 py-0.5 rounded-full bg-amber-950/80 border border-amber-500/60 text-amber-200 font-medium">
                  Estimated route
                </span>
              )}
              <VerdictBadge verdict={rec.verdict} />
            </div>
            {rec.data_quality && (
              <span className={`text-[11px] px-2 py-0.5 rounded border ${QUALITY_BADGE_STYLES[rec.data_quality.level] || QUALITY_BADGE_STYLES.medium}`}>
                Spec confidence: {rec.data_quality.level}
              </span>
            )}
          </div>
        </div>

        {/* Plain-language band explanation */}
        <p className="text-sm text-slate-200 bg-slate-900/60 border border-slate-700/80 rounded-lg px-3 py-2 mb-4">
          On a bad day about <strong>{rec.predicted_range.p10} km</strong>; typical day about{' '}
          <strong>{rec.predicted_range.p50} km</strong>; best case about{' '}
          <strong>{rec.predicted_range.p90} km</strong>.
        </p>

        <RangeBand
          claimed={rec.claimed_range_km}
          predicted={rec.predicted_range}
          required={required_km}
        />

        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-300">
          <div className="flex flex-wrap gap-x-5 gap-y-1">
            <span className={marginColor} title="M = (R10 - Dr) / Dr">
              P10 margin: {rec.range_margin_km >= 0 ? '+' : ''}{rec.range_margin_km} km ({rec.range_margin_pct >= 0 ? '+' : ''}{rec.range_margin_pct}%)
            </span>
            {rec.p50_margin_km != null && (
              <span>
                P50 margin: {rec.p50_margin_km >= 0 ? '+' : ''}{rec.p50_margin_km} km
                {rec.p50_margin_pct != null ? ` (${rec.p50_margin_pct >= 0 ? '+' : ''}${rec.p50_margin_pct}%)` : ''}
              </span>
            )}
            <span>Trip energy: {rec.trip_energy_kwh} kWh</span>
            <span>Est. cost: ₹{rec.trip_cost_inr} <span className="text-slate-400">(illustrative)</span></span>
          </div>

          <button
            type="button"
            disabled={disableCompare && !isSelected}
            onClick={() => onToggleCompare(rec.ev_model_id)}
            aria-pressed={isSelected}
            className={`px-2.5 py-1 rounded border text-xs transition ${
              isSelected
                ? 'bg-rangeiq-600 border-rangeiq-500 text-white font-medium'
                : 'bg-slate-900 border-slate-600 text-slate-200 hover:bg-slate-700 disabled:opacity-40'
            }`}
          >
            {isSelected ? '✓ In compare' : '+ Compare'}
          </button>
        </div>

        {rec.data_quality?.note && (
          <p className="mt-2 text-xs text-slate-300">{rec.data_quality.note}</p>
        )}

        {rec.warnings?.length > 0 && (
          <div className="mt-2 text-xs text-amber-200 space-y-0.5">
            {rec.warnings.map((w, i) => <p key={i}>⚠ {w}</p>)}
          </div>
        )}
      </div>

      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded((v) => !v)}
        className="w-full px-5 py-2.5 text-xs text-slate-300 hover:text-white border-t border-slate-700 text-left hover:bg-slate-700/30 transition"
      >
        {expanded ? '▲ Hide energy breakdown & CO₂' : '▼ Show energy breakdown & CO₂'}
      </button>

      {expanded && (
        <div className="p-4 sm:p-5 border-t border-slate-700 grid md:grid-cols-2 gap-4">
          <Suspense fallback={<ChartSkeleton />}>
            <EnergyChart breakdown={rec.energy_breakdown} />
          </Suspense>
          <CarbonCallout carbon={rec.carbon} />
        </div>
      )}
    </div>
  )
}

export default function ResultsPage() {
  const { scanId } = useParams()
  const location = useLocation()
  const navResult = location.state?.result
  const navMatched = Boolean(navResult && (!scanId || String(navResult.scan_id) === String(scanId)))

  const [fetchedData, setFetchedData] = useState(null)
  const [loading, setLoading] = useState(Boolean(scanId && !navMatched))
  const [error, setError]     = useState('')

  // Controls
  const [verdictFilter, setVerdictFilter] = useState('All')
  const [maxPrice, setMaxPrice]           = useState('')
  const [searchQuery, setSearchQuery]     = useState('')
  const [sortBy, setSortBy]               = useState('default')
  const [compareIds, setCompareIds]       = useState([])

  useEffect(() => {
    if (navMatched || !scanId) return undefined

    let active = true
    Promise.resolve().then(() => {
      if (active) {
        setLoading(true)
        setError('')
      }
    })
    getScan(scanId)
      .then((scan) => {
        if (!active) return
        const out = scan?.output || {}
        if (!Array.isArray(out.recommendations)) {
          setError('Saved scan does not contain full recommendation results.')
          return
        }
        setFetchedData({
          ...out,
          scan_id: out.scan_id ?? scan.id,
          round_trip: out.round_trip ?? scan.input?.round_trip ?? false,
        })
      })
      .catch((err) => {
        if (!active) return
        setError(formatApiError(err, 'Could not load saved scan.'))
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => { active = false }
  }, [scanId, navMatched])

  const data = navMatched ? navResult : fetchedData
  const isLoading = !navMatched && Boolean(scanId) && loading
  const recommendations = useMemo(() => data?.recommendations ?? [], [data])

  const filteredAndSorted = useMemo(() => {
    let list = recommendations.filter((r) => {
      if (verdictFilter !== 'All' && r.verdict !== verdictFilter) return false
      if (searchQuery.trim() && !r.model_name.toLowerCase().includes(searchQuery.trim().toLowerCase())) return false
      if (maxPrice !== '') {
        const cap = parseFloat(maxPrice)
        if (!Number.isNaN(cap)) {
          if (r.ex_showroom_price_lakh == null || r.ex_showroom_price_lakh > cap) return false
        }
      }
      return true
    })

    if (sortBy === 'margin') {
      list = [...list].sort((a, b) => (VERDICT_ORDER[a.verdict] - VERDICT_ORDER[b.verdict]) || (b.range_margin_km - a.range_margin_km))
    } else if (sortBy === 'energy') {
      list = [...list].sort((a, b) => (VERDICT_ORDER[a.verdict] - VERDICT_ORDER[b.verdict]) || (a.trip_energy_kwh - b.trip_energy_kwh))
    } else if (sortBy === 'price') {
      list = [...list].sort((a, b) => {
        const t = VERDICT_ORDER[a.verdict] - VERDICT_ORDER[b.verdict]
        if (t !== 0) return t
        const pa = a.ex_showroom_price_lakh ?? Number.POSITIVE_INFINITY
        const pb = b.ex_showroom_price_lakh ?? Number.POSITIVE_INFINITY
        return pa - pb
      })
    }
    return list
  }, [recommendations, verdictFilter, searchQuery, maxPrice, sortBy])

  if (isLoading) {
    return <ResultsSkeleton />
  }

  if (error) {
    return (
      <div className="max-w-xl mx-auto py-12 space-y-4">
        <div role="alert" aria-live="assertive" className="bg-red-950/60 border border-red-500/60 rounded-xl p-5 text-red-200 text-sm">
          {error}
        </div>
        <Link to="/" className="inline-block text-sm text-rangeiq-100 hover:underline">
          ← Start a new search
        </Link>
      </div>
    )
  }

  if (!data) {
    return (
      <div className="text-center py-16 space-y-3">
        <p className="text-slate-300">No results selected. Run a route search to get a shareable results link.</p>
        <Link to="/" className="inline-block text-rangeiq-100 hover:underline">← Start a new search</Link>
      </div>
    )
  }

  const {
    fallback_warnings = [],
    data_quality,
    rank_by = 'margin',
    feasible_count = 0,
    marginal_count = 0,
    required_km,
    route_profile = [],
    waypoints = [],
  } = data

  const hasFallbacks = Boolean(
    fallback_warnings.length > 0 || (data_quality && data_quality.level !== 'high')
  )

  const tieCounts = {}
  for (const r of recommendations) {
    if (r.tie_group != null) tieCounts[r.tie_group] = (tieCounts[r.tie_group] ?? 0) + 1
  }
  const hasTieBadge = (rec) => rec.tie_group != null && tieCounts[rec.tie_group] > 1

  const toggleCompare = (evId) => {
    setCompareIds((prev) => {
      if (prev.includes(evId)) return prev.filter((id) => id !== evId)
      if (prev.length >= 3) return prev
      return [...prev, evId]
    })
  }
  const compareItems = recommendations.filter((r) => compareIds.includes(r.ev_model_id))

  const suitable    = filteredAndSorted.filter((r) => r.verdict === 'Suitable')
  const marginal    = filteredAndSorted.filter((r) => r.verdict === 'Marginal')
  const notSuitable = filteredAndSorted.filter((r) => r.verdict === 'Not suitable')

  return (
    <div className="space-y-7">
      {/* Page header */}
      <div className="flex flex-wrap justify-between items-start gap-4">
        <div>
          <h2 className="text-2xl sm:text-3xl font-bold text-white">EV Suitability Results</h2>
          <p className="text-slate-300 text-sm mt-1">
            {feasible_count} suitable, {marginal_count} marginal of {recommendations.length} EV{recommendations.length !== 1 ? 's' : ''} evaluated
            {' · '}Ranked by: <strong className="text-white">{RANK_LABELS[rank_by] || rank_by}</strong>
          </p>
        </div>
        <Link to="/" className="text-sm text-rangeiq-100 hover:underline">← New search</Link>
      </div>

      <MetaBar data={data} hasFallbacks={hasFallbacks} />

      {data_quality && (
        <div className={`rounded-lg px-4 py-3 border text-xs ${QUALITY_BADGE_STYLES[data_quality.level] || QUALITY_BADGE_STYLES.medium}`}>
          <strong className="uppercase tracking-wide mr-2">Route data confidence: {data_quality.level}</strong>
          <span>{data_quality.note}</span>
        </div>
      )}

      <WarningBanner warnings={fallback_warnings} />

      {feasible_count === 0 && recommendations.length > 0 && (
        <div className="bg-amber-950/40 border border-amber-500/60 rounded-lg px-4 py-3 text-xs text-amber-100">
          No EV is <strong>Suitable</strong> for this trip (worst-case P10 range &lt; {required_km} km).
          The three closest options by range margin are marked below.
        </div>
      )}

      {/* Top 3 Summary */}
      <TopThreeSummary items={recommendations} hasFallbacks={hasFallbacks} />

      {/* Lazy-loaded route map & elevation */}
      {(waypoints.length > 0 || route_profile.length > 0) && (
        <Suspense fallback={<ChartSkeleton />}>
          <RouteMap waypoints={waypoints} profile={route_profile} />
        </Suspense>
      )}

      {/* Side-by-side compare */}
      <CompareTable selectedItems={compareItems} onClear={() => setCompareIds([])} />

      {/* Filter & Sort toolbar */}
      <section aria-label="Filter and sort results" className="bg-slate-800/60 border border-slate-700 rounded-xl p-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
          <div>
            <label htmlFor="filter-verdict" className="block text-slate-300 mb-1">Verdict filter</label>
            <select
              id="filter-verdict"
              value={verdictFilter}
              onChange={(e) => setVerdictFilter(e.target.value)}
              className="w-full bg-slate-900 border border-slate-600 rounded-lg px-2.5 py-2 text-slate-100"
            >
              <option value="All">All verdicts</option>
              <option value="Suitable">Suitable</option>
              <option value="Marginal">Marginal</option>
              <option value="Not suitable">Not suitable</option>
            </select>
          </div>
          <div>
            <label htmlFor="filter-search" className="block text-slate-300 mb-1">Search model</label>
            <input
              id="filter-search"
              type="text"
              placeholder="e.g. Nexon"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full bg-slate-900 border border-slate-600 rounded-lg px-2.5 py-2 text-slate-100 placeholder:text-slate-400"
            />
          </div>
          <div>
            <label htmlFor="filter-max-price" className="block text-slate-300 mb-1">Max price (₹ lakh)</label>
            <input
              id="filter-max-price"
              type="number"
              min={0}
              step={1}
              placeholder="Any"
              value={maxPrice}
              onChange={(e) => setMaxPrice(e.target.value)}
              className="w-full bg-slate-900 border border-slate-600 rounded-lg px-2.5 py-2 text-slate-100"
            />
          </div>
          <div>
            <label htmlFor="sort-results" className="block text-slate-300 mb-1">Sort order</label>
            <select
              id="sort-results"
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value)}
              className="w-full bg-slate-900 border border-slate-600 rounded-lg px-2.5 py-2 text-slate-100"
            >
              <option value="default">Backend ranking</option>
              <option value="margin">P10 margin (high → low)</option>
              <option value="energy">Trip energy (low → high)</option>
              <option value="price">Price (low → high)</option>
            </select>
          </div>
        </div>
        {compareIds.length === 1 && (
          <p className="text-xs text-slate-300 mt-2">
            Select 1–2 more EVs to compare side by side.
          </p>
        )}
      </section>

      {/* ML disclosure */}
      <div className="bg-slate-900/70 border border-slate-700 rounded-lg px-4 py-3 text-xs text-slate-300">
        <strong className="text-white">How range bands are computed:</strong>{' '}
        The ML layer is a fast emulator and uncertainty estimator of the physics model, trained
        on simulated data. P10 = conservative (bad day), P50 = expected median, P90 = optimistic.
        Accuracy against reality is judged only by road-test metrics — see the{' '}
        <Link to="/about" className="text-rangeiq-100 hover:underline">Methodology</Link> page.
      </div>

      {/* Verdict groups */}
      {suitable.length > 0 && (
        <section className="space-y-4">
          <h3 className="text-lg font-semibold text-emerald-300">✓ Suitable ({suitable.length})</h3>
          {suitable.map((r) => (
            <EVCard
              key={r.ev_model_id}
              rec={r}
              required_km={required_km}
              showTieBadge={hasTieBadge(r)}
              hasFallbacks={hasFallbacks}
              isSelected={compareIds.includes(r.ev_model_id)}
              disableCompare={compareIds.length >= 3}
              onToggleCompare={toggleCompare}
            />
          ))}
        </section>
      )}

      {marginal.length > 0 && (
        <section className="space-y-4">
          <h3 className="text-lg font-semibold text-amber-300">⚡ Marginal ({marginal.length})</h3>
          <p className="text-xs text-slate-300">
            Expected range covers the trip, but worst-case estimate does not.
          </p>
          {marginal.map((r) => (
            <EVCard
              key={r.ev_model_id}
              rec={r}
              required_km={required_km}
              showTieBadge={hasTieBadge(r)}
              hasFallbacks={hasFallbacks}
              isSelected={compareIds.includes(r.ev_model_id)}
              disableCompare={compareIds.length >= 3}
              onToggleCompare={toggleCompare}
            />
          ))}
        </section>
      )}

      {notSuitable.length > 0 && (
        <section className="space-y-4">
          <h3 className="text-lg font-semibold text-red-300">✗ Not suitable ({notSuitable.length})</h3>
          <p className="text-xs text-slate-300">
            Median range estimate does not cover the required distance.
          </p>
          {notSuitable.map((r) => (
            <EVCard
              key={r.ev_model_id}
              rec={r}
              required_km={required_km}
              showTieBadge={hasTieBadge(r)}
              hasFallbacks={hasFallbacks}
              isSelected={compareIds.includes(r.ev_model_id)}
              disableCompare={compareIds.length >= 3}
              onToggleCompare={toggleCompare}
            />
          ))}
        </section>
      )}

      {filteredAndSorted.length === 0 && (
        <div className="text-center py-8 text-slate-300 text-sm">
          <p>No EVs match the current filters.</p>
        </div>
      )}

      <div className="bg-slate-800/40 rounded-lg p-4 text-xs text-slate-300 space-y-1">
        <p>Range shown as P10–P90 uncertainty band (bad day → best case). P50 is the median estimate.</p>
        <p>Manufacturer claimed range shown for contrast — real-world is typically lower.</p>
        <p>Cost and CO₂ figures are illustrative. Electricity: ₹8/kWh (assumed). Grid: 0.72 kg CO₂/kWh (CEA 2022).</p>
      </div>
    </div>
  )
}
