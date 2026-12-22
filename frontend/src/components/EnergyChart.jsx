/**
 * EnergyChart — Explains where the battery energy goes in plain language.
 *
 * - Simple horizontal stacked bar (air, tyres, hills, stops, AC, electronics)
 * - Regenerative braking shown separately as recovered energy
 * - Tooltips explain each item in plain words
 * - Light theme, rendered inside "See details" (collapsed by default on cards)
 */
import { Bar } from 'react-chartjs-2'
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  BarElement,
  Tooltip,
  Legend,
} from 'chart.js'

ChartJS.register(CategoryScale, LinearScale, BarElement, Tooltip, Legend)

const CONSUMED_TERMS = [
  { key: 'aero_wh_per_km', label: 'Air', color: '#0E7A5F', desc: 'Pushing through air at speed' },
  { key: 'rolling_wh_per_km', label: 'Tyres', color: '#2F855A', desc: 'Road friction under the tyres' },
  { key: 'gradient_wh_per_km', label: 'Hills', color: '#E8A33D', desc: 'Climbing slopes along your route' },
  { key: 'inertia_wh_per_km', label: 'Stops', color: '#5A7668', desc: 'Speeding up again in traffic' },
  { key: 'hvac_wh_per_km', label: 'AC', color: '#0B5F4A', desc: 'Cooling the cabin' },
  { key: 'auxiliary_wh_per_km', label: 'Lights & screens', color: '#94A39B', desc: '12V electronics and lights' },
]

export default function EnergyChart({ breakdown }) {
  if (!breakdown) return null

  const activeTerms = CONSUMED_TERMS
    .map((t) => ({ ...t, val: Math.max(0, breakdown[t.key] ?? 0) }))
    .filter((t) => t.val > 0)

  const grossTotal = activeTerms.reduce((sum, t) => sum + t.val, 0) || 1
  const regenSaved = Math.abs(Math.min(0, breakdown.regen_wh_per_km ?? 0))

  const data = {
    labels: ['Energy used'],
    datasets: activeTerms.map((t) => ({
      label: t.label,
      data: [Math.round((t.val / grossTotal) * 100)],
      backgroundColor: t.color,
      borderColor: '#FFFFFF',
      borderWidth: 1,
      borderRadius: 4,
      barThickness: 32,
      rawWh: t.val,
      plainDesc: t.desc,
    })),
  }

  const options = {
    indexAxis: 'y',
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: {
        display: true,
        position: 'bottom',
        labels: {
          color: '#3F5148',
          boxWidth: 12,
          boxHeight: 12,
          padding: 10,
          font: { size: 11, family: 'Inter, system-ui, sans-serif' },
        },
      },
      tooltip: {
        backgroundColor: '#10201A',
        titleColor: '#FFFFFF',
        bodyColor: '#F6F7F4',
        padding: 10,
        callbacks: {
          label: (ctx) => {
            const share = ctx.raw
            const ds = ctx.dataset
            return ` ${ds.label}: about ${share}% (${ds.plainDesc})`
          },
        },
      },
    },
    scales: {
      x: {
        stacked: true,
        max: 100,
        display: false,
      },
      y: {
        stacked: true,
        display: false,
      },
    },
  }

  return (
    <div className="space-y-3 rounded-control border border-line bg-surface p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="font-display text-sm font-bold text-ink">Where your battery goes</p>
        <span className="text-xs text-muted">Share of energy used</span>
      </div>

      <div className="h-28 w-full">
        <Bar data={data} options={options} />
      </div>

      {regenSaved > 0 && (
        <p className="rounded-chip bg-accent-tint px-2.5 py-1.5 text-xs font-medium text-accent-deep">
          Slowing down and going downhill put about {regenSaved.toFixed(1)} Wh/km back into the battery (regen).
        </p>
      )}
    </div>
  )
}
