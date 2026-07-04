<script>
  import GlobalOverview from '../GlobalOverview.svelte'

  let {
    overview = { totals: {}, domains: [] },
    loading = false,
    error = null,
    lastUpdatedAt = null,
    staleAfterMs = 3 * 60 * 1000,
    selectedDomain = '',
    dateRange = null,
    onRetryOverview = () => {},
    onSelectDomain = () => {}
  } = $props()
</script>

<section class="workspace-panel">
  <div class="section-header">
    <div>
      <p class="section-eyebrow">Fleet view</p>
      <h1>All monitored domains</h1>
      <p class="section-copy">
        Start here to detect risk across every domain, then open one domain row for deeper investigation.
      </p>
    </div>
  </div>

  <GlobalOverview
    {overview}
    {loading}
    {error}
    {lastUpdatedAt}
    {staleAfterMs}
    {selectedDomain}
    {dateRange}
    {onRetryOverview}
    onSelectDomain={(domain, handoff) => onSelectDomain(domain, handoff)}
  />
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

  @media (max-width: 720px) {
    .section-header {
      padding-inline: 1rem;
      flex-direction: column;
      align-items: stretch;
    }
  }
</style>
