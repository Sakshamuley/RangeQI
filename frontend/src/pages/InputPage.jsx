/**
 * InputPage — Phase 5
 *
 * - Cached EV catalogue fetch for unpublished-price warning
 * - Autocomplete / debounced location suggestions
 * - Auto-geocode on submit if user didn't press Locate
 * - Pre-submit client validation (empty locations, identical origin/dest, min > max price)
 * - Optional lazy-loaded PickOnMap coordinate picker
 * - Luggage load (backed by simulator) & omitted departure-time note
 * - Shared error handler + loading skeleton / aria-live regions
 * - Navigates to /results/:scanId on success (no sessionStorage)
 */
import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { geocode, getEVModels, recommend } from '../api/client'
import { formatApiError } from '../api/errors'
import { ChartSkeleton } from '../components/Skeletons'

const PickOnMap = lazy(() => import('../components/PickOnMap'))

const BODY_TYPES  = ['', 'hatchback', 'sedan', 'compact_suv', 'suv', 'mpv']
const BODY_LABELS = ['Any body type', 'Hatchback', 'Sedan', 'Compact SUV', 'SUV', 'MPV']
const RANK_MODES  = [
  { value: 'margin', label: 'Conservative range margin (P10)' },
  { value: 'energy', label: 'Lowest trip energy (Suitable EVs)' },
  { value: 'price',  label: 'Lowest price (Suitable EVs)' },
]
const STYLES      = ['calm', 'normal', 'aggressive']

const QUICK_CITIES = [
  'Mumbai, Maharashtra',
  'Pune, Maharashtra',
  'Bengaluru, Karnataka',
  'Delhi',
  'Hyderabad, Telangana',
  'Chennai, Tamil Nadu',
  'Ahmedabad, Gujarat',
  'Kolkata, West Bengal',
  'Jaipur, Rajasthan',
  'Kochi, Kerala',
]

function GeocodeInput({ id, label, value, query, onQueryChange, onChange, placeholder }) {
  const [status, setStatus] = useState('idle') // idle | loading | ok | error
  const [msg, setMsg]       = useState('')
  const [suggestions, setSuggestions] = useState([])
  const [showList, setShowList] = useState(false)
  const timerRef = useRef(null)

  const hasCoord = value?.lat != null && value?.lon != null
  const displayStatus = hasCoord ? 'ok' : status
  const displayMsg = hasCoord ? `${value.lat.toFixed(4)}, ${value.lon.toFixed(4)}` : msg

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
            label: `${trimmed} (${data.lat.toFixed(3)}, ${data.lon.toFixed(3)})`,
            resolved: { place: trimmed, lat: data.lat, lon: data.lon },
          }
          setSuggestions((prev) => [liveItem, ...prev.filter((p) => p.label.toLowerCase() !== trimmed.toLowerCase())].slice(0, 5))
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
      setMsg(`${data.lat.toFixed(4)}, ${data.lon.toFixed(4)}`)
    } catch (err) {
      setStatus('error')
      setMsg(formatApiError(err, 'Location not found'))
    }
  }

  const selectSuggestion = (item) => {
    setShowList(false)
    if (item.resolved) {
      onQueryChange(item.resolved.place)
      onChange(item.resolved)
      setStatus('ok')
      setMsg(`${item.resolved.lat.toFixed(4)}, ${item.resolved.lon.toFixed(4)}`)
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
      <label htmlFor={id} className="block text-xs text-slate-300 mb-1 font-medium">
        {label}
      </label>
      <div className="flex gap-2">
        <input
          id={id}
          type="text"
          value={query}
          onFocus={() => query.trim().length >= 2 && setShowList(true)}
          onBlur={() => setTimeout(() => setShowList(false), 150)}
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
          className="flex-1 min-w-0 bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-sm text-slate-100 placeholder:text-slate-400 focus:border-rangeiq-500"
        />
        <button
          type="button"
          onClick={() => lookup()}
          disabled={status === 'loading' || !query.trim()}
          className="px-3 py-2 bg-slate-700 hover:bg-slate-600 rounded-lg text-sm text-slate-100 disabled:opacity-50 transition shrink-0"
        >
          {status === 'loading' ? 'Locating…' : 'Locate'}
        </button>
      </div>

      {showList && suggestions.length > 0 && (
        <ul
          role="listbox"
          aria-label={`${label} suggestions`}
          className="absolute left-0 right-0 z-30 mt-1 bg-slate-900 border border-slate-600 rounded-lg shadow-xl overflow-hidden text-sm"
        >
          {suggestions.map((s, idx) => (
            <li key={`${s.label}-${idx}`}>
              <button
                type="button"
                onMouseDown={(e) => {
                  e.preventDefault()
                  selectSuggestion(s)
                }}
                className="w-full text-left px-3 py-2 text-slate-200 hover:bg-slate-800 transition"
              >
                {s.label}
              </button>
            </li>
          ))}
        </ul>
      )}

      {displayMsg && (
        <p
          aria-live="polite"
          className={`mt-1 text-xs ${displayStatus === 'ok' ? 'text-emerald-300' : 'text-red-300'}`}
        >
          {displayStatus === 'ok' ? '✓ ' : '✗ '}{displayMsg}
        </p>
      )}
    </div>
  )
}

export default function InputPage() {
  const navigate = useNavigate()

  // Locations & text queries (auto-geocoded on submit if user didn't click Locate)
  const [origin, setOrigin] = useState(null)
  const [dest,   setDest]   = useState(null)
  const [originQuery, setOriginQuery] = useState('')
  const [destQuery,   setDestQuery]   = useState('')
  const [showMapPicker, setShowMapPicker] = useState(false)

  // Filters & ranking
  const [bodyType,     setBodyType]     = useState('')
  const [priceMin,     setPriceMin]     = useState('')
  const [priceMax,     setPriceMax]     = useState('')
  const [rankBy,       setRankBy]       = useState('margin')
  const [priceStats,   setPriceStats]   = useState(null)

  // Driving profile
  const [drivingStyle,   setDrivingStyle]   = useState('normal')
  const [numPassengers,  setNumPassengers]  = useState(1)
  const [luggageKg,      setLuggageKg]      = useState(0)
  const [acOn,           setAcOn]           = useState(true)
  const [roundTrip,      setRoundTrip]      = useState(false)
  const [reservePct,     setReservePct]     = useState(10)

  const [showAdvanced, setShowAdvanced] = useState(false)
  const [loading,  setLoading]  = useState(false)
  const [error,    setError]    = useState('')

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
    const cleanDest   = destQuery.trim()

    if (!cleanOrigin && !origin?.lat) {
      setError('Please enter an origin location.')
      return
    }
    if (!cleanDest && !dest?.lat) {
      setError('Please enter a destination location.')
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
          end_lat:   resolvedDest.lat,
          end_lon:   resolvedDest.lon,
        },
        rank_by:        rankBy,
        driving_style:  drivingStyle,
        num_passengers: numPassengers,
        luggage_kg:     luggageKg,
        ac_on:          acOn,
        round_trip:     roundTrip,
        reserve_pct:    reservePct,
      }
      if (bodyType)    payload.body_type      = bodyType
      if (pMin != null) payload.price_min_lakh = pMin
      if (pMax != null) payload.price_max_lakh = pMax

      const result = await recommend(payload)
      navigate(`/results/${result.scan_id}`, { state: { result } })
    } catch (err) {
      setError(formatApiError(err, 'Recommendation failed'))
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="max-w-2xl mx-auto">
      <div className="mb-8">
        <h2 className="text-2xl sm:text-3xl font-bold mb-2">Find the Right EV for Your Route</h2>
        <p className="text-slate-300 text-sm sm:text-base">
          Enter your journey. We rank every EV by whether it can actually complete the trip —
          with honest uncertainty bands, not manufacturer lab figures.
        </p>
      </div>

      <form onSubmit={handleSubmit} noValidate className="space-y-5">

        {/* ── Route ── */}
        <div className="bg-slate-800/60 rounded-xl p-4 sm:p-5 border border-slate-700 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-sm font-medium text-slate-100">Journey</p>
            <button
              type="button"
              onClick={() => setShowMapPicker((v) => !v)}
              className="text-xs text-rangeiq-100 hover:underline"
            >
              {showMapPicker ? 'Hide map picker ▲' : 'Pick on map ▼'}
            </button>
          </div>

          <GeocodeInput
            id="origin-input"
            label="From"
            value={origin}
            query={originQuery}
            onQueryChange={setOriginQuery}
            onChange={setOrigin}
            placeholder="e.g. Mumbai, Maharashtra"
          />
          <GeocodeInput
            id="dest-input"
            label="To"
            value={dest}
            query={destQuery}
            onQueryChange={setDestQuery}
            onChange={setDest}
            placeholder="e.g. Pune, Maharashtra"
          />

          <label htmlFor="round-trip-checkbox" className="flex items-center gap-2 text-sm text-slate-200 cursor-pointer">
            <input
              id="round-trip-checkbox"
              type="checkbox"
              checked={roundTrip}
              onChange={(e) => setRoundTrip(e.target.checked)}
              className="accent-rangeiq-500"
            />
            <span>Round trip</span>
          </label>

          {showMapPicker && (
            <Suspense fallback={<ChartSkeleton />}>
              <PickOnMap
                origin={origin}
                dest={dest}
                onPickOrigin={(loc) => { setOrigin(loc); setOriginQuery(loc.place) }}
                onPickDest={(loc) => { setDest(loc); setDestQuery(loc.place) }}
              />
            </Suspense>
          )}
        </div>

        {/* ── Filters & Ranking ── */}
        <div className="bg-slate-800/60 rounded-xl p-4 sm:p-5 border border-slate-700 space-y-4">
          <p className="text-sm font-medium text-slate-100">
            Filters &amp; Ranking <span className="text-slate-300 font-normal">(optional)</span>
          </p>

          <div>
            <label htmlFor="body-type-select" className="block text-xs text-slate-300 mb-1">
              Body type
            </label>
            <select
              id="body-type-select"
              value={bodyType}
              onChange={(e) => setBodyType(e.target.value)}
              className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-sm text-slate-100"
            >
              {BODY_TYPES.map((v, i) => <option key={v} value={v}>{BODY_LABELS[i]}</option>)}
            </select>
          </div>

          <div>
            <label htmlFor="rank-by-select" className="block text-xs text-slate-300 mb-1">
              Rank Suitable EVs by
            </label>
            <select
              id="rank-by-select"
              value={rankBy}
              onChange={(e) => setRankBy(e.target.value)}
              className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-sm text-slate-100"
            >
              {RANK_MODES.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
            </select>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label htmlFor="min-price-input" className="block text-xs text-slate-300 mb-1">
                Min price (₹ lakh)
              </label>
              <input
                id="min-price-input"
                type="number"
                min={0}
                step={0.5}
                placeholder="—"
                value={priceMin}
                onChange={(e) => setPriceMin(e.target.value)}
                className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-sm text-slate-100"
              />
            </div>
            <div>
              <label htmlFor="max-price-input" className="block text-xs text-slate-300 mb-1">
                Max price (₹ lakh)
              </label>
              <input
                id="max-price-input"
                type="number"
                min={0}
                step={0.5}
                placeholder="—"
                value={priceMax}
                onChange={(e) => setPriceMax(e.target.value)}
                className="w-full bg-slate-900 border border-slate-600 rounded-lg px-3 py-2 text-sm text-slate-100"
              />
            </div>
          </div>

          {priceStats && priceStats.nullPriceCount > 0 && (
            <p className="text-xs text-amber-300">
              {priceStats.nullPriceCount === priceStats.total
                ? `Note: ex-showroom prices for all ${priceStats.total} EVs are currently unpublished in our database. Price filters will exclude all results and show a warning.`
                : `Note: ex-showroom prices are unpublished for ${priceStats.nullPriceCount} of ${priceStats.total} EVs in our database. Price filters exclude EVs without a published price and show a warning.`}
            </p>
          )}
        </div>

        {/* ── Driving profile ── */}
        <div className="bg-slate-800/60 rounded-xl p-4 sm:p-5 border border-slate-700 space-y-4">
          <div className="flex justify-between items-center">
            <p className="text-sm font-medium text-slate-100">Driving profile</p>
            <button
              type="button"
              onClick={() => setShowAdvanced((v) => !v)}
              aria-expanded={showAdvanced}
              className="text-xs text-slate-300 hover:text-white transition"
            >
              {showAdvanced ? 'Hide advanced ▲' : 'Advanced ▼'}
            </button>
          </div>

          <div>
            <span id="driving-style-label" className="block text-xs text-slate-300 mb-1">
              Driving style
            </span>
            <div role="group" aria-labelledby="driving-style-label" className="flex gap-2">
              {STYLES.map((s) => (
                <button
                  key={s}
                  type="button"
                  aria-pressed={drivingStyle === s}
                  onClick={() => setDrivingStyle(s)}
                  className={`flex-1 py-2 rounded-lg text-sm capitalize transition ${
                    drivingStyle === s
                      ? 'bg-rangeiq-600 text-white font-semibold'
                      : 'bg-slate-700 text-slate-200 hover:bg-slate-600'
                  }`}
                >
                  {s}
                </button>
              ))}
            </div>
          </div>

          {showAdvanced && (
            <div className="space-y-4 pt-2 border-t border-slate-700">
              <div>
                <label htmlFor="passengers-range" className="text-xs text-slate-300">
                  Passengers: <span className="text-white font-medium">{numPassengers}</span>
                </label>
                <input
                  id="passengers-range"
                  type="range"
                  min={1}
                  max={7}
                  value={numPassengers}
                  onChange={(e) => setNumPassengers(Number(e.target.value))}
                  className="w-full accent-rangeiq-500 mt-1"
                />
              </div>

              <div>
                <label htmlFor="luggage-range" className="text-xs text-slate-300">
                  Luggage load: <span className="text-white font-medium">{luggageKg} kg</span>
                </label>
                <input
                  id="luggage-range"
                  type="range"
                  min={0}
                  max={150}
                  step={10}
                  value={luggageKg}
                  onChange={(e) => setLuggageKg(Number(e.target.value))}
                  className="w-full accent-rangeiq-500 mt-1"
                />
              </div>

              <div>
                <label htmlFor="reserve-range" className="text-xs text-slate-300">
                  Reserve buffer: <span className="text-white font-medium">{reservePct}%</span>
                </label>
                <input
                  id="reserve-range"
                  type="range"
                  min={5}
                  max={20}
                  step={5}
                  value={reservePct}
                  onChange={(e) => setReservePct(Number(e.target.value))}
                  className="w-full accent-rangeiq-500 mt-1"
                />
                <p className="text-xs text-slate-300 mt-1">
                  Required range = trip distance × (1 + {reservePct}%)
                </p>
              </div>

              <label htmlFor="ac-checkbox" className="flex items-center gap-2 text-sm text-slate-200 cursor-pointer">
                <input
                  id="ac-checkbox"
                  type="checkbox"
                  checked={acOn}
                  onChange={(e) => setAcOn(e.target.checked)}
                  className="accent-rangeiq-500"
                />
                <span>Air conditioning on</span>
              </label>

              <p className="text-xs text-slate-400">
                Departure time is omitted because OSRM and OpenWeatherMap do not model time-of-day traffic or forecasts.
              </p>
            </div>
          )}
        </div>

        {error && (
          <div
            role="alert"
            aria-live="assertive"
            className="bg-red-950/60 border border-red-500/60 rounded-lg p-3 text-sm text-red-200"
          >
            {error}
          </div>
        )}

        <div aria-live="polite" className="sr-only">
          {loading ? 'Calculating EV suitability for your route…' : ''}
        </div>

        <button
          type="submit"
          disabled={loading}
          className="w-full py-3 bg-rangeiq-600 hover:bg-rangeiq-700 disabled:opacity-60 rounded-xl font-semibold transition text-white"
        >
          {loading ? 'Finding best EVs…' : 'Find Suitable EVs →'}
        </button>

        <p className="text-center text-xs text-slate-300">
          Route fetched from OSRM (OpenStreetMap). Elevation from Open-Elevation.
          Weather from OpenWeatherMap. All sources may fall back to estimates.
        </p>
      </form>
    </div>
  )
}
