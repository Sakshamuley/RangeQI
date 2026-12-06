/**
 * BenchmarkPage — Phases 2, 3, 4 UI
 *
 * Shows ML benchmark results (/api/benchmark) with simulated vs road-test
 * separation, 5-method road-test comparison, Band Coverage (MC & ML for
 * 5-case and LOO settings with Wilson 95% CIs), LOO validation, bootstrap CIs,
 * and calibration-set Gaadify cross-check notice.
 */
import { useEffect, useState } from 'react'
import { Bar } from 'react-chartjs-2'
import {
  Chart as ChartJS, CategoryScale, LinearScale, BarElement, Title, Tooltip, Legend,
} from 'chart.js'
import { getBenchmark, getValidation } from '../api/client'

ChartJS.register(CategoryScale, LinearScale, BarElement, Title, Tooltip, Legend)

const CHART_OPTIONS = {
  responsive: true,
  plugins: {
    legend: { labels: { color: '#94a3b8', font: { size: 11 } } },
    title: { display: false },
  },
  scales: {
    x: { ticks: { color: '#94a3b8', font: { size: 10 } }, grid: { color: '#1e293b' } },
    y: {
      ticks: { color: '#94a3b8', font: { size: 10 } },
      grid:  { color: '#1e293b' },
      title: { display: true, text: 'MAE (Wh/km)', color: '#64748b', font: { size: 10 } },
    },
  },
}

const fmt = (v, d = 2) => (v != null && Number.isFinite(v) ? Number(v).toFixed(d) : '—')
const pct = (v) => (v != null && Number.isFinite(v) ? `${(Number(v) * 100).toFixed(1)}%` : '—')

export default function BenchmarkPage() {
  const [benchmark,  setBenchmark]  = useState(null)
  const [validation, setValidation] = useState(null)
  const [error,      setError]      = useState('')

  useEffect(() => {
    Promise.allSettled([getBenchmark(), getValidation()]).then(([b, v]) => {
      if (b.status === 'fulfilled') setBenchmark(b.value)
      else setError('Benchmark data unavailable — ensure backend has trained models and run calibration.')
      if (v.status === 'fulfilled') setValidation(v.value)
    })
  }, [])

  const quantileModels = benchmark?.quantile_models ?? {}
  const qKeys   = Object.keys(quantileModels)
  const qLabels = qKeys.map(k => `q${k}`)
  const qMAEs   = qKeys.map(k => quantileModels[k]?.cv_mae_wh_per_km ?? quantileModels[k]?.mae ?? null)

  const chartData = {
    labels: qLabels.length ? qLabels : ['p10', 'p50', 'p90'],
    datasets: [{
      label: 'CV MAE (Wh/km) [simulated]',
      data: qMAEs.length ? qMAEs : [],
      backgroundColor: ['rgba(99,102,241,0.7)', 'rgba(16,185,129,0.7)', 'rgba(245,158,11,0.7)'],
      borderRadius: 4,
    }],
  }

  if (error && !benchmark) return <div className="text-amber-400 text-sm">{error}</div>
  if (!benchmark) return <p className="text-slate-400">Loading benchmark data…</p>

  const calibParams = validation?.calibration_params
  const bandCov = validation?.band_coverage
  const loo = validation?.loo_validation
  const boot = validation?.bootstrap_ci
  const roadCmp = benchmark?.road_test_comparison
  const simHoldout = benchmark?.band_coverage_simulated

  const bandRows = bandCov ? [
    { name: 'Monte Carlo (5-case held-out test)', data: bandCov.mc_test_cases },
    { name: 'Monte Carlo (LOO out-of-sample)',    data: bandCov.mc_loo_cases },
    { name: 'Monte Carlo (all cases)',            data: bandCov.mc_all_cases },
    { name: 'Monte Carlo (5-case calib)',         data: bandCov.mc_calib_cases },
    { name: 'ML quantiles (5-case held-out test)', data: bandCov.ml_test_cases },
    { name: 'ML quantiles (all cases)',           data: bandCov.ml_all_cases },
    { name: 'ML quantiles (5-case calib)',        data: bandCov.ml_calib_cases },
  ].filter(r => r.data) : []

  const methodRows = roadCmp ? [
    { key: 'physics_only',     name: 'Physics only (point)', m: roadCmp.physics_only },
    { key: 'monte_carlo_band', name: 'Monte Carlo band (1,000 draws)', m: roadCmp.monte_carlo_band },
    { key: 'ml_energy',        name: 'ML energy target', m: roadCmp.ml_energy },
    { key: 'ml_ratio',         name: 'ML ratio target (r = e_MC / e_0)', m: roadCmp.ml_ratio },
    { key: 'ml_conformal',     name: 'ML + Conformal QR (alpha=0.20)', m: roadCmp.ml_conformal },
  ].filter(r => r.m) : []

  return (
    <div className="space-y-8">
      <div>
        <h2 className="text-3xl font-bold mb-2">ML Benchmark &amp; Road-Test Accuracy</h2>
        <p className="text-slate-400 text-sm">
          Active emulator target:{' '}
          <strong className="font-mono text-rangeiq-400">{benchmark.ml_target ?? 'energy'}</strong>
          {' · '}Trained on{' '}
          <strong>{(benchmark.training_rows ?? benchmark.training_samples)?.toLocaleString() ?? '—'}</strong>{' '}
          physics-simulated rows.{' '}
          <span className="text-amber-300">All training data is simulated; road-test rows are reported separately below.</span>
        </p>
      </div>

      {/* Quantile model MAE chart [simulated] */}
      {qMAEs.some(v => v != null) && (
        <div className="bg-slate-800/60 rounded-xl p-5 border border-slate-700">
          <div className="flex items-center justify-between mb-4">
            <h3 className="text-sm font-medium text-slate-300">
              Quantile model cross-validated MAE (Wh/km) — lower is better
            </h3>
            <span className="text-xs px-2 py-0.5 rounded bg-indigo-950/60 border border-indigo-700/50 text-indigo-300">
              simulated
            </span>
          </div>
          <Bar data={chartData} options={CHART_OPTIONS} />
        </div>
      )}

      {/* Quantile model details + pinball loss [simulated] */}
      {qKeys.length > 0 && (
        <div className="bg-slate-800/60 rounded-xl p-5 border border-slate-700 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold text-slate-200">Quantile Models &amp; Pinball Loss</h3>
            <span className="text-xs px-2 py-0.5 rounded bg-indigo-950/60 border border-indigo-700/50 text-indigo-300">
              simulated
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-slate-400 border-b border-slate-700">
                  <th className="py-2 pr-4">Quantile</th>
                  <th className="py-2 pr-4">CV MAE (Wh/km)</th>
                  <th className="py-2 pr-4">Pinball Loss</th>
                  <th className="py-2">CV Strategy</th>
                </tr>
              </thead>
              <tbody>
                {qKeys.map(k => {
                  const m = quantileModels[k]
                  return (
                    <tr key={k} className="border-b border-slate-800">
                      <td className="py-2.5 pr-4 font-mono text-rangeiq-400">{k} (τ={m?.alpha ?? '—'})</td>
                      <td className="py-2.5 pr-4">{fmt(m?.cv_mae_wh_per_km ?? m?.mae, 2)}</td>
                      <td className="py-2.5 pr-4">{fmt(m?.pinball_loss, 3)}</td>
                      <td className="py-2.5 text-slate-500 text-xs">{benchmark.cv_strategy ?? 'GroupKFold(4) by EV'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {benchmark.p50_metrics_simulated && (
            <p className="text-xs text-slate-400">
              Median (p50) OOF [simulated]: MAE {fmt(benchmark.p50_metrics_simulated.mae, 2)} Wh/km ·
              RMSE {fmt(benchmark.p50_metrics_simulated.rmse, 2)} Wh/km ·
              R² {fmt(benchmark.p50_metrics_simulated.r2, 4)}
              {simHoldout?.post_conformal_coverage != null && (
                <> · Held-out simulated coverage: {pct(simHoldout.pre_conformal_coverage)} pre-conformal →{' '}
                {pct(simHoldout.post_conformal_coverage)} post-conformal (n={simHoldout.n_rows})</>
              )}
            </p>
          )}
        </div>
      )}

      {/* 5-method road-test comparison */}
      {methodRows.length > 0 && (
        <div className="bg-slate-800/60 rounded-xl p-5 border border-slate-700 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold text-slate-200">Method Comparison on Road Tests (n = {roadCmp.n_cases})</h3>
            <span className="text-xs px-2 py-0.5 rounded bg-emerald-950/60 border border-emerald-700/50 text-emerald-300">
              road test
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-slate-400 border-b border-slate-700">
                  <th className="py-2 pr-3">Method</th>
                  <th className="py-2 pr-3 text-right">MAE (Wh/km)</th>
                  <th className="py-2 pr-3 text-right">MAPE</th>
                  <th className="py-2 pr-3 text-right">Spearman ρ</th>
                  <th className="py-2 pr-3 text-right">Band Coverage</th>
                  <th className="py-2 text-right">Mean Width</th>
                </tr>
              </thead>
              <tbody>
                {methodRows.map(({ key, name, m }) => (
                  <tr key={key} className="border-b border-slate-800">
                    <td className="py-2 pr-3 font-medium text-slate-200">
                      {name}
                      {benchmark.selected_method === key && (
                        <span className="ml-2 text-[10px] px-1.5 py-0.5 rounded bg-rangeiq-900/60 text-rangeiq-300 border border-rangeiq-700/50">
                          selected
                        </span>
                      )}
                    </td>
                    <td className="py-2 pr-3 text-right">{fmt(m.mae_wh_per_km, 2)}</td>
                    <td className="py-2 pr-3 text-right">{fmt(m.mape_pct, 1)}%</td>
                    <td className="py-2 pr-3 text-right">{fmt(m.spearman_rho, 3)}</td>
                    <td className="py-2 pr-3 text-right">
                      {m.coverage != null
                        ? `${pct(m.coverage)} [${pct(m.wilson_ci_95_lower)}, ${pct(m.wilson_ci_95_upper)}]`
                        : '—'}
                    </td>
                    <td className="py-2 text-right">
                      {m.mean_band_width_wh_per_km != null ? `${fmt(m.mean_band_width_wh_per_km, 1)} Wh/km` : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {benchmark.selection_rationale && (
            <p className="text-xs text-slate-400">{benchmark.selection_rationale}</p>
          )}
        </div>
      )}

      {/* Phase 3: Band coverage (MC vs ML, 5-case & LOO) */}
      {bandRows.length > 0 && (
        <div className="bg-slate-800/60 rounded-xl p-5 border border-slate-700 space-y-3">
          <h3 className="font-semibold text-slate-200">p10–p90 Band Coverage on Road Tests</h3>
          <p className="text-xs text-amber-300">
            Band reflects assumed parameter uncertainty; coverage on road tests is the real check.
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-slate-400 border-b border-slate-700">
                  <th className="py-2 pr-3">Setting</th>
                  <th className="py-2 pr-3 text-right">n</th>
                  <th className="py-2 pr-3 text-right">Inside Band</th>
                  <th className="py-2 pr-3 text-right">Wilson 95% CI</th>
                  <th className="py-2 text-right">Mean Band Width</th>
                </tr>
              </thead>
              <tbody>
                {bandRows.map(({ name, data }) => (
                  <tr key={name} className="border-b border-slate-800">
                    <td className="py-2 pr-3 text-slate-200">{name}</td>
                    <td className="py-2 pr-3 text-right">{data.n}</td>
                    <td className="py-2 pr-3 text-right font-mono text-rangeiq-400">
                      {data.n_inside_band}/{data.n} ({pct(data.coverage)})
                    </td>
                    <td className="py-2 pr-3 text-right">
                      [{pct(data.wilson_ci_95_lower)}, {pct(data.wilson_ci_95_upper)}]
                    </td>
                    <td className="py-2 text-right">{fmt(data.mean_band_width_wh_per_km, 1)} Wh/km</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Data generation summary */}
      <div className="bg-slate-800/60 rounded-xl p-5 border border-slate-700 text-sm space-y-2">
        <h3 className="font-medium text-slate-300">Training data generation</h3>
        <ul className="text-slate-400 space-y-1 list-disc pl-4 text-xs">
          <li>16 EV models × 300 trip conditions × 40 Monte Carlo parameter samples = 192,000 physics calls</li>
          <li>Collapsed to {(benchmark.training_rows ?? benchmark.training_samples)?.toLocaleString() ?? '4,800'} rows</li>
          <li>
            Calibrated centres (from <code>calibrated_params.json</code>):{' '}
            p_aux = {calibParams?.p_aux_kw ?? '—'} kW (σ={calibParams?.bootstrap_p_aux_std ?? '—'}),{' '}
            η_regen = {calibParams?.eta_regen ?? '—'} (σ={calibParams?.bootstrap_eta_regen_std ?? '—'})
          </li>
          <li>GroupKFold(n_splits=4) split by EV model to prevent leakage across vehicles</li>
        </ul>
      </div>

      {/* Road-test results table + LOO + Bootstrap CI */}
      {validation && (
        <div className="bg-slate-800/60 rounded-xl p-5 border border-slate-700 space-y-4">
          <div>
            <h3 className="font-semibold mb-1">
              Autocar India Road-Test Accuracy (n = {validation.all_cases_combined?.n ?? 16})
            </h3>
            <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-3 mt-3 text-xs">
              <div className="bg-slate-900/60 p-3 rounded-lg border border-slate-700/60">
                <p className="text-slate-400">LOO Out-of-Sample (n={loo?.n ?? 16})</p>
                <p className="text-base font-semibold text-rangeiq-400 mt-0.5">
                  MAE {fmt(loo?.mae_wh_per_km, 1)} Wh/km · MAPE {fmt(loo?.mape_pct, 1)}%
                </p>
                <p className="text-slate-500">Spearman ρ = {fmt(loo?.spearman_rho, 3)}</p>
              </div>
              <div className="bg-slate-900/60 p-3 rounded-lg border border-slate-700/60">
                <p className="text-slate-400">5-Case Calib / Test Split</p>
                <p className="text-base font-semibold text-rangeiq-400 mt-0.5">
                  Calib {fmt(validation.calibration_set?.mape_pct, 1)}% · Test {fmt(validation.test_set?.mape_pct, 1)}%
                </p>
                <p className="text-slate-500">
                  n={validation.calibration_set?.n ?? 5} calib, n={validation.test_set?.n ?? 11} test
                </p>
              </div>
              <div className="bg-slate-900/60 p-3 rounded-lg border border-slate-700/60">
                <p className="text-slate-400">Claimed-Range Baseline (n=16)</p>
                <p className="text-base font-semibold text-amber-400 mt-0.5">
                  MAE {fmt(validation.claimed_baseline?.mae_wh_per_km, 1)} Wh/km · MAPE {fmt(validation.claimed_baseline?.mape_pct, 1)}%
                </p>
                <p className="text-slate-500">Manufacturer MIDC/ARAI baseline</p>
              </div>
              <div className="bg-slate-900/60 p-3 rounded-lg border border-slate-700/60">
                <p className="text-slate-400">Bootstrap 95% CI ({boot?.n?.toLocaleString() ?? '10,000'} resamples)</p>
                <p className="text-base font-semibold text-slate-200 mt-0.5">
                  MAPE [{fmt(boot?.mape_pct?.ci_lower_95, 1)}%, {fmt(boot?.mape_pct?.ci_upper_95, 1)}%]
                </p>
                <p className="text-slate-500">
                  MAE [{fmt(boot?.mae_wh_per_km?.ci_lower_95, 1)}, {fmt(boot?.mae_wh_per_km?.ci_upper_95, 1)}] Wh/km
                </p>
              </div>
            </div>
          </div>

          {validation.results?.length > 0 && (
            <div className="overflow-x-auto max-h-72 overflow-y-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-slate-400 border-b border-slate-700 sticky top-0 bg-slate-800">
                    <th className="py-1.5 text-left pr-4">Model</th>
                    <th className="py-1.5 text-left pr-3">Set</th>
                    <th className="py-1.5 text-right pr-3">Claimed (Wh/km)</th>
                    <th className="py-1.5 text-right pr-3">Measured (Wh/km)</th>
                    <th className="py-1.5 text-right pr-3">Predicted (Wh/km)</th>
                    <th className="py-1.5 text-right">Error (%)</th>
                  </tr>
                </thead>
                <tbody>
                  {validation.results.map((r, i) => (
                    <tr key={i} className="border-b border-slate-800">
                      <td className="py-2 pr-4">{r.ev_name ?? r.model}</td>
                      <td className="py-2 pr-3 text-slate-500">{r.set}</td>
                      <td className="py-2 pr-3 text-right text-amber-400">{fmt(r.claimed_wh_per_km, 1)}</td>
                      <td className="py-2 pr-3 text-right text-slate-300">{fmt(r.measured_wh_per_km, 1)}</td>
                      <td className="py-2 pr-3 text-right text-rangeiq-400">{fmt(r.predicted_wh_per_km, 1)}</td>
                      <td className="py-2 text-right">
                        <span className={Math.abs(r.pct_error ?? 0) > 15 ? 'text-amber-400' : 'text-slate-400'}>
                          {r.pct_error != null ? `${r.pct_error > 0 ? '+' : ''}${r.pct_error.toFixed(1)}%` : '—'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="text-xs text-slate-500">
            Source: Autocar India 28 Apr 2026 road-test edition. Gaadify Tiago EV check is a{' '}
            <strong className="text-amber-300">calibration-set cross-check, not independent</strong>{' '}
            (predicted {fmt(validation.cross_check_gaadify?.predicted_wh_per_km, 1)} vs measured{' '}
            {fmt(validation.cross_check_gaadify?.measured_wh_per_km, 1)} Wh/km).
          </p>
        </div>
      )}

      <div className="bg-slate-800/40 rounded-lg p-4 text-xs text-slate-500">
        Simulated CV figures and road-test figures are always kept separate.
      </div>
    </div>
  )
}
