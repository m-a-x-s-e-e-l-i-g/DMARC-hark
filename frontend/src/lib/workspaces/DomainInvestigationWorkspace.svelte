<script>
  import Svelecte from 'svelecte'
  import { onMount, tick } from 'svelte'
  import InsightsPanel from '../InsightsPanel.svelte'
  import SummaryCards from '../SummaryCards.svelte'
  import Charts from '../Charts.svelte'
  import SourcesTable from '../SourcesTable.svelte'
  import FailuresTable from '../FailuresTable.svelte'
  import ReportExplainer from '../ReportExplainer.svelte'
  import GeoPanel from '../GeoPanel.svelte'
  import SourceDrilldownPanel from '../SourceDrilldownPanel.svelte'
  import DomainInvestigationTimeline from '../DomainInvestigationTimeline.svelte'
  import { isTimestampInDateRange, parseTrendDateToTimestamp } from '../dateRange.js'
  import {
    deleteDomainChecklist,
    deleteSourceTrustOverride,
    getDomainChecklists,
    getSourceTrustOverrides,
    saveDomainChecklist,
    saveSourceTrustOverride,
  } from '../api.js'

  const CHECKLIST_TEMPLATE = [
    {
      id: 'freshness',
      label: 'Confirm latest DMARC report window is current',
      done: false,
      note: '',
    },
    {
      id: 'policy',
      label: 'Review DMARC policy mode and enforcement percent',
      done: false,
      note: '',
    },
    {
      id: 'sources',
      label: 'Investigate unknown or risky sources',
      done: false,
      note: '',
    },
    {
      id: 'failures',
      label: 'Inspect recent failure records and alignment gaps',
      done: false,
      note: '',
    },
    {
      id: 'actions',
      label: 'Capture mitigation owner and next action',
      done: false,
      note: '',
    },
  ]

  const HANDOFF_FOCUS_VALUES = new Set(['summary', 'policy', 'sources', 'failures', 'trend', 'drilldown'])

  let {
    domains = [],
    selectedDomain = '',
    loading = false,
    summary = null,
    sources = [],
    failures = [],
    trend = [],
    handoff = null,
    dateRange = null,
    domainDataStatus = {
      summary: { loading: false, error: null, lastUpdatedAt: null },
      sources: { loading: false, error: null, lastUpdatedAt: null },
      failures: { loading: false, error: null, lastUpdatedAt: null },
      trend: { loading: false, error: null, lastUpdatedAt: null }
    },
    staleAfterMs = 3 * 60 * 1000,
    onRetrySummary = () => {},
    onRetrySources = () => {},
    onRetryFailures = () => {},
    onRetryTrend = () => {},
    onSelectDomain = () => {}
  } = $props()

  let selectedSource = $state(null)
  let sourceTrustOverrides = $state({})
  let checklistEntries = $state({})
  let checklistSavingByDomain = $state({})
  let drilldownDomain = ''
  let lastAppliedHandoffKey = ''

  let summarySectionEl = $state(null)
  let trendSectionEl = $state(null)
  let sourcesSectionEl = $state(null)
  let failuresSectionEl = $state(null)
  let drilldownSectionEl = $state(null)

  const pickerValue = $derived(
    domains.includes(selectedDomain) ? selectedDomain : null
  )

  const filteredFailures = $derived.by(() => {
    if (!dateRange || !dateRange.valid) {
      return failures
    }

    return failures.filter((row) => {
      const ts = Number(row?.date_begin)
      return Number.isFinite(ts) && isTimestampInDateRange(ts, dateRange)
    })
  })

  const filteredTrend = $derived.by(() => {
    if (!dateRange || !dateRange.valid) {
      return trend
    }

    return trend.filter((row) => {
      const ts = parseTrendDateToTimestamp(row?.date)
      return ts !== null && isTimestampInDateRange(ts, dateRange)
    })
  })

  const trustAwareSources = $derived.by(() => {
    return (Array.isArray(sources) ? sources : []).map((row) => {
      const override = sourceTrustOverrides?.[row.source_ip]
      const trust = override?.trust ?? (row.is_known_source ? 'known' : 'unknown')
      return {
        ...row,
        trust,
      }
    })
  })

  const activeChecklist = $derived.by(() => {
    if (!selectedDomain) {
      return {
        state: normalizeChecklistState({}),
        updated_at: null,
        updated_by: null,
      }
    }

    return getChecklistEntry(selectedDomain)
  })

  const checklistProgress = $derived.by(() => {
    const steps = Array.isArray(activeChecklist?.state?.steps)
      ? activeChecklist.state.steps
      : []

    const doneCount = steps.filter((step) => step.done).length
    return {
      done: doneCount,
      total: steps.length,
      percent: steps.length > 0 ? Math.round((doneCount / steps.length) * 100) : 0,
    }
  })

  const checklistSaving = $derived(
    Boolean(selectedDomain && checklistSavingByDomain?.[selectedDomain])
  )

  const activeHandoff = $derived.by(() => {
    if (!selectedDomain || !handoff || typeof handoff !== 'object') {
      return null
    }

    const handoffDomain = typeof handoff.domain === 'string' ? handoff.domain.trim() : ''
    const domain = handoffDomain || selectedDomain
    if (domain !== selectedDomain) {
      return null
    }

    const sourceIpRaw = handoff.sourceIp ?? handoff.source_ip
    const sourceIp = typeof sourceIpRaw === 'string' && sourceIpRaw.trim()
      ? sourceIpRaw.trim()
      : null

    const cue = typeof handoff.cue === 'string' ? handoff.cue.trim() : ''

    return {
      domain: selectedDomain,
      focus: normalizeHandoffFocus(handoff.focus),
      sourceIp,
      cue,
      origin: normalizeHandoffOrigin(handoff.origin),
    }
  })

  async function loadSourceTrustOverrides() {
    try {
      const payload = await getSourceTrustOverrides()
      const entries = payload?.entries
      sourceTrustOverrides = entries && typeof entries === 'object' ? entries : {}
    } catch {
      sourceTrustOverrides = {}
    }
  }

  async function loadDomainChecklists() {
    try {
      const payload = await getDomainChecklists()
      const entries = payload?.entries
      if (!entries || typeof entries !== 'object') {
        checklistEntries = {}
        return
      }

      const normalized = {}
      for (const [domain, entry] of Object.entries(entries)) {
        if (!domain || !entry || typeof entry !== 'object') {
          continue
        }

        normalized[domain] = {
          state: normalizeChecklistState(entry.state),
          updated_at: entry.updated_at ?? null,
          updated_by: entry.updated_by ?? null,
        }
      }

      checklistEntries = normalized
    } catch {
      checklistEntries = {}
    }
  }

  async function updateSourceTrust(sourceIp, trust) {
    if (!sourceIp) {
      return
    }

    const previousState = sourceTrustOverrides

    if (!trust || trust === 'unknown') {
      const next = { ...sourceTrustOverrides }
      delete next[sourceIp]
      sourceTrustOverrides = next

      try {
        await deleteSourceTrustOverride({ sourceIp })
      } catch {
        sourceTrustOverrides = previousState
      }
      return
    }

    const nextState = {
      ...sourceTrustOverrides,
      [sourceIp]: {
        trust,
        updated_at: new Date().toISOString(),
      },
    }

    sourceTrustOverrides = nextState

    try {
      await saveSourceTrustOverride({ sourceIp, trust })
    } catch {
      sourceTrustOverrides = previousState
    }
  }

  function updateSourceTrustFromUI(sourceIp, trust) {
    void updateSourceTrust(sourceIp, trust)
  }

  function inspectSource(source) {
    selectedSource = source ?? null
    void jumpToFocusSection('drilldown')
  }

  function clearSelectedSource() {
    selectedSource = null
  }

  function toBoolean(value) {
    if (value === true || value === false) {
      return value
    }

    const normalized = String(value ?? '').trim().toLowerCase()
    return normalized === '1' || normalized === 'true' || normalized === 'yes' || normalized === 'on'
  }

  function normalizeChecklistStep(step, index) {
    const source = step && typeof step === 'object' ? step : {}
    const fallbackId = `step_${index + 1}`

    const rawId = String(source.id ?? fallbackId).trim().toLowerCase()
    const id = rawId.replace(/[^a-z0-9_-]/g, '_').slice(0, 80) || fallbackId

    const rawLabel = source.label ?? source.title ?? id
    const label = String(rawLabel).trim().slice(0, 180)

    const note = String(source.note ?? '').trim().slice(0, 1200)

    return {
      id,
      label,
      done: toBoolean(source.done),
      note,
    }
  }

  function normalizeChecklistState(rawState) {
    const state = rawState && typeof rawState === 'object' ? rawState : {}
    const providedSteps = Array.isArray(state.steps)
      ? state.steps.map((step, index) => normalizeChecklistStep(step, index))
      : []

    const byId = new Map(providedSteps.map((step) => [step.id, step]))
    const templateIds = new Set(CHECKLIST_TEMPLATE.map((step) => step.id))

    const mergedSteps = CHECKLIST_TEMPLATE.map((template) => {
      const existing = byId.get(template.id)
      return existing
        ? { ...template, ...existing }
        : { ...template }
    })

    for (const step of providedSteps) {
      if (!templateIds.has(step.id)) {
        mergedSteps.push(step)
      }
    }

    const summaryNote = typeof state.summary_note === 'string'
      ? state.summary_note.trim().slice(0, 4000)
      : ''

    const sourceIp = typeof state.source_ip === 'string' && state.source_ip.trim()
      ? state.source_ip.trim().slice(0, 120)
      : null

    const cue = typeof state.cue === 'string' ? state.cue.trim().slice(0, 500) : ''

    return {
      steps: mergedSteps,
      summary_note: summaryNote,
      focus: normalizeHandoffFocus(state.focus),
      source_ip: sourceIp,
      cue,
    }
  }

  function getChecklistEntry(domain) {
    if (!domain) {
      return {
        state: normalizeChecklistState({}),
        updated_at: null,
        updated_by: null,
      }
    }

    const entry = checklistEntries?.[domain]
    if (!entry || typeof entry !== 'object') {
      return {
        state: normalizeChecklistState({}),
        updated_at: null,
        updated_by: null,
      }
    }

    return {
      ...entry,
      state: normalizeChecklistState(entry.state),
    }
  }

  async function persistChecklistState(domain, nextState) {
    if (!domain) {
      return
    }

    const previousEntries = checklistEntries

    checklistEntries = {
      ...checklistEntries,
      [domain]: {
        ...(getChecklistEntry(domain) ?? {}),
        state: nextState,
        updated_at: new Date().toISOString(),
      },
    }

    checklistSavingByDomain = {
      ...checklistSavingByDomain,
      [domain]: true,
    }

    try {
      const payload = await saveDomainChecklist({
        domain,
        state: nextState,
      })

      const entry = payload?.entry
      if (entry && typeof entry === 'object') {
        checklistEntries = {
          ...checklistEntries,
          [domain]: {
            state: normalizeChecklistState(entry.state),
            updated_at: entry.updated_at ?? new Date().toISOString(),
            updated_by: entry.updated_by ?? null,
          },
        }
      }
    } catch {
      checklistEntries = previousEntries
    } finally {
      const nextSaving = { ...checklistSavingByDomain }
      delete nextSaving[domain]
      checklistSavingByDomain = nextSaving
    }
  }

  function updateChecklistState(mutator) {
    if (!selectedDomain || typeof mutator !== 'function') {
      return
    }

    const domain = selectedDomain
    const current = getChecklistEntry(domain)
    const nextState = normalizeChecklistState(mutator(current.state))
    void persistChecklistState(domain, nextState)
  }

  function toggleChecklistStep(stepId, done) {
    if (!stepId) {
      return
    }

    updateChecklistState((state) => ({
      ...state,
      steps: state.steps.map((step) =>
        step.id === stepId ? { ...step, done } : step
      ),
    }))
  }

  function updateChecklistStepNote(stepId, note) {
    if (!stepId) {
      return
    }

    const normalizedNote = String(note ?? '').trim().slice(0, 1200)
    updateChecklistState((state) => ({
      ...state,
      steps: state.steps.map((step) =>
        step.id === stepId ? { ...step, note: normalizedNote } : step
      ),
    }))
  }

  function updateChecklistSummaryNote(note) {
    const summaryNote = String(note ?? '').trim().slice(0, 4000)
    updateChecklistState((state) => ({
      ...state,
      summary_note: summaryNote,
    }))
  }

  async function resetChecklistState() {
    if (!selectedDomain) {
      return
    }

    const domain = selectedDomain
    const previousEntries = checklistEntries

    const nextEntries = { ...checklistEntries }
    delete nextEntries[domain]
    checklistEntries = nextEntries

    checklistSavingByDomain = {
      ...checklistSavingByDomain,
      [domain]: true,
    }

    try {
      await deleteDomainChecklist({ domain })
    } catch {
      checklistEntries = previousEntries
    } finally {
      const nextSaving = { ...checklistSavingByDomain }
      delete nextSaving[domain]
      checklistSavingByDomain = nextSaving
    }
  }

  function normalizeHandoffFocus(value) {
    const candidate = String(value ?? '').trim().toLowerCase()
    return HANDOFF_FOCUS_VALUES.has(candidate) ? candidate : 'summary'
  }

  function normalizeHandoffOrigin(value) {
    const candidate = String(value ?? '').trim().toLowerCase()
    if (candidate === 'overview') {
      return 'overview'
    }
    if (candidate === 'queue') {
      return 'queue'
    }
    if (candidate === 'alerting') {
      return 'alerting'
    }
    if (candidate === 'domain') {
      return 'domain'
    }
    return 'external'
  }

  function focusLabel(focus) {
    const normalized = normalizeHandoffFocus(focus)
    if (normalized === 'policy') return 'Policy'
    if (normalized === 'sources') return 'Sources'
    if (normalized === 'failures') return 'Failures'
    if (normalized === 'trend') return 'Trend'
    if (normalized === 'drilldown') return 'Source drilldown'
    return 'Summary'
  }

  function originLabel(origin) {
    const normalized = normalizeHandoffOrigin(origin)
    if (normalized === 'overview') return 'Fleet overview'
    if (normalized === 'queue') return 'Needs attention queue'
    if (normalized === 'alerting') return 'Alerting workspace'
    if (normalized === 'domain') return 'Domain workspace'
    return 'external link'
  }

  function sectionElementForFocus(focus) {
    const normalized = normalizeHandoffFocus(focus)

    if (normalized === 'trend') {
      return trendSectionEl
    }

    if (normalized === 'sources') {
      return sourcesSectionEl
    }

    if (normalized === 'failures') {
      return failuresSectionEl
    }

    if (normalized === 'drilldown') {
      return drilldownSectionEl
    }

    return summarySectionEl
  }

  async function jumpToFocusSection(focus) {
    await tick()
    const section = sectionElementForFocus(focus)
    if (!section || typeof section.scrollIntoView !== 'function') {
      return
    }

    section.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  function normalizeSelectedDomain(value) {
    if (typeof value === 'string') {
      return value.trim()
    }

    if (value && typeof value === 'object') {
      const candidate = value.value ?? value.label ?? value.id ?? ''
      return typeof candidate === 'string' ? candidate.trim() : ''
    }

    return ''
  }

  function handleDomainChange(nextValue) {
    const nextDomain = normalizeSelectedDomain(nextValue)
    if (!nextDomain || nextDomain === selectedDomain) {
      return
    }

    onSelectDomain(nextDomain)
  }

  function getSectionStatus(section) {
    return domainDataStatus?.[section] ?? { loading: false, error: null, lastUpdatedAt: null }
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

  function formatChecklistUpdatedAt(value) {
    if (!value) {
      return 'Not saved yet'
    }

    const raw = String(value)
    const normalized = raw.includes('T') ? raw : raw.replace(' ', 'T')
    const withTimezone = /[zZ]|[+-]\d\d:\d\d$/.test(normalized)
      ? normalized
      : `${normalized}Z`

    const date = new Date(withTimezone)
    if (Number.isNaN(date.getTime())) {
      return raw
    }

    return date.toLocaleString([], {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    })
  }

  function isStale(timestamp) {
    if (!timestamp) {
      return true
    }

    return Date.now() - timestamp > staleAfterMs
  }

  const latestDomainRefreshAt = $derived.by(() => {
    const sections = ['summary', 'sources', 'failures', 'trend']
    const latest = sections.reduce((maxTime, section) => {
      const status = getSectionStatus(section)
      const current = Number(status.lastUpdatedAt) || 0
      return current > maxTime ? current : maxTime
    }, 0)

    return latest > 0 ? latest : null
  })

  function sectionTone(section) {
    const status = getSectionStatus(section)
    if (status.loading) {
      return 'loading'
    }

    if (status.error) {
      return 'error'
    }

    if (status.lastUpdatedAt) {
      return 'ok'
    }

    return 'idle'
  }

  onMount(() => {
    void loadSourceTrustOverrides()
    void loadDomainChecklists()
  })

  $effect(() => {
    const domain = selectedDomain
    if (domain !== drilldownDomain) {
      selectedSource = null
      drilldownDomain = domain
      lastAppliedHandoffKey = ''
    }
  })

  $effect(() => {
    const context = activeHandoff
    if (!context || !selectedDomain) {
      return
    }

    const handoffKey = `${context.domain}|${context.focus}|${context.sourceIp ?? ''}|${context.cue}`
    if (handoffKey === lastAppliedHandoffKey) {
      return
    }

    lastAppliedHandoffKey = handoffKey
    void jumpToFocusSection(context.focus)
  })

  $effect(() => {
    const context = activeHandoff
    const sourceRows = trustAwareSources

    if (!context?.sourceIp || !Array.isArray(sourceRows) || sourceRows.length === 0) {
      return
    }

    if (selectedSource?.source_ip === context.sourceIp) {
      return
    }

    const matched = sourceRows.find((row) => String(row?.source_ip ?? '').trim() === context.sourceIp)
    if (!matched) {
      return
    }

    selectedSource = matched
    void jumpToFocusSection('drilldown')
  })
</script>

<section class="workspace-panel">
  <div class="section-header domain-header">
    <div>
      <p class="section-eyebrow">Domain view</p>
      <h1>Investigate a single domain</h1>
      <p class="section-copy">
        Choose a domain here, then inspect authentication, policy impact, sources, and failure details.
      </p>
      {#if dateRange?.label}
        <p class="range-note">Window: {dateRange.label}</p>
      {/if}
    </div>

    <div class="domain-header-controls">
      {#if domains.length > 0}
        <div class="domain-picker">
          <Svelecte
            options={domains}
            value={pickerValue}
            onChange={handleDomainChange}
            class="domain-select"
            placeholder="Search domain"
            searchable={true}
            clearable={false}
          />
        </div>
      {/if}
    </div>
  </div>

  {#if selectedDomain}
    <div class="domain-status-strip">
      <span class={`refresh-chip ${isStale(latestDomainRefreshAt) ? 'stale' : 'fresh'}`}>
        {loading ? 'Refreshing domain data...' : formatRefreshAge(latestDomainRefreshAt)}
      </span>

      <div class="section-status-grid">
        <button
          class={`section-chip ${sectionTone('summary')}`}
          onclick={onRetrySummary}
          disabled={getSectionStatus('summary').loading}
          title={getSectionStatus('summary').error ?? 'Summary endpoint status'}
        >
          Summary {getSectionStatus('summary').error ? 'retry' : getSectionStatus('summary').loading ? 'loading' : 'ok'}
        </button>

        <button
          class={`section-chip ${sectionTone('sources')}`}
          onclick={onRetrySources}
          disabled={getSectionStatus('sources').loading}
          title={getSectionStatus('sources').error ?? 'Sources endpoint status'}
        >
          Sources {getSectionStatus('sources').error ? 'retry' : getSectionStatus('sources').loading ? 'loading' : 'ok'}
        </button>

        <button
          class={`section-chip ${sectionTone('failures')}`}
          onclick={onRetryFailures}
          disabled={getSectionStatus('failures').loading}
          title={getSectionStatus('failures').error ?? 'Failures endpoint status'}
        >
          Failures {getSectionStatus('failures').error ? 'retry' : getSectionStatus('failures').loading ? 'loading' : 'ok'}
        </button>

        <button
          class={`section-chip ${sectionTone('trend')}`}
          onclick={onRetryTrend}
          disabled={getSectionStatus('trend').loading}
          title={getSectionStatus('trend').error ?? 'Trend endpoint status'}
        >
          Trend {getSectionStatus('trend').error ? 'retry' : getSectionStatus('trend').loading ? 'loading' : 'ok'}
        </button>
      </div>
    </div>

    {#if activeHandoff}
      <div class="handoff-strip" aria-label="Domain handoff context">
        <div>
          <p class="handoff-eyebrow">Context handoff</p>
          <p class="handoff-copy">
            Opened from {originLabel(activeHandoff.origin)}. {activeHandoff.cue || `Start in ${focusLabel(activeHandoff.focus)}.`}
          </p>
        </div>

        <div class="handoff-actions">
          <button class="jump-btn" onclick={() => void jumpToFocusSection(activeHandoff.focus)}>
            Jump to {focusLabel(activeHandoff.focus)}
          </button>

          {#if activeHandoff.sourceIp}
            <button class="jump-btn" onclick={() => void jumpToFocusSection('drilldown')}>
              Jump to source drilldown
            </button>
          {/if}
        </div>
      </div>
    {/if}

    <section class="checklist-panel" aria-label={`Guided investigation checklist for ${selectedDomain}`}>
      <div class="checklist-head">
        <div>
          <p class="checklist-eyebrow">Guided checklist</p>
          <h2>Investigation progress</h2>
          <p class="checklist-copy">
            Follow a consistent sequence so incidents can be handed off between operators without losing context.
          </p>
        </div>

        <div class="checklist-meta">
          <span>{checklistProgress.done}/{checklistProgress.total} complete ({checklistProgress.percent}%)</span>
          <button class="tiny-btn" onclick={() => void resetChecklistState()} disabled={checklistSaving}>
            Reset checklist
          </button>
        </div>
      </div>

      <div class="checklist-grid">
        {#each activeChecklist.state.steps as step}
          <article class={`checklist-step ${step.done ? 'done' : ''}`}>
            <label class="step-label">
              <input
                type="checkbox"
                checked={step.done}
                onchange={(event) => toggleChecklistStep(step.id, event.currentTarget.checked)}
              />
              <span>{step.label}</span>
            </label>

            <textarea
              rows="2"
              value={step.note}
              placeholder="Add a quick note for this step"
              onblur={(event) => updateChecklistStepNote(step.id, event.currentTarget.value)}
            ></textarea>
          </article>
        {/each}
      </div>

      <label class="summary-note-field">
        <span>Investigation summary note</span>
        <textarea
          rows="2"
          value={activeChecklist.state.summary_note}
          placeholder="Capture the current incident status or next owner action"
          onblur={(event) => updateChecklistSummaryNote(event.currentTarget.value)}
        ></textarea>
      </label>

      <div class="checklist-foot">
        <span>Saved: {formatChecklistUpdatedAt(activeChecklist.updated_at)}</span>
        <span>{checklistSaving ? 'Saving...' : 'Shared with all operators'}</span>
      </div>
    </section>
  {/if}

  {#if loading}
    <div class="loading">Loading...</div>
  {:else if selectedDomain}
    <section class="domain-section-shell" bind:this={summarySectionEl}>
      <InsightsPanel domain={selectedDomain} {summary} sources={trustAwareSources} failures={filteredFailures} trend={filteredTrend} />
      <SummaryCards {summary} />
    </section>

    <section class="domain-section-shell" bind:this={trendSectionEl}>
      <Charts {summary} trend={filteredTrend} />
      <DomainInvestigationTimeline
        domain={selectedDomain}
        {summary}
        sources={trustAwareSources}
        failures={filteredFailures}
        trend={filteredTrend}
        checklist={activeChecklist}
        checklistProgress={checklistProgress}
        domainDataStatus={domainDataStatus}
      />
    </section>

    <section class="domain-section-shell" bind:this={sourcesSectionEl}>
      <GeoPanel sources={trustAwareSources} />
      <SourcesTable
        sources={trustAwareSources}
        onInspectSource={(source) => inspectSource(source)}
        sourceTrustOverrides={sourceTrustOverrides}
        onUpdateSourceTrust={(sourceIp, trust) => updateSourceTrustFromUI(sourceIp, trust)}
      />
    </section>

    <section class="domain-section-shell" bind:this={failuresSectionEl}>
      <FailuresTable
        failures={filteredFailures}
        sourceTrustOverrides={sourceTrustOverrides}
        onUpdateSourceTrust={(sourceIp, trust) => updateSourceTrustFromUI(sourceIp, trust)}
        onInspectSource={(source) => inspectSource(source)}
      />
    </section>

    <section class="domain-section-shell" bind:this={drilldownSectionEl}>
      <SourceDrilldownPanel
        selectedSource={selectedSource}
        failures={filteredFailures}
        trend={filteredTrend}
        onClose={clearSelectedSource}
      />
    </section>

    <section class="domain-section-shell">
      <ReportExplainer {summary} sources={trustAwareSources} failures={filteredFailures} />
    </section>
  {:else}
    <div class="empty-state">
      <p>No domains found. Run ingest or check your backend.</p>
    </div>
  {/if}
</section>

<style>
  .workspace-panel {
    display: grid;
    gap: 0.45rem;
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
    max-width: 70ch;
    line-height: 1.45;
  }

  .range-note {
    margin-top: 0.32rem;
    color: #0369a1;
    font-size: 0.8rem;
    font-weight: 620;
  }

  .domain-header-controls {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    position: relative;
    z-index: 6;
  }

  .domain-status-strip {
    margin: 0 1.5rem;
    border: 1px solid #dbe7f3;
    border-radius: 12px;
    background: #ffffff;
    padding: 0.55rem 0.65rem;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.55rem;
    flex-wrap: wrap;
  }

  .refresh-chip {
    font-size: 0.75rem;
    border-radius: 999px;
    padding: 0.22rem 0.52rem;
    border: 1px solid transparent;
    font-weight: 620;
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

  .section-status-grid {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.4rem;
  }

  .section-chip {
    border-radius: 999px;
    border: 1px solid #cbd5e1;
    background: #f8fafc;
    color: #334155;
    font-size: 0.73rem;
    font-weight: 620;
    padding: 0.22rem 0.52rem;
    cursor: pointer;
    text-transform: lowercase;
  }

  .section-chip.loading {
    background: #eff6ff;
    border-color: #bfdbfe;
    color: #1d4ed8;
  }

  .section-chip.error {
    background: #fff1f2;
    border-color: #fecdd3;
    color: #be123c;
  }

  .section-chip.ok {
    background: #f0fdf4;
    border-color: #bbf7d0;
    color: #166534;
  }

  .section-chip.idle {
    background: #f8fafc;
    border-color: #e2e8f0;
    color: #64748b;
  }

  .section-chip:disabled {
    cursor: wait;
    opacity: 0.72;
  }

  .handoff-strip {
    margin: 0 1.5rem;
    border: 1px solid #bfdbfe;
    border-radius: 12px;
    background: #f0f9ff;
    padding: 0.55rem 0.65rem;
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 0.65rem;
    flex-wrap: wrap;
  }

  .handoff-eyebrow {
    font-size: 0.68rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #0c4a6e;
  }

  .handoff-copy {
    margin-top: 0.22rem;
    color: #075985;
    font-size: 0.82rem;
    line-height: 1.42;
    max-width: 80ch;
  }

  .handoff-actions {
    display: flex;
    gap: 0.4rem;
    flex-wrap: wrap;
  }

  .jump-btn {
    border: 1px solid #93c5fd;
    border-radius: 999px;
    background: #dbeafe;
    color: #1e3a8a;
    cursor: pointer;
    font-size: 0.75rem;
    font-weight: 620;
    padding: 0.24rem 0.56rem;
  }

  .jump-btn:hover {
    background: #bfdbfe;
  }

  .checklist-panel {
    margin: 0 1.5rem;
    border: 1px solid #dbe7f3;
    border-radius: 12px;
    background: #ffffff;
    padding: 0.7rem;
    display: grid;
    gap: 0.55rem;
  }

  .checklist-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 0.6rem;
    flex-wrap: wrap;
  }

  .checklist-eyebrow {
    font-size: 0.68rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #64748b;
  }

  h2 {
    margin-top: 0.2rem;
    color: #0f172a;
    font-size: 0.94rem;
  }

  .checklist-copy {
    margin-top: 0.22rem;
    color: #475569;
    font-size: 0.82rem;
    line-height: 1.42;
    max-width: 80ch;
  }

  .checklist-meta {
    display: flex;
    align-items: center;
    gap: 0.45rem;
    color: #334155;
    font-size: 0.76rem;
    font-weight: 620;
    flex-wrap: wrap;
  }

  .checklist-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
    gap: 0.5rem;
  }

  .checklist-step {
    border: 1px solid #dbe7f3;
    border-radius: 10px;
    background: #f8fafc;
    padding: 0.5rem;
    display: grid;
    gap: 0.35rem;
  }

  .checklist-step.done {
    border-color: #bbf7d0;
    background: #f0fdf4;
  }

  .step-label {
    display: flex;
    align-items: flex-start;
    gap: 0.42rem;
    color: #0f172a;
    font-size: 0.8rem;
    font-weight: 620;
    line-height: 1.35;
  }

  .step-label input {
    margin-top: 0.1rem;
  }

  .checklist-step textarea,
  .summary-note-field textarea {
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    background: #ffffff;
    color: #0f172a;
    font-size: 0.78rem;
    line-height: 1.35;
    padding: 0.35rem 0.42rem;
    resize: vertical;
  }

  .summary-note-field {
    display: grid;
    gap: 0.2rem;
  }

  .summary-note-field span {
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    font-weight: 700;
    color: #64748b;
  }

  .checklist-foot {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 0.5rem;
    flex-wrap: wrap;
    color: #475569;
    font-size: 0.74rem;
  }

  .domain-picker {
    min-width: 220px;
    position: relative;
    z-index: 7;
  }

  .domain-picker :global(.svelecte) {
    position: relative;
    z-index: 8;
  }

  .domain-picker :global(.sv_dropdown) {
    z-index: 80 !important;
    pointer-events: auto;
  }

  .domain-picker :global(.svelecte.is-focused .sv_dropdown),
  .domain-picker :global(.svelecte.is-open .sv_dropdown) {
    z-index: 90 !important;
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

  .domain-section-shell {
    display: grid;
    gap: 0;
    scroll-margin-top: 1rem;
  }

  .loading {
    text-align: center;
    padding: 3rem;
    color: #64748b;
    font-size: 1rem;
  }

  .empty-state {
    text-align: center;
    padding: 4rem 1rem;
    color: #94a3b8;
  }

  @media (max-width: 720px) {
    .section-header {
      padding-inline: 1rem;
      flex-direction: column;
      align-items: stretch;
    }

    .domain-status-strip,
    .handoff-strip,
    .checklist-panel {
      margin-inline: 1rem;
      align-items: stretch;
    }

    .section-status-grid {
      width: 100%;
    }

    .domain-header-controls {
      width: 100%;
      flex-direction: column;
      align-items: stretch;
    }

    .domain-picker {
      width: 100%;
    }

    .handoff-actions,
    .checklist-meta,
    .checklist-foot {
      width: 100%;
      justify-content: flex-start;
    }

    .checklist-grid {
      grid-template-columns: 1fr;
    }
  }
</style>
