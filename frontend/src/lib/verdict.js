/**
 * Plain-language verdict labels shared across components and helpers
 * (kept separate from VerdictBadge.jsx for React Fast Refresh).
 */

export const PLAIN_VERDICT_LABELS = {
  Suitable: 'Comfortable',
  suitable: 'Comfortable',
  'Estimate only': 'Estimate only',
  estimate_only: 'Estimate only',
  Marginal: 'Tight',
  marginal: 'Tight',
  'Not suitable': "Won't make it",
  not_suitable: "Won't make it",
}

export function getPlainVerdict(verdict) {
  return PLAIN_VERDICT_LABELS[verdict] ?? "Won't make it"
}
