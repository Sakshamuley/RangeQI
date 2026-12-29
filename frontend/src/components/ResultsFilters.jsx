/**
 * ResultsFilters — Verdict filter, model search, and max price controls.
 */

export default function ResultsFilters({
  verdictFilter,
  onVerdictFilterChange,
  searchQuery,
  onSearchQueryChange,
  maxPrice,
  onMaxPriceChange,
  compareCount,
}) {
  return (
    <section
      aria-label="Filter EVs"
      className="space-y-3 rounded-card border border-line bg-surface p-4"
    >
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div>
          <label htmlFor="filter-verdict" className="mb-1 block text-xs font-medium text-muted">
            Show verdict
          </label>
          <select
            id="filter-verdict"
            value={verdictFilter}
            onChange={(e) => onVerdictFilterChange(e.target.value)}
            className="min-h-[44px] w-full rounded-control border border-line bg-surface px-3 text-sm text-ink focus:border-accent"
          >
            <option value="All">All EVs</option>
            <option value="Suitable">Comfortable</option>
            <option value="Estimate only">Estimate only</option>
            <option value="Marginal">Tight</option>
            <option value="Not suitable">Won&apos;t make it</option>
          </select>
        </div>
        <div>
          <label htmlFor="filter-search" className="mb-1 block text-xs font-medium text-muted">
            Search car name
          </label>
          <input
            id="filter-search"
            type="text"
            placeholder="e.g. Nexon"
            value={searchQuery}
            onChange={(e) => onSearchQueryChange(e.target.value)}
            className="min-h-[44px] w-full rounded-control border border-line bg-surface px-3 text-sm text-ink placeholder:text-muted focus:border-accent"
          />
        </div>
        <div>
          <label htmlFor="filter-max-price" className="mb-1 block text-xs font-medium text-muted">
            Max price (₹ lakh)
          </label>
          <input
            id="filter-max-price"
            type="number"
            inputMode="decimal"
            min={0}
            step={1}
            placeholder="Any"
            value={maxPrice}
            onChange={(e) => onMaxPriceChange(e.target.value)}
            className="min-h-[44px] w-full rounded-control border border-line bg-surface px-3 text-sm text-ink placeholder:text-muted focus:border-accent"
          />
        </div>
      </div>

      {compareCount === 1 && (
        <p className="text-xs font-medium text-accent-deep">
          Pick 1 or 2 more EVs to compare side by side.
        </p>
      )}
    </section>
  )
}
