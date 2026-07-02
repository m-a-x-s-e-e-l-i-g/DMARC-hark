<script>
  let {
    domains = [],
    settings = null,
    insights = null,
    loading = false,
    saving = false,
    error = null,
    onSaveSettings = async () => {},
    onRefreshInsights = async () => {}
  } = $props()

  let enabled = $state(false)
  let recipientsText = $state('')
  let minAnomalyScore = $state(60)
  let minIncidentProbability = $state(0.65)
  let sendFrequency = $state('daily')
  let sendOnNewRiskySource = $state(true)
  let sendOnPolicyAdvice = $state(true)
  let domainFilter = $state('')

  const insightRows = $derived(Array.isArray(insights?.domains) ? insights.domains : [])
  const insightSummary = $derived(insights?.summary ?? {})
  const filteredInsights = $derived(
    domainFilter ? insightRows.filter((row) => row.domain === domainFilter) : insightRows
  )

  $effect(() => {
    if (!settings) {
      return
    }

    enabled = Boolean(settings.enabled)
    recipientsText = Array.isArray(settings.recipients) ? settings.recipients.join(', ') : ''
    minAnomalyScore = Number(settings.min_anomaly_score ?? 60)
    minIncidentProbability = Number(settings.min_incident_probability ?? 0.65)
    sendFrequency = String(settings.send_frequency ?? 'daily')
    sendOnNewRiskySource = Boolean(settings.send_on_new_risky_source ?? true)
    sendOnPolicyAdvice = Boolean(settings.send_on_policy_advice ?? true)
  })

  function toPercent(probability) {
    return `${Math.round(Number(probability ?? 0) * 100)}%`
  }

  function anomalyClass(level) {
    if (level === 'critical') return 'critical'
    if (level === 'watch') return 'watch'
    return 'healthy'
  }

  function formatCount(value) {
    return Number(value ?? 0).toLocaleString()
  }

  function formatFloat(value, digits = 2) {
    return Number(value ?? 0).toFixed(digits)
  }

  async function submitSettings(event) {
    event.preventDefault()

    const recipients = recipientsText
      .split(/[\n,;]+/)
      .map((value) => value.trim())
      .filter((value) => value.length > 0)

    await onSaveSettings({
      enabled,
      recipients,
      min_anomaly_score: Number(minAnomalyScore),
      min_incident_probability: Number(minIncidentProbability),
      send_frequency: sendFrequency,
      send_on_new_risky_source: sendOnNewRiskySource,
      send_on_policy_advice: sendOnPolicyAdvice,
    })
  }
</script>

<section class="workspace-panel">
  <div class="section-header">
    <div>
      <p class="section-eyebrow">Alerting view</p>
      <h1>Email alerts and AI insight triage</h1>
      <p class="section-copy">
        Configure anomaly alert emails and review explainable signals for sudden risk shifts, new risky sources, policy readiness, and next-week incident probability.
      </p>
    </div>

    <button class="action-btn secondary-btn" onclick={() => onRefreshInsights()} disabled={loading}>
      {loading ? 'Refreshing...' : 'Refresh insights'}
    </button>
  </div>

  {#if error}
    <div class="error-banner">{error}</div>
  {/if}

  <div class="alert-grid">
    <form class="settings-panel" onsubmit={submitSettings}>
      <h2>Email alert settings</h2>

      <label class="checkbox-row">
        <input type="checkbox" bind:checked={enabled} />
        <span>Enable email alerting</span>
      </label>

      <label>
        <span class="field-label">Recipient emails</span>
        <textarea
          rows="3"
          bind:value={recipientsText}
          placeholder="ops@example.com, sec@example.com"
        ></textarea>
      </label>

      <div class="field-row">
        <label>
          <span class="field-label">Minimum anomaly score</span>
          <input type="number" min="0" max="100" bind:value={minAnomalyScore} />
        </label>
        <label>
          <span class="field-label">Min incident probability</span>
          <input type="number" min="0" max="1" step="0.01" bind:value={minIncidentProbability} />
        </label>
      </div>

      <label>
        <span class="field-label">Alert frequency</span>
        <select bind:value={sendFrequency}>
          <option value="realtime">Real-time</option>
          <option value="hourly">Hourly digest</option>
          <option value="daily">Daily digest</option>
        </select>
      </label>

      <label class="checkbox-row">
        <input type="checkbox" bind:checked={sendOnNewRiskySource} />
        <span>Include newly detected risky sources</span>
      </label>

      <label class="checkbox-row">
        <input type="checkbox" bind:checked={sendOnPolicyAdvice} />
        <span>Include policy advisor recommendations</span>
      </label>

      <button class="action-btn primary-btn" type="submit" disabled={saving}>
        {saving ? 'Saving...' : 'Save alert settings'}
      </button>
    </form>

    <section class="summary-panel">
      <h2>Insight summary</h2>
      <div class="summary-grid">
        <article>
          <p>Domains analyzed</p>
          <strong>{formatCount(insightSummary.domains_analyzed)}</strong>
        </article>
        <article>
          <p>Critical anomalies</p>
          <strong class="critical-text">{formatCount(insightSummary.critical_anomalies)}</strong>
        </article>
        <article>
          <p>Watch anomalies</p>
          <strong class="watch-text">{formatCount(insightSummary.watch_anomalies)}</strong>
        </article>
        <article>
          <p>New risky sources</p>
          <strong>{formatCount(insightSummary.new_risky_sources)}</strong>
        </article>
      </div>

      <label class="domain-filter">
        <span class="field-label">Filter domain</span>
        <select bind:value={domainFilter}>
          <option value="">All domains</option>
          {#each domains as domain}
            <option value={domain}>{domain}</option>
          {/each}
        </select>
      </label>
    </section>
  </div>

  {#if loading}
    <div class="loading">Loading alerting insights...</div>
  {:else if filteredInsights.length === 0}
    <div class="empty-state">No insight data yet. Import DMARC reports and refresh insights.</div>
  {:else}
    <section class="insight-list">
      {#each filteredInsights as row}
        <article class="insight-card">
          <header>
            <div>
              <p class="domain-name">{row.domain}</p>
              <p class="incident-copy">{row.incident_explainer}</p>
            </div>
            <span class={`level-badge ${anomalyClass(row.anomaly?.level)}`}>
              {row.anomaly?.level ?? 'healthy'} · score {formatFloat(row.anomaly?.score, 0)}
            </span>
          </header>

          <div class="insight-columns">
            <section>
              <h3>Anomaly signals</h3>
              <ul>
                {#each row.anomaly?.reasons ?? [] as reason}
                  <li>{reason}</li>
                {/each}
              </ul>
            </section>

            <section>
              <h3>New risky sources</h3>
              {#if (row.new_risky_sources ?? []).length === 0}
                <p class="muted">No new risky source signatures in the last 14 days.</p>
              {:else}
                <ul>
                  {#each row.new_risky_sources as source}
                    <li>
                      {source.source_ip} / {source.header_from} · risk {formatFloat(source.risk_score, 0)} · fail {formatFloat(source.fail_rate, 1)}%
                    </li>
                  {/each}
                </ul>
              {/if}
            </section>

            <section>
              <h3>Policy advisor</h3>
              <p><strong>Current:</strong> {row.policy_advisor?.current_policy ?? 'none'}</p>
              <p><strong>Recommendation:</strong> {row.policy_advisor?.recommendation}</p>
              <p class="muted">{row.policy_advisor?.reason}</p>
              <p class="muted">Confidence: {toPercent(row.policy_advisor?.confidence)}</p>
            </section>

            <section>
              <h3>Forecast</h3>
              <p><strong>Predicted weekly fails:</strong> {formatCount(row.forecast?.predicted_fail_count_next_week)}</p>
              <p><strong>Predicted fail rate:</strong> {formatFloat(row.forecast?.predicted_fail_rate_next_week, 2)}%</p>
              <p><strong>Incident probability:</strong> {toPercent(row.forecast?.incident_probability)}</p>
            </section>
          </div>
        </article>
      {/each}
    </section>
  {/if}
</section>

<style>
  .workspace-panel {
    display: grid;
    gap: 0.7rem;
  }

  .section-header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 1rem;
    padding: 0 1.5rem;
  }

  .section-eyebrow {
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #64748b;
  }

  h1 {
    margin-top: 0.18rem;
    font-size: 1.08rem;
    color: #0f172a;
  }

  .section-copy {
    margin-top: 0.22rem;
    color: #475569;
    font-size: 0.92rem;
    max-width: 82ch;
    line-height: 1.45;
  }

  .error-banner {
    margin: 0 1.5rem;
    border: 1px solid #fecaca;
    border-radius: 12px;
    background: #fff1f2;
    color: #b91c1c;
    padding: 0.65rem 0.8rem;
    font-size: 0.87rem;
  }

  .alert-grid {
    display: grid;
    gap: 0.9rem;
    grid-template-columns: minmax(280px, 1fr) minmax(280px, 1fr);
    padding: 0 1.5rem;
  }

  .settings-panel,
  .summary-panel {
    border: 1px solid #dbe7f3;
    border-radius: 14px;
    background: #ffffff;
    padding: 0.9rem;
    display: grid;
    gap: 0.7rem;
    align-content: start;
  }

  h2 {
    font-size: 0.98rem;
    color: #0f172a;
  }

  .field-label {
    display: block;
    font-size: 0.76rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: #64748b;
    margin-bottom: 0.25rem;
  }

  .checkbox-row {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    font-size: 0.9rem;
    color: #1e293b;
  }

  input,
  textarea,
  select {
    width: 100%;
    border: 1px solid #cbd5e1;
    border-radius: 10px;
    padding: 0.5rem 0.55rem;
    font-size: 0.88rem;
    color: #0f172a;
    background: #ffffff;
  }

  textarea {
    resize: vertical;
    min-height: 74px;
  }

  .field-row {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 0.55rem;
  }

  .summary-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.55rem;
  }

  .summary-grid article {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    padding: 0.6rem;
    background: #f8fafc;
  }

  .summary-grid p {
    color: #64748b;
    font-size: 0.73rem;
    text-transform: uppercase;
    font-weight: 700;
    letter-spacing: 0.05em;
  }

  .summary-grid strong {
    display: block;
    margin-top: 0.2rem;
    color: #0f172a;
    font-size: 1.2rem;
  }

  .critical-text {
    color: #b91c1c;
  }

  .watch-text {
    color: #b45309;
  }

  .domain-filter {
    display: grid;
    gap: 0.2rem;
    margin-top: 0.2rem;
  }

  .loading,
  .empty-state {
    margin: 0 1.5rem;
    border-radius: 12px;
    border: 1px dashed #cbd5e1;
    background: #f8fafc;
    color: #475569;
    padding: 1rem;
    font-size: 0.9rem;
  }

  .insight-list {
    display: grid;
    gap: 0.7rem;
    padding: 0 1.5rem 1rem;
  }

  .insight-card {
    border: 1px solid #dbe7f3;
    border-radius: 14px;
    background: #ffffff;
    padding: 0.8rem;
    display: grid;
    gap: 0.65rem;
  }

  .insight-card header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 0.7rem;
  }

  .domain-name {
    font-size: 0.96rem;
    font-weight: 700;
    color: #0f172a;
  }

  .incident-copy {
    margin-top: 0.2rem;
    color: #475569;
    font-size: 0.86rem;
    line-height: 1.4;
  }

  .level-badge {
    border-radius: 999px;
    padding: 0.24rem 0.55rem;
    font-size: 0.75rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    white-space: nowrap;
  }

  .level-badge.critical {
    background: #fee2e2;
    color: #b91c1c;
  }

  .level-badge.watch {
    background: #fef3c7;
    color: #b45309;
  }

  .level-badge.healthy {
    background: #dcfce7;
    color: #166534;
  }

  .insight-columns {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.65rem;
  }

  .insight-columns section {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    padding: 0.6rem;
    background: #f8fafc;
    display: grid;
    gap: 0.35rem;
  }

  h3 {
    font-size: 0.82rem;
    color: #0f172a;
  }

  ul {
    margin: 0;
    padding-left: 1rem;
    color: #334155;
    font-size: 0.82rem;
    line-height: 1.45;
    display: grid;
    gap: 0.2rem;
  }

  p {
    color: #1e293b;
    font-size: 0.84rem;
    line-height: 1.4;
  }

  .muted {
    color: #64748b;
  }

  @media (max-width: 960px) {
    .alert-grid {
      grid-template-columns: 1fr;
    }

    .insight-columns {
      grid-template-columns: 1fr;
    }
  }

  @media (max-width: 720px) {
    .section-header,
    .alert-grid,
    .insight-list,
    .loading,
    .empty-state,
    .error-banner {
      padding-inline: 1rem;
      margin-inline: 1rem;
    }

    .section-header {
      margin-inline: 0;
      padding-inline: 1rem;
      flex-direction: column;
      align-items: stretch;
    }

    .alert-grid,
    .insight-list {
      margin-inline: 0;
      padding-inline: 1rem;
    }

    .field-row,
    .summary-grid {
      grid-template-columns: 1fr;
    }
  }
</style>
