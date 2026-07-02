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
