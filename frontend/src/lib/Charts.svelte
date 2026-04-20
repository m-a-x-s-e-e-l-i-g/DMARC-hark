<script>
  import { Chart, ArcElement, Tooltip, Legend, DoughnutController, CategoryScale,
           LinearScale, PointElement, LineElement, LineController, Title } from 'chart.js'
  import { onDestroy } from 'svelte'

  Chart.register(
    ArcElement, Tooltip, Legend, DoughnutController,
    CategoryScale, LinearScale, PointElement, LineElement, LineController, Title
  )

  let { summary, trend } = $props()

  let pieCanvas = $state(null)
  let lineCanvas = $state(null)
  let pieChart = null
  let lineChart = null

  function destroyCharts() {
    if (pieChart) { pieChart.destroy(); pieChart = null }
    if (lineChart) { lineChart.destroy(); lineChart = null }
  }

  $effect(() => {
    if (!pieCanvas || !summary) return
    if (pieChart) pieChart.destroy()

    const pass = summary.pass_count ?? 0
    const fail = summary.fail_count ?? 0

    pieChart = new Chart(pieCanvas, {
      type: 'doughnut',
      data: {
        labels: ['Pass', 'Fail'],
        datasets: [{
          data: [pass, fail],
          backgroundColor: ['#16a34a', '#dc2626'],
          borderWidth: 2,
          borderColor: '#fff'
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: 'bottom' },
          title: { display: true, text: 'Pass vs Fail' }
        }
      }
    })
  })

  $effect(() => {
    if (!lineCanvas || !trend || trend.length === 0) return
    if (lineChart) lineChart.destroy()

    const sorted = [...trend].sort((a, b) => a.date.localeCompare(b.date))

    lineChart = new Chart(lineCanvas, {
      type: 'line',
      data: {
        labels: sorted.map((d) => d.date),
        datasets: [{
          label: 'Failures',
          data: sorted.map((d) => d.fail_count),
          borderColor: '#dc2626',
          backgroundColor: 'rgba(220,38,38,0.1)',
          fill: true,
          tension: 0.3,
          pointRadius: 3
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: 'bottom' },
          title: { display: true, text: 'Failures Over Time' }
        },
        scales: {
          y: { beginAtZero: true, ticks: { precision: 0 } }
        }
      }
    })
  })

  onDestroy(destroyCharts)
</script>

<div class="charts">
  <div class="chart-box">
    {#if summary}
      <canvas bind:this={pieCanvas}></canvas>
    {:else}
      <div class="empty">No data</div>
    {/if}
  </div>
  <div class="chart-box">
    {#if trend && trend.length > 0}
      <canvas bind:this={lineCanvas}></canvas>
    {:else}
      <div class="empty">No trend data</div>
    {/if}
  </div>
</div>

<style>
  .charts {
    display: grid;
    grid-template-columns: 1fr 2fr;
    gap: 1rem;
    padding: 0 1.5rem 1rem;
  }

  @media (max-width: 700px) {
    .charts { grid-template-columns: 1fr; }
  }

  .chart-box {
    background: #fff;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    padding: 1rem;
    height: 280px;
    position: relative;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.06);
  }

  canvas {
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
</style>
