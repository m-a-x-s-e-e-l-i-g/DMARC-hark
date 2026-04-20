<script>
  let { sources } = $props()

  const sorted = $derived(
    sources
      ? [...sources].sort((a, b) => (b.total_count ?? 0) - (a.total_count ?? 0))
      : []
  )

  const topSources = $derived(sorted.slice(0, 5))

  function isSuspicious(row) {
    return (row.fail_count ?? 0) > 0 || (row.reject_count ?? 0) > 0 || (row.quarantine_count ?? 0) > 0
  }

  function actionClass(row) {
    if ((row.reject_count ?? 0) > 0) return 'bad'
    if ((row.quarantine_count ?? 0) > 0) return 'warn'
    return 'ok'
  }

  function actionLabel(row) {
    if ((row.reject_count ?? 0) > 0) return 'Rejecting some mail'
    if ((row.quarantine_count ?? 0) > 0) return 'Quarantining some mail'
    if ((row.fail_count ?? 0) > 0) return 'Failing but monitor only'
    return 'Passing cleanly'
  }

  function passBadgeClass(passes, total) {
    if (!total) return ''
    return passes >= total ? 'ok' : 'bad'
  }
</script>

<section class="table-section">
  <div class="section-head">
    <div>
      <p class="eyebrow">Sources</p>
      <h2>Who is sending the most mail</h2>
      <p class="subcopy">Start here before opening the full source table.</p>
    </div>
  </div>
  {#if sorted.length === 0}
    <p class="empty">No source data.</p>
  {:else}
    <div class="source-list">
      {#each topSources as row}
        <article class:suspicious-card={isSuspicious(row)} class="source-card">
          <div class="source-main">
            <div>
              <h3>{row.source_ip ?? 'Unknown source'}</h3>
              <p>{row.header_from ?? row.envelope_from ?? 'No sender domain shown'}</p>
            </div>
            <strong>{row.total_count ?? 0}</strong>
          </div>

          <div class="source-meta">
            <span class="badge {actionClass(row)}">{actionLabel(row)}</span>
            <span class="badge {passBadgeClass(row.pass_count, row.total_count)}">DMARC {row.pass_count ?? 0}/{row.total_count ?? 0}</span>
            <span class="badge {passBadgeClass(row.spf_aligned_count, row.total_count)}">SPF aligned {row.spf_aligned_count ?? 0}/{row.total_count ?? 0}</span>
            <span class="badge {passBadgeClass(row.dkim_aligned_count, row.total_count)}">DKIM aligned {row.dkim_aligned_count ?? 0}/{row.total_count ?? 0}</span>
            {#if isSuspicious(row)}
              <span class="warn-badge">Needs review</span>
            {/if}
          </div>
        </article>
      {/each}
    </div>

    <details class="details-panel">
      <summary>See all source details</summary>
      <div class="scroll">
        <table>
          <thead>
            <tr>
              <th>IP Address</th>
              <th>Sending Domain</th>
              <th>Count</th>
              <th>Action</th>
              <th>DMARC Passes</th>
              <th>SPF Aligned</th>
              <th>DKIM Aligned</th>
            </tr>
          </thead>
          <tbody>
            {#each sorted as row}
              <tr class={isSuspicious(row) ? 'suspicious' : ''}>
                <td>
                  {row.source_ip ?? '—'}
                  {#if isSuspicious(row)}
                    <span class="warn-badge">Needs review</span>
                  {/if}
                </td>
                <td>{row.header_from ?? row.envelope_from ?? '—'}</td>
                <td>{row.total_count ?? '—'}</td>
                <td>
                  <span class="badge {actionClass(row)}">{actionLabel(row)}</span>
                </td>
                <td>
                  <span class="badge {passBadgeClass(row.pass_count, row.total_count)}">{row.pass_count ?? 0} / {row.total_count ?? 0}</span>
                </td>
                <td>
                  <span class="badge {passBadgeClass(row.spf_aligned_count, row.total_count)}">{row.spf_aligned_count ?? 0} / {row.total_count ?? 0}</span>
                </td>
                <td>
                  <span class="badge {passBadgeClass(row.dkim_aligned_count, row.total_count)}">{row.dkim_aligned_count ?? 0} / {row.total_count ?? 0}</span>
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
  .table-section {
    padding: 0 1.5rem 1.5rem;
  }

  .section-head {
    margin-bottom: 0.85rem;
  }

  .eyebrow {
    font-size: 0.74rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #64748b;
  }

  h2 {
    font-size: 1.15rem;
    font-weight: 700;
    color: #1e293b;
    margin-top: 0.18rem;
  }

  .subcopy {
    margin-top: 0.2rem;
    color: #64748b;
    font-size: 0.92rem;
  }

  .source-list {
    display: grid;
    gap: 0.85rem;
  }

  .source-card {
    display: grid;
    gap: 0.8rem;
    padding: 1rem 1.05rem;
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 16px;
    box-shadow: 0 10px 24px rgba(15, 23, 42, 0.05);
  }

  .suspicious-card {
    background: #fffdf7;
    border-color: #f4d7a3;
  }

  .source-main {
    display: flex;
    align-items: start;
    justify-content: space-between;
    gap: 1rem;
  }

  .source-main h3 {
    font-size: 1rem;
    color: #0f172a;
  }

  .source-main p {
    margin-top: 0.15rem;
    color: #64748b;
    font-size: 0.9rem;
  }

  .source-main strong {
    font-size: 1.5rem;
    line-height: 1;
    color: #0f172a;
  }

  .source-meta {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }

  .details-panel {
    margin-top: 0.95rem;
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 16px;
    overflow: hidden;
    box-shadow: 0 10px 24px rgba(15, 23, 42, 0.05);
  }

  .details-panel summary {
    cursor: pointer;
    list-style: none;
    padding: 0.95rem 1.05rem;
    font-weight: 600;
    color: #1e293b;
  }

  .details-panel summary::-webkit-details-marker {
    display: none;
  }

  .scroll {
    overflow-x: auto;
    border-top: 1px solid #e2e8f0;
  }

  table {
    width: 100%;
    border-collapse: collapse;
    background: #fff;
    font-size: 0.85rem;
  }

  th {
    background: #f8fafc;
    color: #64748b;
    font-size: 0.75rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    padding: 0.65rem 0.9rem;
    text-align: left;
    border-bottom: 1px solid #e2e8f0;
  }

  td {
    padding: 0.6rem 0.9rem;
    border-bottom: 1px solid #f1f5f9;
    color: #334155;
    white-space: nowrap;
  }

  tr:last-child td {
    border-bottom: none;
  }

  tr.suspicious td {
    background: #fffbeb;
  }

  tr.suspicious:hover td {
    background: #fef3c7;
  }

  tr:not(.suspicious):hover td {
    background: #f8fafc;
  }

  .badge {
    display: inline-block;
    padding: 0.15rem 0.5rem;
    border-radius: 4px;
    font-size: 0.75rem;
    font-weight: 500;
  }

  .badge.ok {
    background: #dcfce7;
    color: #15803d;
  }

  .badge.bad {
    background: #fee2e2;
    color: #b91c1c;
  }

  .badge.warn {
    background: #fef9c3;
    color: #a16207;
  }

  .warn-badge {
    display: inline-block;
    font-size: 0.72rem;
    color: #d97706;
    font-weight: 700;
  }

  .empty {
    color: #94a3b8;
    font-size: 0.9rem;
  }

  @media (max-width: 720px) {
    .table-section {
      padding-inline: 1rem;
    }

    .source-main {
      flex-direction: column;
    }
  }
</style>
