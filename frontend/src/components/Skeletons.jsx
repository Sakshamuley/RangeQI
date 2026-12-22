/**
 * Skeletons — Light-theme loading states matching actual card layouts.
 */

export function ResultsSkeleton() {
  return (
    <div
      className="space-y-6"
      role="status"
      aria-live="polite"
      aria-label="Checking your route and the weather"
    >
      <div className="space-y-2">
        <p className="font-display text-lg font-semibold text-ink">
          Checking your route and the weather…
        </p>
        <p className="text-sm text-muted">
          Comparing hills, traffic, and real-world range bands for each EV.
        </p>
      </div>

      {/* Trip summary chip skeleton */}
      <div className="h-14 animate-pulse rounded-card border border-line bg-surface" />

      {/* Top verdict cards skeleton */}
      <div className="space-y-4">
        {[0, 1, 2].map((i) => (
          <div
            key={i}
            className="space-y-4 rounded-card border border-line bg-surface p-5 animate-pulse"
          >
            <div className="flex items-start justify-between gap-4">
              <div className="space-y-2">
                <div className="h-5 w-48 rounded-chip bg-ground" />
                <div className="h-4 w-32 rounded-chip bg-ground" />
              </div>
              <div className="h-8 w-28 rounded-full bg-accent-tint" />
            </div>
            <div className="h-8 w-full rounded-full bg-ground" />
            <div className="h-20 w-full rounded-control bg-ground" />
          </div>
        ))}
      </div>
    </div>
  )
}

export function HistorySkeleton() {
  return (
    <div
      className="space-y-4 animate-pulse"
      role="status"
      aria-live="polite"
      aria-label="Loading your past searches"
    >
      <div className="h-8 w-48 rounded-chip bg-line/60" />
      {[0, 1, 2].map((i) => (
        <div
          key={i}
          className="h-24 rounded-card border border-line bg-surface"
        />
      ))}
    </div>
  )
}

export function ChartSkeleton() {
  return (
    <div
      role="status"
      className="flex h-44 animate-pulse items-center justify-center rounded-card border border-line bg-ground text-sm text-muted"
    >
      Loading view…
    </div>
  )
}
