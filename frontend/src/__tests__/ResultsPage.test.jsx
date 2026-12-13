import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import ResultsPage from '../pages/ResultsPage'
import * as client from '../api/client'

vi.mock('../api/client', async () => {
  const actual = await vi.importActual('../api/client')
  return {
    ...actual,
    getScan: vi.fn(),
  }
})

const MOCK_OUTPUT = {
  scan_id: 42,
  trip_distance_km: 150.0,
  route_distance_km: 150.0,
  temperature_c: 29.0,
  elevation_gain_m: 320.0,
  elevation_loss_m: 280.0,
  required_km: 165.0,
  rank_by: 'margin',
  round_trip: false,
  feasible_count: 1,
  marginal_count: 1,
  fallback_warnings: ['Weather API unavailable; using seasonal average.'],
  data_quality: {
    level: 'medium',
    note: 'Fallbacks active (1): OpenWeatherMap unavailable (seasonal temperature fallback used).',
    reasons: ['OpenWeatherMap unavailable (seasonal temperature fallback used)'],
  },
  route_profile: [],
  waypoints: [],
  recommendations: [
    {
      ev_model_id: 7,
      model_name: 'Tata Nexon EV 45 kWh',
      variant: 'Long Range',
      body_type: 'compact_suv',
      ex_showroom_price_lakh: 16.99,
      price_date: '2026-10',
      price_assumed: false,
      claimed_range_km: 489,
      claimed_cycle: 'MIDC',
      verified: false,
      predicted_range: { p10: 210.0, p50: 260.0, p90: 310.0 },
      verdict: 'Suitable',
      range_margin_km: 45.0,
      range_margin_pct: 27.3,
      p50_margin_km: 95.0,
      p50_margin_pct: 57.6,
      trip_energy_kwh: 21.5,
      energy_wh_per_km: 143.3,
      trip_cost_inr: 172.0,
      energy_breakdown: {
        aero_wh_per_km: 40, rolling_wh_per_km: 35, gradient_wh_per_km: 5,
        inertia_wh_per_km: 20, regen_wh_per_km: -5, auxiliary_wh_per_km: 8,
        hvac_wh_per_km: 15, total_wh_per_km: 143.3,
      },
      carbon: {
        ev_co2_kg: 15.5, petrol_co2_kg: 23.1, co2_saved_kg: 7.6,
        ev_cost_inr: 172, petrol_cost_inr: 1000, cost_saved_inr: 828,
        trip_distance_km: 150, trip_energy_kwh: 21.5, label: 'illustrative',
      },
      tie_group: 0,
      is_closest: false,
      warnings: ['Cd for Tata Nexon EV 45 kWh is assumed (not published)'],
      data_quality: {
        level: 'low',
        note: 'Estimated specs for Tata Nexon EV 45 kWh: drag coefficient (Cd) assumed.',
        reasons: ['drag coefficient (Cd) assumed'],
      },
    },
    {
      ev_model_id: 2,
      model_name: 'Tata Tiago EV 24 kWh',
      variant: '24 kWh',
      body_type: 'hatchback',
      ex_showroom_price_lakh: null,
      price_assumed: true,
      claimed_range_km: 275,
      claimed_cycle: 'MIDC',
      verified: false,
      predicted_range: { p10: 140.0, p50: 175.0, p90: 210.0 },
      verdict: 'Marginal',
      range_margin_km: -25.0,
      range_margin_pct: -15.2,
      p50_margin_km: 10.0,
      p50_margin_pct: 6.1,
      trip_energy_kwh: 18.0,
      energy_wh_per_km: 120.0,
      trip_cost_inr: 144.0,
      energy_breakdown: {
        aero_wh_per_km: 35, rolling_wh_per_km: 30, gradient_wh_per_km: 5,
        inertia_wh_per_km: 15, regen_wh_per_km: -5, auxiliary_wh_per_km: 8,
        hvac_wh_per_km: 12, total_wh_per_km: 120.0,
      },
      carbon: {
        ev_co2_kg: 13.0, petrol_co2_kg: 23.1, co2_saved_kg: 10.1,
        ev_cost_inr: 144, petrol_cost_inr: 1000, cost_saved_inr: 856,
        trip_distance_km: 150, trip_energy_kwh: 18.0, label: 'illustrative',
      },
      tie_group: 1,
      is_closest: false,
      warnings: [],
      data_quality: {
        level: 'low',
        note: 'Estimated specs for Tata Tiago EV 24 kWh.',
        reasons: [],
      },
    },
  ],
}

describe('ResultsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    client.getScan.mockResolvedValue({
      id: 42,
      created_at: '2026-12-11T10:00:00',
      input: { round_trip: false },
      output: MOCK_OUTPUT,
    })
  })

  it('loads shareable /results/:scanId via getScan, displays verdicts, estimated route, plain-language band and accessible RangeBand', async () => {
    render(
      <MemoryRouter initialEntries={['/results/42']}>
        <Routes>
          <Route path="/results/:scanId" element={<ResultsPage />} />
        </Routes>
      </MemoryRouter>
    )

    expect(await screen.findByText(/EV Suitability Results/i)).toBeInTheDocument()
    expect(client.getScan).toHaveBeenCalledWith('42')

    // Top 3 summary + verdict badges + Estimated route fallback marker
    expect(screen.getByText(/Top 2 Summary/i)).toBeInTheDocument()
    expect(screen.getAllByText(/✓ Suitable/i).length).toBeGreaterThanOrEqual(2)
    expect(screen.getAllByText(/⚡ Marginal/i).length).toBeGreaterThanOrEqual(2)
    expect(screen.getAllByText(/Estimated route/i).length).toBeGreaterThanOrEqual(1)

    // Plain-language band explanation + RangeBand accessible required-distance marker
    expect(screen.getAllByText(/On a bad day about/i, { exact: false }).length).toBeGreaterThanOrEqual(2)
    expect(screen.getAllByText(/Req: 165 km/i).length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText(/✓ P10 covers required 165 km/i).length).toBeGreaterThanOrEqual(2)
  })
})
