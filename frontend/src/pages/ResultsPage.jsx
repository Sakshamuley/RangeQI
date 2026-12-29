/**
 * ResultsPage — Verdict-first decision screen for Indian EV buyers.
 *
 * - Shareable via /results/:scanId (fetches via GET /api/v1/scan/:scanId)
 * - Modular subcomponents: ResultsHeader, CompareTable, ResultsFilters, SuitabilityCard
 * - One unified "Rank EVs by" control driving both Top picks and the full list
 * - Honest upstream fallback warnings, "no car fits your budget", and "closest option" states
 */
import { lazy, Suspense, useEffect, useMemo, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { getScan } from '../api/client'
import { formatApiError } from '../api/errors'
import CompareTable from '../components/CompareTable'
import { AlertIcon } from '../components/Icons'
import ResultsFilters from '../components/ResultsFilters'
import { ESTIMATE_DISCLAIMER } from '../lib/disclaimers'
import { ShareBar, TripSummaryChip, WarningBanner } from '../components/ResultsHeader'
import SuitabilityCard from '../components/SuitabilityCard'
import { ChartSkeleton, ResultsSkeleton } from '../components/Skeletons'
import {
  RANK_OPTIONS,
  getDefaultRankBy,
  getRankLabel,
  sortRecommendations,
} from '../lib/ranking'

const RouteMap = lazy(() => import('../components/RouteMap'))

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

  const estimateOnlyCount = recommendations.filter((r) => r.verdict === 'Estimate only').length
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

  const renderCard = (r, rank) => (
    <SuitabilityCard
      key={r.ev_model_id}
      rec={r}
      rank={rank}
      required_km={required_km}
      homeCharging={homeCharging}
      showTieBadge={hasTieBadge(r)}
      hasFallbacks={hasFallbacks}
      routeDataQuality={data_quality}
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
      <header className="space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h1 className="font-display text-2xl font-bold text-ink md:text-3xl">
              Your route verdict
            </h1>
            <p className="mt-1 text-sm text-muted md:text-base">
              {estimateOnlyCount > 0 ? (
                <strong className="text-caution-text">{estimateOnlyCount} estimate only</strong>
              ) : (
                <strong className="text-accent-deep">{feasible_count} comfortable</strong>
              )}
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

      <WarningBanner warnings={fallback_warnings} dataQuality={data_quality} />

      {feasible_count === 0 && estimateOnlyCount === 0 && recommendations.length > 0 && (
        <div className="flex items-start gap-2.5 rounded-card border border-caution bg-caution-tint p-4 text-sm text-caution-text">
          <AlertIcon className="mt-0.5 h-5 w-5 shrink-0" />
          <p>
            <strong>No EV fits comfortably on a bad day</strong> for {required_km} km.
            The closest options are marked below — you may need a planned fast charge on this route.
          </p>
        </div>
      )}

      {estimateOnlyCount > 0 && (
        <div className="flex items-start gap-2.5 rounded-card border border-caution bg-caution-tint p-4 text-sm text-caution-text">
          <AlertIcon className="mt-0.5 h-5 w-5 shrink-0" />
          <p>
            <strong>Estimate only — route or elevation data was unavailable.</strong>{' '}
            These results are not confirmed Comfortable verdicts until live route and elevation data load.
          </p>
        </div>
      )}

      {recommendations.length === 0 && (() => {
        const seatWarning = fallback_warnings.find((w) => /seat/i.test(w))
        return (
          <section className="rounded-modal border border-line bg-surface p-6 text-center md:p-8">
            <h2 className="font-display text-xl font-bold text-ink">
              {seatWarning ? 'No EVs have enough seats' : 'No EVs fit your budget filter'}
            </h2>
            <p className="mx-auto mt-2 max-w-md text-sm text-muted">
              {seatWarning
                ? seatWarning
                : 'Your budget or body-type filter excluded every EV we track (note: EVs without confirmed prices are also excluded when a price filter is set).'}
            </p>
            <Link
              to="/"
              className="mt-5 inline-flex min-h-[44px] items-center justify-center rounded-control bg-accent px-5 text-sm font-semibold text-white hover:bg-accent-deep"
            >
              {seatWarning ? 'Adjust passengers' : 'Widen your budget'}
            </Link>
          </section>
        )
      })()}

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

      {(waypoints.length > 0 || route_profile.length > 0) && (
        <Suspense fallback={<ChartSkeleton />}>
          <RouteMap
            waypoints={waypoints}
            profile={route_profile}
            isEstimated={hasFallbacks}
          />
        </Suspense>
      )}

      <CompareTable
        selectedItems={compareItems}
        onClear={() => setCompareIds([])}
        electricityRate={electricityRate}
        petrolPrice={petrolPrice}
      />

      {recommendations.length > 0 && (
        <ResultsFilters
          verdictFilter={verdictFilter}
          onVerdictFilterChange={setVerdictFilter}
          searchQuery={searchQuery}
          onSearchQueryChange={setSearchQuery}
          maxPrice={maxPrice}
          onMaxPriceChange={setMaxPrice}
          compareCount={compareIds.length}
        />
      )}

      {recommendations.length > 0 && (
        <section aria-label="All EVs checked" className="space-y-4">
          <h2 className="font-display text-lg font-bold text-ink">
            All EVs ({filteredAndSorted.length})
          </h2>

          {filteredAndSorted.length === 0 ? (
            <div className="space-y-3 rounded-card border border-line bg-surface p-6 text-center">
              <p className="text-sm text-muted">
                {maxPrice !== '' && !hasPublishedPrice
                  ? "Ex-showroom prices aren't confirmed yet for any of these EVs, so the price filter can't run."
                  : 'No EVs match your current filters (max price or search term).'}
              </p>
              <div className="flex flex-wrap justify-center gap-2">
                {maxPrice !== '' && hasPublishedPrice && (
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
              {filteredAndSorted.map((rec, idx) => renderCard(rec, idx + 1))}
            </div>
          )}
        </section>
      )}

      <footer className="space-y-1 rounded-card border border-line bg-surface p-4 text-xs leading-relaxed text-muted">
        <p>
          {ESTIMATE_DISCLAIMER}{' '}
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
