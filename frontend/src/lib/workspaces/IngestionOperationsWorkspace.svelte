<script>
  import IngestHistory from '../IngestHistory.svelte'

  let {
    ingestRuns = [],
    lastCompletedIngest = null,
    ingestRunning = false,
    stopRequested = false,
    stopBusy = false,
    resetBusy = false,
    syncButtonLabel = 'Start sync',
    onStartIngest = () => {},
    onStopIngest = () => {},
    onResetDatabase = () => {}
  } = $props()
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
      <button
        onclick={onResetDatabase}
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
  }
</style>
