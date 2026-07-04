<script>
  import { onDestroy, onMount, tick } from 'svelte'
  import {
    getDomains,
    getOverview,
    getDomainSummary,
    getDomainSources,
    getDomainFailures,
    getDomainTrend,
    getAlertingSettings,
    saveAlertingSettings,
    getAlertingInsights,
    getIngestStatus,
    getIngestStorage,
    triggerIngest,
    stopIngest,
    getIngestLogs,
    getIngestStreamUrl
  } from './lib/api.js'
  import AttentionQueueWorkspace from './lib/workspaces/AttentionQueueWorkspace.svelte'
  import FleetOverviewWorkspace from './lib/workspaces/FleetOverviewWorkspace.svelte'
  import {
    defaultDateRangeState,
    normalizeDateRangeState,
    resolveDateRange,
  } from './lib/dateRange.js'

  const DOMAIN_STORAGE_KEY = 'dmarc-hark:selected-domain'
  const DATE_RANGE_STORAGE_KEY = 'dmarc-hark:global-date-range'
  const MAX_CONSOLE_LINES = 200
  const LIVE_REFRESH_INTERVAL_MS = 15000
  const STREAM_RECONNECT_DELAY_MS = 2000
  const STREAM_REFRESH_THROTTLE_MS = 1200
  const WORKSPACE_PRELOAD_DELAY_MS = 1800
  const INGEST_STORAGE_BACKGROUND_REFRESH_INTERVAL_MS = 60000
  const DATA_STALE_AFTER_MS = 3 * 60 * 1000
  const WORKSPACE_QUERY_KEY = 'workspace'
  const DOMAIN_QUERY_KEY = 'domain'
  const HANDOFF_FOCUS_QUERY_KEY = 'focus'
  const HANDOFF_SOURCE_QUERY_KEY = 'source'
  const HANDOFF_CUE_QUERY_KEY = 'cue'
  const HANDOFF_ORIGIN_QUERY_KEY = 'origin'
  const HANDOFF_FOCUS_VALUES = new Set(['summary', 'policy', 'sources', 'failures', 'trend', 'drilldown'])
  const HANDOFF_ORIGIN_VALUES = new Set(['overview', 'queue', 'domain', 'remediation', 'alerting', 'external'])

  function createDataStatus() {
    return {
      loading: false,
      error: null,
      lastUpdatedAt: null
    }
  }
  const WORKSPACES = [
    {
      id: 'overview',
      label: 'Fleet overview',
      short: 'Cross-domain risk visibility',
      heading: 'Monitor every domain in one place',
      description: 'Start broad to find risky domains fast, then drill into a single domain for root-cause analysis.'
    },
    {
      id: 'queue',
      label: 'Needs attention',
      short: 'Prioritized triage queue',
      heading: 'Triage risky domains faster',
      description: 'Use a dedicated queue to prioritize domains by active risk signals before deep investigation.'
    },
    {
      id: 'domain',
      label: 'Domain investigation',
      short: 'Single-domain diagnostics',
      heading: 'Investigate one domain at a time',
      description: 'Use the dedicated domain filter here to inspect alignment, failures, source patterns, and trends.'
    },
    {
      id: 'remediation',
      label: 'Remediation',
      short: 'Policy rollout and exceptions',
      heading: 'Move findings into safe policy changes',
      description: 'Plan DMARC rollout steps and maintain source and domain overrides in one operational workspace.'
    },
    {
      id: 'ingest',
      label: 'Ingestion operations',
      short: 'Sync controls and run history',
      heading: 'Operate mailbox sync safely',
      description: 'Run, stop, and review ingestion jobs without mixing operational controls into analysis workflows.'
    },
    {
      id: 'alerting',
      label: 'Alerting',
      short: 'Email triggers and AI insights',
      heading: 'Configure anomaly alerts and triage insights',
      description: 'Set email thresholds and review explainable AI-style insights for anomalies, risky sources, policy readiness, and incident risk.'
    }
  ]
  const DEFAULT_WORKSPACE = 'overview'
  const WORKSPACE_IDS = new Set(WORKSPACES.map((workspace) => workspace.id))
  const DATE_RANGE_WORKSPACE_IDS = new Set(['overview', 'queue', 'domain', 'remediation'])

  let domains = $state([])
  let selectedDomain = $state('')
  let domainHandoff = $state(null)
  let dateRangeState = $state(defaultDateRangeState())
  let overview = $state({ totals: {}, domains: [] })
  let overviewLoading = $state(false)
  let overviewError = $state(null)
  let overviewLastUpdatedAt = $state(null)
  let summary = $state(null)
  let sources = $state([])
  let failures = $state([])
  let trend = $state([])
  let domainDataStatus = $state({
    summary: createDataStatus(),
    sources: createDataStatus(),
    failures: createDataStatus(),
    trend: createDataStatus()
  })
  let alertingSettings = $state(null)
  let alertingInsights = $state(null)
  let alertingLoading = $state(false)
  let alertingSaving = $state(false)
  let alertingError = $state(null)
  let alertingInitialized = false
  let activeWorkspace = $state(DEFAULT_WORKSPACE)
  let loading = $state(false)
  let error = $state(null)
  let ingestStatus = $state(null)
  let ingestRunning = $state(false)
  let ingestStorage = $state(null)
  let ingestStorageLoading = $state(false)
  let ingestStorageError = $state(null)
  let lastIngestStorageFetchAt = 0
  let ingestProgressPercent = $state(null)
  let ingestRuns = $state([])
  let lastCompletedIngest = $state(null)
  let stopRequested = $state(false)
  let stopBusy = $state(false)
  let ingestConsoleOpen = $state(false)
  let ingestConsoleLines = $state([])
  let ingestConsoleRunId = $state(null)
  let ingestStatusTimer = null
  let ingestPollTimer = null
  let ingestStream = null
  let ingestStreamReconnectTimer = null
  let ingestStreamConnected = $state(false)
  let ingestConsoleLastEventId = 0
  let ingestConsoleBody = null
  let preferredDomain = ''
  let lastLoadedDomain = ''
  let lastLoadedDomainRangeKey = ''
  let liveRefreshBusy = false
  let lastLiveRefreshAt = 0
  let lastStreamRefreshAt = 0
  let keydownListener = null
  let popstateListener = null
  let urlSyncReady = false
  let DomainInvestigationWorkspace = $state(null)
  let RemediationWorkspace = $state(null)
  let IngestionOperationsWorkspace = $state(null)
  let AlertingWorkspace = $state(null)
  let domainWorkspaceLoadPromise = null
  let remediationWorkspaceLoadPromise = null
  let ingestionWorkspaceLoadPromise = null
  let alertingWorkspaceLoadPromise = null
  let workspacePreloadTimer = null
  let workspacePreloadIdleCallback = null

  const activeWorkspaceMeta = $derived(
    WORKSPACES.find((workspace) => workspace.id === activeWorkspace) ?? WORKSPACES[0]
  )
  const showGlobalDateRangeControls = $derived(DATE_RANGE_WORKSPACE_IDS.has(activeWorkspace))

  const resolvedDateRange = $derived(resolveDateRange(dateRangeState))
  const domainDateRangeKey = $derived(
    resolvedDateRange.valid
      ? `${resolvedDateRange.startTs}:${resolvedDateRange.endTs}`
      : 'invalid'
  )

  function getDomainRequestRange() {
    if (!resolvedDateRange.valid) {
      return {}
    }

    return {
      startTs: Number.isInteger(resolvedDateRange.startTs) ? resolvedDateRange.startTs : undefined,
      endTs: Number.isInteger(resolvedDateRange.endTs) ? resolvedDateRange.endTs : undefined
    }
  }

  function saveDateRangeState() {
    if (typeof window === 'undefined') {
      return
    }

    window.localStorage.setItem(DATE_RANGE_STORAGE_KEY, JSON.stringify(dateRangeState))
  }

  function setDateRangePreset(preset) {
    const normalized = normalizeDateRangeState({
      ...dateRangeState,
      preset,
    })
    dateRangeState = normalized
    saveDateRangeState()
  }

  function setCustomDateRangeValue(field, value) {
    if (field !== 'customStart' && field !== 'customEnd') {
      return
    }

    const normalized = normalizeDateRangeState({
      ...dateRangeState,
      preset: 'custom',
      [field]: value,
    })
    dateRangeState = normalized
    saveDateRangeState()
  }

  function setDomainDataStatus(section, updates) {
    const current = domainDataStatus[section]
    if (!current) {
      return
    }

    domainDataStatus[section] = {
      ...current,
      ...updates
    }
  }

  function resetDomainDataStatus() {
    domainDataStatus.summary = createDataStatus()
    domainDataStatus.sources = createDataStatus()
    domainDataStatus.failures = createDataStatus()
    domainDataStatus.trend = createDataStatus()
  }

  async function ensureDomainWorkspaceLoaded() {
    if (DomainInvestigationWorkspace) {
      return DomainInvestigationWorkspace
    }

    if (!domainWorkspaceLoadPromise) {
      domainWorkspaceLoadPromise = import('./lib/workspaces/DomainInvestigationWorkspace.svelte')
        .then((module) => {
          DomainInvestigationWorkspace = module.default
          return DomainInvestigationWorkspace
        })
        .finally(() => {
          domainWorkspaceLoadPromise = null
        })
    }

    return domainWorkspaceLoadPromise
  }

  async function ensureIngestionWorkspaceLoaded() {
    if (IngestionOperationsWorkspace) {
      return IngestionOperationsWorkspace
    }

    if (!ingestionWorkspaceLoadPromise) {
      ingestionWorkspaceLoadPromise = import('./lib/workspaces/IngestionOperationsWorkspace.svelte')
        .then((module) => {
          IngestionOperationsWorkspace = module.default
          return IngestionOperationsWorkspace
        })
        .finally(() => {
          ingestionWorkspaceLoadPromise = null
        })
    }

    return ingestionWorkspaceLoadPromise
  }

  async function ensureAlertingWorkspaceLoaded() {
    if (AlertingWorkspace) {
      return AlertingWorkspace
    }

    if (!alertingWorkspaceLoadPromise) {
      alertingWorkspaceLoadPromise = import('./lib/workspaces/AlertingWorkspace.svelte')
        .then((module) => {
          AlertingWorkspace = module.default
          return AlertingWorkspace
        })
        .finally(() => {
          alertingWorkspaceLoadPromise = null
        })
    }

    return alertingWorkspaceLoadPromise
  }

  async function ensureRemediationWorkspaceLoaded() {
    if (RemediationWorkspace) {
      return RemediationWorkspace
    }

    if (!remediationWorkspaceLoadPromise) {
      remediationWorkspaceLoadPromise = import('./lib/workspaces/RemediationWorkspace.svelte')
        .then((module) => {
          RemediationWorkspace = module.default
          return RemediationWorkspace
        })
        .finally(() => {
          remediationWorkspaceLoadPromise = null
        })
    }

    return remediationWorkspaceLoadPromise
  }

  function scheduleWorkspacePreload() {
    if (typeof window === 'undefined') {
      return
    }

    const preload = () => {
      workspacePreloadTimer = null
      workspacePreloadIdleCallback = null
      void ensureDomainWorkspaceLoaded()
      void ensureRemediationWorkspaceLoaded()
      void ensureIngestionWorkspaceLoaded()
      void ensureAlertingWorkspaceLoaded()
    }

    if (typeof window.requestIdleCallback === 'function') {
      workspacePreloadIdleCallback = window.requestIdleCallback(preload, { timeout: 3000 })
      return
    }

    workspacePreloadTimer = window.setTimeout(preload, WORKSPACE_PRELOAD_DELAY_MS)
  }

  function cancelWorkspacePreload() {
    if (typeof window === 'undefined') {
      return
    }

    if (workspacePreloadTimer) {
      window.clearTimeout(workspacePreloadTimer)
      workspacePreloadTimer = null
    }

    if (workspacePreloadIdleCallback && typeof window.cancelIdleCallback === 'function') {
      window.cancelIdleCallback(workspacePreloadIdleCallback)
      workspacePreloadIdleCallback = null
    }
  }

  function normalizeWorkspace(workspaceId) {
    return WORKSPACE_IDS.has(workspaceId) ? workspaceId : DEFAULT_WORKSPACE
  }

  function normalizeDomainHandoff(value, domainFallback = '') {
    if (!value || typeof value !== 'object') {
      return null
    }

    const domainCandidate = typeof value.domain === 'string' ? value.domain.trim() : ''
    const fallbackDomain = typeof domainFallback === 'string' ? domainFallback.trim() : ''
    const domain = domainCandidate || fallbackDomain
    if (!domain) {
      return null
    }

    const focusCandidate = String(value.focus ?? '').trim().toLowerCase()
    const focus = HANDOFF_FOCUS_VALUES.has(focusCandidate) ? focusCandidate : 'summary'

    const sourceCandidate = value.sourceIp ?? value.source_ip
    const sourceIp = typeof sourceCandidate === 'string' ? sourceCandidate.trim().slice(0, 120) : ''

    const cue = typeof value.cue === 'string'
      ? value.cue.trim().slice(0, 500)
      : ''

    const originCandidate = String(value.origin ?? '').trim().toLowerCase()
    const origin = HANDOFF_ORIGIN_VALUES.has(originCandidate) ? originCandidate : 'external'

    return {
      domain,
      focus,
      sourceIp: sourceIp || null,
      cue,
      origin,
    }
  }

  function readWorkspaceStateFromUrl() {
    if (typeof window === 'undefined') {
      return { workspace: DEFAULT_WORKSPACE, domain: '', handoff: null }
    }

    const params = new URLSearchParams(window.location.search)
    const domain = (params.get(DOMAIN_QUERY_KEY) ?? '').trim()

    return {
      workspace: normalizeWorkspace(params.get(WORKSPACE_QUERY_KEY) ?? DEFAULT_WORKSPACE),
      domain,
      handoff: normalizeDomainHandoff({
        focus: params.get(HANDOFF_FOCUS_QUERY_KEY),
        sourceIp: params.get(HANDOFF_SOURCE_QUERY_KEY),
        cue: params.get(HANDOFF_CUE_QUERY_KEY),
        origin: params.get(HANDOFF_ORIGIN_QUERY_KEY),
      }, domain),
    }
  }

  function applyWorkspaceStateFromUrl() {
    const { workspace, domain, handoff } = readWorkspaceStateFromUrl()
    activeWorkspace = workspace

    const domainScopedHandoff = workspace === 'domain' ? handoff : null

    if (!domain) {
      domainHandoff = domainScopedHandoff
      return
    }

    preferredDomain = domain
    if (domains.includes(domain)) {
      setSelectedDomain(domain, { handoff: domainScopedHandoff })
      return
    }

    selectedDomain = domain
    domainHandoff = domainScopedHandoff
  }

  function syncUrlState(workspace, domain, handoff) {
    if (typeof window === 'undefined' || !urlSyncReady) {
      return
    }

    const params = new URLSearchParams(window.location.search)
    params.set(WORKSPACE_QUERY_KEY, normalizeWorkspace(workspace))

    if (domain) {
      params.set(DOMAIN_QUERY_KEY, domain)
    } else {
      params.delete(DOMAIN_QUERY_KEY)
    }

    const normalizedHandoff = workspace === 'domain' && domain
      ? normalizeDomainHandoff(handoff, domain)
      : null

    if (normalizedHandoff) {
      params.set(HANDOFF_FOCUS_QUERY_KEY, normalizedHandoff.focus)
      params.set(HANDOFF_ORIGIN_QUERY_KEY, normalizedHandoff.origin)

      if (normalizedHandoff.sourceIp) {
        params.set(HANDOFF_SOURCE_QUERY_KEY, normalizedHandoff.sourceIp)
      } else {
        params.delete(HANDOFF_SOURCE_QUERY_KEY)
      }

      if (normalizedHandoff.cue) {
        params.set(HANDOFF_CUE_QUERY_KEY, normalizedHandoff.cue)
      } else {
        params.delete(HANDOFF_CUE_QUERY_KEY)
      }
    } else {
      params.delete(HANDOFF_FOCUS_QUERY_KEY)
      params.delete(HANDOFF_SOURCE_QUERY_KEY)
      params.delete(HANDOFF_CUE_QUERY_KEY)
      params.delete(HANDOFF_ORIGIN_QUERY_KEY)
    }

    const nextQuery = params.toString()
    const nextUrl = `${window.location.pathname}${nextQuery ? `?${nextQuery}` : ''}${window.location.hash}`
    const currentUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`

    if (nextUrl !== currentUrl) {
      window.history.replaceState({}, '', nextUrl)
    }
  }

  onMount(async () => {
    if (typeof window !== 'undefined') {
      keydownListener = (event) => {
        if (event.key === 'Escape' && ingestConsoleOpen) {
          event.preventDefault()
          toggleIngestConsole(false)
          return
        }

        const isTildeShortcut = event.code === 'Backquote' || event.key === '`' || event.key === '~'
        if (!isTildeShortcut) {
          return
        }

        if (event.metaKey || event.ctrlKey || event.altKey) {
          return
        }

        const tagName = event.target?.tagName?.toLowerCase()
        const editing = event.target?.isContentEditable || tagName === 'input' || tagName === 'textarea' || tagName === 'select'
        if (editing) {
          return
        }

        event.preventDefault()
        toggleIngestConsole()
      }

      window.addEventListener('keydown', keydownListener)

      preferredDomain = window.localStorage.getItem(DOMAIN_STORAGE_KEY) ?? ''

      const storedDateRangeState = window.localStorage.getItem(DATE_RANGE_STORAGE_KEY)
      if (storedDateRangeState) {
        try {
          dateRangeState = normalizeDateRangeState(JSON.parse(storedDateRangeState))
        } catch {
          dateRangeState = defaultDateRangeState()
        }
      }

      const initialUrlState = readWorkspaceStateFromUrl()
      activeWorkspace = initialUrlState.workspace
      domainHandoff = initialUrlState.workspace === 'domain' ? initialUrlState.handoff : null
      if (initialUrlState.domain) {
        preferredDomain = initialUrlState.domain
      }

      if (activeWorkspace === 'domain') {
        void ensureDomainWorkspaceLoaded()
      } else if (activeWorkspace === 'remediation') {
        void ensureRemediationWorkspaceLoaded()
      } else if (activeWorkspace === 'ingest') {
        void ensureIngestionWorkspaceLoaded()
      } else if (activeWorkspace === 'alerting') {
        void ensureAlertingWorkspaceLoaded()
      }

      popstateListener = () => {
        applyWorkspaceStateFromUrl()
      }
      window.addEventListener('popstate', popstateListener)
    }

    await Promise.all([loadDomains(), loadOverview(), loadIngestState({ refreshData: false })])
    if (activeWorkspace === 'domain' && selectedDomain) {
      lastLoadedDomain = selectedDomain
      lastLoadedDomainRangeKey = domainDateRangeKey
      await loadDomainData(selectedDomain)
    } else if (activeWorkspace === 'alerting') {
      await loadAlertingData()
    }

    connectIngestStream()
    refreshIngestPolling()
    urlSyncReady = true
    syncUrlState(activeWorkspace, selectedDomain, domainHandoff)
    scheduleWorkspacePreload()
  })

  onDestroy(() => {
    if (ingestStatusTimer) {
      clearTimeout(ingestStatusTimer)
    }

    if (ingestPollTimer) {
      clearInterval(ingestPollTimer)
    }

    disconnectIngestStream()
    if (ingestStreamReconnectTimer) {
      clearTimeout(ingestStreamReconnectTimer)
      ingestStreamReconnectTimer = null
    }

    if (keydownListener && typeof window !== 'undefined') {
      window.removeEventListener('keydown', keydownListener)
    }

    if (popstateListener && typeof window !== 'undefined') {
      window.removeEventListener('popstate', popstateListener)
    }

    cancelWorkspacePreload()
  })

  async function scrollConsoleToBottom() {
    if (!ingestConsoleOpen || !ingestConsoleBody) {
      return
    }

    await tick()
    ingestConsoleBody.scrollTop = ingestConsoleBody.scrollHeight
  }

  function updateConsoleRunId(nextRunId) {
    const normalizedRunId = Number.isInteger(nextRunId) ? nextRunId : null
    if (normalizedRunId === ingestConsoleRunId) {
      return
    }

    ingestConsoleRunId = normalizedRunId
    ingestConsoleLines = []
    ingestConsoleLastEventId = 0
    ingestProgressPercent = null
  }

  function toSafeNumber(value) {
    if (typeof value === 'number' && Number.isFinite(value)) {
      return value
    }

    if (typeof value === 'string' && value.trim() !== '') {
      const parsed = Number(value)
      return Number.isFinite(parsed) ? parsed : 0
    }

    return 0
  }

  function toProgressPercent(completed, total) {
    const totalSafe = toSafeNumber(total)
    if (totalSafe <= 0) {
      return null
    }

    const completedSafe = Math.max(0, Math.min(toSafeNumber(completed), totalSafe))
    return Math.round((completedSafe / totalSafe) * 100)
  }

  function progressFromRun(run) {
    if (!run || run.status !== 'running') {
      return null
    }

    const fetched = toSafeNumber(run.fetched)
    if (fetched <= 0) {
      return null
    }

    const imported = toSafeNumber(run.imported)
    const skipped = toSafeNumber(run.skipped)
    const errors = toSafeNumber(run.errors)
    return toProgressPercent(imported + skipped + errors, fetched)
  }

  function parseProgressFromLogMessage(message) {
    if (typeof message !== 'string' || message.length === 0) {
      return null
    }

    let match = message.match(/Finished message\s+(\d+)\/(\d+)/i)
    if (match) {
      return toProgressPercent(Number(match[1]), Number(match[2]))
    }

    match = message.match(/Fetching message\s+(\d+)\/(\d+)/i)
    if (match) {
      const current = Number(match[1])
      const total = Number(match[2])
      return toProgressPercent(Math.max(current - 1, 0), total)
    }

    match = message.match(/Found\s+(\d+)\s+unseen message\(s\)/i)
    if (match) {
      return toProgressPercent(0, Number(match[1]))
    }

    return null
  }

  function progressFromLogs(lines) {
    if (!Array.isArray(lines) || lines.length === 0) {
      return null
    }

    for (let i = lines.length - 1; i >= 0; i -= 1) {
      const message = lines[i]?.message
      const progress = parseProgressFromLogMessage(message)
      if (progress !== null) {
        return progress
      }
    }

    return null
  }

  function refreshIngestProgress() {
    if (!ingestRunning) {
      ingestProgressPercent = null
      return
    }

    const progressFromCurrentLogs = progressFromLogs(ingestConsoleLines)
    if (progressFromCurrentLogs !== null) {
      ingestProgressPercent = progressFromCurrentLogs
      return
    }

    const runningRun = ingestRuns.find((run) => run?.status === 'running')
    ingestProgressPercent = progressFromRun(runningRun)
  }

  function formatSyncButtonLabel() {
    if (!ingestRunning) {
      return 'Start sync'
    }

    if (ingestProgressPercent === null) {
      return 'Sync running'
    }

    return `Sync running ${ingestProgressPercent}%`
  }

  function disconnectIngestStream() {
    if (ingestStream) {
      ingestStream.close()
      ingestStream = null
    }
    ingestStreamConnected = false
  }

  function scheduleIngestStreamReconnect() {
    if (ingestStreamReconnectTimer) {
      return
    }

    ingestStreamReconnectTimer = setTimeout(() => {
      ingestStreamReconnectTimer = null
      connectIngestStream()
    }, STREAM_RECONNECT_DELAY_MS)
  }

  function shouldRefreshFromIngestEvent(entry) {
    const stage = (entry?.stage ?? '').toLowerCase()
    return stage === 'import' || stage === 'summary'
  }

  function queueStreamDataRefresh() {
    if (!selectedDomain) {
      return
    }

    const now = Date.now()
    if (now - lastStreamRefreshAt < STREAM_REFRESH_THROTTLE_MS) {
      return
    }

    lastStreamRefreshAt = now
    refreshVisibleData({ force: true })
  }

  async function appendIngestEventFromStream(entry) {
    if (!entry || typeof entry !== 'object') {
      return
    }

    const eventRunId = Number.isInteger(entry.run_id) ? entry.run_id : null
    if (eventRunId !== null && eventRunId !== ingestConsoleRunId) {
      updateConsoleRunId(eventRunId)
    }

    const eventId = Number.isInteger(entry.id) ? entry.id : null

    if (!ingestConsoleOpen) {
      if (eventId !== null) {
        if (eventId <= ingestConsoleLastEventId) {
          return
        }
        ingestConsoleLastEventId = eventId
      }

      const progressFromEntry = parseProgressFromLogMessage(entry.message)
      if (progressFromEntry !== null) {
        ingestProgressPercent = progressFromEntry
      }
      return
    }

    if (eventId !== null && ingestConsoleLines.some((line) => line.id === eventId)) {
      return
    }

    ingestConsoleLines = [...ingestConsoleLines, entry].slice(-MAX_CONSOLE_LINES)

    if (eventId !== null) {
      ingestConsoleLastEventId = Math.max(ingestConsoleLastEventId, eventId)
    }

    refreshIngestProgress()
    await scrollConsoleToBottom()
  }

  function connectIngestStream() {
    if (typeof window === 'undefined' || typeof EventSource === 'undefined') {
      return
    }

    if (ingestStream) {
      return
    }

    const streamUrl = getIngestStreamUrl({
      sinceId: ingestConsoleLastEventId > 0 ? ingestConsoleLastEventId : undefined
    })
    const stream = new EventSource(streamUrl)
    ingestStream = stream

    stream.onopen = () => {
      ingestStreamConnected = true
      refreshIngestPolling()
    }

    stream.addEventListener('run', (event) => {
      try {
        const payload = JSON.parse(event.data)
        updateConsoleRunId(payload?.run_id ?? null)
      } catch {
        // Ignore malformed stream payloads.
      }
    })

    stream.addEventListener('ingest_event', (event) => {
      try {
        const payload = JSON.parse(event.data)
        appendIngestEventFromStream(payload)
        if (shouldRefreshFromIngestEvent(payload)) {
          queueStreamDataRefresh()
        }
      } catch {
        // Ignore malformed stream payloads.
      }
    })

    stream.onerror = () => {
      disconnectIngestStream()
      refreshIngestPolling()
      scheduleIngestStreamReconnect()
    }
  }

  async function loadIngestLogs({ fullReload = false } = {}) {
    try {
      const hasRunId = Number.isInteger(ingestConsoleRunId)
      const payload = await getIngestLogs({
        runId: hasRunId ? ingestConsoleRunId : undefined,
        sinceId: hasRunId && !fullReload && ingestConsoleLastEventId > 0 ? ingestConsoleLastEventId : undefined,
        limit: fullReload ? 320 : 120
      })

      const payloadRunId = Number.isInteger(payload.run_id) ? payload.run_id : null
      const runChanged = payloadRunId !== ingestConsoleRunId

      if (runChanged) {
        ingestConsoleRunId = payloadRunId
        ingestConsoleLines = []
        ingestConsoleLastEventId = 0
      }

      const events = payload.events ?? []
      const shouldReplaceLines = fullReload || runChanged

      if (shouldReplaceLines) {
        ingestConsoleLines = events.slice(-MAX_CONSOLE_LINES)
      } else if (events.length > 0) {
        const existingIds = new Set(ingestConsoleLines.map((entry) => entry.id))
        const freshEvents = events.filter((entry) => !existingIds.has(entry.id))
        if (freshEvents.length > 0) {
          ingestConsoleLines = [...ingestConsoleLines, ...freshEvents].slice(-MAX_CONSOLE_LINES)
        }
      }

      if (typeof payload.last_event_id === 'number') {
        ingestConsoleLastEventId = payload.last_event_id
      } else if (events.length > 0) {
        ingestConsoleLastEventId = events[events.length - 1].id
      } else if (shouldReplaceLines) {
        ingestConsoleLastEventId = 0
      }

      refreshIngestProgress()

      await scrollConsoleToBottom()
    } catch {
      // Keep main dashboard errors focused on ingest/report failures.
    }
  }

  async function toggleIngestConsole(forceOpen = null) {
    const nextOpen = typeof forceOpen === 'boolean' ? forceOpen : !ingestConsoleOpen
    ingestConsoleOpen = nextOpen
    refreshIngestPolling()

    if (nextOpen) {
      await loadIngestLogs({ fullReload: ingestConsoleLines.length === 0 })
      await scrollConsoleToBottom()
    }
  }

  function clearIngestConsole() {
    if (ingestConsoleLines.length > 0) {
      ingestConsoleLastEventId = ingestConsoleLines[ingestConsoleLines.length - 1].id
    }
    ingestConsoleLines = []
  }

  function formatConsoleTimestamp(timestamp) {
    if (!timestamp) {
      return '--:--:--'
    }

    const normalized = timestamp.includes('T') ? timestamp : timestamp.replace(' ', 'T')
    const date = new Date(`${normalized}Z`)
    if (Number.isNaN(date.getTime())) {
      return timestamp
    }

    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
  }

  function formatConsoleLevel(level) {
    return (level ?? 'info').toUpperCase()
  }

  async function loadDomains({ background = false } = {}) {
    try {
      const data = await getDomains()
      const nextDomains = (Array.isArray(data) ? data : data.domains ?? []).map((d) =>
        typeof d === 'string' ? d : d.domain
      )

      domains = nextDomains

      if (domains.length === 0) {
        clearSelectedDomain()
        summary = null
        sources = []
        failures = []
        trend = []
        return
      }

      const nextSelectedDomain = domains.includes(selectedDomain)
        ? selectedDomain
        : domains.includes(preferredDomain)
          ? preferredDomain
          : domains[0]

      setSelectedDomain(nextSelectedDomain)
    } catch (e) {
      if (background) {
        return
      }
      error = `Failed to load domains: ${e.message}`
    }
  }

  async function loadOverview({ background = false } = {}) {
    if (!background) {
      overviewLoading = true
      overviewError = null
    }

    try {
      const data = await getOverview()
      overview = {
        totals: data?.totals ?? {},
        domains: Array.isArray(data?.domains) ? data.domains : []
      }
      overviewError = null
      overviewLastUpdatedAt = Date.now()
    } catch (e) {
      if (background) {
        return
      }
      overviewError = `Failed to load overview: ${e.message}`
    } finally {
      if (!background) {
        overviewLoading = false
      }
    }
  }

  async function handleRetryOverview() {
    await Promise.all([loadDomains(), loadOverview()])
  }

  async function loadAlertingData({ background = false } = {}) {
    if (!background) {
      alertingLoading = true
      alertingError = null
    }

    try {
      const [settingsPayload, insightsPayload] = await Promise.all([
        getAlertingSettings(),
        getAlertingInsights()
      ])

      alertingSettings = settingsPayload ?? null
      alertingInsights = insightsPayload ?? { summary: {}, domains: [] }
      alertingInitialized = true
    } catch (e) {
      if (background) {
        return
      }
      alertingError = `Failed to load alerting data: ${e.message}`
    } finally {
      if (!background) {
        alertingLoading = false
      }
    }
  }

  async function loadIngestStorage({ background = false, force = false } = {}) {
    const now = Date.now()

    if (background && !force && now - lastIngestStorageFetchAt < INGEST_STORAGE_BACKGROUND_REFRESH_INTERVAL_MS) {
      return
    }

    if (ingestStorageLoading && !force) {
      return
    }

    if (!background) {
      ingestStorageLoading = true
      ingestStorageError = null
    }

    try {
      const payload = await getIngestStorage({ refresh: force })
      ingestStorage = payload ?? null
      ingestStorageError = null
      lastIngestStorageFetchAt = Date.now()
    } catch (e) {
      if (!background) {
        ingestStorageError = `Failed to load storage metrics: ${e.message}`
      }
    } finally {
      if (!background) {
        ingestStorageLoading = false
      }
    }
  }

  async function handleSaveAlertingSettings(nextSettings) {
    alertingSaving = true
    alertingError = null

    try {
      const payload = await saveAlertingSettings(nextSettings)
      const saved = payload?.settings ?? nextSettings
      alertingSettings = saved
      setIngestStatus('Alerting settings saved successfully.')
    } catch (e) {
      alertingError = `Failed to save alert settings: ${e.message}`
    } finally {
      alertingSaving = false
    }
  }

  function setSelectedDomain(domain, { persist = true, handoff = undefined } = {}) {
    const nextDomain = typeof domain === 'string' ? domain.trim() : ''
    selectedDomain = nextDomain
    preferredDomain = nextDomain

    if (handoff !== undefined) {
      domainHandoff = nextDomain ? normalizeDomainHandoff(handoff, nextDomain) : null
    } else if (domainHandoff && domainHandoff.domain !== nextDomain) {
      domainHandoff = null
    }

    if (persist && typeof window !== 'undefined') {
      if (nextDomain) {
        window.localStorage.setItem(DOMAIN_STORAGE_KEY, nextDomain)
      } else {
        window.localStorage.removeItem(DOMAIN_STORAGE_KEY)
      }
    }
  }

  function clearSelectedDomain() {
    selectedDomain = ''
    preferredDomain = ''
    domainHandoff = null
    lastLoadedDomain = ''
    lastLoadedDomainRangeKey = ''
    resetDomainDataStatus()

    if (typeof window !== 'undefined') {
      window.localStorage.removeItem(DOMAIN_STORAGE_KEY)
    }
  }

  async function loadDomainSummaryData(domain, { background = false } = {}) {
    if (!background) {
      setDomainDataStatus('summary', { loading: true, error: null })
    }

    try {
      const payload = await getDomainSummary(domain, getDomainRequestRange())
      summary = payload ?? null
      setDomainDataStatus('summary', { error: null, lastUpdatedAt: Date.now() })
      return true
    } catch (e) {
      if (!background) {
        setDomainDataStatus('summary', { error: e.message })
      }
      return false
    } finally {
      if (!background) {
        setDomainDataStatus('summary', { loading: false })
      }
    }
  }

  async function loadDomainSourcesData(domain, { background = false, skip = false } = {}) {
    if (skip) {
      return true
    }

    if (!background) {
      setDomainDataStatus('sources', { loading: true, error: null })
    }

    try {
      const payload = await getDomainSources(domain, getDomainRequestRange())
      sources = payload?.sources ?? payload ?? []
      setDomainDataStatus('sources', { error: null, lastUpdatedAt: Date.now() })
      return true
    } catch (e) {
      if (!background) {
        setDomainDataStatus('sources', { error: e.message })
      }
      return false
    } finally {
      if (!background) {
        setDomainDataStatus('sources', { loading: false })
      }
    }
  }

  async function loadDomainFailuresData(domain, { background = false } = {}) {
    if (!background) {
      setDomainDataStatus('failures', { loading: true, error: null })
    }

    try {
      const payload = await getDomainFailures(domain, getDomainRequestRange())
      failures = payload?.failures ?? payload ?? []
      setDomainDataStatus('failures', { error: null, lastUpdatedAt: Date.now() })
      return true
    } catch (e) {
      if (!background) {
        setDomainDataStatus('failures', { error: e.message })
      }
      return false
    } finally {
      if (!background) {
        setDomainDataStatus('failures', { loading: false })
      }
    }
  }

  async function loadDomainTrendData(domain, { background = false } = {}) {
    if (!background) {
      setDomainDataStatus('trend', { loading: true, error: null })
    }

    try {
      const payload = await getDomainTrend(domain, getDomainRequestRange())
      trend = payload?.trend ?? payload ?? []
      setDomainDataStatus('trend', { error: null, lastUpdatedAt: Date.now() })
      return true
    } catch (e) {
      if (!background) {
        setDomainDataStatus('trend', { error: e.message })
      }
      return false
    } finally {
      if (!background) {
        setDomainDataStatus('trend', { loading: false })
      }
    }
  }

  async function retryDomainDataSection(section) {
    if (!selectedDomain) {
      return
    }

    error = null

    if (section === 'summary') {
      await loadDomainSummaryData(selectedDomain)
      return
    }

    if (section === 'sources') {
      await loadDomainSourcesData(selectedDomain)
      return
    }

    if (section === 'failures') {
      await loadDomainFailuresData(selectedDomain)
      return
    }

    if (section === 'trend') {
      await loadDomainTrendData(selectedDomain)
    }
  }

  async function loadDomainData(domain, { background = false } = {}) {
    if (!background) {
      loading = true
      error = null
    }

    const [summaryOk, sourcesOk, failuresOk, trendOk] = await Promise.all([
      loadDomainSummaryData(domain, { background }),
      loadDomainSourcesData(domain, { background, skip: background }),
      loadDomainFailuresData(domain, { background }),
      loadDomainTrendData(domain, { background })
    ])

    if (!background) {
      const failedSections = []

      if (!summaryOk) failedSections.push('summary')
      if (!sourcesOk) failedSections.push('sources')
      if (!failuresOk) failedSections.push('failures')
      if (!trendOk) failedSections.push('trend')

      if (failedSections.length === 4) {
        error = 'Failed to load domain data. Retry from the section status controls.'
      }

      loading = false
    }
  }

  async function refreshVisibleData({ force = false } = {}) {
    if (liveRefreshBusy) {
      return
    }

    const now = Date.now()
    if (!force && now - lastLiveRefreshAt < LIVE_REFRESH_INTERVAL_MS) {
      return
    }

    liveRefreshBusy = true
    try {
      await Promise.all([
        loadDomains({ background: true }),
        loadOverview({ background: true })
      ])

      if (activeWorkspace === 'domain' && selectedDomain && domains.includes(selectedDomain)) {
        await loadDomainData(selectedDomain, { background: true })
      } else if (activeWorkspace === 'alerting' && alertingInitialized) {
        await loadAlertingData({ background: true })
      }

      lastLiveRefreshAt = Date.now()
    } finally {
      liveRefreshBusy = false
    }
  }

  $effect(() => {
    const rangeKey = domainDateRangeKey

    if (activeWorkspace !== 'domain') {
      lastLoadedDomain = ''
      lastLoadedDomainRangeKey = ''
      return
    }

    if (!selectedDomain) {
      return
    }

    if (selectedDomain === lastLoadedDomain && rangeKey === lastLoadedDomainRangeKey) {
      return
    }

    if (!domains.includes(selectedDomain)) {
      return
    }

    lastLoadedDomain = selectedDomain
    lastLoadedDomainRangeKey = rangeKey
    setSelectedDomain(selectedDomain)
    loadDomainData(selectedDomain)
  })

  $effect(() => {
    const workspace = activeWorkspace
    const domain = selectedDomain
    const handoff = domainHandoff
    syncUrlState(workspace, domain, handoff)
  })

  $effect(() => {
    if (activeWorkspace === 'domain') {
      void ensureDomainWorkspaceLoaded()
      return
    }

    if (activeWorkspace === 'remediation') {
      void ensureRemediationWorkspaceLoaded()
      return
    }

    if (activeWorkspace === 'ingest') {
      void ensureIngestionWorkspaceLoaded()
      if (!ingestStorage && !ingestStorageLoading) {
        void loadIngestStorage()
      }
      return
    }

    if (activeWorkspace === 'alerting') {
      void ensureAlertingWorkspaceLoaded()
      if (!alertingInitialized && !alertingLoading) {
        void loadAlertingData()
      }
    }
  })

  async function loadIngestState({ refreshData = true } = {}) {
    try {
      const data = await getIngestStatus()
      const backendRunning = Boolean(data.running)
      const wasRunning = ingestRunning

      ingestRuns = data.runs ?? []
      lastCompletedIngest = data.last_completed_run ?? null
      ingestRunning = backendRunning
      refreshIngestProgress()

      updateConsoleRunId(data.last_run?.id ?? null)
      if (ingestConsoleOpen) {
        await loadIngestLogs({ fullReload: ingestConsoleLastEventId === 0 })
      } else {
        refreshIngestProgress()
      }

      if (!wasRunning && backendRunning) {
        stopRequested = false
        setIngestStatus('Mailbox sync is running. New results will appear automatically.', null)
      }

      if (refreshData && backendRunning) {
        await refreshVisibleData()
      }

      if (wasRunning && !backendRunning) {
        stopRequested = false
        const latestRun = data.last_completed_run ?? data.last_run
        if (latestRun) {
          setIngestStatus(formatIngestStatus(latestRun))
        }
        await Promise.all([loadDomains(), loadOverview()])
        if (activeWorkspace === 'domain' && selectedDomain) {
          await loadDomainData(selectedDomain)
        } else if (activeWorkspace === 'ingest') {
          await loadIngestStorage({ background: true, force: true })
        }
      }

      refreshIngestPolling()
    } catch (e) {
      error = `Failed to load ingest status: ${e.message}`
    }
  }

  function setIngestStatus(message, timeout = 6000) {
    ingestStatus = message
    if (ingestStatusTimer) {
      clearTimeout(ingestStatusTimer)
    }
    if (timeout !== null) {
      ingestStatusTimer = setTimeout(() => {
        ingestStatus = null
        ingestStatusTimer = null
      }, timeout)
    }
  }

  function refreshIngestPolling() {
    if (ingestPollTimer) {
      clearInterval(ingestPollTimer)
    }

    const pollEveryMs = ingestStreamConnected
      ? ingestRunning
        ? 10000
        : ingestConsoleOpen
          ? 8000
          : 20000
      : ingestRunning
        ? 2000
        : ingestConsoleOpen
          ? 4000
          : 15000

    ingestPollTimer = setInterval(() => {
      loadIngestState()
    }, pollEveryMs)
  }

  function formatIngestStatus(stats) {
    if (!stats || typeof stats !== 'object') {
      return 'Ingest complete.'
    }

    if (stats.status === 'cancelled') {
      return 'Mailbox sync stopped. Imported reports remain in the database.'
    }

    if (stats.status === 'failed' && stats.error_message) {
      return `Mailbox sync failed: ${stats.error_message}`
    }

    const parts = []

    if (typeof stats.fetched === 'number') parts.push(`${stats.fetched} fetched`)
    if (typeof stats.imported === 'number') parts.push(`${stats.imported} imported`)
    if (typeof stats.skipped === 'number') parts.push(`${stats.skipped} skipped`)
    if (typeof stats.errors === 'number') parts.push(`${stats.errors} errors`)

    return parts.length > 0
      ? `${stats.status === 'completed_with_errors' ? 'Mailbox sync finished with issues' : 'Mailbox sync finished'}: ${parts.join(', ')}.`
      : 'Mailbox sync finished.'
  }

  async function handleIngest() {
    if (ingestRunning) return

    ingestRunning = true
    ingestProgressPercent = null
    stopRequested = false
    refreshIngestPolling()
    setIngestStatus('Checking the mailbox and importing reports…', null)

    try {
      const res = await triggerIngest()
      if (res.run?.id) {
        updateConsoleRunId(res.run.id)
        await loadIngestLogs({ fullReload: true })
      }

      ingestRuns = res.run ? [res.run, ...ingestRuns.filter((run) => run.id !== res.run.id)] : ingestRuns
      setIngestStatus(res.message ?? 'Mailbox sync started. New results will appear automatically.', null)
    } catch (e) {
      ingestRunning = false
      setIngestStatus(`Ingest failed: ${e.message}`)
    } finally {
      await loadIngestState({ refreshData: true })
    }
  }

  async function handleStopIngest() {
    if (!ingestRunning || stopBusy) return

    stopBusy = true
    try {
      const res = await stopIngest()
      stopRequested = true
      setIngestStatus(res.message ?? 'Mailbox sync stop requested. Waiting for the current message to finish.', null)
    } catch (e) {
      setIngestStatus(`Unable to stop mailbox sync: ${e.message}`)
    } finally {
      stopBusy = false
      await loadIngestState({ refreshData: true })
    }
  }

  function openWorkspace(workspaceId) {
    const nextWorkspace = normalizeWorkspace(workspaceId)
    activeWorkspace = nextWorkspace

    if (nextWorkspace !== 'domain') {
      domainHandoff = null
    }
  }

  function openDomainWorkspace(domain, handoff = null) {
    if (domain) {
      setSelectedDomain(domain, { handoff })
    } else {
      domainHandoff = normalizeDomainHandoff(handoff, selectedDomain)
    }

    activeWorkspace = 'domain'
  }
</script>

<div class="app-shell">
  <aside class="sidebar" aria-label="DMARC workspaces">
    <div class="brand">
      <span class="logo">🛡️</span>
      <div class="brand-copy">
        <span class="name">DMARC-hark</span>
        <span class="tagline">Operations workspace</span>
      </div>
    </div>

    <nav class="sidebar-nav" aria-label="Workspace sections">
      {#each WORKSPACES as workspace}
        <button
          class="workspace-link"
          class:active-link={activeWorkspace === workspace.id}
          onclick={() => openWorkspace(workspace.id)}
        >
          <span class="workspace-code" aria-hidden="true">
            {#if workspace.id === 'overview'}
              <svg viewBox="0 0 24 24" role="presentation">
                <circle cx="12" cy="12" r="8"></circle>
                <path d="M4 12h16"></path>
                <path d="M12 4c2.5 2.2 4 5 4 8s-1.5 5.8-4 8c-2.5-2.2-4-5-4-8s1.5-5.8 4-8Z"></path>
              </svg>
            {:else if workspace.id === 'domain'}
              <svg viewBox="0 0 24 24" role="presentation">
                <circle cx="11" cy="11" r="5.5"></circle>
                <path d="m16 16 4 4"></path>
                <circle cx="11" cy="11" r="1.2" fill="currentColor" stroke="none"></circle>
              </svg>
            {:else if workspace.id === 'queue'}
              <svg viewBox="0 0 24 24" role="presentation">
                <path d="M5 7h14"></path>
                <path d="M5 12h9"></path>
                <path d="M5 17h7"></path>
                <circle cx="17.5" cy="12" r="2.5"></circle>
              </svg>
            {:else if workspace.id === 'alerting'}
              <svg viewBox="0 0 24 24" role="presentation">
                <path d="M6 9a6 6 0 0 1 12 0v5l2 2H4l2-2Z"></path>
                <path d="M9.5 19a2.5 2.5 0 0 0 5 0"></path>
              </svg>
            {:else if workspace.id === 'remediation'}
              <svg viewBox="0 0 24 24" role="presentation">
                <rect x="4" y="4" width="16" height="16" rx="2.5"></rect>
                <path d="M8 9h8"></path>
                <path d="M8 13h5"></path>
                <path d="m15.2 16 1.6 1.7 3-3.2"></path>
              </svg>
            {:else}
              <svg viewBox="0 0 24 24" role="presentation">
                <path d="M4 7h10"></path>
                <path d="m11 4 3 3-3 3"></path>
                <path d="M20 17H10"></path>
                <path d="m13 14-3 3 3 3"></path>
              </svg>
            {/if}
          </span>
          <span class="workspace-copy">
            <strong>{workspace.label}</strong>
            <small>{workspace.short}</small>
          </span>
        </button>
      {/each}
    </nav>

    <div class="sidebar-footer" aria-label="Keyboard shortcuts">
      <p class="sidebar-footer-title">Console shortcut</p>
      <p class="sidebar-footer-copy">
        Press <kbd>~</kbd> to open Mailbox Sync Console.
      </p>
    </div>
  </aside>

  <div class="main-column">
    <header class="workspace-header">
      <div>
        <p class="workspace-eyebrow">{activeWorkspaceMeta.label}</p>
        <h1>{activeWorkspaceMeta.heading}</h1>
        <p class="workspace-header-copy">{activeWorkspaceMeta.description}</p>

        {#if showGlobalDateRangeControls}
          <div class="date-range-controls" aria-label="Global date range">
            <div class="preset-buttons" role="group" aria-label="Date range presets">
              <button
                class="range-btn"
                class:active-range={dateRangeState.preset === '7d'}
                onclick={() => setDateRangePreset('7d')}
              >
                7d
              </button>
              <button
                class="range-btn"
                class:active-range={dateRangeState.preset === '30d'}
                onclick={() => setDateRangePreset('30d')}
              >
                30d
              </button>
              <button
                class="range-btn"
                class:active-range={dateRangeState.preset === 'custom'}
                onclick={() => setDateRangePreset('custom')}
              >
                Custom
              </button>
            </div>

            {#if dateRangeState.preset === 'custom'}
              <div class="custom-range-fields">
                <label>
                  <span>Start</span>
                  <input
                    type="date"
                    value={dateRangeState.customStart}
                    onchange={(event) => setCustomDateRangeValue('customStart', event.currentTarget.value)}
                  />
                </label>
                <label>
                  <span>End</span>
                  <input
                    type="date"
                    value={dateRangeState.customEnd}
                    onchange={(event) => setCustomDateRangeValue('customEnd', event.currentTarget.value)}
                  />
                </label>
              </div>
            {/if}

            <p class="range-meta">
              {#if resolvedDateRange.valid}
                Showing {resolvedDateRange.label}
              {:else}
                Invalid custom range
              {/if}
            </p>
          </div>
        {/if}
      </div>
      <div class="workspace-header-status">
        <span class:live-pill={ingestRunning} class="status-pill idle-pill">
          {#if ingestRunning}
            <span class="pulse" aria-hidden="true"></span>
          {/if}
          {ingestRunning ? 'Ingest running' : 'Ingest idle'}
        </span>
      </div>
    </header>

    {#if ingestStatus}
      <div class="toast">{ingestStatus}</div>
    {/if}

    {#if error}
      <div class="error-banner">{error}</div>
    {/if}

    <section class="sync-console" class:open={ingestConsoleOpen} aria-label="Mailbox sync console">
      <div class="console-toolbar">
        <div class="console-heading">
          <p class="console-title">Mailbox Sync Console</p>
          <p class="console-meta">
            {#if ingestConsoleRunId}
              Run #{ingestConsoleRunId} · {ingestRunning ? 'live' : 'idle'} · ~ toggles · Esc closes
            {:else}
              No sync run selected yet · ~ toggles · Esc closes
            {/if}
          </p>
        </div>
        <div class="console-actions">
          <button class="console-action" onclick={clearIngestConsole}>Clear</button>
          <button class="console-action" onclick={() => toggleIngestConsole(false)}>Close</button>
        </div>
      </div>

      <div class="console-output" bind:this={ingestConsoleBody}>
        {#if ingestConsoleLines.length === 0}
          <p class="console-empty">
            {#if ingestRunning}
              Mailbox sync is running. Waiting for the first event...
            {:else if ingestConsoleRunId}
              No events recorded for this sync run.
            {:else}
              Start a mailbox sync to stream events here.
            {/if}
          </p>
        {:else}
          {#each ingestConsoleLines as entry}
            <div class={`console-line level-${entry.level ?? 'info'}`}>
              <span class="console-time">{formatConsoleTimestamp(entry.created_at)}</span>
              <span class="console-stage">{entry.stage ?? 'worker'}</span>
              <span class="console-level">{formatConsoleLevel(entry.level)}</span>
              <span class="console-message">{entry.message}</span>
            </div>
          {/each}
        {/if}
      </div>
    </section>

    <main class="workspace-content">
      {#if activeWorkspace === 'overview'}
        <FleetOverviewWorkspace
          {overview}
          loading={overviewLoading}
          error={overviewError}
          lastUpdatedAt={overviewLastUpdatedAt}
          staleAfterMs={DATA_STALE_AFTER_MS}
          {selectedDomain}
          dateRange={resolvedDateRange}
          onRetryOverview={handleRetryOverview}
          onSelectDomain={(domain, handoff) => openDomainWorkspace(domain, handoff)}
        />
      {/if}

      {#if activeWorkspace === 'queue'}
        <AttentionQueueWorkspace
          {overview}
          loading={overviewLoading}
          error={overviewError}
          lastUpdatedAt={overviewLastUpdatedAt}
          staleAfterMs={DATA_STALE_AFTER_MS}
          {selectedDomain}
          dateRange={resolvedDateRange}
          onRetryOverview={handleRetryOverview}
          onSelectDomain={(domain, handoff) => openDomainWorkspace(domain, handoff)}
        />
      {/if}

      {#if activeWorkspace === 'domain'}
        {#if DomainInvestigationWorkspace}
          <DomainInvestigationWorkspace
            {domains}
            {selectedDomain}
            {loading}
            {summary}
            {sources}
            {failures}
            {trend}
            {domainDataStatus}
            handoff={domainHandoff}
            staleAfterMs={DATA_STALE_AFTER_MS}
            dateRange={resolvedDateRange}
            onRetrySummary={() => retryDomainDataSection('summary')}
            onRetrySources={() => retryDomainDataSection('sources')}
            onRetryFailures={() => retryDomainDataSection('failures')}
            onRetryTrend={() => retryDomainDataSection('trend')}
            onSelectDomain={(domain) => setSelectedDomain(domain, { handoff: null })}
          />
        {:else}
          <div class="workspace-loading">Loading domain workspace...</div>
        {/if}
      {/if}

      {#if activeWorkspace === 'remediation'}
        {#if RemediationWorkspace}
          <RemediationWorkspace
            {domains}
            {selectedDomain}
            dateRange={resolvedDateRange}
            onSelectDomain={(domain) => setSelectedDomain(domain, { handoff: null })}
            onOpenDomain={(domain, handoff) => openDomainWorkspace(domain, handoff)}
          />
        {:else}
          <div class="workspace-loading">Loading remediation workspace...</div>
        {/if}
      {/if}

      {#if activeWorkspace === 'ingest'}
        {#if IngestionOperationsWorkspace}
          <IngestionOperationsWorkspace
            ingestRuns={ingestRuns}
            lastCompletedIngest={lastCompletedIngest}
            {ingestRunning}
            ingestStorage={ingestStorage}
            ingestStorageLoading={ingestStorageLoading}
            ingestStorageError={ingestStorageError}
            {stopRequested}
            {stopBusy}
            syncButtonLabel={formatSyncButtonLabel()}
            onStartIngest={handleIngest}
            onStopIngest={handleStopIngest}
            onRefreshStorage={() => loadIngestStorage({ force: true })}
          />
        {:else}
          <div class="workspace-loading">Loading ingest workspace...</div>
        {/if}
      {/if}

      {#if activeWorkspace === 'alerting'}
        {#if AlertingWorkspace}
          <AlertingWorkspace
            {domains}
            settings={alertingSettings}
            insights={alertingInsights}
            loading={alertingLoading}
            saving={alertingSaving}
            error={alertingError}
            onSaveSettings={handleSaveAlertingSettings}
            onRefreshInsights={() => loadAlertingData()}
          />
        {:else}
          <div class="workspace-loading">Loading alerting workspace...</div>
        {/if}
      {/if}
    </main>
  </div>
</div>

<style>
  :global(*, *::before, *::after) {
    box-sizing: border-box;
    margin: 0;
    padding: 0;
  }

  :global(:root) {
    --canvas: #edf2f7;
    --surface: #ffffff;
    --surface-soft: #f7fbff;
    --ink: #0f172a;
    --ink-soft: #475569;
    --border: #d6e1ee;
    --brand: #0ea5e9;
    --brand-strong: #0369a1;
    --shadow: 0 16px 35px rgba(15, 23, 42, 0.08);
  }

  :global(body) {
    font-family: 'Sora', 'Avenir Next', 'Segoe UI', sans-serif;
    background:
      radial-gradient(circle at 2% 4%, rgba(14, 165, 233, 0.12), transparent 36%),
      radial-gradient(circle at 98% 98%, rgba(2, 132, 199, 0.1), transparent 34%),
      var(--canvas);
    color: var(--ink);
    min-height: 100vh;
  }

  .app-shell {
    min-height: 100vh;
    display: grid;
    grid-template-columns: 300px minmax(0, 1fr);
    gap: 1rem;
    padding: 1rem;
  }

  .workspace-loading {
    margin: 0 1.5rem;
    padding: 1rem;
    border-radius: 12px;
    border: 1px dashed #cbd5e1;
    background: #f8fafc;
    color: #475569;
    font-size: 0.9rem;
  }

  .sidebar {
    position: sticky;
    top: 1rem;
    height: calc(100vh - 2rem);
    align-self: start;
    border: 1px solid var(--border);
    border-radius: 20px;
    padding: 1rem;
    background: linear-gradient(180deg, #ffffff 0%, #f9fcff 100%);
    box-shadow: var(--shadow);
    display: grid;
    grid-template-rows: auto 1fr auto;
    align-content: start;
    gap: 0.85rem;
    overflow-y: auto;
  }

  .brand {
    display: flex;
    align-items: center;
    gap: 0.55rem;
    padding: 0.2rem 0.2rem 0.55rem;
    border-bottom: 1px solid #e2e8f0;
  }

  .logo {
    width: 2.1rem;
    height: 2.1rem;
    border-radius: 12px;
    display: grid;
    place-items: center;
    font-size: 1.2rem;
    background: linear-gradient(140deg, #0ea5e9, #0284c7);
    color: #ffffff;
    box-shadow: 0 10px 24px rgba(14, 165, 233, 0.35);
  }

  .brand-copy {
    display: grid;
    gap: 0.15rem;
  }

  .name {
    font-size: 1.02rem;
    font-weight: 750;
    letter-spacing: -0.01em;
  }

  .tagline {
    font-size: 0.68rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.09em;
    color: #64748b;
  }

  .sidebar-nav {
    display: grid;
    gap: 0.55rem;
    align-content: start;
  }

  .sidebar-footer {
    margin-top: auto;
    border-top: 1px solid #e2e8f0;
    padding-top: 0.65rem;
    display: grid;
    gap: 0.25rem;
  }

  .sidebar-footer-title {
    font-size: 0.68rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #64748b;
  }

  .sidebar-footer-copy {
    font-size: 0.76rem;
    line-height: 1.35;
    color: #334155;
  }

  .sidebar-footer kbd {
    font-family: 'Sora', 'Avenir Next', 'Segoe UI', sans-serif;
    font-size: 0.72rem;
    font-weight: 700;
    padding: 0.05rem 0.35rem;
    border-radius: 6px;
    border: 1px solid #bae6fd;
    background: #e0f2fe;
    color: #075985;
  }

  .workspace-link {
    border: 1px solid #d7e3ef;
    border-radius: 14px;
    background: #ffffff;
    cursor: pointer;
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    align-items: center;
    gap: 0.65rem;
    text-align: left;
    padding: 0.58rem 0.65rem;
    transition: border-color 0.2s ease, transform 0.2s ease, box-shadow 0.2s ease;
  }

  .workspace-link:hover {
    transform: translateY(-1px);
    border-color: #7dd3fc;
    box-shadow: 0 10px 22px rgba(14, 116, 144, 0.14);
  }

  .workspace-link.active-link {
    border-color: #0284c7;
    background: linear-gradient(180deg, #f0f9ff 0%, #e0f2fe 100%);
    box-shadow: inset 0 0 0 1px rgba(2, 132, 199, 0.12);
  }

  .workspace-code {
    min-width: 2.1rem;
    width: 2.1rem;
    height: 2.1rem;
    border-radius: 10px;
    display: inline-grid;
    place-items: center;
    color: #0c4a6e;
    background: #e0f2fe;
  }

  .workspace-code svg {
    width: 1.08rem;
    height: 1.08rem;
    stroke: currentColor;
    fill: none;
    stroke-width: 1.85;
    stroke-linecap: round;
    stroke-linejoin: round;
  }

  .workspace-link.active-link .workspace-code {
    background: #bae6fd;
    color: #075985;
  }

  .workspace-copy {
    display: grid;
    gap: 0.12rem;
    min-width: 0;
  }

  .workspace-copy strong {
    font-size: 0.84rem;
    color: #0f172a;
  }

  .workspace-copy small {
    font-size: 0.74rem;
    color: #64748b;
    line-height: 1.25;
  }

  .main-column {
    min-width: 0;
    border: 1px solid var(--border);
    border-radius: 20px;
    background: linear-gradient(180deg, #fbfdff 0%, #ffffff 100%);
    box-shadow: var(--shadow);
    display: grid;
    align-content: start;
    gap: 0.7rem;
    overflow: hidden;
  }

  .workspace-header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 1rem;
    padding: 1.15rem 1.5rem 0.55rem;
  }

  .workspace-eyebrow {
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    font-weight: 720;
    color: #0c4a6e;
  }

  h1 {
    margin-top: 0.2rem;
    font-size: 1.3rem;
    line-height: 1.2;
    letter-spacing: -0.01em;
  }

  .workspace-header-copy {
    margin-top: 0.35rem;
    color: var(--ink-soft);
    font-size: 0.91rem;
    max-width: 72ch;
    line-height: 1.45;
  }

  .date-range-controls {
    margin-top: 0.65rem;
    display: grid;
    gap: 0.45rem;
  }

  .preset-buttons {
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
  }

  .range-btn {
    border: 1px solid #cbd5e1;
    border-radius: 999px;
    background: #ffffff;
    color: #334155;
    cursor: pointer;
    font-size: 0.76rem;
    font-weight: 680;
    letter-spacing: 0.03em;
    padding: 0.26rem 0.64rem;
  }

  .range-btn.active-range {
    background: #e0f2fe;
    border-color: #7dd3fc;
    color: #075985;
  }

  .custom-range-fields {
    display: flex;
    align-items: end;
    flex-wrap: wrap;
    gap: 0.45rem;
  }

  .custom-range-fields label {
    display: grid;
    gap: 0.15rem;
  }

  .custom-range-fields span {
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    font-weight: 700;
    color: #64748b;
  }

  .custom-range-fields input[type='date'] {
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    background: #ffffff;
    color: #0f172a;
    font-size: 0.8rem;
    padding: 0.32rem 0.42rem;
  }

  .range-meta {
    color: #475569;
    font-size: 0.78rem;
    font-weight: 600;
  }

  .workspace-header-status {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    padding-top: 0.08rem;
  }

  .status-pill {
    display: inline-flex;
    align-items: center;
    gap: 0.45rem;
    white-space: nowrap;
    padding: 0.44rem 0.74rem;
    border-radius: 999px;
    font-size: 0.8rem;
    font-weight: 650;
  }

  .idle-pill {
    background: #e2e8f0;
    color: #334155;
  }

  .live-pill {
    background: #e0f2fe;
    color: #0369a1;
  }

  .status-pill .pulse {
    width: 0.5rem;
    height: 0.5rem;
    border-radius: 999px;
    background: currentColor;
    animation: status-pulse 1.1s ease-in-out infinite;
  }

  .toast {
    margin: 0 1.5rem;
    border: 1px solid #bae6fd;
    background: #f0f9ff;
    color: #0c4a6e;
    border-radius: 12px;
    text-align: center;
    padding: 0.5rem 0.8rem;
    font-size: 0.85rem;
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

  .sync-console {
    margin: 0 1.5rem;
    max-height: 0;
    opacity: 0;
    overflow: hidden;
    border: 1px solid transparent;
    border-radius: 14px;
    background: radial-gradient(circle at top right, #12243f 0%, #08111d 42%, #040b12 100%);
    color: #e2e8f0;
    transform: translateY(-6px);
    pointer-events: none;
    transition: max-height 240ms ease, opacity 180ms ease, transform 220ms ease, border-color 220ms ease;
  }

  .sync-console.open {
    max-height: min(50vh, 450px);
    opacity: 1;
    transform: translateY(0);
    border-color: #1f3b56;
    pointer-events: auto;
    box-shadow: 0 18px 40px rgba(2, 8, 23, 0.45);
  }

  .console-toolbar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 1rem;
    padding: 0.85rem 1rem;
    border-bottom: 1px solid rgba(148, 163, 184, 0.25);
    background: linear-gradient(90deg, rgba(15, 23, 42, 0.95), rgba(17, 24, 39, 0.9));
  }

  .console-heading {
    display: flex;
    flex-direction: column;
    gap: 0.2rem;
    min-width: 0;
  }

  .console-title {
    font-size: 0.84rem;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #bfdbfe;
    font-weight: 700;
  }

  .console-meta {
    font-size: 0.76rem;
    color: #94a3b8;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .console-actions {
    display: flex;
    align-items: center;
    gap: 0.45rem;
  }

  .console-action {
    padding: 0.32rem 0.7rem;
    border-radius: 8px;
    border: 1px solid rgba(148, 163, 184, 0.4);
    background: rgba(15, 23, 42, 0.35);
    color: #dbeafe;
    font-size: 0.76rem;
    font-weight: 620;
    cursor: pointer;
    transition: background 120ms ease, border-color 120ms ease;
  }

  .console-action:hover {
    background: rgba(30, 64, 175, 0.35);
    border-color: rgba(147, 197, 253, 0.8);
  }

  .console-output {
    max-height: 320px;
    overflow-y: auto;
    padding: 0.7rem 0.8rem 0.9rem;
    font-family: 'JetBrains Mono', 'Cascadia Mono', Consolas, 'Courier New', monospace;
    font-size: 0.78rem;
    line-height: 1.5;
  }

  .console-empty {
    color: #64748b;
    padding: 0.3rem;
  }

  .console-line {
    display: grid;
    grid-template-columns: 78px 88px 66px minmax(0, 1fr);
    gap: 0.55rem;
    align-items: baseline;
    padding: 0.2rem 0.38rem;
    border-radius: 6px;
  }

  .console-line:nth-child(2n) {
    background: rgba(15, 23, 42, 0.34);
  }

  .console-time {
    color: #94a3b8;
  }

  .console-stage {
    color: #86efac;
    text-transform: lowercase;
  }

  .console-level {
    color: #93c5fd;
    font-weight: 700;
    letter-spacing: 0.04em;
    font-size: 0.72rem;
  }

  .console-message {
    color: #e2e8f0;
    word-break: break-word;
  }

  .console-line.level-warning .console-level,
  .console-line.level-warning .console-message {
    color: #fcd34d;
  }

  .console-line.level-error .console-level,
  .console-line.level-error .console-message {
    color: #fca5a5;
  }

  .workspace-content {
    display: grid;
    gap: 1rem;
    animation: stage-enter 220ms ease;
    padding-bottom: 1rem;
  }

  :global(.svelecte.domain-select) {
    --sv-control-bg: #ffffff;
    --sv-border: 1px solid #cbd5e1;
    --sv-border-radius: 10px;
    --sv-general-padding: 6px;
    --sv-item-selected-bg: #dbeafe;
    --sv-item-btn-bg: #dbeafe;
    --sv-item-btn-bg-hover: #bfdbfe;
    --sv-item-btn-color: #1d4ed8;
    --sv-item-btn-color-hover: #1e40af;
    --sv-placeholder-color: #64748b;
    --sv-icon-color: #475569;
    --sv-icon-color-hover: #0f172a;
    --sv-dropdown-bg: #ffffff;
    --sv-dropdown-border: 1px solid #cbd5e1;
    --sv-dropdown-shadow: 0 16px 36px rgba(15, 23, 42, 0.18);
    --sv-dropdown-active-bg: #eff6ff;
    --sv-dropdown-selected-bg: #2563eb;
    min-width: 220px;
  }

  :global(.domain-select .sv-control) {
    color: #0f172a;
    box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
    transition: border-color 0.18s ease, box-shadow 0.18s ease, background-color 0.18s ease;
  }

  :global(.domain-select .sv-control:focus-within) {
    border-color: #38bdf8;
    box-shadow: 0 0 0 3px rgba(56, 189, 248, 0.24);
  }

  :global(.domain-select .sv-control--selection),
  :global(.domain-select .sv-item--wrap.in-selection),
  :global(.domain-select .sv-item--content),
  :global(.domain-select input) {
    color: #0f172a;
    font-weight: 500;
  }

  :global(.domain-select input::placeholder) {
    color: #64748b;
    opacity: 1;
  }

  :global(.domain-select .sv_dropdown) {
    color: #0f172a;
  }

  :global(.domain-select .sv-dropdown-scroll.has-items) {
    padding: 6px;
  }

  :global(.domain-select .sv-item--wrap.in-dropdown) {
    color: #0f172a;
    border-radius: 8px;
    padding: 0.5rem 0.7rem;
  }

  :global(.domain-select .sv-item--wrap.in-dropdown .sv-item--content) {
    color: inherit;
    font-weight: 500;
  }

  :global(.domain-select .sv-item--wrap.in-dropdown:hover),
  :global(.domain-select .sv-item--wrap.in-dropdown.sv-dd-item-active) {
    color: #0f172a;
  }

  :global(.domain-select .sv-item--wrap.in-dropdown.is-selected) {
    background: #0284c7;
    color: #ffffff;
  }

  :global(.domain-select .sv-item--wrap.in-dropdown.is-selected:hover),
  :global(.domain-select .sv-item--wrap.in-dropdown.is-selected.sv-dd-item-active) {
    background: #0369a1;
    color: #ffffff;
  }

  :global(.domain-select .sv-item--wrap.in-dropdown.is-selected .sv-item--content),
  :global(.domain-select .sv-item--wrap.in-dropdown.is-selected:hover .sv-item--content),
  :global(.domain-select .sv-item--wrap.in-dropdown.is-selected.sv-dd-item-active .sv-item--content) {
    color: #ffffff;
  }

  :global(.domain-select .sv-item--wrap.in-dropdown.is-disabled) {
    color: #94a3b8;
    opacity: 1;
  }

  :global(.action-btn) {
    display: inline-flex;
    align-items: center;
    gap: 0.45rem;
    padding: 0.4rem 1rem;
    border-radius: 10px;
    border: 1px solid transparent;
    font-size: 0.86rem;
    font-weight: 620;
    cursor: pointer;
    transition: background 0.15s, border-color 0.15s, color 0.15s;
  }

  :global(.primary-btn) {
    background: #0284c7;
    color: #fff;
  }

  :global(.primary-btn:hover) {
    background: #0369a1;
  }

  :global(.secondary-btn) {
    background: #e2e8f0;
    border-color: #cbd5e1;
    color: #1e293b;
  }

  :global(.secondary-btn:hover) {
    background: #cbd5e1;
  }

  :global(.danger-btn) {
    background: #fff1f2;
    border-color: #fecdd3;
    color: #be123c;
  }

  :global(.danger-btn:hover) {
    background: #ffe4e6;
  }

  :global(.console-btn) {
    background: #0f172a;
    border-color: #334155;
    color: #cbd5e1;
  }

  :global(.console-btn:hover) {
    background: #111f36;
    border-color: #475569;
  }

  :global(.console-btn[aria-pressed='true']) {
    background: #075985;
    border-color: #38bdf8;
    color: #e0f2fe;
  }

  :global(.action-btn:disabled) {
    background: #94a3b8;
    border-color: #94a3b8;
    color: #e2e8f0;
    cursor: wait;
  }

  :global(.button-spinner) {
    width: 0.9rem;
    height: 0.9rem;
    border-radius: 999px;
    border: 2px solid rgba(255, 255, 255, 0.35);
    border-top-color: #fff;
    animation: spin 0.8s linear infinite;
  }

  :global(.subtle-spinner) {
    border-color: rgba(15, 23, 42, 0.18);
    border-top-color: currentColor;
  }

  :global(.cards) {
    margin-top: 0.25rem;
  }

  @media (max-width: 1180px) {
    .app-shell {
      grid-template-columns: 260px minmax(0, 1fr);
    }
  }

  @media (max-width: 960px) {
    .app-shell {
      grid-template-columns: 1fr;
      gap: 0.85rem;
      padding: 0.75rem;
    }

    .sidebar {
      position: static;
      height: auto;
      max-height: none;
    }

    .sidebar-nav {
      display: flex;
      overflow-x: auto;
      padding-bottom: 0.25rem;
      gap: 0.5rem;
      scrollbar-width: thin;
    }

    .workspace-link {
      min-width: 220px;
      flex: 0 0 auto;
    }

    .workspace-header {
      flex-direction: column;
      align-items: stretch;
      gap: 0.7rem;
    }

    .workspace-header-status {
      align-self: flex-start;
    }

    .sync-console {
      max-width: 100%;
    }
  }

  @media (max-width: 720px) {
    .workspace-header,
    .toast,
    .error-banner,
    .sync-console {
      margin-inline: 1rem;
      padding-inline: 0.9rem;
    }

    .workspace-loading {
      margin-inline: 1rem;
    }

    .workspace-header {
      padding-block: 1rem 0.45rem;
    }

    h1 {
      font-size: 1.12rem;
    }

    .workspace-header-copy {
      font-size: 0.84rem;
    }

    .custom-range-fields {
      flex-direction: column;
      align-items: stretch;
    }

    .console-toolbar {
      flex-direction: column;
      align-items: flex-start;
    }

    .console-actions {
      width: 100%;
    }

    .console-action {
      flex: 1;
      text-align: center;
    }

    .console-line {
      grid-template-columns: 68px 62px 54px minmax(0, 1fr);
      gap: 0.38rem;
      font-size: 0.74rem;
    }

    :global(.action-btn) {
      justify-content: center;
    }
  }

  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }

  @keyframes status-pulse {
    0%,
    100% {
      transform: scale(0.9);
      opacity: 0.75;
    }

    50% {
      transform: scale(1.15);
      opacity: 1;
    }
  }

  @keyframes stage-enter {
    from {
      transform: translateY(6px);
      opacity: 0;
    }

    to {
      transform: translateY(0);
      opacity: 1;
    }
  }
</style>
