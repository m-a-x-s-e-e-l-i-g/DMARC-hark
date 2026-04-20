<script>
  let { sources } = $props()

  const sorted = $derived(
    sources
      ? [...sources].sort((a, b) => (b.count ?? 0) - (a.count ?? 0))
      : []
  )

  function isSuspicious(row) {
    return (
      (row.disposition && row.disposition !== 'none') ||
      (row.spf_result && row.spf_result !== 'pass') ||
      (row.dkim_result && row.dkim_result !== 'pass')
    )
  }

  const badge = (val, good = 'pass') =>
    val
      ? `<span class="badge ${val === good ? 'ok' : 'bad'}">${val}</span>`
      : '—'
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
            <th>Count</th>
            <th>Disposition</th>
            <th>SPF Result</th>
            <th>DKIM Result</th>
            <th>SPF Align</th>
            <th>DKIM Align</th>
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
              <td>{row.count ?? '—'}</td>
              <td>
                <span class="badge {row.disposition === 'none' ? 'ok' : row.disposition === 'reject' ? 'bad' : 'warn'}">
                  {row.disposition ?? '—'}
                </span>
              </td>
              <td>
                <span class="badge {row.spf_result === 'pass' ? 'ok' : 'bad'}">
                  {row.spf_result ?? '—'}
                </span>
              </td>
              <td>
                <span class="badge {row.dkim_result === 'pass' ? 'ok' : 'bad'}">
                  {row.dkim_result ?? '—'}
                </span>
              </td>
              <td>
                <span class="badge {row.spf_align === 'pass' ? 'ok' : 'bad'}">
                  {row.spf_align ?? '—'}
                </span>
              </td>
              <td>
                <span class="badge {row.dkim_align === 'pass' ? 'ok' : 'bad'}">
                  {row.dkim_align ?? '—'}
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
