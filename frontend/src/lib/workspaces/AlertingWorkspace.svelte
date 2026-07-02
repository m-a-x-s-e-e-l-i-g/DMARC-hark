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
  let capEnabled = $state(true)
  let maxAlertsPerDay = $state(30)
  let domainFilter = $state('')

  const insightRows = $derived(Array.isArray(insights?.domains) ? insights.domains : [])
  const insightSummary = $derived(insights?.summary ?? {})
  const filteredInsights = $derived(
    domainFilter ? insightRows.filter((row) => row.domain === domainFilter) : insightRows
  )
  const alertPreview = $derived(
    buildAlertPreview(filteredInsights, {
      enabled,
      minAnomalyScore,
      minIncidentProbability,
      sendOnNewRiskySource,
      sendOnPolicyAdvice,
      sendFrequency,
      capEnabled,
      maxAlertsPerDay,
    })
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

  function toNumber(value, fallback = 0) {
    const parsed = Number(value)
    return Number.isFinite(parsed) ? parsed : fallback
  }

  function clampNumber(value, minimum, maximum) {
    return Math.max(minimum, Math.min(maximum, value))
  }

  const dayLabelFormatter = new Intl.DateTimeFormat('en-GB', {
    weekday: 'short',
    day: '2-digit',
    month: 'short',
  })

  function addDays(date, days) {
    const next = new Date(date)
    next.setDate(next.getDate() + days)
    return next
  }

  function formatDayLabel(date) {
    return dayLabelFormatter.format(date)
  }

  function isActionablePolicyRecommendation(recommendation) {
    const normalized = String(recommendation ?? '').trim().toLowerCase()
    if (!normalized) {
      return false
    }
    return !normalized.startsWith('keep current')
  }

  function buildAlertPreview(rows, options = {}) {
    const domains = Array.isArray(rows) ? rows : []
    const totalDomains = domains.length
    const anomalyThreshold = clampNumber(toNumber(options.minAnomalyScore, 60), 0, 100)
    const incidentThreshold = clampNumber(toNumber(options.minIncidentProbability, 0.65), 0, 1)
    const frequency = String(options.sendFrequency ?? 'daily').toLowerCase()
    const previewEnabled = Boolean(options.enabled)
    const capIsEnabled = Boolean(options.capEnabled)
    const capLimit = Math.max(1, Math.round(toNumber(options.maxAlertsPerDay, 30)))
    const horizonDays = 7

    function projectedIncidentProbability(row, dayOffset = 0) {
      const baseIncident = toNumber(row?.forecast?.incident_probability, 0)
      const recentFailRate = toNumber(row?.anomaly?.metrics?.recent_fail_rate, 0)
      const predictedFailRate = toNumber(row?.forecast?.predicted_fail_rate_next_week, recentFailRate)
      const failDrift = clampNumber((predictedFailRate - recentFailRate) / 180, -0.22, 0.22)
      return clampNumber(baseIncident + (failDrift * dayOffset), 0, 1)
    }

    function projectedAnomalyScore(row, dayOffset = 0) {
      const baseScore = toNumber(row?.anomaly?.score, 0)
      const recentFailRate = toNumber(row?.anomaly?.metrics?.recent_fail_rate, 0)
      const baselineFailRate = toNumber(row?.anomaly?.metrics?.baseline_fail_rate, recentFailRate)
      const predictedFailRate = toNumber(row?.forecast?.predicted_fail_rate_next_week, recentFailRate)
      const incidentBase = toNumber(row?.forecast?.incident_probability, 0)
      const incidentProjected = projectedIncidentProbability(row, dayOffset)

      const failPressure = (predictedFailRate - Math.max(recentFailRate, baselineFailRate)) * 0.18 * (dayOffset + 1)
      const incidentPressure = (incidentProjected - incidentBase) * 70
      return clampNumber(baseScore + failPressure + incidentPressure, 0, 100)
    }

    function estimateAlertsPerDay(triggerHitTotal, alertingDomainCount) {
      if (triggerHitTotal <= 0 || alertingDomainCount <= 0) {
        return 0
      }

      if (frequency === 'realtime') {
        return triggerHitTotal
      }

      if (frequency === 'hourly') {
        return Math.max(alertingDomainCount, Math.min(triggerHitTotal, alertingDomainCount * 4))
      }

      return alertingDomainCount
    }

    const triggerDefinitions = [
      {
        key: 'anomaly',
        shortLabel: 'Anomaly score',
        label: `Anomaly score >= ${Math.round(anomalyThreshold)}`,
        enabled: true,
        matches: (row, dayOffset = 0) => projectedAnomalyScore(row, dayOffset) >= anomalyThreshold,
      },
      {
        key: 'incident_probability',
        shortLabel: 'Incident risk',
        label: `Incident probability >= ${Math.round(incidentThreshold * 100)}%`,
        enabled: true,
        matches: (row, dayOffset = 0) => projectedIncidentProbability(row, dayOffset) >= incidentThreshold,
      },
      {
        key: 'new_risky_sources',
        shortLabel: 'New risky source',
        label: 'New risky source signatures detected',
        enabled: Boolean(options.sendOnNewRiskySource),
        matches: (row) => Array.isArray(row?.new_risky_sources) && row.new_risky_sources.length > 0,
      },
      {
        key: 'policy_advice',
        shortLabel: 'Policy advisor',
        label: 'Policy advisor suggests a policy change',
        enabled: Boolean(options.sendOnPolicyAdvice),
        matches: (row) => isActionablePolicyRecommendation(row?.policy_advisor?.recommendation),
      },
    ]

    const triggerStats = triggerDefinitions.map((trigger) => {
      const potentialHitCount = domains.reduce(
        (count, row) => count + (trigger.matches(row, 0) ? 1 : 0),
        0
      )
      const hitCount = trigger.enabled ? potentialHitCount : 0
      const clearCount = Math.max(0, totalDomains - hitCount)
      const hitPercent = totalDomains > 0 ? (hitCount / totalDomains) * 100 : 0
      const clearPercent = totalDomains > 0 ? 100 - hitPercent : 100

      return {
        ...trigger,
        potentialHitCount,
        hitCount,
        clearCount,
        hitPercent,
        clearPercent,
      }
    })

    const domainBreakdown = domains
      .map((row) => {
        const reasons = triggerStats
          .filter((trigger) => trigger.enabled && trigger.matches(row, 0))
          .map((trigger) => ({
            key: trigger.key,
            shortLabel: trigger.shortLabel,
          }))

        return {
          domain: row?.domain ?? 'Unknown domain',
          reasons,
          reasonCount: reasons.length,
        }
      })
      .sort((a, b) => b.reasonCount - a.reasonCount || a.domain.localeCompare(b.domain))

    const activeDomainBreakdown = domainBreakdown
      .filter((entry) => entry.reasonCount > 0)
      .slice(0, 12)

    const domainsWithAlerts = domainBreakdown.filter((entry) => entry.reasonCount > 0).length
    const domainsClear = Math.max(0, totalDomains - domainsWithAlerts)
    const totalTriggerEvents = domainBreakdown.reduce(
      (count, entry) => count + entry.reasonCount,
      0
    )

    const today = new Date()
    today.setHours(0, 0, 0, 0)
    const timelineRows = []
    let weekProjectedAlerts = 0
    let weekSentAlerts = 0
    let weekBlockedAlerts = 0

    for (let dayOffset = 0; dayOffset < horizonDays; dayOffset += 1) {
      const triggerHitMap = triggerDefinitions.reduce((map, trigger) => {
        map[trigger.key] = 0
        return map
      }, {})

      let alertingDomains = 0

      for (const row of domains) {
        const dayReasonKeys = triggerDefinitions
          .filter((trigger) => trigger.enabled && trigger.matches(row, dayOffset))
          .map((trigger) => trigger.key)

        if (dayReasonKeys.length > 0) {
          alertingDomains += 1
        }

        for (const reasonKey of dayReasonKeys) {
          triggerHitMap[reasonKey] += 1
        }
      }

      const clearDomains = Math.max(0, totalDomains - alertingDomains)
      const triggerHitTotal = Object.values(triggerHitMap).reduce((sum, count) => sum + count, 0)
      const projectedAlerts = estimateAlertsPerDay(triggerHitTotal, alertingDomains)
      const sentAlerts = capIsEnabled ? Math.min(projectedAlerts, capLimit) : projectedAlerts
      const blockedAlerts = capIsEnabled ? Math.max(0, projectedAlerts - capLimit) : 0

      const triggerBreakdown = triggerDefinitions
        .map((trigger) => {
          const count = triggerHitMap[trigger.key] ?? 0
          const estimatedAlerts = triggerHitTotal > 0
            ? Math.round((count / triggerHitTotal) * projectedAlerts)
            : 0
          const blockedEstimate = projectedAlerts > 0
            ? Math.round((estimatedAlerts / projectedAlerts) * blockedAlerts)
            : 0

          return {
            key: trigger.key,
            shortLabel: trigger.shortLabel,
            count,
            estimatedAlerts,
            blockedEstimate,
          }
        })
        .filter((entry) => entry.count > 0 || entry.estimatedAlerts > 0)
        .sort((a, b) => b.estimatedAlerts - a.estimatedAlerts)

      const date = addDays(today, dayOffset)
      timelineRows.push({
        dayOffset,
        dayLabel: formatDayLabel(date),
        isoDate: date.toISOString().slice(0, 10),
        alertingDomains,
        clearDomains,
        alertDomainPercent: totalDomains > 0 ? (alertingDomains / totalDomains) * 100 : 0,
        clearDomainPercent: totalDomains > 0 ? (clearDomains / totalDomains) * 100 : 100,
        projectedAlerts,
        sentAlerts,
        blockedAlerts,
        triggerBreakdown,
      })

      weekProjectedAlerts += projectedAlerts
      weekSentAlerts += sentAlerts
      weekBlockedAlerts += blockedAlerts
    }

    const maxTimelineAlerts = Math.max(
      capLimit,
      ...timelineRows.map((row) => row.projectedAlerts),
      1
    )

    for (const row of timelineRows) {
      row.projectedBarPercent = (row.projectedAlerts / maxTimelineAlerts) * 100
      row.sentBarPercent = (row.sentAlerts / maxTimelineAlerts) * 100
      row.blockedBarPercent = (row.blockedAlerts / maxTimelineAlerts) * 100
    }

    const peakTimelineRow = timelineRows.reduce(
      (peak, row) => (!peak || row.projectedAlerts > peak.projectedAlerts ? row : peak),
      null
    )

    const avgProjectedAlerts = horizonDays > 0 ? weekProjectedAlerts / horizonDays : 0
    const avgSentAlerts = horizonDays > 0 ? weekSentAlerts / horizonDays : 0
    const avgBlockedAlerts = horizonDays > 0 ? weekBlockedAlerts / horizonDays : 0

    let estimatedVolumeLabel = 'Estimated daily digest alerts/day (7-day avg)'
    let estimatedVolumeCount = Math.round(avgProjectedAlerts)

    if (frequency === 'realtime') {
      estimatedVolumeLabel = 'Estimated realtime alert events/day (7-day avg)'
    } else if (frequency === 'hourly') {
      estimatedVolumeLabel = 'Estimated hourly digest alerts/day (7-day avg)'
    }

    if (!previewEnabled) {
      if (frequency === 'realtime') {
        estimatedVolumeLabel = 'Would send realtime alert events/day if enabled'
      } else if (frequency === 'hourly') {
        estimatedVolumeLabel = 'Would send hourly digest alerts/day if enabled'
      } else {
        estimatedVolumeLabel = 'Would send daily digest alerts/day if enabled'
      }
    }

    let frequencyAssumption = 'Assumption: daily digest sends at most one alert email per triggered domain per day.'
    if (frequency === 'hourly') {
      frequencyAssumption = 'Assumption: hourly digest condenses alerts to at most four digest emails per triggered domain per day.'
    } else if (frequency === 'realtime') {
      frequencyAssumption = 'Assumption: realtime sends one alert event per matched trigger.'
    }

    return {
      totalDomains,
      domainsWithAlerts,
      domainsClear,
      totalTriggerEvents,
      estimatedVolumeLabel,
      estimatedVolumeCount,
      frequencyAssumption,
      capEnabled: capIsEnabled,
      capLimit,
      avgProjectedAlerts,
      avgSentAlerts,
      avgBlockedAlerts,
      peakProjectedAlerts: peakTimelineRow?.projectedAlerts ?? 0,
      peakProjectedDay: peakTimelineRow?.dayLabel ?? '--',
      timelineRows,
      triggerStats,
      activeDomainBreakdown,
    }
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

  <section class="preview-panel" aria-label="Alert fire preview">
    <div class="preview-header">
      <div>
        <h2>Pre-send alert preview</h2>
        <p class="preview-copy">
          Green means no alert would be sent. Red means this domain would trigger an alert right now using your current draft settings.
        </p>
      </div>
      <span class={`preview-mode ${enabled ? 'enabled' : 'simulated'}`}>
        {enabled ? 'Alerting enabled' : 'Simulation mode (email off)'}
      </span>
    </div>

    <div class="simulator-grid" aria-label="Alert volume simulator">
      <section class="simulator-panel">
        <h3>Daily anti-spam guardrail</h3>
        <p class="simulator-copy">
          Simulate a hard daily cap so you can preview how many alerts would be sent versus suppressed.
        </p>

        <label class="checkbox-row">
          <input type="checkbox" bind:checked={capEnabled} />
          <span>Enable daily alert cap simulation</span>
        </label>

        <label>
          <span class="field-label">Max alerts per day</span>
          <input
            type="number"
            min="1"
            max="10000"
            bind:value={maxAlertsPerDay}
            disabled={!capEnabled}
          />
        </label>

        <p class="simulator-note">{alertPreview.frequencyAssumption}</p>
      </section>

      <section class="simulator-panel">
        <h3>Cap impact over next 7 days</h3>
        <div class="simulator-stats-grid">
          <article>
            <p>Projected alerts/day</p>
            <strong>{formatFloat(alertPreview.avgProjectedAlerts, 1)}</strong>
          </article>
          <article>
            <p>Sent/day after cap</p>
            <strong class="sent-text">{formatFloat(alertPreview.avgSentAlerts, 1)}</strong>
          </article>
          <article>
            <p>Blocked/day by cap</p>
            <strong class="blocked-text">{formatFloat(alertPreview.avgBlockedAlerts, 1)}</strong>
          </article>
          <article>
            <p>Peak projected day</p>
            <strong>
              {alertPreview.peakProjectedDay} ({formatCount(alertPreview.peakProjectedAlerts)})
            </strong>
          </article>
        </div>
      </section>
    </div>

    {#if alertPreview.totalDomains === 0}
      <p class="preview-empty">No domains available for simulation yet.</p>
    {:else}
      <div class="preview-summary-grid">
        <article class="preview-stat stat-alert">
          <p>Domains that would alert</p>
          <strong>{formatCount(alertPreview.domainsWithAlerts)}</strong>
        </article>
        <article class="preview-stat stat-clear">
          <p>Domains currently clear</p>
          <strong>{formatCount(alertPreview.domainsClear)}</strong>
        </article>
        <article class="preview-stat stat-volume">
          <p>{alertPreview.estimatedVolumeLabel}</p>
          <strong>{formatCount(alertPreview.estimatedVolumeCount)}</strong>
        </article>
      </div>

      <section class="timeline-panel" aria-label="7-day alert forecast">
        <div class="timeline-header">
          <h3>7-day alert volume forecast</h3>
          <p class="timeline-copy">
            Per-day simulation of projected volume, what would be sent, and what would be blocked by your cap.
          </p>
        </div>

        <div class="timeline-list">
          {#each alertPreview.timelineRows as dayRow}
            <article class="timeline-row">
              <div class="timeline-row-head">
                <p class="timeline-day">{dayRow.dayLabel}</p>
                <p class="timeline-day-meta">{dayRow.isoDate}</p>
              </div>

              <div
                class="timeline-stack"
                role="img"
                aria-label={`Projected ${dayRow.projectedAlerts}, sent ${dayRow.sentAlerts}, blocked ${dayRow.blockedAlerts}`}
              >
                <span
                  class="timeline-projected"
                  style={`width: ${dayRow.projectedBarPercent.toFixed(2)}%`}
                ></span>
                <span
                  class="timeline-sent"
                  style={`width: ${dayRow.sentBarPercent.toFixed(2)}%`}
                ></span>
                {#if dayRow.blockedAlerts > 0}
                  <span
                    class="timeline-blocked"
                    style={`width: ${dayRow.blockedBarPercent.toFixed(2)}%`}
                  ></span>
                {/if}
              </div>

              <div class="timeline-row-counts">
                <p>
                  <span>Projected:</span>
                  <strong>{formatCount(dayRow.projectedAlerts)}</strong>
                </p>
                <p>
                  <span>Sent:</span>
                  <strong class="sent-text">{formatCount(dayRow.sentAlerts)}</strong>
                </p>
                <p>
                  <span>Blocked:</span>
                  <strong class="blocked-text">{formatCount(dayRow.blockedAlerts)}</strong>
                </p>
              </div>

              {#if dayRow.triggerBreakdown.length > 0}
                <div class="timeline-trigger-breakdown">
                  {#each dayRow.triggerBreakdown.slice(0, 3) as breakdown}
                    <span>
                      {breakdown.shortLabel}: {formatCount(breakdown.estimatedAlerts)}
                    </span>
                  {/each}
                </div>
              {/if}
            </article>
          {/each}
        </div>

        <div class="timeline-legend">
          <span><i class="legend-dot legend-amber"></i>Projected alerts</span>
          <span><i class="legend-dot legend-blue"></i>Sent after cap</span>
          <span><i class="legend-dot legend-slate"></i>Blocked by cap</span>
        </div>
      </section>

      <div class="preview-legend">
        <span><i class="legend-dot legend-red"></i>Would trigger</span>
        <span><i class="legend-dot legend-green"></i>No alert</span>
      </div>

      <div class="trigger-chart">
        {#each alertPreview.triggerStats as trigger}
          <article class={`trigger-row ${trigger.enabled ? '' : 'trigger-disabled'}`}>
            <div class="trigger-row-copy">
              <p class="trigger-label">{trigger.label}</p>
              {#if trigger.enabled}
                <p class="trigger-subcopy">
                  {formatCount(trigger.hitCount)} of {formatCount(alertPreview.totalDomains)} domains would trigger this.
                </p>
              {:else if trigger.potentialHitCount > 0}
                <p class="trigger-subcopy">
                  Off right now. {formatCount(trigger.potentialHitCount)} domain(s) would trigger this if enabled.
                </p>
              {:else}
                <p class="trigger-subcopy">Off right now.</p>
              {/if}
            </div>

            <div
              class="trigger-bar"
              role="img"
              aria-label={`${trigger.label}: ${trigger.hitCount} trigger, ${trigger.clearCount} clear`}
            >
              <span class="bar-hit" style={`width: ${trigger.hitPercent.toFixed(2)}%`}></span>
              <span class="bar-clear" style={`width: ${trigger.clearPercent.toFixed(2)}%`}></span>
            </div>

            <p class="trigger-ratio">
              <strong>{formatCount(trigger.hitCount)}</strong>
              <span>/ {formatCount(alertPreview.totalDomains)}</span>
            </p>
          </article>
        {/each}
      </div>

      {#if alertPreview.activeDomainBreakdown.length > 0}
        <section class="trigger-domain-list">
          <h3>Who would alert right now and why</h3>
          <div class="trigger-domain-grid">
            {#each alertPreview.activeDomainBreakdown as row}
              <article>
                <p class="trigger-domain-name">{row.domain}</p>
                <div class="trigger-tags">
                  {#each row.reasons as reason}
                    <span class={`trigger-tag reason-${reason.key}`}>{reason.shortLabel}</span>
                  {/each}
                </div>
              </article>
            {/each}
          </div>
        </section>
      {:else}
        <p class="preview-all-clear">No domains cross your current alert thresholds.</p>
      {/if}
    {/if}
  </section>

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
    align-items: flex-start;
    gap: 0.5rem;
    font-size: 0.9rem;
    color: #1e293b;
  }

  .checkbox-row input[type='checkbox'] {
    width: 0.98rem;
    min-width: 0.98rem;
    height: 0.98rem;
    margin-top: 0.08rem;
    flex: 0 0 auto;
    accent-color: #0284c7;
  }

  .checkbox-row span {
    flex: 1 1 auto;
  }

  input:not([type='checkbox']),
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

  .preview-panel {
    margin: 0 1.5rem;
    border: 1px solid #dbe7f3;
    border-radius: 14px;
    background: #ffffff;
    padding: 0.85rem;
    display: grid;
    gap: 0.7rem;
  }

  .preview-header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 0.8rem;
  }

  .preview-copy {
    margin-top: 0.2rem;
    color: #475569;
    font-size: 0.85rem;
  }

  .preview-mode {
    border-radius: 999px;
    padding: 0.28rem 0.62rem;
    font-size: 0.74rem;
    font-weight: 700;
    white-space: nowrap;
  }

  .preview-mode.enabled {
    background: #dcfce7;
    color: #166534;
  }

  .preview-mode.simulated {
    background: #e2e8f0;
    color: #334155;
  }

  .preview-empty,
  .preview-all-clear {
    border: 1px dashed #cbd5e1;
    border-radius: 10px;
    padding: 0.7rem;
    color: #475569;
    background: #f8fafc;
    font-size: 0.85rem;
  }

  .simulator-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.6rem;
  }

  .simulator-panel {
    border: 1px solid #dbe7f3;
    border-radius: 10px;
    background: #f8fafc;
    padding: 0.62rem;
    display: grid;
    gap: 0.45rem;
    align-content: start;
  }

  .simulator-copy {
    color: #64748b;
    font-size: 0.8rem;
    line-height: 1.45;
  }

  .simulator-note {
    color: #475569;
    font-size: 0.76rem;
    line-height: 1.45;
    border-left: 3px solid #93c5fd;
    padding-left: 0.5rem;
    background: #eff6ff;
    border-radius: 0 8px 8px 0;
    padding-block: 0.3rem;
  }

  .simulator-stats-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.45rem;
  }

  .simulator-stats-grid article {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    background: #ffffff;
    padding: 0.5rem;
  }

  .simulator-stats-grid p {
    color: #64748b;
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    font-weight: 700;
  }

  .simulator-stats-grid strong {
    display: block;
    margin-top: 0.2rem;
    font-size: 1rem;
    color: #0f172a;
  }

  .sent-text {
    color: #0369a1;
  }

  .blocked-text {
    color: #475569;
  }

  .preview-summary-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0.55rem;
  }

  .preview-stat {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    padding: 0.58rem;
    background: #f8fafc;
  }

  .preview-stat p {
    color: #64748b;
    font-size: 0.72rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    font-weight: 700;
  }

  .preview-stat strong {
    display: block;
    margin-top: 0.18rem;
    color: #0f172a;
    font-size: 1.14rem;
  }

  .preview-stat.stat-alert strong {
    color: #b91c1c;
  }

  .preview-stat.stat-clear strong {
    color: #166534;
  }

  .preview-legend {
    display: flex;
    align-items: center;
    gap: 1rem;
    color: #64748b;
    font-size: 0.78rem;
    font-weight: 600;
  }

  .preview-legend span {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
  }

  .legend-dot {
    width: 0.58rem;
    height: 0.58rem;
    border-radius: 999px;
    display: inline-block;
  }

  .legend-red {
    background: #dc2626;
  }

  .legend-green {
    background: #16a34a;
  }

  .legend-amber {
    background: #d97706;
  }

  .legend-blue {
    background: #0369a1;
  }

  .legend-slate {
    background: #475569;
  }

  .timeline-panel {
    border: 1px solid #dbe7f3;
    border-radius: 10px;
    background: #f8fafc;
    padding: 0.62rem;
    display: grid;
    gap: 0.55rem;
  }

  .timeline-header {
    display: grid;
    gap: 0.2rem;
  }

  .timeline-copy {
    color: #64748b;
    font-size: 0.8rem;
  }

  .timeline-list {
    display: grid;
    gap: 0.42rem;
  }

  .timeline-row {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    background: #ffffff;
    padding: 0.48rem;
    display: grid;
    gap: 0.34rem;
  }

  .timeline-row-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
  }

  .timeline-day {
    color: #0f172a;
    font-size: 0.82rem;
    font-weight: 700;
  }

  .timeline-day-meta {
    color: #64748b;
    font-size: 0.73rem;
  }

  .timeline-stack {
    display: flex;
    align-items: center;
    height: 0.78rem;
    border-radius: 999px;
    overflow: hidden;
    border: 1px solid #dbe7f3;
    background: #fef3c7;
  }

  .timeline-projected,
  .timeline-sent,
  .timeline-blocked {
    flex: 0 0 auto;
    height: 100%;
  }

  .timeline-projected {
    background: linear-gradient(90deg, #f59e0b, #d97706);
  }

  .timeline-sent {
    background: linear-gradient(90deg, #38bdf8, #0369a1);
    margin-left: -1px;
  }

  .timeline-blocked {
    background: linear-gradient(90deg, #94a3b8, #475569);
    margin-left: -1px;
  }

  .timeline-row-counts {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0.3rem;
  }

  .timeline-row-counts p {
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    background: #f8fafc;
    padding: 0.3rem 0.36rem;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.3rem;
    font-size: 0.74rem;
  }

  .timeline-row-counts span {
    color: #64748b;
  }

  .timeline-row-counts strong {
    color: #0f172a;
    font-size: 0.77rem;
  }

  .timeline-trigger-breakdown {
    display: flex;
    flex-wrap: wrap;
    gap: 0.25rem;
  }

  .timeline-trigger-breakdown span {
    border: 1px solid #dbe7f3;
    border-radius: 999px;
    background: #f1f5f9;
    color: #334155;
    padding: 0.16rem 0.45rem;
    font-size: 0.7rem;
    font-weight: 600;
  }

  .timeline-legend {
    display: flex;
    flex-wrap: wrap;
    gap: 0.7rem;
    color: #64748b;
    font-size: 0.76rem;
    font-weight: 600;
  }

  .timeline-legend span {
    display: inline-flex;
    align-items: center;
    gap: 0.32rem;
  }

  .trigger-chart {
    display: grid;
    gap: 0.5rem;
  }

  .trigger-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 220px auto;
    gap: 0.65rem;
    align-items: center;
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    padding: 0.55rem;
    background: #f8fafc;
  }

  .trigger-row.trigger-disabled {
    background: #f1f5f9;
    border-color: #cbd5e1;
  }

  .trigger-row-copy {
    display: grid;
    gap: 0.18rem;
  }

  .trigger-label {
    color: #0f172a;
    font-size: 0.83rem;
    font-weight: 650;
  }

  .trigger-subcopy {
    color: #64748b;
    font-size: 0.77rem;
  }

  .trigger-bar {
    display: flex;
    height: 0.74rem;
    border-radius: 999px;
    overflow: hidden;
    border: 1px solid #dbe7f3;
    background: #ecfdf3;
  }

  .bar-hit {
    flex: 0 0 auto;
    background: linear-gradient(90deg, #f87171, #dc2626);
  }

  .bar-clear {
    flex: 0 0 auto;
    background: linear-gradient(90deg, #34d399, #16a34a);
  }

  .trigger-ratio {
    white-space: nowrap;
    color: #334155;
    font-size: 0.82rem;
  }

  .trigger-ratio strong {
    color: #b91c1c;
    font-size: 0.9rem;
  }

  .trigger-domain-list {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    background: #f8fafc;
    padding: 0.65rem;
    display: grid;
    gap: 0.45rem;
  }

  .trigger-domain-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 0.45rem;
  }

  .trigger-domain-grid article {
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    background: #ffffff;
    padding: 0.52rem;
    display: grid;
    gap: 0.35rem;
  }

  .trigger-domain-name {
    color: #0f172a;
    font-size: 0.82rem;
    font-weight: 700;
  }

  .trigger-tags {
    display: flex;
    flex-wrap: wrap;
    gap: 0.28rem;
  }

  .trigger-tag {
    border-radius: 999px;
    padding: 0.18rem 0.5rem;
    font-size: 0.7rem;
    font-weight: 700;
    letter-spacing: 0.03em;
  }

  .trigger-tag.reason-anomaly {
    background: #fee2e2;
    color: #b91c1c;
  }

  .trigger-tag.reason-incident_probability {
    background: #fecaca;
    color: #991b1b;
  }

  .trigger-tag.reason-new_risky_sources {
    background: #fef3c7;
    color: #92400e;
  }

  .trigger-tag.reason-policy_advice {
    background: #ffedd5;
    color: #9a3412;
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

    .simulator-grid,
    .simulator-stats-grid {
      grid-template-columns: 1fr;
    }

    .preview-summary-grid {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }

    .timeline-row-counts {
      grid-template-columns: 1fr;
    }

    .trigger-row {
      grid-template-columns: minmax(0, 1fr);
      gap: 0.45rem;
    }

    .trigger-domain-grid {
      grid-template-columns: 1fr;
    }

    .insight-columns {
      grid-template-columns: 1fr;
    }
  }

  @media (max-width: 720px) {
    .section-header,
    .alert-grid,
    .preview-panel,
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
    .preview-panel,
    .insight-list {
      margin-inline: 0;
      padding-inline: 1rem;
    }

    .field-row,
    .summary-grid,
    .preview-summary-grid {
      grid-template-columns: 1fr;
    }
  }
</style>
