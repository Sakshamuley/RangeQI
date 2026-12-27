/**
 * SuitabilityCard — Scannable EV verdict card for ResultsPage.
 *
 * - Verdict first, detail second (rank, name, price, VerdictBadge)
 * - Plain language on the main face (no P10/P50/Wh/km)
 * - One primary fact per row: range band, charging cadence, monthly running cost vs petrol
 * - Badges: "Roughly equal" (tie), "Closest option", "Estimated route", "Assumed specs"
 * - Technical metrics, EnergyChart, and CarbonCallout live inside "See details"
 */
import { lazy, Suspense, useState } from 'react'
import RangeBand from './RangeBand'
import VerdictBadge from './VerdictBadge'
import CarbonCallout from './CarbonCallout'
import { ChartSkeleton } from './Skeletons'

const EnergyChart = lazy(() => import('./EnergyChart'))

const BODY_LABELS = {
  hatchback: 'Hatchback',
  sedan: 'Sedan',
  compact_suv: 'Compact SUV',
  suv: 'SUV',
  mpv: 'MPV',
}

function getChargingFrequencyText(rec, homeCharging) {
  const typicalRange = rec?.predicted_range?.p50
  const tripKm = rec?.carbon?.trip_distance_km
  if (!typicalRange || !tripKm || tripKm <= 0) {
    return homeCharging ? 'Plan to charge at home overnight' : 'Plan public top-ups near your route'
  }
  const tripsPerCharge = Math.max(0.5, (typicalRange * 0.8) / tripKm)
  if (tripsPerCharge < 1) {
    return 'Needs a mid-trip fast charge'
  }
  const rounded = Math.floor(tripsPerCharge)
  if (rounded <= 1) {
    return homeCharging ? 'Charge after every trip (overnight)' : 'Charge every day at a public charger'
  }
  return `About once every ${Math.min(rounded, 7)} trips`
}

function formatPrice(rec) {
  if (rec.ex_showroom_price_lakh != null) {
    return `₹${rec.ex_showroom_price_lakh} lakh${rec.price_date ? ` (${rec.price_date})` : ''}`
  }
  return 'Price not confirmed'
}

function summarizeDataQualityChips(routeDataQuality, evDataQuality) {
  const chips = []
  const routeReasons = routeDataQuality?.reasons ?? []
  for (const r of routeReasons) {
    const low = r.toLowerCase()
    if (low.includes('osrm') || low.includes('straight-line') || low.includes('route')) {
      chips.push('Fallback route')
    } else if (low.includes('elevation') || low.includes('flat')) {
      chips.push('Flat elevation')
    } else if (low.includes('weather') || low.includes('temperature') || low.includes('season')) {
      chips.push('Season-avg temp')
    } else if (low.includes('ml')) {
      chips.push('Physics fallback')
    } else {
      chips.push(r)
    }
  }
  const evReasons = evDataQuality?.reasons ?? []
  if (evReasons.length > 0) {
    const shortNames = evReasons.map((r) => {
      const low = r.toLowerCase()
      if (low.includes('drag') || low.includes('(cd)')) return 'Cd'
      if (low.includes('frontal')) return 'frontal area'
      if (low.includes('usable battery')) return 'usable battery'
      return r
    })
    chips.push(`Assumed specs (${shortNames.join(', ')})`)
  }
  return [...new Set(chips)]
}

export default function SuitabilityCard({
  rec,
  rank,
  required_km,
  homeCharging = true,
  showTieBadge = false,
  hasFallbacks = false,
  routeDataQuality = null,
  isSelected = false,
  disableCompare = false,
  onToggleCompare,
  electricityRate = 8,
  petrolPrice = 105,
  onChangeRates,
}) {
  const [expanded, setExpanded] = useState(false)

  const bodyLabel = BODY_LABELS[rec.body_type] ?? rec.body_type
  const dqChips = summarizeDataQualityChips(routeDataQuality, rec.data_quality)
  const needsOneChargeStop = rec.verdict_detail === 'needs_one_charge_stop'
  const chargingText = needsOneChargeStop
    ? 'Needs 1 full charge stop (estimate only)'
    : getChargingFrequencyText(rec, homeCharging)

  // Honest cost display using backend trip energy & trip distance if available
  const tripDist = rec.carbon?.trip_distance_km
  const evTripCost =
    rec.trip_energy_kwh != null ? rec.trip_energy_kwh * electricityRate : rec.trip_cost_inr
  const monthlyTrips = 22
  const monthlyEvCost = evTripCost != null ? Math.round(evTripCost * monthlyTrips) : null
  // Backend petrol_cost_inr uses ₹100/L at 15 km/L illustrative baseline; scale cleanly if user edits petrol price
  const petrolBaseTrip = rec.carbon?.petrol_cost_inr ?? (tripDist ? (tripDist / 15) * 100 : null)
  const scaledPetrolTrip = petrolBaseTrip != null ? (petrolBaseTrip / 100) * petrolPrice : null
  const monthlyPetrolCost = scaledPetrolTrip != null ? Math.round(scaledPetrolTrip * monthlyTrips) : null

  return (
    <article className="overflow-hidden rounded-card border border-line bg-surface">
      <div className="space-y-4 p-4 md:p-5">
        {/* Top row: Rank, Name, Price & Verdict */}
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2">
              {rank != null && (
                <span className="inline-flex h-6 min-w-[24px] items-center justify-center rounded-full bg-ground px-1.5 text-xs font-bold text-muted">
                  #{rank}
                </span>
              )}
              <h3 className="font-display text-lg font-bold text-ink md:text-xl">
                {rec.model_name}
              </h3>
              {rec.variant && (
                <span className="rounded-chip border border-line bg-ground px-2 py-0.5 text-xs font-medium text-muted">
                  {rec.variant}
                </span>
              )}
            </div>

            <p className="text-sm text-muted">
              <span className="font-medium text-ink">{formatPrice(rec)}</span>
              {bodyLabel ? ` · ${bodyLabel}` : ''}
            </p>

            {/* Trust & tie badges */}
            <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
              {rec.is_closest && (
                <span className="rounded-full border border-caution bg-caution-tint px-2.5 py-0.5 text-xs font-semibold text-caution-text">
                  Closest option
                </span>
              )}
              {showTieBadge && (
                <span className="rounded-full border border-line bg-ground px-2.5 py-0.5 text-xs font-medium text-ink">
                  Roughly equal
                </span>
              )}
              {hasFallbacks && (
                <span className="rounded-full border border-caution bg-caution-tint px-2.5 py-0.5 text-xs font-medium text-caution-text">
                  Estimated route
                </span>
              )}
              {rec.verified && (
                <span className="rounded-full border border-accent bg-accent-tint px-2.5 py-0.5 text-xs font-medium text-accent-deep">
                  Specs checked
                </span>
              )}
            </div>
          </div>

          <div className="flex flex-col items-start gap-1.5 sm:items-end shrink-0 self-start">
            <VerdictBadge verdict={rec.verdict} />
            {needsOneChargeStop && (
              <span className="inline-flex items-center rounded-full border border-caution bg-caution-tint px-2.5 py-0.5 text-xs font-semibold text-caution-text">
                1 charge stop
              </span>
            )}
          </div>
        </div>

        {/* Charge-stop honest note */}
        {needsOneChargeStop && (
          <p className="rounded-control border border-caution bg-caution-tint px-3.5 py-2 text-xs font-medium text-caution-text">
            Needs 1 full charge stop on a bad day to cover {required_km} km with your reserve (estimate only — charger locations are not checked).
          </p>
        )}

        {/* Data quality summary right near the verdict (no expansion required) */}
        <div
          aria-label="Data quality summary"
          className="flex flex-wrap items-center gap-1.5 text-xs text-muted"
        >
          <span className="font-medium text-ink">Data quality:</span>
          {dqChips.length > 0 ? (
            dqChips.map((chip) => (
              <span
                key={chip}
                className="rounded-chip border border-caution bg-caution-tint px-2 py-0.5 font-medium text-caution-text"
              >
                {chip}
              </span>
            ))
          ) : (
            <span className="rounded-chip border border-accent bg-accent-tint px-2 py-0.5 font-medium text-accent-deep">
              Live route &amp; published specs
            </span>
          )}
        </div>

        {/* Range uncertainty band */}
        <div className="border-t border-line/70 pt-4">
          <RangeBand
            claimed={rec.claimed_range_km}
            predicted={rec.predicted_range}
            required={required_km}
          />
        </div>

        {/* One primary fact per row */}
        <dl className="divide-y divide-line/70 rounded-control border border-line bg-ground text-sm">
          <div className="flex items-center justify-between gap-3 px-3.5 py-2.5">
            <dt className="text-muted">Charging frequency</dt>
            <dd className="text-right font-medium text-ink">{chargingText}</dd>
          </div>
          <div className="flex items-center justify-between gap-3 px-3.5 py-2.5">
            <dt className="text-muted">Est. monthly cost (22 trips)</dt>
            <dd className="text-right font-medium text-ink">
              {monthlyEvCost != null ? `₹${monthlyEvCost.toLocaleString('en-IN')}` : '—'}
              {monthlyPetrolCost != null && (
                <span className="text-muted"> vs ₹{monthlyPetrolCost.toLocaleString('en-IN')} petrol</span>
              )}
            </dd>
          </div>
        </dl>

        {/* Actions row */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button
            type="button"
            aria-expanded={expanded}
            onClick={() => setExpanded((v) => !v)}
            className="inline-flex min-h-[44px] items-center gap-1.5 rounded-control px-2 text-sm font-medium text-accent-deep transition hover:bg-accent-tint"
          >
            <span>{expanded ? 'Hide details' : 'See details'}</span>
            <svg
              viewBox="0 0 20 20"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              aria-hidden="true"
              className={`h-4 w-4 transition-transform ${expanded ? 'rotate-180' : ''}`}
            >
              <path strokeLinecap="round" strokeLinejoin="round" d="M5 7.5l5 5 5-5" />
            </svg>
          </button>

          {onToggleCompare && (
            <button
              type="button"
              disabled={disableCompare && !isSelected}
              onClick={() => onToggleCompare(rec.ev_model_id)}
              aria-pressed={isSelected}
              className={`inline-flex min-h-[44px] items-center justify-center rounded-control border px-4 text-sm font-medium transition ${
                isSelected
                  ? 'border-accent bg-accent text-white'
                  : 'border-line bg-surface text-ink hover:border-accent hover:bg-accent-tint hover:text-accent-deep disabled:cursor-not-allowed disabled:opacity-40'
              }`}
            >
              {isSelected ? '✓ In compare' : '+ Compare'}
            </button>
          )}
        </div>
      </div>

      {/* Progressive disclosure: technical numbers, energy chart & editable cost callout */}
      {expanded && (
        <div className="space-y-5 border-t border-line bg-ground/60 p-4 md:p-5">
          <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
            <div className="rounded-control border border-line bg-surface p-3">
              <p className="text-muted">Bad day (P10)</p>
              <p className="mt-0.5 font-display text-base font-bold text-ink">
                {rec.predicted_range.p10} km
              </p>
            </div>
            <div className="rounded-control border border-line bg-surface p-3">
              <p className="text-muted">Typical (P50)</p>
              <p className="mt-0.5 font-display text-base font-bold text-ink">
                {rec.predicted_range.p50} km
              </p>
            </div>
            <div className="rounded-control border border-line bg-surface p-3">
              <p className="text-muted">Energy per km</p>
              <p className="mt-0.5 font-display text-base font-bold text-ink">
                {rec.energy_wh_per_km != null ? `${Math.round(rec.energy_wh_per_km)} Wh/km` : '—'}
              </p>
            </div>
            <div className="rounded-control border border-line bg-surface p-3">
              <p className="text-muted">Worst-case buffer</p>
              <p className="mt-0.5 font-display text-base font-bold text-ink">
                {rec.range_margin_km >= 0 ? '+' : ''}
                {rec.range_margin_km} km
              </p>
            </div>
          </div>

          <div className="grid gap-4 md:grid-cols-2">
            <Suspense fallback={<ChartSkeleton />}>
              <EnergyChart breakdown={rec.energy_breakdown} />
            </Suspense>
            <CarbonCallout
              carbon={rec.carbon}
              tripEnergyKwh={rec.trip_energy_kwh}
              electricityRate={electricityRate}
              petrolPrice={petrolPrice}
              onChangeRates={onChangeRates}
            />
          </div>

          {(rec.data_quality?.note || rec.warnings?.length > 0) && (
            <div className="space-y-1 rounded-control border border-caution bg-caution-tint p-3.5 text-xs text-caution-text">
              <p className="font-semibold">Assumed data &amp; spec notes</p>
              {rec.data_quality?.note && <p>{rec.data_quality.note}</p>}
              {rec.warnings?.map((w, i) => (
                <p key={i}>• {w}</p>
              ))}
            </div>
          )}
        </div>
      )}
    </article>
  )
}
