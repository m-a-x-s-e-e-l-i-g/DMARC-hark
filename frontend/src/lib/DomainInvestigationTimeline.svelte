<script>
  let {
    domain = '',
    summary = null,
    sources = [],
    failures = [],
    trend = [],
    checklist = null,
    checklistProgress = null,
    domainDataStatus = {},
  } = $props()

  function toNumber(value, fallback = 0) {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : fallback
  }

  function fromEpochSecondsToMs(value) {
    const seconds = toNumber(value, 0)
    if (!Number.isFinite(seconds) || seconds <= 0) {
      return null
    }

    return seconds * 1000
  }

  function parseTrendDateToMs(value) {
    const text = String(value ?? '').trim()
    if (!text) {
      return null
    }

    const ms = Date.parse(`${text}T00:00:00Z`)
    return Number.isFinite(ms) ? ms : null
  }

  function parseIsoToMs(value) {
    const text = String(value ?? '').trim()
    if (!text) {
      return null
    }

    const normalized = text.includes('T') ? text : text.replace(' ', 'T')
    const withTimezone = /[zZ]|[+-]\d\d:\d\d$/.test(normalized)
      ? normalized
      : `${normalized}Z`

    const ms = Date.parse(withTimezone)
    return Number.isFinite(ms) ? ms : null
  }

  function formatPercent(value) {
    return `${toNumber(value, 0).toFixed(1)}%`
  }

  function formatCount(value) {
    return toNumber(value, 0).toLocaleString()
  }

  function formatTimelineTime(timestampMs) {
    const date = new Date(timestampMs)
    if (Number.isNaN(date.getTime())) {
      return 'Unknown time'
    }

    return date.toLocaleString([], {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    })
  }

  function formatPolicyMode(policyMode) {
    const mode = String(policyMode ?? 'none').trim().toLowerCase()
    if (!mode) {
      return 'none'
    }

    return mode
  }

  function sectionName(section) {
    const key = String(section ?? '').trim().toLowerCase()
    if (key === 'summary') return 'Summary'
    if (key === 'sources') return 'Sources'
    if (key === 'failures') return 'Failures'
    if (key === 'trend') return 'Trend'
    return 'Section'
  }

  const timelineEvents = $derived.by(() => {
    const events = []
    const nowMs = Date.now()

    const latestReport = summary?.latest_report ?? {}
    const latestReportEndMs = fromEpochSecondsToMs(latestReport?.date_end)
    const latestReportBeginMs = fromEpochSecondsToMs(latestReport?.date_begin)
    const reportAnchorMs = latestReportEndMs ?? latestReportBeginMs ?? nowMs

    if (latestReportEndMs) {
      const sourceOrg = latestReport?.org_name ? ` from ${latestReport.org_name}` : ''
      events.push({
        timestampMs: latestReportEndMs,
        category: 'Ingest',
        tone: 'ops',
        title: 'Latest DMARC report window closed',
        detail: `Most recent report window ended${sourceOrg}.`,
      })
    }

    if (latestReportBeginMs) {
      events.push({
        timestampMs: latestReportBeginMs,
        category: 'Ingest',
        tone: 'ops',
        title: 'Latest DMARC report window opened',
        detail: 'Start of the newest report window currently reflected in this view.',
      })
    }

    const policy = summary?.policy ?? {}
    const policyMode = formatPolicyMode(policy?.policy_p)
    const policyPct = policy?.policy_pct == null ? null : toNumber(policy.policy_pct, 100)
    const failRate = toNumber(summary?.fail_rate, 0)
    const protectedRate = toNumber(summary?.protected_rate, 0)

    if (policyMode) {
      let tone = 'info'
      if (policyMode === 'none' && failRate >= 2) {
        tone = 'risk'
      } else if ((policyMode === 'quarantine' || policyMode === 'reject') && protectedRate >= 10) {
        tone = 'good'
      }

      events.push({
        timestampMs: reportAnchorMs + 1000,
        category: 'Policy',
        tone,
        title: 'Current DMARC policy posture',
        detail: `p=${policyMode}${policyPct == null ? '' : ` (${policyPct}%)`} · fail ${formatPercent(failRate)} · protected ${formatPercent(protectedRate)}.`,
      })
    }

    const trendRows = (Array.isArray(trend) ? trend : [])
      .map((row) => {
        const timestampMs = parseTrendDateToMs(row?.date)
        const totalCount = toNumber(row?.total_count, 0)
        const failCount = toNumber(row?.fail_count, 0)
        const failRateDay = totalCount > 0 ? (failCount / totalCount) * 100 : 0

        return {
          ...row,
          timestampMs,
          totalCount,
          failCount,
          failRateDay,
        }
      })
      .filter((row) => row.timestampMs != null)
      .sort((left, right) => left.timestampMs - right.timestampMs)

    if (trendRows.length > 0) {
      const peakFailRateRow = [...trendRows].sort((left, right) => right.failRateDay - left.failRateDay)[0]
      events.push({
        timestampMs: peakFailRateRow.timestampMs,
        category: 'Trend',
        tone: peakFailRateRow.failRateDay >= 5 ? 'risk' : 'watch',
        title: 'Peak fail-rate day',
        detail: `${formatPercent(peakFailRateRow.failRateDay)} fail rate (${formatCount(peakFailRateRow.failCount)} failed of ${formatCount(peakFailRateRow.totalCount)}).`,
      })

      if (trendRows.length > 1) {
        let largestDelta = null

        for (let index = 1; index < trendRows.length; index += 1) {
          const previous = trendRows[index - 1]
          const current = trendRows[index]
          const delta = current.failRateDay - previous.failRateDay

          if (largestDelta == null || Math.abs(delta) > Math.abs(largestDelta.delta)) {
            largestDelta = {
              timestampMs: current.timestampMs,
              delta,
            }
          }
        }

        if (largestDelta && Math.abs(largestDelta.delta) >= 0.5) {
          const direction = largestDelta.delta >= 0 ? 'increase' : 'drop'
          events.push({
            timestampMs: largestDelta.timestampMs,
            category: 'Trend',
            tone: largestDelta.delta >= 0 ? 'risk' : 'good',
            title: `Largest day-over-day fail-rate ${direction}`,
            detail: `${largestDelta.delta >= 0 ? '+' : ''}${largestDelta.delta.toFixed(2)} percentage points.`,
          })
        }
      }
    }

    const sourceRows = Array.isArray(sources) ? sources : []
    const sourceCandidate = [...sourceRows]
      .filter((row) => toNumber(row?.fail_count, 0) > 0)
      .sort((left, right) => {
        const leftExternal = left?.trust === 'known' ? 0 : 1
        const rightExternal = right?.trust === 'known' ? 0 : 1
        if (rightExternal !== leftExternal) {
          return rightExternal - leftExternal
        }

        return toNumber(right?.fail_count, 0) - toNumber(left?.fail_count, 0)
      })[0]

    if (sourceCandidate) {
      const sourceIp = sourceCandidate?.source_ip || 'unknown source'
      const sourceFailures = (Array.isArray(failures) ? failures : [])
        .filter((row) => String(row?.source_ip ?? '') === String(sourceCandidate?.source_ip ?? ''))
      const sourceFailureTs = sourceFailures
        .map((row) => fromEpochSecondsToMs(row?.date_begin))
        .filter((ts) => ts != null)
        .sort((left, right) => right - left)[0]

      const sourceTotal = toNumber(sourceCandidate?.total_count, 0)
      const sourceFail = toNumber(sourceCandidate?.fail_count, 0)
      const sourceRate = sourceTotal > 0 ? (sourceFail / sourceTotal) * 100 : 0

      events.push({
        timestampMs: sourceFailureTs ?? (reportAnchorMs - 1000),
        category: 'Source',
        tone: sourceCandidate?.trust === 'known' ? 'watch' : 'risk',
        title: 'Highest pressure source in window',
        detail: `${sourceIp} generated ${formatCount(sourceFail)} failed messages (${formatPercent(sourceRate)} fail rate for that source).`,
      })
    }

    const latestFailure = [...(Array.isArray(failures) ? failures : [])]
      .map((row) => ({
        ...row,
        timestampMs: fromEpochSecondsToMs(row?.date_begin),
      }))
      .filter((row) => row.timestampMs != null)
      .sort((left, right) => right.timestampMs - left.timestampMs)[0]

    if (latestFailure) {
      const disposition = String(latestFailure?.disposition ?? 'none').toLowerCase()
      const tone = disposition === 'reject' ? 'risk' : disposition === 'quarantine' ? 'watch' : 'info'
      events.push({
        timestampMs: latestFailure.timestampMs,
        category: 'Failure',
        tone,
        title: 'Most recent failure milestone',
        detail: `${formatCount(latestFailure?.count)} messages with disposition ${disposition || 'none'} from ${latestFailure?.source_ip ?? 'unknown source'}.`,
      })
    }

    const checklistUpdatedMs = parseIsoToMs(checklist?.updated_at)
    if (checklistUpdatedMs) {
      const done = toNumber(checklistProgress?.done, 0)
      const total = Math.max(0, toNumber(checklistProgress?.total, 0))
      const percent = total > 0 ? Math.round((done / total) * 100) : 0
      const tone = percent >= 100 ? 'good' : percent >= 50 ? 'ops' : 'watch'

      events.push({
        timestampMs: checklistUpdatedMs,
        category: 'Investigation',
        tone,
        title: 'Checklist progress updated',
        detail: `${done}/${total} checklist steps complete (${percent}%).`,
      })
    }

    for (const section of ['summary', 'sources', 'failures', 'trend']) {
      const status = domainDataStatus?.[section] ?? {}
      const updatedAt = toNumber(status?.lastUpdatedAt, 0)
      if (updatedAt <= 0) {
        continue
      }

      events.push({
        timestampMs: updatedAt,
        category: 'Ops',
        tone: status?.error ? 'risk' : status?.loading ? 'watch' : 'ops',
        title: `${sectionName(section)} data refreshed`,
        detail: status?.error
          ? `Latest refresh returned an error: ${status.error}`
          : `${sectionName(section)} payload was refreshed for the current investigation context.`,
      })
    }

    return events
      .sort((left, right) => right.timestampMs - left.timestampMs)
      .slice(0, 14)
  })
</script>

<section class="timeline-panel" aria-label={`Investigation timeline for ${domain || 'domain'}`}>
  <div class="timeline-head">
    <p class="timeline-eyebrow">Timeline view</p>
    <h2>Domain investigation timeline</h2>
    <p class="timeline-copy">
      Combined timeline of trend movement, source pressure, policy posture, and ingest refresh milestones.
    </p>
  </div>

  {#if timelineEvents.length === 0}
    <p class="timeline-empty">No timeline milestones are available yet for this domain.</p>
  {:else}
    <ol class="timeline-list">
      {#each timelineEvents as event}
        <li class={`timeline-item tone-${event.tone}`}>
          <div class="timeline-marker" aria-hidden="true"></div>
          <div class="timeline-body">
            <p class="timeline-title">{event.title}</p>
            <p class="timeline-detail">{event.detail}</p>
            <p class="timeline-meta">{event.category} · {formatTimelineTime(event.timestampMs)}</p>
          </div>
        </li>
      {/each}
    </ol>
  {/if}
</section>

<style>
  .timeline-panel {
    margin: 0 1.5rem;
    border: 1px solid #dbe7f3;
    border-radius: 14px;
    background: #ffffff;
    padding: 0.75rem;
    display: grid;
    gap: 0.55rem;
  }

  .timeline-head {
    display: grid;
    gap: 0.2rem;
  }

  .timeline-eyebrow {
    font-size: 0.68rem;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: #64748b;
    font-weight: 700;
  }

  h2 {
    font-size: 0.94rem;
    color: #0f172a;
  }

  .timeline-copy {
    color: #475569;
    font-size: 0.82rem;
    line-height: 1.42;
  }

  .timeline-empty {
    border: 1px dashed #cbd5e1;
    border-radius: 10px;
    background: #f8fafc;
    color: #475569;
    font-size: 0.8rem;
    padding: 0.65rem;
  }

  .timeline-list {
    list-style: none;
    display: grid;
    gap: 0.42rem;
    padding: 0;
    margin: 0;
  }

  .timeline-item {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    gap: 0.5rem;
    align-items: start;
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    background: #f8fafc;
    padding: 0.5rem;
  }

  .timeline-marker {
    width: 0.68rem;
    height: 0.68rem;
    border-radius: 999px;
    margin-top: 0.18rem;
    background: #64748b;
    border: 2px solid #ffffff;
    box-shadow: 0 0 0 1px #cbd5e1;
  }

  .timeline-item.tone-risk .timeline-marker {
    background: #dc2626;
  }

  .timeline-item.tone-watch .timeline-marker {
    background: #d97706;
  }

  .timeline-item.tone-good .timeline-marker {
    background: #16a34a;
  }

  .timeline-item.tone-ops .timeline-marker {
    background: #0369a1;
  }

  .timeline-item.tone-info .timeline-marker {
    background: #475569;
  }

  .timeline-body {
    display: grid;
    gap: 0.2rem;
  }

  .timeline-title {
    color: #0f172a;
    font-size: 0.82rem;
    font-weight: 700;
    line-height: 1.35;
  }

  .timeline-detail {
    color: #334155;
    font-size: 0.79rem;
    line-height: 1.4;
  }

  .timeline-meta {
    color: #64748b;
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    font-weight: 620;
  }

  @media (max-width: 720px) {
    .timeline-panel {
      margin-inline: 1rem;
    }
  }
</style>
