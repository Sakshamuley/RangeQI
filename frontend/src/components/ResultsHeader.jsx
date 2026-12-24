/**
 * ResultsHeader helpers — WarningBanner, TripSummaryChip, ShareBar.
 * Tuned for clean wrapping at 375px width with 44px+ touch targets.
 */
import { useState } from 'react'
import { getPlainVerdict } from '../lib/verdict'
import { AlertIcon } from './Icons'

export function WarningBanner({ warnings, dataQuality }) {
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
      <ul className="list-disc space-y-1 pl-6 text-xs break-words">
        {notices.map((w, i) => (
          <li key={i}>{w}</li>
        ))}
      </ul>
    </div>
  )
}

export function TripSummaryChip({ data, originLabel, destLabel, hasFallbacks }) {
  const routeTitle =
    originLabel && destLabel
      ? `${originLabel} → ${destLabel}`
      : 'Your daily route'

  return (
    <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5 rounded-card border border-line bg-surface p-3.5 text-sm md:p-4">
      <span className="min-w-0 break-words font-display font-semibold text-ink">{routeTitle}</span>
      <span className="hidden text-line sm:inline" aria-hidden="true">|</span>
      <span className="text-ink">
        <strong>{data.route_distance_km} km</strong> one-way
      </span>
      {data.round_trip && (
        <span className="rounded-chip bg-ground px-2 py-0.5 text-xs font-medium text-ink">
          Round trip ({data.trip_distance_km} km)
        </span>
      )}
      {data.temperature_c != null && (
        <span className="text-muted">{data.temperature_c}°C</span>
      )}
      <span className="text-muted">
        Need <strong className="text-ink">{data.required_km} km</strong> incl. safety buffer
      </span>
      {hasFallbacks && (
        <span className="rounded-full border border-caution bg-caution-tint px-2.5 py-0.5 text-xs font-semibold text-caution-text sm:ml-auto">
          Estimated route
        </span>
      )}
    </div>
  )
}

export function ShareBar({ data, topPick }) {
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
