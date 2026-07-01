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
    onSelectDomain = () => {},
    onBackToOverview = () => {}
  } = $props()

  let domainValue = $state('')

  $effect(() => {
    if (domainValue !== selectedDomain) {
      domainValue = selectedDomain
    }
  })

  $effect(() => {
    if (domainValue && domainValue !== selectedDomain) {
      onSelectDomain(domainValue)
    }
  })
</script>

<section class="workspace-panel">
  <div class="section-header domain-header">
    <div>
      <p class="section-eyebrow">Domain view</p>
      <h1>Investigate a single domain</h1>
      <p class="section-copy">Choose a domain, then inspect authentication, policy impact, sources, and failure details.</p>
    </div>

    <div class="domain-header-controls">
      {#if domains.length > 0}
        <div class="domain-picker">
          <Svelecte
            options={domains}
            bind:value={domainValue}
            class="domain-select"
            placeholder="Search domain"
            searchable={true}
            clearable={false}
          />
        </div>
      {/if}
      <button class="action-btn secondary-btn" onclick={onBackToOverview}>
        Back to fleet overview
      </button>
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
  }

  .domain-picker {
    min-width: 220px;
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
