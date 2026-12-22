/**
 * CarbonCallout — Honest running cost comparison (no green-washing visuals).
 *
 * - Plain statement: "You'd spend about ₹X per month vs ₹Y on petrol"
 * - Shows assumptions visibly (electricity ₹/unit and petrol ₹/L)
 * - Lets the buyer edit both prices directly
 * - Keeps CO₂ note calm and factual with cited sources
 */
export default function CarbonCallout({
  carbon,
  tripEnergyKwh,
  electricityRate = 8,
  petrolPrice = 105,
  onChangeRates,
}) {
  if (!carbon) return null

  const tripsPerMonth = 22
  const energyKwh = tripEnergyKwh ?? carbon.trip_energy_kwh ?? 0
  const evTripCost = energyKwh * electricityRate
  // Backend petrol_cost_inr assumes ₹100/L at 15 km/L; rescale cleanly for edited petrol price
  const petrolTripCost = (carbon.petrol_cost_inr / 100) * petrolPrice
  const evMonthly = Math.round(evTripCost * tripsPerMonth)
  const petrolMonthly = Math.round(petrolTripCost * tripsPerMonth)
  const monthlySaved = petrolMonthly - evMonthly

  return (
    <div className="space-y-3 rounded-control border border-line bg-surface p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="font-display text-sm font-bold text-ink">
          Estimated monthly running cost
        </p>
        <span className="text-xs text-muted">Illustrative (22 trips/mo)</span>
      </div>

      <p className="text-sm text-ink">
        You&apos;d spend about{' '}
        <strong>₹{evMonthly.toLocaleString('en-IN')}</strong> per month charging
        {' '}vs{' '}
        <strong>₹{petrolMonthly.toLocaleString('en-IN')}</strong> on petrol
        {monthlySaved > 0 && (
          <span className="text-accent-deep font-medium">
            {' '}(about ₹{monthlySaved.toLocaleString('en-IN')} less)
          </span>
        )}
        .
      </p>

      {onChangeRates && (
        <div className="grid grid-cols-2 gap-3 pt-1">
          <div>
            <label className="mb-1 block text-xs font-medium text-muted">
              Electricity (₹/unit)
            </label>
            <input
              type="number"
              inputMode="decimal"
              min={1}
              max={30}
              step={0.5}
              value={electricityRate}
              onChange={(e) => {
                const v = parseFloat(e.target.value)
                if (!Number.isNaN(v) && v >= 0) onChangeRates({ electricity: v })
              }}
              className="min-h-[44px] w-full rounded-control border border-line bg-ground px-3 text-sm text-ink focus:border-accent"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-muted">
              Petrol (₹/litre)
            </label>
            <input
              type="number"
              inputMode="decimal"
              min={50}
              max={200}
              step={1}
              value={petrolPrice}
              onChange={(e) => {
                const v = parseFloat(e.target.value)
                if (!Number.isNaN(v) && v >= 0) onChangeRates({ petrol: v })
              }}
              className="min-h-[44px] w-full rounded-control border border-line bg-ground px-3 text-sm text-ink focus:border-accent"
            />
          </div>
        </div>
      )}

      <p className="text-xs leading-relaxed text-muted">
        Assumes 15 km/L petrol car, ₹{electricityRate}/unit home electricity, and ₹{petrolPrice}/L petrol.
        Excludes public fast-charger fees. Tailpipe vs grid estimate: about{' '}
        {carbon.ev_co2_kg.toFixed(1)} kg CO₂ (EV grid, 0.72 kg/kWh CEA 2022) vs{' '}
        {carbon.petrol_co2_kg.toFixed(1)} kg CO₂ (petrol, 2.31 kg/L IPCC) per trip.
      </p>
    </div>
  )
}
