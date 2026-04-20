<script>
  let { summary, sources = [], failures = [], trend = [], domain = '' } = $props()

  const totalMessages = $derived(summary?.total_count ?? 0)
  const passRate = $derived(summary?.pass_rate ?? 0)
  const failRate = $derived(summary?.pass_rate != null ? Math.max(0, 100 - Number(summary.pass_rate)) : 0)
  const failCount = $derived(summary?.fail_count ?? 0)
  const reportCount = $derived(summary?.report_count ?? 0)

  const sortedSources = $derived(
    [...sources].sort((left, right) => (right.total_count ?? 0) - (left.total_count ?? 0))
  )

  const topSource = $derived(sortedSources[0] ?? null)
  const riskySources = $derived(
    sortedSources.filter((source) => {
      const total = source.total_count ?? 0
      return (
        (source.disposition && source.disposition !== 'none') ||
        (source.spf_pass ?? total) < total ||
        (source.dkim_pass ?? total) < total
      )
    })
  )

  const recentFailures = $derived(
    [...failures]
      .sort((left, right) => (right.date_begin ?? 0) - (left.date_begin ?? 0))
      .slice(0, 3)
  )

  const sortedTrend = $derived([...trend].sort((left, right) => left.date.localeCompare(right.date)))
  const recentTrend = $derived(sortedTrend.slice(-2))

  function formatPercent(value) {
    return `${Number(value ?? 0).toFixed(1)}%`
  }

  function formatCount(value) {
    return Number(value ?? 0).toLocaleString()
  }

  function formatDate(value) {
    if (!value) return 'recently'
    return new Date(value * 1000).toLocaleDateString(undefined, {
      month: 'short',
      day: 'numeric'
    })
  }

  function healthTone() {
    if (!totalMessages) return 'quiet'
    if (failRate >= 15 || failCount >= 100) return 'critical'
    if (failRate >= 5 || riskySources.length > 0) return 'attention'
    return 'healthy'
  }

  function healthTitle() {
    const tone = healthTone()
    if (tone === 'critical') return 'Needs quick attention'
    if (tone === 'attention') return 'Mostly healthy, with some issues'
    if (tone === 'healthy') return 'Looking healthy'
    return 'Waiting for data'
  }

  function healthMessage() {
    const tone = healthTone()
    if (!totalMessages) {
      return 'Run an ingest to start seeing how this domain is performing.'
    }

    if (tone === 'critical') {
      return `${formatPercent(failRate)} of checked mail is failing DMARC. Start with the flagged sources below.`
    }

    if (tone === 'attention') {
      return `${formatPercent(passRate)} of checked mail passes cleanly, but a few senders still need review.`
    }

    return `${formatPercent(passRate)} of checked mail passes cleanly. Nothing urgent stands out right now.`
  }

  function trendMessage() {
    if (recentTrend.length < 2) {
      return 'Not enough history yet to spot a pattern.'
    }

    const previous = recentTrend[0].fail_count ?? 0
    const current = recentTrend[1].fail_count ?? 0

    if (current > previous) {
      return `Failures are rising compared with ${recentTrend[0].date}.`
    }

    if (current < previous) {
      return `Failures are easing compared with ${recentTrend[0].date}.`
    }

    return 'Failure volume is steady.'
  }
</script>

<section class="insights-panel">
  <div class={`hero ${healthTone()}`}>
    <div>
      <p class="eyebrow">Overview</p>
      <h1>{domain || 'Selected domain'}</h1>
      <h2>{healthTitle()}</h2>
      <p class="summary-copy">{healthMessage()}</p>
    </div>
    <div class="hero-stat">
      <span>Messages checked</span>
      <strong>{formatCount(totalMessages)}</strong>
      <small>Across {formatCount(reportCount)} reports</small>
    </div>
  </div>

  <div class="insight-grid">
    <article class="insight-card">
      <p class="card-label">What is going well</p>
      <h3>{formatPercent(passRate)} passed cleanly</h3>
      <p>SPF passed for {formatPercent(summary?.spf_pass_rate ?? 0)} and DKIM passed for {formatPercent(summary?.dkim_pass_rate ?? 0)}.</p>
    </article>

    <article class="insight-card">
      <p class="card-label">Main sending source</p>
      {#if topSource}
        <h3>{topSource.source_ip ?? 'Unknown source'}</h3>
        <p>Sent {formatCount(topSource.total_count)} messages{#if topSource.header_from} for {topSource.header_from}{/if}.</p>
      {:else}
        <h3>No source data yet</h3>
        <p>Run an ingest to see who is sending on behalf of this domain.</p>
      {/if}
    </article>

    <article class="insight-card warn-card">
      <p class="card-label">What needs a look</p>
      {#if riskySources.length > 0}
        <h3>{riskySources.length} source{riskySources.length === 1 ? '' : 's'} flagged</h3>
        <p>{riskySources[0].source_ip ?? 'A source'} is the first place to review.</p>
      {:else if failCount > 0}
        <h3>{formatCount(failCount)} failed messages</h3>
        <p>There are failures recorded, but no single source stands out yet.</p>
      {:else}
        <h3>No obvious issues</h3>
        <p>No risky senders stand out in the latest imported data.</p>
      {/if}
    </article>

    <article class="insight-card">
      <p class="card-label">Trend</p>
      <h3>{trendMessage()}</h3>
      <p>
        {#if recentFailures.length > 0}
          Latest failure seen on {formatDate(recentFailures[0].date_begin)}.
        {:else}
          No recent failure records were found.
        {/if}
      </p>
    </article>
  </div>
</section>

<style>
  .insights-panel {
    padding: 1.25rem 1.5rem 0;
    display: grid;
    gap: 1rem;
  }

  .hero {
    display: grid;
    grid-template-columns: minmax(0, 1.7fr) minmax(220px, 0.8fr);
    gap: 1rem;
    padding: 1.3rem;
    border-radius: 20px;
    background: linear-gradient(135deg, #ffffff 0%, #f8fbff 100%);
    box-shadow: 0 18px 40px rgba(15, 23, 42, 0.08);
    border: 1px solid #dbeafe;
  }

  .hero.healthy {
    border-color: #ccefdc;
    background: linear-gradient(135deg, #ffffff 0%, #f3fbf6 100%);
  }

  .hero.attention {
    border-color: #fde68a;
    background: linear-gradient(135deg, #ffffff 0%, #fffaf0 100%);
  }

  .hero.critical {
    border-color: #fecaca;
    background: linear-gradient(135deg, #ffffff 0%, #fff5f5 100%);
  }

  .eyebrow,
  .card-label {
    font-size: 0.74rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: #64748b;
  }

  h1 {
    margin-top: 0.2rem;
    font-size: 0.95rem;
    color: #475569;
    font-weight: 600;
  }

  h2 {
    margin-top: 0.25rem;
    font-size: 1.9rem;
    line-height: 1.05;
    color: #0f172a;
  }

  .summary-copy {
    margin-top: 0.7rem;
    max-width: 58ch;
    color: #334155;
    font-size: 0.98rem;
    line-height: 1.55;
  }

  .hero-stat {
    display: grid;
    align-content: start;
    gap: 0.35rem;
    padding: 1rem;
    border-radius: 16px;
    background: rgba(255, 255, 255, 0.88);
    border: 1px solid #e2e8f0;
  }

  .hero-stat span,
  .hero-stat small {
    color: #64748b;
  }

  .hero-stat strong {
    font-size: 2rem;
    line-height: 1;
    color: #0f172a;
  }

  .insight-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 1rem;
  }

  .insight-card {
    display: grid;
    gap: 0.45rem;
    padding: 1rem 1.05rem;
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 16px;
    box-shadow: 0 10px 24px rgba(15, 23, 42, 0.05);
  }

  .warn-card {
    background: #fffdf7;
    border-color: #f5deb0;
  }

  .insight-card h3 {
    font-size: 1.05rem;
    line-height: 1.3;
    color: #0f172a;
  }

  .insight-card p {
    color: #475569;
    line-height: 1.5;
    font-size: 0.92rem;
  }

  @media (max-width: 720px) {
    .insights-panel {
      padding-inline: 1rem;
    }

    .hero {
      grid-template-columns: 1fr;
    }

    h2 {
      font-size: 1.6rem;
    }
  }
</style>