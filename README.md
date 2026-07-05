# DMARC-hark

> **Hark** – as in _lekker data harken_

Ingests DMARC aggregate reports from an email inbox and turns them into clear, actionable insights in a clean dashboard.

---

## Features

- **IMAP ingestion** – connects to any IMAP mailbox, fetches unseen emails and extracts DMARC report attachments (`.xml`, `.xml.gz`, `.zip`)
- **Always-on mailbox sync** – sync worker auto-starts with the backend and keeps polling for new mail
- **DMARC parsing** – extracts published policy, source IP, count, disposition, SPF/DKIM auth results, alignment results, envelope identifiers, and override reasons from every record
- **ClickHouse storage backend** – analytics and dashboard queries run on ClickHouse
- **Ingest run tracking** – each mailbox sync is recorded with status, timestamps, and import stats
- **Live sync console** – inspect per-step mailbox sync events in a Quake-style drop-down terminal in the frontend
- **REST API** – minimal Flask API with domain summaries, source breakdowns, failure lists, trend data, and plain-language risk signals
- **Svelte 5 dashboard** – domain selector, summary cards, charts (doughnut + time series), sources table, failures table with suspicious IP highlighting
- **Docker Compose stack** – one-command frontend + backend + ClickHouse startup

---

## Repository layout

```
DMARC-hark/
├── docker-compose.yml
├── docker.env
├── docker.env.example
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── api.py          # Flask routes
│   │   ├── database.py     # Runtime DB facade (ClickHouse in app runtime)
│   │   ├── database_sqlite.py  # Legacy migration helper, not used by runtime app paths
│   │   ├── database_clickhouse.py
│   │   ├── ingest.py       # IMAP fetcher
│   │   └── parser.py       # DMARC XML parser
│   ├── Dockerfile
│   ├── main.py
│   └── requirements.txt
└── frontend/
    ├── Dockerfile
    ├── nginx.conf
    ├── src/
    │   ├── lib/
    │   │   ├── api.js
    │   │   ├── Charts.svelte
    │   │   ├── FailuresTable.svelte
    │   │   ├── SourcesTable.svelte
    │   │   └── SummaryCards.svelte
    │   ├── App.svelte
    │   └── main.js
    ├── index.html
    ├── package.json
    └── vite.config.js
```

---

## Quick start

```bash
# If missing, copy docker.env.example -> docker.env once
docker compose --env-file docker.env up --build
```

Backend service env vars (including `IMAP_HOST`, `IMAP_USER`, `IMAP_PASS`) are now read from `docker.env` directly by Compose, so ingest does not break if `--env-file` is accidentally omitted.
Keep `--env-file docker.env` in your command when you want Compose interpolation values from `docker.env` (for example custom published ports like `FRONTEND_PORT` / `BACKEND_PORT`).

Open **http://localhost:8080** in your browser.

If `8080` or `5000` are already in use, set `FRONTEND_PORT` and/or `BACKEND_PORT` in `docker.env` before running Compose.

For fast dashboard refreshes, geolocation is non-blocking by default (`ENABLE_IP_GEOLOOKUP_LIVE=0`).

This starts ClickHouse on `8123` (HTTP) and `9000` (native) by default.
If needed, set `CLICKHOUSE_HTTP_PORT` and `CLICKHOUSE_NATIVE_PORT` in `docker.env`.

---

## Environment variables

For Docker Compose, configure these values in `docker.env` at repo root:

| Variable | Description | Default |
|---|---|---|
| `BACKEND_PORT` | Published backend port | `5000` |
| `FRONTEND_PORT` | Published frontend port | `8080` |
| `CLICKHOUSE_HTTP_PORT` | Published ClickHouse HTTP port | `8123` |
| `CLICKHOUSE_NATIVE_PORT` | Published ClickHouse native port | `9000` |
| `IMAP_HOST` | IMAP server hostname | – |
| `IMAP_PORT` | IMAP port (SSL) | `993` |
| `IMAP_USER` | Mailbox username / email | – |
| `IMAP_PASS` | Mailbox password | – |
| `IMAP_FOLDER` | Folder to watch | `INBOX` |
| `AUTO_START_INGEST` | Start mailbox sync automatically when backend boots (`1`/`0`) | `1` |
| `IMAP_SYNC_POLL_SECONDS` | Delay between mailbox polling passes while sync is running (min 5) | `30` |
| `IMAP_DELETE_PROCESSED` | Delete processed mailbox messages (`SEEN` -> `\\Deleted` + expunge) after successful processing (`1`/`0`) | `1` |
| `INGEST_PARSE_WORKERS` | Background parser worker count per ingest run (min 1, max 16) | `4` |
| `CLICKHOUSE_HOST` | ClickHouse host | `localhost` |
| `CLICKHOUSE_PORT` | ClickHouse HTTP port | `8123` |
| `CLICKHOUSE_USER` | ClickHouse user | `default` |
| `CLICKHOUSE_PASSWORD` | ClickHouse password | – |
| `CLICKHOUSE_DB` | ClickHouse database name | `dmarc` |
| `CLICKHOUSE_SECURE` | Use HTTPS/TLS for ClickHouse (`1`/`0`) | `0` |
| `KNOWN_MAIL_SOURCE_IPS` | Comma-separated trusted sending IPs/CIDRs (for first-party source flagging) | – |
| `MAILCAMPAIGNS_SOURCE_IPS` | Legacy alias for trusted sending IPs/CIDRs | – |
| `ENABLE_IP_GEOLOOKUP` | Enable IP geolocation enrichment on source rows (`1`/`0`) | `1` |
| `ENABLE_IP_GEOLOOKUP_LIVE` | Block request on uncached geo lookups (`1`) or queue them in background (`0`) | `0` |
| `IP_GEOLOOKUP_WORKERS` | Background worker count for queued geo lookups | `2` |
| `ALLOW_DB_RESET` | Allow destructive `/database/reset` endpoint (`1` to enable). Keep `0` in production. | `0` |

If missing, regenerate from `docker.env.example`.

---

## API reference

| Method | Path | Description |
|---|---|---|
| `GET` | `/domains` | List all domains with report counts |
| `GET` | `/domain/<domain>/summary` | DMARC pass/fail rates, alignment and auth stats, policy coverage, and latest published policy |
| `GET` | `/domain/<domain>/sources` | Sending IPs with per-IP stats |
| `GET` | `/domain/<domain>/failures` | Records with failures, sorted newest-first |
| `GET` | `/domain/<domain>/trend` | Daily fail/total counts for charting |
| `POST` | `/ingest` | Ensure mailbox sync worker is running |
| `GET` | `/ingest/status` | Current ingest state plus recent ingest history |
| `GET` | `/ingest/logs` | Timeline of ingest events for the active or requested run |

---

## Dashboard overview

- **Summary cards** – DMARC pass rate, fail rate, policy protection coverage, risky source count, total messages, and report count
- **Doughnut chart** – pass vs fail distribution
- **Line chart** – failure trend over time
- **Sources table** – all sending IPs, highlighted orange if failures detected, ⚠️ badge for suspicious sources
- **Failures table** – individual failure records, reject highlighted red, quarantine highlighted orange
- **Sync console** – per-step ingest progress and errors (`Show console` button or `~` hotkey)

---

## Constraints

- No auth
- No paid external services
- ClickHouse is the runtime data backend
- Pure stdlib for parsing (no extra XML/IMAP deps)
