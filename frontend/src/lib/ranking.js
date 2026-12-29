/**
 * Single source of truth for EV ranking options and tier-preserving sorting.
 * Matches backend `_sort_with_tiebreak` in `app/services/recommend_service.py`.
 */

export const VERDICT_ORDER = {
  Suitable: 0,
  'Estimate only': 0,
  Marginal: 1,
  'Not suitable': 2,
}

export const RANK_OPTIONS = [
  { value: 'price', label: 'Lowest price (among EVs that fit)' },
  { value: 'energy', label: 'Lowest energy used (among EVs that fit)' },
  { value: 'margin', label: 'Safest range cushion' },
]

export function getRankLabel(rankBy) {
  return RANK_OPTIONS.find((opt) => opt.value === rankBy)?.label ?? RANK_OPTIONS[1].label
}

export function getDefaultRankBy(recommendations = []) {
  const hasPublishedPrice = recommendations.some((r) => r.ex_showroom_price_lakh != null)
  return hasPublishedPrice ? 'price' : 'energy'
}

export function sortRecommendations(list, rankBy) {
  return [...list].sort((a, b) => {
    const tierDiff = (VERDICT_ORDER[a.verdict] ?? 2) - (VERDICT_ORDER[b.verdict] ?? 2)
    if (tierDiff !== 0) return tierDiff

    const priceA = a.ex_showroom_price_lakh ?? Number.POSITIVE_INFINITY
    const priceB = b.ex_showroom_price_lakh ?? Number.POSITIVE_INFINITY

    if ((a.verdict === 'Suitable' || a.verdict === 'Estimate only') && rankBy === 'energy') {
      return (
        a.trip_energy_kwh - b.trip_energy_kwh ||
        b.range_margin_km - a.range_margin_km ||
        priceA - priceB ||
        a.model_name.localeCompare(b.model_name)
      )
    }

    if ((a.verdict === 'Suitable' || a.verdict === 'Estimate only') && rankBy === 'price') {
      const missA = a.ex_showroom_price_lakh == null ? 1 : 0
      const missB = b.ex_showroom_price_lakh == null ? 1 : 0
      return (
        missA - missB ||
        priceA - priceB ||
        a.trip_energy_kwh - b.trip_energy_kwh ||
        b.range_margin_km - a.range_margin_km ||
        a.model_name.localeCompare(b.model_name)
      )
    }

    return (
      (a.tie_group ?? 0) - (b.tie_group ?? 0) ||
      a.trip_energy_kwh - b.trip_energy_kwh ||
      priceA - priceB ||
      a.model_name.localeCompare(b.model_name)
    )
  })
}
