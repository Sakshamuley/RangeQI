/**
 * BenchmarkPage — Developer & evidence page (linked from the footer, not main nav).
 *
 * Keeps simulated CV figures and real road-test figures strictly separate.
 */
import { lazy, Suspense, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getBenchmark, getValidation } from '../api/client'
import { formatApiError } from '../api/errors'
import { ChartSkeleton, ResultsSkeleton } from '../components/Skeletons'

const BenchmarkChart = lazy(() => import('../components/BenchmarkChart'))

const fmt = (v, d = 2) => (v != null && Number.isFinite(v) ? Number(v).toFixed(d) : '—')
const pct = (v) => (v != null && Number.isFinite(v) ? `${(Number(v) * 100).toFixed(1)}%` : '—')

export default function BenchmarkPage() {
  const [benchmark, setBenchmark] = useState(null)
  const [validation, setValidation] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    Promise.allSettled([getBenchmark(), getValidation()]).then(([b, v]) => {
      if (b.status === 'fulfilled') setBenchmark(b.value)
      else setError(formatApiError(b.reason, 'Benchmark data unavailable — ensure the backend has trained models and run calibration.'))
      if (v.status === 'fulfilled') setValidation(v.value)
    })
  }, [])

  const quantileModels = benchmark?.quantile_models ?? {}
  const qKeys = Object.keys(quantileModels)
  const qLabels = qKeys.map((k) => `q${k}`)
  const qMAEs = qKeys.map((k) => quantileModels[k]?.cv_mae_wh_per_km ?? quantileModels[k]?.mae ?? null)

  if (error && !benchmark) {
    return (
      <div role="alert" aria-live="assertive" className="rounded-card border border-caution bg-caution-tint p-4 text-sm text-caution-text">
        {error}
      </div>
    )
  }
  if (!benchmark) return <ResultsSkeleton />

  const calibParams = validation?.calibration_params
  const bandCov = validation?.band_coverage
  const loo = validation?.loo_validation
  const boot = validation?.bootstrap_ci
  const roadCmp = benchmark?.road_test_comparison
  const simHoldout = benchmark?.band_coverage_simulated

  const bandRows = bandCov
    ? [
        { name: 'Monte Carlo (5-case held-out test)', data: bandCov.mc_test_cases },
        { name: 'Monte Carlo (LOO out-of-sample)', data: bandCov.mc_loo_cases },
        { name: 'Monte Carlo (all cases)', data: bandCov.mc_all_cases },
        { name: 'Monte Carlo (5-case calib)', data: bandCov.mc_calib_cases },
        { name: 'ML quantiles (5-case held-out test)', data: bandCov.ml_test_cases },
        { name: 'ML quantiles (all cases)', data: bandCov.ml_all_cases },
        { name: 'ML quantiles (5-case calib)', data: bandCov.ml_calib_cases },
      ].filter((r) => r.data)
    : []

  const methodRows = roadCmp
    ? [
        { key: 'physics_only', name: 'Physics only (point)', m: roadCmp.physics_only },
        { key: 'monte_carlo_band', name: 'Monte Carlo band (1,000 draws)', m: roadCmp.monte_carlo_band },
        { key: 'ml_energy', name: 'ML energy target', m: roadCmp.ml_energy },
        { key: 'ml_ratio', name: 'ML ratio target (r = e_MC / e_0)', m: roadCmp.ml_ratio },
        { key: 'ml_conformal', name: 'ML + Conformal QR (alpha=0.20)', m: roadCmp.ml_conformal },
      ].filter((r) => r.m)
    : []

  return (
    <div className="space-y-6">
      <header className="space-y-2">
        <h1 className="font-display text-2xl font-bold text-ink md:text-3xl">
          Accuracy benchmark (technical evidence)
        </h1>
        <p className="max-w-3xl text-sm leading-relaxed text-muted">
          This page is for reviewers and developers who want to audit our exact simulated cross-validation scores
          alongside real journalist road-test error. For a plain-language summary, visit{' '}
          <Link to="/about#accuracy" className="font-medium text-accent-deep underline underline-offset-2">
            Our accuracy
          </Link>.
        </p>
        <p className="text-xs text-muted">
          Active target: <strong className="font-mono text-ink">{benchmark.ml_target ?? 'energy'}</strong>
          {' · '}
          Trained on <strong>{(benchmark.training_rows ?? benchmark.training_samples)?.toLocaleString() ?? '—'}</strong> simulated rows.{' '}
          <span className="font-medium text-caution-text">
            Training data is simulated; road-test metrics are reported separately.
          </span>
        </p>
      </header>

      {qMAEs.some((v) => v != null) && (
        <section className="rounded-card border border-line bg-surface p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-display text-base font-bold text-ink">
              Quantile model cross-validated MAE (Wh/km) — lower is better
            </h2>
            <span className="rounded-full border border-line bg-ground px-2.5 py-0.5 text-xs font-medium text-muted">
              Simulated data
            </span>
          </div>
          <Suspense fallback={<ChartSkeleton />}>
            <BenchmarkChart labels={qLabels} values={qMAEs} />
          </Suspense>
        </section>
      )}

      {qKeys.length > 0 && (
        <section className="rounded-card border border-line bg-surface p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-display text-base font-bold text-ink">Quantile Models &amp; Pinball Loss</h2>
            <span className="rounded-full border border-line bg-ground px-2.5 py-0.5 text-xs font-medium text-muted">
              Simulated data
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-line text-xs text-muted">
                  <th className="py-2 pr-4">Quantile</th>
                  <th className="py-2 pr-4">CV MAE (Wh/km)</th>
                  <th className="py-2 pr-4">Pinball Loss</th>
                  <th className="py-2">CV Strategy</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line/60">
                {qKeys.map((k) => {
                  const m = quantileModels[k]
                  return (
                    <tr key={k}>
                      <td className="py-2.5 pr-4 font-mono font-medium text-accent-deep">{k} (τ={m?.alpha ?? '—'})</td>
                      <td className="py-2.5 pr-4 text-ink">{fmt(m?.cv_mae_wh_per_km ?? m?.mae, 2)}</td>
                      <td className="py-2.5 pr-4 text-ink">{fmt(m?.pinball_loss, 3)}</td>
                      <td className="py-2.5 text-xs text-muted">{benchmark.cv_strategy ?? 'GroupKFold(4) by EV'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {benchmark.p50_metrics_simulated && (
            <p className="text-xs text-muted">
              Median (p50) OOF [simulated]: MAE {fmt(benchmark.p50_metrics_simulated.mae, 2)} Wh/km ·
              RMSE {fmt(benchmark.p50_metrics_simulated.rmse, 2)} Wh/km ·
              R² {fmt(benchmark.p50_metrics_simulated.r2, 4)}
              {simHoldout?.post_conformal_coverage != null && (
                <> · Held-out simulated coverage: {pct(simHoldout.pre_conformal_coverage)} pre-conformal →{' '}
                {pct(simHoldout.post_conformal_coverage)} post-conformal (n={simHoldout.n_rows})</>
              )}
            </p>
          )}
        </section>
      )}

      {methodRows.length > 0 && (
        <section className="rounded-card border border-line bg-surface p-5 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-display text-base font-bold text-ink">
              Method Comparison on Road Tests (n = {roadCmp.n_cases})
            </h2>
            <span className="rounded-full border border-accent bg-accent-tint px-2.5 py-0.5 text-xs font-semibold text-accent-deep">
              Road test
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-line text-left text-muted">
                  <th className="py-2 pr-3">Method</th>
                  <th className="py-2 pr-3 text-right">MAE (Wh/km)</th>
                  <th className="py-2 pr-3 text-right">MAPE</th>
                  <th className="py-2 pr-3 text-right">Spearman ρ</th>
                  <th className="py-2 pr-3 text-right">Band Coverage</th>
                  <th className="py-2 text-right">Mean Width</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line/60">
                {methodRows.map(({ key, name, m }) => (
                  <tr key={key}>
                    <td className="py-2 pr-3 font-medium text-ink">
                      {name}
                      {benchmark.selected_method === key && (
                        <span className="ml-2 rounded-chip border border-accent bg-accent-tint px-1.5 py-0.5 text-[10px] font-semibold text-accent-deep">
                          selected
                        </span>
                      )}
                    </td>
                    <td className="py-2 pr-3 text-right text-ink">{fmt(m.mae_wh_per_km, 2)}</td>
                    <td className="py-2 pr-3 text-right text-ink">{fmt(m.mape_pct, 1)}%</td>
                    <td className="py-2 pr-3 text-right text-ink">{fmt(m.spearman_rho, 3)}</td>
                    <td className="py-2 pr-3 text-right text-ink">
                      {m.coverage != null
                        ? `${pct(m.coverage)} [${pct(m.wilson_ci_95_lower)}, ${pct(m.wilson_ci_95_upper)}]`
                        : '—'}
                    </td>
                    <td className="py-2 text-right text-ink">
                      {m.mean_band_width_wh_per_km != null ? `${fmt(m.mean_band_width_wh_per_km, 1)} Wh/km` : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {benchmark.selection_rationale && (
            <p className="text-xs text-muted">{benchmark.selection_rationale}</p>
          )}
        </section>
      )}

      {bandRows.length > 0 && (
        <section className="rounded-card border border-line bg-surface p-5 space-y-3">
          <h2 className="font-display text-base font-bold text-ink">p10–p90 Band Coverage on Road Tests</h2>
          <p className="text-xs font-medium text-caution-text">
            Band reflects assumed parameter uncertainty; coverage on road tests is the real check.
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-line text-left text-muted">
                  <th className="py-2 pr-3">Setting</th>
                  <th className="py-2 pr-3 text-right">n</th>
                  <th className="py-2 pr-3 text-right">Inside Band</th>
                  <th className="py-2 pr-3 text-right">Wilson 95% CI</th>
                  <th className="py-2 text-right">Mean Band Width</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line/60">
                {bandRows.map(({ name, data }) => (
                  <tr key={name}>
                    <td className="py-2 pr-3 text-ink">{name}</td>
                    <td className="py-2 pr-3 text-right text-ink">{data.n}</td>
                    <td className="py-2 pr-3 text-right font-mono font-medium text-accent-deep">
                      {data.n_inside_band}/{data.n} ({pct(data.coverage)})
                    </td>
                    <td className="py-2 pr-3 text-right text-muted">
                      [{pct(data.wilson_ci_95_lower)}, {pct(data.wilson_ci_95_upper)}]
                    </td>
                    <td className="py-2 text-right text-ink">{fmt(data.mean_band_width_wh_per_km, 1)} Wh/km</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="rounded-card border border-line bg-surface p-5 space-y-2 text-sm">
        <h2 className="font-display text-base font-bold text-ink">Training data generation</h2>
        <ul className="list-disc space-y-1 pl-5 text-xs text-muted">
          <li>16 EV models × 300 trip conditions × 40 Monte Carlo parameter samples = 192,000 physics calls</li>
          <li>Collapsed to {(benchmark.training_rows ?? benchmark.training_samples)?.toLocaleString() ?? '4,800'} rows</li>
          <li>
            Calibrated centres (from <code>calibrated_params.json</code>):{' '}
            p_aux = {calibParams?.p_aux_kw ?? '—'} kW (σ={calibParams?.bootstrap_p_aux_std ?? '—'}),{' '}
            η_regen = {calibParams?.eta_regen ?? '—'} (σ={calibParams?.bootstrap_eta_regen_std ?? '—'})
          </li>
          <li>GroupKFold(n_splits=4) split by EV model to prevent leakage across vehicles</li>
        </ul>
      </section>

      {validation && (
        <section className="rounded-card border border-line bg-surface p-5 space-y-4">
          <h2 className="font-display text-base font-bold text-ink">
            Autocar India Road-Test Accuracy (n = {validation.all_cases_combined?.n ?? 16})
          </h2>

          <div className="grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-control border border-line bg-ground p-3">
              <p className="text-muted">LOO Out-of-Sample (n={loo?.n ?? 16})</p>
              <p className="mt-0.5 font-display text-sm font-bold text-accent-deep">
                MAE {fmt(loo?.mae_wh_per_km, 1)} · MAPE {fmt(loo?.mape_pct, 1)}%
              </p>
              <p className="text-muted">Spearman ρ = {fmt(loo?.spearman_rho, 3)}</p>
            </div>
            <div className="rounded-control border border-line bg-ground p-3">
              <p className="text-muted">5-Case Calib / Test Split</p>
              <p className="mt-0.5 font-display text-sm font-bold text-accent-deep">
                Calib {fmt(validation.calibration_set?.mape_pct, 1)}% · Test {fmt(validation.test_set?.mape_pct, 1)}%
              </p>
              <p className="text-muted">
                n={validation.calibration_set?.n ?? 5} calib, n={validation.test_set?.n ?? 11} test
              </p>
            </div>
            <div className="rounded-control border border-line bg-ground p-3">
              <p className="text-muted">Claimed-Range Baseline (n=16)</p>
              <p className="mt-0.5 font-display text-sm font-bold text-caution-text">
                MAE {fmt(validation.claimed_baseline?.mae_wh_per_km, 1)} · MAPE {fmt(validation.claimed_baseline?.mape_pct, 1)}%
              </p>
              <p className="text-muted">Manufacturer MIDC/ARAI baseline</p>
            </div>
            <div className="rounded-control border border-line bg-ground p-3">
              <p className="text-muted">Bootstrap 95% CI ({boot?.n?.toLocaleString() ?? '10,000'})</p>
              <p className="mt-0.5 font-display text-sm font-bold text-ink">
                MAPE [{fmt(boot?.mape_pct?.ci_lower_95, 1)}%, {fmt(boot?.mape_pct?.ci_upper_95, 1)}%]
              </p>
              <p className="text-muted">
                MAE [{fmt(boot?.mae_wh_per_km?.ci_lower_95, 1)}, {fmt(boot?.mae_wh_per_km?.ci_upper_95, 1)}] Wh/km
              </p>
            </div>
          </div>

          {validation.results?.length > 0 && (
            <div className="max-h-72 overflow-x-auto overflow-y-auto rounded-control border border-line">
              <table className="w-full text-xs">
                <thead>
                  <tr className="sticky top-0 border-b border-line bg-ground text-muted">
                    <th className="py-2 pl-3 pr-4 text-left">Model</th>
                    <th className="py-2 pr-3 text-left">Set</th>
                    <th className="py-2 pr-3 text-right">Claimed (Wh/km)</th>
                    <th className="py-2 pr-3 text-right">Measured (Wh/km)</th>
                    <th className="py-2 pr-3 text-right">Predicted (Wh/km)</th>
                    <th className="py-2 pl-2 pr-3 text-right">Error (%)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/60">
                  {validation.results.map((r, i) => (
                    <tr key={i}>
                      <td className="py-2 pl-3 pr-4 text-ink">{r.ev_name ?? r.model}</td>
                      <td className="py-2 pr-3 text-muted">{r.set}</td>
                      <td className="py-2 pr-3 text-right text-caution-text">{fmt(r.claimed_wh_per_km, 1)}</td>
                      <td className="py-2 pr-3 text-right text-ink">{fmt(r.measured_wh_per_km, 1)}</td>
                      <td className="py-2 pr-3 text-right font-medium text-accent-deep">{fmt(r.predicted_wh_per_km, 1)}</td>
                      <td className="py-2 pl-2 pr-3 text-right">
                        <span className={Math.abs(r.pct_error ?? 0) > 15 ? 'font-semibold text-caution-text' : 'text-muted'}>
                          {r.pct_error != null ? `${r.pct_error > 0 ? '+' : ''}${r.pct_error.toFixed(1)}%` : '—'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <p className="text-xs text-muted">
            Source: Autocar India 28 Apr 2026 road-test edition. Gaadify Tiago EV check is a{' '}
            <strong className="text-caution-text">calibration-set cross-check, not independent</strong>{' '}
            (predicted {fmt(validation.cross_check_gaadify?.predicted_wh_per_km, 1)} vs measured{' '}
            {fmt(validation.cross_check_gaadify?.measured_wh_per_km, 1)} Wh/km).
          </p>
        </section>
      )}
    </div>
  )
}
