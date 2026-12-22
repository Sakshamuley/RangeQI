/**
 * InputPage — Landing hero + route form
 *
 * - Calm, light-theme mobile-first layout designed for first-time Indian EV buyers
 * - Hero with tagline, one-line promise, and three plain-language trust points
 * - Autocomplete / debounced location suggestions with 44px+ touch targets
 * - Auto-geocode on submit if user didn't click Locate
 * - Pre-submit inline validation (icon + text, never colour alone)
 * - Optional lazy-loaded PickOnMap coordinate picker
 * - Progressive disclosure: driving style, passengers, AC, luggage, reserve, wind override under "Fine-tune"
 * - Navigates to /results/:scanId on success
 */
import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { geocode, getEVModels, recommend } from '../api/client'
import { formatApiError } from '../api/errors'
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

const RANK_MODES = [
  { value: 'margin', label: 'Safest range cushion (recommended)' },
  { value: 'energy', label: 'Lowest energy used on this trip' },
  { value: 'price', label: 'Lowest price among EVs that fit' },
]

const STYLES = [
  { value: 'calm', label: 'Calm', hint: 'Smooth, unhurried' },
  { value: 'normal', label: 'Normal', hint: 'Everyday traffic' },
  { value: 'aggressive', label: 'Spirited', hint: 'Quick overtakes' },
]

const QUICK_CITIES = [
  'Pune, Maharashtra',
  'Mumbai, Maharashtra',
  'Bengaluru, Karnataka',
  'Delhi',
  'Hyderabad, Telangana',
  'Chennai, Tamil Nadu',
  'Ahmedabad, Gujarat',
  'Kolkata, West Bengal',
  'Jaipur, Rajasthan',
  'Kochi, Kerala',
]

function CheckIcon({ className = 'h-4 w-4' }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true" className={className}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M4.5 10.5l3.5 3.5 7.5-8" />
    </svg>
  )
}

function AlertIcon({ className = 'h-4 w-4' }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true" className={className}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M10 6.5v4.5m0 3h.01M8.6 3.5 2.4 14.2a1.6 1.6 0 0 0 1.4 2.4h12.4a1.6 1.6 0 0 0 1.4-2.4L11.4 3.5a1.6 1.6 0 0 0-2.8 0Z" />
    </svg>
  )
}

function MapPinIcon({ className = 'h-4 w-4' }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.9" aria-hidden="true" className={className}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M10 17.5s6-4.7 6-9.5a6 6 0 1 0-12 0c0 4.8 6 9.5 6 9.5Z" />
      <circle cx="10" cy="8" r="2" />
    </svg>
  )
}

function ChevronIcon({ open }) {
  return (
    <svg
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      aria-hidden="true"
      className={`h-4 w-4 transition-transform ${open ? 'rotate-180' : ''}`}
    >
      <path strokeLinecap="round" strokeLinejoin="round" d="M5 7.5l5 5 5-5" />
    </svg>
  )
}

function GeocodeInput({ id, label, value, query, onQueryChange, onChange, placeholder }) {
  const [status, setStatus] = useState('idle') // idle | loading | ok | error
  const [msg, setMsg] = useState('')
  const [suggestions, setSuggestions] = useState([])
  const [showList, setShowList] = useState(false)
  const timerRef = useRef(null)

  const hasCoord = value?.lat != null && value?.lon != null
  const displayStatus = hasCoord ? 'ok' : status
  const displayMsg = hasCoord ? `Pin saved (${value.lat.toFixed(3)}, ${value.lon.toFixed(3)})` : msg

  useEffect(() => {
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current)
    }
  }, [])

  const runSuggestions = (text) => {
    const trimmed = text.trim()
    if (timerRef.current) clearTimeout(timerRef.current)

    if (trimmed.length < 2) {
      setSuggestions([])
      return
    }

    const localMatches = QUICK_CITIES
      .filter((c) => c.toLowerCase().includes(trimmed.toLowerCase()))
      .slice(0, 4)
      .map((name) => ({ label: name, resolved: null }))
    setSuggestions(localMatches)

    if (trimmed.length >= 3) {
      timerRef.current = setTimeout(async () => {
        try {
          const data = await geocode(trimmed)
          const liveItem = {
            label: `${trimmed}`,
            sub: `${data.lat.toFixed(3)}, ${data.lon.toFixed(3)}`,
            resolved: { place: trimmed, lat: data.lat, lon: data.lon },
          }
          setSuggestions((prev) =>
            [liveItem, ...prev.filter((p) => p.label.toLowerCase() !== trimmed.toLowerCase())].slice(0, 5)
          )
        } catch {
          // ignore background suggestion miss
        }
      }, 450)
    }
  }

  const lookup = async (overridePlace) => {
    const target = (overridePlace ?? query).trim()
    if (!target) return
    setShowList(false)
    setStatus('loading')
    setMsg('')
    try {
      const data = await geocode(target)
      onChange({ place: target, lat: data.lat, lon: data.lon })
      setStatus('ok')
      setMsg(`Pin saved (${data.lat.toFixed(3)}, ${data.lon.toFixed(3)})`)
    } catch (err) {
      setStatus('error')
      setMsg(formatApiError(err, 'Could not find that place. Try a nearby landmark or pick on the map.'))
    }
  }

  const selectSuggestion = (item) => {
    setShowList(false)
    if (item.resolved) {
      onQueryChange(item.resolved.place)
      onChange(item.resolved)
      setStatus('ok')
      setMsg(`Pin saved (${item.resolved.lat.toFixed(3)}, ${item.resolved.lon.toFixed(3)})`)
    } else {
      onQueryChange(item.label)
      lookup(item.label)
    }
  }

  const handleKey = (e) => {
    if (e.key === 'Enter') {
      e.preventDefault()
      lookup()
    } else if (e.key === 'Escape') {
      setShowList(false)
    }
  }

  return (
    <div className="relative">
      <label htmlFor={id} className="mb-1.5 block text-sm font-medium text-ink">
        {label}
      </label>
      <div className="flex gap-2">
        <input
          id={id}
          type="text"
          value={query}
          onFocus={() => query.trim().length >= 2 && setShowList(true)}
          onBlur={() => setTimeout(() => setShowList(false), 160)}
          onChange={(e) => {
            const next = e.target.value
            onQueryChange(next)
            onChange(null)
            setStatus('idle')
            setMsg('')
            setShowList(true)
            runSuggestions(next)
          }}
          onKeyDown={handleKey}
          placeholder={placeholder}
          autoComplete="off"
          aria-autocomplete="list"
          aria-expanded={showList && suggestions.length > 0}
          aria-invalid={displayStatus === 'error' ? 'true' : undefined}
          className={`min-h-[48px] flex-1 min-w-0 rounded-control border bg-surface px-3.5 text-base text-ink placeholder:text-muted/70 transition ${
            displayStatus === 'error'
              ? 'border-danger focus:border-danger'
              : displayStatus === 'ok'
                ? 'border-accent'
                : 'border-line hover:border-muted/50 focus:border-accent'
          }`}
        />
        <button
          type="button"
          onClick={() => lookup()}
          disabled={status === 'loading' || !query.trim()}
          className="inline-flex min-h-[48px] shrink-0 items-center justify-center rounded-control border border-line bg-ground px-4 text-sm font-medium text-ink transition hover:border-accent hover:bg-accent-tint hover:text-accent-deep disabled:cursor-not-allowed disabled:opacity-50"
        >
          {status === 'loading' ? 'Finding…' : 'Find'}
        </button>
      </div>

      {showList && suggestions.length > 0 && (
        <ul
          role="listbox"
          aria-label={`${label} suggestions`}
          className="absolute left-0 right-0 z-30 mt-1.5 overflow-hidden rounded-control border border-line bg-surface shadow-sm"
        >
          {suggestions.map((s, idx) => (
            <li key={`${s.label}-${idx}`} className="border-b border-line/60 last:border-b-0">
              <button
                type="button"
                onMouseDown={(e) => {
                  e.preventDefault()
                  selectSuggestion(s)
                }}
                className="flex min-h-[44px] w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left text-sm text-ink transition hover:bg-accent-tint hover:text-accent-deep"
              >
                <span className="flex items-center gap-2">
                  <MapPinIcon className="h-4 w-4 shrink-0 text-muted" />
                  <span>{s.label}</span>
                </span>
                {s.sub && <span className="shrink-0 text-xs text-muted">{s.sub}</span>}
              </button>
            </li>
          ))}
        </ul>
      )}

      {displayMsg && (
        <p
          aria-live="polite"
          className={`mt-1.5 flex items-center gap-1.5 text-xs font-medium ${
            displayStatus === 'ok' ? 'text-accent-deep' : 'text-danger-text'
          }`}
        >
          {displayStatus === 'ok' ? (
            <CheckIcon className="h-3.5 w-3.5 shrink-0" />
          ) : (
            <AlertIcon className="h-3.5 w-3.5 shrink-0" />
          )}
          <span>{displayMsg}</span>
        </p>
      )}
    </div>
  )
}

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
  const [rankBy, setRankBy] = useState('margin')
  const [homeCharging, setHomeCharging] = useState(true)
  const [priceStats, setPriceStats] = useState(null)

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
        rank_by: rankBy,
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
              className="h-5 w-5 rounded accent-accent"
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
          <div>
            <h2 className="font-display text-lg font-semibold text-ink">
              Budget &amp; preferences{' '}
              <span className="font-sans text-sm font-normal text-muted">(optional)</span>
            </h2>
          </div>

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
                className="min-h-[48px] w-full rounded-control border border-line bg-surface px-3.5 text-base text-ink placeholder:text-muted/70 focus:border-accent"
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
                className="min-h-[48px] w-full rounded-control border border-line bg-surface px-3.5 text-base text-ink placeholder:text-muted/70 focus:border-accent"
              />
            </div>
          </div>

          {priceStats && priceStats.nullPriceCount > 0 && (
            <div className="flex items-start gap-2 rounded-control border border-caution bg-caution-tint px-3.5 py-2.5 text-xs font-medium text-caution-text">
              <AlertIcon className="mt-0.5 h-4 w-4 shrink-0" />
              <p>
                {priceStats.nullPriceCount === priceStats.total
                  ? `Note: ex-showroom prices for all ${priceStats.total} EVs are currently unpublished in our database. Price filters will exclude all results and show a warning.`
                  : `Note: ex-showroom prices are unpublished for ${priceStats.nullPriceCount} of ${priceStats.total} EVs in our database. Price filters exclude EVs without a published price and show a warning.`}
              </p>
            </div>
          )}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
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

            <div>
              <label htmlFor="rank-by-select" className="mb-1.5 block text-sm font-medium text-ink">
                Sort top picks by
              </label>
              <select
                id="rank-by-select"
                value={rankBy}
                onChange={(e) => setRankBy(e.target.value)}
                className="min-h-[48px] w-full rounded-control border border-line bg-surface px-3.5 text-base text-ink focus:border-accent"
              >
                {RANK_MODES.map((m) => (
                  <option key={m.value} value={m.value}>{m.label}</option>
                ))}
              </select>
            </div>
          </div>

          {/* Home charging toggle (guidance only) */}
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
        <section className="rounded-card border border-line bg-surface">
          <button
            type="button"
            onClick={() => setShowFineTune((v) => !v)}
            aria-expanded={showFineTune}
            aria-controls="fine-tune-panel"
            className="flex min-h-[56px] w-full items-center justify-between gap-3 px-4 py-3 text-left md:px-6"
          >
            <div>
              <span className="font-display text-base font-semibold text-ink">Fine-tune</span>
              <span className="ml-2 text-xs text-muted">
                Driving style, AC, passengers, reserve, wind
              </span>
            </div>
            <ChevronIcon open={showFineTune} />
          </button>

          {showFineTune && (
            <div id="fine-tune-panel" className="space-y-5 border-t border-line px-4 py-5 md:px-6">
              <div>
                <span id="driving-style-label" className="mb-2 block text-sm font-medium text-ink">
                  Driving style
                </span>
                <div role="group" aria-labelledby="driving-style-label" className="grid grid-cols-3 gap-2">
                  {STYLES.map((s) => (
                    <button
                      key={s.value}
                      type="button"
                      aria-pressed={drivingStyle === s.value}
                      onClick={() => setDrivingStyle(s.value)}
                      className={`min-h-[48px] rounded-control border px-2 py-2 text-center transition ${
                        drivingStyle === s.value
                          ? 'border-accent bg-accent-tint text-accent-deep'
                          : 'border-line bg-surface text-ink hover:bg-ground'
                      }`}
                    >
                      <span className="block text-sm font-semibold">{s.label}</span>
                      <span className="block text-xs text-muted">{s.hint}</span>
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <label htmlFor="passengers-range" className="flex justify-between text-sm font-medium text-ink">
                  <span>People in the car</span>
                  <span className="text-accent-deep">{numPassengers}</span>
                </label>
                <input
                  id="passengers-range"
                  type="range"
                  min={1}
                  max={7}
                  value={numPassengers}
                  onChange={(e) => setNumPassengers(Number(e.target.value))}
                  className="mt-2 h-8 w-full cursor-pointer accent-accent"
                />
              </div>

              <div>
                <label htmlFor="luggage-range" className="flex justify-between text-sm font-medium text-ink">
                  <span>Boot luggage</span>
                  <span className="text-accent-deep">{luggageKg} kg</span>
                </label>
                <input
                  id="luggage-range"
                  type="range"
                  min={0}
                  max={150}
                  step={10}
                  value={luggageKg}
                  onChange={(e) => setLuggageKg(Number(e.target.value))}
                  className="mt-2 h-8 w-full cursor-pointer accent-accent"
                />
              </div>

              <div>
                <label htmlFor="reserve-range" className="flex justify-between text-sm font-medium text-ink">
                  <span>Safety buffer at arrival</span>
                  <span className="text-accent-deep">{reservePct}%</span>
                </label>
                <input
                  id="reserve-range"
                  type="range"
                  min={5}
                  max={20}
                  step={5}
                  value={reservePct}
                  onChange={(e) => setReservePct(Number(e.target.value))}
                  className="mt-2 h-8 w-full cursor-pointer accent-accent"
                />
                <p className="mt-1 text-xs text-muted">
                  We require {reservePct}% extra range above your trip distance so you don&apos;t roll in near 0%.
                </p>
              </div>

              <label
                htmlFor="ac-checkbox"
                className="flex min-h-[44px] cursor-pointer items-center gap-3 rounded-control border border-line bg-ground px-3.5 py-2 text-sm font-medium text-ink"
              >
                <input
                  id="ac-checkbox"
                  type="checkbox"
                  checked={acOn}
                  onChange={(e) => setAcOn(e.target.checked)}
                  className="h-5 w-5 rounded accent-accent"
                />
                <span>Air conditioning on (recommended for most Indian cities)</span>
              </label>

              <div>
                <label htmlFor="wind-input" className="mb-1.5 block text-sm font-medium text-ink">
                  Wind override (km/h){' '}
                  <span className="font-normal text-muted">(optional)</span>
                </label>
                <input
                  id="wind-input"
                  type="number"
                  inputMode="decimal"
                  min={0}
                  max={100}
                  step={1}
                  placeholder="Leave blank to use live weather"
                  value={windKmh}
                  onChange={(e) => setWindKmh(e.target.value)}
                  className="min-h-[48px] w-full rounded-control border border-line bg-surface px-3.5 text-base text-ink placeholder:text-muted/70 focus:border-accent"
                />
              </div>

              <p className="text-xs text-muted">
                Note: time-of-day traffic jams aren&apos;t modelled because our road and weather sources only provide static route geometry and current conditions.
              </p>
            </div>
          )}
        </section>

        {/* Inline error alert */}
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
