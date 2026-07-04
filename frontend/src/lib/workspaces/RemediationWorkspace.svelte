<script>
  import { onMount } from 'svelte'
  import {
    appendAlertHistoryEntries,
    deleteAlertingDomainOverride,
    deleteSourceTrustOverride,
    getAlertingDomainOverrides,
    getAlertHistory,
    getDomainSummary,
    getSourceTrustOverrides,
    saveAlertingDomainOverride,
    saveSourceTrustOverride,
  } from '../api.js'

  const STALE_AFTER_MS = 30 * 24 * 60 * 60 * 1000
  const EXPIRING_SOON_MS = 72 * 60 * 60 * 1000
  const TIMELINE_LIMIT = 400

  let {
    domains = [],
    selectedDomain = '',
    dateRange = null,
    onSelectDomain = () => {},
    onOpenDomain = () => {},
  } = $props()

  let plannerLoading = $state(false)
  let plannerError = $state(null)
  let plannerSummary = $state(null)
  let plannerRequestKey = ''
  let plannerRequestToken = 0

  let registerLoading = $state(false)
  let registerError = $state(null)
  let sourceTrustEntries = $state({})
  let alertingOverrideEntries = $state({})
  let registerNotice = $state('')
  let registerNoticeTone = $state('info')

  let sourceIpInput = $state('')
  let sourceTrustInput = $state('watchlist')
  let sourceExpiresAtInput = $state('')
  let sourceSaving = $state(false)

  let overrideDomainInput = $state('')
  let overrideModeInput = $state('inherit')
  let overrideMinAnomalyInput = $state('')
  let overrideMinIncidentInput = $state('')
  let overrideQuietHoursInput = $state(false)
  let overrideQuietStartInput = $state(22)
  let overrideQuietEndInput = $state(6)
  let overrideExpiresAtInput = $state('')
  let overrideSaving = $state(false)

  let timelineLoading = $state(false)
  let timelineError = $state(null)
  let timelineEvents = $state([])

  let registerFilter = $state('all')

  const plannerDomain = $derived.by(() => {
    if (domains.includes(selectedDomain)) {
      return selectedDomain
    }

    return domains[0] ?? ''
  })

  const plannerRangeLabel = $derived(
    dateRange?.valid && dateRange?.label
      ? dateRange.label
      : 'All available data'
  )

  const sourceTrustRows = $derived.by(() => {
    const entries = sourceTrustEntries && typeof sourceTrustEntries === 'object'
      ? sourceTrustEntries
      : {}

    return Object.entries(entries)
      .map(([sourceIp, entry]) => ({
        sourceIp,
        trust: String(entry?.trust ?? 'unknown'),
        expiresAt: entry?.expires_at ?? null,
        updatedAt: entry?.updated_at ?? null,
        updatedBy: entry?.updated_by ?? null,
      }))
      .sort((a, b) => {
        const left = parseTimestampMs(a.updatedAt) ?? 0
        const right = parseTimestampMs(b.updatedAt) ?? 0
        if (right !== left) {
          return right - left
        }
        return a.sourceIp.localeCompare(b.sourceIp)
      })
  })

  const alertingOverrideRows = $derived.by(() => {
    const entries = alertingOverrideEntries && typeof alertingOverrideEntries === 'object'
      ? alertingOverrideEntries
      : {}

    return Object.entries(entries)
      .map(([domain, entry]) => ({
        domain,
        mode: String(entry?.mode ?? 'inherit'),
        minAnomalyScore: entry?.min_anomaly_score,
        minIncidentProbability: entry?.min_incident_probability,
        quietHoursEnabled: Boolean(entry?.quiet_hours_enabled),
        quietStartHour: toFiniteNumber(entry?.quiet_start_hour, 22),
        quietEndHour: toFiniteNumber(entry?.quiet_end_hour, 6),
        expiresAt: entry?.expires_at ?? null,
        updatedAt: entry?.updated_at ?? null,
        updatedBy: entry?.updated_by ?? null,
      }))
      .sort((a, b) => a.domain.localeCompare(b.domain))
  })

  const staleSourceOverrideCount = $derived(
    sourceTrustRows.filter((row) => isStale(row.updatedAt)).length
  )

  const staleDomainOverrideCount = $derived(
    alertingOverrideRows.filter((row) => isStale(row.updatedAt)).length
  )

  const expiringSoonSourceOverrideCount = $derived(
    sourceTrustRows.filter((row) => isExpiringSoon(row.expiresAt)).length
  )

  const expiringSoonDomainOverrideCount = $derived(
    alertingOverrideRows.filter((row) => isExpiringSoon(row.expiresAt)).length
  )

  const timelineScopeLabel = $derived(
    plannerDomain ? `Showing ${plannerDomain}` : 'No domain selected'
  )

  const expiringSoonTotal = $derived(
    expiringSoonSourceOverrideCount + expiringSoonDomainOverrideCount
  )

  const timelineRows = $derived.by(() => {
    const rows = Array.isArray(timelineEvents) ? timelineEvents : []
    return rows.map((entry) => {
      const metadata = entry?.metadata && typeof entry.metadata === 'object'
        ? entry.metadata
        : {}
      const action = String(metadata.action ?? '').trim() || String(entry?.trigger_summary ?? '').trim() || 'Update'
      const actor = String(metadata.updated_by ?? metadata.operator ?? '').trim() || 'system'

      let detail = String(entry?.reason ?? '').trim()
      if (!detail && metadata.area === 'source_override') {
        detail = `${metadata.source_ip ?? 'source'} -> ${metadata.trust ?? 'unknown'}`
      } else if (!detail && metadata.area === 'domain_override') {
        detail = `${metadata.mode ?? 'inherit'} mode override`
      }

      return {
        id: entry?.id ?? `${entry?.created_at ?? ''}:${action}`,
        when: entry?.created_at ?? null,
        domain: entry?.domain ?? metadata.domain ?? null,
        action,
        actor,
        detail,
      }
    })
  })

  const visibleSourceTrustRows = $derived.by(() => {
    if (registerFilter === 'domain') {
      return []
    }

    if (registerFilter === 'stale') {
      return sourceTrustRows.filter((row) => isStale(row.updatedAt))
    }

    return sourceTrustRows
  })

  const visibleAlertingOverrideRows = $derived.by(() => {
    if (registerFilter === 'source') {
      return []
    }

    if (registerFilter === 'stale') {
      return alertingOverrideRows.filter((row) => isStale(row.updatedAt))
    }

    return alertingOverrideRows
  })

  const rolloutPlan = $derived.by(() => buildRolloutPlan(plannerSummary))
  const readinessChecks = $derived.by(() => buildReadinessChecks(plannerSummary))

  function toFiniteNumber(value, fallback = 0) {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : fallback
  }

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value))
  }

  function parseTimestampMs(value) {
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

  function toIsoFromLocalInputValue(value) {
    const raw = String(value ?? '').trim()
    if (!raw) {
      return null
    }

    const parsed = new Date(raw)
    if (Number.isNaN(parsed.getTime())) {
      return null
    }

    return parsed.toISOString()
  }

  function toLocalInputValue(value) {
    const parsed = parseTimestampMs(value)
    if (parsed === null) {
      return ''
    }

    const date = new Date(parsed)
    const year = String(date.getFullYear())
    const month = String(date.getMonth() + 1).padStart(2, '0')
    const day = String(date.getDate()).padStart(2, '0')
    const hour = String(date.getHours()).padStart(2, '0')
    const minute = String(date.getMinutes()).padStart(2, '0')
    return `${year}-${month}-${day}T${hour}:${minute}`
  }

  function formatUpdatedAt(value) {
    const parsed = parseTimestampMs(value)
    if (parsed === null) {
      return 'Unknown'
    }

    return new Date(parsed).toLocaleString([], {
      year: 'numeric',
      month: 'short',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })
  }

  function formatExpiryAt(value) {
    const parsed = parseTimestampMs(value)
    if (parsed === null) {
      return 'No expiry'
    }

    return new Date(parsed).toLocaleString([], {
      year: 'numeric',
      month: 'short',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })
  }

  function isStale(value) {
    const parsed = parseTimestampMs(value)
    if (parsed === null) {
      return false
    }

    return Date.now() - parsed > STALE_AFTER_MS
  }

  function isExpiringSoon(value) {
    const parsed = parseTimestampMs(value)
    if (parsed === null) {
      return false
    }

    const delta = parsed - Date.now()
    return delta > 0 && delta <= EXPIRING_SOON_MS
  }

  function expiryStatusLabel(value) {
    const parsed = parseTimestampMs(value)
    if (parsed === null) {
      return 'No expiry'
    }

    const delta = parsed - Date.now()
    if (delta <= 0) {
      return 'Expired'
    }

    if (delta <= EXPIRING_SOON_MS) {
      return 'Expiring soon'
    }

    const hours = Math.round(delta / (60 * 60 * 1000))
    if (hours < 48) {
      return `${hours}h left`
    }

    const days = Math.round(delta / (24 * 60 * 60 * 1000))
    return `${days}d left`
  }

  function formatTimeAgo(value) {
    const parsed = parseTimestampMs(value)
    if (parsed === null) {
      return 'Unknown time'
    }

    const deltaMs = Date.now() - parsed
    if (deltaMs < 60 * 1000) {
      return 'Just now'
    }

    const minutes = Math.floor(deltaMs / (60 * 1000))
    if (minutes < 60) {
      return `${minutes}m ago`
    }

    const hours = Math.floor(minutes / 60)
    if (hours < 24) {
      return `${hours}h ago`
    }

    const days = Math.floor(hours / 24)
    return `${days}d ago`
  }

  function formatTrust(trust) {
    if (trust === 'known') return 'Known source'
    if (trust === 'watchlist') return 'Watchlist'
    if (trust === 'suppressed') return 'Suppressed'
    return 'Unknown'
  }

  function trustTone(trust) {
    if (trust === 'known') return 'known'
    if (trust === 'watchlist') return 'watch'
    if (trust === 'suppressed') return 'suppressed'
    return 'unknown'
  }

  function formatMode(mode) {
    if (mode === 'force_on') return 'Force on'
    if (mode === 'force_off') return 'Force off'
    return 'Inherit'
  }

  function formatPercent(value, digits = 1) {
    return `${toFiniteNumber(value).toFixed(digits)}%`
  }

  function formatCount(value) {
    return Math.round(toFiniteNumber(value)).toLocaleString()
  }

  function policyModeLabel(mode) {
    const normalized = String(mode ?? 'none').trim().toLowerCase()
    if (normalized === 'reject') return 'Reject'
    if (normalized === 'quarantine') return 'Quarantine'
    if (normalized === 'none') return 'None'
    return normalized || 'None'
  }

  function policyPct(summary) {
    const raw = summary?.policy?.policy_pct
    if (raw == null || raw === '') {
      return 100
    }

    return clamp(Math.round(toFiniteNumber(raw, 100)), 0, 100)
  }

  function latestReportAgeDays(summary) {
    const latest = summary?.latest_report
    if (!latest || typeof latest !== 'object') {
      return null
    }

    const endTs = toFiniteNumber(latest.date_end, 0)
    const beginTs = toFiniteNumber(latest.date_begin, 0)
    const candidateTs = endTs > 0 ? endTs : beginTs
    if (candidateTs <= 0) {
      return null
    }

    return Math.floor((Date.now() - candidateTs * 1000) / (24 * 60 * 60 * 1000))
  }

  function latestReportLabel(summary) {
    const days = latestReportAgeDays(summary)
    if (days == null) {
      return 'No report window'
    }

    if (days <= 0) {
      return 'Today'
    }

    if (days === 1) {
      return '1 day ago'
    }

    return `${days} days ago`
  }

  function buildRolloutPlan(summary) {
    const totalCount = toFiniteNumber(summary?.total_count)
    const reportCount = toFiniteNumber(summary?.report_count)
    const failRate = toFiniteNumber(summary?.fail_rate)
    const passRate = toFiniteNumber(summary?.pass_rate)
    const failingSources = toFiniteNumber(summary?.failing_source_count)
    const policyMode = String(summary?.policy?.policy_p ?? 'none').trim().toLowerCase() || 'none'
    const pct = policyPct(summary)

    if (totalCount <= 0 || reportCount <= 0) {
      return {
        tone: 'neutral',
        title: 'No rollout decision yet',
        nextStep: 'Wait for more reporting volume before changing DMARC policy.',
        reason: 'This domain has no recent data in the selected window.',
        handoffCue: 'Review summary and confirm report freshness before policy planning.',
      }
    }

    if (failRate >= 10 || failingSources >= 5) {
      return {
        tone: 'danger',
        title: 'Hold enforcement changes',
        nextStep: 'Keep the current policy while investigation is active.',
        reason: 'Fail pressure or risky source count is still high.',
        handoffCue: 'Focus on failing sources and alignment gaps before tightening policy.',
      }
    }

    if (policyMode === 'none') {
      if (failRate <= 2 && passRate >= 97 && failingSources <= 1) {
        return {
          tone: 'good',
          title: 'Ready for quarantine pilot',
          nextStep: 'Move to quarantine at 25-50 percent, then verify for one reporting cycle.',
          reason: 'Alignment is stable with low residual failure and limited risky sources.',
          handoffCue: 'Open policy details and stage quarantine rollout in controlled increments.',
        }
      }

      if (failRate <= 5 && failingSources <= 3) {
        return {
          tone: 'watch',
          title: 'Near ready for enforcement',
          nextStep: 'Clean up top failing sources, then move to quarantine at 25 percent.',
          reason: 'Risk is trending manageable but not yet low enough for a clean rollout.',
          handoffCue: 'Review source inventory and clear unknown senders before policy uplift.',
        }
      }

      return {
        tone: 'danger',
        title: 'Not ready for enforcement',
        nextStep: 'Keep monitor mode and drive source remediation first.',
        reason: 'Failure rate remains too high for a safe policy increase.',
        handoffCue: 'Investigate high-fail sources and alignment causes before policy changes.',
      }
    }

    if (policyMode === 'quarantine') {
      if (pct < 100 && failRate <= 2.5 && failingSources <= 2) {
        return {
          tone: 'good',
          title: 'Scale quarantine coverage',
          nextStep: `Increase quarantine coverage from ${pct}% to ${Math.min(100, pct + 25)}%.`,
          reason: 'Current quarantine performance is stable at this stage.',
          handoffCue: 'Validate source trust overrides and increase quarantine percentage.',
        }
      }

      if (pct >= 100 && failRate <= 1 && failingSources <= 1) {
        return {
          tone: 'good',
          title: 'Evaluate reject readiness',
          nextStep: 'Run a reject readiness check and consider moving to reject in a pilot wave.',
          reason: 'Quarantine at full coverage is healthy with low failure pressure.',
          handoffCue: 'Compare known forwarders and exceptions before reject cutover.',
        }
      }

      return {
        tone: 'watch',
        title: 'Hold current quarantine posture',
        nextStep: 'Keep quarantine settings and continue reducing failing source pressure.',
        reason: 'Signal quality is mixed for the next enforcement step.',
        handoffCue: 'Use failures and source drilldown to resolve remaining risky senders.',
      }
    }

    if (policyMode === 'reject') {
      if (failRate <= 1.5 && failingSources <= 2) {
        return {
          tone: 'good',
          title: 'Maintain reject policy',
          nextStep: 'Keep reject in place and monitor for drift.',
          reason: 'Reject posture is stable with healthy alignment outcomes.',
          handoffCue: 'Audit overrides periodically to keep reject posture clean.',
        }
      }

      return {
        tone: 'watch',
        title: 'Tune reject exceptions',
        nextStep: 'Keep reject, but tighten exception hygiene and monitor suppression drift.',
        reason: 'Residual failures suggest temporary exceptions may need cleanup.',
        handoffCue: 'Review stale overrides and unknown source decisions for this domain.',
      }
    }

    return {
      tone: 'neutral',
      title: 'Review policy posture',
      nextStep: 'Validate policy configuration and continue monitoring trend stability.',
      reason: 'Policy mode is not one of the standard DMARC rollout states.',
      handoffCue: 'Confirm policy mode and alignment behavior in domain investigation.',
    }
  }

  function checkState(value, passThreshold, watchThreshold, reverse = false) {
    if (!reverse) {
      if (value <= passThreshold) return 'pass'
      if (value <= watchThreshold) return 'watch'
      return 'fail'
    }

    if (value >= passThreshold) return 'pass'
    if (value >= watchThreshold) return 'watch'
    return 'fail'
  }

  function buildReadinessChecks(summary) {
    const totalCount = toFiniteNumber(summary?.total_count)
    if (totalCount <= 0) {
      return [
        {
          id: 'data',
          label: 'Reporting volume',
          state: 'watch',
          detail: 'No messages in the selected date range.',
        },
      ]
    }

    const failRate = toFiniteNumber(summary?.fail_rate)
    const failingSources = toFiniteNumber(summary?.failing_source_count)
    const spfAligned = toFiniteNumber(summary?.spf_aligned_rate)
    const dkimAligned = toFiniteNumber(summary?.dkim_aligned_rate)
    const spfAuth = toFiniteNumber(summary?.spf_auth_pass_rate)
    const dkimAuth = toFiniteNumber(summary?.dkim_auth_pass_rate)
    const alignmentGap = Math.max(spfAuth - spfAligned, dkimAuth - dkimAligned)
    const freshnessDays = latestReportAgeDays(summary)

    return [
      {
        id: 'fail-rate',
        label: 'Failure pressure',
        state: checkState(failRate, 2, 5),
        detail: `${formatPercent(failRate)} fail in the current window.`,
      },
      {
        id: 'sources',
        label: 'Risky source spread',
        state: checkState(failingSources, 1, 3),
        detail: `${formatCount(failingSources)} failing source signatures observed.`,
      },
      {
        id: 'alignment-gap',
        label: 'Auth to alignment gap',
        state: checkState(alignmentGap, 4, 10),
        detail: `${formatPercent(alignmentGap)} gap between auth pass and alignment pass.`,
      },
      {
        id: 'freshness',
        label: 'Report freshness',
        state: freshnessDays == null ? 'watch' : checkState(freshnessDays, 2, 5),
        detail: freshnessDays == null
          ? 'Latest report window is unavailable.'
          : `Latest report ended ${freshnessDays} day(s) ago.`,
      },
    ]
  }

  function rangeRequest() {
    if (!dateRange?.valid) {
      return {}
    }

    return {
      startTs: Number.isInteger(dateRange.startTs) ? dateRange.startTs : undefined,
      endTs: Number.isInteger(dateRange.endTs) ? dateRange.endTs : undefined,
    }
  }

  async function loadPlannerSummary(domain) {
    const normalizedDomain = String(domain ?? '').trim()
    if (!normalizedDomain) {
      plannerSummary = null
      plannerError = null
      plannerLoading = false
      return
    }

    const token = ++plannerRequestToken
    plannerLoading = true
    plannerError = null

    try {
      const payload = await getDomainSummary(normalizedDomain, rangeRequest())
      if (token !== plannerRequestToken) {
        return
      }

      plannerSummary = payload ?? null
    } catch (error) {
      if (token !== plannerRequestToken) {
        return
      }

      plannerSummary = null
      plannerError = `Failed to load rollout metrics: ${error.message}`
    } finally {
      if (token === plannerRequestToken) {
        plannerLoading = false
      }
    }
  }

  async function loadRegisters() {
    registerLoading = true
    registerError = null

    try {
      const [sourcePayload, overridePayload] = await Promise.all([
        getSourceTrustOverrides(),
        getAlertingDomainOverrides(),
      ])

      sourceTrustEntries = sourcePayload?.entries && typeof sourcePayload.entries === 'object'
        ? sourcePayload.entries
        : {}
      alertingOverrideEntries = overridePayload?.entries && typeof overridePayload.entries === 'object'
        ? overridePayload.entries
        : {}
    } catch (error) {
      registerError = `Failed to load override registers: ${error.message}`
    } finally {
      registerLoading = false
    }
  }

  async function loadTimeline(domain = plannerDomain) {
    timelineLoading = true
    timelineError = null

    try {
      const payload = await getAlertHistory({
        limit: TIMELINE_LIMIT,
        domain,
        eventType: 'remediation',
      })
      timelineEvents = Array.isArray(payload?.events) ? payload.events : []
    } catch (error) {
      timelineError = `Failed to load remediation timeline: ${error.message}`
    } finally {
      timelineLoading = false
    }
  }

  async function appendRemediationTimelineEvent({ domain, action, detail, metadata = {} } = {}) {
    const normalizedDomain = String(domain ?? '').trim() || null
    const triggerSummary = String(action ?? '').trim() || 'Remediation update'
    const reason = String(detail ?? '').trim() || null

    const event = {
      created_at: new Date().toISOString(),
      domain: normalizedDomain,
      outcome: 'sent',
      trigger_summary: triggerSummary,
      reason,
      metadata: {
        event_type: 'remediation',
        action: triggerSummary,
        operator: 'remediation-ui',
        updated_by: 'remediation-ui',
        ...metadata,
      },
    }

    try {
      await appendAlertHistoryEntries([event])
    } catch {
      // Timeline should never block remediation actions.
    }
  }

  function showRegisterNotice(message, tone = 'info') {
    registerNotice = message
    registerNoticeTone = tone
  }

  function handlePlannerDomainChange(event) {
    const nextDomain = event.currentTarget.value
    onSelectDomain(nextDomain)
    if (!overrideDomainInput) {
      overrideDomainInput = nextDomain
    }
  }

  async function saveSourceOverride() {
    const sourceIp = sourceIpInput.trim()
    if (!sourceIp) {
      showRegisterNotice('Enter a source IP before saving.', 'error')
      return
    }

    const expiresAt = toIsoFromLocalInputValue(sourceExpiresAtInput)
    if (sourceExpiresAtInput && !expiresAt) {
      showRegisterNotice('Expiry must be a valid date-time.', 'error')
      return
    }

    sourceSaving = true
    registerError = null

    try {
      await saveSourceTrustOverride({
        sourceIp,
        trust: sourceTrustInput,
        expiresAt,
        updatedBy: 'remediation-ui',
      })

      await appendRemediationTimelineEvent({
        domain: plannerDomain,
        action: 'Source override saved',
        detail: `${sourceIp} set to ${sourceTrustInput}${expiresAt ? ` until ${formatExpiryAt(expiresAt)}` : ''}`,
        metadata: {
          area: 'source_override',
          source_ip: sourceIp,
          trust: sourceTrustInput,
          expires_at: expiresAt,
          domain: plannerDomain || null,
        },
      })

      sourceIpInput = ''
      sourceExpiresAtInput = ''
      await Promise.all([loadRegisters(), loadTimeline(plannerDomain)])
      showRegisterNotice('Source override saved.', 'success')
    } catch (error) {
      showRegisterNotice(`Unable to save source override: ${error.message}`, 'error')
    } finally {
      sourceSaving = false
    }
  }

  async function removeSourceOverride(sourceIp) {
    sourceSaving = true
    registerError = null

    try {
      await deleteSourceTrustOverride({ sourceIp, updatedBy: 'remediation-ui' })

      await appendRemediationTimelineEvent({
        domain: plannerDomain,
        action: 'Source override removed',
        detail: `${sourceIp} reverted to unknown trust.`,
        metadata: {
          area: 'source_override',
          source_ip: sourceIp,
          trust: 'unknown',
          domain: plannerDomain || null,
        },
      })

      await Promise.all([loadRegisters(), loadTimeline(plannerDomain)])
      showRegisterNotice('Source override removed.', 'success')
    } catch (error) {
      showRegisterNotice(`Unable to remove source override: ${error.message}`, 'error')
    } finally {
      sourceSaving = false
    }
  }

  function toOptionalNumber(raw, minimum, maximum) {
    const text = String(raw ?? '').trim()
    if (!text) {
      return null
    }

    const parsed = Number(text)
    if (!Number.isFinite(parsed)) {
      return null
    }

    return clamp(parsed, minimum, maximum)
  }

  async function saveDomainOverride() {
    const domain = String(overrideDomainInput ?? '').trim()
    if (!domain) {
      showRegisterNotice('Choose a domain for the alert override.', 'error')
      return
    }

    const expiresAt = toIsoFromLocalInputValue(overrideExpiresAtInput)
    if (overrideExpiresAtInput && !expiresAt) {
      showRegisterNotice('Expiry must be a valid date-time.', 'error')
      return
    }

    overrideSaving = true
    registerError = null

    try {
      await saveAlertingDomainOverride({
        domain,
        mode: overrideModeInput,
        minAnomalyScore: toOptionalNumber(overrideMinAnomalyInput, 0, 100),
        minIncidentProbability: toOptionalNumber(overrideMinIncidentInput, 0, 1),
        quietHoursEnabled: overrideQuietHoursInput,
        quietStartHour: clamp(Math.round(toFiniteNumber(overrideQuietStartInput, 22)), 0, 23),
        quietEndHour: clamp(Math.round(toFiniteNumber(overrideQuietEndInput, 6)), 0, 23),
        expiresAt,
        updatedBy: 'remediation-ui',
      })

      await appendRemediationTimelineEvent({
        domain,
        action: 'Domain override saved',
        detail: `${domain} set to ${overrideModeInput}${expiresAt ? ` until ${formatExpiryAt(expiresAt)}` : ''}`,
        metadata: {
          area: 'domain_override',
          domain,
          mode: overrideModeInput,
          min_anomaly_score: toOptionalNumber(overrideMinAnomalyInput, 0, 100),
          min_incident_probability: toOptionalNumber(overrideMinIncidentInput, 0, 1),
          expires_at: expiresAt,
        },
      })

      await Promise.all([loadRegisters(), loadTimeline(plannerDomain)])
      showRegisterNotice('Domain override saved.', 'success')
    } catch (error) {
      showRegisterNotice(`Unable to save domain override: ${error.message}`, 'error')
    } finally {
      overrideSaving = false
    }
  }

  function editDomainOverride(row) {
    overrideDomainInput = row.domain
    overrideModeInput = row.mode
    overrideMinAnomalyInput = row.minAnomalyScore == null ? '' : String(row.minAnomalyScore)
    overrideMinIncidentInput = row.minIncidentProbability == null ? '' : String(row.minIncidentProbability)
    overrideQuietHoursInput = Boolean(row.quietHoursEnabled)
    overrideQuietStartInput = clamp(Math.round(toFiniteNumber(row.quietStartHour, 22)), 0, 23)
    overrideQuietEndInput = clamp(Math.round(toFiniteNumber(row.quietEndHour, 6)), 0, 23)
    overrideExpiresAtInput = toLocalInputValue(row.expiresAt)
  }

  async function removeDomainOverride(domain) {
    overrideSaving = true
    registerError = null

    try {
      await deleteAlertingDomainOverride({ domain, updatedBy: 'remediation-ui' })

      await appendRemediationTimelineEvent({
        domain,
        action: 'Domain override removed',
        detail: `${domain} returned to inherited alerting defaults.`,
        metadata: {
          area: 'domain_override',
          domain,
          mode: 'inherit',
        },
      })

      await Promise.all([loadRegisters(), loadTimeline(plannerDomain)])
      showRegisterNotice('Domain override removed.', 'success')
    } catch (error) {
      showRegisterNotice(`Unable to remove domain override: ${error.message}`, 'error')
    } finally {
      overrideSaving = false
    }
  }

  function openSelectedDomainInvestigation() {
    if (!plannerDomain) {
      return
    }

    onOpenDomain(plannerDomain, {
      origin: 'remediation',
      focus: 'policy',
      cue: rolloutPlan.handoffCue,
    })
  }

  function checkToneClass(state) {
    if (state === 'pass') return 'check-pass'
    if (state === 'fail') return 'check-fail'
    return 'check-watch'
  }

  function recommendationToneClass(tone) {
    if (tone === 'good') return 'recommend-good'
    if (tone === 'danger') return 'recommend-danger'
    if (tone === 'watch') return 'recommend-watch'
    return 'recommend-neutral'
  }

  function formatQuietHours(row) {
    if (!row.quietHoursEnabled) {
      return 'Disabled'
    }

    const start = String(Math.round(toFiniteNumber(row.quietStartHour, 22))).padStart(2, '0')
    const end = String(Math.round(toFiniteNumber(row.quietEndHour, 6))).padStart(2, '0')
    return `${start}:00 to ${end}:00`
  }

  $effect(() => {
    const domain = plannerDomain
    const rangeKey = dateRange?.valid
      ? `${dateRange.startTs}:${dateRange.endTs}`
      : 'all'
    const nextPlannerRequestKey = `${domain}:${rangeKey}`

    if (!domain) {
      plannerSummary = null
      plannerError = null
      plannerRequestKey = ''
      return
    }

    if (nextPlannerRequestKey === plannerRequestKey) {
      return
    }

    plannerRequestKey = nextPlannerRequestKey
    void loadPlannerSummary(domain)
  })

  $effect(() => {
    if (!overrideDomainInput && plannerDomain) {
      overrideDomainInput = plannerDomain
    }
  })

  $effect(() => {
    if (!plannerDomain) {
      timelineEvents = []
      timelineError = null
      return
    }

    void loadTimeline(plannerDomain)
  })

  onMount(() => {
    void Promise.all([loadRegisters(), loadTimeline(plannerDomain)])
  })
</script>

<section class="workspace-panel">
  <div class="section-header">
    <div>
      <p class="section-eyebrow">Remediation view</p>
      <h1>Policy rollout planner and exception register</h1>
      <p class="section-copy">
        Promote safe DMARC policy changes and keep exception drift under control.
      </p>
      <p class="range-note">Window: {plannerRangeLabel}</p>
    </div>
  </div>

  <section class="panel rollout-panel" aria-label="DMARC rollout planner">
    <div class="panel-head">
      <div>
        <p class="panel-eyebrow">2. DMARC rollout planner</p>
        <h2>Readiness for the next policy step</h2>
      </div>

      <div class="planner-controls">
        <label>
          <span>Domain</span>
          <select value={plannerDomain} onchange={handlePlannerDomainChange}>
            {#each domains as domain}
              <option value={domain}>{domain}</option>
            {/each}
          </select>
        </label>
        <button class="action-btn secondary-btn" onclick={() => loadPlannerSummary(plannerDomain)} disabled={plannerLoading || !plannerDomain}>
          {plannerLoading ? 'Refreshing...' : 'Refresh planner'}
        </button>
        <button class="action-btn primary-btn" onclick={openSelectedDomainInvestigation} disabled={!plannerDomain}>
          Open investigation
        </button>
      </div>
    </div>

    {#if plannerError}
      <p class="inline-error">{plannerError}</p>
    {/if}

    {#if !plannerDomain}
      <p class="empty">No domains are available yet. Run ingestion to generate DMARC data first.</p>
    {:else if plannerLoading && !plannerSummary}
      <div class="loading-box">Loading rollout metrics...</div>
    {:else if plannerSummary}
      <div class="planner-kpis">
        <article class="kpi-card">
          <p>Current policy</p>
          <strong>{policyModeLabel(plannerSummary?.policy?.policy_p)} ({policyPct(plannerSummary)}%)</strong>
        </article>
        <article class="kpi-card">
          <p>Fail rate</p>
          <strong>{formatPercent(plannerSummary?.fail_rate)}</strong>
        </article>
        <article class="kpi-card">
          <p>Failing sources</p>
          <strong>{formatCount(plannerSummary?.failing_source_count)}</strong>
        </article>
        <article class="kpi-card">
          <p>Latest report</p>
          <strong>{latestReportLabel(plannerSummary)}</strong>
        </article>
      </div>

      <article class={`recommendation ${recommendationToneClass(rolloutPlan.tone)}`}>
        <h3>{rolloutPlan.title}</h3>
        <p class="recommend-next">{rolloutPlan.nextStep}</p>
        <p class="recommend-reason">{rolloutPlan.reason}</p>
      </article>

      <div class="checks-grid">
        {#each readinessChecks as check}
          <article class={`check-card ${checkToneClass(check.state)}`}>
            <p class="check-label">{check.label}</p>
            <p class="check-detail">{check.detail}</p>
          </article>
        {/each}
      </div>
    {/if}
  </section>

  <section class="panel register-panel" aria-label="Exceptions and overrides register">
    <div class="panel-head">
      <div>
        <p class="panel-eyebrow">3. Exceptions and overrides register</p>
        <h2>Source trust and domain override inventory</h2>
      </div>

      <div class="register-actions">
        <div class="filter-group" role="group" aria-label="Register filters">
          <button class="filter-btn" class:active={registerFilter === 'all'} onclick={() => (registerFilter = 'all')}>
            All
          </button>
          <button class="filter-btn" class:active={registerFilter === 'source'} onclick={() => (registerFilter = 'source')}>
            Source trust
          </button>
          <button class="filter-btn" class:active={registerFilter === 'domain'} onclick={() => (registerFilter = 'domain')}>
            Domain overrides
          </button>
          <button class="filter-btn" class:active={registerFilter === 'stale'} onclick={() => (registerFilter = 'stale')}>
            Stale ({staleSourceOverrideCount + staleDomainOverrideCount})
          </button>
        </div>
        <button class="action-btn secondary-btn" onclick={loadRegisters} disabled={registerLoading}>
          {registerLoading ? 'Refreshing...' : 'Refresh register'}
        </button>
      </div>
    </div>

    {#if registerError}
      <p class="inline-error">{registerError}</p>
    {/if}

    {#if registerNotice}
      <p class={`inline-notice ${registerNoticeTone}`}>{registerNotice}</p>
    {/if}

    {#if expiringSoonTotal > 0}
      <p class="inline-notice warning">
        {expiringSoonTotal} override(s) will expire within 72 hours. Review and renew if still needed.
      </p>
    {/if}

    {#if registerFilter !== 'domain'}
      <article class="register-block">
        <header>
          <h3>Source trust overrides</h3>
          <p>Flag known senders, watchlist candidates, and suppressions used during remediation.</p>
        </header>

        <div class="form-row">
          <label>
            <span>Source IP</span>
            <input
              type="text"
              placeholder="198.51.100.10"
              value={sourceIpInput}
              oninput={(event) => (sourceIpInput = event.currentTarget.value)}
            />
          </label>
          <label>
            <span>Trust state</span>
            <select value={sourceTrustInput} onchange={(event) => (sourceTrustInput = event.currentTarget.value)}>
              <option value="known">Known source</option>
              <option value="watchlist">Watchlist</option>
              <option value="suppressed">Suppressed</option>
            </select>
          </label>
          <label>
            <span>Expires at</span>
            <input
              type="datetime-local"
              value={sourceExpiresAtInput}
              oninput={(event) => (sourceExpiresAtInput = event.currentTarget.value)}
            />
          </label>
          <button class="action-btn primary-btn" onclick={saveSourceOverride} disabled={sourceSaving}>
            {sourceSaving ? 'Saving...' : 'Save source override'}
          </button>
        </div>

        {#if visibleSourceTrustRows.length === 0}
          <p class="empty small">No source trust overrides in this view.</p>
        {:else}
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Source IP</th>
                  <th>Trust</th>
                  <th>Expires</th>
                  <th>Updated</th>
                  <th>Operator</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {#each visibleSourceTrustRows as row}
                  <tr>
                    <td class="mono">{row.sourceIp}</td>
                    <td>
                      <span class={`trust-badge ${trustTone(row.trust)}`}>{formatTrust(row.trust)}</span>
                      {#if isStale(row.updatedAt)}
                        <span class="stale-chip">Stale</span>
                      {/if}
                    </td>
                    <td>
                      <span>{formatExpiryAt(row.expiresAt)}</span>
                      {#if isExpiringSoon(row.expiresAt)}
                        <span class="expiring-chip">{expiryStatusLabel(row.expiresAt)}</span>
                      {/if}
                    </td>
                    <td>{formatUpdatedAt(row.updatedAt)}</td>
                    <td>{row.updatedBy || 'system'}</td>
                    <td class="action-cell">
                      <button class="table-action" onclick={() => removeSourceOverride(row.sourceIp)} disabled={sourceSaving}>
                        Remove
                      </button>
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        {/if}
      </article>
    {/if}

    {#if registerFilter !== 'source'}
      <article class="register-block">
        <header>
          <h3>Domain alerting overrides</h3>
          <p>Track domain-level alerting exceptions and temporary thresholds used during rollout.</p>
        </header>

        <div class="form-row domain-form-row">
          <label>
            <span>Domain</span>
            <select value={overrideDomainInput} onchange={(event) => (overrideDomainInput = event.currentTarget.value)}>
              {#each domains as domain}
                <option value={domain}>{domain}</option>
              {/each}
            </select>
          </label>

          <label>
            <span>Mode</span>
            <select value={overrideModeInput} onchange={(event) => (overrideModeInput = event.currentTarget.value)}>
              <option value="inherit">Inherit</option>
              <option value="force_on">Force on</option>
              <option value="force_off">Force off</option>
            </select>
          </label>

          <label>
            <span>Min anomaly</span>
            <input
              type="number"
              min="0"
              max="100"
              step="1"
              value={overrideMinAnomalyInput}
              oninput={(event) => (overrideMinAnomalyInput = event.currentTarget.value)}
              placeholder="Default"
            />
          </label>

          <label>
            <span>Min incident</span>
            <input
              type="number"
              min="0"
              max="1"
              step="0.01"
              value={overrideMinIncidentInput}
              oninput={(event) => (overrideMinIncidentInput = event.currentTarget.value)}
              placeholder="Default"
            />
          </label>

          <label class="checkbox-field">
            <input
              type="checkbox"
              checked={overrideQuietHoursInput}
              onchange={(event) => (overrideQuietHoursInput = event.currentTarget.checked)}
            />
            <span>Quiet hours</span>
          </label>

          <label>
            <span>Quiet start</span>
            <input
              type="number"
              min="0"
              max="23"
              step="1"
              value={overrideQuietStartInput}
              oninput={(event) => (overrideQuietStartInput = event.currentTarget.value)}
            />
          </label>

          <label>
            <span>Quiet end</span>
            <input
              type="number"
              min="0"
              max="23"
              step="1"
              value={overrideQuietEndInput}
              oninput={(event) => (overrideQuietEndInput = event.currentTarget.value)}
            />
          </label>

          <label>
            <span>Expires at</span>
            <input
              type="datetime-local"
              value={overrideExpiresAtInput}
              oninput={(event) => (overrideExpiresAtInput = event.currentTarget.value)}
            />
          </label>

          <button class="action-btn primary-btn" onclick={saveDomainOverride} disabled={overrideSaving || !overrideDomainInput}>
            {overrideSaving ? 'Saving...' : 'Save domain override'}
          </button>
        </div>

        {#if visibleAlertingOverrideRows.length === 0}
          <p class="empty small">No domain overrides in this view.</p>
        {:else}
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Domain</th>
                  <th>Mode</th>
                  <th>Thresholds</th>
                  <th>Quiet hours</th>
                  <th>Expires</th>
                  <th>Updated</th>
                  <th>Operator</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {#each visibleAlertingOverrideRows as row}
                  <tr>
                    <td>{row.domain}</td>
                    <td>
                      <span>{formatMode(row.mode)}</span>
                      {#if isStale(row.updatedAt)}
                        <span class="stale-chip">Stale</span>
                      {/if}
                    </td>
                    <td>
                      <div class="metric-stack">
                        <span>Anomaly: {row.minAnomalyScore == null ? 'Default' : row.minAnomalyScore}</span>
                        <span>Incident: {row.minIncidentProbability == null ? 'Default' : row.minIncidentProbability}</span>
                      </div>
                    </td>
                    <td>{formatQuietHours(row)}</td>
                    <td>
                      <span>{formatExpiryAt(row.expiresAt)}</span>
                      {#if isExpiringSoon(row.expiresAt)}
                        <span class="expiring-chip">{expiryStatusLabel(row.expiresAt)}</span>
                      {/if}
                    </td>
                    <td>{formatUpdatedAt(row.updatedAt)}</td>
                    <td>{row.updatedBy || 'system'}</td>
                    <td class="action-cell">
                      <button class="table-action" onclick={() => editDomainOverride(row)} disabled={overrideSaving}>
                        Edit
                      </button>
                      <button class="table-action danger" onclick={() => removeDomainOverride(row.domain)} disabled={overrideSaving}>
                        Remove
                      </button>
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        {/if}
      </article>
    {/if}
  </section>

  <section class="panel timeline-panel" aria-label="Remediation timeline">
    <div class="panel-head">
      <div>
        <p class="panel-eyebrow">Timeline</p>
        <h2>Remediation timeline</h2>
        <p class="timeline-scope">{timelineScopeLabel}</p>
      </div>

      <button
        class="action-btn secondary-btn"
        onclick={() => loadTimeline(plannerDomain)}
        disabled={timelineLoading || !plannerDomain}
      >
        {timelineLoading ? 'Refreshing...' : 'Refresh timeline'}
      </button>
    </div>

    {#if timelineError}
      <p class="inline-error">{timelineError}</p>
    {/if}

    {#if !plannerDomain}
      <p class="empty">Select a domain to view remediation timeline entries.</p>
    {:else if timelineLoading && timelineRows.length === 0}
      <div class="loading-box">Loading remediation timeline...</div>
    {:else if timelineRows.length === 0}
      <p class="empty">No remediation events recorded for this domain yet.</p>
    {:else}
      <div class="timeline-list">
        {#each timelineRows as row}
          <article class="timeline-item">
            <header>
              <p class="timeline-action">{row.action}</p>
              <p class="timeline-meta">
                {formatTimeAgo(row.when)} · {formatUpdatedAt(row.when)} · {row.actor}
              </p>
            </header>
            {#if row.detail}
              <p class="timeline-detail">{row.detail}</p>
            {/if}
          </article>
        {/each}
      </div>
    {/if}
  </section>
</section>

<style>
  .workspace-panel {
    display: grid;
    gap: 0.5rem;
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
    max-width: 78ch;
    line-height: 1.45;
  }

  .range-note {
    margin-top: 0.32rem;
    color: #0369a1;
    font-size: 0.8rem;
    font-weight: 620;
  }

  .panel {
    margin: 0 1.5rem;
    border: 1px solid #dbe7f3;
    border-radius: 14px;
    background: #ffffff;
    padding: 0.85rem;
    display: grid;
    gap: 0.8rem;
  }

  .panel-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 0.75rem;
    flex-wrap: wrap;
  }

  .panel-eyebrow {
    font-size: 0.68rem;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    font-weight: 700;
    color: #64748b;
  }

  h2 {
    margin-top: 0.2rem;
    font-size: 1rem;
    color: #0f172a;
  }

  .planner-controls,
  .register-actions {
    display: flex;
    align-items: flex-end;
    gap: 0.5rem;
    flex-wrap: wrap;
  }

  label {
    display: grid;
    gap: 0.22rem;
    font-size: 0.74rem;
    color: #475569;
  }

  select,
  input[type='text'],
  input[type='number'],
  input[type='datetime-local'] {
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    background: #f8fafc;
    color: #0f172a;
    padding: 0.38rem 0.46rem;
    font-size: 0.83rem;
    min-width: 120px;
  }

  .action-btn {
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 0.37rem 0.62rem;
    background: #f8fafc;
    color: #1e293b;
    font-size: 0.79rem;
    font-weight: 620;
    cursor: pointer;
    white-space: nowrap;
  }

  .action-btn:disabled {
    cursor: wait;
    color: #94a3b8;
  }

  .primary-btn {
    border-color: #0284c7;
    background: #e0f2fe;
    color: #0c4a6e;
  }

  .secondary-btn {
    border-color: #cbd5e1;
    background: #f8fafc;
    color: #334155;
  }

  .loading-box,
  .empty {
    border: 1px dashed #cbd5e1;
    border-radius: 12px;
    background: #f8fafc;
    color: #475569;
    padding: 0.85rem;
    text-align: center;
    font-size: 0.84rem;
  }

  .empty.small {
    padding: 0.68rem;
    text-align: left;
  }

  .planner-kpis {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
    gap: 0.55rem;
  }

  .kpi-card {
    border: 1px solid #e2e8f0;
    border-radius: 12px;
    background: #f8fafc;
    padding: 0.66rem;
    display: grid;
    gap: 0.23rem;
  }

  .kpi-card p {
    color: #64748b;
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    font-weight: 700;
  }

  .kpi-card strong {
    color: #0f172a;
    font-size: 1.04rem;
  }

  .recommendation {
    border: 1px solid #dbe7f3;
    border-radius: 12px;
    padding: 0.72rem 0.74rem;
    display: grid;
    gap: 0.35rem;
  }

  .recommendation h3 {
    font-size: 0.95rem;
    color: #0f172a;
  }

  .recommend-next {
    font-size: 0.85rem;
    color: #1e293b;
    font-weight: 620;
  }

  .recommend-reason {
    font-size: 0.81rem;
    color: #475569;
    line-height: 1.45;
  }

  .recommend-good {
    border-color: #86efac;
    background: #f0fdf4;
  }

  .recommend-watch {
    border-color: #fde68a;
    background: #fffbeb;
  }

  .recommend-danger {
    border-color: #fecaca;
    background: #fff1f2;
  }

  .recommend-neutral {
    border-color: #dbe7f3;
    background: #f8fafc;
  }

  .checks-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 0.55rem;
  }

  .check-card {
    border: 1px solid #dbe7f3;
    border-radius: 10px;
    padding: 0.62rem;
    display: grid;
    gap: 0.22rem;
    background: #f8fafc;
  }

  .check-label {
    font-size: 0.78rem;
    font-weight: 700;
    color: #1e293b;
  }

  .check-detail {
    color: #475569;
    font-size: 0.77rem;
    line-height: 1.4;
  }

  .check-pass {
    border-color: #86efac;
    background: #f0fdf4;
  }

  .check-watch {
    border-color: #fde68a;
    background: #fffbeb;
  }

  .check-fail {
    border-color: #fecaca;
    background: #fff1f2;
  }

  .filter-group {
    display: flex;
    align-items: center;
    border: 1px solid #d4e2ee;
    border-radius: 9px;
    background: #f8fafc;
    overflow: hidden;
  }

  .filter-btn {
    border: 0;
    background: transparent;
    color: #334155;
    padding: 0.36rem 0.56rem;
    font-size: 0.76rem;
    font-weight: 620;
    cursor: pointer;
  }

  .filter-btn.active {
    background: #e0f2fe;
    color: #0c4a6e;
  }

  .register-block {
    border: 1px solid #e2e8f0;
    border-radius: 12px;
    background: #f8fafc;
    padding: 0.75rem;
    display: grid;
    gap: 0.64rem;
  }

  .register-block h3 {
    font-size: 0.92rem;
    color: #0f172a;
  }

  .register-block p {
    margin-top: 0.15rem;
    color: #64748b;
    font-size: 0.79rem;
    line-height: 1.35;
  }

  .form-row {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 0.45rem;
    align-items: end;
  }

  .domain-form-row {
    grid-template-columns: repeat(auto-fit, minmax(130px, 1fr));
  }

  .checkbox-field {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    background: #ffffff;
    padding: 0.45rem 0.55rem;
    min-height: 35px;
  }

  .checkbox-field input {
    margin: 0;
  }

  .table-wrap {
    overflow-x: auto;
  }

  table {
    width: 100%;
    border-collapse: collapse;
    min-width: 780px;
  }

  th,
  td {
    text-align: left;
    padding: 0.52rem 0.44rem;
    border-top: 1px solid #e2e8f0;
    vertical-align: top;
    font-size: 0.79rem;
    color: #1e293b;
  }

  th {
    color: #64748b;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    font-size: 0.68rem;
    font-weight: 700;
    background: #f8fafc;
    border-top: 0;
  }

  .mono {
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 0.76rem;
  }

  .metric-stack {
    display: grid;
    gap: 0.1rem;
    font-size: 0.76rem;
    color: #334155;
  }

  .trust-badge {
    display: inline-flex;
    align-items: center;
    border-radius: 999px;
    padding: 0.14rem 0.5rem;
    font-size: 0.72rem;
    font-weight: 620;
    border: 1px solid transparent;
    margin-right: 0.34rem;
  }

  .trust-badge.known {
    background: #dcfce7;
    color: #166534;
    border-color: #bbf7d0;
  }

  .trust-badge.watch {
    background: #fffbeb;
    color: #92400e;
    border-color: #fde68a;
  }

  .trust-badge.suppressed {
    background: #fee2e2;
    color: #991b1b;
    border-color: #fecaca;
  }

  .trust-badge.unknown {
    background: #e2e8f0;
    color: #334155;
    border-color: #cbd5e1;
  }

  .stale-chip {
    display: inline-flex;
    align-items: center;
    border-radius: 999px;
    border: 1px solid #fecaca;
    background: #fff1f2;
    color: #be123c;
    font-size: 0.7rem;
    font-weight: 620;
    padding: 0.12rem 0.44rem;
  }

  .expiring-chip {
    display: inline-flex;
    align-items: center;
    border-radius: 999px;
    border: 1px solid #fde68a;
    background: #fffbeb;
    color: #92400e;
    font-size: 0.7rem;
    font-weight: 620;
    padding: 0.12rem 0.44rem;
    margin-left: 0.28rem;
  }

  .action-cell {
    display: flex;
    gap: 0.35rem;
  }

  .table-action {
    border: 1px solid #cbd5e1;
    border-radius: 7px;
    background: #ffffff;
    color: #334155;
    font-size: 0.73rem;
    font-weight: 620;
    padding: 0.25rem 0.45rem;
    cursor: pointer;
  }

  .table-action:disabled {
    cursor: wait;
    color: #94a3b8;
  }

  .table-action.danger {
    border-color: #fecaca;
    color: #b91c1c;
    background: #fff1f2;
  }

  .inline-error,
  .inline-notice {
    border: 1px solid transparent;
    border-radius: 10px;
    padding: 0.5rem 0.62rem;
    font-size: 0.8rem;
  }

  .inline-error {
    border-color: #fecaca;
    background: #fff1f2;
    color: #b91c1c;
  }

  .inline-notice {
    border-color: #cbd5e1;
    background: #f8fafc;
    color: #334155;
  }

  .inline-notice.success {
    border-color: #bbf7d0;
    background: #f0fdf4;
    color: #166534;
  }

  .inline-notice.error {
    border-color: #fecaca;
    background: #fff1f2;
    color: #b91c1c;
  }

  .inline-notice.warning {
    border-color: #fde68a;
    background: #fffbeb;
    color: #92400e;
  }

  .timeline-scope {
    margin-top: 0.2rem;
    font-size: 0.8rem;
    color: #0369a1;
    font-weight: 620;
  }

  .timeline-list {
    display: grid;
    gap: 0.56rem;
  }

  .timeline-item {
    border: 1px solid #e2e8f0;
    border-radius: 12px;
    background: #f8fafc;
    padding: 0.66rem;
    display: grid;
    gap: 0.2rem;
  }

  .timeline-action {
    font-size: 0.84rem;
    font-weight: 700;
    color: #0f172a;
  }

  .timeline-meta {
    margin-top: 0.2rem;
    font-size: 0.76rem;
    color: #64748b;
  }

  .timeline-detail {
    margin-top: 0.3rem;
    font-size: 0.79rem;
    color: #334155;
    line-height: 1.4;
  }

  @media (max-width: 980px) {
    .panel-head {
      flex-direction: column;
      align-items: stretch;
    }

    .planner-controls,
    .register-actions {
      justify-content: space-between;
    }

    .filter-group {
      width: 100%;
      justify-content: space-between;
    }

    .filter-btn {
      flex: 1;
      text-align: center;
    }
  }

  @media (max-width: 720px) {
    .section-header,
    .panel {
      margin-inline: 1rem;
      padding-inline: 0.72rem;
    }

    .section-header {
      padding-inline: 1rem;
      margin-inline: 0;
    }

    .form-row,
    .domain-form-row {
      grid-template-columns: 1fr;
    }

    table {
      min-width: 640px;
    }
  }
</style>
