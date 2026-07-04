<script>
  import { extractLatestReportTimestamp, isTimestampInDateRange } from './dateRange.js'

  let {
    overview = null,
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

  const filteredDomains = $derived.by(() => {
    if (!Array.isArray(domains) || domains.length === 0) {
      return []
    }

    if (!dateRange || !dateRange.valid) {
      return domains
    }

    return domains.filter((row) => {
      const latestTimestamp = extractLatestReportTimestamp(row.latest_report)
      return latestTimestamp ? isTimestampInDateRange(latestTimestamp, dateRange) : false
    })
  })

  const displayTotals = $derived.by(() => {
    const bucket = {
      domain_count: filteredDomains.length,
      total_count: 0,
      pass_count: 0,
      fail_count: 0,
      protected_count: 0,
      critical_domains: 0,
      watch_domains: 0,
      healthy_domains: 0,
      no_data_domains: 0,
      fail_rate: 0,
      pass_rate: 0,
      protected_rate: 0,
      failing_source_count: 0,
    }

    for (const row of filteredDomains) {
      bucket.total_count += Number(row.total_count ?? 0)
      bucket.pass_count += Number(row.pass_count ?? 0)
      bucket.fail_count += Number(row.fail_count ?? 0)
      bucket.protected_count += Number(row.protected_count ?? 0)
      bucket.failing_source_count += Number(row.failing_source_count ?? 0)

      if (row.status === 'critical') {
        bucket.critical_domains += 1
      } else if (row.status === 'watch') {
        bucket.watch_domains += 1
      } else if (row.status === 'healthy') {
        bucket.healthy_domains += 1
      } else {
        bucket.no_data_domains += 1
      }
    }

    if (bucket.total_count > 0) {
      bucket.fail_rate = (bucket.fail_count / bucket.total_count) * 100
      bucket.pass_rate = (bucket.pass_count / bucket.total_count) * 100
      bucket.protected_rate = (bucket.protected_count / bucket.total_count) * 100
    }

    return bucket
  })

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

  function toFiniteNumber(value, fallback = 0) {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : fallback
  }

  function deriveHandoff(row) {
    const failRate = toFiniteNumber(row?.fail_rate)
    const failCount = toFiniteNumber(row?.fail_count)
    const riskySources = toFiniteNumber(row?.failing_source_count)
    const policyMode = String(row?.policy?.policy_p ?? 'none').toLowerCase()
    const sourceIp = row?.top_failing_source?.source_ip || null

    let focus = 'summary'
    let cue = 'Start with a quick summary review for this domain.'

    if (policyMode === 'none' && failCount > 0) {
      focus = 'policy'
      cue = 'Monitor-only policy is active while failures are present.'
    } else if (riskySources > 0) {
      focus = 'sources'
      cue = 'Review unknown or risky sending sources first.'
    } else if (failRate >= 2 || failCount > 0) {
      focus = 'failures'
      cue = 'Inspect the latest failing records and alignment outcomes.'
    } else {
      focus = 'trend'
      cue = 'Check the trend to confirm risk is stable or improving.'
    }

    return {
      origin: 'overview',
      focus,
      sourceIp,
      cue,
    }
  }

  function selectDomain(row) {
    const domain = row?.domain
    if (!domain) {
      return
    }

    onSelectDomain(domain, deriveHandoff(row))
  }
</script>

<section class="overview-panel">
  <div class="panel-head">
    <div>
      <p class="eyebrow">General overview</p>
      <h2>Cross-domain DMARC health</h2>
      <p class="subcopy">Use this to spot domains that need attention before diving into domain-specific details.</p>
      {#if dateRange?.label}
        <p class="range-note">Window: {dateRange.label}</p>
      {/if}
    </div>

    <div class="status-row">
      <span class={`refresh-chip ${isStale(lastUpdatedAt) ? 'stale' : 'fresh'}`}>
        {loading && !lastUpdatedAt ? 'Loading overview...' : formatRefreshAge(lastUpdatedAt)}
      </span>
      <button class="retry-btn" onclick={onRetryOverview} disabled={loading}>
        {loading ? 'Refreshing...' : 'Retry'}
      </button>
    </div>
  </div>

  {#if error}
    <p class="overview-error">{error}</p>
  {/if}

  {#if loading && filteredDomains.length === 0}
    <div class="kpi-grid" aria-hidden="true">
      {#each Array(5) as _}
        <article class="kpi-card skeleton-card">
          <p class="skeleton-line short"></p>
          <p class="skeleton-line wide"></p>
        </article>
      {/each}
    </div>
    <div class="table-skeleton">Loading cross-domain data...</div>
  {:else if filteredDomains.length === 0}
    <p class="empty">No domains available yet. Start a mailbox sync to build a global overview.</p>
  {:else}
    <div class="kpi-grid">
      <article class="kpi-card">
        <p>Domains monitored</p>
        <strong>{formatCount(displayTotals.domain_count)}</strong>
      </article>
      <article class="kpi-card">
        <p>Total messages</p>
        <strong>{formatCount(displayTotals.total_count)}</strong>
      </article>
      <article class="kpi-card danger-kpi">
        <p>Global fail rate</p>
        <strong>{formatPercent(displayTotals.fail_rate)}</strong>
      </article>
      <article class="kpi-card warn-kpi">
        <p>Critical domains</p>
        <strong>{formatCount(displayTotals.critical_domains)}</strong>
      </article>
      <article class="kpi-card warn-kpi">
        <p>Watch domains</p>
        <strong>{formatCount(displayTotals.watch_domains)}</strong>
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
          {#each filteredDomains as row}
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
                <button class="open-btn" onclick={() => selectDomain(row)}>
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
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 0.8rem;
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

  .overview-error {
    margin-bottom: 0.85rem;
    border: 1px solid #fecaca;
    border-radius: 10px;
    background: #fff1f2;
    color: #b91c1c;
    padding: 0.55rem 0.65rem;
    font-size: 0.82rem;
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

  .range-note {
    margin-top: 0.32rem;
    color: #0369a1;
    font-size: 0.8rem;
    font-weight: 620;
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

  .skeleton-card {
    gap: 0.5rem;
  }

  .skeleton-line {
    border-radius: 6px;
    background: linear-gradient(90deg, #e2e8f0, #f1f5f9, #e2e8f0);
    background-size: 200% 100%;
    animation: shimmer 1.1s linear infinite;
  }

  .skeleton-line.short {
    height: 0.62rem;
    width: 55%;
  }

  .skeleton-line.wide {
    height: 1.25rem;
    width: 80%;
  }

  .table-skeleton {
    border: 1px dashed #cbd5e1;
    border-radius: 12px;
    background: #f8fafc;
    color: #475569;
    font-size: 0.86rem;
    padding: 1.3rem 0.9rem;
    text-align: center;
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

    .panel-head {
      flex-direction: column;
      align-items: stretch;
    }

    .status-row {
      justify-content: space-between;
      width: 100%;
    }
  }

  @keyframes shimmer {
    0% {
      background-position: 100% 0;
    }

    100% {
      background-position: -100% 0;
    }
  }
</style>