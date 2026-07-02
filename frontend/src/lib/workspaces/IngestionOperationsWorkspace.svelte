<script>
  import IngestHistory from '../IngestHistory.svelte'

  let {
    ingestRuns = [],
    lastCompletedIngest = null,
    ingestRunning = false,
    ingestStorage = null,
    ingestStorageLoading = false,
    ingestStorageError = null,
    stopRequested = false,
    stopBusy = false,
    syncButtonLabel = 'Start sync',
    onStartIngest = () => {},
    onStopIngest = () => {},
    onRefreshStorage = () => {}
  } = $props()

  function formatCount(value) {
    if (value == null) {
      return null
    }

    return Number(value).toLocaleString()
  }
</script>

<section class="workspace-panel">
  <div class="section-header">
    <div>
      <p class="section-eyebrow">Operations</p>
      <h1>Mailbox ingestion controls</h1>
      <p class="section-copy">Run sync jobs, inspect recent runs, and maintain ingest state without mixing with domain analysis.</p>
    </div>

    <div class="action-group">
      <button
        onclick={onStartIngest}
        class="action-btn primary-btn"
        disabled={ingestRunning}
        aria-busy={ingestRunning && !stopRequested}
      >
        {#if ingestRunning && !stopRequested}
          <span class="button-spinner" aria-hidden="true"></span>
        {/if}
        {syncButtonLabel}
      </button>
      <button
        onclick={onStopIngest}
        class="action-btn secondary-btn"
        disabled={!ingestRunning || stopBusy}
        aria-busy={stopBusy}
      >
        {#if stopBusy}
          <span class="button-spinner subtle-spinner" aria-hidden="true"></span>
        {/if}
        {stopRequested ? 'Stopping...' : 'Stop sync'}
      </button>
    </div>
  </div>

  <section class="storage-panel" aria-label="Storage metrics">
    <div class="storage-header">
      <div>
        <p class="storage-eyebrow">Capacity</p>
        <p class="storage-copy">Quick view of current ClickHouse and mailbox footprint.</p>
      </div>
      <button
        onclick={onRefreshStorage}
        class="action-btn secondary-btn"
        disabled={ingestStorageLoading}
        aria-busy={ingestStorageLoading}
      >
        {ingestStorageLoading ? 'Refreshing sizes...' : 'Refresh sizes'}
      </button>
    </div>

    <div class="storage-grid">
      <article class="storage-card">
        <p>Total database size</p>
        <strong>{ingestStorage?.database_size_human ?? '—'}</strong>
      </article>
      <article class="storage-card">
        <p>Total inbox size</p>
        <strong>{ingestStorage?.inbox_size_human ?? '—'}</strong>
        {#if formatCount(ingestStorage?.inbox_message_count)}
          <small>
            {formatCount(ingestStorage?.inbox_message_count)} message(s) in {ingestStorage?.inbox_folder ?? 'INBOX'}
          </small>
        {/if}
      </article>
    </div>

    {#if ingestStorageError}
      <p class="storage-error">{ingestStorageError}</p>
    {:else if ingestStorage?.inbox_error}
      <p class="storage-error">Inbox sizing failed: {ingestStorage.inbox_error}</p>
    {/if}
  </section>

  <IngestHistory
    runs={ingestRuns}
    lastCompletedRun={lastCompletedIngest}
    {ingestRunning}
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

  .action-group {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    flex-wrap: wrap;
  }

  .storage-panel {
    margin: 0 1.5rem;
    border: 1px solid #dbe7f3;
    border-radius: 14px;
    background: #ffffff;
    padding: 0.85rem;
    display: grid;
    gap: 0.7rem;
  }

  .storage-header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 0.8rem;
  }

  .storage-eyebrow {
    font-size: 0.68rem;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    font-weight: 700;
    color: #64748b;
  }

  .storage-copy {
    margin-top: 0.2rem;
    font-size: 0.8rem;
    color: #64748b;
  }

  .storage-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 0.6rem;
  }

  .storage-card {
    border: 1px solid #e2e8f0;
    border-radius: 12px;
    background: #f8fafc;
    padding: 0.7rem;
    display: grid;
    gap: 0.25rem;
  }

  .storage-card p {
    font-size: 0.73rem;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: #64748b;
    font-weight: 700;
  }

  .storage-card strong {
    font-size: 1.25rem;
    line-height: 1.1;
    color: #0f172a;
  }

  .storage-card small {
    color: #475569;
    font-size: 0.78rem;
  }

  .storage-error {
    color: #b91c1c;
    font-size: 0.82rem;
  }

  @media (max-width: 720px) {
    .section-header {
      padding-inline: 1rem;
      flex-direction: column;
      align-items: stretch;
    }

    .action-group {
      width: 100%;
      flex-direction: column;
      align-items: stretch;
    }

    .storage-panel {
      margin-inline: 1rem;
    }

    .storage-header {
      flex-direction: column;
      align-items: stretch;
    }
  }
</style>
