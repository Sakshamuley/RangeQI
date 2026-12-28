/**
 * InputPage — Landing hero + route form
 *
 * - Calm, light-theme mobile-first layout designed for first-time Indian EV buyers
 * - Hero with tagline, one-line promise, and three plain-language trust points
 * - Modular GeocodeInput (keyboard-navigable autocomplete) and FineTuneSection
 * - Auto-geocode on submit if user didn't click Find
 * - Pre-submit inline validation (icon + text, never colour alone)
 * - Optional lazy-loaded PickOnMap coordinate picker
 * - Navigates to /results/:scanId on success
 */
import { lazy, Suspense, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { geocode, getEVModels, getEVModelsWithMeta, recommend } from '../api/client'
import { formatApiError } from '../api/errors'
import FineTuneSection from '../components/FineTuneSection'
import GeocodeInput from '../components/GeocodeInput'
import { AlertIcon, CheckIcon, MapPinIcon } from '../components/Icons'
import { ChartSkeleton } from '../components/Skeletons'

const PickOnMap = lazy(() => import('../components/PickOnMap'))

const BODY_TYPES = [
  { value: '', label: 'Any body type' },
  { value: 'hatchback', label: 'Hatchback' },
  { value: 'sedan', label: 'Sedan' },
  { value: 'compact_suv', label: 'Compact SUV' },
  { value: 'suv', label: 'SUV' },
  { value: 'mpv', label: 'MPV' },
]

export default function InputPage() {
  const navigate = useNavigate()

  // Route & location state
  const [origin, setOrigin] = useState(null)
  const [dest, setDest] = useState(null)
  const [originQuery, setOriginQuery] = useState('')
  const [destQuery, setDestQuery] = useState('')
  const [roundTrip, setRoundTrip] = useState(false)
  const [showMapPicker, setShowMapPicker] = useState(false)

  // Budget, body type & charging preference
  const [bodyType, setBodyType] = useState('')
  const [priceMin, setPriceMin] = useState('')
  const [priceMax, setPriceMax] = useState('')
  const [homeCharging, setHomeCharging] = useState(true)
  const [priceStats, setPriceStats] = useState(null)
  const [priceFilterExcludedNull, setPriceFilterExcludedNull] = useState(0)

  // Progressive disclosure ("Fine-tune")
  const [showFineTune, setShowFineTune] = useState(false)
  const [drivingStyle, setDrivingStyle] = useState('normal')
  const [numPassengers, setNumPassengers] = useState(1)
  const [luggageKg, setLuggageKg] = useState(0)
  const [acOn, setAcOn] = useState(true)
  const [reservePct, setReservePct] = useState(10)
  const [windKmh, setWindKmh] = useState('')

  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    getEVModels()
      .then((models) => {
        if (!active || !Array.isArray(models)) return
        const nullPriceCount = models.filter((m) => m.ex_showroom_price_lakh == null).length
        setPriceStats({ total: models.length, nullPriceCount })
      })
      .catch(() => {})
    return () => { active = false }
  }, [])

  useEffect(() => {
    const pMin = priceMin !== '' ? parseFloat(priceMin) : null
    const pMax = priceMax !== '' ? parseFloat(priceMax) : null
    const hasValidPriceFilter =
      (pMin != null && !Number.isNaN(pMin) && pMin >= 0) ||
      (pMax != null && !Number.isNaN(pMax) && pMax >= 0)
    if (!hasValidPriceFilter || (pMin != null && pMax != null && pMin > pMax)) {
      return undefined
    }
    let active = true
    const timer = setTimeout(() => {
      const params = {}
      if (bodyType) params.body_type = bodyType
      if (pMin != null && !Number.isNaN(pMin) && pMin >= 0) params.price_min = pMin
      if (pMax != null && !Number.isNaN(pMax) && pMax >= 0) params.price_max = pMax
      getEVModelsWithMeta(params)
        .then(({ excludedNullCount }) => {
          if (active) setPriceFilterExcludedNull(excludedNullCount)
        })
        .catch(() => {
          if (active) setPriceFilterExcludedNull(0)
        })
    }, 250)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [bodyType, priceMin, priceMax])

  const parsedPriceMin = priceMin !== '' ? parseFloat(priceMin) : null
  const parsedPriceMax = priceMax !== '' ? parseFloat(priceMax) : null
  const hasValidPriceRange =
    ((parsedPriceMin != null && !Number.isNaN(parsedPriceMin) && parsedPriceMin >= 0) ||
      (parsedPriceMax != null && !Number.isNaN(parsedPriceMax) && parsedPriceMax >= 0)) &&
    !(parsedPriceMin != null && parsedPriceMax != null && parsedPriceMin > parsedPriceMax)
  const activeExcludedNull = hasValidPriceRange ? priceFilterExcludedNull : 0

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError('')

    const cleanOrigin = originQuery.trim()
    const cleanDest = destQuery.trim()

    if (!cleanOrigin && !origin?.lat) {
      setError('Please enter an origin location (or pick it on the map).')
      return
    }
    if (!cleanDest && !dest?.lat) {
      setError('Please enter a destination location (or pick it on the map).')
      return
    }
    if (cleanOrigin && cleanDest && cleanOrigin.toLowerCase() === cleanDest.toLowerCase()) {
      setError('Origin and destination cannot be the same place.')
      return
    }

    const pMin = priceMin !== '' ? parseFloat(priceMin) : null
    const pMax = priceMax !== '' ? parseFloat(priceMax) : null
    if (pMin != null && pMin < 0) {
      setError('Minimum price cannot be negative.')
      return
    }
    if (pMax != null && pMax < 0) {
      setError('Maximum price cannot be negative.')
      return
    }
    if (pMin != null && pMax != null && pMin > pMax) {
      setError('Min price cannot be greater than max price.')
      return
    }

    setLoading(true)
    try {
      let resolvedOrigin = origin
      let resolvedDest = dest

      if (!resolvedOrigin?.lat) {
        const g = await geocode(cleanOrigin)
        resolvedOrigin = { place: cleanOrigin, lat: g.lat, lon: g.lon }
        setOrigin(resolvedOrigin)
      }
      if (!resolvedDest?.lat) {
        const g = await geocode(cleanDest)
        resolvedDest = { place: cleanDest, lat: g.lat, lon: g.lon }
        setDest(resolvedDest)
      }

      const nearSame =
        Math.abs(resolvedOrigin.lat - resolvedDest.lat) < 0.001 &&
        Math.abs(resolvedOrigin.lon - resolvedDest.lon) < 0.001
      if (nearSame) {
        setError('Origin and destination resolve to the same location.')
        setLoading(false)
        return
      }

      const payload = {
        route: {
          start_lat: resolvedOrigin.lat,
          start_lon: resolvedOrigin.lon,
          end_lat: resolvedDest.lat,
          end_lon: resolvedDest.lon,
        },
        driving_style: drivingStyle,
        num_passengers: numPassengers,
        luggage_kg: luggageKg,
        ac_on: acOn,
        round_trip: roundTrip,
        reserve_pct: reservePct,
      }
      if (bodyType) payload.body_type = bodyType
      if (pMin != null) payload.price_min_lakh = pMin
      if (pMax != null) payload.price_max_lakh = pMax
      if (windKmh !== '' && !Number.isNaN(Number(windKmh)) && Number(windKmh) >= 0) {
        payload.wind_speed_mps = Number(windKmh) / 3.6
      }

      const result = await recommend(payload)
      navigate(`/results/${result.scan_id}`, {
        state: {
          result,
          originLabel: resolvedOrigin.place,
          destLabel: resolvedDest.place,
          homeCharging,
        },
      })
    } catch (err) {
      setError(formatApiError(err, 'Could not check your route right now. Please try again.'))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6 md:space-y-8">
      {/* Hero */}
      <header className="space-y-4">
        <h1 className="font-display text-3xl font-bold leading-tight text-ink md:text-4xl">
          Will this EV actually make your daily route?
        </h1>
        <p className="text-base leading-relaxed text-muted md:text-lg">
          Enter your regular drive and get a straight answer —{' '}
          <span className="font-medium text-ink">Comfortable</span>,{' '}
          <span className="font-medium text-ink">Tight</span>, or{' '}
          <span className="font-medium text-ink">Won&apos;t make it</span>{' '}
          — for every EV we track.
        </p>

        <ul className="grid grid-cols-1 gap-2 pt-1 text-sm text-muted sm:grid-cols-3">
          {[
            'Real-world range bands, not lab claims',
            'Accounts for hills, traffic, AC & heat',
            'Private — no account or login needed',
          ].map((point) => (
            <li
              key={point}
              className="flex items-start gap-2 rounded-control border border-line bg-surface px-3 py-2.5"
            >
              <span className="mt-0.5 inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-accent-tint text-accent-deep">
                <CheckIcon className="h-3.5 w-3.5" />
              </span>
              <span>{point}</span>
            </li>
          ))}
        </ul>
      </header>

      <form onSubmit={handleSubmit} noValidate className="space-y-5">
        {/* Step 1: Your route */}
        <section className="space-y-4 rounded-card border border-line bg-surface p-4 md:p-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="font-display text-lg font-semibold text-ink">Your daily route</h2>
              <p className="text-xs text-muted">Type an area or city — we&apos;ll look up the road distance.</p>
            </div>
            <button
              type="button"
              onClick={() => setShowMapPicker((v) => !v)}
              aria-expanded={showMapPicker}
              className="inline-flex min-h-[44px] items-center gap-1.5 rounded-control border border-line bg-ground px-3 text-sm font-medium text-accent-deep transition hover:border-accent hover:bg-accent-tint"
            >
              <MapPinIcon className="h-4 w-4" />
              <span>{showMapPicker ? 'Hide map' : 'Pick on map'}</span>
            </button>
          </div>

          <GeocodeInput
            id="origin-input"
            label="From"
            value={origin}
            query={originQuery}
            onQueryChange={setOriginQuery}
            onChange={setOrigin}
            placeholder="e.g. Baner, Pune"
          />
          <GeocodeInput
            id="dest-input"
            label="To"
            value={dest}
            query={destQuery}
            onQueryChange={setDestQuery}
            onChange={setDest}
            placeholder="e.g. Hinjewadi, Pune"
          />

          <label
            htmlFor="round-trip-checkbox"
            className="flex min-h-[44px] cursor-pointer items-center gap-3 rounded-control border border-line bg-ground px-3.5 py-2 text-sm font-medium text-ink"
          >
            <input
              id="round-trip-checkbox"
              type="checkbox"
              checked={roundTrip}
              onChange={(e) => setRoundTrip(e.target.checked)}
              className="h-5 w-5 shrink-0 rounded accent-accent"
            />
            <span>Include the return trip (round trip)</span>
          </label>

          {showMapPicker && (
            <Suspense fallback={<ChartSkeleton />}>
              <PickOnMap
                origin={origin}
                dest={dest}
                onPickOrigin={(loc) => {
                  setOrigin(loc)
                  setOriginQuery(loc.place)
                }}
                onPickDest={(loc) => {
                  setDest(loc)
                  setDestQuery(loc.place)
                }}
                onClose={() => setShowMapPicker(false)}
              />
            </Suspense>
          )}
        </section>

        {/* Step 2: Budget & preferences */}
        <section className="space-y-4 rounded-card border border-line bg-surface p-4 md:p-6">
          <h2 className="font-display text-lg font-semibold text-ink">
            Budget &amp; preferences{' '}
            <span className="font-sans text-sm font-normal text-muted">(optional)</span>
          </h2>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="min-price-input" className="mb-1.5 block text-sm font-medium text-ink">
                Min price (₹ lakh)
              </label>
              <input
                id="min-price-input"
                type="number"
                inputMode="decimal"
                min={0}
                step={0.5}
                placeholder="No min"
                value={priceMin}
                onChange={(e) => setPriceMin(e.target.value)}
                className="min-h-[48px] w-full rounded-control border border-line bg-surface px-3.5 text-base text-ink placeholder:text-muted focus:border-accent"
              />
            </div>
            <div>
              <label htmlFor="max-price-input" className="mb-1.5 block text-sm font-medium text-ink">
                Max price (₹ lakh)
              </label>
              <input
                id="max-price-input"
                type="number"
                inputMode="decimal"
                min={0}
                step={0.5}
                placeholder="No max"
                value={priceMax}
                onChange={(e) => setPriceMax(e.target.value)}
                className="min-h-[48px] w-full rounded-control border border-line bg-surface px-3.5 text-base text-ink placeholder:text-muted focus:border-accent"
              />
            </div>
          </div>

          {activeExcludedNull > 0 ? (
            <div
              role="status"
              className="flex items-start gap-2 rounded-control border border-caution bg-caution-tint px-3.5 py-2.5 text-xs font-medium text-caution-text"
            >
              <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
              <p>
                {activeExcludedNull} EV(s) excluded from this price filter because ex-showroom price is not yet published.
              </p>
            </div>
          ) : (
            priceStats && priceStats.nullPriceCount > 0 && (
              <div className="flex items-start gap-2 rounded-control border border-caution bg-caution-tint px-3.5 py-2.5 text-xs font-medium text-caution-text">
                <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
                <p>
                  {priceStats.nullPriceCount === priceStats.total
                    ? `Note: ex-showroom prices for all ${priceStats.total} EVs are currently unpublished in our database. Price filters will be skipped with a warning and all EVs shown as "Price not confirmed".`
                    : `Note: ex-showroom prices are unpublished for ${priceStats.nullPriceCount} of ${priceStats.total} EVs in our database. Price filters exclude EVs without a published price and show a warning.`}
                </p>
              </div>
            )
          )}

          <div>
            <label htmlFor="body-type-select" className="mb-1.5 block text-sm font-medium text-ink">
              Body type
            </label>
            <select
              id="body-type-select"
              value={bodyType}
              onChange={(e) => setBodyType(e.target.value)}
              className="min-h-[48px] w-full rounded-control border border-line bg-surface px-3.5 text-base text-ink focus:border-accent"
            >
              {BODY_TYPES.map((b) => (
                <option key={b.value} value={b.value}>{b.label}</option>
              ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <span id="home-charging-label" className="block text-sm font-medium text-ink">
              Can you charge at home or work?
            </span>
            <div role="group" aria-labelledby="home-charging-label" className="grid grid-cols-2 gap-2">
              {[
                { val: true, label: 'Yes, I can' },
                { val: false, label: 'No, public only' },
              ].map((opt) => (
                <button
                  key={String(opt.val)}
                  type="button"
                  aria-pressed={homeCharging === opt.val}
                  onClick={() => setHomeCharging(opt.val)}
                  className={`min-h-[44px] rounded-control border px-3 text-sm font-medium transition ${
                    homeCharging === opt.val
                      ? 'border-accent bg-accent-tint text-accent-deep'
                      : 'border-line bg-surface text-muted hover:text-ink'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
            <p className="text-xs text-muted">
              Used for charging advice on your results page — does not change driving range.
            </p>
          </div>
        </section>

        {/* Step 3: Progressive disclosure ("Fine-tune") */}
        <FineTuneSection
          open={showFineTune}
          onToggle={() => setShowFineTune((v) => !v)}
          drivingStyle={drivingStyle}
          onDrivingStyleChange={setDrivingStyle}
          numPassengers={numPassengers}
          onNumPassengersChange={setNumPassengers}
          luggageKg={luggageKg}
          onLuggageKgChange={setLuggageKg}
          reservePct={reservePct}
          onReservePctChange={setReservePct}
          acOn={acOn}
          onAcOnChange={setAcOn}
          windKmh={windKmh}
          onWindKmhChange={setWindKmh}
        />

        {error && (
          <div
            role="alert"
            aria-live="assertive"
            className="flex items-start gap-2.5 rounded-control border border-danger bg-danger-tint p-3.5 text-sm font-medium text-danger-text"
          >
            <AlertIcon className="mt-0.5 h-5 w-5 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div aria-live="polite" className="sr-only">
          {loading ? 'Checking your route and weather to see which EVs fit…' : ''}
        </div>

        <button
          type="submit"
          disabled={loading}
          className="inline-flex min-h-[52px] w-full items-center justify-center rounded-control bg-accent px-6 text-base font-semibold text-white transition hover:bg-accent-deep disabled:cursor-wait disabled:opacity-75"
        >
          {loading ? 'Checking your route & weather…' : 'Find Suitable EVs →'}
        </button>

        <p className="text-center text-xs leading-relaxed text-muted">
          Road distance from OpenStreetMap (OSRM), hills from Open-Elevation, and weather from OpenWeatherMap.
          If any source is down, we&apos;ll clearly tell you when an estimate is used.
        </p>
      </form>
    </div>
  )
}
