<script>
  import { onDestroy, onMount, tick } from 'svelte'
  import L from 'leaflet'
  import 'leaflet/dist/leaflet.css'

  let { sources = [] } = $props()

  let mapContainer = $state(null)
  let map = null
  let markersLayer = null
  let mapReady = $state(false)
  let mapTileError = $state(false)

  const mappableRows = $derived.by(() => {
    return sources
      .map((row) => {
        const latitude = Number(row.latitude)
        const longitude = Number(row.longitude)
        const countryName = String(row.country_name ?? '').trim()
        const countryCode = String(row.country_code ?? '').trim().toUpperCase()

        return {
          ...row,
          latitude,
          longitude,
          countryName,
          countryCode,
        }
      })
      .filter((row) => {
        if (!Number.isFinite(row.latitude) || !Number.isFinite(row.longitude)) {
          return false
        }

        if (Math.abs(row.latitude) > 90 || Math.abs(row.longitude) > 180) {
          return false
        }

        if (!row.countryName || row.countryName.toLowerCase() === 'unknown') {
          return false
        }

        if (!row.countryCode || row.countryCode === '--') {
          return false
        }

        return true
      })
  })

  function markerColor(row) {
    return row.is_known_source ? '#16a34a' : '#ea580c'
  }

  function markerPopup(row) {
    const ip = row.source_ip ?? 'Unknown IP'
    const country = row.countryName || 'Unknown country'
    const count = Number(row.total_count ?? 0).toLocaleString()
    return `<strong>${ip}</strong><br>${country}<br>Messages: ${count}`
  }

  function resetMapView() {
    if (!map) {
      return
    }

    map.setView([22, 8], 2, { animate: false })
  }

  function renderMarkers(rows) {
    if (!markersLayer || !map) {
      return
    }

    markersLayer.clearLayers()

    if (!rows || rows.length === 0) {
      resetMapView()
      return
    }

    const latLngs = []
    for (const row of rows) {
      const marker = L.circleMarker([row.latitude, row.longitude], {
        radius: 6,
        color: '#ffffff',
        weight: 1,
        fillColor: markerColor(row),
        fillOpacity: 0.95,
      })
      marker.bindPopup(markerPopup(row))
      markersLayer.addLayer(marker)
      latLngs.push([row.latitude, row.longitude])
    }

    const bounds = L.latLngBounds(latLngs)
    if (bounds.isValid()) {
      map.fitBounds(bounds.pad(0.25), {
        animate: false,
        maxZoom: 6,
      })
    }
  }

  onMount(async () => {
    if (!mapContainer || typeof window === 'undefined') {
      return
    }

    map = L.map(mapContainer, {
      zoomControl: true,
      scrollWheelZoom: true,
      worldCopyJump: true,
      minZoom: 1,
    })

    resetMapView()

    const tileLayer = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; OpenStreetMap contributors',
      maxZoom: 19,
      detectRetina: true,
    })

    tileLayer.on('tileerror', () => {
      mapTileError = true
    })

    tileLayer.addTo(map)
    markersLayer = L.layerGroup().addTo(map)

    mapReady = true
    await tick()
    map.invalidateSize()
    renderMarkers(mappableRows)
  })

  onDestroy(() => {
    if (map) {
      map.remove()
      map = null
      markersLayer = null
      mapReady = false
    }
  })

  $effect(() => {
    const rows = mappableRows
    if (!mapReady) {
      return
    }

    renderMarkers(rows)
  })

  const countryRows = $derived.by(() => {
    const bucket = new Map()
    for (const row of sources) {
      const countryName = row.country_name ?? 'Unknown'
      const countryCode = row.country_code ?? '--'
      const key = `${countryName}|${countryCode}`
      if (!bucket.has(key)) {
        bucket.set(key, {
          country_name: countryName,
          country_code: countryCode,
          source_count: 0,
          total_count: 0,
          known_count: 0,
          unknown_count: 0,
        })
      }

      const entry = bucket.get(key)
      entry.source_count += 1
      entry.total_count += Number(row.total_count ?? 0)
      if (row.is_known_source) {
        entry.known_count += Number(row.total_count ?? 0)
      } else {
        entry.unknown_count += Number(row.total_count ?? 0)
      }
    }

    return [...bucket.values()].sort((a, b) => {
      const byCountry = a.country_name.localeCompare(b.country_name)
      if (byCountry !== 0) return byCountry
      return b.total_count - a.total_count
    })
  })
</script>

<section class="geo-panel">
  <div class="section-head">
    <div>
      <p class="eyebrow">Geolocation</p>
      <h2>Where your sending IPs are located</h2>
      <p class="subcopy">Dots show source IP locations. Country list is sorted by country name.</p>
    </div>
  </div>

  <div class="geo-grid">
    <article class="map-card">
      <h3>Source map</h3>
      <div class="map-area" role="img" aria-label="Source IP geolocation map">
        <div class="leaflet-map" bind:this={mapContainer}></div>

        {#if mapTileError}
          <p class="map-empty warning">Map tiles failed to load. Check network access for basemap tiles.</p>
        {:else if mappableRows.length === 0}
          <p class="map-empty">No mappable coordinates with known location yet.</p>
        {/if}
      </div>
      <div class="legend">
        <span><i class="dot known"></i> MailCampaigns</span>
        <span><i class="dot unknown"></i> External/Unknown</span>
      </div>
    </article>

    <article class="country-card">
      <h3>Country list</h3>
      {#if countryRows.length === 0}
        <p class="empty">No country data yet.</p>
      {:else}
        <div class="country-scroll">
          <table>
            <thead>
              <tr>
                <th>Country</th>
                <th>Sources</th>
                <th>Messages</th>
                <th>MailCampaigns</th>
                <th>External/Unknown</th>
              </tr>
            </thead>
            <tbody>
              {#each countryRows as row}
                <tr>
                  <td>{row.country_name} ({row.country_code})</td>
                  <td>{row.source_count}</td>
                  <td>{row.total_count}</td>
                  <td>{row.known_count}</td>
                  <td>{row.unknown_count}</td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
      {/if}
    </article>
  </div>
</section>

<style>
  .geo-panel {
    padding: 0 1.5rem 1.2rem;
  }

  .section-head {
    margin-bottom: 0.85rem;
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

  .geo-grid {
    display: grid;
    grid-template-columns: 1fr 1.2fr;
    gap: 0.9rem;
  }

  .map-card,
  .country-card {
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 16px;
    box-shadow: 0 10px 24px rgba(15, 23, 42, 0.05);
    padding: 0.9rem;
  }

  .map-card h3,
  .country-card h3 {
    color: #0f172a;
    font-size: 0.95rem;
    margin-bottom: 0.55rem;
  }

  .map-area {
    position: relative;
    border: 1px solid #dbeafe;
    border-radius: 12px;
    aspect-ratio: 2 / 1;
    min-height: 220px;
    background: #e2e8f0;
    overflow: hidden;
  }

  .leaflet-map {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    z-index: 1;
  }

  .leaflet-map :global(.leaflet-control-attribution) {
    font-size: 0.62rem;
  }

  .map-empty {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    color: #64748b;
    font-size: 0.85rem;
    z-index: 2;
    background: rgba(255, 255, 255, 0.72);
    text-align: center;
    padding: 0.6rem;
  }

  .map-empty.warning {
    color: #92400e;
    background: rgba(255, 251, 235, 0.82);
  }

  .dot {
    position: absolute;
    width: 9px;
    height: 9px;
    border-radius: 999px;
    transform: translate(-50%, -50%);
    border: 1px solid rgba(255, 255, 255, 0.9);
    box-shadow: 0 0 0 2px rgba(15, 23, 42, 0.12);
    z-index: 2;
  }

  .dot.known {
    background: #16a34a;
  }

  .dot.unknown {
    background: #ea580c;
  }

  .legend {
    margin-top: 0.6rem;
    display: flex;
    gap: 0.8rem;
    flex-wrap: wrap;
    color: #475569;
    font-size: 0.79rem;
  }

  .legend span {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
  }

  .legend .dot {
    position: static;
    transform: none;
    width: 8px;
    height: 8px;
    box-shadow: none;
    border: none;
  }

  .country-scroll {
    overflow-x: auto;
  }

  table {
    width: 100%;
    border-collapse: collapse;
    min-width: 520px;
  }

  th {
    background: #f8fafc;
    color: #64748b;
    font-size: 0.73rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    padding: 0.58rem 0.72rem;
    text-align: left;
    border-bottom: 1px solid #e2e8f0;
  }

  td {
    padding: 0.56rem 0.72rem;
    border-bottom: 1px solid #f1f5f9;
    color: #334155;
    white-space: nowrap;
    font-size: 0.84rem;
  }

  tr:last-child td {
    border-bottom: none;
  }

  tr:hover td {
    background: #f8fafc;
  }

  .empty {
    color: #94a3b8;
    font-size: 0.9rem;
  }

  @media (max-width: 960px) {
    .geo-grid {
      grid-template-columns: 1fr;
    }
  }

  @media (max-width: 720px) {
    .geo-panel {
      padding-inline: 1rem;
    }

    .map-area {
      min-height: 190px;
    }
  }
</style>
