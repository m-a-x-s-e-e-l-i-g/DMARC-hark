<script>
  let { summary, sources = [], failures = [], trend = [], domain = '' } = $props()

  const totalMessages = $derived(summary?.total_count ?? 0)
  const passRate = $derived(summary?.pass_rate ?? 0)
  const failRate = $derived(summary?.fail_rate ?? 0)
  const failCount = $derived(summary?.fail_count ?? 0)
  const reportCount = $derived(summary?.report_count ?? 0)
  const protectedRate = $derived(summary?.protected_rate ?? 0)
  const protectedCount = $derived(summary?.protected_count ?? 0)
  const failingSourceCount = $derived(summary?.failing_source_count ?? 0)
  const policy = $derived(summary?.policy ?? {})
  const spfAlignmentGap = $derived(
    Math.max(0, Number(summary?.spf_auth_pass_rate ?? 0) - Number(summary?.spf_aligned_rate ?? 0))
  )
  const dkimAlignmentGap = $derived(
    Math.max(0, Number(summary?.dkim_auth_pass_rate ?? 0) - Number(summary?.dkim_aligned_rate ?? 0))
  )

  const sortedSources = $derived(
    [...sources].sort((left, right) => (right.total_count ?? 0) - (left.total_count ?? 0))
  )

  const topSource = $derived(sortedSources[0] ?? null)
  const riskySources = $derived(
    sortedSources.filter((source) => {
      return (source.fail_count ?? 0) > 0 || (source.reject_count ?? 0) > 0 || (source.quarantine_count ?? 0) > 0
    })
  )
  const topRiskSource = $derived(
    [...riskySources].sort(
      (left, right) => (right.fail_count ?? 0) - (left.fail_count ?? 0) || (right.total_count ?? 0) - (left.total_count ?? 0)
    )[0] ?? null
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
    if ((failRate >= 15 || failCount >= 100) && policy?.policy_p === 'none') return 'critical'
    if (failRate >= 15 || failCount >= 100) return 'attention'
    if (failRate >= 5 || riskySources.length > 0 || protectedRate < failRate) return 'attention'
    return 'healthy'
  }

  function healthTitle() {
    const tone = healthTone()
    if (tone === 'critical') return 'Mail is failing and policy is not enforcing yet'
    if (tone === 'attention') return 'Mostly healthy, with a few sender issues to clean up'
    if (tone === 'healthy') return 'Looking healthy'
    return 'Waiting for data'
  }

  function healthMessage() {
    const tone = healthTone()
    if (!totalMessages) {
      return 'Run an ingest to start seeing how this domain is performing.'
    }

    if (tone === 'critical') {
      return `${formatPercent(failRate)} of checked mail is failing DMARC, and your published policy is still set to monitor only.`
    }

    if (tone === 'attention') {
      return `${formatPercent(passRate)} of checked mail passes DMARC, but a small group of senders still needs cleanup.`
    }

    return `${formatPercent(passRate)} of checked mail passes DMARC and policy coverage looks stable.`
  }

  function policyTitle() {
    const mode = policy?.policy_p ?? 'none'
    if (mode === 'reject') return 'Failing mail should be blocked'
    if (mode === 'quarantine') return 'Failing mail should be sent to spam or review'
    return 'Policy is monitor only'
  }

  function policyMessage() {
    if (!totalMessages) {
      return 'Once reports are imported, this card will explain whether failing mail is only being watched or actively held back.'
    }

    if ((policy?.policy_p ?? 'none') === 'none') {
      return `Only ${formatPercent(protectedRate)} of observed mail is being quarantined or rejected. Reports are visible, but most failing mail is not being blocked by policy.`
    }

    if ((policy?.policy_pct ?? 100) < 100) {
      return `Policy is set to ${policy.policy_p} for ${policy.policy_pct}% of mail. Some failing mail may still get through because enforcement is only partial.`
    }

    return `${formatCount(protectedCount)} messages were quarantined or rejected in the current dataset, which suggests policy enforcement is active.`
  }

  function alignmentTitle() {
    if (spfAlignmentGap >= 10 || dkimAlignmentGap >= 10) {
      return 'Some mail is authenticated but not fully aligned'
    }

    return 'Authentication and domain alignment are close'
  }

  function alignmentMessage() {
    if (!totalMessages) {
      return 'This helps spot third-party senders that are technically sending mail, but not in a way DMARC fully trusts.'
    }

    if (dkimAlignmentGap >= spfAlignmentGap && dkimAlignmentGap >= 10) {
      return `DKIM passes on ${formatPercent(summary?.dkim_auth_pass_rate ?? 0)} of mail, but only ${formatPercent(summary?.dkim_aligned_rate ?? 0)} is aligned to ${domain}. That usually points to a sender setup issue, not an outage.`
    }

    if (spfAlignmentGap >= 10) {
      return `SPF passes on ${formatPercent(summary?.spf_auth_pass_rate ?? 0)} of mail, but only ${formatPercent(summary?.spf_aligned_rate ?? 0)} is aligned to ${domain}. This often means forwarding or a third-party sender needs configuration work.`
    }

    return 'There is no large gap between mail that authenticates and mail that aligns to your domain, which is a good sign.'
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
      <span>Policy</span>
      <strong>{policy?.policy_p ?? 'none'}</strong>
      <small>{policy?.policy_pct ?? 100}% of mail, subdomains: {policy?.policy_sp ?? 'none'}</small>
    </div>
    <div class="hero-stat secondary-stat">
      <span>Messages checked</span>
      <strong>{formatCount(totalMessages)}</strong>
      <small>Across {formatCount(reportCount)} reports</small>
    </div>
  </div>

  <div class="insight-grid">
    <article class="insight-card">
      <p class="card-label">Policy protection</p>
      <h3>{policyTitle()}</h3>
      <p>{policyMessage()}</p>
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
      <p class="card-label">Likely setup gap</p>
      <h3>{alignmentTitle()}</h3>
      <p>{alignmentMessage()}</p>
    </article>

    <article class="insight-card warn-card">
      <p class="card-label">Where to start</p>
      {#if topRiskSource}
        <h3>{topRiskSource.source_ip ?? 'Unknown source'}</h3>
        <p>
          Responsible for {formatCount(topRiskSource.fail_count ?? 0)} failing messages.
          {#if topRiskSource.header_from} It is sending as {topRiskSource.header_from}.{/if}
        </p>
      {:else if failCount > 0}
        <h3>{formatCount(failCount)} failing messages</h3>
        <p>There are DMARC failures in the current dataset, but they are not concentrated in one obvious sender.</p>
      {:else}
        <h3>No obvious issues</h3>
        <p>No sender stands out as a recurring DMARC problem right now.</p>
      {/if}
    </article>

    <article class="insight-card">
      <p class="card-label">Trend</p>
      <h3>{trendMessage()}</h3>
      <p>
        {#if recentFailures.length > 0}
          Latest failing record seen on {formatDate(recentFailures[0].date_begin)} across {formatCount(failingSourceCount)} source{failingSourceCount === 1 ? '' : 's'}.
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
    grid-template-columns: minmax(0, 1.5fr) repeat(2, minmax(190px, 0.75fr));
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

  .secondary-stat {
    background: rgba(255, 255, 255, 0.72);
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