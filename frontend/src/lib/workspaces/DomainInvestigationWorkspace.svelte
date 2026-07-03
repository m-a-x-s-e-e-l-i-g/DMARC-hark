<script>
  import Svelecte from 'svelecte'
  import InsightsPanel from '../InsightsPanel.svelte'
  import SummaryCards from '../SummaryCards.svelte'
  import Charts from '../Charts.svelte'
  import SourcesTable from '../SourcesTable.svelte'
  import FailuresTable from '../FailuresTable.svelte'
  import ReportExplainer from '../ReportExplainer.svelte'
  import GeoPanel from '../GeoPanel.svelte'

  let {
    domains = [],
    selectedDomain = '',
    loading = false,
    summary = null,
    sources = [],
    failures = [],
    trend = [],
    domainDataStatus = {
      summary: { loading: false, error: null, lastUpdatedAt: null },
      sources: { loading: false, error: null, lastUpdatedAt: null },
      failures: { loading: false, error: null, lastUpdatedAt: null },
      trend: { loading: false, error: null, lastUpdatedAt: null }
    },
    staleAfterMs = 3 * 60 * 1000,
    onRetrySummary = () => {},
    onRetrySources = () => {},
    onRetryFailures = () => {},
    onRetryTrend = () => {},
    onSelectDomain = () => {}
  } = $props()

  const pickerValue = $derived(
    domains.includes(selectedDomain) ? selectedDomain : null
  )

  function normalizeSelectedDomain(value) {
    if (typeof value === 'string') {
      return value.trim()
    }

    if (value && typeof value === 'object') {
      const candidate = value.value ?? value.label ?? value.id ?? ''
      return typeof candidate === 'string' ? candidate.trim() : ''
    }

    return ''
  }

  function handleDomainChange(nextValue) {
    const nextDomain = normalizeSelectedDomain(nextValue)
    if (!nextDomain || nextDomain === selectedDomain) {
      return
    }

    onSelectDomain(nextDomain)
  }

  function getSectionStatus(section) {
    return domainDataStatus?.[section] ?? { loading: false, error: null, lastUpdatedAt: null }
  }

  function formatRefreshAge(timestamp) {
    if (!timestamp) {
      return 'Not refreshed yet'
    }

    const elapsedSeconds = Math.max(0, Math.floor((Date.now() - timestamp) / 1000))
    if (elapsedSeconds < 8) {
      return 'Updated just now'
    }

    if (elapsedSeconds < 60) {
      return `Updated ${elapsedSeconds}s ago`
    }

    const elapsedMinutes = Math.floor(elapsedSeconds / 60)
    if (elapsedMinutes < 60) {
      return `Updated ${elapsedMinutes}m ago`
    }

    return `Updated ${new Date(timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`
  }

  function isStale(timestamp) {
    if (!timestamp) {
      return true
    }

    return Date.now() - timestamp > staleAfterMs
  }

  const latestDomainRefreshAt = $derived.by(() => {
    const sections = ['summary', 'sources', 'failures', 'trend']
    const latest = sections.reduce((maxTime, section) => {
      const status = getSectionStatus(section)
      const current = Number(status.lastUpdatedAt) || 0
      return current > maxTime ? current : maxTime
    }, 0)

    return latest > 0 ? latest : null
  })

  function sectionTone(section) {
    const status = getSectionStatus(section)
    if (status.loading) {
      return 'loading'
    }

    if (status.error) {
      return 'error'
    }

    if (status.lastUpdatedAt) {
      return 'ok'
    }

    return 'idle'
  }
</script>

<section class="workspace-panel">
  <div class="section-header domain-header">
    <div>
      <p class="section-eyebrow">Domain view</p>
      <h1>Investigate a single domain</h1>
      <p class="section-copy">
        Choose a domain here, then inspect authentication, policy impact, sources, and failure details.
      </p>
    </div>

    <div class="domain-header-controls">
      {#if domains.length > 0}
        <div class="domain-picker">
          <Svelecte
            options={domains}
            value={pickerValue}
            onChange={handleDomainChange}
            class="domain-select"
            placeholder="Search domain"
            searchable={true}
            clearable={false}
          />
        </div>
      {/if}
    </div>
  </div>

  {#if selectedDomain}
    <div class="domain-status-strip">
      <span class={`refresh-chip ${isStale(latestDomainRefreshAt) ? 'stale' : 'fresh'}`}>
        {loading ? 'Refreshing domain data...' : formatRefreshAge(latestDomainRefreshAt)}
      </span>

      <div class="section-status-grid">
        <button
          class={`section-chip ${sectionTone('summary')}`}
          onclick={onRetrySummary}
          disabled={getSectionStatus('summary').loading}
          title={getSectionStatus('summary').error ?? 'Summary endpoint status'}
        >
          Summary {getSectionStatus('summary').error ? 'retry' : getSectionStatus('summary').loading ? 'loading' : 'ok'}
        </button>

        <button
          class={`section-chip ${sectionTone('sources')}`}
          onclick={onRetrySources}
          disabled={getSectionStatus('sources').loading}
          title={getSectionStatus('sources').error ?? 'Sources endpoint status'}
        >
          Sources {getSectionStatus('sources').error ? 'retry' : getSectionStatus('sources').loading ? 'loading' : 'ok'}
        </button>

        <button
          class={`section-chip ${sectionTone('failures')}`}
          onclick={onRetryFailures}
          disabled={getSectionStatus('failures').loading}
          title={getSectionStatus('failures').error ?? 'Failures endpoint status'}
        >
          Failures {getSectionStatus('failures').error ? 'retry' : getSectionStatus('failures').loading ? 'loading' : 'ok'}
        </button>

        <button
          class={`section-chip ${sectionTone('trend')}`}
          onclick={onRetryTrend}
          disabled={getSectionStatus('trend').loading}
          title={getSectionStatus('trend').error ?? 'Trend endpoint status'}
        >
          Trend {getSectionStatus('trend').error ? 'retry' : getSectionStatus('trend').loading ? 'loading' : 'ok'}
        </button>
      </div>
    </div>
  {/if}

  {#if loading}
    <div class="loading">Loading...</div>
  {:else if selectedDomain}
    <InsightsPanel domain={selectedDomain} {summary} {sources} {failures} {trend} />
    <SummaryCards {summary} />
    <Charts {summary} {trend} />
    <GeoPanel {sources} />
    <SourcesTable {sources} />
    <FailuresTable {failures} />
    <ReportExplainer {summary} {sources} {failures} />
  {:else}
    <div class="empty-state">
      <p>No domains found. Run ingest or check your backend.</p>
    </div>
  {/if}
</section>

<style>
  .workspace-panel {
    display: grid;
    gap: 0.45rem;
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
    max-width: 70ch;
    line-height: 1.45;
  }

  .domain-header-controls {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    position: relative;
    z-index: 6;
  }

  .domain-status-strip {
    margin: 0 1.5rem;
    border: 1px solid #dbe7f3;
    border-radius: 12px;
    background: #ffffff;
    padding: 0.55rem 0.65rem;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.55rem;
    flex-wrap: wrap;
  }

  .refresh-chip {
    font-size: 0.75rem;
    border-radius: 999px;
    padding: 0.22rem 0.52rem;
    border: 1px solid transparent;
    font-weight: 620;
  }

  .refresh-chip.fresh {
    color: #065f46;
    border-color: #bbf7d0;
    background: #f0fdf4;
  }

  .refresh-chip.stale {
    color: #92400e;
    border-color: #fde68a;
    background: #fffbeb;
  }

  .section-status-grid {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.4rem;
  }

  .section-chip {
    border-radius: 999px;
    border: 1px solid #cbd5e1;
    background: #f8fafc;
    color: #334155;
    font-size: 0.73rem;
    font-weight: 620;
    padding: 0.22rem 0.52rem;
    cursor: pointer;
    text-transform: lowercase;
  }

  .section-chip.loading {
    background: #eff6ff;
    border-color: #bfdbfe;
    color: #1d4ed8;
  }

  .section-chip.error {
    background: #fff1f2;
    border-color: #fecdd3;
    color: #be123c;
  }

  .section-chip.ok {
    background: #f0fdf4;
    border-color: #bbf7d0;
    color: #166534;
  }

  .section-chip.idle {
    background: #f8fafc;
    border-color: #e2e8f0;
    color: #64748b;
  }

  .section-chip:disabled {
    cursor: wait;
    opacity: 0.72;
  }

  .domain-picker {
    min-width: 220px;
    position: relative;
    z-index: 7;
  }

  .domain-picker :global(.svelecte) {
    position: relative;
    z-index: 8;
  }

  .domain-picker :global(.sv_dropdown) {
    z-index: 80 !important;
    pointer-events: auto;
  }

  .domain-picker :global(.svelecte.is-focused .sv_dropdown),
  .domain-picker :global(.svelecte.is-open .sv_dropdown) {
    z-index: 90 !important;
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
    .section-header {
      padding-inline: 1rem;
      flex-direction: column;
      align-items: stretch;
    }

    .domain-status-strip {
      margin-inline: 1rem;
      align-items: stretch;
    }

    .section-status-grid {
      width: 100%;
    }

    .domain-header-controls {
      width: 100%;
      flex-direction: column;
      align-items: stretch;
    }

    .domain-picker {
      width: 100%;
    }
  }
</style>
