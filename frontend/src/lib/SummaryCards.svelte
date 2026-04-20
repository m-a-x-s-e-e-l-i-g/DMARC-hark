<script>
  let { summary } = $props()

  const pct = (v) => (v == null ? '—' : `${Number(v).toFixed(1)}%`)
  const num = (v) => (v == null ? '—' : Number(v).toLocaleString())

  // fail_rate is derived from pass_rate since the backend only returns pass_rate
  const failRate = $derived(
    summary?.pass_rate != null ? (100 - Number(summary.pass_rate)).toFixed(1) + '%' : '—'
  )
</script>

<div class="cards">
  <div class="card pass">
    <div class="label">Pass Rate</div>
    <div class="value">{pct(summary?.pass_rate)}</div>
  </div>
  <div class="card fail">
    <div class="label">Fail Rate</div>
    <div class="value">{failRate}</div>
  </div>
  <div class="card">
    <div class="label">SPF Pass Rate</div>
    <div class="value">{pct(summary?.spf_pass_rate)}</div>
  </div>
  <div class="card">
    <div class="label">DKIM Pass Rate</div>
    <div class="value">{pct(summary?.dkim_pass_rate)}</div>
  </div>
  <div class="card">
    <div class="label">Total Messages</div>
    <div class="value">{num(summary?.total_count)}</div>
  </div>
  <div class="card">
    <div class="label">Reports</div>
    <div class="value">{num(summary?.report_count)}</div>
  </div>
</div>

<style>
  .cards {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
    gap: 1rem;
    padding: 1rem 1.5rem;
  }

  .card {
    background: #fff;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    padding: 1rem;
    text-align: center;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.06);
  }

  .label {
    font-size: 0.75rem;
    color: #64748b;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-bottom: 0.4rem;
  }

  .value {
    font-size: 1.6rem;
    font-weight: 700;
    color: #1e293b;
  }

  .card.pass .value {
    color: #16a34a;
  }

  .card.fail .value {
    color: #dc2626;
  }
</style>
