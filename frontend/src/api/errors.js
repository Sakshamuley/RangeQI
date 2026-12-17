/**
 * Shared API error formatter for timeouts, rate limits, network errors, and backend failures.
 */
export function formatApiError(err, fallback = 'Something went wrong. Please try again.') {
  if (!err) return fallback

  if (err.code === 'ECONNABORTED' || /timeout/i.test(err.message || '')) {
    return 'Request timed out — the server or route service took too long. Please try again.'
  }

  const status = err.response?.status
  const detail = err.response?.data?.detail

  if (!err.response) {
    return 'Could not reach the RangeIQ backend. Please check that the server is running and try again.'
  }

  if (status === 429) {
    return typeof detail === 'string' && detail
      ? detail
      : 'Rate limit exceeded. Please wait a minute before trying again.'
  }

  if (status === 404) {
    return typeof detail === 'string' && detail
      ? detail
      : 'Requested scan or location was not found.'
  }

  if (status === 422 && Array.isArray(detail)) {
    const msgs = detail.map((d) => d.msg || JSON.stringify(d)).join('; ')
    return `Invalid input: ${msgs}`
  }

  if (status >= 502) {
    return typeof detail === 'string' && detail
      ? detail
      : 'Upstream routing or elevation service is temporarily unavailable. Please try again.'
  }

  if (typeof detail === 'string' && detail) return detail
  return err.message || fallback
}
