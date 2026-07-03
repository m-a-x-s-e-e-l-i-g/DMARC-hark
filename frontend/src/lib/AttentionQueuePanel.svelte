<script>
  import { onDestroy, onMount } from 'svelte'

  let {
    overview = null,
    selectedDomain = '',
    limit = 6,
    onSelectDomain = () => {}
  } = $props()

  const STALE_REPORT_DAYS = 3
  const FILTER_PARAM_HIGH = 'queue_high'
  const FILTER_PARAM_POLICY_NONE = 'queue_policy_none'
  const FILTER_PARAM_STALE = 'queue_stale'

  let highPriorityOnly = $state(false)
  let policyNoneOnly = $state(false)
  let staleReportsOnly = $state(false)
  let urlSyncReady = false
  let popstateListener = null

  const domains = $derived(Array.isArray(overview?.domains) ? overview.domains : [])

  const prioritizedQueue = $derived.by(() => {
    return domains
      .map((row) => {
        const failRate = toFiniteNumber(row.fail_rate)
        const failCount = toFiniteNumber(row.fail_count)
        const riskySources = toFiniteNumber(row.failing_source_count)
        const protectedRate = toFiniteNumber(row.protected_rate)
        const policyMode = String(row?.policy?.policy_p ?? 'none').toLowerCase()
        const policyPct = toFiniteNumber(row?.policy?.policy_pct, 100)
        const reportAgeDays = getReportAgeDays(row?.latest_report)
        const isStaleReport = reportAgeDays !== null && reportAgeDays >= STALE_REPORT_DAYS

        let score = 0

        if (row.status === 'critical') {
          score += 120
        } else if (row.status === 'watch') {
          score += 75
        }

        score += Math.min(failRate * 4, 80)
        score += Math.min(riskySources * 5, 40)

        if (failCount >= 100) {
          score += 20
        } else if (failCount >= 25) {
          score += 10
        }

        if (policyMode === 'none' && failRate >= 2) {
          score += 30
        } else if (policyPct < 100 && failRate >= 2) {
          score += 15
        }

        if (protectedRate + 5 < failRate) {
          score += 15
        }

        if (reportAgeDays !== null && reportAgeDays >= 7) {
          score += 20
        } else if (reportAgeDays !== null && reportAgeDays >= 3) {
          score += 10
        }

        const reasons = []

        if (row.status === 'critical') {
          reasons.push('Critical domain health')
        } else if (row.status === 'watch') {
          reasons.push('Watch-level domain health')
        }

        if (failRate >= 10) {
          reasons.push(`${formatPercent(failRate)} fail rate`)
        } else if (failRate >= 2) {
          reasons.push(`Elevated fail rate (${formatPercent(failRate)})`)
        }

        if (riskySources > 0) {
          reasons.push(`${formatCount(riskySources)} failing source${riskySources === 1 ? '' : 's'}`)
        }

        if (policyMode === 'none' && failCount > 0) {
          reasons.push('Policy is monitor-only while failures exist')
        } else if (policyPct < 100 && failCount > 0) {
          reasons.push(`Policy enforces on ${policyPct}% of mail`)
        }

        if (reportAgeDays !== null && reportAgeDays >= STALE_REPORT_DAYS) {
          reasons.push(`Latest report is ${reportAgeDays}d old`)
        }

        const needsAttention =
          row.status === 'critical'
          || row.status === 'watch'
          || failRate >= 2
          || riskySources > 0
          || (policyMode === 'none' && failCount > 0)

        let priority = 'low'
        let priorityLabel = 'Watch'

        if (score >= 160) {
          priority = 'high'
          priorityLabel = 'High priority'
        } else if (score >= 100) {
          priority = 'medium'
          priorityLabel = 'Medium priority'
        }

        return {
          ...row,
          attentionScore: score,
          reasons,
          needsAttention,
          priority,
          priorityLabel,
          policyMode,
          reportAgeDays,
          isStaleReport,
        }
      })
      .filter((row) => row.needsAttention)
      .sort(
        (left, right) =>
          right.attentionScore - left.attentionScore
          || (right.fail_rate ?? 0) - (left.fail_rate ?? 0)
          || (right.fail_count ?? 0) - (left.fail_count ?? 0)
          || (right.failing_source_count ?? 0) - (left.failing_source_count ?? 0)
      )
  })

  const highPriorityCount = $derived(prioritizedQueue.filter((item) => item.priority === 'high').length)
  const policyNoneCount = $derived(prioritizedQueue.filter((item) => item.policyMode === 'none').length)
  const staleReportsCount = $derived(prioritizedQueue.filter((item) => item.isStaleReport).length)

  const hasActiveFilters = $derived(highPriorityOnly || policyNoneOnly || staleReportsOnly)

  const attentionQueue = $derived.by(() => {
    const queueLimit = Math.max(1, Number(limit) || 6)

    const filtered = prioritizedQueue.filter((item) => {
      if (highPriorityOnly && item.priority !== 'high') {
        return false
      }

      if (policyNoneOnly && item.policyMode !== 'none') {
        return false
      }

      if (staleReportsOnly && !item.isStaleReport) {
        return false
      }

      return true
    })

    return filtered.slice(0, queueLimit)
  })

  function clearFilters() {
    highPriorityOnly = false
    policyNoneOnly = false
    staleReportsOnly = false
  }

  function parseQueryBool(value) {
    if (value == null) {
      return false
    }

    const normalized = String(value).trim().toLowerCase()
    return normalized === '1' || normalized === 'true' || normalized === 'yes' || normalized === 'on'
  }

  function readFilterStateFromUrl() {
    if (typeof window === 'undefined') {
      return
    }

    const params = new URLSearchParams(window.location.search)
    highPriorityOnly = parseQueryBool(params.get(FILTER_PARAM_HIGH))
    policyNoneOnly = parseQueryBool(params.get(FILTER_PARAM_POLICY_NONE))
    staleReportsOnly = parseQueryBool(params.get(FILTER_PARAM_STALE))
  }

  function syncFilterStateToUrl() {
    if (typeof window === 'undefined' || !urlSyncReady) {
      return
    }

    const params = new URLSearchParams(window.location.search)

    if (highPriorityOnly) {
      params.set(FILTER_PARAM_HIGH, '1')
    } else {
      params.delete(FILTER_PARAM_HIGH)
    }

    if (policyNoneOnly) {
      params.set(FILTER_PARAM_POLICY_NONE, '1')
    } else {
      params.delete(FILTER_PARAM_POLICY_NONE)
    }

    if (staleReportsOnly) {
      params.set(FILTER_PARAM_STALE, '1')
    } else {
      params.delete(FILTER_PARAM_STALE)
    }

    const nextQuery = params.toString()
    const nextUrl = `${window.location.pathname}${nextQuery ? `?${nextQuery}` : ''}${window.location.hash}`
    const currentUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`

    if (nextUrl !== currentUrl) {
      window.history.replaceState({}, '', nextUrl)
    }
  }

  onMount(() => {
    readFilterStateFromUrl()
    urlSyncReady = true
    syncFilterStateToUrl()

    if (typeof window !== 'undefined') {
      popstateListener = () => {
        readFilterStateFromUrl()
      }
      window.addEventListener('popstate', popstateListener)
    }
  })

  onDestroy(() => {
    if (popstateListener && typeof window !== 'undefined') {
      window.removeEventListener('popstate', popstateListener)
    }
  })

  $effect(() => {
    const high = highPriorityOnly
    const monitor = policyNoneOnly
    const stale = staleReportsOnly
    void high
    void monitor
    void stale
    syncFilterStateToUrl()
  })

  function toFiniteNumber(value, fallback = 0) {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : fallback
  }

  function getReportAgeDays(latestReport) {
    if (!latestReport) {
      return null
    }

    const dateEnd = toFiniteNumber(latestReport.date_end)
    const dateBegin = toFiniteNumber(latestReport.date_begin)
    const timestampSeconds = dateEnd > 0 ? dateEnd : dateBegin
    if (!Number.isFinite(timestampSeconds) || timestampSeconds <= 0) {
      return null
    }

    const nowSeconds = Date.now() / 1000
    const ageDays = Math.floor((nowSeconds - timestampSeconds) / 86400)
    return Math.max(ageDays, 0)
  }

  function formatPercent(value) {
    return `${Number(value ?? 0).toFixed(1)}%`
  }

  function formatCount(value) {
    return Number(value ?? 0).toLocaleString()
  }

  function formatPolicy(policy) {
    const mode = policy?.policy_p ?? 'none'
    const pct = policy?.policy_pct

    if (pct == null) {
      return mode
    }

    return `${mode} (${pct}%)`
  }

  function selectDomain(domain) {
    if (!domain) {
      return
    }

    onSelectDomain(domain)
  }
</script>

<section class="attention-panel" aria-label="Needs attention now">
  <div class="attention-head">
    <div>
      <p class="attention-eyebrow">Needs attention now</p>
      <h2>Prioritized domain queue</h2>
      <p class="attention-copy">Ordered by current risk signals and policy exposure so you can triage the next best domain first.</p>
    </div>
  </div>

  <div class="filter-row" role="group" aria-label="Queue filters">
    <button
      class:active-filter={highPriorityOnly}
      onclick={() => (highPriorityOnly = !highPriorityOnly)}
    >
      High priority only ({highPriorityCount})
    </button>
    <button
      class:active-filter={policyNoneOnly}
      onclick={() => (policyNoneOnly = !policyNoneOnly)}
    >
      Policy monitor-only ({policyNoneCount})
    </button>
    <button
      class:active-filter={staleReportsOnly}
      onclick={() => (staleReportsOnly = !staleReportsOnly)}
    >
      Stale reports ({staleReportsCount})
    </button>

    {#if hasActiveFilters}
      <button class="clear-filter-btn" onclick={clearFilters}>Clear filters</button>
    {/if}
  </div>

  {#if domains.length === 0}
    <p class="attention-empty">No domains available yet. Start a mailbox sync to build your first triage queue.</p>
  {:else if prioritizedQueue.length === 0}
    <p class="attention-empty">No domains currently cross the attention threshold.</p>
  {:else if attentionQueue.length === 0}
    <p class="attention-empty">No domains match the current filter set.</p>
  {:else}
    <div class="attention-grid">
      {#each attentionQueue as item}
        <article class={`attention-card priority-${item.priority}`}>
          <div class="attention-top">
            <div>
              <p class="attention-domain">{item.domain}</p>
              <p class="attention-metrics">
                {formatPercent(item.fail_rate)} fail · {formatCount(item.failing_source_count)} risky source{item.failing_source_count === 1 ? '' : 's'}
              </p>
            </div>
            <span class={`priority-badge ${item.priority}`}>{item.priorityLabel}</span>
          </div>

          <div class="attention-tags">
            {#each item.reasons.slice(0, 3) as reason}
              <span>{reason}</span>
            {/each}
          </div>

          <div class="attention-actions">
            <span class="attention-policy">Policy: {formatPolicy(item.policy)}</span>
            <button class="open-btn" onclick={() => selectDomain(item.domain)}>
              {item.domain === selectedDomain ? 'Viewing' : 'Open'}
            </button>
          </div>
        </article>
      {/each}
    </div>
  {/if}
</section>

<style>
  .attention-panel {
    margin: 1.25rem 1.5rem 0;
    border: 1px solid #dbe7f3;
    border-radius: 14px;
    background: #ffffff;
    padding: 0.8rem;
    display: grid;
    gap: 0.72rem;
  }

  .attention-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 0.8rem;
  }

  .attention-eyebrow {
    font-size: 0.68rem;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: #64748b;
    font-weight: 700;
  }

  h2 {
    margin-top: 0.2rem;
    font-size: 0.98rem;
    color: #0f172a;
  }

  .attention-copy {
    margin-top: 0.25rem;
    color: #64748b;
    font-size: 0.82rem;
    line-height: 1.45;
    max-width: 80ch;
  }

  .attention-empty {
    border: 1px dashed #cbd5e1;
    border-radius: 10px;
    background: #f8fafc;
    color: #475569;
    font-size: 0.84rem;
    padding: 0.9rem 0.8rem;
  }

  .filter-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
  }

  .filter-row button {
    border: 1px solid #cbd5e1;
    background: #ffffff;
    color: #334155;
    border-radius: 999px;
    padding: 0.28rem 0.65rem;
    font-size: 0.78rem;
    font-weight: 600;
    cursor: pointer;
  }

  .filter-row button.active-filter {
    background: #eff6ff;
    border-color: #93c5fd;
    color: #1e3a8a;
  }

  .clear-filter-btn {
    background: #f8fafc;
  }

  .attention-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
    gap: 0.65rem;
  }

  .attention-card {
    border: 1px solid #e2e8f0;
    border-radius: 12px;
    padding: 0.72rem;
    background: #f8fafc;
    display: grid;
    gap: 0.58rem;
  }

  .attention-card.priority-high {
    background: #fff7f7;
    border-color: #fecaca;
  }

  .attention-card.priority-medium {
    background: #fffaf0;
    border-color: #fde68a;
  }

  .attention-card.priority-low {
    background: #f8fafc;
    border-color: #dbe7f3;
  }

  .attention-top {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 0.6rem;
  }

  .attention-domain {
    font-size: 0.94rem;
    font-weight: 700;
    color: #0f172a;
    line-height: 1.2;
    word-break: break-word;
  }

  .attention-metrics {
    margin-top: 0.22rem;
    color: #475569;
    font-size: 0.78rem;
  }

  .priority-badge {
    border-radius: 999px;
    border: 1px solid transparent;
    font-size: 0.69rem;
    font-weight: 700;
    letter-spacing: 0.01em;
    padding: 0.2rem 0.45rem;
    white-space: nowrap;
  }

  .priority-badge.high {
    background: #fee2e2;
    border-color: #fecaca;
    color: #b91c1c;
  }

  .priority-badge.medium {
    background: #fef3c7;
    border-color: #fde68a;
    color: #b45309;
  }

  .priority-badge.low {
    background: #e2e8f0;
    border-color: #cbd5e1;
    color: #334155;
  }

  .attention-tags {
    display: flex;
    flex-wrap: wrap;
    gap: 0.36rem;
  }

  .attention-tags span {
    border-radius: 999px;
    padding: 0.18rem 0.5rem;
    border: 1px solid #cbd5e1;
    background: #ffffff;
    color: #334155;
    font-size: 0.72rem;
    line-height: 1.25;
  }

  .attention-actions {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.6rem;
  }

  .attention-policy {
    color: #475569;
    font-size: 0.76rem;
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
    .attention-panel {
      margin-inline: 1rem;
      padding: 0.9rem;
    }

    .attention-grid {
      grid-template-columns: 1fr;
    }

    .attention-actions {
      flex-direction: column;
      align-items: stretch;
    }

    .attention-policy {
      font-size: 0.78rem;
    }
  }
</style>
