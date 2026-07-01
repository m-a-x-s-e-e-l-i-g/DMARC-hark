<script>
  import { onDestroy, onMount, tick } from 'svelte'
  import {
    getDomains,
    getOverview,
    getDomainSummary,
    getDomainSources,
    getDomainFailures,
    getDomainTrend,
    getIngestStatus,
    triggerIngest,
    stopIngest,
    resetDatabase,
    getIngestLogs,
    getIngestStreamUrl
  } from './lib/api.js'
  import FleetOverviewWorkspace from './lib/workspaces/FleetOverviewWorkspace.svelte'
  import DomainInvestigationWorkspace from './lib/workspaces/DomainInvestigationWorkspace.svelte'
  import IngestionOperationsWorkspace from './lib/workspaces/IngestionOperationsWorkspace.svelte'

  const DOMAIN_STORAGE_KEY = 'dmarc-hark:selected-domain'
  const MAX_CONSOLE_LINES = 500
  const LIVE_REFRESH_INTERVAL_MS = 15000
  const STREAM_RECONNECT_DELAY_MS = 2000
  const STREAM_REFRESH_THROTTLE_MS = 1200
  const WORKSPACE_QUERY_KEY = 'workspace'
  const DOMAIN_QUERY_KEY = 'domain'
  const WORKSPACES = [
    { id: 'overview', label: 'Fleet overview', short: 'All monitored domains' },
    { id: 'domain', label: 'Domain investigation', short: 'Single-domain details' },
    { id: 'ingest', label: 'Ingestion operations', short: 'Sync controls and runs' }
  ]
  const DEFAULT_WORKSPACE = 'overview'
  const WORKSPACE_IDS = new Set(WORKSPACES.map((workspace) => workspace.id))

  let domains = $state([])
  let selectedDomain = $state('')
  let overview = $state({ totals: {}, domains: [] })
  let summary = $state(null)
  let sources = $state([])
  let failures = $state([])
  let trend = $state([])
  let activeWorkspace = $state(DEFAULT_WORKSPACE)
  let loading = $state(false)
  let error = $state(null)
  let ingestStatus = $state(null)
  let ingestRunning = $state(false)
  let ingestProgressPercent = $state(null)
  let ingestRuns = $state([])
  let lastCompletedIngest = $state(null)
  let stopRequested = $state(false)
  let stopBusy = $state(false)
  let resetBusy = $state(false)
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
  let liveRefreshBusy = false
  let lastLiveRefreshAt = 0
  let lastStreamRefreshAt = 0
  let keydownListener = null
  let popstateListener = null
  let urlSyncReady = false

  function normalizeWorkspace(workspaceId) {
    return WORKSPACE_IDS.has(workspaceId) ? workspaceId : DEFAULT_WORKSPACE
  }

  function readWorkspaceStateFromUrl() {
    if (typeof window === 'undefined') {
      return { workspace: DEFAULT_WORKSPACE, domain: '' }
    }

    const params = new URLSearchParams(window.location.search)
    return {
      workspace: normalizeWorkspace(params.get(WORKSPACE_QUERY_KEY) ?? DEFAULT_WORKSPACE),
      domain: (params.get(DOMAIN_QUERY_KEY) ?? '').trim()
    }
  }

  function applyWorkspaceStateFromUrl() {
    const { workspace, domain } = readWorkspaceStateFromUrl()
    activeWorkspace = workspace

    if (!domain) {
      return
    }

    preferredDomain = domain
    if (domains.includes(domain)) {
      setSelectedDomain(domain)
      return
    }

    selectedDomain = domain
  }

  function syncUrlState(workspace, domain) {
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
      const initialUrlState = readWorkspaceStateFromUrl()
      activeWorkspace = initialUrlState.workspace
      if (initialUrlState.domain) {
        preferredDomain = initialUrlState.domain
      }

      popstateListener = () => {
        applyWorkspaceStateFromUrl()
      }
      window.addEventListener('popstate', popstateListener)
    }

    await Promise.all([loadDomains(), loadOverview(), loadIngestState({ refreshData: false })])
    if (selectedDomain) {
      lastLoadedDomain = selectedDomain
      await loadDomainData(selectedDomain)
    }

    connectIngestStream()
    refreshIngestPolling()
    urlSyncReady = true
    syncUrlState(activeWorkspace, selectedDomain)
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
    try {
      const data = await getOverview()
      overview = {
        totals: data?.totals ?? {},
        domains: Array.isArray(data?.domains) ? data.domains : []
      }
    } catch (e) {
      if (background) {
        return
      }
      error = `Failed to load overview: ${e.message}`
    }
  }

  function setSelectedDomain(domain, { persist = true } = {}) {
    selectedDomain = domain
    preferredDomain = domain

    if (persist && typeof window !== 'undefined') {
      window.localStorage.setItem(DOMAIN_STORAGE_KEY, domain)
    }
  }

  function clearSelectedDomain() {
    selectedDomain = ''
    preferredDomain = ''
    lastLoadedDomain = ''

    if (typeof window !== 'undefined') {
      window.localStorage.removeItem(DOMAIN_STORAGE_KEY)
    }
  }

  async function loadDomainData(domain, { background = false } = {}) {
    if (!background) {
      loading = true
      error = null
    }

    try {
      const [sum, src, fail, tnd] = await Promise.all([
        getDomainSummary(domain),
        getDomainSources(domain),
        getDomainFailures(domain),
        getDomainTrend(domain)
      ])
      summary = sum
      sources = src.sources ?? src ?? []
      failures = fail.failures ?? fail ?? []
      trend = tnd.trend ?? tnd ?? []
    } catch (e) {
      if (background) {
        return
      }
      error = `Failed to load data: ${e.message}`
    } finally {
      if (!background) {
        loading = false
      }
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

      if (selectedDomain && domains.includes(selectedDomain)) {
        await loadDomainData(selectedDomain, { background: true })
      }

      lastLiveRefreshAt = Date.now()
    } finally {
      liveRefreshBusy = false
    }
  }

  $effect(() => {
    if (!selectedDomain) {
      return
    }

    if (selectedDomain === lastLoadedDomain) {
      return
    }

    if (!domains.includes(selectedDomain)) {
      return
    }

    lastLoadedDomain = selectedDomain
    setSelectedDomain(selectedDomain)
    loadDomainData(selectedDomain)
  })

  $effect(() => {
    const workspace = activeWorkspace
    const domain = selectedDomain
    syncUrlState(workspace, domain)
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
      await loadIngestLogs({ fullReload: ingestConsoleLastEventId === 0 })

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
        if (selectedDomain) {
          await loadDomainData(selectedDomain)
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

  async function handleResetDatabase() {
    if (resetBusy || ingestRunning) return

    const confirmed = window.confirm(
      'Empty the database? This removes all imported reports, message history, and ingest runs.'
    )
    if (!confirmed) {
      return
    }

    resetBusy = true
    error = null

    try {
      const res = await resetDatabase()
      clearSelectedDomain()
      summary = null
      sources = []
      failures = []
      trend = []
      ingestRuns = []
      lastCompletedIngest = null
      overview = { totals: {}, domains: [] }
      updateConsoleRunId(null)
      await loadDomains()
      await loadOverview()
      await loadIngestState({ refreshData: false })
      setIngestStatus(res.message ?? 'Database emptied.')
    } catch (e) {
      setIngestStatus(`Unable to empty the database: ${e.message}`)
    } finally {
      resetBusy = false
    }
  }

  function openWorkspace(workspaceId) {
    activeWorkspace = normalizeWorkspace(workspaceId)
  }

  function openDomainWorkspace(domain) {
    if (domain) {
      setSelectedDomain(domain)
    }

    activeWorkspace = 'domain'
  }
</script>

<div class="app">
  <header>
    <div class="brand">
      <span class="logo">🛡️</span>
      <div class="brand-copy">
        <span class="name">DMARC-hark</span>
        <span class="tagline">DMARC operations workspace</span>
      </div>
    </div>
    <div class="header-status">
      <span class:live-pill={ingestRunning} class="status-pill idle-pill">
        {#if ingestRunning}
          <span class="pulse" aria-hidden="true"></span>
        {/if}
        {ingestRunning ? 'Ingest running' : 'Ingest idle'}
      </span>
      <button
        onclick={() => toggleIngestConsole()}
        class="action-btn console-btn"
        aria-pressed={ingestConsoleOpen}
      >
        {ingestConsoleOpen ? 'Hide console' : 'Show console'}
      </button>
    </div>
  </header>

  <nav class="workspace-rail" aria-label="Workspace sections">
    {#each WORKSPACES as workspace}
      <button
        class="workspace-tab"
        class:active-tab={activeWorkspace === workspace.id}
        onclick={() => openWorkspace(workspace.id)}
      >
        <strong>{workspace.label}</strong>
        <span>{workspace.short}</span>
      </button>
    {/each}
  </nav>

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
        {#each ingestConsoleLines as entry (entry.id)}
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

  {#if ingestStatus}
    <div class="toast">{ingestStatus}</div>
  {/if}

  {#if error}
    <div class="error-banner">{error}</div>
  {/if}

  <main class="workspace-content">
    {#if activeWorkspace === 'overview'}
      <FleetOverviewWorkspace
        {overview}
        {selectedDomain}
        onSelectDomain={(domain) => openDomainWorkspace(domain)}
        onOpenDomainWorkspace={() => openWorkspace('domain')}
      />
    {/if}

    {#if activeWorkspace === 'domain'}
      <DomainInvestigationWorkspace
        {domains}
        {selectedDomain}
        {loading}
        {summary}
        {sources}
        {failures}
        {trend}
        onSelectDomain={(domain) => setSelectedDomain(domain)}
        onBackToOverview={() => openWorkspace('overview')}
      />
    {/if}

    {#if activeWorkspace === 'ingest'}
      <IngestionOperationsWorkspace
        ingestRuns={ingestRuns}
        lastCompletedIngest={lastCompletedIngest}
        {ingestRunning}
        {stopRequested}
        {stopBusy}
        {resetBusy}
        syncButtonLabel={formatSyncButtonLabel()}
        onStartIngest={handleIngest}
        onStopIngest={handleStopIngest}
        onResetDatabase={handleResetDatabase}
      />
    {/if}
  </main>
</div>

<style>
  :global(*, *::before, *::after) {
    box-sizing: border-box;
    margin: 0;
    padding: 0;
  }

  :global(body) {
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    background: #f1f5f9;
    color: #1e293b;
    min-height: 100vh;
  }

  .app {
    max-width: 1200px;
    margin: 0 auto;
    padding-bottom: 2rem;
    display: grid;
    gap: 0.95rem;
  }

  header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0.85rem 1.5rem;
    background: #1e293b;
    color: #fff;
    position: sticky;
    top: 0;
    z-index: 10;
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.15);
  }

  .brand {
    display: flex;
    align-items: center;
    gap: 0.5rem;
  }

  .logo {
    font-size: 1.4rem;
  }

  .name {
    font-size: 1.15rem;
    font-weight: 700;
    letter-spacing: -0.01em;
  }

  .brand-copy {
    display: grid;
    gap: 0.1rem;
  }

  .tagline {
    font-size: 0.72rem;
    color: #cbd5e1;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    font-weight: 600;
  }

  .header-status {
    display: flex;
    align-items: center;
    gap: 0.75rem;
  }

  .status-pill {
    display: inline-flex;
    align-items: center;
    gap: 0.45rem;
    white-space: nowrap;
    padding: 0.45rem 0.75rem;
    border-radius: 999px;
    font-size: 0.82rem;
    font-weight: 600;
  }

  .idle-pill {
    background: #334155;
    color: #e2e8f0;
  }

  .live-pill {
    background: #1d4ed8;
    color: #dbeafe;
  }

  .workspace-rail {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0.65rem;
    padding: 0 1.5rem;
  }

  .workspace-tab {
    border: 1px solid #d5deeb;
    background: #ffffff;
    color: #1e293b;
    border-radius: 14px;
    padding: 0.7rem 0.8rem;
    text-align: left;
    display: grid;
    gap: 0.2rem;
    cursor: pointer;
    box-shadow: 0 8px 18px rgba(15, 23, 42, 0.04);
    transition: border-color 0.16s ease, box-shadow 0.16s ease, transform 0.16s ease;
  }

  .workspace-tab strong {
    font-size: 0.88rem;
  }

  .workspace-tab span {
    color: #64748b;
    font-size: 0.78rem;
  }

  .workspace-tab:hover {
    border-color: #93c5fd;
    box-shadow: 0 10px 24px rgba(37, 99, 235, 0.12);
    transform: translateY(-1px);
  }

  .workspace-tab.active-tab {
    border-color: #2563eb;
    background: #eff6ff;
  }

  .workspace-content {
    display: grid;
    gap: 1rem;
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
    border-color: #60a5fa;
    box-shadow: 0 0 0 3px rgba(96, 165, 250, 0.28);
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
    background: #1d4ed8;
    color: #ffffff;
  }

  :global(.domain-select .sv-item--wrap.in-dropdown.is-selected:hover),
  :global(.domain-select .sv-item--wrap.in-dropdown.is-selected.sv-dd-item-active) {
    background: #1e40af;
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
    font-size: 0.9rem;
    font-weight: 600;
    cursor: pointer;
    transition: background 0.15s, border-color 0.15s, color 0.15s;
  }

  :global(.primary-btn) {
    background: #3b82f6;
    color: #fff;
  }

  :global(.primary-btn:hover) {
    background: #2563eb;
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
    background: #1d4ed8;
    border-color: #60a5fa;
    color: #dbeafe;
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

  .header-status .pulse {
    width: 0.55rem;
    height: 0.55rem;
    border-radius: 999px;
    background: currentColor;
    animation: status-pulse 1.1s ease-in-out infinite;
  }

  .sync-console {
    position: fixed;
    top: 0;
    left: 0;
    right: 0;
    height: min(48vh, 420px);
    display: flex;
    flex-direction: column;
    background: radial-gradient(circle at top right, #12243f 0%, #08111d 42%, #040b12 100%);
    color: #e2e8f0;
    border-bottom: 1px solid #1f3b56;
    transform: translateY(calc(-100% - 16px));
    transition: transform 220ms cubic-bezier(0.26, 0.82, 0.32, 1), box-shadow 220ms ease;
    box-shadow: none;
    z-index: 35;
  }

  .sync-console.open {
    transform: translateY(0);
    box-shadow: 0 18px 40px rgba(2, 8, 23, 0.62);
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
    font-size: 0.86rem;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #bfdbfe;
    font-weight: 700;
  }

  .console-meta {
    font-size: 0.78rem;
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
    font-weight: 600;
    cursor: pointer;
    transition: background 120ms ease, border-color 120ms ease;
  }

  .console-action:hover {
    background: rgba(30, 64, 175, 0.35);
    border-color: rgba(147, 197, 253, 0.8);
  }

  .console-output {
    flex: 1;
    overflow-y: auto;
    padding: 0.7rem 0.8rem 0.9rem;
    font-family: 'Cascadia Mono', 'Cascadia Code', Consolas, 'Courier New', monospace;
    font-size: 0.8rem;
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

  .toast {
    background: #0f172a;
    color: #e2e8f0;
    text-align: center;
    padding: 0.5rem 1rem;
    font-size: 0.85rem;
  }

  .error-banner {
    background: #fee2e2;
    color: #b91c1c;
    padding: 0.75rem 1.5rem;
    font-size: 0.9rem;
    border-bottom: 1px solid #fecaca;
  }

  @media (max-width: 720px) {
    header {
      align-items: stretch;
      gap: 0.85rem;
    }

    .brand {
      justify-content: flex-start;
    }

    .header-status {
      flex-direction: column;
      align-items: stretch;
    }

    .workspace-rail {
      padding-inline: 1rem;
    }

    .workspace-rail {
      grid-template-columns: 1fr;
    }

    :global(.action-btn) {
      justify-content: center;
    }

    .sync-console {
      height: min(62vh, 460px);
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
      grid-template-columns: 74px 74px 58px minmax(0, 1fr);
      gap: 0.45rem;
      font-size: 0.76rem;
    }
  }

  /* Section spacing above cards */
  :global(.cards) {
    margin-top: 0.25rem;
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
</style>
