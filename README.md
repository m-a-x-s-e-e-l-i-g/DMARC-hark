# DMARC-hark

DMARC-hark helps email and operations teams find DMARC risk quickly, investigate one domain deeply, and keep report ingestion running smoothly.

It is built for day-to-day monitoring and incident response: fast overview first, then clear drill-down when something looks wrong.

## What it can do

- Show cross-domain risk at a glance so you can see where attention is needed first
- Break one domain down into pass/fail trends, risky sources, and policy posture
- Highlight suspicious sending sources and failure hotspots without forcing raw-log digging
- Explain risk in plain language while still exposing technical detail when needed
- Keep mailbox ingestion visible with live status and run history
- Run as a Docker Compose stack for quick setup and predictable operations

## Why teams use it

- Fast: ClickHouse-backed analytics keep dashboards responsive
- Practical: designed for operator workflows, not vanity metrics
- Actionable: surfaces what is risky, why it matters, and where to investigate next

## Quick start (minimal)

1. Create your env file from the example.

```bash
# macOS / Linux
cp docker.env.example docker.env

# Windows PowerShell
Copy-Item docker.env.example docker.env
```

2. Edit `docker.env` and set at least:
   - `IMAP_HOST`
   - `IMAP_USER`
   - `IMAP_PASS`

3. Start everything with Docker Compose.

```bash
docker compose --env-file docker.env up --build -d
```

4. Access the app:
   - Dashboard: http://localhost:18080
   - API: http://localhost:15000

If those ports are already in use, change `FRONTEND_PORT`, `BACKEND_PORT`, `CLICKHOUSE_HTTP_PORT`, and `CLICKHOUSE_NATIVE_PORT` in `docker.env`.

---

## API reference

| Method | Path | Description |
|---|---|---|
| `GET` | `/overview` | Fleet-level risk overview across domains |
| `GET` | `/domains` | List all domains with report counts |
| `GET` | `/domain/<domain>/summary` | Pass/fail, alignment, policy coverage, and latest policy details |
| `GET` | `/domain/<domain>/sources` | Sending sources with per-source stats |
| `GET` | `/domain/<domain>/failures` | Failure records, newest first |
| `GET` | `/domain/<domain>/trend` | Daily fail/total trend for charting |
| `POST` | `/ingest` | Ensure mailbox sync worker is running |
| `GET` | `/ingest/status` | Current ingest state and recent run history |
| `GET` | `/ingest/logs` | Timeline of ingest events for active or selected run |
| `GET` | `/ingest/stream` | Server-sent event stream for live ingest updates |

## Environment variables

Configure these in `docker.env` at the repository root.

| Variable | Description | Default |
|---|---|---|
| `BACKEND_PORT` | Published backend port | `15000` |
| `FRONTEND_PORT` | Published frontend port | `18080` |
| `CLICKHOUSE_HTTP_PORT` | Published ClickHouse HTTP port | `18123` |
| `CLICKHOUSE_NATIVE_PORT` | Published ClickHouse native port | `19000` |
| `IMAP_HOST` | IMAP server hostname | - |
| `IMAP_PORT` | IMAP SSL port | `993` |
| `IMAP_USER` | Mailbox username/email | - |
| `IMAP_PASS` | Mailbox password | - |
| `IMAP_FOLDER` | Folder to watch | `INBOX` |
| `AUTO_START_INGEST` | Start ingest worker on backend boot (`1`/`0`) | `1` |
| `IMAP_SYNC_POLL_SECONDS` | Poll delay between mailbox passes (min 5) | `30` |
| `IMAP_DELETE_PROCESSED` | Delete processed mailbox messages after success (`1`/`0`) | `1` |
| `INGEST_PARSE_WORKERS` | Parser worker count per ingest run (1-16) | `4` |
| `CLICKHOUSE_HOST` | ClickHouse host | `clickhouse` |
| `CLICKHOUSE_PORT` | ClickHouse HTTP port | `8123` |
| `CLICKHOUSE_USER` | ClickHouse username | `dmarc` |
| `CLICKHOUSE_PASSWORD` | ClickHouse password | `dmarc` |
| `CLICKHOUSE_DB` | ClickHouse database name | `dmarc` |
| `CLICKHOUSE_SECURE` | Use HTTPS/TLS for ClickHouse (`1`/`0`) | `0` |
| `KNOWN_MAIL_SOURCE_IPS` | Comma-separated trusted sending IPs/CIDRs | - |
| `MAILCAMPAIGNS_SOURCE_IPS` | Legacy alias for trusted source IPs/CIDRs | - |
| `ENABLE_IP_GEOLOOKUP` | Enable IP geolocation enrichment (`1`/`0`) | `1` |
| `ENABLE_IP_GEOLOOKUP_LIVE` | Block on uncached geolookups (`1`) or queue async (`0`) | `0` |
| `IP_GEOLOOKUP_WORKERS` | Worker count for queued geolookups | `2` |
| `ALLOW_DB_RESET` | Allow destructive `/database/reset` endpoint (`1`/`0`) | `0` |

## Dashboard capabilities

- Fleet overview workspace for multi-domain risk ranking and triage
- Domain investigation workspace for deep source and failure analysis
- Ingestion operations workspace for run status, logs, and operational control
- Alerting and remediation workspaces for follow-up workflows

## Screenshots

All workspace screenshots below were captured after page statistics finished loading.
Domain names are blurred in captured views.

![workspace](docs/screenshots/1.jpg)

### Needs attention

![workspace](docs/screenshots/2.jpg)

## Repository layout

```text
DMARC-hark/
|- docker-compose.yml
|- docker.env
|- docker.env.example
|- backend/
|  |- app/
|  |  |- api.py
|  |  |- database_clickhouse.py
|  |  |- ingest.py
|  |  |- parser.py
|  |- main.py
|  |- requirements.txt
|- frontend/
|  |- src/
|  |  |- App.svelte
|  |  |- lib/
|  |- package.json
```

## Technical notes

- Runtime data backend is ClickHouse
- Frontend is Svelte and served behind Nginx in Docker
- No built-in auth layer in this repository
- Keep `ALLOW_DB_RESET=0` outside disposable development environments
