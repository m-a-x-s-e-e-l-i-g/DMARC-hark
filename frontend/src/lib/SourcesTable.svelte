<script>
  let { sources } = $props()

  const sorted = $derived(
    sources
      ? [...sources].sort((a, b) => (b.total_count ?? 0) - (a.total_count ?? 0))
      : []
  )

  function isSuspicious(row) {
    const total = row.total_count ?? 0
    return (
      (row.disposition && row.disposition !== 'none') ||
      (row.spf_pass ?? total) < total ||
      (row.dkim_pass ?? total) < total
    )
  }

  function dispositionClass(disp) {
    if (disp === 'reject') return 'bad'
    if (disp === 'quarantine') return 'warn'
    return 'ok'
  }

  function passBadgeClass(passes, total) {
    if (!total) return ''
    return passes >= total ? 'ok' : 'bad'
  }
</script>

<section class="table-section">
  <h2>Sources</h2>
  {#if sorted.length === 0}
    <p class="empty">No source data.</p>
  {:else}
    <div class="scroll">
      <table>
        <thead>
          <tr>
            <th>IP Address</th>
            <th>Header From</th>
            <th>Count</th>
            <th>Disposition</th>
            <th>SPF Passes</th>
            <th>DKIM Passes</th>
          </tr>
        </thead>
        <tbody>
          {#each sorted as row}
            <tr class={isSuspicious(row) ? 'suspicious' : ''}>
              <td>
                {row.source_ip ?? '—'}
                {#if isSuspicious(row)}
                  <span class="warn-badge">⚠️ Suspicious</span>
                {/if}
              </td>
              <td>{row.header_from ?? '—'}</td>
              <td>{row.total_count ?? '—'}</td>
              <td>
                <span class="badge {dispositionClass(row.disposition)}">
                  {row.disposition ?? '—'}
                </span>
              </td>
              <td>
                <span class="badge {passBadgeClass(row.spf_pass, row.total_count)}">
                  {row.spf_pass ?? 0} / {row.total_count ?? 0}
                </span>
              </td>
              <td>
                <span class="badge {passBadgeClass(row.dkim_pass, row.total_count)}">
                  {row.dkim_pass ?? 0} / {row.total_count ?? 0}
                </span>
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  {/if}
</section>

<style>
  .table-section {
    padding: 0 1.5rem 1.5rem;
  }

  h2 {
    font-size: 1rem;
    font-weight: 600;
    color: #1e293b;
    margin: 0 0 0.75rem;
  }

  .scroll {
    overflow-x: auto;
    border-radius: 8px;
    border: 1px solid #e2e8f0;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.06);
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
    font-size: 0.7rem;
    margin-left: 0.4rem;
    color: #d97706;
    font-weight: 500;
  }

  .empty {
    color: #94a3b8;
    font-size: 0.9rem;
  }
</style>
