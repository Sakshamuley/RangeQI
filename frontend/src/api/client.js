import axios from 'axios'

const SESSION_KEY = 'rangeiq_session_id'

function getOrInitSessionId() {
  try {
    let sid = localStorage.getItem(SESSION_KEY)
    if (!sid) {
      sid = crypto?.randomUUID?.() || `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`
      localStorage.setItem(SESSION_KEY, sid)
    }
    return sid
  } catch {
    return null
  }
}

const api = axios.create({
  baseURL: '/api/v1',
  timeout: 30000,
})

api.interceptors.request.use((config) => {
  const sid = getOrInitSessionId()
  if (sid) {
    config.headers = config.headers || {}
    config.headers['X-Session-Id'] = sid
  }
  return config
})

api.interceptors.response.use((response) => {
  const serverSid = response?.headers?.['x-session-id']
  if (serverSid) {
    try {
      localStorage.setItem(SESSION_KEY, serverSid)
    } catch {
      // ignore storage errors
    }
  }
  return response
})

// ── EV catalogue cache (unfiltered list) ──────────────────────────────────────
let _evModelsCache = null
let _evModelsInflight = null

export function clearEVModelsCache() {
  _evModelsCache = null
  _evModelsInflight = null
}

// ── Recommendation pipeline (primary) ───────────────────────────────────────
export const recommend = (payload) => api.post('/recommend', payload).then((r) => r.data)

// ── Single-model predict ─────────────────────────────────────────────────────
export const predict = (payload) => api.post('/predict', payload).then((r) => r.data)

// ── Geocoding ────────────────────────────────────────────────────────────────
export const geocode = (place) => api.get('/geocode', { params: { place } }).then((r) => r.data)

// ── Catalogue ────────────────────────────────────────────────────────────────
export const getEVModelsWithMeta = (params) =>
  api.get('/ev-models', { params }).then((r) => {
    const raw = r.headers?.['x-price-filter-excluded-null']
    const parsed = raw != null ? parseInt(raw, 10) : 0
    return {
      models: r.data,
      excludedNullCount: Number.isFinite(parsed) && parsed > 0 ? parsed : 0,
    }
  })

export const getEVModels = (params) => {
  const hasFilters = params && Object.values(params).some((v) => v != null && v !== '')
  if (hasFilters) {
    return api.get('/ev-models', { params }).then((r) => r.data)
  }
  if (_evModelsCache) {
    return Promise.resolve(_evModelsCache)
  }
  if (!_evModelsInflight) {
    _evModelsInflight = api
      .get('/ev-models')
      .then((r) => {
        _evModelsCache = r.data
        return r.data
      })
      .finally(() => {
        _evModelsInflight = null
      })
  }
  return _evModelsInflight
}

export const getBodyTypes = () => api.get('/body-types').then((r) => r.data)

// ── Data / results ───────────────────────────────────────────────────────────
export const getBenchmark = () => api.get('/benchmark').then((r) => r.data)
export const getValidation = () => api.get('/validation').then((r) => r.data)
export const getHealth = () => api.get('/health').then((r) => r.data)
export const getHistory = (limit = 20) => api.get('/history', { params: { limit } }).then((r) => r.data)
export const getScan = (id) => api.get(`/scan/${id}`).then((r) => r.data)

export default api
