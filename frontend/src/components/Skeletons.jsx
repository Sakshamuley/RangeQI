export function ResultsSkeleton() {
  return (
    <div className="space-y-6 animate-pulse" role="status" aria-live="polite" aria-label="Loading EV suitability results">
      <div className="space-y-2">
        <div className="h-8 w-64 bg-slate-800 rounded-lg" />
        <div className="h-4 w-80 bg-slate-800/80 rounded" />
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        {[0, 1, 2].map((i) => (
          <div key={i} className="h-28 bg-slate-800/70 border border-slate-700 rounded-xl p-4" />
        ))}
      </div>
      <div className="space-y-4">
        {[0, 1, 2].map((i) => (
          <div key={i} className="h-44 bg-slate-800/60 border border-slate-700 rounded-xl p-5" />
        ))}
      </div>
    </div>
  )
}

export function HistorySkeleton() {
  return (
    <div className="space-y-4 animate-pulse" role="status" aria-live="polite" aria-label="Loading prediction history">
      <div className="h-8 w-52 bg-slate-800 rounded-lg" />
      {[0, 1, 2].map((i) => (
        <div key={i} className="h-24 bg-slate-800/60 border border-slate-700 rounded-xl" />
      ))}
    </div>
  )
}

export function ChartSkeleton() {
  return (
    <div className="h-44 bg-slate-900/60 border border-slate-700 rounded-xl animate-pulse flex items-center justify-center text-xs text-slate-400">
      Loading chart…
    </div>
  )
}
