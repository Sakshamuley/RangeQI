/**
 * FineTuneSection — Progressive disclosure panel for advanced route inputs
 * (driving style, passengers, boot luggage, reserve buffer, AC, wind override).
 */
import { ChevronIcon } from './Icons'

const STYLES = [
  { value: 'calm', label: 'Calm', hint: 'Smooth' },
  { value: 'normal', label: 'Normal', hint: 'Everyday' },
  { value: 'aggressive', label: 'Spirited', hint: 'Quick' },
]

export default function FineTuneSection({
  open,
  onToggle,
  drivingStyle,
  onDrivingStyleChange,
  numPassengers,
  onNumPassengersChange,
  luggageKg,
  onLuggageKgChange,
  reservePct,
  onReservePctChange,
  acOn,
  onAcOnChange,
  windKmh,
  onWindKmhChange,
}) {
  return (
    <section className="rounded-card border border-line bg-surface">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        aria-controls="fine-tune-panel"
        className="flex min-h-[56px] w-full items-center justify-between gap-3 px-4 py-3 text-left md:px-6"
      >
        <div className="min-w-0">
          <span className="font-display text-base font-semibold text-ink">Fine-tune</span>
          <span className="block text-xs text-muted sm:ml-2 sm:inline">
            Driving style, AC, passengers, reserve, wind
          </span>
        </div>
        <ChevronIcon open={open} className="h-4 w-4 shrink-0" />
      </button>

      {open && (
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
                  onClick={() => onDrivingStyleChange(s.value)}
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
              <span>People in the car <span className="font-normal text-muted">(includes driver)</span></span>
              <span className="text-accent-deep">{numPassengers}</span>
            </label>
            <input
              id="passengers-range"
              type="range"
              min={1}
              max={7}
              value={numPassengers}
              onChange={(e) => onNumPassengersChange(Number(e.target.value))}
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
              onChange={(e) => onLuggageKgChange(Number(e.target.value))}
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
              onChange={(e) => onReservePctChange(Number(e.target.value))}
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
              onChange={(e) => onAcOnChange(e.target.checked)}
              className="h-5 w-5 shrink-0 rounded accent-accent"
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
              onChange={(e) => onWindKmhChange(e.target.value)}
              className="min-h-[48px] w-full rounded-control border border-line bg-surface px-3.5 text-base text-ink placeholder:text-muted focus:border-accent"
            />
          </div>

          <p className="text-xs text-muted">
            Note: time-of-day traffic jams aren&apos;t modelled because our road and weather sources only provide static route geometry and current conditions.
          </p>
        </div>
      )}
    </section>
  )
}
