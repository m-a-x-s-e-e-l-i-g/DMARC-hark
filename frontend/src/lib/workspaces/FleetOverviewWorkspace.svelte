<script>
  import GlobalOverview from '../GlobalOverview.svelte'

  let {
    overview = { totals: {}, domains: [] },
    selectedDomain = '',
    onSelectDomain = () => {},
    onOpenDomainWorkspace = () => {}
  } = $props()
</script>

<section class="workspace-panel">
  <div class="section-header">
    <div>
      <p class="section-eyebrow">Fleet view</p>
      <h1>All monitored domains</h1>
      <p class="section-copy">Start here to detect which domains need a deeper investigation.</p>
    </div>
    <button class="action-btn secondary-btn" onclick={onOpenDomainWorkspace}>
      Go to domain investigation
    </button>
  </div>

  <GlobalOverview
    {overview}
    {selectedDomain}
    onSelectDomain={(domain) => onSelectDomain(domain)}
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
