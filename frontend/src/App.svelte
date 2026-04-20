<script>
  import { onDestroy, onMount } from 'svelte'
  import Svelecte from 'svelecte'
  import { getDomains, getDomainSummary, getDomainSources, getDomainFailures,
           getDomainTrend, getIngestStatus, triggerIngest, stopIngest, resetDatabase } from './lib/api.js'
  import InsightsPanel from './lib/InsightsPanel.svelte'
  import SummaryCards from './lib/SummaryCards.svelte'
  import Charts from './lib/Charts.svelte'
  import SourcesTable from './lib/SourcesTable.svelte'
  import FailuresTable from './lib/FailuresTable.svelte'
  import IngestHistory from './lib/IngestHistory.svelte'

  const DOMAIN_STORAGE_KEY = 'dmarc-hark:selected-domain'

  let domains = $state([])
  let selectedDomain = $state('')
  let summary = $state(null)
  let sources = $state([])
  let failures = $state([])
  let trend = $state([])
  let loading = $state(false)
  let error = $state(null)
  let ingestStatus = $state(null)
  let ingestRunning = $state(false)
  let ingestRuns = $state([])
  let lastCompletedIngest = $state(null)
  let stopRequested = $state(false)
  let stopBusy = $state(false)
  let resetBusy = $state(false)
  let ingestStatusTimer = null
  let ingestPollTimer = null
  let preferredDomain = ''
  let lastLoadedDomain = ''
  let liveRefreshBusy = false

  onMount(async () => {
    preferredDomain = window.localStorage.getItem(DOMAIN_STORAGE_KEY) ?? ''
    await Promise.all([loadDomains(), loadIngestState()])
    if (selectedDomain) {
      await loadDomainData(selectedDomain)
    }

    refreshIngestPolling()
  })

  onDestroy(() => {
    if (ingestStatusTimer) {
      clearTimeout(ingestStatusTimer)
    }

    if (ingestPollTimer) {
      clearInterval(ingestPollTimer)
    }
  })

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

  async function refreshVisibleData() {
    if (liveRefreshBusy) {
      return
    }

    liveRefreshBusy = true
    try {
      await loadDomains({ background: true })

      if (selectedDomain && domains.includes(selectedDomain)) {
        await loadDomainData(selectedDomain, { background: true })
      }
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

  async function loadIngestState() {
    try {
      const data = await getIngestStatus()
      const backendRunning = Boolean(data.running)
      const wasRunning = ingestRunning

      ingestRuns = data.runs ?? []
      lastCompletedIngest = data.last_completed_run ?? null
      ingestRunning = backendRunning

      if (!wasRunning && backendRunning) {
        stopRequested = false
        setIngestStatus('Mailbox sync is running. New results will appear automatically.', null)
      }

      await refreshVisibleData()

      if (wasRunning && !backendRunning) {
        stopRequested = false
        const latestRun = data.last_completed_run ?? data.last_run
        if (latestRun) {
          setIngestStatus(formatIngestStatus(latestRun))
        }
        await loadDomains()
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

    ingestPollTimer = setInterval(() => {
      loadIngestState()
    }, ingestRunning ? 2000 : 15000)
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
    stopRequested = false
    refreshIngestPolling()
    setIngestStatus('Checking the mailbox and importing reports…', null)

    try {
      const res = await triggerIngest()
      ingestRuns = res.run ? [res.run, ...ingestRuns.filter((run) => run.id !== res.run.id)] : ingestRuns
      setIngestStatus(res.message ?? 'Mailbox sync started. New results will appear automatically.', null)
    } catch (e) {
      ingestRunning = false
      setIngestStatus(`Ingest failed: ${e.message}`)
    } finally {
      await loadIngestState()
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
      await loadIngestState()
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
      await loadDomains()
      await loadIngestState()
      setIngestStatus(res.message ?? 'Database emptied.')
    } catch (e) {
      setIngestStatus(`Unable to empty the database: ${e.message}`)
    } finally {
      resetBusy = false
    }
  }
</script>

<div class="app">
  <header>
    <div class="brand">
      <span class="logo">🛡️</span>
      <span class="name">DMARC-hark</span>
    </div>
    <div class="controls">
      {#if domains.length > 0}
        <div class="domain-picker">
          <Svelecte
            options={domains}
            bind:value={selectedDomain}
            class="domain-select"
            placeholder="Search domain"
            searchable={true}
            clearable={false}
          />
        </div>
      {/if}
      <div class="action-group">
        <button
          onclick={handleIngest}
          class="action-btn primary-btn"
          disabled={ingestRunning}
          aria-busy={ingestRunning && !stopRequested}
        >
          {#if ingestRunning && !stopRequested}
            <span class="button-spinner" aria-hidden="true"></span>
          {/if}
          {ingestRunning ? 'Sync running' : 'Start sync'}
        </button>
        <button
          onclick={handleStopIngest}
          class="action-btn secondary-btn"
          disabled={!ingestRunning || stopBusy}
          aria-busy={stopBusy}
        >
          {#if stopBusy}
            <span class="button-spinner subtle-spinner" aria-hidden="true"></span>
          {/if}
          {stopRequested ? 'Stopping…' : 'Stop sync'}
        </button>
        <button
          onclick={handleResetDatabase}
          class="action-btn danger-btn"
          disabled={ingestRunning || resetBusy}
          aria-busy={resetBusy}
        >
          {#if resetBusy}
            <span class="button-spinner subtle-spinner" aria-hidden="true"></span>
          {/if}
          Empty database
        </button>
      </div>
    </div>
  </header>

  {#if ingestStatus}
    <div class="toast">{ingestStatus}</div>
  {/if}

  {#if error}
    <div class="error-banner">{error}</div>
  {/if}

  <IngestHistory
    runs={ingestRuns}
    lastCompletedRun={lastCompletedIngest}
    {ingestRunning}
  />

  {#if loading}
    <div class="loading">Loading…</div>
  {:else if selectedDomain}
    <InsightsPanel domain={selectedDomain} {summary} {sources} {failures} {trend} />
    <SummaryCards {summary} />
    <Charts {summary} {trend} />
    <SourcesTable {sources} />
    <FailuresTable {failures} />
  {:else}
    <div class="empty-state">
      <p>No domains found. Run ingest or check your backend.</p>
    </div>
  {/if}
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

  .controls {
    display: flex;
    align-items: center;
    gap: 0.75rem;
  }

  .domain-picker {
    min-width: 220px;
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

  .action-group {
    display: flex;
    align-items: center;
    gap: 0.6rem;
  }

  .action-btn {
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

  .primary-btn {
    background: #3b82f6;
    color: #fff;
  }

  .primary-btn:hover {
    background: #2563eb;
  }

  .secondary-btn {
    background: #e2e8f0;
    border-color: #cbd5e1;
    color: #1e293b;
  }

  .secondary-btn:hover {
    background: #cbd5e1;
  }

  .danger-btn {
    background: #fff1f2;
    border-color: #fecdd3;
    color: #be123c;
  }

  .danger-btn:hover {
    background: #ffe4e6;
  }

  .action-btn:disabled {
    background: #94a3b8;
    border-color: #94a3b8;
    color: #e2e8f0;
    cursor: wait;
  }

  .button-spinner {
    width: 0.9rem;
    height: 0.9rem;
    border-radius: 999px;
    border: 2px solid rgba(255, 255, 255, 0.35);
    border-top-color: #fff;
    animation: spin 0.8s linear infinite;
  }

  .subtle-spinner {
    border-color: rgba(15, 23, 42, 0.18);
    border-top-color: currentColor;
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

  .loading {
    text-align: center;
    padding: 3rem;
    color: #64748b;
    font-size: 1rem;
  }

  .empty-state {
    text-align: center;
    padding: 4rem 1rem;
    color: #94a3b8;
  }

  @media (max-width: 720px) {
    header {
      align-items: stretch;
      gap: 0.85rem;
    }

    .controls {
      flex-direction: column;
      align-items: stretch;
    }

    .action-group {
      width: 100%;
      flex-direction: column;
      align-items: stretch;
    }

    .domain-picker {
      width: 100%;
    }

    .action-btn {
      justify-content: center;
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
</style>
