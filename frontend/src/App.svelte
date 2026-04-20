<script>
  import { onMount } from 'svelte'
  import { getDomains, getDomainSummary, getDomainSources, getDomainFailures,
           getDomainTrend, triggerIngest } from './lib/api.js'
  import SummaryCards from './lib/SummaryCards.svelte'
  import Charts from './lib/Charts.svelte'
  import SourcesTable from './lib/SourcesTable.svelte'
  import FailuresTable from './lib/FailuresTable.svelte'

  let domains = $state([])
  let selectedDomain = $state('')
  let summary = $state(null)
  let sources = $state([])
  let failures = $state([])
  let trend = $state([])
  let loading = $state(false)
  let error = $state(null)
  let ingestStatus = $state(null)

  onMount(async () => {
    try {
      const data = await getDomains()
      domains = (Array.isArray(data) ? data : data.domains ?? []).map((d) =>
        typeof d === 'string' ? d : d.domain
      )
      if (domains.length > 0) {
        selectedDomain = domains[0]
      }
    } catch (e) {
      error = `Failed to load domains: ${e.message}`
    }
  })

  $effect(() => {
    if (!selectedDomain) return
    loadDomainData(selectedDomain)
  })

  async function loadDomainData(domain) {
    loading = true
    error = null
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
      error = `Failed to load data: ${e.message}`
    } finally {
      loading = false
    }
  }

  async function handleIngest() {
    ingestStatus = 'Running…'
    try {
      const res = await triggerIngest()
      ingestStatus = res.message ?? 'Ingest complete'
      if (selectedDomain) await loadDomainData(selectedDomain)
    } catch (e) {
      ingestStatus = `Ingest failed: ${e.message}`
    }
    setTimeout(() => { ingestStatus = null }, 4000)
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
        <select bind:value={selectedDomain}>
          {#each domains as d}
            <option value={d}>{d}</option>
          {/each}
        </select>
      {/if}
      <button onclick={handleIngest} class="ingest-btn">Ingest</button>
    </div>
  </header>

  {#if ingestStatus}
    <div class="toast">{ingestStatus}</div>
  {/if}

  {#if error}
    <div class="error-banner">{error}</div>
  {/if}

  {#if loading}
    <div class="loading">Loading…</div>
  {:else if selectedDomain}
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

  select {
    padding: 0.4rem 0.75rem;
    border-radius: 6px;
    border: 1px solid #475569;
    background: #334155;
    color: #fff;
    font-size: 0.9rem;
    cursor: pointer;
    outline: none;
    min-width: 180px;
  }

  select:focus {
    border-color: #94a3b8;
  }

  .ingest-btn {
    padding: 0.4rem 1rem;
    border-radius: 6px;
    border: none;
    background: #3b82f6;
    color: #fff;
    font-size: 0.9rem;
    font-weight: 500;
    cursor: pointer;
    transition: background 0.15s;
  }

  .ingest-btn:hover {
    background: #2563eb;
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

  /* Section spacing above cards */
  :global(.cards) {
    margin-top: 1.25rem;
  }
</style>
