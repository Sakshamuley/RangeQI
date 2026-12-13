import { expect, test } from '@playwright/test'

const MOCK_EVS = [
  { id: 1, model_name: 'MG Comet EV', ex_showroom_price_lakh: null },
  { id: 2, model_name: 'Tata Nexon EV 45 kWh', ex_showroom_price_lakh: null },
]

const MOCK_RECOMMEND = {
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
    note: 'Fallbacks active (1): OpenWeatherMap unavailable.',
    reasons: ['OpenWeatherMap unavailable'],
  },
  route_profile: [],
  waypoints: [],
  recommendations: [
    {
      ev_model_id: 2,
      model_name: 'Tata Nexon EV 45 kWh',
      variant: 'Long Range',
      body_type: 'compact_suv',
      ex_showroom_price_lakh: null,
      price_assumed: true,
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
      data_quality: { level: 'low', note: 'Assumed Cd and area.', reasons: [] },
    },
    {
      ev_model_id: 1,
      model_name: 'MG Comet EV',
      variant: null,
      body_type: 'hatchback',
      ex_showroom_price_lakh: null,
      price_assumed: true,
      claimed_range_km: 230,
      claimed_cycle: 'MIDC',
      verified: false,
      predicted_range: { p10: 130.0, p50: 170.0, p90: 205.0 },
      verdict: 'Marginal',
      range_margin_km: -35.0,
      range_margin_pct: -21.2,
      p50_margin_km: 5.0,
      p50_margin_pct: 3.0,
      trip_energy_kwh: 16.0,
      energy_wh_per_km: 106.7,
      trip_cost_inr: 128.0,
      energy_breakdown: {
        aero_wh_per_km: 30, rolling_wh_per_km: 25, gradient_wh_per_km: 5,
        inertia_wh_per_km: 12, regen_wh_per_km: -4, auxiliary_wh_per_km: 8,
        hvac_wh_per_km: 12, total_wh_per_km: 106.7,
      },
      carbon: {
        ev_co2_kg: 11.5, petrol_co2_kg: 23.1, co2_saved_kg: 11.6,
        ev_cost_inr: 128, petrol_cost_inr: 1000, cost_saved_inr: 872,
        trip_distance_km: 150, trip_energy_kwh: 16.0, label: 'illustrative',
      },
      tie_group: 1,
      is_closest: false,
      warnings: [],
      data_quality: { level: 'low', note: 'Assumed Cd and area.', reasons: [] },
    },
  ],
}

async function attachApiMocks(context) {
  await context.route('**/api/**/ev-models*', (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(MOCK_EVS) })
  )
  await context.route('**/api/**/geocode*', (route) => {
    const url = route.request().url()
    const coords = url.toLowerCase().includes('pune')
      ? { place: 'Pune', lat: 18.5204, lon: 73.8567 }
      : { place: 'Mumbai', lat: 19.076, lon: 72.8777 }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(coords) })
  })
  await context.route('**/api/**/recommend*', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      headers: { 'x-session-id': 'playwright-session-42' },
      body: JSON.stringify(MOCK_RECOMMEND),
    })
  )
  await context.route('**/api/**/scan/42*', (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        id: 42,
        created_at: '2026-12-11T10:00:00',
        input: { round_trip: false },
        output: MOCK_RECOMMEND,
      }),
    })
  )
}

test('submits route search, shows mobile-safe results, and opens /results/42 in a fresh tab', async ({ context }) => {
  await attachApiMocks(context)

  const page = await context.newPage()
  await page.setViewportSize({ width: 375, height: 812 })
  await page.goto('/')

  await page.getByLabel(/^From$/i).fill('Mumbai')
  await page.getByLabel(/^To$/i).fill('Pune')
  await page.getByRole('button', { name: /Find Suitable EVs/i }).click()

  await expect(page).toHaveURL(/\/results\/42$/)
  await expect(page.getByText(/EV Suitability Results/i)).toBeVisible()
  await expect(page.getByText(/Top 2 Summary/i)).toBeVisible()
  await expect(page.getByText(/Estimated route/i).first()).toBeVisible()
  await expect(page.getByText(/On a bad day about 210 km/i).first()).toBeVisible()

  // Verify no horizontal overflow at 375 px mobile width
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > 375)
  expect(overflow).toBe(false)

  // Open the shareable results URL in a fresh tab (no sessionStorage needed)
  const freshTab = await context.newPage()
  await freshTab.goto('/results/42')
  await expect(freshTab.getByText(/EV Suitability Results/i)).toBeVisible()
  await expect(freshTab.getByText(/Tata Nexon EV 45 kWh/i).first()).toBeVisible()
  await expect(freshTab.getByText(/✓ P10 covers required 165 km/i).first()).toBeVisible()
})
