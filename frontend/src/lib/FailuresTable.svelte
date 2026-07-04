<script>
  let {
    failures,
    sourceTrustOverrides = {},
    onUpdateSourceTrust = () => {},
    onInspectSource = () => {},
  } = $props()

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

  const preview = $derived(sorted.slice(0, 5))
  const rejectCount = $derived(sorted.reduce((total, row) => total + (row.disposition === 'reject' ? Number(row.count ?? 0) : 0), 0))
  const quarantineCount = $derived(sorted.reduce((total, row) => total + (row.disposition === 'quarantine' ? Number(row.count ?? 0) : 0), 0))

  function fmtDate(ts) {
    if (!ts) return '—'
    return new Date(ts * 1000).toISOString().slice(0, 10)
  }

  function dispositionClass(disp) {
    if (disp === 'reject') return 'reject'
    if (disp === 'quarantine') return 'quarantine'
    return ''
  }

  function trustForSource(sourceIp) {
    if (!sourceIp) {
      return 'unknown'
    }

    const override = sourceTrustOverrides?.[sourceIp]
    return override?.trust ?? 'unknown'
  }

  function trustClass(sourceIp) {
    const trust = trustForSource(sourceIp)
    if (trust === 'known') return 'ok'
    if (trust === 'watchlist') return 'warn'
    if (trust === 'suppressed') return 'neutral'
    return 'bad'
  }

  function trustLabel(sourceIp) {
    const trust = trustForSource(sourceIp)
    if (trust === 'known') return 'Known sender'
    if (trust === 'watchlist') return 'Watchlisted source'
    if (trust === 'suppressed') return 'Suppressed benign source'
    return 'Unknown source'
  }

  function updateTrust(sourceIp, trust) {
    if (!sourceIp) {
      return
    }

    onUpdateSourceTrust(sourceIp, trust)
  }

  function inspectSource(row) {
    if (!row) {
      return
    }

    onInspectSource({
      source_ip: row.source_ip,
      header_from: row.header_from,
      envelope_from: row.envelope_from,
      total_count: row.count,
      fail_count: row.count,
    })
  }
</script>

<section class="table-section">
  <div class="section-head">
    <div>
      <p class="eyebrow">Failures</p>
      <h2>Recent issues worth checking</h2>
      <p class="subcopy">These records failed DMARC alignment. SPF/DKIM may authenticate, but DMARC still fails if domains do not align.</p>
    </div>
    <div class="failure-summary">
      <span>{rejectCount} reject</span>
      <span>{quarantineCount} quarantine</span>
    </div>
  </div>
  {#if sorted.length === 0}
    <p class="empty">No failure records.</p>
  {:else}
    <div class="failure-list">
      {#each preview as row}
        <article class={`failure-card ${dispositionClass(row.disposition)}`}>
          <div class="failure-top">
            <div>
              <h3>{row.source_ip ?? 'Unknown source'}</h3>
              <p>
                {fmtDate(row.date_begin)}
                {#if row.header_from} for {row.header_from}{/if}
                {#if row.override_reason_type} · failure reason: {row.override_reason_type}{/if}
              </p>
            </div>
            <span class="count-pill">{row.count ?? 0}</span>
          </div>

          <div class="failure-meta">
            <span class="badge {dispositionClass(row.disposition)}">{row.disposition ?? '—'}</span>
            <span class="badge {trustClass(row.source_ip)}">{trustLabel(row.source_ip)}</span>
            <span class="badge {row.spf_result === 'pass' ? 'ok' : 'bad'}">SPF auth {row.spf_result ?? '—'}</span>
            <span class="badge {row.spf_alignment === 'pass' ? 'ok' : 'bad'}">SPF aligned {row.spf_alignment ?? '—'}</span>
            <span class="badge {row.dkim_result === 'pass' ? 'ok' : 'bad'}">DKIM auth {row.dkim_result ?? '—'}</span>
            <span class="badge {row.dkim_alignment === 'pass' ? 'ok' : 'bad'}">DKIM aligned {row.dkim_alignment ?? '—'}</span>
          </div>

          <div class="failure-actions">
            <button class="tiny-btn" onclick={() => inspectSource(row)}>Inspect source</button>
            <button class="tiny-btn" onclick={() => updateTrust(row.source_ip, 'known')}>Mark known</button>
            <button class="tiny-btn" onclick={() => updateTrust(row.source_ip, 'watchlist')}>Watchlist</button>
            <button class="tiny-btn" onclick={() => updateTrust(row.source_ip, 'suppressed')}>Suppress benign</button>
            <button class="tiny-btn" onclick={() => updateTrust(row.source_ip, 'unknown')}>Clear</button>
          </div>

          {#if row.override_reason_comment}
            <p class="reason-note">Failure details: {row.override_reason_comment}</p>
          {/if}

          {#if row.envelope_from || row.spf_domain || row.dkim_domain || row.dkim_selector}
            <p class="identity-note">
              {#if row.envelope_from}SPF identity (envelope_from): {row.envelope_from}. {/if}
              {#if row.spf_domain}SPF evaluated domain: {row.spf_domain}. {/if}
              {#if row.dkim_domain}DKIM identity (d=): {row.dkim_domain}. {/if}
              {#if row.dkim_selector}DKIM selector: {row.dkim_selector}.{/if}
            </p>
          {/if}
        </article>
      {/each}
    </div>

    <details class="details-panel">
      <summary>See the full failure log</summary>
      <div class="scroll">
        <table>
          <thead>
            <tr>
              <th>Date</th>
              <th>Source IP</th>
              <th>Count</th>
              <th>Action</th>
              <th>SPF Auth</th>
              <th>SPF Aligned</th>
              <th>DKIM Auth</th>
              <th>DKIM Aligned</th>
              <th>Header From</th>
              <th>Envelope From</th>
              <th>SPF Domain</th>
              <th>DKIM Domain</th>
              <th>DKIM Selector</th>
              <th>Reason</th>
              <th>Manage</th>
            </tr>
          </thead>
          <tbody>
            {#each sorted as row}
              <tr class={dispositionClass(row.disposition)}>
                <td>{fmtDate(row.date_begin)}</td>
                <td>{row.source_ip ?? '—'}</td>
                <td>{row.count ?? '—'}</td>
                <td>
                  <span class="badge {dispositionClass(row.disposition)}">{row.disposition ?? '—'}</span>
                </td>
                <td>
                  <span class="badge {row.spf_result === 'pass' ? 'ok' : 'bad'}">{row.spf_result ?? '—'}</span>
                </td>
                <td>
                  <span class="badge {row.spf_alignment === 'pass' ? 'ok' : 'bad'}">{row.spf_alignment ?? '—'}</span>
                </td>
                <td>
                  <span class="badge {row.dkim_result === 'pass' ? 'ok' : 'bad'}">{row.dkim_result ?? '—'}</span>
                </td>
                <td>
                  <span class="badge {row.dkim_alignment === 'pass' ? 'ok' : 'bad'}">{row.dkim_alignment ?? '—'}</span>
                </td>
                <td>{row.header_from ?? '—'}</td>
                <td>{row.envelope_from ?? '—'}</td>
                <td>{row.spf_domain ?? '—'}</td>
                <td>{row.dkim_domain ?? '—'}</td>
                <td>{row.dkim_selector ?? '—'}</td>
                <td>{row.override_reason_type ?? '—'}</td>
                <td>
                  <div class="manage-actions">
                    <button class="tiny-btn" onclick={() => inspectSource(row)}>Inspect</button>
                    <button class="tiny-btn" onclick={() => updateTrust(row.source_ip, 'known')}>Known</button>
                    <button class="tiny-btn" onclick={() => updateTrust(row.source_ip, 'watchlist')}>Watch</button>
                    <button class="tiny-btn" onclick={() => updateTrust(row.source_ip, 'suppressed')}>Suppress</button>
                    <button class="tiny-btn" onclick={() => updateTrust(row.source_ip, 'unknown')}>Clear</button>
                  </div>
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
    padding: 0 1.5rem 2rem;
  }

  .section-head {
    display: flex;
    align-items: end;
    justify-content: space-between;
    gap: 1rem;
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

  .failure-summary {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }

  .failure-summary span,
  .count-pill {
    display: inline-flex;
    align-items: center;
    padding: 0.35rem 0.6rem;
    border-radius: 999px;
    background: #e2e8f0;
    color: #334155;
    font-weight: 600;
    font-size: 0.8rem;
  }

  .failure-list {
    display: grid;
    gap: 0.85rem;
  }

  .failure-card {
    display: grid;
    gap: 0.8rem;
    padding: 1rem 1.05rem;
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 16px;
    box-shadow: 0 10px 24px rgba(15, 23, 42, 0.05);
  }

  .failure-card.reject {
    background: #fff7f7;
    border-color: #fecaca;
  }

  .failure-card.quarantine {
    background: #fff9f4;
    border-color: #fed7aa;
  }

  .failure-top {
    display: flex;
    align-items: start;
    justify-content: space-between;
    gap: 1rem;
  }

  .failure-top h3 {
    font-size: 1rem;
    color: #0f172a;
  }

  .failure-top p {
    margin-top: 0.15rem;
    color: #64748b;
    font-size: 0.9rem;
  }

  .failure-meta {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }

  .failure-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.34rem;
  }

  .reason-note {
    color: #64748b;
    font-size: 0.88rem;
    line-height: 1.45;
  }

  .identity-note {
    color: #475569;
    font-size: 0.84rem;
    line-height: 1.45;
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

  .badge.warn {
    background: #fef9c3;
    color: #a16207;
  }

  .badge.neutral {
    background: #e2e8f0;
    color: #334155;
  }

  .tiny-btn {
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    background: #f8fafc;
    color: #1e293b;
    cursor: pointer;
    font-size: 0.72rem;
    font-weight: 620;
    padding: 0.2rem 0.44rem;
    white-space: nowrap;
  }

  .tiny-btn:hover {
    background: #e2e8f0;
  }

  .manage-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.26rem;
  }

  .empty {
    color: #94a3b8;
    font-size: 0.9rem;
  }

  @media (max-width: 720px) {
    .table-section {
      padding-inline: 1rem;
    }

    .section-head,
    .failure-top {
      flex-direction: column;
      align-items: stretch;
    }
  }
</style>
