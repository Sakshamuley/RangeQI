import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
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

function makeRec({
  id,
  name,
  verdict,
  price = null,
  p10 = 200,
  p50 = 250,
  p90 = 300,
  margin = 35,
  energy = 20,
  tieGroup = 0,
}) {
  return {
    ev_model_id: id,
    model_name: name,
    variant: 'Standard',
    body_type: 'compact_suv',
    ex_showroom_price_lakh: price,
    price_date: price != null ? '2026-10' : null,
    price_assumed: price == null,
    claimed_range_km: 400,
    claimed_cycle: 'MIDC',
    verified: false,
    predicted_range: { p10, p50, p90 },
    verdict,
    range_margin_km: margin,
    range_margin_pct: Math.round((margin / 165) * 1000) / 10,
    p50_margin_km: p50 - 165,
    p50_margin_pct: Math.round(((p50 - 165) / 165) * 1000) / 10,
    trip_energy_kwh: energy,
    energy_wh_per_km: Math.round((energy * 1000) / 150),
    trip_cost_inr: Math.round(energy * 8),
    energy_breakdown: {
      aero_wh_per_km: 40,
      rolling_wh_per_km: 35,
      gradient_wh_per_km: 5,
      inertia_wh_per_km: 20,
      regen_wh_per_km: -5,
      auxiliary_wh_per_km: 8,
      hvac_wh_per_km: 15,
      total_wh_per_km: 118,
    },
    carbon: {
      ev_co2_kg: 15.5,
      petrol_co2_kg: 23.1,
      co2_saved_kg: 7.6,
      ev_cost_inr: Math.round(energy * 8),
      petrol_cost_inr: 1000,
      cost_saved_inr: 1000 - Math.round(energy * 8),
      trip_distance_km: 150,
      trip_energy_kwh: energy,
      label: 'illustrative',
    },
    tie_group: tieGroup,
    is_closest: false,
    warnings: [],
    data_quality: { level: 'high', note: 'Published specs', reasons: [] },
  }
}

const FOUR_EV_OUTPUT = {
  scan_id: 99,
  trip_distance_km: 150.0,
  route_distance_km: 150.0,
  temperature_c: 29.0,
  elevation_gain_m: 320.0,
  elevation_loss_m: 280.0,
  required_km: 165.0,
  rank_by: 'price',
  round_trip: false,
  feasible_count: 3,
  marginal_count: 1,
  fallback_warnings: ['Weather API unavailable; using seasonal average.'],
  data_quality: {
    level: 'medium',
    note: 'Fallbacks active (1): OpenWeatherMap unavailable.',
    reasons: ['OpenWeatherMap unavailable'],
  },
  route_profile: [],
  waypoints: [],
  recommendations: [
    makeRec({ id: 1, name: 'Tata Nexon EV 45 kWh', verdict: 'Suitable', price: 16.99, p10: 210, p50: 260, p90: 310, margin: 45, energy: 21.5, tieGroup: 1 }),
    makeRec({ id: 2, name: 'MG ZS EV', verdict: 'Suitable', price: 22.0, p10: 240, p50: 290, p90: 340, margin: 75, energy: 24.0, tieGroup: 0 }),
    makeRec({ id: 3, name: 'Hyundai Creta Electric LR', verdict: 'Suitable', price: 19.5, p10: 220, p50: 270, p90: 320, margin: 55, energy: 19.0, tieGroup: 1 }),
    makeRec({ id: 4, name: 'Tata Tiago EV 24 kWh', verdict: 'Marginal', price: 10.5, p10: 140, p50: 175, p90: 210, margin: -25, energy: 15.0, tieGroup: 2 }),
  ],
}

function renderResults(initialEntry = '/results/99') {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <Routes>
        <Route path="/results/:scanId" element={<ResultsPage />} />
        <Route path="/" element={<div>Home Page</div>} />
      </Routes>
    </MemoryRouter>
  )
}

describe('ResultsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    client.getScan.mockResolvedValue({
      id: 99,
      created_at: '2026-12-11T10:00:00',
      input: { round_trip: false },
      output: FOUR_EV_OUTPUT,
    })
  })

  it('loads shareable /results/:scanId via getScan, displays verdicts, estimated route, and accessible RangeBand', async () => {
    renderResults('/results/99')

    expect(await screen.findByText(/Your route verdict/i)).toBeInTheDocument()
    expect(client.getScan).toHaveBeenCalledWith('99')

    expect(screen.getByText(/Top 3 picks/i)).toBeInTheDocument()
    expect(screen.getAllByText(/Comfortable/i).length).toBeGreaterThanOrEqual(3)
    expect(screen.getAllByText(/Tight/i).length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText(/Estimated route/i).length).toBeGreaterThanOrEqual(1)

    expect(screen.getAllByText(/On a bad day about/i, { exact: false }).length).toBeGreaterThanOrEqual(2)
    expect(screen.getAllByText(/Need 165 km/i).length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText(/Covers 165 km even on a bad day/i).length).toBeGreaterThanOrEqual(2)
  })

  it('shows an error alert when /results/:scanId fails to load', async () => {
    client.getScan.mockRejectedValueOnce(new Error('Network down'))
    renderResults('/results/404')

    expect(await screen.findByRole('alert')).toHaveTextContent(/Could not reach the RangeIQ backend/i)
    expect(screen.getByRole('link', { name: /Start a new route check/i })).toBeInTheDocument()
  })

  it('ranks Top picks and full list via unified Rank EVs by control while preserving verdict tiers', async () => {
    const user = userEvent.setup()
    renderResults('/results/99')
    await screen.findByText(/Your route verdict/i)

    const topSection = screen.getByRole('region', { name: /Top picks/i })
    const getTopHeadings = () => within(topSection).getAllByRole('heading', { level: 3 }).map((h) => h.textContent)

    // Default from backend mock is 'price' (cheapest Suitable EVs first)
    expect(getTopHeadings()).toEqual([
      'Tata Nexon EV 45 kWh',
      'Hyundai Creta Electric LR',
      'MG ZS EV',
    ])

    // Switch to 'energy' (lowest energy Suitable EV first)
    await user.selectOptions(screen.getByLabelText(/Rank EVs by/i), 'energy')
    expect(getTopHeadings()).toEqual([
      'Hyundai Creta Electric LR',
      'Tata Nexon EV 45 kWh',
      'MG ZS EV',
    ])

    // Switch to 'margin' (highest tie_group/margin first)
    await user.selectOptions(screen.getByLabelText(/Rank EVs by/i), 'margin')
    expect(getTopHeadings()).toEqual([
      'MG ZS EV',
      'Hyundai Creta Electric LR',
      'Tata Nexon EV 45 kWh',
    ])
  })

  it('filters by verdict, search query, and max price with widen/clear recovery', async () => {
    const user = userEvent.setup()
    renderResults('/results/99')
    await screen.findByText(/Your route verdict/i)

    const allSection = screen.getByRole('region', { name: /All EVs checked/i })
    const getAllHeadings = () =>
      within(allSection).queryAllByRole('heading', { level: 3 }).map((h) => h.textContent)

    // Verdict filter -> Tight
    await user.selectOptions(screen.getByLabelText(/Show verdict/i), 'Marginal')
    expect(getAllHeadings()).toEqual(['Tata Tiago EV 24 kWh'])

    // Reset verdict -> search
    await user.selectOptions(screen.getByLabelText(/Show verdict/i), 'All')
    await user.type(screen.getByLabelText(/Search car name/i), 'Creta')
    expect(getAllHeadings()).toEqual(['Hyundai Creta Electric LR'])

    // Clear search -> strict max price triggers empty filter recovery
    await user.clear(screen.getByLabelText(/Search car name/i))
    await user.type(screen.getByLabelText(/Max price/i), '8')
    expect(getAllHeadings()).toEqual([])
    expect(screen.getByText(/No EVs match your current filters/i)).toBeInTheDocument()

    // Widen budget by ₹5 lakh -> brings Tiago EV (₹10.5L) back
    await user.click(screen.getByRole('button', { name: /Widen budget by ₹5 lakh/i }))
    expect(getAllHeadings()).toEqual(['Tata Tiago EV 24 kWh'])

    // Clear filters -> restores all 4 EVs
    await user.click(screen.getByLabelText(/Max price/i))
    await user.clear(screen.getByLabelText(/Max price/i))
    expect(getAllHeadings()).toHaveLength(4)
  })

  it('enforces a 3-EV compare limit and renders the side-by-side comparison table', async () => {
    const user = userEvent.setup()
    renderResults('/results/99')
    await screen.findByText(/Your route verdict/i)

    const allSection = screen.getByRole('region', { name: /All EVs checked/i })
    const compareButtons = () => within(allSection).getAllByRole('button', { name: /Compare/i })

    // Select first 3 EVs
    await user.click(compareButtons()[0])
    expect(screen.getByText(/Pick 1 or 2 more EVs to compare side by side/i)).toBeInTheDocument()
    await user.click(compareButtons()[1])
    expect(screen.getByRole('region', { name: /Side-by-side EV comparison/i })).toBeInTheDocument()
    await user.click(compareButtons()[2])

    // 4th EV compare button must now be disabled
    expect(compareButtons()[3]).toBeDisabled()

    // Clearing compare re-enables all buttons and hides the table
    await user.click(screen.getByRole('button', { name: /Clear compare/i }))
    expect(screen.queryByRole('region', { name: /Side-by-side EV comparison/i })).not.toBeInTheDocument()
    expect(compareButtons()[3]).not.toBeDisabled()
  })

  it('explains honestly when max price filter is used and no EV has a confirmed price', async () => {
    const user = userEvent.setup()
    client.getScan.mockResolvedValueOnce({
      id: 100,
      created_at: '2026-12-25T10:00:00',
      input: { round_trip: false },
      output: {
        ...FOUR_EV_OUTPUT,
        scan_id: 100,
        rank_by: 'energy',
        recommendations: FOUR_EV_OUTPUT.recommendations.map((r) => ({
          ...r,
          ex_showroom_price_lakh: null,
          price_date: null,
          price_assumed: true,
        })),
      },
    })
    renderResults('/results/100')
    await screen.findByText(/Your route verdict/i)

    await user.type(screen.getByLabelText(/Max price/i), '20')
    expect(screen.getByText(/prices aren't confirmed yet/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Widen budget/i })).not.toBeInTheDocument()
  })

  it('shows 1 charge stop note and surfaces route + assumed-spec data quality near each verdict', async () => {
    client.getScan.mockResolvedValueOnce({
      id: 101,
      created_at: '2026-12-27T10:00:00',
      input: { round_trip: false },
      output: {
        ...FOUR_EV_OUTPUT,
        scan_id: 101,
        required_km: 200.0,
        data_quality: {
          level: 'low',
          note: 'Fallbacks active',
          reasons: [
            'OSRM routing unavailable (straight-line × 1.3 fallback used)',
            'Open-Elevation unavailable (flat 0 m gradient fallback used)',
            'OpenWeatherMap unavailable (seasonal temperature fallback used)',
          ],
        },
        recommendations: [
          {
            ...makeRec({ id: 1, name: 'Tata Tiago EV 24 kWh', verdict: 'Not suitable', price: 9.74, p10: 140, p50: 175, p90: 210, margin: -60, energy: 15.0 }),
            verdict_detail: 'needs_one_charge_stop',
            data_quality: {
              level: 'low',
              note: 'Estimated specs',
              reasons: ['drag coefficient (Cd) assumed', 'usable battery assumed (0.95 × nominal)'],
            },
          },
        ],
      },
    })
    renderResults('/results/101')
    await screen.findByText(/Your route verdict/i)

    const topSection = screen.getByRole('region', { name: /Top picks/i })
    expect(within(topSection).getByText('1 charge stop')).toBeInTheDocument()
    expect(within(topSection).getByText(/Needs 1 full charge stop on a bad day/i)).toBeInTheDocument()
    expect(within(topSection).getByText(/charger locations are not checked/i)).toBeInTheDocument()

    const dqRow = within(topSection).getByLabelText(/Data quality summary/i)
    expect(within(dqRow).getByText('Fallback route')).toBeInTheDocument()
    expect(within(dqRow).getByText('Flat elevation')).toBeInTheDocument()
    expect(within(dqRow).getByText('Season-avg temp')).toBeInTheDocument()
    expect(within(dqRow).getByText(/Assumed specs \(Cd, usable battery\)/i)).toBeInTheDocument()
  })

  it('shows a clear seat-count empty state when no EV has enough seats', async () => {
    client.getScan.mockResolvedValueOnce({
      id: 102,
      created_at: '2026-12-29T10:00:00',
      input: { round_trip: false, num_passengers: 7 },
      output: {
        ...FOUR_EV_OUTPUT,
        scan_id: 102,
        feasible_count: 0,
        marginal_count: 0,
        recommendations: [],
        fallback_warnings: [
          'No EVs have enough seats for 7 people (including the driver). Try lowering the passenger count.',
        ],
      },
    })
    renderResults('/results/102')
    expect(await screen.findByRole('heading', { name: /No EVs have enough seats/i })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Adjust passengers/i })).toBeInTheDocument()
    expect(screen.queryByText(/No EVs fit your budget filter/i)).not.toBeInTheDocument()
  })

  it('displays Estimate only badge and summary when backend marks fallback verdict', async () => {
    client.getScan.mockResolvedValueOnce({
      id: 103,
      created_at: '2026-12-29T10:00:00',
      input: { round_trip: false },
      output: {
        ...FOUR_EV_OUTPUT,
        scan_id: 103,
        feasible_count: 0,
        marginal_count: 0,
        fallback_warnings: ['OSRM route unavailable. Results are Estimate only.'],
        recommendations: [
          makeRec({ id: 1, name: 'Tata Nexon EV 45 kWh', verdict: 'Estimate only', price: 16.99, p10: 210, p50: 260, p90: 310, margin: 45, energy: 21.5, tieGroup: 0 }),
        ],
      },
    })
    renderResults('/results/103')
    await screen.findByText(/Your route verdict/i)

    const topSection = screen.getByRole('region', { name: /Top picks/i })
    expect(within(topSection).getByText('Estimate only')).toBeInTheDocument()
    expect(within(topSection).queryByText('Comfortable')).not.toBeInTheDocument()
    expect(screen.getByText(/1 estimate only/i)).toBeInTheDocument()
    expect(screen.queryByText(/No EV fits comfortably on a bad day/i)).not.toBeInTheDocument()
  })
})
