/**
 * ResultsPage — Verdict-first decision screen for Indian EV buyers.
 *
 * - Shareable via /results/:scanId (fetches via GET /api/v1/scan/:scanId)
 * - Trip summary chip (route, distance, round trip, temperature)
 * - Honest upstream fallback banner ("Estimated route")
 * - Top 3 verdict cards first, then filters, full list, and side-by-side compare
 * - Sticky first column on mobile compare table + scroll hint + best-value highlight
 * - "No car fits your budget" state with one-tap widen budget control
 * - "Closest option" state when no EV is Comfortable
 * - WhatsApp / Email / Copy link sharing
 */
import { lazy, Suspense, useEffect, useMemo, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { getScan } from '../api/client'
import { formatApiError } from '../api/errors'
import SuitabilityCard from '../components/SuitabilityCard'
import VerdictBadge, { getPlainVerdict } from '../components/VerdictBadge'
import { ChartSkeleton, ResultsSkeleton } from '../components/Skeletons'
import {
  RANK_OPTIONS,
  getDefaultRankBy,
  getRankLabel,
  sortRecommendations,
} from '../lib/ranking'

const RouteMap = lazy(() => import('../components/RouteMap'))

function AlertIcon({ className = 'h-4 w-4' }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true" className={className}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M10 6.5v4.5m0 3h.01M8.6 3.5 2.4 14.2a1.6 1.6 0 0 0 1.4 2.4h12.4a1.6 1.6 0 0 0 1.4-2.4L11.4 3.5a1.6 1.6 0 0 0-2.8 0Z" />
    </svg>
  )
}

function WarningBanner({ warnings, dataQuality }) {
  const notices = [...(warnings ?? [])]
  if (dataQuality?.note && notices.length === 0 && dataQuality.level !== 'high') {
    notices.push(dataQuality.note)
  }
  if (!notices.length) return null

  return (
    <div
      role="status"
      className="space-y-1.5 rounded-card border border-caution bg-caution-tint p-4 text-sm text-caution-text"
    >
      <p className="flex items-center gap-2 font-semibold">
        <AlertIcon className="h-4 w-4 shrink-0" />
        <span>Some route data is estimated</span>
      </p>
      <ul className="space-y-1 pl-6 text-xs list-disc">
        {notices.map((w, i) => (
          <li key={i}>{w}</li>
        ))}
      </ul>
    </div>
  )
}

function TripSummaryChip({ data, originLabel, destLabel, hasFallbacks }) {
  const routeTitle =
    originLabel && destLabel
      ? `${originLabel} → ${destLabel}`
      : 'Your daily route'

  return (
    <div className="flex flex-wrap items-center gap-2 rounded-card border border-line bg-surface p-3.5 text-sm md:p-4">
      <span className="font-display font-semibold text-ink">{routeTitle}</span>
      <span className="text-line" aria-hidden="true">|</span>
      <span className="text-ink">
        <strong>{data.route_distance_km} km</strong> one-way
      </span>
      {data.round_trip && (
        <>
          <span className="text-line" aria-hidden="true">|</span>
          <span className="rounded-chip bg-ground px-2 py-0.5 text-xs font-medium text-ink">
            Round trip ({data.trip_distance_km} km)
          </span>
        </>
      )}
      {data.temperature_c != null && (
        <>
          <span className="text-line" aria-hidden="true">|</span>
          <span className="text-muted">{data.temperature_c}°C</span>
        </>
      )}
      <span className="text-line" aria-hidden="true">|</span>
      <span className="text-muted">
        Need <strong className="text-ink">{data.required_km} km</strong> incl. safety buffer
      </span>
      {hasFallbacks && (
        <span className="ml-auto rounded-full border border-caution bg-caution-tint px-2.5 py-0.5 text-xs font-semibold text-caution-text">
          Estimated route
        </span>
      )}
    </div>
  )
}

function ShareBar({ data, topPick }) {
  const [copied, setCopied] = useState(false)
  const shareUrl = typeof window !== 'undefined' ? window.location.href : ''
  const summaryText = topPick
    ? `RangeIQ check (${data.trip_distance_km} km${data.round_trip ? ' round trip' : ''}): ${topPick.model_name} is "${getPlainVerdict(topPick.verdict)}" (about ${topPick.predicted_range.p10} km on a bad day).`
    : `RangeIQ EV route check (${data.trip_distance_km} km).`

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(shareUrl)
      setCopied(true)
      setTimeout(() => setCopied(false), 2500)
    } catch {
      setCopied(false)
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <button
        type="button"
        onClick={handleCopy}
        className="inline-flex min-h-[44px] items-center justify-center rounded-control border border-line bg-surface px-3.5 text-sm font-medium text-ink transition hover:border-accent hover:bg-accent-tint hover:text-accent-deep"
      >
        {copied ? 'Link copied ✓' : 'Copy link'}
      </button>
      <a
        href={`https://wa.me/?text=${encodeURIComponent(`${summaryText} ${shareUrl}`)}`}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex min-h-[44px] items-center justify-center rounded-control border border-line bg-surface px-3.5 text-sm font-medium text-ink transition hover:border-accent hover:bg-accent-tint hover:text-accent-deep"
      >
        WhatsApp
      </a>
      <a
        href={`mailto:?subject=${encodeURIComponent('RangeIQ EV route check')}&body=${encodeURIComponent(`${summaryText}\n\nSee full breakdown: ${shareUrl}`)}`}
        className="inline-flex min-h-[44px] items-center justify-center rounded-control border border-line bg-surface px-3.5 text-sm font-medium text-ink transition hover:border-accent hover:bg-accent-tint hover:text-accent-deep"
      >
        Email
      </a>
    </div>
  )
}

function CompareTable({ selectedItems, onClear, electricityRate, petrolPrice }) {
  if (selectedItems.length < 2) return null

  const bestBadDay = Math.max(...selectedItems.map((e) => e.predicted_range.p10))
  const bestTypical = Math.max(...selectedItems.map((e) => e.predicted_range.p50))
  const pricedItems = selectedItems.filter((e) => e.ex_showroom_price_lakh != null)
  const lowestPrice = pricedItems.length
    ? Math.min(...pricedItems.map((e) => e.ex_showroom_price_lakh))
    : null
  const lowestEnergy = Math.min(...selectedItems.map((e) => e.trip_energy_kwh))

  const cellHighlight = (isBest) =>
    isBest ? 'bg-accent-tint/70 font-semibold text-accent-deep' : 'text-ink'

  return (
    <section
      aria-label="Side-by-side EV comparison"
      className="space-y-3 rounded-card border-2 border-accent bg-surface p-4 md:p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="font-display text-lg font-bold text-ink">
            Compare ({selectedItems.length} EVs)
          </h2>
          <p className="text-xs text-muted md:hidden">
            Swipe sideways to see all columns →
          </p>
        </div>
        <button
          type="button"
          onClick={onClear}
          className="inline-flex min-h-[44px] items-center rounded-control border border-line bg-ground px-3.5 text-sm font-medium text-ink transition hover:bg-line/40"
        >
          Clear compare
        </button>
      </div>

      <div className="overflow-x-auto rounded-control border border-line">
        <table className="w-full min-w-[460px] border-collapse text-left text-sm">
          <thead>
            <tr className="border-b border-line bg-ground">
              <th className="sticky left-0 z-10 border-r border-line bg-ground px-3 py-3 text-xs font-semibold uppercase tracking-wide text-muted">
                Detail
              </th>
              {selectedItems.map((ev) => (
                <th key={ev.ev_model_id} className="px-3 py-3 font-display text-sm font-bold text-ink">
                  {ev.model_name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            <tr>
              <th scope="row" className="sticky left-0 z-10 border-r border-line bg-surface px-3 py-3 text-xs font-medium text-muted">
                Verdict
              </th>
              {selectedItems.map((ev) => (
                <td key={ev.ev_model_id} className="px-3 py-3">
                  <VerdictBadge verdict={ev.verdict} size="sm" />
                </td>
              ))}
            </tr>
            <tr>
              <th scope="row" className="sticky left-0 z-10 border-r border-line bg-surface px-3 py-3 text-xs font-medium text-muted">
                Bad-day range
              </th>
              {selectedItems.map((ev) => (
                <td
                  key={ev.ev_model_id}
                  className={`px-3 py-3 ${cellHighlight(ev.predicted_range.p10 === bestBadDay)}`}
                >
                  {ev.predicted_range.p10} km
                  {ev.predicted_range.p10 === bestBadDay && <span className="ml-1 text-xs">★</span>}
                </td>
              ))}
            </tr>
            <tr>
              <th scope="row" className="sticky left-0 z-10 border-r border-line bg-surface px-3 py-3 text-xs font-medium text-muted">
                Typical range
              </th>
              {selectedItems.map((ev) => (
                <td
                  key={ev.ev_model_id}
                  className={`px-3 py-3 ${cellHighlight(ev.predicted_range.p50 === bestTypical)}`}
                >
                  {ev.predicted_range.p50} km
                </td>
              ))}
            </tr>
            <tr>
              <th scope="row" className="sticky left-0 z-10 border-r border-line bg-surface px-3 py-3 text-xs font-medium text-muted">
                Est. price
              </th>
              {selectedItems.map((ev) => {
                const isBest = lowestPrice != null && ev.ex_showroom_price_lakh === lowestPrice
                return (
                  <td key={ev.ev_model_id} className={`px-3 py-3 ${cellHighlight(isBest)}`}>
                    {ev.ex_showroom_price_lakh != null ? `₹${ev.ex_showroom_price_lakh} lakh` : 'Not confirmed'}
                  </td>
                )
              })}
            </tr>
            <tr>
              <th scope="row" className="sticky left-0 z-10 border-r border-line bg-surface px-3 py-3 text-xs font-medium text-muted">
                Monthly cost (22 trips)
              </th>
              {selectedItems.map((ev) => {
                const isBest = ev.trip_energy_kwh === lowestEnergy
                const monthly = Math.round(ev.trip_energy_kwh * electricityRate * 22)
                return (
                  <td key={ev.ev_model_id} className={`px-3 py-3 ${cellHighlight(isBest)}`}>
                    ₹{monthly.toLocaleString('en-IN')}
                  </td>
                )
              })}
            </tr>
            <tr>
              <th scope="row" className="sticky left-0 z-10 border-r border-line bg-surface px-3 py-3 text-xs font-medium text-muted">
                Lab claim
              </th>
              {selectedItems.map((ev) => (
                <td key={ev.ev_model_id} className="px-3 py-3 text-muted">
                  {ev.claimed_range_km} km
                </td>
              ))}
            </tr>
            <tr>
              <th scope="row" className="sticky left-0 z-10 border-r border-line bg-surface px-3 py-3 text-xs font-medium text-muted">
                Spec certainty
              </th>
              {selectedItems.map((ev) => (
                <td key={ev.ev_model_id} className="px-3 py-3 text-xs capitalize text-ink">
                  {ev.data_quality?.level === 'high' ? 'Checked' : 'Some assumed'}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
      <p className="text-xs text-muted">
        Monthly cost assumes ₹{electricityRate}/unit electricity (petrol comparison uses ₹{petrolPrice}/L).
        Highlighted cells mark the strongest option in each row.
      </p>
    </section>
  )
}

export default function ResultsPage() {
  const { scanId } = useParams()
  const location = useLocation()
  const navResult = location.state?.result
  const originLabel = location.state?.originLabel
  const destLabel = location.state?.destLabel
  const homeCharging = location.state?.homeCharging ?? true
  const navMatched = Boolean(navResult && (!scanId || String(navResult.scan_id) === String(scanId)))

  const [fetchedData, setFetchedData] = useState(null)
  const [loading, setLoading] = useState(Boolean(scanId && !navMatched))
  const [error, setError] = useState('')

  // Editable cost assumptions (shared across all cards & compare view)
  const [electricityRate, setElectricityRate] = useState(8)
  const [petrolPrice, setPetrolPrice] = useState(105)

  // Filters, unified ranking & compare
  const [verdictFilter, setVerdictFilter] = useState('All')
  const [maxPrice, setMaxPrice] = useState('')
  const [searchQuery, setSearchQuery] = useState('')
  const [rankByOverride, setRankByOverride] = useState(null)
  const [compareIds, setCompareIds] = useState([])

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
        setError(formatApiError(err, 'Could not load these saved results.'))
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => { active = false }
  }, [scanId, navMatched])

  const data = navMatched ? navResult : fetchedData
  const isLoading = !navMatched && Boolean(scanId) && loading
  const recommendations = useMemo(() => data?.recommendations ?? [], [data])
  const hasPublishedPrice = useMemo(
    () => recommendations.some((r) => r.ex_showroom_price_lakh != null),
    [recommendations]
  )
  const defaultRankBy = useMemo(
    () => data?.rank_by ?? getDefaultRankBy(recommendations),
    [data?.rank_by, recommendations]
  )
  const rankBy = rankByOverride ?? defaultRankBy

  const rankedAll = useMemo(
    () => sortRecommendations(recommendations, rankBy),
    [recommendations, rankBy]
  )

  const filteredAndSorted = useMemo(() => {
    return rankedAll.filter((r) => {
      if (verdictFilter !== 'All' && r.verdict !== verdictFilter) return false
      if (searchQuery.trim() && !r.model_name.toLowerCase().includes(searchQuery.trim().toLowerCase())) {
        return false
      }
      if (maxPrice !== '') {
        const cap = parseFloat(maxPrice)
        if (!Number.isNaN(cap)) {
          if (r.ex_showroom_price_lakh == null || r.ex_showroom_price_lakh > cap) return false
        }
      }
      return true
    })
  }, [rankedAll, verdictFilter, searchQuery, maxPrice])

  if (isLoading) return <ResultsSkeleton />

  if (error) {
    return (
      <div className="mx-auto max-w-lg space-y-4 py-10">
        <div
          role="alert"
          aria-live="assertive"
          className="flex items-start gap-2.5 rounded-card border border-danger bg-danger-tint p-5 text-sm font-medium text-danger-text"
        >
          <AlertIcon className="mt-0.5 h-5 w-5 shrink-0" />
          <span>{error}</span>
        </div>
        <Link
          to="/"
          className="inline-flex min-h-[44px] items-center rounded-control bg-accent px-5 text-sm font-semibold text-white hover:bg-accent-deep"
        >
          Start a new route check
        </Link>
      </div>
    )
  }

  if (!data) {
    return (
      <section className="mx-auto max-w-md rounded-modal border border-line bg-surface p-8 text-center">
        <h1 className="font-display text-2xl font-bold text-ink">No route checked yet</h1>
        <p className="mt-2 text-sm text-muted">
          Enter your daily route to see which EVs can comfortably make the trip.
        </p>
        <Link
          to="/"
          className="mt-6 inline-flex min-h-[44px] items-center justify-center rounded-control bg-accent px-5 text-sm font-semibold text-white hover:bg-accent-deep"
        >
          Plan my route
        </Link>
      </section>
    )
  }

  const {
    fallback_warnings = [],
    data_quality,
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

  const handleRatesChange = ({ electricity, petrol }) => {
    if (electricity != null) setElectricityRate(electricity)
    if (petrol != null) setPetrolPrice(petrol)
  }

  const compareItems = rankedAll.filter((r) => compareIds.includes(r.ev_model_id))
  const top3 = rankedAll.slice(0, 3)
  const restItems = filteredAndSorted

  const renderCard = (r, rank) => (
    <SuitabilityCard
      key={r.ev_model_id}
      rec={r}
      rank={rank}
      required_km={required_km}
      homeCharging={homeCharging}
      showTieBadge={hasTieBadge(r)}
      hasFallbacks={hasFallbacks}
      isSelected={compareIds.includes(r.ev_model_id)}
      disableCompare={compareIds.length >= 3}
      onToggleCompare={toggleCompare}
      electricityRate={electricityRate}
      petrolPrice={petrolPrice}
      onChangeRates={handleRatesChange}
    />
  )

  return (
    <div className="space-y-6 md:space-y-8">
      {/* Page header */}
      <header className="space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="font-display text-2xl font-bold text-ink md:text-3xl">
              Your route verdict
            </h1>
            <p className="mt-1 text-sm text-muted md:text-base">
              <strong className="text-accent-deep">{feasible_count} comfortable</strong>
              {' · '}
              <strong className="text-caution-text">{marginal_count} tight</strong>
              {' · '}
              {recommendations.length} EV{recommendations.length !== 1 ? 's' : ''} checked
            </p>
          </div>
          <Link
            to="/"
            className="inline-flex min-h-[44px] items-center rounded-control border border-line bg-surface px-4 text-sm font-medium text-ink transition hover:border-accent hover:bg-accent-tint hover:text-accent-deep"
          >
            ← Change route
          </Link>
        </div>

        <TripSummaryChip
          data={data}
          originLabel={originLabel}
          destLabel={destLabel}
          hasFallbacks={hasFallbacks}
        />

        <ShareBar data={data} topPick={top3[0]} />
      </header>

      {/* Honest warnings */}
      <WarningBanner warnings={fallback_warnings} dataQuality={data_quality} />

      {/* No EV comfortably fits state */}
      {feasible_count === 0 && recommendations.length > 0 && (
        <div className="flex items-start gap-2.5 rounded-card border border-caution bg-caution-tint p-4 text-sm text-caution-text">
          <AlertIcon className="mt-0.5 h-5 w-5 shrink-0" />
          <p>
            <strong>No EV fits comfortably on a bad day</strong> for {required_km} km.
            The closest options are marked below — you may need a planned fast charge on this route.
          </p>
        </div>
      )}

      {/* No car fits your budget (empty recommendations) */}
      {recommendations.length === 0 && (
        <section className="rounded-modal border border-line bg-surface p-6 text-center md:p-8">
          <h2 className="font-display text-xl font-bold text-ink">
            No EVs fit your budget filter
          </h2>
          <p className="mx-auto mt-2 max-w-md text-sm text-muted">
            Your budget or body-type filter excluded every EV we track (note: EVs without confirmed prices are also excluded when a price filter is set).
          </p>
          <Link
            to="/"
            className="mt-5 inline-flex min-h-[44px] items-center justify-center rounded-control bg-accent px-5 text-sm font-semibold text-white hover:bg-accent-deep"
          >
            Widen your budget
          </Link>
        </section>
      )}

      {/* Top 3 verdict cards first */}
      {top3.length > 0 && (
        <section aria-label="Top picks" className="space-y-4">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <h2 className="font-display text-lg font-bold text-ink md:text-xl">
                Top {top3.length} {top3.length === 1 ? 'pick' : 'picks'} for your route
              </h2>
              <p className="text-xs text-muted">
                Ranked by: <strong className="text-ink">{getRankLabel(rankBy)}</strong>
              </p>
            </div>
            <div className="w-full sm:w-auto sm:min-w-[260px]">
              <label htmlFor="rank-results" className="mb-1 block text-xs font-medium text-muted">
                Rank EVs by
              </label>
              <select
                id="rank-results"
                value={rankBy}
                onChange={(e) => setRankByOverride(e.target.value)}
                className="min-h-[44px] w-full rounded-control border border-line bg-surface px-3 text-sm text-ink focus:border-accent"
              >
                {RANK_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
          {rankBy === 'price' && !hasPublishedPrice && (
            <p className="rounded-control border border-caution bg-caution-tint px-3.5 py-2 text-xs font-medium text-caution-text">
              Ex-showroom prices aren&apos;t confirmed yet for these EVs, so ties fall back to lowest energy used.
            </p>
          )}
          <div className="grid grid-cols-1 gap-4">
            {top3.map((rec, idx) => renderCard(rec, idx + 1))}
          </div>
        </section>
      )}

      {/* Route map reassurance */}
      {(waypoints.length > 0 || route_profile.length > 0) && (
        <Suspense fallback={<ChartSkeleton />}>
          <RouteMap
            waypoints={waypoints}
            profile={route_profile}
            isEstimated={hasFallbacks}
          />
        </Suspense>
      )}

      {/* Side-by-side compare */}
      <CompareTable
        selectedItems={compareItems}
        onClear={() => setCompareIds([])}
        electricityRate={electricityRate}
        petrolPrice={petrolPrice}
      />

      {/* Filter toolbar (ranking lives in one single control above Top picks) */}
      {recommendations.length > 0 && (
        <section
          aria-label="Filter EVs"
          className="space-y-3 rounded-card border border-line bg-surface p-4"
        >
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor="filter-verdict" className="mb-1 block text-xs font-medium text-muted">
                Show verdict
              </label>
              <select
                id="filter-verdict"
                value={verdictFilter}
                onChange={(e) => setVerdictFilter(e.target.value)}
                className="min-h-[44px] w-full rounded-control border border-line bg-surface px-3 text-sm text-ink focus:border-accent"
              >
                <option value="All">All EVs</option>
                <option value="Suitable">Comfortable</option>
                <option value="Marginal">Tight</option>
                <option value="Not suitable">Won&apos;t make it</option>
              </select>
            </div>
            <div>
              <label htmlFor="filter-search" className="mb-1 block text-xs font-medium text-muted">
                Search car name
              </label>
              <input
                id="filter-search"
                type="text"
                placeholder="e.g. Nexon"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="min-h-[44px] w-full rounded-control border border-line bg-surface px-3 text-sm text-ink placeholder:text-muted/70 focus:border-accent"
              />
            </div>
            <div>
              <label htmlFor="filter-max-price" className="mb-1 block text-xs font-medium text-muted">
                Max price (₹ lakh)
              </label>
              <input
                id="filter-max-price"
                type="number"
                inputMode="decimal"
                min={0}
                step={1}
                placeholder="Any"
                value={maxPrice}
                onChange={(e) => setMaxPrice(e.target.value)}
                className="min-h-[44px] w-full rounded-control border border-line bg-surface px-3 text-sm text-ink placeholder:text-muted/70 focus:border-accent"
              />
            </div>
          </div>

          {compareIds.length === 1 && (
            <p className="text-xs font-medium text-accent-deep">
              Pick 1 or 2 more EVs to compare side by side.
            </p>
          )}
        </section>
      )}

      {/* Full filtered list */}
      {recommendations.length > 0 && (
        <section aria-label="All EVs checked" className="space-y-4">
          <h2 className="font-display text-lg font-bold text-ink">
            All EVs ({restItems.length})
          </h2>

          {restItems.length === 0 ? (
            <div className="space-y-3 rounded-card border border-line bg-surface p-6 text-center">
              <p className="text-sm text-muted">
                No EVs match your current filters (max price or search term).
              </p>
              <div className="flex flex-wrap justify-center gap-2">
                {maxPrice !== '' && (
                  <button
                    type="button"
                    onClick={() => setMaxPrice(String((parseFloat(maxPrice) || 10) + 5))}
                    className="inline-flex min-h-[44px] items-center rounded-control bg-accent px-4 text-sm font-semibold text-white hover:bg-accent-deep"
                  >
                    Widen budget by ₹5 lakh
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => {
                    setVerdictFilter('All')
                    setMaxPrice('')
                    setSearchQuery('')
                  }}
                  className="inline-flex min-h-[44px] items-center rounded-control border border-line bg-ground px-4 text-sm font-medium text-ink hover:bg-line/40"
                >
                  Clear filters
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-4">
              {restItems.map((rec, idx) => renderCard(rec, idx + 1))}
            </div>
          )}
        </section>
      )}

      {/* Honest footer disclaimer */}
      <footer className="space-y-1 rounded-card border border-line bg-surface p-4 text-xs leading-relaxed text-muted">
        <p>
          Range bands show bad-day to best-day estimates using our road model calibrated on 16 journalist road tests.
          See{' '}
          <Link to="/about#accuracy" className="font-medium text-accent-deep underline underline-offset-2">
            Our accuracy
          </Link>{' '}
          for how often real drives fall inside the band and known limitations.
        </p>
        <p>
          Monthly costs assume 22 trips, ₹{electricityRate}/unit home electricity, and ₹{petrolPrice}/L petrol (editable inside &ldquo;See details&rdquo; on any card).
        </p>
      </footer>
    </div>
  )
}
