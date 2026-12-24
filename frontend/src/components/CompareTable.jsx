/**
 * CompareTable — Side-by-side comparison for 2–3 EVs.
 * Sticky first column on mobile, horizontal scroll hint, best-value highlights.
 */
import VerdictBadge from './VerdictBadge'

export default function CompareTable({ selectedItems, onClear, electricityRate, petrolPrice }) {
  if (selectedItems.length < 2) return null

  const bestBadDay = Math.max(...selectedItems.map((e) => e.predicted_range.p10))
  const bestTypical = Math.max(...selectedItems.map((e) => e.predicted_range.p50))
  const pricedItems = selectedItems.filter((e) => e.ex_showroom_price_lakh != null)
  const lowestPrice = pricedItems.length
    ? Math.min(...pricedItems.map((e) => e.ex_showroom_price_lakh))
    : null
  const lowestEnergy = Math.min(...selectedItems.map((e) => e.trip_energy_kwh))

  const cellHighlight = (isBest) =>
    isBest ? 'bg-accent-tint/70 font-semibold text-accent-deep' : 'text-ink'

  return (
    <section
      aria-label="Side-by-side EV comparison"
      className="space-y-3 rounded-card border-2 border-accent bg-surface p-4 md:p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="font-display text-lg font-bold text-ink">
            Compare ({selectedItems.length} EVs)
          </h2>
          <p className="text-xs text-muted md:hidden">
            Swipe sideways to see all columns →
          </p>
        </div>
        <button
          type="button"
          onClick={onClear}
          className="inline-flex min-h-[44px] items-center rounded-control border border-line bg-ground px-3.5 text-sm font-medium text-ink transition hover:bg-line/40"
        >
          Clear compare
        </button>
      </div>

      <div className="overflow-x-auto rounded-control border border-line">
        <table className="w-full min-w-[440px] border-collapse text-left text-sm">
          <thead>
            <tr className="border-b border-line bg-ground">
              <th className="sticky left-0 z-10 border-r border-line bg-ground px-3 py-3 text-xs font-semibold uppercase tracking-wide text-muted">
                Detail
              </th>
              {selectedItems.map((ev) => (
                <th key={ev.ev_model_id} className="px-3 py-3 font-display text-sm font-bold text-ink">
                  {ev.model_name}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            <tr>
              <th scope="row" className="sticky left-0 z-10 border-r border-line bg-surface px-3 py-3 text-xs font-medium text-muted">
                Verdict
              </th>
              {selectedItems.map((ev) => (
                <td key={ev.ev_model_id} className="px-3 py-3">
                  <VerdictBadge verdict={ev.verdict} size="sm" />
                </td>
              ))}
            </tr>
            <tr>
              <th scope="row" className="sticky left-0 z-10 border-r border-line bg-surface px-3 py-3 text-xs font-medium text-muted">
                Bad-day range
              </th>
              {selectedItems.map((ev) => (
                <td
                  key={ev.ev_model_id}
                  className={`px-3 py-3 ${cellHighlight(ev.predicted_range.p10 === bestBadDay)}`}
                >
                  {ev.predicted_range.p10} km
                  {ev.predicted_range.p10 === bestBadDay && <span className="ml-1 text-xs" aria-label="best in row">★</span>}
                </td>
              ))}
            </tr>
            <tr>
              <th scope="row" className="sticky left-0 z-10 border-r border-line bg-surface px-3 py-3 text-xs font-medium text-muted">
                Typical range
              </th>
              {selectedItems.map((ev) => (
                <td
                  key={ev.ev_model_id}
                  className={`px-3 py-3 ${cellHighlight(ev.predicted_range.p50 === bestTypical)}`}
                >
                  {ev.predicted_range.p50} km
                </td>
              ))}
            </tr>
            <tr>
              <th scope="row" className="sticky left-0 z-10 border-r border-line bg-surface px-3 py-3 text-xs font-medium text-muted">
                Est. price
              </th>
              {selectedItems.map((ev) => {
                const isBest = lowestPrice != null && ev.ex_showroom_price_lakh === lowestPrice
                return (
                  <td key={ev.ev_model_id} className={`px-3 py-3 ${cellHighlight(isBest)}`}>
                    {ev.ex_showroom_price_lakh != null ? `₹${ev.ex_showroom_price_lakh} lakh` : 'Not confirmed'}
                  </td>
                )
              })}
            </tr>
            <tr>
              <th scope="row" className="sticky left-0 z-10 border-r border-line bg-surface px-3 py-3 text-xs font-medium text-muted">
                Monthly cost (22 trips)
              </th>
              {selectedItems.map((ev) => {
                const isBest = ev.trip_energy_kwh === lowestEnergy
                const monthly = Math.round(ev.trip_energy_kwh * electricityRate * 22)
                return (
                  <td key={ev.ev_model_id} className={`px-3 py-3 ${cellHighlight(isBest)}`}>
                    ₹{monthly.toLocaleString('en-IN')}
                  </td>
                )
              })}
            </tr>
            <tr>
              <th scope="row" className="sticky left-0 z-10 border-r border-line bg-surface px-3 py-3 text-xs font-medium text-muted">
                Lab claim
              </th>
              {selectedItems.map((ev) => (
                <td key={ev.ev_model_id} className="px-3 py-3 text-muted">
                  {ev.claimed_range_km} km
                </td>
              ))}
            </tr>
            <tr>
              <th scope="row" className="sticky left-0 z-10 border-r border-line bg-surface px-3 py-3 text-xs font-medium text-muted">
                Spec certainty
              </th>
              {selectedItems.map((ev) => (
                <td key={ev.ev_model_id} className="px-3 py-3 text-xs text-ink">
                  {ev.data_quality?.level === 'high' ? 'Checked' : 'Some assumed'}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
      <p className="text-xs text-muted">
        Monthly cost assumes ₹{electricityRate}/unit electricity (petrol comparison uses ₹{petrolPrice}/L).
        Highlighted cells mark the strongest option in each row.
      </p>
    </section>
  )
}
