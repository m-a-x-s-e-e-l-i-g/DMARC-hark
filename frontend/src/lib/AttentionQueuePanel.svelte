<script>
  import { onDestroy, onMount } from 'svelte'
  import { extractLatestReportTimestamp, isTimestampInDateRange } from './dateRange.js'
  import {
    deleteQueueWorkflowEntry,
    getQueueWorkflow,
    saveQueueWorkflowEntry,
  } from './api.js'

  let {
    overview = null,
    selectedDomain = '',
    limit = 6,
    dateRange = null,
    onSelectDomain = () => {}
  } = $props()

  const STALE_REPORT_DAYS = 3
  const FILTER_PARAM_HIGH = 'queue_high'
  const FILTER_PARAM_POLICY_NONE = 'queue_policy_none'
  const FILTER_PARAM_STALE = 'queue_stale'

  let highPriorityOnly = $state(false)
  let policyNoneOnly = $state(false)
  let staleReportsOnly = $state(false)
  let includeResolved = $state(false)
  let includeSnoozed = $state(false)
  let queueWorkflow = $state({})
  let urlSyncReady = false
  let popstateListener = null

  const domains = $derived(Array.isArray(overview?.domains) ? overview.domains : [])

  const rangeFilteredDomains = $derived.by(() => {
    if (!dateRange || !dateRange.valid) {
      return domains
    }

    return domains.filter((row) => {
      const latestTimestamp = extractLatestReportTimestamp(row.latest_report)
      return latestTimestamp ? isTimestampInDateRange(latestTimestamp, dateRange) : false
    })
  })

  const prioritizedQueue = $derived.by(() => {
    return rangeFilteredDomains
      .map((row) => {
        const failRate = toFiniteNumber(row.fail_rate)
        const failCount = toFiniteNumber(row.fail_count)
        const riskySources = toFiniteNumber(row.failing_source_count)
        const protectedRate = toFiniteNumber(row.protected_rate)
        const policyMode = String(row?.policy?.policy_p ?? 'none').toLowerCase()
        const policyPct = toFiniteNumber(row?.policy?.policy_pct, 100)
        const reportAgeDays = getReportAgeDays(row?.latest_report)
        const isStaleReport = reportAgeDays !== null && reportAgeDays >= STALE_REPORT_DAYS
        const topFailingSourceIp = row?.top_failing_source?.source_ip || null

        let score = 0
        const scoreContributors = []

        function addScoreContribution(points, label, detail, focus, sourceIp = null) {
          const numericPoints = toFiniteNumber(points)
          if (numericPoints <= 0) {
            return
          }

          score += numericPoints
          scoreContributors.push({
            points: Math.round(numericPoints),
            label,
            detail,
            focus,
            sourceIp,
          })
        }

        if (row.status === 'critical') {
          addScoreContribution(120, 'Critical health state', 'Domain is currently classified as critical.', 'summary')
        } else if (row.status === 'watch') {
          addScoreContribution(75, 'Watch health state', 'Domain is currently in watch status.', 'summary')
        }

        addScoreContribution(
          Math.min(failRate * 4, 80),
          'DMARC fail-rate pressure',
          `${formatPercent(failRate)} of messages failed DMARC.`,
          'failures'
        )

        addScoreContribution(
          Math.min(riskySources * 5, 40),
          'Risky source volume',
          `${formatCount(riskySources)} risky source${riskySources === 1 ? '' : 's'} currently failing.`,
          'sources',
          topFailingSourceIp
        )

        if (failCount >= 100) {
          addScoreContribution(20, 'High failure count', `${formatCount(failCount)} failed messages observed.`, 'failures')
        } else if (failCount >= 25) {
          addScoreContribution(10, 'Moderate failure count', `${formatCount(failCount)} failed messages observed.`, 'failures')
        }

        if (policyMode === 'none' && failRate >= 2) {
          addScoreContribution(30, 'Policy not enforcing', 'Policy is monitor-only while failures are active.', 'policy')
        } else if (policyPct < 100 && failRate >= 2) {
          addScoreContribution(15, 'Partial policy enforcement', `Policy applies to ${policyPct}% of messages.`, 'policy')
        }

        if (protectedRate + 5 < failRate) {
          addScoreContribution(
            15,
            'Protection gap',
            `${formatPercent(protectedRate)} protected vs ${formatPercent(failRate)} failing messages.`,
            'policy'
          )
        }

        if (reportAgeDays !== null && reportAgeDays >= 7) {
          addScoreContribution(20, 'Stale reporting window', `Latest report is ${reportAgeDays}d old.`, 'trend')
        } else if (reportAgeDays !== null && reportAgeDays >= 3) {
          addScoreContribution(10, 'Aging reporting window', `Latest report is ${reportAgeDays}d old.`, 'trend')
        }

        const topContributors = [...scoreContributors]
          .sort((left, right) => right.points - left.points)
          .slice(0, 4)

        const suggestedActions = []
        const usedFocus = new Set()
        const addSuggestedAction = (focus, label, detail, sourceIp = null) => {
          if (!focus || usedFocus.has(focus)) {
            return
          }

          usedFocus.add(focus)
          suggestedActions.push({ focus, label, detail, sourceIp })
        }

        if (policyMode === 'none' && failCount > 0) {
          addSuggestedAction(
            'policy',
            'Review policy coverage',
            'Monitor-only policy is active while failures are present.'
          )
        }

        if (riskySources > 0) {
          addSuggestedAction(
            'sources',
            topFailingSourceIp ? `Inspect source ${topFailingSourceIp}` : 'Inspect risky sources',
            'Verify unknown senders and align trusted source labels.',
            topFailingSourceIp
          )
        }

        if (failRate >= 2 || failCount > 0) {
          addSuggestedAction(
            'failures',
            'Review failing records',
            'Confirm SPF and DKIM alignment gaps in recent failures.'
          )
        }

        if (isStaleReport) {
          addSuggestedAction(
            'trend',
            'Confirm report freshness',
            'Latest report is stale; validate ingest timing before acting.'
          )
        }

        for (const contributor of topContributors) {
          addSuggestedAction(
            contributor.focus,
            `Act on ${contributor.label.toLowerCase()}`,
            contributor.detail,
            contributor.sourceIp
          )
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

        const workflow = getWorkflowEntry(row.domain)
        const snoozedUntilTs = parseIsoToTimestamp(workflow.snoozed_until)
        const isSnoozed = snoozedUntilTs !== null && snoozedUntilTs > Date.now() / 1000
        const isResolved = workflow.status === 'resolved'

        return {
          ...row,
          attentionScore: score,
          scoreContributors,
          topContributors,
          suggestedActions: suggestedActions.slice(0, 3),
          topFailingSourceIp,
          reasons,
          needsAttention,
          priority,
          priorityLabel,
          policyMode,
          reportAgeDays,
          isStaleReport,
          workflow,
          isResolved,
          isSnoozed,
          snoozedUntilTs,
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
  const resolvedCount = $derived(prioritizedQueue.filter((item) => item.isResolved).length)
  const snoozedCount = $derived(prioritizedQueue.filter((item) => item.isSnoozed).length)

  const hasActiveFilters = $derived(
    highPriorityOnly || policyNoneOnly || staleReportsOnly || includeResolved || includeSnoozed
  )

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

      if (!includeResolved && item.isResolved) {
        return false
      }

      if (!includeSnoozed && item.isSnoozed) {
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
    includeResolved = false
    includeSnoozed = false
  }

  function defaultWorkflowEntry() {
    return {
      owner: '',
      status: 'new',
      notes: '',
      snoozed_until: null,
      updated_at: null,
    }
  }

  async function loadQueueWorkflow() {
    try {
      const payload = await getQueueWorkflow()
      const entries = payload?.entries
      queueWorkflow = entries && typeof entries === 'object' ? entries : {}
    } catch {
      queueWorkflow = {}
    }
  }

  function getWorkflowEntry(domain) {
    if (!domain) {
      return defaultWorkflowEntry()
    }

    const entry = queueWorkflow?.[domain]
    if (!entry || typeof entry !== 'object') {
      return defaultWorkflowEntry()
    }

    return {
      ...defaultWorkflowEntry(),
      ...entry,
    }
  }

  async function updateWorkflowEntry(domain, updates) {
    if (!domain) {
      return
    }

    const current = getWorkflowEntry(domain)
    const nextEntry = {
      ...current,
      ...updates,
      updated_at: new Date().toISOString(),
    }

    queueWorkflow = {
      ...queueWorkflow,
      [domain]: nextEntry,
    }

    try {
      await saveQueueWorkflowEntry({
        domain,
        owner: nextEntry.owner,
        status: nextEntry.status,
        notes: nextEntry.notes,
        snoozedUntil: nextEntry.snoozed_until,
      })
    } catch {
      queueWorkflow = {
        ...queueWorkflow,
        [domain]: current,
      }
    }
  }

  async function clearWorkflowEntry(domain) {
    if (!domain) {
      return
    }

    const previous = queueWorkflow
    const next = { ...queueWorkflow }
    delete next[domain]
    queueWorkflow = next

    try {
      await deleteQueueWorkflowEntry({ domain })
    } catch {
      queueWorkflow = previous
    }
  }

  function setWorkflowSnooze(domain, days) {
    const numericDays = Number(days)
    if (!Number.isFinite(numericDays) || numericDays <= 0) {
      void updateWorkflowEntry(domain, { snoozed_until: null })
      return
    }

    const until = new Date()
    until.setHours(23, 59, 59, 999)
    until.setDate(until.getDate() + numericDays)
    void updateWorkflowEntry(domain, { snoozed_until: until.toISOString() })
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
    void loadQueueWorkflow()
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

  function parseIsoToTimestamp(value) {
    if (!value) {
      return null
    }

    const normalized = String(value).includes('T')
      ? String(value)
      : String(value).replace(' ', 'T')
    const withTimezone = /[zZ]|[+-]\d\d:\d\d$/.test(normalized)
      ? normalized
      : `${normalized}Z`

    const ts = Date.parse(withTimezone)
    if (!Number.isFinite(ts)) {
      return null
    }

    return ts / 1000
  }

  function snoozeSelectValue(value) {
    const ts = parseIsoToTimestamp(value)
    if (ts === null) {
      return '0'
    }

    const remainingDays = Math.ceil((ts - Date.now() / 1000) / 86400)
    if (remainingDays <= 1) {
      return '1'
    }

    if (remainingDays <= 3) {
      return '3'
    }

    if (remainingDays <= 7) {
      return '7'
    }

    return '14'
  }

  function formatIsoDateTime(value) {
    if (!value) {
      return 'not snoozed'
    }

    const date = new Date(value)
    if (Number.isNaN(date.getTime())) {
      return value
    }

    return date.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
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

  function formatScorePoints(value) {
    return Math.round(Number(value ?? 0)).toLocaleString()
  }

  function formatPolicy(policy) {
    const mode = policy?.policy_p ?? 'none'
    const pct = policy?.policy_pct

    if (pct == null) {
      return mode
    }

    return `${mode} (${pct}%)`
  }

  function normalizeFocus(value) {
    const candidate = String(value ?? '').trim().toLowerCase()
    const allowed = new Set(['summary', 'policy', 'sources', 'failures', 'trend', 'drilldown'])
    return allowed.has(candidate) ? candidate : 'summary'
  }

  function buildQueueHandoff(domain, cue, fallbackSourceIp = null) {
    if (!domain) {
      return null
    }

    const sourceIp = typeof cue?.sourceIp === 'string' && cue.sourceIp.trim()
      ? cue.sourceIp.trim()
      : typeof fallbackSourceIp === 'string' && fallbackSourceIp.trim()
        ? fallbackSourceIp.trim()
        : null

    const detail = typeof cue?.detail === 'string' && cue.detail.trim()
      ? cue.detail.trim()
      : typeof cue?.label === 'string' && cue.label.trim()
        ? cue.label.trim()
        : 'Queue handoff'

    return {
      origin: 'queue',
      focus: normalizeFocus(cue?.focus),
      sourceIp,
      cue: detail.slice(0, 500),
    }
  }

  function selectDomain(domain, handoff = null) {
    if (!domain) {
      return
    }

    onSelectDomain(domain, handoff)
  }

  function openDomainFromQueueItem(item, cue = null) {
    if (!item?.domain) {
      return
    }

    const fallbackCue = cue
      || item?.suggestedActions?.[0]
      || {
        focus: 'summary',
        label: 'Review domain summary',
        detail: 'Open the domain summary and validate current risk context.',
      }

    const handoff = buildQueueHandoff(item.domain, fallbackCue, item.topFailingSourceIp)
    selectDomain(item.domain, handoff)
  }
</script>

<section class="attention-panel" aria-label="Needs attention now">
  <div class="attention-head">
    <div>
      <p class="attention-eyebrow">Needs attention now</p>
      <h2>Prioritized domain queue</h2>
      <p class="attention-copy">Ordered by current risk signals and policy exposure so you can triage the next best domain first.</p>
      {#if dateRange?.label}
        <p class="attention-range">Window: {dateRange.label}</p>
      {/if}
    </div>

    <div class="queue-summary" aria-label="Queue workflow summary">
      <span>New: {formatCount(prioritizedQueue.filter((item) => item.workflow.status === 'new').length)}</span>
      <span>In progress: {formatCount(prioritizedQueue.filter((item) => item.workflow.status === 'in_progress').length)}</span>
      <span>Resolved: {formatCount(resolvedCount)}</span>
      <span>Snoozed: {formatCount(snoozedCount)}</span>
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
    <button
      class:active-filter={includeResolved}
      onclick={() => (includeResolved = !includeResolved)}
    >
      Show resolved ({resolvedCount})
    </button>
    <button
      class:active-filter={includeSnoozed}
      onclick={() => (includeSnoozed = !includeSnoozed)}
    >
      Show snoozed ({snoozedCount})
    </button>

    {#if hasActiveFilters}
      <button class="clear-filter-btn" onclick={clearFilters}>Clear filters</button>
    {/if}
  </div>

  {#if rangeFilteredDomains.length === 0}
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
              <p class="attention-score">Score {formatScorePoints(item.attentionScore)}</p>
            </div>
            <span class={`priority-badge ${item.priority}`}>{item.priorityLabel}</span>
          </div>

          <div class="attention-tags">
            {#each item.reasons.slice(0, 3) as reason}
              <span>{reason}</span>
            {/each}
          </div>

          <div class="score-explainer" aria-label={`Score breakdown for ${item.domain}`}>
            <p class="score-heading">Why ranked high</p>
            <ul class="score-list">
              {#each item.topContributors as contributor}
                <li>
                  <span class="score-points">+{formatScorePoints(contributor.points)}</span>
                  <span class="score-detail">{contributor.label}</span>
                </li>
              {/each}
            </ul>
          </div>

          {#if item.suggestedActions.length > 0}
            <div class="cue-row" aria-label={`Suggested actions for ${item.domain}`}>
              {#each item.suggestedActions as cue}
                <button class="cue-btn" onclick={() => openDomainFromQueueItem(item, cue)}>
                  {cue.label}
                </button>
              {/each}
            </div>
          {/if}

          <div class="attention-actions">
            <span class="attention-policy">Policy: {formatPolicy(item.policy)}</span>
            <button class="open-btn" onclick={() => openDomainFromQueueItem(item)}>
              {item.domain === selectedDomain ? 'Viewing' : 'Open'}
            </button>
          </div>

          <div class="workflow-panel" aria-label={`Workflow controls for ${item.domain}`}>
            <div class="workflow-row">
              <label>
                <span>Owner</span>
                <input
                  type="text"
                  value={item.workflow.owner}
                  placeholder="Assign owner"
                  onblur={(event) => void updateWorkflowEntry(item.domain, { owner: event.currentTarget.value.trim() })}
                />
              </label>

              <label>
                <span>Status</span>
                <select
                  value={item.workflow.status}
                  onchange={(event) => void updateWorkflowEntry(item.domain, { status: event.currentTarget.value })}
                >
                  <option value="new">New</option>
                  <option value="in_progress">In progress</option>
                  <option value="resolved">Resolved</option>
                </select>
              </label>

              <label>
                <span>Snooze</span>
                <select
                  value={snoozeSelectValue(item.workflow.snoozed_until)}
                  onchange={(event) => setWorkflowSnooze(item.domain, event.currentTarget.value)}
                >
                  <option value="0">No snooze</option>
                  <option value="1">1 day</option>
                  <option value="3">3 days</option>
                  <option value="7">7 days</option>
                  <option value="14">14 days</option>
                </select>
              </label>
            </div>

            <label class="notes-field">
              <span>Notes</span>
              <textarea
                rows="2"
                value={item.workflow.notes}
                placeholder="Capture investigation context or next action"
                onblur={(event) => void updateWorkflowEntry(item.domain, { notes: event.currentTarget.value.trim() })}
              ></textarea>
            </label>

            <div class="workflow-footer">
              <span>
                {#if item.isSnoozed}
                  Snoozed until {formatIsoDateTime(item.workflow.snoozed_until)}
                {:else}
                  Not snoozed
                {/if}
              </span>
              <button class="tiny-btn" onclick={() => void clearWorkflowEntry(item.domain)}>Reset workflow</button>
            </div>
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

  .attention-range {
    margin-top: 0.28rem;
    color: #0369a1;
    font-size: 0.78rem;
    font-weight: 620;
  }

  .queue-summary {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: 0.35rem;
  }

  .queue-summary span {
    border: 1px solid #dbe7f3;
    border-radius: 999px;
    background: #f8fafc;
    color: #334155;
    font-size: 0.72rem;
    font-weight: 700;
    padding: 0.2rem 0.52rem;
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

  .attention-score {
    margin-top: 0.18rem;
    color: #0f172a;
    font-size: 0.74rem;
    font-weight: 700;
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

  .score-explainer {
    border: 1px solid #dbe7f3;
    border-radius: 10px;
    background: #ffffff;
    padding: 0.45rem 0.5rem;
    display: grid;
    gap: 0.35rem;
  }

  .score-heading {
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: #64748b;
    font-weight: 700;
  }

  .score-list {
    list-style: none;
    display: grid;
    gap: 0.24rem;
  }

  .score-list li {
    display: flex;
    gap: 0.45rem;
    align-items: baseline;
    color: #334155;
    font-size: 0.76rem;
    line-height: 1.3;
  }

  .score-points {
    color: #0369a1;
    font-weight: 700;
    min-width: 2.3rem;
  }

  .score-detail {
    color: #334155;
  }

  .cue-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem;
  }

  .cue-btn {
    border: 1px solid #bfdbfe;
    border-radius: 999px;
    background: #eff6ff;
    color: #1e3a8a;
    cursor: pointer;
    font-size: 0.73rem;
    font-weight: 620;
    padding: 0.22rem 0.56rem;
  }

  .cue-btn:hover {
    background: #dbeafe;
    border-color: #93c5fd;
  }

  .attention-actions {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.6rem;
  }

  .workflow-panel {
    border: 1px solid #dbe7f3;
    border-radius: 10px;
    background: #ffffff;
    padding: 0.55rem;
    display: grid;
    gap: 0.45rem;
  }

  .workflow-row {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0.45rem;
  }

  .workflow-row label,
  .notes-field {
    display: grid;
    gap: 0.2rem;
  }

  .workflow-row span,
  .notes-field span {
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    font-weight: 700;
    color: #64748b;
  }

  .workflow-row input,
  .workflow-row select,
  .notes-field textarea {
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    background: #ffffff;
    color: #0f172a;
    font-size: 0.76rem;
    padding: 0.35rem 0.42rem;
  }

  .notes-field textarea {
    resize: vertical;
    min-height: 58px;
  }

  .workflow-footer {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 0.5rem;
    color: #475569;
    font-size: 0.75rem;
  }

  .tiny-btn {
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    background: #f8fafc;
    color: #1e293b;
    cursor: pointer;
    font-size: 0.73rem;
    font-weight: 620;
    padding: 0.26rem 0.52rem;
  }

  .tiny-btn:hover {
    background: #e2e8f0;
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

    .queue-summary {
      justify-content: flex-start;
    }

    .workflow-row {
      grid-template-columns: 1fr;
    }

    .workflow-footer {
      flex-direction: column;
      align-items: stretch;
    }

    .attention-policy {
      font-size: 0.78rem;
    }
  }
</style>
