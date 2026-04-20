<script>
  let { summary } = $props()

  const pct = (v) => (v == null ? '—' : `${Number(v).toFixed(1)}%`)
  const num = (v) => (v == null ? '—' : Number(v).toLocaleString())
</script>

<div class="cards">
  <div class="card pass">
    <div class="label">Passing DMARC</div>
    <div class="value">{pct(summary?.pass_rate)}</div>
  </div>
  <div class="card fail">
    <div class="label">Failing DMARC</div>
    <div class="value">{pct(summary?.fail_rate)}</div>
  </div>
  <div class="card">
    <div class="label">Protected By Policy</div>
    <div class="value">{pct(summary?.protected_rate)}</div>
  </div>
  <div class="card">
    <div class="label">Risky Sources</div>
    <div class="value">{num(summary?.failing_source_count)}</div>
  </div>
</div>

<style>
  .cards {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 1rem;
    padding: 1rem 1.5rem;
  }

  .card {
    background: #fff;
    border: 1px solid #e2e8f0;
    border-radius: 14px;
    padding: 1rem 1.05rem;
    box-shadow: 0 10px 24px rgba(15, 23, 42, 0.05);
  }

  .label {
    font-size: 0.75rem;
    color: #64748b;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-bottom: 0.4rem;
  }

  .value {
    font-size: 1.8rem;
    font-weight: 700;
    color: #1e293b;
  }

  .card.pass .value {
    color: #16a34a;
  }

  .card.fail .value {
    color: #dc2626;
  }

  @media (max-width: 720px) {
    .cards {
      padding-inline: 1rem;
    }
  }
</style>
