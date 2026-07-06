<script>
  import mailCampaignsLogo from '../static/images/mailcampaigns-logo.svg'
  import sendGridLogo from '../static/images/sendgrid-logo.svg'

  let {
    sources,
    sourceTrustOverrides = {},
    onUpdateSourceTrust = () => {},
    onInspectSource = () => {},
  } = $props()
  let sourceFilter = $state('all')
  let sortMode = $state('volume_desc')

  const PROVIDER_SIGNATURES = [
    {
      id: 'sendgrid',
      label: 'SendGrid',
      logo: sendGridLogo,
      patterns: [/\bsendgrid(?:\.net)?\b/i],
    },
    {
      id: 'mailcampaigns',
      label: 'MailCampaigns',
      logo: mailCampaignsLogo,
      patterns: [/\bmailcampaigns(?:\.nl)?\b/i],
    },
  ]

  const PROVIDER_INDEX = Object.fromEntries(
    PROVIDER_SIGNATURES.map((provider) => [provider.id, provider])
  )

  function detectProviderForRow(row) {
    const haystack = [row?.envelope_from, row?.header_from]
      .filter((value) => typeof value === 'string' && value.trim())
      .join(' ')

    if (!haystack) {
      return null
    }

    for (const provider of PROVIDER_SIGNATURES) {
      if (provider.patterns.some((pattern) => pattern.test(haystack))) {
        return provider.id
      }
    }

    return null
  }

  const providerBySourceIp = $derived.by(() => {
    const scoreBySource = new Map()

    for (const row of Array.isArray(sources) ? sources : []) {
      const sourceIp = String(row?.source_ip ?? '').trim()
      if (!sourceIp) {
        continue
      }

      const providerId = detectProviderForRow(row)
      if (!providerId) {
        continue
      }

      const providerScores = scoreBySource.get(sourceIp) ?? {}
      const candidateWeight = Number(row?.total_count ?? 0)
      const weight = Number.isFinite(candidateWeight) && candidateWeight > 0 ? candidateWeight : 1
      providerScores[providerId] = (providerScores[providerId] ?? 0) + weight
      scoreBySource.set(sourceIp, providerScores)
    }

    const resolved = {}
    for (const [sourceIp, providerScores] of scoreBySource.entries()) {
      const ranked = Object.entries(providerScores)
        .filter(([, score]) => score > 0)
        .sort((a, b) => b[1] - a[1])

      if (ranked.length === 0) {
        continue
      }

      // In ties, do not assign a provider to avoid misleading branding.
      if (ranked.length > 1 && ranked[0][1] === ranked[1][1]) {
        continue
      }

      resolved[sourceIp] = ranked[0][0]
    }

    return resolved
  })

  function knownProviderBrand(row) {
    if (!isKnownSource(row)) {
      return null
    }

    const sourceIp = String(row?.source_ip ?? '').trim()
    const resolvedProvider = sourceIp ? providerBySourceIp?.[sourceIp] : null
    const providerId = resolvedProvider ?? detectProviderForRow(row)
    if (!providerId) {
      return null
    }

    return PROVIDER_INDEX[providerId] ?? null
  }

  function trustForRow(row) {
    const override = sourceTrustOverrides?.[row?.source_ip]
    if (override?.trust) {
      return override.trust
    }

    return row?.is_known_source ? 'known' : 'unknown'
  }

  function isKnownSource(row) {
    return trustForRow(row) === 'known'
  }

  const sorted = $derived.by(() => {
    const rows = sources ? [...sources] : []
    if (sortMode === 'country_asc') {
      return rows.sort((a, b) => {
        const countryA = (a.country_name ?? 'Unknown').toLowerCase()
        const countryB = (b.country_name ?? 'Unknown').toLowerCase()
        if (countryA !== countryB) return countryA.localeCompare(countryB)
        return (b.total_count ?? 0) - (a.total_count ?? 0)
      })
    }
    if (sortMode === 'country_desc') {
      return rows.sort((a, b) => {
        const countryA = (a.country_name ?? 'Unknown').toLowerCase()
        const countryB = (b.country_name ?? 'Unknown').toLowerCase()
        if (countryA !== countryB) return countryB.localeCompare(countryA)
        return (b.total_count ?? 0) - (a.total_count ?? 0)
      })
    }
    if (sortMode === 'volume_asc') {
      return rows.sort((a, b) => (a.total_count ?? 0) - (b.total_count ?? 0))
    }
    return rows.sort((a, b) => (b.total_count ?? 0) - (a.total_count ?? 0))
  })

  const filtered = $derived(
    sorted.filter((row) => {
      if (sourceFilter === 'first_party') {
        return trustForRow(row) === 'known'
      }
      if (sourceFilter === 'external') {
        return trustForRow(row) !== 'known'
      }
      if (sourceFilter === 'watchlist') {
        return trustForRow(row) === 'watchlist'
      }
      if (sourceFilter === 'suppressed') {
        return trustForRow(row) === 'suppressed'
      }
      return true
    })
  )

  const topSources = $derived(filtered.slice(0, 5))

  const alignmentWarningRows = $derived(
    sorted.filter((row) => {
      const spfAuth = Number(row.spf_auth_pass_count ?? 0)
      const spfAligned = Number(row.spf_aligned_count ?? 0)
      const dkimAuth = Number(row.dkim_auth_pass_count ?? 0)
      const dkimAligned = Number(row.dkim_aligned_count ?? 0)
      return (spfAuth > spfAligned) || (dkimAuth > dkimAligned)
    })
  )

  const suspiciousUnknownRows = $derived(
    sorted.filter((row) => {
      const hasFailures = (row.fail_count ?? 0) > 0 || (row.reject_count ?? 0) > 0 || (row.quarantine_count ?? 0) > 0
      return trustForRow(row) !== 'known' && trustForRow(row) !== 'suppressed' && hasFailures
    })
  )

  const firstPartyCount = $derived(sorted.filter((row) => trustForRow(row) === 'known').length)
  const externalCount = $derived(sorted.filter((row) => trustForRow(row) !== 'known').length)
  const watchlistCount = $derived(sorted.filter((row) => trustForRow(row) === 'watchlist').length)
  const suppressedCount = $derived(sorted.filter((row) => trustForRow(row) === 'suppressed').length)

  function isSuspicious(row) {
    return (row.fail_count ?? 0) > 0 || (row.reject_count ?? 0) > 0 || (row.quarantine_count ?? 0) > 0
  }

  function actionClass(row) {
    if ((row.reject_count ?? 0) > 0) return 'bad'
    if ((row.quarantine_count ?? 0) > 0) return 'warn'
    return 'ok'
  }

  function actionLabel(row) {
    if ((row.reject_count ?? 0) > 0) return 'Rejecting some mail'
    if ((row.quarantine_count ?? 0) > 0) return 'Quarantining some mail'
    if ((row.fail_count ?? 0) > 0) return 'Failing but monitor only'
    return 'Passing cleanly'
  }

  function passBadgeClass(passes, total) {
    if (!total) return ''
    return passes >= total ? 'ok' : 'bad'
  }

  function trustBadgeClass(row) {
    const trust = trustForRow(row)
    if (trust === 'known') return 'ok'
    if (trust === 'watchlist') return 'bad'
    if (trust === 'suppressed') return 'neutral'
    return 'warn'
  }

  function trustBadgeLabel(row) {
    const trust = trustForRow(row)
    if (trust === 'known') return 'Known sender'
    if (trust === 'watchlist') return 'Watchlisted source'
    if (trust === 'suppressed') return 'Suppressed benign source'
    return 'External or unknown source'
  }

  function updateTrust(row, trust) {
    if (!row?.source_ip) {
      return
    }

    onUpdateSourceTrust(row.source_ip, trust)
  }

  function inspectSource(row) {
    if (!row) {
      return
    }

    onInspectSource(row)
  }
</script>

<section class="table-section">
  <div class="section-head">
    <div>
      <p class="eyebrow">Sources</p>
      <h2>Who is sending the most mail</h2>
      <p class="subcopy">source_ip tells you where mail originated. Focus on unknown IPs first, then verify SPF/DKIM alignment.</p>
    </div>
    <div class="filter-row" role="group" aria-label="Filter by source trust">
      <button class:active-filter={sourceFilter === 'all'} onclick={() => sourceFilter = 'all'}>
        All ({sorted.length})
      </button>
      <button class:active-filter={sourceFilter === 'first_party'} onclick={() => sourceFilter = 'first_party'}>
        Known ({firstPartyCount})
      </button>
      <button class:active-filter={sourceFilter === 'external'} onclick={() => sourceFilter = 'external'}>
        External/Unknown ({externalCount})
      </button>
      <button class:active-filter={sourceFilter === 'watchlist'} onclick={() => sourceFilter = 'watchlist'}>
        Watchlist ({watchlistCount})
      </button>
      <button class:active-filter={sourceFilter === 'suppressed'} onclick={() => sourceFilter = 'suppressed'}>
        Suppressed ({suppressedCount})
      </button>
    </div>
    <div class="sort-row">
      <label for="sources-sort">Sort by</label>
      <select id="sources-sort" bind:value={sortMode}>
        <option value="volume_desc">Volume (high to low)</option>
        <option value="volume_asc">Volume (low to high)</option>
        <option value="country_asc">Country (A-Z)</option>
        <option value="country_desc">Country (Z-A)</option>
      </select>
    </div>
  </div>
  {#if sorted.length === 0}
    <p class="empty">No source data.</p>
  {:else}
    {#if alignmentWarningRows.length > 0}
      <p class="callout warning">
        Alignment warning: {alignmentWarningRows.length} source{alignmentWarningRows.length === 1 ? '' : 's'} authenticated mail, but the authenticated domain did not fully match the visible From domain.
      </p>
    {/if}

    {#if suspiciousUnknownRows.length > 0}
      <p class="callout danger">
        Suspicious IP warning: {suspiciousUnknownRows.length} external/unknown source{ suspiciousUnknownRows.length === 1 ? '' : 's'} is sending failing mail. Review these first.
      </p>
    {/if}

    <div class="source-list">
      {#each topSources as row}
        <article class:suspicious-card={isSuspicious(row)} class="source-card">
          <div class="source-main">
            <div>
              <h3>{row.source_ip ?? 'Unknown source'}</h3>
              <p>{row.header_from ?? row.envelope_from ?? 'No sender domain shown'}</p>
            </div>
            <strong>{row.total_count ?? 0}</strong>
          </div>

          <div class="source-meta">
            <span class="badge trust-badge {trustBadgeClass(row)}">
              {#if isKnownSource(row)}
                {@const provider = knownProviderBrand(row)}
                {#if provider?.logo}
                  <img class="trust-logo" src={provider.logo} alt={provider.label} title={provider.label} />
                {/if}
              {/if}
              {trustBadgeLabel(row)}
            </span>
            <span class="badge {actionClass(row)}">{actionLabel(row)}</span>
            <span class="badge {passBadgeClass(row.pass_count, row.total_count)}">DMARC {row.pass_count ?? 0}/{row.total_count ?? 0}</span>
            <span class="badge {passBadgeClass(row.spf_aligned_count, row.total_count)}">SPF aligned {row.spf_aligned_count ?? 0}/{row.total_count ?? 0}</span>
            <span class="badge {passBadgeClass(row.dkim_aligned_count, row.total_count)}">DKIM aligned {row.dkim_aligned_count ?? 0}/{row.total_count ?? 0}</span>
            {#if isSuspicious(row)}
              <span class="warn-badge">Needs review</span>
            {/if}
          </div>

          <div class="source-actions">
            <button class="tiny-btn" onclick={() => inspectSource(row)}>Inspect</button>
            <button class="tiny-btn" onclick={() => updateTrust(row, 'known')}>Mark known</button>
            <button class="tiny-btn" onclick={() => updateTrust(row, 'watchlist')}>Watchlist</button>
            <button class="tiny-btn" onclick={() => updateTrust(row, 'suppressed')}>Suppress benign</button>
            <button class="tiny-btn" onclick={() => updateTrust(row, 'unknown')}>Clear</button>
          </div>
        </article>
      {/each}
    </div>

    <details class="details-panel">
      <summary>See all source details</summary>
      <div class="scroll">
        <table>
          <thead>
            <tr>
              <th>IP Address</th>
              <th>Trust</th>
              <th>Country</th>
              <th>Sending Domain</th>
              <th>Count</th>
              <th>Action</th>
              <th>DMARC Passes</th>
              <th>SPF Aligned</th>
              <th>DKIM Aligned</th>
              <th>Manage</th>
            </tr>
          </thead>
          <tbody>
            {#each filtered as row}
              <tr class={isSuspicious(row) ? 'suspicious' : ''}>
                <td>
                  {row.source_ip ?? '—'}
                  {#if isSuspicious(row)}
                    <span class="warn-badge">Needs review</span>
                  {/if}
                </td>
                <td>
                  <span class="badge trust-badge {trustBadgeClass(row)}">
                    {#if isKnownSource(row)}
                      {@const provider = knownProviderBrand(row)}
                      {#if provider?.logo}
                        <img class="trust-logo" src={provider.logo} alt={provider.label} title={provider.label} />
                      {/if}
                    {/if}
                    {trustBadgeLabel(row)}
                  </span>
                </td>
                <td>{row.country_name ?? 'Unknown'}</td>
                <td>{row.header_from ?? row.envelope_from ?? '—'}</td>
                <td>{row.total_count ?? '—'}</td>
                <td>
                  <span class="badge {actionClass(row)}">{actionLabel(row)}</span>
                </td>
                <td>
                  <span class="badge {passBadgeClass(row.pass_count, row.total_count)}">{row.pass_count ?? 0} / {row.total_count ?? 0}</span>
                </td>
                <td>
                  <span class="badge {passBadgeClass(row.spf_aligned_count, row.total_count)}">{row.spf_aligned_count ?? 0} / {row.total_count ?? 0}</span>
                </td>
                <td>
                  <span class="badge {passBadgeClass(row.dkim_aligned_count, row.total_count)}">{row.dkim_aligned_count ?? 0} / {row.total_count ?? 0}</span>
                </td>
                <td>
                  <div class="manage-actions">
                    <button class="tiny-btn" onclick={() => inspectSource(row)}>Inspect</button>
                    <button class="tiny-btn" onclick={() => updateTrust(row, 'known')}>Known</button>
                    <button class="tiny-btn" onclick={() => updateTrust(row, 'watchlist')}>Watch</button>
                    <button class="tiny-btn" onclick={() => updateTrust(row, 'suppressed')}>Suppress</button>
                    <button class="tiny-btn" onclick={() => updateTrust(row, 'unknown')}>Clear</button>
                  </div>
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    </details>
  {/if}
</section>

<style>
  .table-section {
    padding: 0 1.5rem 1.5rem;
  }

  .section-head {
    margin-bottom: 0.85rem;
  }

  .filter-row {
    margin-top: 0.65rem;
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
  }

  .sort-row {
    margin-top: 0.55rem;
    display: flex;
    align-items: center;
    gap: 0.5rem;
  }

  .sort-row label {
    font-size: 0.78rem;
    color: #475569;
    font-weight: 600;
  }

  .sort-row select {
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 0.25rem 0.4rem;
    background: #ffffff;
    color: #0f172a;
    font-size: 0.8rem;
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

  .eyebrow {
    font-size: 0.74rem;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: #64748b;
  }

  h2 {
    font-size: 1.15rem;
    font-weight: 700;
    color: #1e293b;
    margin-top: 0.18rem;
  }

  .subcopy {
    margin-top: 0.2rem;
    color: #64748b;
    font-size: 0.92rem;
  }

  .source-list {
    display: grid;
    gap: 0.85rem;
  }

  .callout {
    margin-bottom: 0.8rem;
    padding: 0.68rem 0.82rem;
    border-radius: 10px;
    font-size: 0.85rem;
    line-height: 1.45;
    border: 1px solid transparent;
  }

  .callout.warning {
    background: #fff9ec;
    border-color: #fcd9a1;
    color: #92400e;
  }

  .callout.danger {
    background: #fff1f2;
    border-color: #fecdd3;
    color: #9f1239;
  }

  .source-card {
    display: grid;
    gap: 0.8rem;
    padding: 1rem 1.05rem;
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 16px;
    box-shadow: 0 10px 24px rgba(15, 23, 42, 0.05);
  }

  .suspicious-card {
    background: #fffdf7;
    border-color: #f4d7a3;
  }

  .source-main {
    display: flex;
    align-items: start;
    justify-content: space-between;
    gap: 1rem;
  }

  .source-main h3 {
    font-size: 1rem;
    color: #0f172a;
  }

  .source-main p {
    margin-top: 0.15rem;
    color: #64748b;
    font-size: 0.9rem;
  }

  .source-main strong {
    font-size: 1.5rem;
    line-height: 1;
    color: #0f172a;
  }

  .source-meta {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
  }

  .source-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.35rem;
  }

  .details-panel {
    margin-top: 0.95rem;
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 16px;
    overflow: hidden;
    box-shadow: 0 10px 24px rgba(15, 23, 42, 0.05);
  }

  .details-panel summary {
    cursor: pointer;
    list-style: none;
    padding: 0.95rem 1.05rem;
    font-weight: 600;
    color: #1e293b;
  }

  .details-panel summary::-webkit-details-marker {
    display: none;
  }

  .scroll {
    overflow-x: auto;
    border-top: 1px solid #e2e8f0;
  }

  table {
    width: 100%;
    border-collapse: collapse;
    background: #fff;
    font-size: 0.85rem;
  }

  th {
    background: #f8fafc;
    color: #64748b;
    font-size: 0.75rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    padding: 0.65rem 0.9rem;
    text-align: left;
    border-bottom: 1px solid #e2e8f0;
  }

  td {
    padding: 0.6rem 0.9rem;
    border-bottom: 1px solid #f1f5f9;
    color: #334155;
    white-space: nowrap;
  }

  tr:last-child td {
    border-bottom: none;
  }

  tr.suspicious td {
    background: #fffbeb;
  }

  tr.suspicious:hover td {
    background: #fef3c7;
  }

  tr:not(.suspicious):hover td {
    background: #f8fafc;
  }

  .badge {
    display: inline-block;
    padding: 0.15rem 0.5rem;
    border-radius: 4px;
    font-size: 0.75rem;
    font-weight: 500;
  }

  .trust-badge {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
  }

  .trust-logo {
    width: 0.78rem;
    height: 0.78rem;
    object-fit: contain;
    flex-shrink: 0;
  }

  .badge.ok {
    background: #dcfce7;
    color: #15803d;
  }

  .badge.bad {
    background: #fee2e2;
    color: #b91c1c;
  }

  .badge.warn {
    background: #fef9c3;
    color: #a16207;
  }

  .badge.neutral {
    background: #e2e8f0;
    color: #334155;
  }

  .warn-badge {
    display: inline-block;
    font-size: 0.72rem;
    color: #d97706;
    font-weight: 700;
  }

  .tiny-btn {
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    background: #f8fafc;
    color: #1e293b;
    cursor: pointer;
    font-size: 0.72rem;
    font-weight: 620;
    padding: 0.2rem 0.44rem;
    white-space: nowrap;
  }

  .tiny-btn:hover {
    background: #e2e8f0;
  }

  .manage-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.26rem;
  }

  .empty {
    color: #94a3b8;
    font-size: 0.9rem;
  }

  @media (max-width: 720px) {
    .table-section {
      padding-inline: 1rem;
    }

    .source-main {
      flex-direction: column;
    }
  }
</style>
