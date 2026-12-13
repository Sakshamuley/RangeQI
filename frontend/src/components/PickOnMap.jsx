/**
 * PickOnMap — lazy-loaded interactive Leaflet coordinate picker for InputPage.
 */
import { useState } from 'react'
import { MapContainer, Marker, TileLayer, useMapEvents } from 'react-leaflet'
import L from 'leaflet'

delete L.Icon.Default.prototype._getIconUrl
L.Icon.Default.mergeOptions({
  iconUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png',
  iconRetinaUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png',
  shadowUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png',
})

function ClickHandler({ onPick }) {
  useMapEvents({
    click(e) {
      onPick(e.latlng.lat, e.latlng.lng)
    },
  })
  return null
}

export default function PickOnMap({ origin, dest, onPickOrigin, onPickDest }) {
  const [target, setTarget] = useState('origin')

  const center = origin?.lat
    ? [origin.lat, origin.lon]
    : dest?.lat
    ? [dest.lat, dest.lon]
    : [19.076, 72.8777] // Mumbai default

  const handlePick = (lat, lon) => {
    const label = `${lat.toFixed(4)}, ${lon.toFixed(4)}`
    if (target === 'origin') {
      onPickOrigin({ place: label, lat, lon })
      setTarget('dest')
    } else {
      onPickDest({ place: label, lat, lon })
    }
  }

  return (
    <div className="space-y-3 pt-2 border-t border-slate-700">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <span className="text-slate-300">Click the map to set coordinates:</span>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => setTarget('origin')}
            className={`px-2.5 py-1 rounded border text-xs transition ${
              target === 'origin'
                ? 'bg-rangeiq-600 border-rangeiq-500 text-white'
                : 'bg-slate-800 border-slate-600 text-slate-300 hover:bg-slate-700'
            }`}
          >
            Set Origin
          </button>
          <button
            type="button"
            onClick={() => setTarget('dest')}
            className={`px-2.5 py-1 rounded border text-xs transition ${
              target === 'dest'
                ? 'bg-rangeiq-600 border-rangeiq-500 text-white'
                : 'bg-slate-800 border-slate-600 text-slate-300 hover:bg-slate-700'
            }`}
          >
            Set Destination
          </button>
        </div>
      </div>

      <div className="h-56 rounded-xl overflow-hidden border border-slate-700">
        <MapContainer center={center} zoom={6} style={{ height: '100%', width: '100%' }}>
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          <ClickHandler onPick={handlePick} />
          {origin?.lat && <Marker position={[origin.lat, origin.lon]} />}
          {dest?.lat && <Marker position={[dest.lat, dest.lon]} />}
        </MapContainer>
      </div>
    </div>
  )
}
