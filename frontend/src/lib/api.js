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

function buildDomainRangeQuery({ startTs, endTs } = {}) {
  const params = new URLSearchParams()

  if (Number.isInteger(startTs)) {
    params.set('start_ts', String(startTs))
  }

  if (Number.isInteger(endTs)) {
    params.set('end_ts', String(endTs))
  }

  const query = params.toString()
  return query ? `?${query}` : ''
}

export const getDomainSummary = (domain, rangeOptions = {}) =>
  request(`/domain/${encodeURIComponent(domain)}/summary${buildDomainRangeQuery(rangeOptions)}`)

export const getDomainSources = (domain, rangeOptions = {}) =>
  request(`/domain/${encodeURIComponent(domain)}/sources${buildDomainRangeQuery(rangeOptions)}`)

export const getDomainFailures = (domain, rangeOptions = {}) =>
  request(`/domain/${encodeURIComponent(domain)}/failures${buildDomainRangeQuery(rangeOptions)}`)

export const getDomainTrend = (domain, rangeOptions = {}) =>
  request(`/domain/${encodeURIComponent(domain)}/trend${buildDomainRangeQuery(rangeOptions)}`)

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

export const getQueueWorkflow = () =>
  request('/queue/workflow')

export const saveQueueWorkflowEntry = ({ domain, owner, status, notes, snoozedUntil, updatedBy } = {}) =>
  request('/queue/workflow', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      domain,
      owner,
      status,
      notes,
      snoozed_until: snoozedUntil,
      updated_by: updatedBy,
    })
  })

export const deleteQueueWorkflowEntry = ({ domain, updatedBy } = {}) =>
  request('/queue/workflow', {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      domain,
      updated_by: updatedBy,
    })
  })

export const getDomainChecklists = ({ domain } = {}) => {
  const params = new URLSearchParams()

  if (domain) {
    params.set('domain', String(domain))
  }

  const query = params.toString()
  return request(`/domain/checklist${query ? `?${query}` : ''}`)
}

export const saveDomainChecklist = ({ domain, state, updatedBy } = {}) =>
  request('/domain/checklist', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      domain,
      state,
      updated_by: updatedBy,
    })
  })

export const deleteDomainChecklist = ({ domain, updatedBy } = {}) =>
  request('/domain/checklist', {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      domain,
      updated_by: updatedBy,
    })
  })

export const getSourceTrustOverrides = () =>
  request('/source-trust')

export const saveSourceTrustOverride = ({ sourceIp, trust, expiresAt, updatedBy } = {}) =>
  request('/source-trust', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      source_ip: sourceIp,
      trust,
      expires_at: expiresAt,
      updated_by: updatedBy,
    })
  })

export const deleteSourceTrustOverride = ({ sourceIp, updatedBy } = {}) =>
  request('/source-trust', {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      source_ip: sourceIp,
      updated_by: updatedBy,
    })
  })

export const getAlertingDomainOverrides = () =>
  request('/alerting/overrides')

export const saveAlertingDomainOverride = ({
  domain,
  mode,
  minAnomalyScore,
  minIncidentProbability,
  quietHoursEnabled,
  quietStartHour,
  quietEndHour,
  expiresAt,
  updatedBy,
} = {}) =>
  request('/alerting/overrides', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      domain,
      mode,
      min_anomaly_score: minAnomalyScore,
      min_incident_probability: minIncidentProbability,
      quiet_hours_enabled: quietHoursEnabled,
      quiet_start_hour: quietStartHour,
      quiet_end_hour: quietEndHour,
      expires_at: expiresAt,
      updated_by: updatedBy,
    })
  })

export const deleteAlertingDomainOverride = ({ domain, updatedBy } = {}) =>
  request('/alerting/overrides', {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      domain,
      updated_by: updatedBy,
    })
  })

export const getAlertHistory = ({ limit, outcome, domain, eventType } = {}) => {
  const params = new URLSearchParams()

  if (Number.isInteger(limit)) {
    params.set('limit', String(limit))
  }

  if (outcome) {
    params.set('outcome', String(outcome))
  }

  if (domain) {
    params.set('domain', String(domain))
  }

  if (eventType) {
    params.set('event_type', String(eventType))
  }

  const query = params.toString()
  return request(`/alerting/history${query ? `?${query}` : ''}`)
}

export const appendAlertHistoryEntries = (entries = []) =>
  request('/alerting/history', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ entries })
  })

export const clearAlertHistory = () =>
  request('/alerting/history', { method: 'DELETE' })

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
