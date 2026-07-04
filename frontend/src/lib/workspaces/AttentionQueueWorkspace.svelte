<script>
  import AttentionQueuePanel from '../AttentionQueuePanel.svelte'

  let {
    overview = { totals: {}, domains: [] },
    loading = false,
    error = null,
    lastUpdatedAt = null,
    staleAfterMs = 3 * 60 * 1000,
    selectedDomain = '',
    dateRange = null,
    onRetryOverview = () => {},
    onSelectDomain = () => {}
  } = $props()

  const domains = $derived(Array.isArray(overview?.domains) ? overview.domains : [])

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
</script>

<section class="workspace-panel">
  <div class="section-header">
    <div>
      <p class="section-eyebrow">Queue view</p>
      <h1>Needs attention now</h1>
      <p class="section-copy">
        Work through the highest-risk domains first using policy exposure, fail pressure, and risky source signals.
      </p>
      {#if dateRange?.label}
        <p class="range-note">Window: {dateRange.label}</p>
      {/if}
    </div>

    <div class="status-row">
      <span class={`refresh-chip ${isStale(lastUpdatedAt) ? 'stale' : 'fresh'}`}>
        {loading && !lastUpdatedAt ? 'Loading queue...' : formatRefreshAge(lastUpdatedAt)}
      </span>
      <button class="retry-btn" onclick={onRetryOverview} disabled={loading}>
        {loading ? 'Refreshing...' : 'Retry'}
      </button>
    </div>
  </div>

  {#if error}
    <p class="queue-error">{error}</p>
  {/if}

  {#if loading && domains.length === 0}
    <div class="workspace-loading">Loading queue data...</div>
  {/if}

  <AttentionQueuePanel
    {overview}
    {selectedDomain}
    {dateRange}
    onSelectDomain={(domain, handoff) => onSelectDomain(domain, handoff)}
  />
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

  .range-note {
    margin-top: 0.32rem;
    color: #0369a1;
    font-size: 0.8rem;
    font-weight: 620;
  }

  .status-row {
    display: flex;
    align-items: center;
    gap: 0.45rem;
  }

  .refresh-chip {
    font-size: 0.73rem;
    border-radius: 999px;
    padding: 0.24rem 0.52rem;
    border: 1px solid transparent;
    font-weight: 620;
    white-space: nowrap;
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

  .retry-btn {
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 0.27rem 0.56rem;
    background: #f8fafc;
    color: #1e293b;
    font-size: 0.78rem;
    font-weight: 620;
    cursor: pointer;
  }

  .retry-btn:disabled {
    cursor: wait;
    color: #94a3b8;
  }

  .queue-error {
    margin: 0 1.5rem;
    border: 1px solid #fecaca;
    border-radius: 10px;
    background: #fff1f2;
    color: #b91c1c;
    padding: 0.55rem 0.65rem;
    font-size: 0.82rem;
  }

  .workspace-loading {
    margin: 0 1.5rem;
    border: 1px dashed #cbd5e1;
    border-radius: 12px;
    background: #f8fafc;
    color: #475569;
    font-size: 0.86rem;
    padding: 1rem 0.9rem;
    text-align: center;
  }

  @media (max-width: 720px) {
    .section-header {
      padding-inline: 1rem;
      flex-direction: column;
      align-items: stretch;
    }

    .status-row {
      justify-content: space-between;
      width: 100%;
    }

    .queue-error,
    .workspace-loading {
      margin-inline: 1rem;
    }
  }
</style>
