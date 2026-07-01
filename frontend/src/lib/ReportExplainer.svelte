<script>
  let { summary = null, sources = [], failures = [] } = $props()

  const latestReport = $derived(summary?.latest_report ?? null)
  const suspiciousUnknownCount = $derived(
    sources.filter((row) => {
      const hasFailures = (row.fail_count ?? 0) > 0 || (row.reject_count ?? 0) > 0 || (row.quarantine_count ?? 0) > 0
      return !row.is_known_source && hasFailures
    }).length
  )

  const alignmentIssueCount = $derived(
    sources.filter((row) => {
      const spfAuth = Number(row.spf_auth_pass_count ?? 0)
      const spfAligned = Number(row.spf_aligned_count ?? 0)
      const dkimAuth = Number(row.dkim_auth_pass_count ?? 0)
      const dkimAligned = Number(row.dkim_aligned_count ?? 0)
      return spfAuth > spfAligned || dkimAuth > dkimAligned
    }).length
  )

  const hasFailureReason = $derived(
    failures.some((row) => Boolean(row.override_reason_type || row.override_reason_comment))
  )

  const fieldRows = [
    {
      field: 'org_name',
      tellsYou: 'The organization generating the report',
      matters: 'Helps you confirm which mailbox provider/receiver observed the traffic'
    },
    {
      field: 'email',
      tellsYou: 'Contact address for the reporting organization',
      matters: 'Useful for verification or troubleshooting'
    },
    {
      field: 'report_id',
      tellsYou: 'Unique identifier for the report',
      matters: 'Helps you reference and track specific reports over time'
    },
    {
      field: 'date_range',
      tellsYou: 'Time period covered by the report',
      matters: 'Confirms the timeframe for the results'
    },
    {
      field: 'source_ip',
      tellsYou: 'IP address that sent the email',
      matters: 'Core field for identifying known vs unknown sending sources'
    },
    {
      field: 'count',
      tellsYou: 'Number of emails from that source',
      matters: 'Helps you prioritize investigations by volume'
    },
    {
      field: 'header_from',
      tellsYou: 'Domain in the visible From header',
      matters: 'This is the domain DMARC protects and evaluates alignment against'
    },
    {
      field: 'disposition',
      tellsYou: 'Action taken under DMARC (none/quarantine/reject)',
      matters: 'Shows how receivers handled the messages based on your policy'
    },
    {
      field: 'spf',
      tellsYou: 'SPF authentication result (pass/fail)',
      matters: 'Tells you whether SPF succeeded for that source'
    },
    {
      field: 'dkim',
      tellsYou: 'DKIM authentication result (pass/fail)',
      matters: 'Tells you whether DKIM succeeded for that source'
    },
    {
      field: 'envelope_from',
      tellsYou: 'Domain used for SPF evaluation (Return-Path/Mail From)',
      matters: 'Needed to diagnose SPF alignment failures'
    },
    {
      field: 'dkim_domain',
      tellsYou: 'Domain used to sign DKIM (d= value)',
      matters: 'Needed to diagnose DKIM alignment failures'
    },
    {
      field: 'selector',
      tellsYou: 'DKIM selector used',
      matters: 'Helps pinpoint which DKIM key is failing or misconfigured'
    }
  ]

  function formatDateRange(begin, end) {
    if (!begin && !end) {
      return 'Not available yet'
    }

    const beginValue = begin
      ? new Date(begin * 1000).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
      : 'Unknown start'
    const endValue = end
      ? new Date(end * 1000).toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
      : 'Unknown end'

    return `${beginValue} to ${endValue}`
  }
</script>

<section class="explainer">
  <div class="intro">
    <p class="eyebrow">How to read DMARC reports</p>
    <h2>Simple explanations for every important field</h2>
    <p class="lead">
      source_ip = where mail came from. policy_evaluated/disposition = what DMARC decided. SPF and DKIM show pass/fail authentication checks.
    </p>
  </div>

  <div class="warning-grid">
    <article class="warning-card">
      <h3>Alignment warning</h3>
      <p>
        Alignment problems happen when the sending domain does not match the authenticated domain.
        {#if alignmentIssueCount > 0}
          We currently see {alignmentIssueCount} source{alignmentIssueCount === 1 ? '' : 's'} with this pattern.
        {:else}
          No clear alignment warnings are visible right now.
        {/if}
      </p>
    </article>

    <article class="warning-card danger">
      <h3>Suspicious source warning</h3>
      <p>
        Unknown sending IPs that fail DMARC can indicate spoofing or unapproved tools.
        {#if suspiciousUnknownCount > 0}
          We currently see {suspiciousUnknownCount} suspicious external/unknown source{suspiciousUnknownCount === 1 ? '' : 's'}.
        {:else}
          No suspicious external failing source is currently flagged.
        {/if}
      </p>
    </article>

    <article class="warning-card">
      <h3>RUA and RUF context</h3>
      <p>
        RUA aggregate reports provide volume and authentication trends. RUF forensic/failure reports can include why an unauthorized message failed.
        {#if hasFailureReason}
          Failure reasons are present in your current data and shown in the Failures section.
        {:else}
          Failure reasons will appear in the Failures section when receivers include them.
        {/if}
      </p>
    </article>
  </div>

  {#if latestReport}
    <article class="latest-meta">
      <h3>Latest report metadata</h3>
      <p>
        org_name: <strong>{latestReport.org_name || 'Unknown'}</strong> | email: <strong>{latestReport.email || 'Unknown'}</strong>
      </p>
      <p>
        report_id: <strong>{latestReport.report_id || 'Unknown'}</strong> | date_range: <strong>{formatDateRange(latestReport.date_begin, latestReport.date_end)}</strong>
      </p>
    </article>
  {/if}

  <div class="field-table-wrap">
    <table>
      <thead>
        <tr>
          <th>Field</th>
          <th>What it tells you</th>
          <th>Why it matters</th>
        </tr>
      </thead>
      <tbody>
        {#each fieldRows as row}
          <tr>
            <td>{row.field}</td>
            <td>{row.tellsYou}</td>
            <td>{row.matters}</td>
          </tr>
        {/each}
      </tbody>
    </table>
  </div>

  <article class="takeaways">
    <h3>Key takeaways</h3>
    <ul>
      <li>DMARC reporting helps detect phishing, spoofing, and unauthorized use of your domain.</li>
      <li>RUA gives broad aggregate visibility; RUF gives detail on individual failed messages when available.</li>
      <li>Raw XML is hard to review manually, so this dashboard translates report data into practical checks.</li>
      <li>Enable reporting with a DNS record using rua (and optionally ruf) so you can monitor and improve mail security.</li>
      <li>Start investigations with high-volume unknown source_ip entries and any alignment failures.</li>
    </ul>
  </article>
</section>

<style>
  .explainer {
    margin: 1rem 1.5rem;
    padding: 1rem 1.05rem;
    border-radius: 18px;
    border: 1px solid #dbe4f0;
    background: linear-gradient(135deg, #ffffff 0%, #f7fbff 100%);
    box-shadow: 0 12px 26px rgba(15, 23, 42, 0.06);
    display: grid;
    gap: 0.95rem;
  }

  .eyebrow {
    font-size: 0.72rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: #64748b;
  }

  h2 {
    margin-top: 0.2rem;
    font-size: 1.08rem;
    color: #0f172a;
  }

  .lead {
    margin-top: 0.3rem;
    color: #334155;
    line-height: 1.45;
    font-size: 0.92rem;
    max-width: 72ch;
  }

  .warning-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 0.75rem;
  }

  .warning-card,
  .latest-meta,
  .takeaways {
    border: 1px solid #e2e8f0;
    border-radius: 12px;
    background: #ffffff;
    padding: 0.72rem 0.78rem;
  }

  .warning-card.danger {
    background: #fff7f7;
    border-color: #fecaca;
  }

  .warning-card h3,
  .latest-meta h3,
  .takeaways h3 {
    font-size: 0.95rem;
    color: #0f172a;
  }

  .warning-card p,
  .latest-meta p {
    margin-top: 0.3rem;
    color: #475569;
    line-height: 1.4;
    font-size: 0.86rem;
  }

  .field-table-wrap {
    overflow-x: auto;
    border: 1px solid #e2e8f0;
    border-radius: 12px;
    background: #ffffff;
  }

  table {
    width: 100%;
    border-collapse: collapse;
    min-width: 720px;
  }

  th {
    text-align: left;
    padding: 0.62rem 0.72rem;
    border-bottom: 1px solid #e2e8f0;
    background: #f8fafc;
    font-size: 0.73rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: #64748b;
  }

  td {
    padding: 0.62rem 0.72rem;
    border-bottom: 1px solid #f1f5f9;
    color: #334155;
    font-size: 0.84rem;
    line-height: 1.4;
    vertical-align: top;
  }

  tr:last-child td {
    border-bottom: none;
  }

  .takeaways ul {
    margin-top: 0.35rem;
    list-style: disc;
    padding-left: 1.15rem;
    color: #334155;
    display: grid;
    gap: 0.25rem;
    font-size: 0.86rem;
    line-height: 1.45;
  }

  @media (max-width: 720px) {
    .explainer {
      margin-inline: 1rem;
    }
  }
</style>
