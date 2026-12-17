/**
 * AboutPage — Methodology & Road-Test Accuracy
 *
 * Fetches live numbers from /api/validation and /api/benchmark.
 * Never uses the word "validated" except next to computed numbers and sample size.
 */
import { useEffect, useState } from 'react'
import { getBenchmark, getValidation } from '../api/client'
import { formatApiError } from '../api/errors'

function Stat({ label, value, sub }) {
  return (
    <div className="bg-slate-900/60 rounded-lg p-4 text-center">
      <p className="text-2xl font-bold text-rangeiq-400">{value}</p>
      <p className="text-xs text-slate-300 mt-1">{label}</p>
      {sub && <p className="text-xs text-slate-500 mt-0.5">{sub}</p>}
    </div>
  )
}

export default function AboutPage() {
  const [val, setVal]     = useState(null)
  const [bench, setBench] = useState(null)
  const [err, setErr]     = useState('')

  useEffect(() => {
    getValidation().then(setVal).catch((e) => setErr(formatApiError(e, 'Accuracy summary unavailable.')))
    getBenchmark().then(setBench).catch(() => {})
  }, [])

  const pAux = val?.calibration_params?.p_aux_kw
  const etaRegen = val?.calibration_params?.eta_regen
  const loo = val?.loo_validation

  return (
    <div className="max-w-3xl space-y-8">
      <div>
        <h2 className="text-3xl font-bold mb-2">Methodology</h2>
        <p className="text-slate-400">
          RangeIQ uses a segment-by-segment physics model calibrated against journalist road tests,
          plus an ML uncertainty estimator trained on simulated data. Here is exactly what we do
          and what we don&apos;t claim.
        </p>
      </div>

      {/* Road-test comparison — computed numbers + sample size */}
      <section className="bg-slate-800/60 rounded-xl p-6 border border-slate-700 space-y-4">
        <h3 className="text-xl font-semibold text-rangeiq-500">Road-Test Accuracy</h3>
        <p className="text-sm text-slate-300">
          The physics simulator was evaluated against 16 Autocar India journalist test-drive results
          (28 Apr 2026 edition). The Gaadify Tiago EV 24 kWh check is a{' '}
          <strong className="text-amber-300">calibration-set cross-check, not independent</strong>,
          since Tiago EV is in the 5-case calibration set.
        </p>

        {val ? (
          <>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              <Stat
                label="LOO MAPE (n=16)"
                value={`${loo?.mape_pct?.toFixed(1) ?? '—'}%`}
                sub={`MAE ${loo?.mae_wh_per_km?.toFixed(1) ?? '—'} Wh/km`}
              />
              <Stat
                label={`Calib MAPE (n=${val.calibration_set?.n ?? 5})`}
                value={`${val.calibration_set?.mape_pct?.toFixed(1) ?? '—'}%`}
                sub="in-sample 5 cases"
              />
              <Stat
                label={`Test MAPE (n=${val.test_set?.n ?? 11})`}
                value={`${val.test_set?.mape_pct?.toFixed(1) ?? '—'}%`}
                sub="5-case split held-out"
              />
              <Stat
                label="Claimed Baseline (n=16)"
                value={`${val.claimed_baseline?.mape_pct?.toFixed(1) ?? '—'}%`}
                sub={`Spearman ρ = ${loo?.spearman_rho?.toFixed(3) ?? val.spearman_rank_correlation?.rho?.toFixed(3) ?? '—'}`}
              />
            </div>
            <div className="text-xs text-slate-500 space-y-1">
              <p>Fixed scenario: 50% city (35 km/h) + 50% highway (80 km/h), flat, 28°C, 2 passengers, AC on.</p>
              <p>
                Calibrated parameters from <code>calibrated_params.json</code>: p_aux_kw ={' '}
                {pAux != null ? `${pAux} kW` : '—'}, η_regen = {etaRegen != null ? etaRegen : '—'}.
              </p>
              <p>Cases: {val.all_cases_combined?.n ?? 16} Autocar India road tests (validated on n={val.all_cases_combined?.n ?? 16}: {val.all_cases_combined?.mape_pct?.toFixed(1) ?? '—'}% combined MAPE, {loo?.mape_pct?.toFixed(1) ?? '—'}% LOO MAPE).</p>
            </div>
          </>
        ) : err ? (
          <p role="alert" className="text-xs text-amber-300">{err}</p>
        ) : (
          <p role="status" aria-live="polite" className="text-xs text-slate-300">Loading road-test accuracy data…</p>
        )}
      </section>

      {/* Physics model */}
      <section className="bg-slate-800/60 rounded-xl p-6 border border-slate-700 space-y-4">
        <h3 className="text-xl font-semibold text-rangeiq-500">Physics Simulator</h3>
        <p className="text-sm text-slate-300">
          Segment-by-segment force balance (F = ma) over OSRM road geometry. Energy is decomposed into:
        </p>
        <ul className="text-sm text-slate-400 space-y-1.5 list-disc pl-5">
          <li><strong>Aerodynamic drag</strong> — ½ρC<sub>d</sub>Av², ISA air density at route altitude</li>
          <li><strong>Rolling resistance</strong> — C<sub>rr</sub>·m·g (Gillespie, Vehicle Dynamics)</li>
          <li><strong>Gradient</strong> — m·g·sin θ over OSRM elevation profile</li>
          <li><strong>Inertia</strong> — accelerating from stop per stop-and-go model (Ahn &amp; Rakha 2016)</li>
          <li><strong>Regenerative braking</strong> — partial energy recovery on descents (η_regen = {etaRegen ?? 'calibrated'}, from <code>calibrated_params.json</code>)</li>
          <li><strong>Auxiliary loads</strong> — p_aux = {pAux != null ? `${pAux} kW` : 'calibrated'} (from <code>calibrated_params.json</code>), includes 12V electronics and lights</li>
          <li><strong>HVAC</strong> — thermal model per Yuksel &amp; Michalek 2015; AC only when ac_on = True</li>
        </ul>
        <p className="text-xs text-slate-500">
          References: Gillespie &quot;Fundamentals of Vehicle Dynamics&quot;; Ahn &amp; Rakha, Appl. Energy 168 (2016);
          Fiori et al. (2016); Dollinger &amp; Fischerauer, Energies 14(18) 5804 (2021);
          Yuksel &amp; Michalek 2015; ARAI AIS-040 (MIDC).
        </p>
      </section>

      {/* ML layer */}
      <section className="bg-slate-800/60 rounded-xl p-6 border border-slate-700 space-y-4">
        <h3 className="text-xl font-semibold text-rangeiq-500">ML Uncertainty Estimator</h3>
        <p className="text-sm text-slate-300">
          The ML layer is a fast emulator and uncertainty estimator of the physics model.
          It is <strong>trained on simulated data</strong> — not real telematics.
          Band reflects assumed parameter uncertainty; coverage on road tests is the real check.
        </p>
        <ul className="text-sm text-slate-400 space-y-1 list-disc pl-5">
          <li>16 EVs × 300 synthetic trips × 40 Monte Carlo parameter samples = 192,000 physics calls → 4,800 training rows</li>
          <li>HistGradientBoostingRegressor with pinball loss (p10, p50, p90), target mode: {bench?.ml_target ?? 'ratio/energy'}</li>
          <li>GroupKFold(4) by EV model — prevents data leakage across vehicles</li>
          <li>
            Simulated median (p50) OOF MAE:{' '}
            {bench?.p50_metrics_simulated?.mae != null ? `${bench.p50_metrics_simulated.mae.toFixed(1)} Wh/km` : 'see Benchmark page'}
          </li>
        </ul>
        <p className="text-xs text-slate-500">
          p90 Wh/km → conservative (short) range · p10 Wh/km → optimistic (long) range.
          Physics fallback (±15% band) used when models are absent.
        </p>
      </section>

      {/* Data sources */}
      <section className="bg-slate-800/60 rounded-xl p-6 border border-slate-700 space-y-4">
        <h3 className="text-xl font-semibold text-rangeiq-500">Data &amp; Honesty Policy</h3>
        <ul className="text-sm text-slate-400 space-y-1.5 list-disc pl-5">
          <li>16 EV models seeded from publicly available manufacturer spec sheets</li>
          <li>Ex-showroom prices without published sources remain NULL — price filters exclude NULL-price EVs with a warning</li>
          <li>Drag coefficient, frontal area, and usable battery are marked as <em>assumed</em> when not officially published</li>
          <li>Route data: OSRM (OpenStreetMap). Elevation: Open-Elevation. Weather: OpenWeatherMap.</li>
          <li>All fallbacks (API unavailable) are surfaced as visible warnings, never silently substituted</li>
          <li>Anonymous session IDs isolate prediction history per browser session — no user accounts or cross-user tracking</li>
        </ul>
      </section>
    </div>
  )
}
