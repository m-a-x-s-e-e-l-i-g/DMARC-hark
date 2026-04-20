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

export const getDomainSummary = (domain) =>
  request(`/domain/${encodeURIComponent(domain)}/summary`)

export const getDomainSources = (domain) =>
  request(`/domain/${encodeURIComponent(domain)}/sources`)

export const getDomainFailures = (domain) =>
  request(`/domain/${encodeURIComponent(domain)}/failures`)

export const getDomainTrend = (domain) =>
  request(`/domain/${encodeURIComponent(domain)}/trend`)

export const triggerIngest = () =>
  request('/ingest', { method: 'POST' })

export const stopIngest = () =>
  request('/ingest/stop', { method: 'POST' })

export const resetDatabase = () =>
  request('/database/reset', { method: 'POST' })

export const getIngestStatus = () =>
  request('/ingest/status')
