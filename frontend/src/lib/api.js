const BASE = '/api'

async function request(path, options = {}) {
  const res = await fetch(`${BASE}${path}`, options)
  if (!res.ok) {
    const text = await res.text()
    throw new Error(`HTTP ${res.status}: ${text}`)
  }
  return res.json()
}

export const getDomains = () => request('/domains')

export const getOverview = () => request('/overview')

export const getDomainSummary = (domain) =>
  request(`/domain/${encodeURIComponent(domain)}/summary`)

export const getDomainSources = (domain) =>
  request(`/domain/${encodeURIComponent(domain)}/sources`)

export const getDomainFailures = (domain) =>
  request(`/domain/${encodeURIComponent(domain)}/failures`)

export const getDomainTrend = (domain) =>
  request(`/domain/${encodeURIComponent(domain)}/trend`)

export const getAlertingSettings = () =>
  request('/alerting/settings')

export const saveAlertingSettings = (settings) =>
  request('/alerting/settings', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(settings ?? {})
  })

export const getAlertingInsights = ({ domain, lookbackDays } = {}) => {
  const params = new URLSearchParams()

  if (domain) {
    params.set('domain', String(domain))
  }

  if (Number.isInteger(lookbackDays)) {
    params.set('lookback_days', String(lookbackDays))
  }

  const query = params.toString()
  return request(`/alerting/insights${query ? `?${query}` : ''}`)
}

export const triggerIngest = () =>
  request('/ingest', { method: 'POST' })

export const stopIngest = () =>
  request('/ingest/stop', { method: 'POST' })

export const resetDatabase = () =>
  request('/database/reset', { method: 'POST' })

export const getIngestStatus = () =>
  request('/ingest/status')

export const getIngestStorage = ({ refresh = false } = {}) => {
  const params = new URLSearchParams()

  if (refresh) {
    params.set('refresh', '1')
  }

  const query = params.toString()
  return request(`/ingest/storage${query ? `?${query}` : ''}`)
}

export const getIngestLogs = ({ runId, sinceId, limit } = {}) => {
  const params = new URLSearchParams()

  if (Number.isInteger(runId)) {
    params.set('run_id', String(runId))
  }

  if (Number.isInteger(sinceId)) {
    params.set('since_id', String(sinceId))
  }

  if (Number.isInteger(limit)) {
    params.set('limit', String(limit))
  }

  const query = params.toString()
  return request(`/ingest/logs${query ? `?${query}` : ''}`)
}

export const getIngestStreamUrl = ({ runId, sinceId } = {}) => {
  const params = new URLSearchParams()

  if (Number.isInteger(runId)) {
    params.set('run_id', String(runId))
  }

  if (Number.isInteger(sinceId)) {
    params.set('since_id', String(sinceId))
  }

  const query = params.toString()
  return `${BASE}/ingest/stream${query ? `?${query}` : ''}`
}
