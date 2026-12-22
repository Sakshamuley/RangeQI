/**
 * AboutPage — "How it works" & "Our accuracy"
 *
 * - Plain-language 3-step explainer first (#how-it-works)
 * - Plain-language accuracy summary from live /api/validation (#accuracy)
 * - Expandable "Technical details" section for physics, ML layer, and data policy
 * - Never invents accuracy figures; displays "—" if API data is unavailable
 */
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getBenchmark, getValidation } from '../api/client'
import { formatApiError } from '../api/errors'

const STEPS = [
  {
    num: '1',
    title: 'We map your actual road',
    body: 'We look up the driving distance, hills, and current weather between your start and end points — not a flat test track.',
  },
  {
    num: '2',
    title: 'We model how the car uses power',
    body: 'We estimate the energy used fighting air, tyres, climbing slopes, stopping in traffic, running the AC, and energy won back when slowing down.',
  },
  {
    num: '3',
    title: 'We give you a range band, not one guess',
    body: 'Because real drives vary with heat, traffic, and driving style, we show a bad-day to best-day range and tell you plainly: Comfortable, Tight, or Won’t make it.',
  },
]

function StatCard({ label, value, note }) {
  return (
    <div className="rounded-control border border-line bg-ground p-4">
      <p className="font-display text-2xl font-bold text-ink">{value}</p>
      <p className="mt-1 text-xs font-medium text-ink">{label}</p>
      {note && <p className="mt-0.5 text-xs text-muted">{note}</p>}
    </div>
  )
}

export default function AboutPage() {
  const [val, setVal] = useState(null)
  const [bench, setBench] = useState(null)
  const [err, setErr] = useState('')
  const [showTech, setShowTech] = useState(false)

  useEffect(() => {
    getValidation()
      .then(setVal)
      .catch((e) => setErr(formatApiError(e, 'Accuracy figures are temporarily unavailable.')))
    getBenchmark().then(setBench).catch(() => {})
  }, [])

  const loo = val?.loo_validation
  const pAux = val?.calibration_params?.p_aux_kw
  const etaRegen = val?.calibration_params?.eta_regen
  const bandCov = val?.band_coverage?.mc_loo_cases ?? val?.band_coverage?.mc_all_cases
  const nCases = val?.all_cases_combined?.n ?? 16

  return (
    <div className="mx-auto max-w-3xl space-y-8">
      {/* Section 1: How it works */}
      <section id="how-it-works" className="scroll-mt-24 space-y-5">
        <header className="space-y-2">
          <h1 className="font-display text-3xl font-bold text-ink md:text-4xl">
            How RangeIQ works
          </h1>
          <p className="text-base leading-relaxed text-muted">
            Car brochures quote lab range figures that are almost impossible to match in Indian heat and traffic.
            RangeIQ estimates what happens on your real route instead.
          </p>
        </header>

        <ol className="grid grid-cols-1 gap-4 md:grid-cols-3">
          {STEPS.map((s) => (
            <li
              key={s.num}
              className="space-y-2 rounded-card border border-line bg-surface p-5"
            >
              <span className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-accent-tint font-display text-sm font-bold text-accent-deep">
                {s.num}
              </span>
              <h2 className="font-display text-lg font-bold text-ink">{s.title}</h2>
              <p className="text-sm leading-relaxed text-muted">{s.body}</p>
            </li>
          ))}
        </ol>
      </section>

      {/* Section 2: Our accuracy */}
      <section
        id="accuracy"
        className="scroll-mt-24 space-y-5 rounded-card border border-line bg-surface p-5 md:p-6"
      >
        <div className="space-y-2">
          <h2 className="font-display text-2xl font-bold text-ink">Our accuracy</h2>
          <p className="text-sm leading-relaxed text-muted">
            We checked our range estimates against <strong className="text-ink">{nCases} Autocar India journalist road tests</strong>{' '}
            (28 Apr 2026 edition). We compare our error directly against brochure claims below.
          </p>
        </div>

        {val ? (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <StatCard
              label="Typical error (out-of-sample)"
              value={loo?.mape_pct != null ? `${loo.mape_pct.toFixed(1)}%` : '—'}
              note={`On ${loo?.n ?? nCases} road tests`}
            />
            <StatCard
              label="Brochure claim error"
              value={val.claimed_baseline?.mape_pct != null ? `${val.claimed_baseline.mape_pct.toFixed(1)}%` : '—'}
              note="Same road tests, lab figures"
            />
            <StatCard
              label="Fell inside our range band"
              value={
                bandCov?.coverage != null
                  ? `${bandCov.n_inside_band}/${bandCov.n} (${(bandCov.coverage * 100).toFixed(0)}%)`
                  : '—'
              }
              note="Real-world test drives"
            />
          </div>
        ) : err ? (
          <p role="alert" className="rounded-control border border-caution bg-caution-tint p-3 text-sm text-caution-text">
            {err}
          </p>
        ) : (
          <p role="status" aria-live="polite" className="text-sm text-muted">
            Loading accuracy numbers…
          </p>
        )}

        <div className="space-y-2 rounded-control border border-line bg-ground p-4">
          <h3 className="font-display text-sm font-bold text-ink">Known limitations</h3>
          <ul className="list-disc space-y-1.5 pl-5 text-sm text-muted">
            <li>Time-of-day traffic jams and sudden monsoons aren&apos;t modelled — live road speed is static.</li>
            <li>Some car details (like exact wind drag or usable battery) aren&apos;t published by every carmaker; we mark those as assumed.</li>
            <li>Ex-showroom prices without a confirmed source stay blank instead of guessed.</li>
            <li>The Gaadify Tiago EV 24 kWh check is part of the 5-car calibration set, not an independent test.</li>
          </ul>
        </div>

        {/* Expandable technical details */}
        <div className="border-t border-line pt-4">
          <button
            type="button"
            aria-expanded={showTech}
            onClick={() => setShowTech((v) => !v)}
            className="inline-flex min-h-[44px] items-center gap-2 rounded-control border border-line bg-ground px-4 text-sm font-medium text-ink transition hover:border-accent hover:bg-accent-tint hover:text-accent-deep"
          >
            <span>{showTech ? 'Hide technical details' : 'See technical details'}</span>
          </button>

          {showTech && (
            <div className="mt-4 space-y-5 text-sm text-muted">
              <div className="space-y-2">
                <h4 className="font-display font-bold text-ink">Physics simulator</h4>
                <p>
                  Segment-by-segment force balance (F = ma) over OpenStreetMap (OSRM) road geometry and Open-Elevation profiles.
                  Energy is split across aerodynamic drag, rolling resistance, gradient, inertia, auxiliary loads
                  ({pAux != null ? `${pAux} kW` : 'calibrated'}), HVAC thermal load (Yuksel &amp; Michalek 2015),
                  and regenerative braking (η_regen = {etaRegen ?? 'calibrated'}).
                </p>
              </div>

              <div className="space-y-2">
                <h4 className="font-display font-bold text-ink">Uncertainty estimator (ML layer)</h4>
                <p>
                  HistGradientBoostingRegressor quantile models (P10 / P50 / P90) trained on simulated physics calls
                  (not real fleet telematics) with GroupKFold(4) by EV model. P10 maps to &ldquo;bad day&rdquo;, P50 to &ldquo;typical&rdquo;,
                  and P90 to &ldquo;best day&rdquo;.
                  {bench?.p50_metrics_simulated?.mae != null && (
                    <> Simulated median OOF MAE: {bench.p50_metrics_simulated.mae.toFixed(1)} Wh/km.</>
                  )}
                </p>
              </div>

              <div className="space-y-2">
                <h4 className="font-display font-bold text-ink">Data sources &amp; honesty policy</h4>
                <ul className="list-disc space-y-1 pl-5 text-xs">
                  <li>Routing: OSRM (OpenStreetMap). Elevation: Open-Elevation. Weather: OpenWeatherMap.</li>
                  <li>All upstream outages trigger visible fallback warnings — never silently substituted.</li>
                  <li>Anonymous browser session IDs isolate history per browser with no accounts or tracking.</li>
                </ul>
                <p className="pt-1 text-xs">
                  Inspect full statistical tables on the{' '}
                  <Link to="/benchmark" className="font-medium text-accent-deep underline underline-offset-2">
                    Accuracy benchmark
                  </Link>{' '}
                  page.
                </p>
              </div>
            </div>
          )}
        </div>
      </section>
    </div>
  )
}
