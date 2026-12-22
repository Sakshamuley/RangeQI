/**
 * PickOnMap — One-handed light-theme Leaflet pin picker for InputPage.
 *
 * - Stages origin/dest changes until the user taps "Confirm pins"
 * - "Cancel" discards draft pins safely
 * - "Use my location" button with explicit loading and permission-error states
 * - Large, colour-blind-safe Start ("A") and End ("B") markers
 */
import { useEffect, useState } from 'react'
import { MapContainer, Marker, TileLayer, useMap, useMapEvents } from 'react-leaflet'
import L from 'leaflet'

function createPinIcon(label, bgHex) {
  return L.divIcon({
    className: 'rangeiq-pin-wrapper',
    html: `<div style="
      width: 36px; height: 36px; border-radius: 9999px;
      background: ${bgHex}; color: #FFFFFF;
      border: 3px solid #FFFFFF;
      box-shadow: 0 2px 6px rgba(16,32,26,0.28);
      display: flex; align-items: center; justify-content: center;
      font-family: 'Space Grotesk', system-ui, sans-serif;
      font-weight: 700; font-size: 14px;
    ">${label}</div>`,
    iconSize: [36, 36],
    iconAnchor: [18, 18],
  })
}

const ORIGIN_ICON = createPinIcon('A', '#0E7A5F')
const DEST_ICON = createPinIcon('B', '#10201A')

function ClickHandler({ onPick }) {
  useMapEvents({
    click(e) {
      onPick(e.latlng.lat, e.latlng.lng)
    },
  })
  return null
}

function Recenter({ center }) {
  const map = useMap()
  useEffect(() => {
    if (center) map.flyTo(center, Math.max(map.getZoom(), 12), { duration: 0.4 })
  }, [center, map])
  return null
}

export default function PickOnMap({ origin, dest, onPickOrigin, onPickDest, onClose }) {
  const [target, setTarget] = useState('origin')
  const [draftOrigin, setDraftOrigin] = useState(origin)
  const [draftDest, setDraftDest] = useState(dest)
  const [flyTarget, setFlyTarget] = useState(null)
  const [locating, setLocating] = useState(false)
  const [geoError, setGeoError] = useState('')

  const initialCenter = origin?.lat
    ? [origin.lat, origin.lon]
    : dest?.lat
      ? [dest.lat, dest.lon]
      : [18.5204, 73.8567] // Pune default

  const handlePick = (lat, lon) => {
    setGeoError('')
    const label = `Pinned (${lat.toFixed(4)}, ${lon.toFixed(4)})`
    if (target === 'origin') {
      setDraftOrigin({ place: label, lat, lon })
      setTarget('dest')
    } else {
      setDraftDest({ place: label, lat, lon })
    }
  }

  const handleUseMyLocation = () => {
    setGeoError('')
    if (!navigator.geolocation) {
      setGeoError('Your browser does not support location access. Tap the map instead.')
      return
    }
    setLocating(true)
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const lat = pos.coords.latitude
        const lon = pos.coords.longitude
        const loc = { place: `Current location (${lat.toFixed(3)}, ${lon.toFixed(3)})`, lat, lon }
        if (target === 'origin') {
          setDraftOrigin(loc)
          setTarget('dest')
        } else {
          setDraftDest(loc)
        }
        setFlyTarget([lat, lon])
        setLocating(false)
      },
      () => {
        setGeoError('Location permission was blocked or unavailable. Tap the map to drop a pin manually.')
        setLocating(false)
      },
      { enableHighAccuracy: true, timeout: 10000 }
    )
  }

  const handleConfirm = () => {
    if (draftOrigin?.lat != null) onPickOrigin(draftOrigin)
    if (draftDest?.lat != null) onPickDest(draftDest)
    onClose?.()
  }

  const handleCancel = () => {
    onClose?.()
  }

  const hasChanges =
    draftOrigin?.lat !== origin?.lat ||
    draftOrigin?.lon !== origin?.lon ||
    draftDest?.lat !== dest?.lat ||
    draftDest?.lon !== dest?.lon

  return (
    <div className="space-y-3 rounded-card border border-line bg-ground p-3 sm:p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-medium text-ink">
          Tap the map to drop pin{' '}
          <span className="font-semibold text-accent-deep">
            {target === 'origin' ? 'A (Start)' : 'B (End)'}
          </span>
        </p>

        <button
          type="button"
          onClick={handleUseMyLocation}
          disabled={locating}
          className="inline-flex min-h-[44px] items-center gap-1.5 rounded-control border border-line bg-surface px-3 text-sm font-medium text-ink transition hover:border-accent hover:bg-accent-tint hover:text-accent-deep disabled:opacity-60"
        >
          <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.9" aria-hidden="true" className="h-4 w-4">
            <circle cx="10" cy="10" r="6" />
            <circle cx="10" cy="10" r="2" fill="currentColor" />
            <path strokeLinecap="round" d="M10 1.5v2M10 16.5v2M1.5 10h2M16.5 10h2" />
          </svg>
          <span>{locating ? 'Locating…' : 'Use my location'}</span>
        </button>
      </div>

      {/* Pin target switch */}
      <div className="grid grid-cols-2 gap-2" role="group" aria-label="Choose which pin to place">
        <button
          type="button"
          aria-pressed={target === 'origin'}
          onClick={() => setTarget('origin')}
          className={`flex min-h-[44px] items-center justify-center gap-2 rounded-control border px-3 text-sm font-medium transition ${
            target === 'origin'
              ? 'border-accent bg-accent-tint text-accent-deep'
              : 'border-line bg-surface text-muted hover:text-ink'
          }`}
        >
          <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-accent text-xs font-bold text-white">A</span>
          <span>Start pin</span>
        </button>
        <button
          type="button"
          aria-pressed={target === 'dest'}
          onClick={() => setTarget('dest')}
          className={`flex min-h-[44px] items-center justify-center gap-2 rounded-control border px-3 text-sm font-medium transition ${
            target === 'dest'
              ? 'border-ink bg-surface text-ink ring-1 ring-ink'
              : 'border-line bg-surface text-muted hover:text-ink'
          }`}
        >
          <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-ink text-xs font-bold text-white">B</span>
          <span>End pin</span>
        </button>
      </div>

      {geoError && (
        <p role="alert" className="rounded-control border border-caution bg-caution-tint px-3 py-2 text-xs font-medium text-caution-text">
          {geoError}
        </p>
      )}

      <div className="h-72 overflow-hidden rounded-control border border-line sm:h-80">
        <MapContainer
          center={initialCenter}
          zoom={draftOrigin?.lat || draftDest?.lat ? 11 : 6}
          style={{ height: '100%', width: '100%' }}
        >
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          <ClickHandler onPick={handlePick} />
          <Recenter center={flyTarget} />
          {draftOrigin?.lat != null && (
            <Marker position={[draftOrigin.lat, draftOrigin.lon]} icon={ORIGIN_ICON} />
          )}
          {draftDest?.lat != null && (
            <Marker position={[draftDest.lat, draftDest.lon]} icon={DEST_ICON} />
          )}
        </MapContainer>
      </div>

      {/* Selected pin summary */}
      <div className="grid grid-cols-1 gap-1 text-xs text-muted sm:grid-cols-2">
        <p>
          <span className="font-semibold text-ink">A:</span>{' '}
          {draftOrigin?.place ?? 'Not pinned yet'}
        </p>
        <p>
          <span className="font-semibold text-ink">B:</span>{' '}
          {draftDest?.place ?? 'Not pinned yet'}
        </p>
      </div>

      {/* One-handed confirm / cancel actions */}
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <button
          type="button"
          onClick={handleCancel}
          className="inline-flex min-h-[48px] items-center justify-center rounded-control border border-line bg-surface px-4 text-sm font-medium text-ink transition hover:bg-ground sm:min-h-[44px]"
        >
          Cancel
        </button>
        <button
          type="button"
          onClick={handleConfirm}
          disabled={!draftOrigin?.lat && !draftDest?.lat}
          className="inline-flex min-h-[48px] items-center justify-center rounded-control bg-accent px-5 text-sm font-semibold text-white transition hover:bg-accent-deep disabled:cursor-not-allowed disabled:opacity-50 sm:min-h-[44px]"
        >
          {hasChanges ? 'Confirm pins' : 'Done'}
        </button>
      </div>
    </div>
  )
}
