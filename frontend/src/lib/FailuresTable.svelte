<script>
  let { failures } = $props()

  const sorted = $derived(
    failures
      ? [...failures].sort((a, b) => {
          if (!a.date_begin && !b.date_begin) return 0
          if (!a.date_begin) return 1
          if (!b.date_begin) return -1
          return b.date_begin - a.date_begin
        })
      : []
  )

  function fmtDate(ts) {
    if (!ts) return '—'
    return new Date(ts * 1000).toISOString().slice(0, 10)
  }

  function dispositionClass(disp) {
    if (disp === 'reject') return 'reject'
    if (disp === 'quarantine') return 'quarantine'
    return ''
  }
</script>

<section class="table-section">
  <h2>Failures</h2>
  {#if sorted.length === 0}
    <p class="empty">No failure records.</p>
  {:else}
    <div class="scroll">
      <table>
        <thead>
          <tr>
            <th>Date</th>
            <th>Source IP</th>
            <th>Count</th>
            <th>Disposition</th>
            <th>SPF</th>
            <th>DKIM</th>
            <th>Header From</th>
          </tr>
        </thead>
        <tbody>
          {#each sorted as row}
            <tr class={dispositionClass(row.disposition)}>
              <td>{fmtDate(row.date_begin)}</td>
              <td>{row.source_ip ?? '—'}</td>
              <td>{row.count ?? '—'}</td>
              <td>
                <span class="badge {dispositionClass(row.disposition)}">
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
              <td>{row.header_from ?? '—'}</td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  {/if}
</section>

<style>
  .table-section {
    padding: 0 1.5rem 2rem;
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

  tr.reject td {
    background: #fff1f2;
  }

  tr.reject:hover td {
    background: #ffe4e6;
  }

  tr.quarantine td {
    background: #fff7ed;
  }

  tr.quarantine:hover td {
    background: #ffedd5;
  }

  tr:not(.reject):not(.quarantine):hover td {
    background: #f8fafc;
  }

  .badge {
    display: inline-block;
    padding: 0.15rem 0.5rem;
    border-radius: 4px;
    font-size: 0.75rem;
    font-weight: 500;
    background: #f1f5f9;
    color: #475569;
  }

  .badge.reject {
    background: #fee2e2;
    color: #b91c1c;
  }

  .badge.quarantine {
    background: #ffedd5;
    color: #c2410c;
  }

  .badge.ok {
    background: #dcfce7;
    color: #15803d;
  }

  .badge.bad {
    background: #fee2e2;
    color: #b91c1c;
  }

  .empty {
    color: #94a3b8;
    font-size: 0.9rem;
  }
</style>
