<script>
  let { overview = null, selectedDomain = '', onSelectDomain = () => {} } = $props()

  const totals = $derived(overview?.totals ?? {})
  const domains = $derived(Array.isArray(overview?.domains) ? overview.domains : [])

  function formatPercent(value) {
    return `${Number(value ?? 0).toFixed(1)}%`
  }

  function formatCount(value) {
    return Number(value ?? 0).toLocaleString()
  }

  function statusClass(status) {
    if (status === 'critical') return 'critical'
    if (status === 'watch') return 'watch'
    if (status === 'healthy') return 'healthy'
    return 'no-data'
  }

  function statusLabel(status) {
    if (status === 'critical') return 'Critical'
    if (status === 'watch') return 'Watch'
    if (status === 'healthy') return 'Healthy'
    return 'No data'
  }

  function formatPolicy(policy) {
    const mode = policy?.policy_p ?? 'none'
    const pct = policy?.policy_pct

    if (pct == null) {
      return mode
    }

    return `${mode} (${pct}%)`
  }

  function formatLatestWindow(latestReport) {
    if (!latestReport) {
      return 'No report window'
    }

    const dateEnd = Number(latestReport.date_end)
    const dateBegin = Number(latestReport.date_begin)
    const candidate = Number.isFinite(dateEnd) && dateEnd > 0 ? dateEnd : dateBegin
    if (!Number.isFinite(candidate) || candidate <= 0) {
      return 'No report window'
    }

    return new Date(candidate * 1000).toLocaleDateString(undefined, {
      year: 'numeric',
      month: 'short',
      day: 'numeric'
    })
  }

  function selectDomain(domain) {
    if (!domain) {
      return
    }

    onSelectDomain(domain)
  }
</script>

<section class="overview-panel">
  <div class="panel-head">
    <div>
      <p class="eyebrow">General overview</p>
      <h2>Cross-domain DMARC health</h2>
      <p class="subcopy">Use this to spot domains that need attention before diving into domain-specific details.</p>
    </div>
  </div>

  {#if domains.length === 0}
    <p class="empty">No domains available yet. Start a mailbox sync to build a global overview.</p>
  {:else}
    <div class="kpi-grid">
      <article class="kpi-card">
        <p>Domains monitored</p>
        <strong>{formatCount(totals.domain_count)}</strong>
      </article>
      <article class="kpi-card">
        <p>Total messages</p>
        <strong>{formatCount(totals.total_count)}</strong>
      </article>
      <article class="kpi-card danger-kpi">
        <p>Global fail rate</p>
        <strong>{formatPercent(totals.fail_rate)}</strong>
      </article>
      <article class="kpi-card warn-kpi">
        <p>Critical domains</p>
        <strong>{formatCount(totals.critical_domains)}</strong>
      </article>
      <article class="kpi-card warn-kpi">
        <p>Watch domains</p>
        <strong>{formatCount(totals.watch_domains)}</strong>
      </article>
    </div>

    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Domain</th>
            <th>Status</th>
            <th>DMARC</th>
            <th>Policy</th>
            <th>Risky sources</th>
            <th>Latest report</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {#each domains as row}
            <tr class:selected-row={row.domain === selectedDomain}>
              <td class="domain-cell">{row.domain}</td>
              <td>
                <span class={`status-badge ${statusClass(row.status)}`}>
                  {statusLabel(row.status)}
                </span>
              </td>
              <td>
                <div class="metric-stack">
                  <span>{formatPercent(row.pass_rate)} pass</span>
                  <span>{formatPercent(row.fail_rate)} fail</span>
                </div>
              </td>
              <td>{formatPolicy(row.policy)}</td>
              <td>{formatCount(row.failing_source_count)}</td>
              <td>{formatLatestWindow(row.latest_report)}</td>
              <td class="action-cell">
                <button class="open-btn" onclick={() => selectDomain(row.domain)}>
                  {row.domain === selectedDomain ? 'Viewing' : 'Open'}
                </button>
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  {/if}
</section>

<style>
  .overview-panel {
    margin: 1.25rem 1.5rem 0;
    padding: 1.05rem;
    border-radius: 16px;
    border: 1px solid #dbeafe;
    background: linear-gradient(180deg, #f8fbff 0%, #ffffff 64%);
    box-shadow: 0 16px 36px rgba(15, 23, 42, 0.08);
  }

  .panel-head {
    margin-bottom: 0.85rem;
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
    font-size: 1.1rem;
    line-height: 1.15;
    color: #0f172a;
  }

  .subcopy {
    margin-top: 0.35rem;
    color: #475569;
    font-size: 0.92rem;
  }

  .empty {
    color: #64748b;
    font-size: 0.92rem;
    padding: 0.2rem 0.05rem;
  }

  .kpi-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 0.7rem;
    margin-bottom: 0.9rem;
  }

  .kpi-card {
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 12px;
    padding: 0.7rem 0.8rem;
    display: grid;
    gap: 0.25rem;
  }

  .kpi-card p {
    font-size: 0.74rem;
    letter-spacing: 0.05em;
    text-transform: uppercase;
    color: #64748b;
    font-weight: 700;
  }

  .kpi-card strong {
    font-size: 1.5rem;
    line-height: 1;
    color: #0f172a;
  }

  .danger-kpi strong {
    color: #b91c1c;
  }

  .warn-kpi strong {
    color: #b45309;
  }

  .table-wrap {
    overflow-x: auto;
    border: 1px solid #e2e8f0;
    border-radius: 12px;
    background: #fff;
  }

  table {
    width: 100%;
    min-width: 740px;
    border-collapse: collapse;
  }

  th,
  td {
    text-align: left;
    padding: 0.72rem 0.68rem;
    border-top: 1px solid #e2e8f0;
    vertical-align: middle;
    font-size: 0.88rem;
    color: #1e293b;
  }

  thead th {
    border-top: none;
    font-size: 0.73rem;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: #475569;
  }

  .domain-cell {
    font-weight: 600;
    color: #0f172a;
  }

  .selected-row {
    background: #eff6ff;
  }

  .status-badge {
    display: inline-flex;
    align-items: center;
    border-radius: 999px;
    padding: 0.2rem 0.52rem;
    font-size: 0.75rem;
    font-weight: 700;
    letter-spacing: 0.02em;
  }

  .status-badge.critical {
    background: #fee2e2;
    color: #b91c1c;
  }

  .status-badge.watch {
    background: #fef3c7;
    color: #b45309;
  }

  .status-badge.healthy {
    background: #dcfce7;
    color: #166534;
  }

  .status-badge.no-data {
    background: #e2e8f0;
    color: #334155;
  }

  .metric-stack {
    display: grid;
    gap: 0.08rem;
    font-variant-numeric: tabular-nums;
  }

  .action-cell {
    text-align: right;
  }

  .open-btn {
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 0.28rem 0.6rem;
    background: #f8fafc;
    color: #1e293b;
    font-size: 0.8rem;
    font-weight: 600;
    cursor: pointer;
    transition: background 0.14s ease, border-color 0.14s ease;
  }

  .open-btn:hover {
    background: #e2e8f0;
    border-color: #94a3b8;
  }

  @media (max-width: 720px) {
    .overview-panel {
      margin-inline: 1rem;
      padding: 0.9rem;
    }
  }
</style>