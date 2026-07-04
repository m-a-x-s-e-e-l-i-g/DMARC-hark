<script>
  let {
    selectedSource = null,
    failures = [],
    trend = [],
    onClose = () => {},
  } = $props()

  const sourceIp = $derived(selectedSource?.source_ip ?? null)
  const senderDomain = $derived(selectedSource?.header_from ?? selectedSource?.envelope_from ?? null)

  const sourceFailures = $derived.by(() => {
    const rows = Array.isArray(failures) ? failures : []
    return rows
      .filter((row) => {
        if (sourceIp && row.source_ip === sourceIp) {
          return true
        }

        if (senderDomain && row.header_from === senderDomain) {
          return true
        }

        return false
      })
      .sort((left, right) => Number(right.date_begin ?? 0) - Number(left.date_begin ?? 0))
  })

  const timelineRows = $derived.by(() => {
    const bucket = new Map()

    for (const row of sourceFailures) {
      const rawDate = Number(row.date_begin)
      if (!Number.isFinite(rawDate) || rawDate <= 0) {
        continue
      }

      const key = new Date(rawDate * 1000).toISOString().slice(0, 10)
      const current = bucket.get(key) ?? {
        date: key,
        count: 0,
        reject_count: 0,
        quarantine_count: 0,
      }

      const rowCount = Number(row.count ?? 0)
      current.count += rowCount

      if (row.disposition === 'reject') {
        current.reject_count += rowCount
      } else if (row.disposition === 'quarantine') {
        current.quarantine_count += rowCount
      }

      bucket.set(key, current)
    }

    return [...bucket.values()].sort((left, right) => right.date.localeCompare(left.date))
  })

  const matchedTrendRows = $derived.by(() => {
    const rows = Array.isArray(trend) ? trend : []
    return [...rows]
      .sort((left, right) => String(left.date ?? '').localeCompare(String(right.date ?? '')))
      .slice(-14)
  })

  const sourceTotalCount = $derived(Number(selectedSource?.total_count ?? 0))
  const sourceFailCount = $derived(Number(selectedSource?.fail_count ?? 0))
  const sourceFailRate = $derived(sourceTotalCount > 0 ? (sourceFailCount / sourceTotalCount) * 100 : 0)

  function formatCount(value) {
    return Number(value ?? 0).toLocaleString()
  }

  function formatPercent(value) {
    return `${Number(value ?? 0).toFixed(1)}%`
  }

  function formatDate(value) {
    if (!value) {
      return 'Unknown date'
    }

    return new Date(`${value}T00:00:00`).toLocaleDateString(undefined, {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
    })
  }

  function formatFailureDate(value) {
    if (!value) {
      return 'Unknown date'
    }

    const parsed = new Date(Number(value) * 1000)
    if (Number.isNaN(parsed.getTime())) {
      return 'Unknown date'
    }

    return parsed.toLocaleDateString(undefined, {
      month: 'short',
      day: 'numeric',
      year: 'numeric',
    })
  }
</script>

{#if selectedSource}
  <section class="drilldown-panel" aria-label="Source drill-down panel">
    <div class="panel-head">
      <div>
        <p class="eyebrow">Source drill-down</p>
        <h2>{selectedSource.source_ip ?? 'Unknown source IP'}</h2>
        <p class="subcopy">
          {#if senderDomain}
            Sending as {senderDomain}
          {:else}
            No sender domain available
          {/if}
        </p>
      </div>
      <button class="close-btn" onclick={onClose}>Close</button>
    </div>

    <div class="stats-grid">
      <article>
        <p>Observed messages</p>
        <strong>{formatCount(sourceTotalCount)}</strong>
      </article>
      <article>
        <p>Failing messages</p>
        <strong>{formatCount(sourceFailCount)}</strong>
      </article>
      <article>
        <p>Fail rate</p>
        <strong>{formatPercent(sourceFailRate)}</strong>
      </article>
      <article>
        <p>Matched failure records</p>
        <strong>{formatCount(sourceFailures.length)}</strong>
      </article>
    </div>

    <div class="timeline-grid">
      <article class="timeline-card">
        <h3>Source failure timeline</h3>
        {#if timelineRows.length === 0}
          <p class="empty">No timeline entries for this source yet.</p>
        {:else}
          <div class="timeline-list">
            {#each timelineRows as row}
              <div class="timeline-row">
                <p>{formatDate(row.date)}</p>
                <p>{formatCount(row.count)} failures</p>
                <p>
                  reject {formatCount(row.reject_count)} · quarantine {formatCount(row.quarantine_count)}
                </p>
              </div>
            {/each}
          </div>
        {/if}
      </article>

      <article class="timeline-card">
        <h3>Domain trend context (last 14 points)</h3>
        {#if matchedTrendRows.length === 0}
          <p class="empty">No domain trend points available.</p>
        {:else}
          <div class="timeline-list">
            {#each matchedTrendRows as row}
              <div class="timeline-row">
                <p>{formatDate(row.date)}</p>
                <p>{formatCount(row.fail_count)} domain failures</p>
                <p>{formatCount(row.total_count)} total domain messages</p>
              </div>
            {/each}
          </div>
        {/if}
      </article>
    </div>

    <article class="details-card">
      <h3>Recent records</h3>
      {#if sourceFailures.length === 0}
        <p class="empty">No failure records match this source.</p>
      {:else}
        <div class="details-scroll">
          <table>
            <thead>
              <tr>
                <th>Date</th>
                <th>Count</th>
                <th>Disposition</th>
                <th>SPF aligned</th>
                <th>DKIM aligned</th>
                <th>Header from</th>
              </tr>
            </thead>
            <tbody>
              {#each sourceFailures.slice(0, 50) as row}
                <tr>
                  <td>{formatFailureDate(row.date_begin)}</td>
                  <td>{formatCount(row.count)}</td>
                  <td>{row.disposition ?? 'none'}</td>
                  <td>{row.spf_alignment ?? 'unknown'}</td>
                  <td>{row.dkim_alignment ?? 'unknown'}</td>
                  <td>{row.header_from ?? 'unknown'}</td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
      {/if}
    </article>
  </section>
{/if}

<style>
  .drilldown-panel {
    margin: 0 1.5rem;
    border: 1px solid #dbe7f3;
    border-radius: 14px;
    background: #ffffff;
    padding: 0.8rem;
    display: grid;
    gap: 0.7rem;
  }

  .panel-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 0.7rem;
  }

  .eyebrow {
    font-size: 0.68rem;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: #64748b;
    font-weight: 700;
  }

  h2 {
    margin-top: 0.2rem;
    color: #0f172a;
    font-size: 1rem;
  }

  .subcopy {
    margin-top: 0.25rem;
    color: #475569;
    font-size: 0.84rem;
  }

  .close-btn {
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    background: #f8fafc;
    color: #1e293b;
    cursor: pointer;
    font-size: 0.78rem;
    font-weight: 620;
    padding: 0.26rem 0.62rem;
  }

  .stats-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 0.5rem;
  }

  .stats-grid article {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    background: #f8fafc;
    padding: 0.5rem;
  }

  .stats-grid p {
    color: #64748b;
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    font-weight: 700;
  }

  .stats-grid strong {
    display: block;
    margin-top: 0.2rem;
    color: #0f172a;
    font-size: 1rem;
  }

  .timeline-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.6rem;
  }

  .timeline-card,
  .details-card {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    background: #f8fafc;
    padding: 0.6rem;
    display: grid;
    gap: 0.45rem;
  }

  h3 {
    color: #0f172a;
    font-size: 0.82rem;
  }

  .timeline-list {
    display: grid;
    gap: 0.4rem;
    max-height: 220px;
    overflow-y: auto;
  }

  .timeline-row {
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    background: #ffffff;
    padding: 0.4rem;
    display: grid;
    gap: 0.16rem;
  }

  .timeline-row p {
    color: #334155;
    font-size: 0.76rem;
    line-height: 1.3;
  }

  .details-scroll {
    overflow-x: auto;
  }

  table {
    width: 100%;
    border-collapse: collapse;
    min-width: 640px;
  }

  th,
  td {
    text-align: left;
    padding: 0.5rem 0.55rem;
    border-top: 1px solid #e2e8f0;
    font-size: 0.78rem;
    color: #334155;
    white-space: nowrap;
  }

  th {
    border-top: none;
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: #64748b;
  }

  .empty {
    color: #64748b;
    font-size: 0.8rem;
  }

  @media (max-width: 960px) {
    .stats-grid,
    .timeline-grid {
      grid-template-columns: 1fr;
    }
  }

  @media (max-width: 720px) {
    .drilldown-panel {
      margin-inline: 1rem;
    }

    .panel-head {
      flex-direction: column;
      align-items: stretch;
    }
  }
</style>
