<script>
  let { runs = [], lastCompletedRun = null, ingestRunning = false } = $props()

  const statusLabels = {
    running: 'Running',
    completed: 'Completed',
    completed_with_errors: 'Completed with errors',
    cancelled: 'Stopped',
    failed: 'Failed'
  }

  function parseTimestamp(value) {
    if (!value) return null
    return new Date(value.includes('T') ? value : `${value.replace(' ', 'T')}Z`)
  }

  function formatTimestamp(value) {
    const date = parseTimestamp(value)
    if (!date || Number.isNaN(date.getTime())) return '—'

    return new Intl.DateTimeFormat(undefined, {
      dateStyle: 'medium',
      timeStyle: 'short'
    }).format(date)
  }

  function formatRunSummary(run) {
    if (!run) return '—'

    return `${run.fetched ?? 0} fetched, ${run.imported ?? 0} imported, ${run.skipped ?? 0} skipped, ${run.errors ?? 0} errors`
  }

  function formatStatus(status) {
    return statusLabels[status] ?? status ?? 'Unknown'
  }

  function statusClass(status) {
    return status?.replace(/_/g, '-') ?? 'unknown'
  }
</script>

<section class="ingest-panel">
  <div class="panel-header">
    <div>
      <p class="eyebrow">Mailbox sync</p>
      <h2>Ingest runs</h2>
      <p class="subcopy">
        {#if ingestRunning}
          A mailbox sync is active now. New results will appear automatically.
        {:else if lastCompletedRun}
          Last finished: {formatTimestamp(lastCompletedRun.finished_at)}
        {:else}
          No ingest runs recorded yet.
        {/if}
      </p>
    </div>

    <div class:live-pill={ingestRunning} class="status-pill idle-pill">
      {#if ingestRunning}
        <span class="pulse" aria-hidden="true"></span>
      {/if}
      {ingestRunning ? 'Running now' : 'Idle'}
    </div>
  </div>

  {#if runs.length > 0}
    <details class="details-panel">
      <summary>See recent sync details</summary>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Status</th>
              <th>Started</th>
              <th>Finished</th>
              <th>Folder</th>
              <th>Results</th>
            </tr>
          </thead>
          <tbody>
            {#each runs as run}
              <tr>
                <td>
                  <span class={`run-status ${statusClass(run.status)}`}>
                    {formatStatus(run.status)}
                  </span>
                </td>
                <td>{formatTimestamp(run.started_at)}</td>
                <td>{formatTimestamp(run.finished_at)}</td>
                <td>{run.imap_folder || 'INBOX'}</td>
                <td>
                  <div class="results-cell">{formatRunSummary(run)}</div>
                  {#if run.error_message}
                    <div class="error-text">{run.error_message}</div>
                  {/if}
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    </details>
  {/if}
</section>

<style>
  .ingest-panel {
    margin: 1.25rem 1.5rem 0;
    padding: 1rem 1.1rem;
    border-radius: 16px;
    background: #ffffff;
    box-shadow: 0 14px 35px rgba(15, 23, 42, 0.08);
  }

  .panel-header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 1rem;
    margin-bottom: 0.9rem;
  }

  .eyebrow {
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #64748b;
    margin-bottom: 0.2rem;
  }

  h2 {
    font-size: 1.05rem;
    line-height: 1.2;
    color: #0f172a;
  }

  .subcopy {
    margin-top: 0.35rem;
    color: #475569;
    font-size: 0.92rem;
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
    background: #e2e8f0;
    color: #334155;
  }

  .live-pill {
    background: #dbeafe;
    color: #1d4ed8;
  }

  .pulse {
    width: 0.55rem;
    height: 0.55rem;
    border-radius: 999px;
    background: currentColor;
    animation: pulse 1.1s ease-in-out infinite;
  }

  .table-wrap {
    overflow-x: auto;
  }

  .details-panel {
    border-top: 1px solid #e2e8f0;
    margin-top: 0.25rem;
  }

  .details-panel summary {
    cursor: pointer;
    list-style: none;
    padding: 0.9rem 0.15rem 0.8rem;
    font-weight: 600;
    color: #1e293b;
  }

  .details-panel summary::-webkit-details-marker {
    display: none;
  }

  table {
    width: 100%;
    border-collapse: collapse;
    min-width: 720px;
  }

  th,
  td {
    text-align: left;
    padding: 0.75rem 0.6rem;
    border-top: 1px solid #e2e8f0;
    vertical-align: top;
    font-size: 0.9rem;
  }

  th {
    color: #475569;
    font-size: 0.78rem;
    text-transform: uppercase;
    letter-spacing: 0.06em;
  }

  .run-status {
    display: inline-flex;
    align-items: center;
    padding: 0.28rem 0.55rem;
    border-radius: 999px;
    font-size: 0.78rem;
    font-weight: 700;
    background: #e2e8f0;
    color: #334155;
  }

  .run-status.running {
    background: #dbeafe;
    color: #1d4ed8;
  }

  .run-status.completed {
    background: #dcfce7;
    color: #166534;
  }

  .run-status.completed-with-errors {
    background: #fef3c7;
    color: #b45309;
  }

  .run-status.failed {
    background: #fee2e2;
    color: #b91c1c;
  }

  .run-status.cancelled {
    background: #e0f2fe;
    color: #0369a1;
  }

  .results-cell {
    color: #1e293b;
  }

  .error-text {
    margin-top: 0.3rem;
    color: #b91c1c;
    font-size: 0.82rem;
  }

  @keyframes pulse {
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

  @media (max-width: 720px) {
    .ingest-panel {
      margin-inline: 1rem;
      padding: 0.9rem;
    }

    .panel-header {
      flex-direction: column;
      align-items: stretch;
    }

    .status-pill {
      width: fit-content;
    }
  }
</style>