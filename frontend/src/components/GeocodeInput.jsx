/**
 * GeocodeInput — Location autocomplete with keyboard navigation
 * (ArrowDown, ArrowUp, Enter, Escape) and accessible status messages.
 */
import { useEffect, useRef, useState } from 'react'
import { geocode } from '../api/client'
import { formatApiError } from '../api/errors'
import { AlertIcon, CheckIcon, MapPinIcon } from './Icons'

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

export default function GeocodeInput({ id, label, value, query, onQueryChange, onChange, placeholder }) {
  const [status, setStatus] = useState('idle') // idle | loading | ok | error
  const [msg, setMsg] = useState('')
  const [suggestions, setSuggestions] = useState([])
  const [showList, setShowList] = useState(false)
  const [activeIndex, setActiveIndex] = useState(-1)
  const timerRef = useRef(null)

  const hasCoord = value?.lat != null && value?.lon != null
  const displayStatus = hasCoord ? 'ok' : status
  const displayMsg = hasCoord ? `Pin saved (${value.lat.toFixed(3)}, ${value.lon.toFixed(3)})` : msg
  const listboxId = `${id}-suggestions`
  const listVisible = showList && suggestions.length > 0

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
      setActiveIndex(-1)
      return
    }

    const localMatches = QUICK_CITIES
      .filter((c) => c.toLowerCase().includes(trimmed.toLowerCase()))
      .slice(0, 4)
      .map((name) => ({ label: name, resolved: null }))
    setSuggestions(localMatches)
    setActiveIndex(-1)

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
    setActiveIndex(-1)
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
    setActiveIndex(-1)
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
    if (e.key === 'ArrowDown' && listVisible) {
      e.preventDefault()
      setActiveIndex((prev) => (prev + 1) % suggestions.length)
    } else if (e.key === 'ArrowUp' && listVisible) {
      e.preventDefault()
      setActiveIndex((prev) => (prev <= 0 ? suggestions.length - 1 : prev - 1))
    } else if (e.key === 'Enter') {
      e.preventDefault()
      if (listVisible && activeIndex >= 0 && suggestions[activeIndex]) {
        selectSuggestion(suggestions[activeIndex])
      } else {
        lookup()
      }
    } else if (e.key === 'Escape') {
      setShowList(false)
      setActiveIndex(-1)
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
          role="combobox"
          value={query}
          onFocus={() => query.trim().length >= 2 && setShowList(true)}
          onBlur={() => setTimeout(() => { setShowList(false); setActiveIndex(-1) }, 160)}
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
          aria-controls={listVisible ? listboxId : undefined}
          aria-activedescendant={listVisible && activeIndex >= 0 ? `${id}-opt-${activeIndex}` : undefined}
          aria-expanded={listVisible}
          aria-invalid={displayStatus === 'error' ? 'true' : undefined}
          className={`min-h-[48px] flex-1 min-w-0 rounded-control border bg-surface px-3.5 text-base text-ink placeholder:text-muted transition ${
            displayStatus === 'error'
              ? 'border-danger focus:border-danger'
              : displayStatus === 'ok'
                ? 'border-accent'
                : 'border-line hover:border-muted/60 focus:border-accent'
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

      {listVisible && (
        <ul
          id={listboxId}
          role="listbox"
          aria-label={`${label} suggestions`}
          className="absolute left-0 right-0 z-30 mt-1.5 overflow-hidden rounded-control border border-line bg-surface shadow-sm"
        >
          {suggestions.map((s, idx) => {
            const isActive = idx === activeIndex
            return (
              <li
                key={`${s.label}-${idx}`}
                id={`${id}-opt-${idx}`}
                role="option"
                aria-selected={isActive}
                className="border-b border-line/60 last:border-b-0"
              >
                <button
                  type="button"
                  tabIndex={-1}
                  onMouseDown={(e) => {
                    e.preventDefault()
                    selectSuggestion(s)
                  }}
                  className={`flex min-h-[44px] w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left text-sm transition ${
                    isActive
                      ? 'bg-accent-tint text-accent-deep font-medium'
                      : 'text-ink hover:bg-accent-tint hover:text-accent-deep'
                  }`}
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <MapPinIcon className="h-4 w-4 shrink-0 text-muted" />
                    <span className="truncate">{s.label}</span>
                  </span>
                  {s.sub && <span className="shrink-0 text-xs text-muted">{s.sub}</span>}
                </button>
              </li>
            )
          })}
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
