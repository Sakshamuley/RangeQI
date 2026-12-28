import { useEffect, useState } from 'react'
import { Link, NavLink, Route, Routes, useLocation } from 'react-router-dom'
import InputPage from './pages/InputPage'
import ResultsPage from './pages/ResultsPage'
import BenchmarkPage from './pages/BenchmarkPage'
import HistoryPage from './pages/HistoryPage'
import AboutPage from './pages/AboutPage'
import { ESTIMATE_DISCLAIMER } from './lib/disclaimers'

const PRIMARY_LINKS = [
  { to: '/', label: 'Plan my route', end: true, hash: null },
  { to: '/about#how-it-works', label: 'How it works', end: false, hash: '#how-it-works' },
  { to: '/about#accuracy', label: 'Our accuracy', end: false, hash: '#accuracy' },
]

function BoltIcon({ className = 'w-5 h-5' }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="currentColor"
      aria-hidden="true"
      className={className}
    >
      <path d="M13.2 2.5a1 1 0 0 0-1.8-.3L4.9 12.1A1 1 0 0 0 5.7 13.7h5.1l-.9 7.8a1 1 0 0 0 1.8.6l7.4-10.2a1 1 0 0 0-.8-1.6h-5.3l.2-7.8Z" />
    </svg>
  )
}

function MenuIcon({ open }) {
  return open ? (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true" className="w-6 h-6">
      <path strokeLinecap="round" d="M6 6l12 12M18 6L6 18" />
    </svg>
  ) : (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true" className="w-6 h-6">
      <path strokeLinecap="round" d="M4 7h16M4 12h16M4 17h16" />
    </svg>
  )
}

function NotFoundPage() {
  return (
    <section className="mx-auto max-w-md rounded-modal border border-line bg-surface p-6 text-center md:p-8">
      <h1 className="font-display text-2xl font-bold text-ink">Page not found</h1>
      <p className="mt-2 text-base text-muted">
        That link doesn&apos;t exist or may have moved. Start again to check your daily route.
      </p>
      <Link
        to="/"
        className="mt-6 inline-flex min-h-[44px] items-center justify-center rounded-control bg-accent px-5 py-3 text-sm font-semibold text-white transition hover:bg-accent-deep"
      >
        Plan my route
      </Link>
    </section>
  )
}

export default function App() {
  const [openMenuRoute, setOpenMenuRoute] = useState(null)
  const location = useLocation()
  const routeKey = `${location.pathname}${location.hash}`
  const menuOpen = openMenuRoute === routeKey

  // Handle hash scrolling when route changes
  useEffect(() => {
    if (location.hash) {
      const target = document.getElementById(location.hash.slice(1))
      if (target) {
        target.scrollIntoView({ behavior: 'smooth', block: 'start' })
        return
      }
    }
    window.scrollTo({ top: 0, behavior: 'auto' })
  }, [location.pathname, location.hash])

  // Close mobile menu with Escape key
  useEffect(() => {
    if (!menuOpen) return
    const onKeyDown = (e) => {
      if (e.key === 'Escape') setOpenMenuRoute(null)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [menuOpen])

  const isLinkActive = (item) => {
    if (item.end) return location.pathname === '/'
    if (item.hash) {
      if (location.pathname !== '/about') return false
      if (item.hash === '#how-it-works') {
        return location.hash === '#how-it-works' || location.hash === ''
      }
      return location.hash === item.hash
    }
    return location.pathname.startsWith(item.to)
  }

  const desktopLinkClass = (active) =>
    `inline-flex min-h-[44px] items-center rounded-control px-4 text-sm font-medium transition ${
      active
        ? 'bg-accent-tint text-accent-deep underline decoration-2 underline-offset-4'
        : 'text-muted hover:bg-ground hover:text-ink'
    }`

  const mobileLinkClass = (active) =>
    `flex min-h-[48px] w-full items-center justify-between rounded-control px-4 text-base font-medium transition ${
      active
        ? 'border-l-4 border-accent bg-accent-tint text-accent-deep'
        : 'text-ink hover:bg-ground'
    }`

  return (
    <div className="flex min-h-screen flex-col overflow-x-hidden bg-ground text-ink">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[60] focus:inline-flex focus:min-h-[44px] focus:items-center focus:rounded-control focus:bg-accent focus:px-4 focus:text-sm focus:font-semibold focus:text-white"
      >
        Skip to content
      </a>

      <header className="sticky top-0 z-50 border-b border-line bg-surface/95 backdrop-blur">
        <div className="mx-auto flex min-h-[64px] max-w-5xl items-center justify-between gap-4 px-4 py-2 md:px-6">
          <Link
            to="/"
            className="inline-flex min-h-[44px] items-center gap-2 rounded-control pr-2 text-ink"
            aria-label="RangeIQ — home"
          >
            <span className="inline-flex h-8 w-8 items-center justify-center rounded-chip bg-accent text-white">
              <BoltIcon className="h-5 w-5" />
            </span>
            <span className="font-display text-xl font-bold tracking-tight text-ink">
              RangeIQ
            </span>
          </Link>

          <nav aria-label="Main navigation" className="hidden items-center gap-2 md:flex">
            {PRIMARY_LINKS.map((item) => {
              const active = isLinkActive(item)
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  aria-current={active ? 'page' : undefined}
                  className={desktopLinkClass(active)}
                >
                  {item.label}
                </NavLink>
              )
            })}
          </nav>

          <button
            type="button"
            onClick={() => setOpenMenuRoute((prev) => (prev === routeKey ? null : routeKey))}
            aria-expanded={menuOpen}
            aria-controls="mobile-nav"
            aria-label={menuOpen ? 'Close navigation menu' : 'Open navigation menu'}
            className="inline-flex h-11 w-11 items-center justify-center rounded-control border border-line bg-surface text-ink transition hover:bg-ground md:hidden"
          >
            <MenuIcon open={menuOpen} />
          </button>
        </div>

        {menuOpen && (
          <nav
            id="mobile-nav"
            aria-label="Mobile navigation"
            className="border-t border-line bg-surface px-4 pb-4 pt-2 md:hidden"
          >
            <ul className="flex flex-col gap-1">
              {PRIMARY_LINKS.map((item) => {
                const active = isLinkActive(item)
                return (
                  <li key={item.to}>
                    <Link
                      to={item.to}
                      onClick={() => setOpenMenuRoute(null)}
                      aria-current={active ? 'page' : undefined}
                      className={mobileLinkClass(active)}
                    >
                      <span>{item.label}</span>
                      {active && (
                        <span className="text-xs font-semibold text-accent-deep">
                          Current
                        </span>
                      )}
                    </Link>
                  </li>
                )
              })}
            </ul>
          </nav>
        )}
      </header>

      <main
        id="main-content"
        className="mx-auto w-full max-w-5xl flex-1 px-4 py-6 md:px-6 md:py-10"
      >
        <Routes>
          <Route path="/" element={<InputPage />} />
          <Route path="/results" element={<ResultsPage />} />
          <Route path="/results/:scanId" element={<ResultsPage />} />
          <Route path="/benchmark" element={<BenchmarkPage />} />
          <Route path="/history" element={<HistoryPage />} />
          <Route path="/about" element={<AboutPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </main>

      <footer className="border-t border-line bg-surface">
        <div className="mx-auto max-w-5xl space-y-4 px-4 py-6 text-sm text-muted md:px-6">
          <p className="rounded-control border border-line bg-ground px-3.5 py-2.5 text-xs leading-relaxed text-muted">
            <strong className="font-semibold text-ink">Important:</strong>{' '}
            {ESTIMATE_DISCLAIMER}{' '}
            Actual range varies with traffic, driving style, terrain, battery condition, and weather.
            Searches are anonymous and stored trips are purged after 30 days.
          </p>
          <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
            <div>
              <p className="font-display font-semibold text-ink">RangeIQ</p>
              <p className="mt-0.5 text-muted">
                Will this EV actually make your daily route?
              </p>
            </div>
            <nav aria-label="Footer navigation" className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <Link
                to="/history"
                className="inline-flex min-h-[44px] items-center rounded-control px-3 text-muted underline-offset-4 hover:text-ink hover:underline"
              >
                Past searches
              </Link>
              <Link
                to="/benchmark"
                className="inline-flex min-h-[44px] items-center rounded-control px-3 text-muted underline-offset-4 hover:text-ink hover:underline"
              >
                Accuracy benchmark
              </Link>
              <Link
                to="/about#accuracy"
                className="inline-flex min-h-[44px] items-center rounded-control px-3 text-muted underline-offset-4 hover:text-ink hover:underline"
              >
                Limitations
              </Link>
            </nav>
          </div>
        </div>
      </footer>
    </div>
  )
}
