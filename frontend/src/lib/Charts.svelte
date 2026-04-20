<script>
  import { Chart, ArcElement, Tooltip, Legend, DoughnutController, CategoryScale,
           LinearScale, PointElement, LineElement, LineController, Title } from 'chart.js'
  import { onDestroy } from 'svelte'

  Chart.register(
    ArcElement, Tooltip, Legend, DoughnutController,
    CategoryScale, LinearScale, PointElement, LineElement, LineController, Title
  )

  let { summary, trend } = $props()

  let lineCanvas = $state(null)
  let lineChart = null

  function destroyCharts() {
    if (lineChart) { lineChart.destroy(); lineChart = null }
  }

  $effect(() => {
    if (!lineCanvas || !trend || trend.length === 0) return
    if (lineChart) lineChart.destroy()

    const sorted = [...trend].sort((a, b) => a.date.localeCompare(b.date))

    lineChart = new Chart(lineCanvas, {
      type: 'line',
      data: {
        labels: sorted.map((d) => d.date),
        datasets: [{
          label: 'Messages failing DMARC',
          data: sorted.map((d) => d.fail_count),
          borderColor: '#dc2626',
          backgroundColor: 'rgba(220,38,38,0.1)',
          fill: true,
          tension: 0.3,
          pointRadius: 2,
          pointHoverRadius: 4
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          title: { display: false }
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: { color: '#64748b' }
          },
          y: {
            beginAtZero: true,
            ticks: { precision: 0, color: '#64748b' },
            grid: { color: '#e2e8f0' }
          }
        }
      }
    })
  })

  onDestroy(destroyCharts)

  const totalMessages = $derived(summary?.total_count ?? 0)
  const failCount = $derived(summary?.fail_count ?? 0)
  const failRate = $derived(totalMessages ? (failCount / totalMessages) * 100 : 0)
  const protectedRate = $derived(summary?.protected_rate ?? 0)

  function formatPercent(value) {
    return `${Number(value ?? 0).toFixed(1)}%`
  }
</script>

<div class="charts">
  <div class="chart-box narrative-box">
    <p class="eyebrow">Trend</p>
    <h2>Failure pattern over time</h2>
    {#if summary && totalMessages > 0}
      <p class="lead">{formatPercent(failRate)} of checked messages failed DMARC in the current dataset, and {formatPercent(protectedRate)} were actively quarantined or rejected.</p>
    {:else}
      <p class="lead">Once data is imported, this chart helps you spot whether problems are growing or settling down.</p>
    {/if}

    {#if trend && trend.length > 0}
      <div class="chart-frame">
        <canvas bind:this={lineCanvas}></canvas>
      </div>
    {:else}
      <div class="empty">No trend data yet</div>
    {/if}
  </div>
</div>

<style>
  .charts {
    display: grid;
    gap: 1rem;
    padding: 0 1.5rem 1rem;
  }

  .chart-box {
    background: #fff;
    border: 1px solid #e2e8f0;
    border-radius: 16px;
    padding: 1rem 1.05rem;
    position: relative;
    box-shadow: 0 10px 24px rgba(15, 23, 42, 0.05);
  }

  .narrative-box {
    display: grid;
    gap: 0.45rem;
    align-content: start;
  }

  .chart-frame {
    position: relative;
    height: 280px;
    min-height: 280px;
  }

  .eyebrow {
    font-size: 0.74rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: #64748b;
  }

  h2 {
    font-size: 1.15rem;
    color: #0f172a;
  }

  .lead {
    color: #475569;
    font-size: 0.95rem;
    line-height: 1.5;
    margin-bottom: 0.35rem;
  }

  canvas {
    display: block;
    width: 100% !important;
    height: 100% !important;
  }

  .empty {
    display: flex;
    align-items: center;
    justify-content: center;
    height: 100%;
    color: #94a3b8;
    font-size: 0.9rem;
  }

  @media (max-width: 720px) {
    .charts {
      padding-inline: 1rem;
    }

    .chart-frame {
      height: 240px;
      min-height: 240px;
    }
  }
</style>
