/**
 * VerdictBadge — Icon + plain-language word + accessible colour.
 *
 * Maps backend verdicts ("Suitable" / "Marginal" / "Not suitable") to
 * first-time buyer language ("Comfortable" / "Tight" / "Won't make it").
 * Never relies on colour alone.
 */
import { PLAIN_VERDICT_LABELS } from '../lib/verdict'

function CheckCircleIcon({ className = 'h-4 w-4' }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2.1" aria-hidden="true" className={className}>
      <circle cx="10" cy="10" r="7.5" />
      <path strokeLinecap="round" strokeLinejoin="round" d="M6.8 10.2l2.1 2.2 4.3-4.6" />
    </svg>
  )
}

function WarningTriangleIcon({ className = 'h-4 w-4' }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true" className={className}>
      <path strokeLinecap="round" strokeLinejoin="round" d="M10 7v4m0 2.8h.01M8.6 3.5 2.4 14.2a1.6 1.6 0 0 0 1.4 2.4h12.4a1.6 1.6 0 0 0 1.4-2.4L11.4 3.5a1.6 1.6 0 0 0-2.8 0Z" />
    </svg>
  )
}

function XCircleIcon({ className = 'h-4 w-4' }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="2.1" aria-hidden="true" className={className}>
      <circle cx="10" cy="10" r="7.5" />
      <path strokeLinecap="round" d="M7.5 7.5l5 5m0-5l-5 5" />
    </svg>
  )
}

const VERDICT_STYLE = {
  Suitable: { classes: 'bg-accent-tint border-accent text-accent-deep', Icon: CheckCircleIcon },
  suitable: { classes: 'bg-accent-tint border-accent text-accent-deep', Icon: CheckCircleIcon },
  'Estimate only': { classes: 'bg-caution-tint border-caution text-caution-text', Icon: WarningTriangleIcon },
  estimate_only: { classes: 'bg-caution-tint border-caution text-caution-text', Icon: WarningTriangleIcon },
  Marginal: { classes: 'bg-caution-tint border-caution text-caution-text', Icon: WarningTriangleIcon },
  marginal: { classes: 'bg-caution-tint border-caution text-caution-text', Icon: WarningTriangleIcon },
  'Not suitable': { classes: 'bg-danger-tint border-danger text-danger-text', Icon: XCircleIcon },
  not_suitable: { classes: 'bg-danger-tint border-danger text-danger-text', Icon: XCircleIcon },
}

export default function VerdictBadge({ verdict, size = 'md' }) {
  const style = VERDICT_STYLE[verdict] ?? VERDICT_STYLE['Not suitable']
  const label = PLAIN_VERDICT_LABELS[verdict] ?? PLAIN_VERDICT_LABELS['Not suitable']
  const { Icon } = style
  const sizeClass =
    size === 'sm'
      ? 'px-2.5 py-1 text-xs gap-1'
      : 'px-3 py-1.5 text-sm gap-1.5'

  return (
    <span
      className={`inline-flex shrink-0 items-center rounded-full border font-semibold whitespace-nowrap ${sizeClass} ${style.classes}`}
    >
      <Icon className={size === 'sm' ? 'h-3.5 w-3.5 shrink-0' : 'h-4 w-4 shrink-0'} />
      <span>{label}</span>
    </span>
  )
}
