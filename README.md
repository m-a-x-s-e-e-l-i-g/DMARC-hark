# DMARC-hark

> **Hark** – as in _lekker data harken_

Ingests DMARC aggregate reports from an email inbox and turns them into clear, actionable insights in a clean dashboard.

---

## Features

- **IMAP ingestion** – connects to any IMAP mailbox, fetches unseen emails and extracts DMARC report attachments (`.xml`, `.xml.gz`, `.zip`)
- **DMARC parsing** – extracts published policy, source IP, count, disposition, SPF/DKIM auth results, alignment results, envelope identifiers, and override reasons from every record
- **Pluggable storage backend** – SQLite by default, or ClickHouse via env toggle
- **Ingest run tracking** – each mailbox sync is recorded with status, timestamps, and import stats
- **Live sync console** – inspect per-step mailbox sync events in a Quake-style drop-down terminal in the frontend
- **REST API** – minimal Flask API with domain summaries, source breakdowns, failure lists, trend data, and plain-language risk signals
- **Svelte 5 dashboard** – domain selector, summary cards, charts (doughnut + time series), sources table, failures table with suspicious IP highlighting
- **Docker Compose stack** – one-command backend + frontend startup, with optional ClickHouse service profile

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
│   │   ├── database.py     # Backend selection facade (sqlite/clickhouse)
│   │   ├── database_sqlite.py
│   │   ├── database_clickhouse.py
│   │   ├── ingest.py       # IMAP fetcher
│   │   └── parser.py       # DMARC XML parser
│   ├── tests/
│   │   └── test_parser.py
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

### 1 – Docker Compose (backend + frontend)

```bash
# Edit docker.env values as needed (if missing, copy docker.env.example -> docker.env)

# Start backend (Flask + SQLite volume) and frontend (Nginx)
docker compose --env-file docker.env up --build
```

Open **http://localhost:8080** in your browser.

If `8080` or `5000` are already in use, set `FRONTEND_PORT` and/or `BACKEND_PORT` in `docker.env` before running Compose.

Optional ClickHouse service (for experimentation/migration work):

```bash
docker compose --env-file docker.env --profile clickhouse up --build
```

To run the app on ClickHouse instead of SQLite, set `DB_BACKEND=clickhouse` in `docker.env`
and start with the ClickHouse profile.

This starts ClickHouse on `8123` (HTTP) and `9000` (native) by default.
If needed, set `CLICKHOUSE_HTTP_PORT` and `CLICKHOUSE_NATIVE_PORT` in `docker.env`.

### 2 – One-shot migration: SQLite -> ClickHouse

When moving existing historical data from SQLite into ClickHouse:

Docker equivalent:

```bash
docker compose --env-file docker.env --profile clickhouse up -d clickhouse backend
docker compose exec backend python scripts/migrate_sqlite_to_clickhouse.py \
    --sqlite-path /data/dmarc.db \
    --truncate-target
```

By default, the migration aborts if ClickHouse already has data.
Use `--truncate-target` for full replacement, or `--allow-append` if you explicitly want to append.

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
| `DB_BACKEND` | Database backend (`sqlite` or `clickhouse`) | `sqlite` |
| `DB_PATH` | Path to SQLite database file | `dmarc.db` |
| `CLICKHOUSE_HOST` | ClickHouse host (when `DB_BACKEND=clickhouse`) | `localhost` |
| `CLICKHOUSE_PORT` | ClickHouse HTTP port | `8123` |
| `CLICKHOUSE_USER` | ClickHouse user | `default` |
| `CLICKHOUSE_PASSWORD` | ClickHouse password | – |
| `CLICKHOUSE_DB` | ClickHouse database name | `dmarc` |
| `CLICKHOUSE_SECURE` | Use HTTPS/TLS for ClickHouse (`1`/`0`) | `0` |
| `KNOWN_MAIL_SOURCE_IPS` | Comma-separated trusted sending IPs/CIDRs (for first-party source flagging) | – |
| `MAILCAMPAIGNS_SOURCE_IPS` | Legacy alias for trusted sending IPs/CIDRs | – |
| `ENABLE_IP_GEOLOOKUP` | Enable IP geolocation enrichment on source rows (`1`/`0`) | `1` |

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
| `POST` | `/ingest` | Trigger IMAP fetch and import |
| `GET` | `/ingest/status` | Current ingest state plus recent ingest history |
| `GET` | `/ingest/logs` | Timeline of ingest events for the active or requested run |

---

## Running the tests

```bash
docker compose --env-file docker.env up -d backend
docker compose exec backend python tests/test_parser.py
```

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
- SQLite remains the lowest-friction default (no server-side DB required)
- ClickHouse backend is supported via `DB_BACKEND=clickhouse` and corresponding connection vars
- Pure stdlib for parsing (no extra XML/IMAP deps)
