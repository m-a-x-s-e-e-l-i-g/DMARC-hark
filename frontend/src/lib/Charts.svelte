<script>
  import { Chart, ArcElement, Tooltip, Legend, DoughnutController, CategoryScale,
           LinearScale, PointElement, LineElement, LineController, Title, Filler } from 'chart.js'
  import { onDestroy } from 'svelte'

  Chart.register(
    ArcElement, Tooltip, Legend, DoughnutController,
    CategoryScale, LinearScale, PointElement, LineElement, LineController, Title, Filler
  )

  let { summary, trend } = $props()

  let lineCanvas = $state(null)
  let lineChart = null

  const sortedTrend = $derived.by(() => {
    const rows = Array.isArray(trend) ? trend : []
    return [...rows].sort((a, b) => String(a.date ?? '').localeCompare(String(b.date ?? '')))
  })

  const trendAnalytics = $derived.by(() => {
    const labels = []
    const failCounts = []
    const passCounts = []
    const protectedCounts = []
    const failRates = []

    const protectedRate = Number(summary?.protected_rate ?? 0) / 100

    for (const row of sortedTrend) {
      const total = Number(row?.total_count ?? 0)
      const fail = Number(row?.fail_count ?? 0)
      const pass = Math.max(0, total - fail)
      const failRate = total > 0 ? (fail / total) * 100 : 0

      labels.push(row.date)
      failCounts.push(fail)
      passCounts.push(pass)
      protectedCounts.push(Math.round(total * protectedRate))
      failRates.push(failRate)
    }

    const movingFailRates = failRates.map((_, index) => {
      const start = Math.max(0, index - 2)
      const window = failRates.slice(start, index + 1)
      const avg = window.reduce((sum, value) => sum + value, 0) / window.length
      return Number(avg.toFixed(2))
    })

    const meanFailRate = failRates.length > 0
      ? failRates.reduce((sum, value) => sum + value, 0) / failRates.length
      : 0
    const variance = failRates.length > 0
      ? failRates.reduce((sum, value) => sum + ((value - meanFailRate) ** 2), 0) / failRates.length
      : 0
    const stdDev = Math.sqrt(variance)
    const anomalyUpper = Math.min(100, meanFailRate + (stdDev * 1.4))
    const anomalyLower = Math.max(0, meanFailRate - (stdDev * 1.4))

    return {
      labels,
      failCounts,
      passCounts,
      protectedCounts,
      failRates,
      movingFailRates,
      anomalyUpper,
      anomalyLower,
      meanFailRate,
    }
  })

  function destroyCharts() {
    if (lineChart) { lineChart.destroy(); lineChart = null }
  }

  $effect(() => {
    if (!lineCanvas || trendAnalytics.labels.length === 0) return
    if (lineChart) lineChart.destroy()

    lineChart = new Chart(lineCanvas, {
      type: 'line',
      data: {
        labels: trendAnalytics.labels,
        datasets: [
          {
            label: 'Failing messages',
            data: trendAnalytics.failCounts,
            borderColor: '#dc2626',
            backgroundColor: 'rgba(220,38,38,0.12)',
            fill: true,
            yAxisID: 'yCount',
            tension: 0.25,
            pointRadius: 1.8,
            pointHoverRadius: 4,
          },
          {
            label: 'Passing messages',
            data: trendAnalytics.passCounts,
            borderColor: '#16a34a',
            backgroundColor: 'rgba(22,163,74,0.08)',
            fill: false,
            yAxisID: 'yCount',
            tension: 0.25,
            pointRadius: 1.6,
            pointHoverRadius: 3.2,
          },
          {
            label: 'Estimated policy actions',
            data: trendAnalytics.protectedCounts,
            borderColor: '#0369a1',
            backgroundColor: 'rgba(3,105,161,0.08)',
            borderDash: [5, 4],
            fill: false,
            yAxisID: 'yCount',
            tension: 0.25,
            pointRadius: 1.4,
            pointHoverRadius: 3,
          },
          {
            label: 'Fail rate %',
            data: trendAnalytics.failRates,
            borderColor: '#b45309',
            backgroundColor: 'rgba(245,158,11,0.12)',
            fill: false,
            yAxisID: 'yRate',
            tension: 0.3,
            pointRadius: 1.8,
            pointHoverRadius: 3.5,
          },
          {
            label: '3-point fail-rate avg',
            data: trendAnalytics.movingFailRates,
            borderColor: '#0f172a',
            borderDash: [7, 5],
            fill: false,
            yAxisID: 'yRate',
            tension: 0.25,
            pointRadius: 0,
            pointHoverRadius: 3,
          },
          {
            label: 'Anomaly upper band',
            data: trendAnalytics.labels.map(() => Number(trendAnalytics.anomalyUpper.toFixed(2))),
            borderColor: '#64748b',
            borderDash: [2, 4],
            fill: false,
            yAxisID: 'yRate',
            tension: 0,
            pointRadius: 0,
            pointHoverRadius: 0,
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            display: true,
            labels: {
              usePointStyle: true,
              boxWidth: 8,
              color: '#334155',
              font: {
                size: 11,
              },
            },
          },
          title: { display: false }
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: { color: '#64748b' }
          },
          yCount: {
            beginAtZero: true,
            ticks: { precision: 0, color: '#64748b' },
            grid: { color: '#e2e8f0' },
          },
          yRate: {
            beginAtZero: true,
            position: 'right',
            min: 0,
            max: 100,
            ticks: {
              color: '#64748b',
              callback: (value) => `${value}%`,
            },
            grid: {
              drawOnChartArea: false,
            },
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

    {#if trendAnalytics.labels.length > 0}
      <div class="metric-strip">
        <span>Baseline fail rate: {formatPercent(trendAnalytics.meanFailRate)}</span>
        <span>Anomaly band top: {formatPercent(trendAnalytics.anomalyUpper)}</span>
        <span>Anomaly band floor: {formatPercent(trendAnalytics.anomalyLower)}</span>
      </div>
    {/if}

    {#if trendAnalytics.labels.length > 0}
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

  .metric-strip {
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
    margin-bottom: 0.45rem;
  }

  .metric-strip span {
    border: 1px solid #dbe7f3;
    border-radius: 999px;
    background: #f8fafc;
    color: #334155;
    font-size: 0.73rem;
    font-weight: 620;
    padding: 0.22rem 0.52rem;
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
