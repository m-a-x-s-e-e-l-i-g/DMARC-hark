<script>
  import { onMount } from 'svelte'
  import {
    appendAlertHistoryEntries,
    clearAlertHistory as clearAlertHistoryApi,
    deleteAlertingDomainOverride,
    getAlertHistory,
    getAlertingDomainOverrides,
    saveAlertingDomainOverride,
  } from '../api.js'

  let {
    domains = [],
    settings = null,
    insights = null,
    loading = false,
    saving = false,
    error = null,
    onSaveSettings = async () => {},
    onRefreshInsights = async () => {}
  } = $props()

  let enabled = $state(false)
  let recipientsText = $state('')
  let minAnomalyScore = $state(60)
  let minIncidentProbability = $state(0.65)
  let sendFrequency = $state('daily')
  let sendOnNewRiskySource = $state(true)
  let sendOnPolicyAdvice = $state(true)
  let capEnabled = $state(true)
  let maxAlertsPerDay = $state(30)
  let domainFilter = $state('')
  let alertHistory = $state([])
  let historyOutcomeFilter = $state('all')
  let domainOverrides = $state({})
  let overrideDomain = $state('')
  let overrideMode = $state('inherit')
  let overrideMinAnomaly = $state('')
  let overrideMinIncident = $state('')
  let quietHoursEnabled = $state(false)
  let quietStartHour = $state(22)
  let quietEndHour = $state(6)

  const ALERT_ACK_HOURS = 6

  const insightRows = $derived(Array.isArray(insights?.domains) ? insights.domains : [])
  const insightSummary = $derived(insights?.summary ?? {})
  const filteredInsights = $derived(
    domainFilter ? insightRows.filter((row) => row.domain === domainFilter) : insightRows
  )
  const alertLifecycleByDomain = $derived.by(() => buildAlertLifecycleState(alertHistory))

  const alertPreview = $derived(
    buildAlertPreview(filteredInsights, {
      enabled,
      minAnomalyScore,
      minIncidentProbability,
      sendOnNewRiskySource,
      sendOnPolicyAdvice,
      sendFrequency,
      capEnabled,
      maxAlertsPerDay,
      domainOverrides,
      lifecycleByDomain: alertLifecycleByDomain,
    })
  )

  const lifecycleSummary = $derived.by(() => {
    const bucket = {
      active: 0,
      acknowledged: 0,
      snoozed: 0,
      escalated: 0,
      resolved: 0,
    }

    for (const row of insightRows) {
      const state = lifecycleStateForDomain(row?.domain)
      bucket[state.status] = (bucket[state.status] ?? 0) + 1
    }

    return bucket
  })

  const filteredAlertHistory = $derived.by(() => {
    if (historyOutcomeFilter === 'all') {
      return alertHistory
    }

    return alertHistory.filter((entry) => entry.outcome === historyOutcomeFilter)
  })

  $effect(() => {
    if (!settings) {
      return
    }

    enabled = Boolean(settings.enabled)
    recipientsText = Array.isArray(settings.recipients) ? settings.recipients.join(', ') : ''
    minAnomalyScore = Number(settings.min_anomaly_score ?? 60)
    minIncidentProbability = Number(settings.min_incident_probability ?? 0.65)
    sendFrequency = String(settings.send_frequency ?? 'daily')
    sendOnNewRiskySource = Boolean(settings.send_on_new_risky_source ?? true)
    sendOnPolicyAdvice = Boolean(settings.send_on_policy_advice ?? true)
  })

  function toPercent(probability) {
    return `${Math.round(Number(probability ?? 0) * 100)}%`
  }

  function anomalyClass(level) {
    if (level === 'critical') return 'critical'
    if (level === 'watch') return 'watch'
    return 'healthy'
  }

  function formatCount(value) {
    return Number(value ?? 0).toLocaleString()
  }

  function formatFloat(value, digits = 2) {
    return Number(value ?? 0).toFixed(digits)
  }

  function toNumber(value, fallback = 0) {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : fallback
  }

  function clampNumber(value, minimum, maximum) {
    return Math.max(minimum, Math.min(maximum, value))
  }

  function toTimestampMs(value) {
    if (value == null) {
      return null
    }

    if (typeof value === 'number' && Number.isFinite(value)) {
      return value
    }

    const raw = String(value)
    const normalized = raw.includes('T') ? raw : raw.replace(' ', 'T')
    const withTimezone = /[zZ]|[+-]\d\d:\d\d$/.test(normalized)
      ? normalized
      : `${normalized}Z`

    const parsed = Date.parse(withTimezone)
    return Number.isFinite(parsed) ? parsed : null
  }

  function buildAlertLifecycleState(historyEntries) {
    const rows = Array.isArray(historyEntries) ? historyEntries : []
    const nowMs = Date.now()
    const byDomain = {}

    for (const entry of rows) {
      const domain = String(entry?.domain ?? '').trim()
      if (!domain || byDomain[domain]) {
        continue
      }

      const metadata = entry?.metadata && typeof entry.metadata === 'object'
        ? entry.metadata
        : {}
      const eventType = String(metadata.event_type ?? '').trim().toLowerCase()
      if (eventType !== 'lifecycle') {
        continue
      }

      const action = String(metadata.lifecycle_action ?? '').trim().toLowerCase()
      const untilRaw = metadata.until ?? metadata.snoozed_until ?? metadata.ack_until ?? null
      const untilMs = toTimestampMs(untilRaw)

      let status = 'active'
      if (action === 'acknowledge') {
        status = untilMs && untilMs > nowMs ? 'acknowledged' : 'active'
      } else if (action === 'snooze') {
        status = untilMs && untilMs > nowMs ? 'snoozed' : 'active'
      } else if (action === 'escalate') {
        status = 'escalated'
      } else if (action === 'resolve') {
        status = 'resolved'
      } else if (action === 'reopen') {
        status = 'active'
      }

      byDomain[domain] = {
        status,
        action,
        untilMs,
        untilIso: untilMs ? new Date(untilMs).toISOString() : null,
        updatedAt: entry?.created_at ?? null,
        reason: entry?.reason ?? null,
      }
    }

    return byDomain
  }

  function lifecycleStateForDomain(domain) {
    const key = String(domain ?? '').trim()
    const state = key ? alertLifecycleByDomain?.[key] : null

    if (!state || typeof state !== 'object') {
      return {
        status: 'active',
        action: 'none',
        untilMs: null,
        untilIso: null,
        updatedAt: null,
        reason: null,
      }
    }

    return {
      status: state.status ?? 'active',
      action: state.action ?? 'none',
      untilMs: state.untilMs ?? null,
      untilIso: state.untilIso ?? null,
      updatedAt: state.updatedAt ?? null,
      reason: state.reason ?? null,
    }
  }

  function lifecycleStatusLabel(state) {
    const status = String(state?.status ?? 'active')
    if (status === 'acknowledged') {
      return 'Acknowledged'
    }
    if (status === 'snoozed') {
      return 'Snoozed'
    }
    if (status === 'escalated') {
      return 'Escalated'
    }
    if (status === 'resolved') {
      return 'Resolved'
    }
    return 'Active'
  }

  function lifecycleSnoozeLabel(state) {
    if (!state?.untilIso || (state.status !== 'acknowledged' && state.status !== 'snoozed')) {
      return null
    }

    return `Until ${formatHistoryTime(state.untilIso)}`
  }

  function lifecycleActionEntry(domain, action, options = {}) {
    const now = new Date()
    const nowIso = now.toISOString()
    const normalizedDomain = String(domain ?? '').trim()

    let outcome = 'sent'
    let triggerSummary = `Lifecycle: ${action}`
    let reason = 'Lifecycle event recorded.'
    const metadata = {
      event_type: 'lifecycle',
      lifecycle_action: action,
      operator: 'ui',
    }

    if (action === 'acknowledge') {
      const hours = Math.max(1, Math.round(toNumber(options.hours, ALERT_ACK_HOURS)))
      const until = new Date(now.getTime() + (hours * 60 * 60 * 1000)).toISOString()
      metadata.until = until
      metadata.ack_until = until
      outcome = 'suppressed'
      reason = `Acknowledged for ${hours}h.`
    } else if (action === 'snooze') {
      const hours = Math.max(1, Math.round(toNumber(options.hours, 24)))
      const until = new Date(now.getTime() + (hours * 60 * 60 * 1000)).toISOString()
      metadata.until = until
      metadata.snoozed_until = until
      outcome = 'suppressed'
      reason = `Snoozed for ${hours}h.`
    } else if (action === 'escalate') {
      outcome = 'sent'
      triggerSummary = 'Lifecycle: escalation'
      reason = 'Escalated to incident response workflow.'
      metadata.escalation_level = 'ops'
    } else if (action === 'resolve') {
      outcome = 'suppressed'
      reason = 'Marked resolved by operator.'
    } else if (action === 'reopen') {
      outcome = 'sent'
      reason = 'Reopened alert flow for this domain.'
    }

    return {
      created_at: nowIso,
      domain: normalizedDomain,
      outcome,
      trigger_summary: triggerSummary,
      reason,
      metadata,
    }
  }

  function applyLifecycleAction(domain, action, options = {}) {
    const normalizedDomain = String(domain ?? '').trim()
    if (!normalizedDomain) {
      return
    }

    recordAlertHistory([
      lifecycleActionEntry(normalizedDomain, action, options)
    ])
  }

  function acknowledgeDomainAlert(domain) {
    applyLifecycleAction(domain, 'acknowledge', { hours: ALERT_ACK_HOURS })
  }

  function snoozeDomainAlert(domain, hours) {
    applyLifecycleAction(domain, 'snooze', { hours })
  }

  function escalateDomainAlert(domain) {
    applyLifecycleAction(domain, 'escalate')
  }

  function resolveDomainAlert(domain) {
    applyLifecycleAction(domain, 'resolve')
  }

  function reopenDomainAlert(domain) {
    applyLifecycleAction(domain, 'reopen')
  }

  const dayLabelFormatter = new Intl.DateTimeFormat('en-GB', {
    weekday: 'short',
    day: '2-digit',
    month: 'short',
  })

  function addDays(date, days) {
    const next = new Date(date)
    next.setDate(next.getDate() + days)
    return next
  }

  function formatDayLabel(date) {
    return dayLabelFormatter.format(date)
  }

  function isActionablePolicyRecommendation(recommendation) {
    const normalized = String(recommendation ?? '').trim().toLowerCase()
    if (!normalized) {
      return false
    }
    return !normalized.startsWith('keep current')
  }

  function defaultDomainOverride() {
    return {
      mode: 'inherit',
      min_anomaly_score: null,
      min_incident_probability: null,
      quiet_hours_enabled: false,
      quiet_start_hour: 22,
      quiet_end_hour: 6,
    }
  }

  function getDomainOverride(domain) {
    const raw = domainOverrides?.[domain]
    if (!raw || typeof raw !== 'object') {
      return defaultDomainOverride()
    }

    return {
      ...defaultDomainOverride(),
      ...raw,
    }
  }

  async function loadPersistedAlertingData() {
    const [historyResult, overridesResult] = await Promise.allSettled([
      getAlertHistory({ limit: 250 }),
      getAlertingDomainOverrides(),
    ])

    if (historyResult.status === 'fulfilled') {
      const historyRows = historyResult.value?.events
      alertHistory = Array.isArray(historyRows) ? historyRows : []
    } else {
      alertHistory = []
    }

    if (overridesResult.status === 'fulfilled') {
      const overrideRows = overridesResult.value?.entries
      domainOverrides = overrideRows && typeof overrideRows === 'object' ? overrideRows : {}
    } else {
      domainOverrides = {}
    }
  }

  function selectOverrideDomain(domain) {
    overrideDomain = domain
    if (!domain) {
      overrideMode = 'inherit'
      overrideMinAnomaly = ''
      overrideMinIncident = ''
      quietHoursEnabled = false
      quietStartHour = 22
      quietEndHour = 6
      return
    }

    const override = getDomainOverride(domain)
    overrideMode = String(override.mode ?? 'inherit')
    overrideMinAnomaly = override.min_anomaly_score == null ? '' : String(override.min_anomaly_score)
    overrideMinIncident = override.min_incident_probability == null ? '' : String(override.min_incident_probability)
    quietHoursEnabled = Boolean(override.quiet_hours_enabled)
    quietStartHour = Number(override.quiet_start_hour ?? 22)
    quietEndHour = Number(override.quiet_end_hour ?? 6)
  }

  async function saveOverrideForDomain() {
    if (!overrideDomain) {
      return
    }

    const anomalyThreshold = overrideMinAnomaly === ''
      ? null
      : clampNumber(toNumber(overrideMinAnomaly, minAnomalyScore), 0, 100)
    const incidentThreshold = overrideMinIncident === ''
      ? null
      : clampNumber(toNumber(overrideMinIncident, minIncidentProbability), 0, 1)

    const previousOverrides = domainOverrides
    const nextOverrides = {
      ...domainOverrides,
      [overrideDomain]: {
        mode: overrideMode,
        min_anomaly_score: anomalyThreshold,
        min_incident_probability: incidentThreshold,
        quiet_hours_enabled: quietHoursEnabled,
        quiet_start_hour: clampNumber(toNumber(quietStartHour, 22), 0, 23),
        quiet_end_hour: clampNumber(toNumber(quietEndHour, 6), 0, 23),
        updated_at: new Date().toISOString(),
      },
    }
    domainOverrides = nextOverrides

    try {
      await saveAlertingDomainOverride({
        domain: overrideDomain,
        mode: overrideMode,
        minAnomalyScore: anomalyThreshold,
        minIncidentProbability: incidentThreshold,
        quietHoursEnabled,
        quietStartHour: clampNumber(toNumber(quietStartHour, 22), 0, 23),
        quietEndHour: clampNumber(toNumber(quietEndHour, 6), 0, 23),
      })
    } catch {
      domainOverrides = previousOverrides
    }
  }

  async function clearOverrideForDomain() {
    if (!overrideDomain) {
      return
    }

    const previousOverrides = domainOverrides
    const next = { ...domainOverrides }
    delete next[overrideDomain]
    domainOverrides = next

    try {
      await deleteAlertingDomainOverride({ domain: overrideDomain })
    } catch {
      domainOverrides = previousOverrides
    }

    selectOverrideDomain(overrideDomain)
  }

  function recordAlertHistory(entries) {
    if (!Array.isArray(entries) || entries.length === 0) {
      return
    }

    alertHistory = [...entries, ...alertHistory].slice(0, 250)
    void appendAlertHistoryEntries(entries)
  }

  function runDeliverySimulation() {
    const nowIso = new Date().toISOString()
    const entries = []

    const rankedDomains = [...(alertPreview.domainBreakdown ?? [])]
    const capLimit = capEnabled ? Math.max(1, Math.round(toNumber(maxAlertsPerDay, 30))) : Number.POSITIVE_INFINITY

    rankedDomains.forEach((row, index) => {
      if (row.reasonCount <= 0 && !row.suppressionReason) {
        return
      }

      const triggerLabel = row.reasons.map((reason) => reason.shortLabel).join(', ') || 'No trigger detail'
      let outcome = enabled ? 'sent' : 'suppressed'
      let reason = enabled ? 'Simulation sent' : 'Alerting disabled in settings'

      if (enabled && index >= capLimit) {
        outcome = 'suppressed'
        reason = 'Suppressed by daily cap simulation'
      } else if (enabled && row.suppressionReason) {
        outcome = 'suppressed'
        reason = row.suppressionReason
      } else if (enabled && row.reasonCount >= 3 && index % 5 === 0) {
        outcome = 'failed'
        reason = 'Delivery simulation injected a transient send failure'
      }

      entries.push({
        id: `${Date.now()}-${index}-${row.domain}`,
        created_at: nowIso,
        domain: row.domain,
        outcome,
        trigger_summary: triggerLabel,
        reason,
      })
    })

    if (entries.length === 0) {
      entries.push({
        id: `${Date.now()}-clear`,
        created_at: nowIso,
        domain: domainFilter || 'all-domains',
        outcome: 'suppressed',
        trigger_summary: 'No matching triggers',
        reason: 'Simulation found no domains crossing active thresholds',
      })
    }

    recordAlertHistory(entries)
  }

  function clearAlertHistory() {
    alertHistory = []
    void clearAlertHistoryApi()
  }

  function formatHistoryTime(value) {
    const date = new Date(value)
    if (Number.isNaN(date.getTime())) {
      return value
    }

    return date.toLocaleString([], {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    })
  }

  onMount(() => {
    void loadPersistedAlertingData()

    if (domains.length > 0) {
      selectOverrideDomain(domains[0])
    }
  })

  $effect(() => {
    const availableDomains = domains
    if (!Array.isArray(availableDomains) || availableDomains.length === 0) {
      return
    }

    if (!overrideDomain || !availableDomains.includes(overrideDomain)) {
      selectOverrideDomain(availableDomains[0])
    }
  })

  function buildAlertPreview(rows, options = {}) {
    const domains = Array.isArray(rows) ? rows : []
    const totalDomains = domains.length
    const anomalyThreshold = clampNumber(toNumber(options.minAnomalyScore, 60), 0, 100)
    const incidentThreshold = clampNumber(toNumber(options.minIncidentProbability, 0.65), 0, 1)
    const frequency = String(options.sendFrequency ?? 'daily').toLowerCase()
    const previewEnabled = Boolean(options.enabled)
    const capIsEnabled = Boolean(options.capEnabled)
    const capLimit = Math.max(1, Math.round(toNumber(options.maxAlertsPerDay, 30)))
    const horizonDays = 7
    const domainOverridesState = options.domainOverrides && typeof options.domainOverrides === 'object'
      ? options.domainOverrides
      : {}
    const lifecycleByDomain = options.lifecycleByDomain && typeof options.lifecycleByDomain === 'object'
      ? options.lifecycleByDomain
      : {}

    function getLifecycleState(domain) {
      const key = String(domain ?? '').trim()
      const raw = lifecycleByDomain?.[key]
      if (!raw || typeof raw !== 'object') {
        return { status: 'active', untilMs: null, untilIso: null }
      }

      return {
        status: String(raw.status ?? 'active').trim().toLowerCase(),
        untilMs: raw.untilMs ?? null,
        untilIso: raw.untilIso ?? null,
      }
    }

    function lifecycleSuppression(domain) {
      const state = getLifecycleState(domain)
      const nowMs = Date.now()

      if (state.status === 'resolved') {
        return { suppressed: true, reason: 'Suppressed because this alert is marked resolved.' }
      }

      if ((state.status === 'acknowledged' || state.status === 'snoozed') && state.untilMs && state.untilMs > nowMs) {
        const untilLabel = state.untilIso ? formatHistoryTime(state.untilIso) : 'later'
        const prefix = state.status === 'acknowledged' ? 'Acknowledged' : 'Snoozed'
        return { suppressed: true, reason: `${prefix} until ${untilLabel}.` }
      }

      return { suppressed: false, reason: null }
    }

    function getDomainOverrideState(domain) {
      const raw = domainOverridesState?.[domain]
      if (!raw || typeof raw !== 'object') {
        return null
      }

      return raw
    }

    function isQuietHoursSuppressed(override) {
      if (!override || !override.quiet_hours_enabled) {
        return false
      }

      const start = clampNumber(toNumber(override.quiet_start_hour, 22), 0, 23)
      const end = clampNumber(toNumber(override.quiet_end_hour, 6), 0, 23)
      const currentHour = new Date().getHours()

      if (start === end) {
        return true
      }

      if (start < end) {
        return currentHour >= start && currentHour < end
      }

      return currentHour >= start || currentHour < end
    }

    function isDomainSuppressed(row) {
      const lifecycle = lifecycleSuppression(row?.domain)
      if (lifecycle.suppressed) {
        return lifecycle
      }

      const override = getDomainOverrideState(row?.domain)
      if (!override) {
        return { suppressed: false, reason: null }
      }

      if (String(override.mode) === 'force_off') {
        return { suppressed: true, reason: 'Suppressed by per-domain force-off override' }
      }

      if (isQuietHoursSuppressed(override)) {
        return { suppressed: true, reason: 'Suppressed during configured quiet hours' }
      }

      return { suppressed: false, reason: null }
    }

    function resolveAnomalyThreshold(row) {
      const override = getDomainOverrideState(row?.domain)
      if (override?.min_anomaly_score == null || override.min_anomaly_score === '') {
        return anomalyThreshold
      }

      return clampNumber(toNumber(override.min_anomaly_score, anomalyThreshold), 0, 100)
    }

    function resolveIncidentThreshold(row) {
      const override = getDomainOverrideState(row?.domain)
      if (override?.min_incident_probability == null || override.min_incident_probability === '') {
        return incidentThreshold
      }

      return clampNumber(toNumber(override.min_incident_probability, incidentThreshold), 0, 1)
    }

    function projectedIncidentProbability(row, dayOffset = 0) {
      const baseIncident = toNumber(row?.forecast?.incident_probability, 0)
      const recentFailRate = toNumber(row?.anomaly?.metrics?.recent_fail_rate, 0)
      const predictedFailRate = toNumber(row?.forecast?.predicted_fail_rate_next_week, recentFailRate)
      const failDrift = clampNumber((predictedFailRate - recentFailRate) / 180, -0.22, 0.22)
      return clampNumber(baseIncident + (failDrift * dayOffset), 0, 1)
    }

    function projectedAnomalyScore(row, dayOffset = 0) {
      const baseScore = toNumber(row?.anomaly?.score, 0)
      const recentFailRate = toNumber(row?.anomaly?.metrics?.recent_fail_rate, 0)
      const baselineFailRate = toNumber(row?.anomaly?.metrics?.baseline_fail_rate, recentFailRate)
      const predictedFailRate = toNumber(row?.forecast?.predicted_fail_rate_next_week, recentFailRate)
      const incidentBase = toNumber(row?.forecast?.incident_probability, 0)
      const incidentProjected = projectedIncidentProbability(row, dayOffset)

      const failPressure = (predictedFailRate - Math.max(recentFailRate, baselineFailRate)) * 0.18 * (dayOffset + 1)
      const incidentPressure = (incidentProjected - incidentBase) * 70
      return clampNumber(baseScore + failPressure + incidentPressure, 0, 100)
    }

    function estimateAlertsPerDay(triggerHitTotal, alertingDomainCount) {
      if (triggerHitTotal <= 0 || alertingDomainCount <= 0) {
        return 0
      }

      if (frequency === 'realtime') {
        return triggerHitTotal
      }

      if (frequency === 'hourly') {
        return Math.max(alertingDomainCount, Math.min(triggerHitTotal, alertingDomainCount * 4))
      }

      return alertingDomainCount
    }

    const triggerDefinitions = [
      {
        key: 'anomaly',
        shortLabel: 'Anomaly score',
        label: `Anomaly score >= base ${Math.round(anomalyThreshold)} (domain overrides apply)`,
        enabled: true,
        matches: (row, dayOffset = 0) => {
          const suppression = isDomainSuppressed(row)
          if (suppression.suppressed) {
            return false
          }

          const threshold = resolveAnomalyThreshold(row)
          return projectedAnomalyScore(row, dayOffset) >= threshold
        },
      },
      {
        key: 'incident_probability',
        shortLabel: 'Incident risk',
        label: `Incident probability >= base ${Math.round(incidentThreshold * 100)}% (domain overrides apply)`,
        enabled: true,
        matches: (row, dayOffset = 0) => {
          const suppression = isDomainSuppressed(row)
          if (suppression.suppressed) {
            return false
          }

          const threshold = resolveIncidentThreshold(row)
          return projectedIncidentProbability(row, dayOffset) >= threshold
        },
      },
      {
        key: 'new_risky_sources',
        shortLabel: 'New risky source',
        label: 'New risky source signatures detected',
        enabled: Boolean(options.sendOnNewRiskySource),
        matches: (row) => {
          const suppression = isDomainSuppressed(row)
          if (suppression.suppressed) {
            return false
          }

          return Array.isArray(row?.new_risky_sources) && row.new_risky_sources.length > 0
        },
      },
      {
        key: 'policy_advice',
        shortLabel: 'Policy advisor',
        label: 'Policy advisor suggests a policy change',
        enabled: Boolean(options.sendOnPolicyAdvice),
        matches: (row) => {
          const suppression = isDomainSuppressed(row)
          if (suppression.suppressed) {
            return false
          }

          return isActionablePolicyRecommendation(row?.policy_advisor?.recommendation)
        },
      },
    ]

    const triggerStats = triggerDefinitions.map((trigger) => {
      const potentialHitCount = domains.reduce(
        (count, row) => count + (trigger.matches(row, 0) ? 1 : 0),
        0
      )
      const hitCount = trigger.enabled ? potentialHitCount : 0
      const clearCount = Math.max(0, totalDomains - hitCount)
      const hitPercent = totalDomains > 0 ? (hitCount / totalDomains) * 100 : 0
      const clearPercent = totalDomains > 0 ? 100 - hitPercent : 100

      return {
        ...trigger,
        potentialHitCount,
        hitCount,
        clearCount,
        hitPercent,
        clearPercent,
      }
    })

    const domainBreakdown = domains
      .map((row) => {
        const suppression = isDomainSuppressed(row)
        const overrideState = getDomainOverrideState(row?.domain)
        const lifecycleState = getLifecycleState(row?.domain)

        let reasons = triggerStats
          .filter((trigger) => trigger.enabled && trigger.matches(row, 0))
          .map((trigger) => ({
            key: trigger.key,
            shortLabel: trigger.shortLabel,
          }))

        if (!suppression.suppressed && lifecycleState.status === 'escalated') {
          reasons = [...reasons, {
            key: 'escalated_case',
            shortLabel: 'Escalated case',
          }]
        }

        if (!suppression.suppressed && String(overrideState?.mode) === 'force_on' && reasons.length === 0) {
          reasons = [...reasons, {
            key: 'force_on',
            shortLabel: 'Force-on override',
          }]
        }

        return {
          domain: row?.domain ?? 'Unknown domain',
          reasons,
          reasonCount: reasons.length,
          lifecycleStatus: lifecycleState.status,
          suppressionReason: suppression.reason,
        }
      })
      .sort((a, b) => b.reasonCount - a.reasonCount || a.domain.localeCompare(b.domain))

    const activeDomainBreakdown = domainBreakdown
      .filter((entry) => entry.reasonCount > 0)
      .slice(0, 12)

    const domainsWithAlerts = domainBreakdown.filter((entry) => entry.reasonCount > 0).length
    const suppressedDomains = domainBreakdown.filter((entry) => entry.suppressionReason).length
    const domainsClear = Math.max(0, totalDomains - domainsWithAlerts)
    const totalTriggerEvents = domainBreakdown.reduce(
      (count, entry) => count + entry.reasonCount,
      0
    )

    const today = new Date()
    today.setHours(0, 0, 0, 0)
    const timelineRows = []
    let weekProjectedAlerts = 0
    let weekSentAlerts = 0
    let weekBlockedAlerts = 0

    for (let dayOffset = 0; dayOffset < horizonDays; dayOffset += 1) {
      const triggerHitMap = triggerDefinitions.reduce((map, trigger) => {
        map[trigger.key] = 0
        return map
      }, {})

      let alertingDomains = 0

      for (const row of domains) {
        const dayReasonKeys = triggerDefinitions
          .filter((trigger) => trigger.enabled && trigger.matches(row, dayOffset))
          .map((trigger) => trigger.key)

        if (dayReasonKeys.length > 0) {
          alertingDomains += 1
        }

        for (const reasonKey of dayReasonKeys) {
          triggerHitMap[reasonKey] += 1
        }
      }

      const clearDomains = Math.max(0, totalDomains - alertingDomains)
      const triggerHitTotal = Object.values(triggerHitMap).reduce((sum, count) => sum + count, 0)
      const projectedAlerts = estimateAlertsPerDay(triggerHitTotal, alertingDomains)
      const sentAlerts = capIsEnabled ? Math.min(projectedAlerts, capLimit) : projectedAlerts
      const blockedAlerts = capIsEnabled ? Math.max(0, projectedAlerts - capLimit) : 0

      const triggerBreakdown = triggerDefinitions
        .map((trigger) => {
          const count = triggerHitMap[trigger.key] ?? 0
          const estimatedAlerts = triggerHitTotal > 0
            ? Math.round((count / triggerHitTotal) * projectedAlerts)
            : 0
          const blockedEstimate = projectedAlerts > 0
            ? Math.round((estimatedAlerts / projectedAlerts) * blockedAlerts)
            : 0

          return {
            key: trigger.key,
            shortLabel: trigger.shortLabel,
            count,
            estimatedAlerts,
            blockedEstimate,
          }
        })
        .filter((entry) => entry.count > 0 || entry.estimatedAlerts > 0)
        .sort((a, b) => b.estimatedAlerts - a.estimatedAlerts)

      const date = addDays(today, dayOffset)
      timelineRows.push({
        dayOffset,
        dayLabel: formatDayLabel(date),
        isoDate: date.toISOString().slice(0, 10),
        alertingDomains,
        clearDomains,
        alertDomainPercent: totalDomains > 0 ? (alertingDomains / totalDomains) * 100 : 0,
        clearDomainPercent: totalDomains > 0 ? (clearDomains / totalDomains) * 100 : 100,
        projectedAlerts,
        sentAlerts,
        blockedAlerts,
        triggerBreakdown,
      })

      weekProjectedAlerts += projectedAlerts
      weekSentAlerts += sentAlerts
      weekBlockedAlerts += blockedAlerts
    }

    const maxTimelineAlerts = Math.max(
      capLimit,
      ...timelineRows.map((row) => row.projectedAlerts),
      1
    )

    for (const row of timelineRows) {
      row.projectedBarPercent = (row.projectedAlerts / maxTimelineAlerts) * 100
      row.sentBarPercent = (row.sentAlerts / maxTimelineAlerts) * 100
      row.blockedBarPercent = (row.blockedAlerts / maxTimelineAlerts) * 100
    }

    const peakTimelineRow = timelineRows.reduce(
      (peak, row) => (!peak || row.projectedAlerts > peak.projectedAlerts ? row : peak),
      null
    )

    const avgProjectedAlerts = horizonDays > 0 ? weekProjectedAlerts / horizonDays : 0
    const avgSentAlerts = horizonDays > 0 ? weekSentAlerts / horizonDays : 0
    const avgBlockedAlerts = horizonDays > 0 ? weekBlockedAlerts / horizonDays : 0

    let estimatedVolumeLabel = 'Estimated daily digest alerts/day (7-day avg)'
    let estimatedVolumeCount = Math.round(avgProjectedAlerts)

    if (frequency === 'realtime') {
      estimatedVolumeLabel = 'Estimated realtime alert events/day (7-day avg)'
    } else if (frequency === 'hourly') {
      estimatedVolumeLabel = 'Estimated hourly digest alerts/day (7-day avg)'
    }

    if (!previewEnabled) {
      if (frequency === 'realtime') {
        estimatedVolumeLabel = 'Would send realtime alert events/day if enabled'
      } else if (frequency === 'hourly') {
        estimatedVolumeLabel = 'Would send hourly digest alerts/day if enabled'
      } else {
        estimatedVolumeLabel = 'Would send daily digest alerts/day if enabled'
      }
    }

    let frequencyAssumption = 'Assumption: daily digest sends at most one alert email per triggered domain per day.'
    if (frequency === 'hourly') {
      frequencyAssumption = 'Assumption: hourly digest condenses alerts to at most four digest emails per triggered domain per day.'
    } else if (frequency === 'realtime') {
      frequencyAssumption = 'Assumption: realtime sends one alert event per matched trigger.'
    }

    return {
      totalDomains,
      domainsWithAlerts,
      suppressedDomains,
      domainsClear,
      totalTriggerEvents,
      estimatedVolumeLabel,
      estimatedVolumeCount,
      frequencyAssumption,
      capEnabled: capIsEnabled,
      capLimit,
      avgProjectedAlerts,
      avgSentAlerts,
      avgBlockedAlerts,
      peakProjectedAlerts: peakTimelineRow?.projectedAlerts ?? 0,
      peakProjectedDay: peakTimelineRow?.dayLabel ?? '--',
      timelineRows,
      triggerStats,
      domainBreakdown,
      activeDomainBreakdown,
    }
  }

  async function submitSettings(event) {
    event.preventDefault()

    const recipients = recipientsText
      .split(/[\n,;]+/)
      .map((value) => value.trim())
      .filter((value) => value.length > 0)

    await onSaveSettings({
      enabled,
      recipients,
      min_anomaly_score: Number(minAnomalyScore),
      min_incident_probability: Number(minIncidentProbability),
      send_frequency: sendFrequency,
      send_on_new_risky_source: sendOnNewRiskySource,
      send_on_policy_advice: sendOnPolicyAdvice,
    })
  }
</script>

<section class="workspace-panel">
  <div class="section-header">
    <div>
      <p class="section-eyebrow">Alerting view</p>
      <h1>Email alerts and AI insight triage</h1>
      <p class="section-copy">
        Configure anomaly alert emails and review explainable signals for sudden risk shifts, new risky sources, policy readiness, and next-week incident probability.
      </p>
    </div>

    <button class="action-btn secondary-btn" onclick={() => onRefreshInsights()} disabled={loading}>
      {loading ? 'Refreshing...' : 'Refresh insights'}
    </button>
  </div>

  {#if error}
    <div class="error-banner">{error}</div>
  {/if}

  <div class="alert-grid">
    <form class="settings-panel" onsubmit={submitSettings}>
      <h2>Email alert settings</h2>

      <label class="checkbox-row">
        <input type="checkbox" bind:checked={enabled} />
        <span>Enable email alerting</span>
      </label>

      <label>
        <span class="field-label">Recipient emails</span>
        <textarea
          rows="3"
          bind:value={recipientsText}
          placeholder="ops@example.com, sec@example.com"
        ></textarea>
      </label>

      <div class="field-row">
        <label>
          <span class="field-label">Minimum anomaly score</span>
          <input type="number" min="0" max="100" bind:value={minAnomalyScore} />
        </label>
        <label>
          <span class="field-label">Min incident probability</span>
          <input type="number" min="0" max="1" step="0.01" bind:value={minIncidentProbability} />
        </label>
      </div>

      <label>
        <span class="field-label">Alert frequency</span>
        <select bind:value={sendFrequency}>
          <option value="realtime">Real-time</option>
          <option value="hourly">Hourly digest</option>
          <option value="daily">Daily digest</option>
        </select>
      </label>

      <label class="checkbox-row">
        <input type="checkbox" bind:checked={sendOnNewRiskySource} />
        <span>Include newly detected risky sources</span>
      </label>

      <label class="checkbox-row">
        <input type="checkbox" bind:checked={sendOnPolicyAdvice} />
        <span>Include policy advisor recommendations</span>
      </label>

      <button class="action-btn primary-btn" type="submit" disabled={saving}>
        {saving ? 'Saving...' : 'Save alert settings'}
      </button>
    </form>

    <section class="summary-panel">
      <h2>Insight summary</h2>
      <div class="summary-grid">
        <article>
          <p>Domains analyzed</p>
          <strong>{formatCount(insightSummary.domains_analyzed)}</strong>
        </article>
        <article>
          <p>Critical anomalies</p>
          <strong class="critical-text">{formatCount(insightSummary.critical_anomalies)}</strong>
        </article>
        <article>
          <p>Watch anomalies</p>
          <strong class="watch-text">{formatCount(insightSummary.watch_anomalies)}</strong>
        </article>
        <article>
          <p>New risky sources</p>
          <strong>{formatCount(insightSummary.new_risky_sources)}</strong>
        </article>
      </div>

      <div class="lifecycle-summary-grid" aria-label="Alert operations status summary">
        <article>
          <p>Active</p>
          <strong>{formatCount(lifecycleSummary.active)}</strong>
        </article>
        <article>
          <p>Acknowledged</p>
          <strong>{formatCount(lifecycleSummary.acknowledged)}</strong>
        </article>
        <article>
          <p>Snoozed</p>
          <strong>{formatCount(lifecycleSummary.snoozed)}</strong>
        </article>
        <article>
          <p>Escalated</p>
          <strong>{formatCount(lifecycleSummary.escalated)}</strong>
        </article>
        <article>
          <p>Resolved</p>
          <strong>{formatCount(lifecycleSummary.resolved)}</strong>
        </article>
      </div>

      <label class="domain-filter">
        <span class="field-label">Filter domain</span>
        <select bind:value={domainFilter}>
          <option value="">All domains</option>
          {#each domains as domain}
            <option value={domain}>{domain}</option>
          {/each}
        </select>
      </label>

      <section class="override-panel" aria-label="Per-domain alert overrides">
        <h3>Per-domain overrides and quiet hours</h3>

        <label>
          <span class="field-label">Override domain</span>
          <select value={overrideDomain} onchange={(event) => selectOverrideDomain(event.currentTarget.value)}>
            {#if domains.length === 0}
              <option value="">No domains available</option>
            {:else}
              {#each domains as domain}
                <option value={domain}>{domain}</option>
              {/each}
            {/if}
          </select>
        </label>

        <label>
          <span class="field-label">Mode</span>
          <select bind:value={overrideMode}>
            <option value="inherit">Inherit global settings</option>
            <option value="force_on">Force on for this domain</option>
            <option value="force_off">Force off for this domain</option>
          </select>
        </label>

        <div class="field-row">
          <label>
            <span class="field-label">Override anomaly score</span>
            <input type="number" min="0" max="100" bind:value={overrideMinAnomaly} placeholder="inherit" />
          </label>
          <label>
            <span class="field-label">Override incident probability</span>
            <input type="number" min="0" max="1" step="0.01" bind:value={overrideMinIncident} placeholder="inherit" />
          </label>
        </div>

        <label class="checkbox-row">
          <input type="checkbox" bind:checked={quietHoursEnabled} />
          <span>Enable quiet hours for this domain</span>
        </label>

        <div class="field-row">
          <label>
            <span class="field-label">Quiet start hour</span>
            <input type="number" min="0" max="23" bind:value={quietStartHour} disabled={!quietHoursEnabled} />
          </label>
          <label>
            <span class="field-label">Quiet end hour</span>
            <input type="number" min="0" max="23" bind:value={quietEndHour} disabled={!quietHoursEnabled} />
          </label>
        </div>

        <div class="override-actions">
          <button type="button" class="action-btn secondary-btn" onclick={saveOverrideForDomain} disabled={!overrideDomain}>
            Save override
          </button>
          <button type="button" class="action-btn secondary-btn" onclick={clearOverrideForDomain} disabled={!overrideDomain}>
            Clear override
          </button>
        </div>
      </section>
    </section>
  </div>

  <section class="preview-panel" aria-label="Alert fire preview">
    <div class="preview-header">
      <div>
        <h2>Pre-send alert preview</h2>
        <p class="preview-copy">
          Green means no alert would be sent. Red means this domain would trigger an alert right now using your current draft settings.
        </p>
      </div>
      <div class="preview-header-actions">
        <span class={`preview-mode ${enabled ? 'enabled' : 'simulated'}`}>
          {enabled ? 'Alerting enabled' : 'Simulation mode (email off)'}
        </span>
        <button type="button" class="action-btn secondary-btn" onclick={runDeliverySimulation}>
          Simulate delivery
        </button>
      </div>
    </div>

    <div class="simulator-grid" aria-label="Alert volume simulator">
      <section class="simulator-panel">
        <h3>Daily anti-spam guardrail</h3>
        <p class="simulator-copy">
          Simulate a hard daily cap so you can preview how many alerts would be sent versus suppressed.
        </p>

        <label class="checkbox-row">
          <input type="checkbox" bind:checked={capEnabled} />
          <span>Enable daily alert cap simulation</span>
        </label>

        <label>
          <span class="field-label">Max alerts per day</span>
          <input
            type="number"
            min="1"
            max="10000"
            bind:value={maxAlertsPerDay}
            disabled={!capEnabled}
          />
        </label>

        <p class="simulator-note">{alertPreview.frequencyAssumption}</p>
      </section>

      <section class="simulator-panel">
        <h3>Cap impact over next 7 days</h3>
        <div class="simulator-stats-grid">
          <article>
            <p>Projected alerts/day</p>
            <strong>{formatFloat(alertPreview.avgProjectedAlerts, 1)}</strong>
          </article>
          <article>
            <p>Sent/day after cap</p>
            <strong class="sent-text">{formatFloat(alertPreview.avgSentAlerts, 1)}</strong>
          </article>
          <article>
            <p>Blocked/day by cap</p>
            <strong class="blocked-text">{formatFloat(alertPreview.avgBlockedAlerts, 1)}</strong>
          </article>
          <article>
            <p>Peak projected day</p>
            <strong>
              {alertPreview.peakProjectedDay} ({formatCount(alertPreview.peakProjectedAlerts)})
            </strong>
          </article>
        </div>
      </section>
    </div>

    {#if alertPreview.totalDomains === 0}
      <p class="preview-empty">No domains available for simulation yet.</p>
    {:else}
      <div class="preview-summary-grid">
        <article class="preview-stat stat-alert">
          <p>Domains that would alert</p>
          <strong>{formatCount(alertPreview.domainsWithAlerts)}</strong>
        </article>
        <article class="preview-stat stat-clear">
          <p>Domains currently clear</p>
          <strong>{formatCount(alertPreview.domainsClear)}</strong>
        </article>
        <article class="preview-stat stat-muted">
          <p>Domains suppressed</p>
          <strong>{formatCount(alertPreview.suppressedDomains)}</strong>
        </article>
        <article class="preview-stat stat-volume">
          <p>{alertPreview.estimatedVolumeLabel}</p>
          <strong>{formatCount(alertPreview.estimatedVolumeCount)}</strong>
        </article>
      </div>

      <section class="timeline-panel" aria-label="7-day alert forecast">
        <div class="timeline-header">
          <h3>7-day alert volume forecast</h3>
          <p class="timeline-copy">
            Per-day simulation of projected volume, what would be sent, and what would be blocked by your cap.
          </p>
        </div>

        <div class="timeline-list">
          {#each alertPreview.timelineRows as dayRow}
            <article class="timeline-row">
              <div class="timeline-row-head">
                <p class="timeline-day">{dayRow.dayLabel}</p>
                <p class="timeline-day-meta">{dayRow.isoDate}</p>
              </div>

              <div
                class="timeline-stack"
                role="img"
                aria-label={`Projected ${dayRow.projectedAlerts}, sent ${dayRow.sentAlerts}, blocked ${dayRow.blockedAlerts}`}
              >
                <span
                  class="timeline-projected"
                  style={`width: ${dayRow.projectedBarPercent.toFixed(2)}%`}
                ></span>
                <span
                  class="timeline-sent"
                  style={`width: ${dayRow.sentBarPercent.toFixed(2)}%`}
                ></span>
                {#if dayRow.blockedAlerts > 0}
                  <span
                    class="timeline-blocked"
                    style={`width: ${dayRow.blockedBarPercent.toFixed(2)}%`}
                  ></span>
                {/if}
              </div>

              <div class="timeline-row-counts">
                <p>
                  <span>Projected:</span>
                  <strong>{formatCount(dayRow.projectedAlerts)}</strong>
                </p>
                <p>
                  <span>Sent:</span>
                  <strong class="sent-text">{formatCount(dayRow.sentAlerts)}</strong>
                </p>
                <p>
                  <span>Blocked:</span>
                  <strong class="blocked-text">{formatCount(dayRow.blockedAlerts)}</strong>
                </p>
              </div>

              {#if dayRow.triggerBreakdown.length > 0}
                <div class="timeline-trigger-breakdown">
                  {#each dayRow.triggerBreakdown.slice(0, 3) as breakdown}
                    <span>
                      {breakdown.shortLabel}: {formatCount(breakdown.estimatedAlerts)}
                    </span>
                  {/each}
                </div>
              {/if}
            </article>
          {/each}
        </div>

        <div class="timeline-legend">
          <span><i class="legend-dot legend-amber"></i>Projected alerts</span>
          <span><i class="legend-dot legend-blue"></i>Sent after cap</span>
          <span><i class="legend-dot legend-slate"></i>Blocked by cap</span>
        </div>
      </section>

      <div class="preview-legend">
        <span><i class="legend-dot legend-red"></i>Would trigger</span>
        <span><i class="legend-dot legend-green"></i>No alert</span>
      </div>

      <div class="trigger-chart">
        {#each alertPreview.triggerStats as trigger}
          <article class={`trigger-row ${trigger.enabled ? '' : 'trigger-disabled'}`}>
            <div class="trigger-row-copy">
              <p class="trigger-label">{trigger.label}</p>
              {#if trigger.enabled}
                <p class="trigger-subcopy">
                  {formatCount(trigger.hitCount)} of {formatCount(alertPreview.totalDomains)} domains would trigger this.
                </p>
              {:else if trigger.potentialHitCount > 0}
                <p class="trigger-subcopy">
                  Off right now. {formatCount(trigger.potentialHitCount)} domain(s) would trigger this if enabled.
                </p>
              {:else}
                <p class="trigger-subcopy">Off right now.</p>
              {/if}
            </div>

            <div
              class="trigger-bar"
              role="img"
              aria-label={`${trigger.label}: ${trigger.hitCount} trigger, ${trigger.clearCount} clear`}
            >
              <span class="bar-hit" style={`width: ${trigger.hitPercent.toFixed(2)}%`}></span>
              <span class="bar-clear" style={`width: ${trigger.clearPercent.toFixed(2)}%`}></span>
            </div>

            <p class="trigger-ratio">
              <strong>{formatCount(trigger.hitCount)}</strong>
              <span>/ {formatCount(alertPreview.totalDomains)}</span>
            </p>
          </article>
        {/each}
      </div>

      {#if alertPreview.activeDomainBreakdown.length > 0}
        <section class="trigger-domain-list">
          <h3>Who would alert right now and why</h3>
          <div class="trigger-domain-grid">
            {#each alertPreview.activeDomainBreakdown as row}
              <article>
                <p class="trigger-domain-name">{row.domain}</p>
                <div class="trigger-tags">
                  {#each row.reasons as reason}
                    <span class={`trigger-tag reason-${reason.key}`}>{reason.shortLabel}</span>
                  {/each}
                </div>
              </article>
            {/each}
          </div>
        </section>
      {:else}
        <p class="preview-all-clear">No domains cross your current alert thresholds.</p>
      {/if}
    {/if}
  </section>

  <section class="history-panel" aria-label="Alert delivery inbox">
    <div class="history-head">
      <div>
        <h2>Alert delivery inbox</h2>
        <p class="history-copy">Track simulated send outcomes, failures, and suppressions to tune alert behavior.</p>
      </div>
      <div class="history-actions">
        <select bind:value={historyOutcomeFilter}>
          <option value="all">All outcomes</option>
          <option value="sent">Sent</option>
          <option value="failed">Failed</option>
          <option value="suppressed">Suppressed</option>
        </select>
        <button type="button" class="action-btn secondary-btn" onclick={clearAlertHistory}>
          Clear inbox
        </button>
      </div>
    </div>

    {#if filteredAlertHistory.length === 0}
      <p class="history-empty">No alert activity recorded yet. Run "Simulate delivery" to generate sample delivery outcomes.</p>
    {:else}
      <div class="history-scroll">
        <table>
          <thead>
            <tr>
              <th>Time</th>
              <th>Domain</th>
              <th>Outcome</th>
              <th>Triggers</th>
              <th>Reason</th>
            </tr>
          </thead>
          <tbody>
            {#each filteredAlertHistory as entry}
              <tr>
                <td>{formatHistoryTime(entry.created_at)}</td>
                <td>{entry.domain}</td>
                <td>
                  <span class={`history-badge ${entry.outcome}`}>{entry.outcome}</span>
                </td>
                <td>{entry.trigger_summary}</td>
                <td>{entry.reason}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {/if}
  </section>

  {#if loading}
    <div class="loading">Loading alerting insights...</div>
  {:else if filteredInsights.length === 0}
    <div class="empty-state">No insight data yet. Import DMARC reports and refresh insights.</div>
  {:else}
    <section class="insight-list">
      {#each filteredInsights as row}
        {@const lifecycleState = lifecycleStateForDomain(row.domain)}
        <article class="insight-card">
          <header>
            <div>
              <p class="domain-name">{row.domain}</p>
              <p class="incident-copy">{row.incident_explainer}</p>
            </div>
            <span class={`level-badge ${anomalyClass(row.anomaly?.level)}`}>
              {row.anomaly?.level ?? 'healthy'} · score {formatFloat(row.anomaly?.score, 0)}
            </span>
          </header>

          <section class="lifecycle-panel" aria-label={`Lifecycle controls for ${row.domain}`}>
            <div class="lifecycle-status-row">
              <span class={`lifecycle-badge ${lifecycleState.status}`}>{lifecycleStatusLabel(lifecycleState)}</span>
              {#if lifecycleSnoozeLabel(lifecycleState)}
                <span class="lifecycle-until">{lifecycleSnoozeLabel(lifecycleState)}</span>
              {/if}
            </div>

            <div class="lifecycle-actions-row">
              <button class="lifecycle-btn" onclick={() => acknowledgeDomainAlert(row.domain)}>
                Acknowledge {ALERT_ACK_HOURS}h
              </button>
              <button class="lifecycle-btn" onclick={() => snoozeDomainAlert(row.domain, 24)}>
                Snooze 24h
              </button>
              <button class="lifecycle-btn" onclick={() => snoozeDomainAlert(row.domain, 72)}>
                Snooze 72h
              </button>
              <button class="lifecycle-btn" onclick={() => escalateDomainAlert(row.domain)}>
                Escalate
              </button>
              {#if lifecycleState.status === 'resolved'}
                <button class="lifecycle-btn" onclick={() => reopenDomainAlert(row.domain)}>
                  Reopen
                </button>
              {:else}
                <button class="lifecycle-btn" onclick={() => resolveDomainAlert(row.domain)}>
                  Resolve
                </button>
              {/if}
            </div>
          </section>

          <div class="insight-columns">
            <section>
              <h3>Anomaly signals</h3>
              <ul>
                {#each row.anomaly?.reasons ?? [] as reason}
                  <li>{reason}</li>
                {/each}
              </ul>
            </section>

            <section>
              <h3>New risky sources</h3>
              {#if (row.new_risky_sources ?? []).length === 0}
                <p class="muted">No new risky source signatures in the last 14 days.</p>
              {:else}
                <ul>
                  {#each row.new_risky_sources as source}
                    <li>
                      {source.source_ip} / {source.header_from} · risk {formatFloat(source.risk_score, 0)} · fail {formatFloat(source.fail_rate, 1)}%
                    </li>
                  {/each}
                </ul>
              {/if}
            </section>

            <section>
              <h3>Policy advisor</h3>
              <p><strong>Current:</strong> {row.policy_advisor?.current_policy ?? 'none'}</p>
              <p><strong>Recommendation:</strong> {row.policy_advisor?.recommendation}</p>
              <p class="muted">{row.policy_advisor?.reason}</p>
              <p class="muted">Confidence: {toPercent(row.policy_advisor?.confidence)}</p>
            </section>

            <section>
              <h3>Forecast</h3>
              <p><strong>Predicted weekly fails:</strong> {formatCount(row.forecast?.predicted_fail_count_next_week)}</p>
              <p><strong>Predicted fail rate:</strong> {formatFloat(row.forecast?.predicted_fail_rate_next_week, 2)}%</p>
              <p><strong>Incident probability:</strong> {toPercent(row.forecast?.incident_probability)}</p>
            </section>
          </div>
        </article>
      {/each}
    </section>
  {/if}
</section>

<style>
  .workspace-panel {
    display: grid;
    gap: 0.7rem;
  }

  .section-header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 1rem;
    padding: 0 1.5rem;
  }

  .section-eyebrow {
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #64748b;
  }

  h1 {
    margin-top: 0.18rem;
    font-size: 1.08rem;
    color: #0f172a;
  }

  .section-copy {
    margin-top: 0.22rem;
    color: #475569;
    font-size: 0.92rem;
    max-width: 82ch;
    line-height: 1.45;
  }

  .error-banner {
    margin: 0 1.5rem;
    border: 1px solid #fecaca;
    border-radius: 12px;
    background: #fff1f2;
    color: #b91c1c;
    padding: 0.65rem 0.8rem;
    font-size: 0.87rem;
  }

  .alert-grid {
    display: grid;
    gap: 0.9rem;
    grid-template-columns: minmax(280px, 1fr) minmax(280px, 1fr);
    padding: 0 1.5rem;
  }

  .settings-panel,
  .summary-panel {
    border: 1px solid #dbe7f3;
    border-radius: 14px;
    background: #ffffff;
    padding: 0.9rem;
    display: grid;
    gap: 0.7rem;
    align-content: start;
  }

  h2 {
    font-size: 0.98rem;
    color: #0f172a;
  }

  .field-label {
    display: block;
    font-size: 0.76rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: #64748b;
    margin-bottom: 0.25rem;
  }

  .checkbox-row {
    display: flex;
    align-items: flex-start;
    gap: 0.5rem;
    font-size: 0.9rem;
    color: #1e293b;
  }

  .checkbox-row input[type='checkbox'] {
    width: 0.98rem;
    min-width: 0.98rem;
    height: 0.98rem;
    margin-top: 0.08rem;
    flex: 0 0 auto;
    accent-color: #0284c7;
  }

  .checkbox-row span {
    flex: 1 1 auto;
  }

  input:not([type='checkbox']),
  textarea,
  select {
    width: 100%;
    border: 1px solid #cbd5e1;
    border-radius: 10px;
    padding: 0.5rem 0.55rem;
    font-size: 0.88rem;
    color: #0f172a;
    background: #ffffff;
  }

  textarea {
    resize: vertical;
    min-height: 74px;
  }

  .field-row {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 0.55rem;
  }

  .summary-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.55rem;
  }

  .summary-grid article {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    padding: 0.6rem;
    background: #f8fafc;
  }

  .summary-grid p {
    color: #64748b;
    font-size: 0.73rem;
    text-transform: uppercase;
    font-weight: 700;
    letter-spacing: 0.05em;
  }

  .summary-grid strong {
    display: block;
    margin-top: 0.2rem;
    color: #0f172a;
    font-size: 1.2rem;
  }

  .lifecycle-summary-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
    gap: 0.42rem;
  }

  .lifecycle-summary-grid article {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    padding: 0.46rem;
    background: #f8fafc;
  }

  .lifecycle-summary-grid p {
    color: #64748b;
    font-size: 0.68rem;
    text-transform: uppercase;
    font-weight: 700;
    letter-spacing: 0.05em;
  }

  .lifecycle-summary-grid strong {
    display: block;
    margin-top: 0.18rem;
    color: #0f172a;
    font-size: 0.96rem;
  }

  .critical-text {
    color: #b91c1c;
  }

  .watch-text {
    color: #b45309;
  }

  .domain-filter {
    display: grid;
    gap: 0.2rem;
    margin-top: 0.2rem;
  }

  .override-panel {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    background: #f8fafc;
    padding: 0.62rem;
    display: grid;
    gap: 0.5rem;
  }

  .override-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
  }

  .preview-panel {
    margin: 0 1.5rem;
    border: 1px solid #dbe7f3;
    border-radius: 14px;
    background: #ffffff;
    padding: 0.85rem;
    display: grid;
    gap: 0.7rem;
  }

  .preview-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 0.8rem;
  }

  .preview-header-actions {
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
    align-items: flex-end;
  }

  .preview-copy {
    margin-top: 0.2rem;
    color: #475569;
    font-size: 0.85rem;
  }

  .preview-mode {
    border-radius: 999px;
    padding: 0.28rem 0.62rem;
    font-size: 0.74rem;
    font-weight: 700;
    white-space: nowrap;
  }

  .preview-mode.enabled {
    background: #dcfce7;
    color: #166534;
  }

  .preview-mode.simulated {
    background: #e2e8f0;
    color: #334155;
  }

  .preview-empty,
  .preview-all-clear {
    border: 1px dashed #cbd5e1;
    border-radius: 10px;
    padding: 0.7rem;
    color: #475569;
    background: #f8fafc;
    font-size: 0.85rem;
  }

  .simulator-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.6rem;
  }

  .simulator-panel {
    border: 1px solid #dbe7f3;
    border-radius: 10px;
    background: #f8fafc;
    padding: 0.62rem;
    display: grid;
    gap: 0.45rem;
    align-content: start;
  }

  .simulator-copy {
    color: #64748b;
    font-size: 0.8rem;
    line-height: 1.45;
  }

  .simulator-note {
    color: #475569;
    font-size: 0.76rem;
    line-height: 1.45;
    border-left: 3px solid #93c5fd;
    padding-left: 0.5rem;
    background: #eff6ff;
    border-radius: 0 8px 8px 0;
    padding-block: 0.3rem;
  }

  .simulator-stats-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.45rem;
  }

  .simulator-stats-grid article {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    background: #ffffff;
    padding: 0.5rem;
  }

  .simulator-stats-grid p {
    color: #64748b;
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    font-weight: 700;
  }

  .simulator-stats-grid strong {
    display: block;
    margin-top: 0.2rem;
    font-size: 1rem;
    color: #0f172a;
  }

  .sent-text {
    color: #0369a1;
  }

  .blocked-text {
    color: #475569;
  }

  .preview-summary-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 0.55rem;
  }

  .preview-stat {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    padding: 0.58rem;
    background: #f8fafc;
  }

  .preview-stat p {
    color: #64748b;
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    font-weight: 700;
  }

  .preview-stat strong {
    display: block;
    margin-top: 0.18rem;
    color: #0f172a;
    font-size: 1.14rem;
  }

  .preview-stat.stat-alert strong {
    color: #b91c1c;
  }

  .preview-stat.stat-clear strong {
    color: #166534;
  }

  .preview-stat.stat-muted strong {
    color: #475569;
  }

  .preview-legend {
    display: flex;
    align-items: center;
    gap: 1rem;
    color: #64748b;
    font-size: 0.78rem;
    font-weight: 600;
  }

  .preview-legend span {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
  }

  .legend-dot {
    width: 0.58rem;
    height: 0.58rem;
    border-radius: 999px;
    display: inline-block;
  }

  .legend-red {
    background: #dc2626;
  }

  .legend-green {
    background: #16a34a;
  }

  .legend-amber {
    background: #d97706;
  }

  .legend-blue {
    background: #0369a1;
  }

  .legend-slate {
    background: #475569;
  }

  .timeline-panel {
    border: 1px solid #dbe7f3;
    border-radius: 10px;
    background: #f8fafc;
    padding: 0.62rem;
    display: grid;
    gap: 0.55rem;
  }

  .timeline-header {
    display: grid;
    gap: 0.2rem;
  }

  .timeline-copy {
    color: #64748b;
    font-size: 0.8rem;
  }

  .timeline-list {
    display: grid;
    gap: 0.42rem;
  }

  .timeline-row {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    background: #ffffff;
    padding: 0.48rem;
    display: grid;
    gap: 0.34rem;
  }

  .timeline-row-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
  }

  .timeline-day {
    color: #0f172a;
    font-size: 0.82rem;
    font-weight: 700;
  }

  .timeline-day-meta {
    color: #64748b;
    font-size: 0.73rem;
  }

  .timeline-stack {
    display: flex;
    align-items: center;
    height: 0.78rem;
    border-radius: 999px;
    overflow: hidden;
    border: 1px solid #dbe7f3;
    background: #fef3c7;
  }

  .timeline-projected,
  .timeline-sent,
  .timeline-blocked {
    flex: 0 0 auto;
    height: 100%;
  }

  .timeline-projected {
    background: linear-gradient(90deg, #f59e0b, #d97706);
  }

  .timeline-sent {
    background: linear-gradient(90deg, #38bdf8, #0369a1);
    margin-left: -1px;
  }

  .timeline-blocked {
    background: linear-gradient(90deg, #94a3b8, #475569);
    margin-left: -1px;
  }

  .timeline-row-counts {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0.3rem;
  }

  .timeline-row-counts p {
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    background: #f8fafc;
    padding: 0.3rem 0.36rem;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.3rem;
    font-size: 0.74rem;
  }

  .timeline-row-counts span {
    color: #64748b;
  }

  .timeline-row-counts strong {
    color: #0f172a;
    font-size: 0.77rem;
  }

  .timeline-trigger-breakdown {
    display: flex;
    flex-wrap: wrap;
    gap: 0.25rem;
  }

  .timeline-trigger-breakdown span {
    border: 1px solid #dbe7f3;
    border-radius: 999px;
    background: #f1f5f9;
    color: #334155;
    padding: 0.16rem 0.45rem;
    font-size: 0.7rem;
    font-weight: 600;
  }

  .timeline-legend {
    display: flex;
    flex-wrap: wrap;
    gap: 0.7rem;
    color: #64748b;
    font-size: 0.76rem;
    font-weight: 600;
  }

  .timeline-legend span {
    display: inline-flex;
    align-items: center;
    gap: 0.32rem;
  }

  .trigger-chart {
    display: grid;
    gap: 0.5rem;
  }

  .trigger-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 220px auto;
    gap: 0.65rem;
    align-items: center;
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    padding: 0.55rem;
    background: #f8fafc;
  }

  .trigger-row.trigger-disabled {
    background: #f1f5f9;
    border-color: #cbd5e1;
  }

  .trigger-row-copy {
    display: grid;
    gap: 0.18rem;
  }

  .trigger-label {
    color: #0f172a;
    font-size: 0.83rem;
    font-weight: 650;
  }

  .trigger-subcopy {
    color: #64748b;
    font-size: 0.77rem;
  }

  .trigger-bar {
    display: flex;
    height: 0.74rem;
    border-radius: 999px;
    overflow: hidden;
    border: 1px solid #dbe7f3;
    background: #ecfdf3;
  }

  .bar-hit {
    flex: 0 0 auto;
    background: linear-gradient(90deg, #f87171, #dc2626);
  }

  .bar-clear {
    flex: 0 0 auto;
    background: linear-gradient(90deg, #34d399, #16a34a);
  }

  .trigger-ratio {
    white-space: nowrap;
    color: #334155;
    font-size: 0.82rem;
  }

  .trigger-ratio strong {
    color: #b91c1c;
    font-size: 0.9rem;
  }

  .trigger-domain-list {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    background: #f8fafc;
    padding: 0.65rem;
    display: grid;
    gap: 0.45rem;
  }

  .trigger-domain-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.45rem;
  }

  .trigger-domain-grid article {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    background: #ffffff;
    padding: 0.52rem;
    display: grid;
    gap: 0.35rem;
  }

  .trigger-domain-name {
    color: #0f172a;
    font-size: 0.82rem;
    font-weight: 700;
  }

  .trigger-tags {
    display: flex;
    flex-wrap: wrap;
    gap: 0.28rem;
  }

  .trigger-tag {
    border-radius: 999px;
    padding: 0.18rem 0.5rem;
    font-size: 0.7rem;
    font-weight: 700;
    letter-spacing: 0.03em;
  }

  .trigger-tag.reason-anomaly {
    background: #fee2e2;
    color: #b91c1c;
  }

  .trigger-tag.reason-incident_probability {
    background: #fecaca;
    color: #991b1b;
  }

  .trigger-tag.reason-new_risky_sources {
    background: #fef3c7;
    color: #92400e;
  }

  .trigger-tag.reason-policy_advice {
    background: #ffedd5;
    color: #9a3412;
  }

  .trigger-tag.reason-force_on {
    background: #dbeafe;
    color: #1d4ed8;
  }

  .trigger-tag.reason-escalated_case {
    background: #ede9fe;
    color: #5b21b6;
  }

  .history-panel {
    margin: 0 1.5rem;
    border: 1px solid #dbe7f3;
    border-radius: 14px;
    background: #ffffff;
    padding: 0.85rem;
    display: grid;
    gap: 0.55rem;
  }

  .history-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 0.6rem;
  }

  .history-copy {
    margin-top: 0.18rem;
    color: #64748b;
    font-size: 0.8rem;
  }

  .history-actions {
    display: flex;
    align-items: center;
    gap: 0.45rem;
  }

  .history-actions select {
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    background: #ffffff;
    color: #0f172a;
    font-size: 0.8rem;
    padding: 0.3rem 0.38rem;
  }

  .history-empty {
    border: 1px dashed #cbd5e1;
    border-radius: 10px;
    background: #f8fafc;
    color: #475569;
    font-size: 0.82rem;
    padding: 0.75rem;
  }

  .history-scroll {
    overflow-x: auto;
  }

  .history-scroll table {
    width: 100%;
    border-collapse: collapse;
    min-width: 720px;
  }

  .history-scroll th,
  .history-scroll td {
    text-align: left;
    padding: 0.56rem 0.6rem;
    border-top: 1px solid #e2e8f0;
    color: #334155;
    font-size: 0.8rem;
    white-space: nowrap;
  }

  .history-scroll th {
    border-top: none;
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: #64748b;
  }

  .history-badge {
    border-radius: 999px;
    padding: 0.18rem 0.52rem;
    font-size: 0.7rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.03em;
  }

  .history-badge.sent {
    background: #dcfce7;
    color: #166534;
  }

  .history-badge.failed {
    background: #fee2e2;
    color: #b91c1c;
  }

  .history-badge.suppressed {
    background: #e2e8f0;
    color: #334155;
  }

  .loading,
  .empty-state {
    margin: 0 1.5rem;
    border-radius: 12px;
    border: 1px dashed #cbd5e1;
    background: #f8fafc;
    color: #475569;
    padding: 1rem;
    font-size: 0.9rem;
  }

  .insight-list {
    display: grid;
    gap: 0.7rem;
    padding: 0 1.5rem 1rem;
  }

  .insight-card {
    border: 1px solid #dbe7f3;
    border-radius: 14px;
    background: #ffffff;
    padding: 0.8rem;
    display: grid;
    gap: 0.65rem;
  }

  .insight-card header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 0.7rem;
  }

  .domain-name {
    font-size: 0.96rem;
    font-weight: 700;
    color: #0f172a;
  }

  .incident-copy {
    margin-top: 0.2rem;
    color: #475569;
    font-size: 0.86rem;
    line-height: 1.4;
  }

  .lifecycle-panel {
    border: 1px solid #dbe7f3;
    border-radius: 10px;
    background: #f8fafc;
    padding: 0.55rem;
    display: grid;
    gap: 0.45rem;
  }

  .lifecycle-status-row {
    display: flex;
    align-items: center;
    gap: 0.42rem;
    flex-wrap: wrap;
  }

  .lifecycle-badge {
    border-radius: 999px;
    padding: 0.18rem 0.52rem;
    font-size: 0.72rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
  }

  .lifecycle-badge.active {
    background: #dcfce7;
    color: #166534;
  }

  .lifecycle-badge.acknowledged,
  .lifecycle-badge.snoozed {
    background: #fef3c7;
    color: #92400e;
  }

  .lifecycle-badge.escalated {
    background: #ede9fe;
    color: #5b21b6;
  }

  .lifecycle-badge.resolved {
    background: #e2e8f0;
    color: #334155;
  }

  .lifecycle-until {
    color: #475569;
    font-size: 0.76rem;
    font-weight: 620;
  }

  .lifecycle-actions-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem;
  }

  .lifecycle-btn {
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    background: #ffffff;
    color: #1e293b;
    font-size: 0.76rem;
    font-weight: 620;
    padding: 0.26rem 0.5rem;
    cursor: pointer;
  }

  .lifecycle-btn:hover {
    background: #e2e8f0;
  }

  .level-badge {
    border-radius: 999px;
    padding: 0.24rem 0.55rem;
    font-size: 0.75rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    white-space: nowrap;
  }

  .level-badge.critical {
    background: #fee2e2;
    color: #b91c1c;
  }

  .level-badge.watch {
    background: #fef3c7;
    color: #b45309;
  }

  .level-badge.healthy {
    background: #dcfce7;
    color: #166534;
  }

  .insight-columns {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.65rem;
  }

  .insight-columns section {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    padding: 0.6rem;
    background: #f8fafc;
    display: grid;
    gap: 0.35rem;
  }

  h3 {
    font-size: 0.82rem;
    color: #0f172a;
  }

  ul {
    margin: 0;
    padding-left: 1rem;
    color: #334155;
    font-size: 0.82rem;
    line-height: 1.45;
    display: grid;
    gap: 0.2rem;
  }

  p {
    color: #1e293b;
    font-size: 0.84rem;
    line-height: 1.4;
  }

  .muted {
    color: #64748b;
  }

  @media (max-width: 960px) {
    .alert-grid {
      grid-template-columns: 1fr;
    }

    .simulator-grid,
    .simulator-stats-grid {
      grid-template-columns: 1fr;
    }

    .preview-summary-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }

    .preview-header-actions {
      align-items: flex-start;
    }

    .timeline-row-counts {
      grid-template-columns: 1fr;
    }

    .trigger-row {
      grid-template-columns: minmax(0, 1fr);
      gap: 0.45rem;
    }

    .trigger-domain-grid {
      grid-template-columns: 1fr;
    }

    .insight-columns {
      grid-template-columns: 1fr;
    }

    .history-head {
      flex-direction: column;
      align-items: stretch;
    }

    .history-actions {
      width: 100%;
      flex-wrap: wrap;
    }
  }

  @media (max-width: 720px) {
    .section-header,
    .alert-grid,
    .preview-panel,
    .history-panel,
    .insight-list,
    .loading,
    .empty-state,
    .error-banner {
      padding-inline: 1rem;
      margin-inline: 1rem;
    }

    .section-header {
      margin-inline: 0;
      padding-inline: 1rem;
      flex-direction: column;
      align-items: stretch;
    }

    .alert-grid,
    .preview-panel,
    .history-panel,
    .insight-list {
      margin-inline: 0;
      padding-inline: 1rem;
    }

    .field-row,
    .summary-grid,
    .preview-summary-grid {
      grid-template-columns: 1fr;
    }
  }
</style>
