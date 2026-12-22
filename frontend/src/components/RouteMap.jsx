/**
 * RouteMap — Reassures the buyer that RangeIQ understood their route.
 *
 * - Clean light map container with accent-green route line
 * - Dashed line + "Estimated route" badge when routing used fallback/straight line
 * - Auto-fits map bounds to start & end points
 * - Custom colour-blind-safe Start ("A") and End ("B") pins
 * - Light-theme elevation sparkline below
 */
import { useEffect } from 'react'
import { MapContainer, Marker, Polyline, TileLayer, useMap } from 'react-leaflet'
import L from 'leaflet'

function makePin(label, bgHex) {
  return L.divIcon({
    className: 'rangeiq-route-pin',
    html: `<div style="
      width: 30px; height: 30px; border-radius: 9999px;
      background: ${bgHex}; color: #FFFFFF;
      border: 2.5px solid #FFFFFF;
      box-shadow: 0 2px 5px rgba(16,32,26,0.28);
      display: flex; align-items: center; justify-content: center;
      font-family: 'Space Grotesk', system-ui, sans-serif;
      font-weight: 700; font-size: 13px;
    ">${label}</div>`,
    iconSize: [30, 30],
    iconAnchor: [15, 15],
  })
}

const START_ICON = makePin('A', '#0E7A5F')
const END_ICON = makePin('B', '#10201A')

function FitBounds({ line }) {
  const map = useMap()
  useEffect(() => {
    if (!line?.length) return
    const bounds = L.latLngBounds(line)
    map.fitBounds(bounds, { padding: [32, 32], maxZoom: 14 })
  }, [line, map])
  return null
}

export default function RouteMap({ waypoints, profile, isEstimated = false }) {
  if (!waypoints?.length) return null

  const line = waypoints.map((w) => [w.lat, w.lon])
  const start = line[0]
  const end = line[line.length - 1]
  const center = [(start[0] + end[0]) / 2, (start[1] + end[1]) / 2]
  const straightLineFallback = waypoints.length <= 2
  const showEstimated = isEstimated || straightLineFallback

  let elevSvg = null
  if (profile?.length > 1) {
    const elevs = profile.map((p) => p.elevation_m ?? 0)
    const eMin = Math.min(...elevs)
    const eMax = Math.max(...elevs)
    const span = Math.max(eMax - eMin, 1)
    const W = profile.length
    const points = elevs
      .map((e, i) => `${i},${58 - Math.round(((e - eMin) / span) * 50)}`)
      .join(' ')

    elevSvg = (
      <div className="space-y-1.5 rounded-control border border-line bg-ground p-3">
        <div className="flex flex-wrap justify-between gap-2 text-xs text-muted">
          <span className="font-medium text-ink">Hills along your route</span>
          <span>
            {Math.round(eMin)} m to {Math.round(eMax)} m above sea level
          </span>
        </div>
        <svg
          viewBox={`0 0 ${W} 64`}
          className="h-14 w-full"
          preserveAspectRatio="none"
          role="img"
          aria-label={`Elevation changes from ${Math.round(eMin)} to ${Math.round(eMax)} metres`}
        >
          <polyline
            points={points}
            fill="none"
            stroke="#0E7A5F"
            strokeWidth="2"
            strokeLinejoin="round"
            vectorEffect="non-scaling-stroke"
          />
        </svg>
      </div>
    )
  }

  return (
    <section
      aria-label="Route map"
      className="space-y-3 rounded-card border border-line bg-surface p-4 md:p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-display text-lg font-bold text-ink">Your route</h2>
        {showEstimated && (
          <span className="rounded-full border border-caution bg-caution-tint px-2.5 py-0.5 text-xs font-semibold text-caution-text">
            {straightLineFallback ? 'Estimated straight-line route' : 'Estimated route'}
          </span>
        )}
      </div>

      <div className="h-60 overflow-hidden rounded-control border border-line md:h-72">
        <MapContainer center={center} zoom={10} style={{ height: '100%', width: '100%' }}>
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          <FitBounds line={line} />
          <Polyline
            positions={line}
            color="#0E7A5F"
            weight={4}
            opacity={0.9}
            dashArray={straightLineFallback ? '8 8' : undefined}
          />
          <Marker position={start} icon={START_ICON} />
          <Marker position={end} icon={END_ICON} />
        </MapContainer>
      </div>

      {elevSvg}
    </section>
  )
}
