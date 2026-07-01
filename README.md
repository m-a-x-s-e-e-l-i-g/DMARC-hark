# DMARC-hark

> **Hark** – as in _lekker data harken_

Ingests DMARC aggregate reports from an email inbox and turns them into clear, actionable insights in a clean dashboard.

---

## Features

- **IMAP ingestion** – connects to any IMAP mailbox, fetches unseen emails and extracts DMARC report attachments (`.xml`, `.xml.gz`, `.zip`)
- **DMARC parsing** – extracts published policy, source IP, count, disposition, SPF/DKIM auth results, alignment results, envelope identifiers, and override reasons from every record
- **SQLite storage** – flat `reports` + `records` tables, zero-config
- **Ingest run tracking** – each mailbox sync is recorded with status, timestamps, and import stats
- **Live sync console** – inspect per-step mailbox sync events in a Quake-style drop-down terminal in the frontend
- **REST API** – minimal Flask API with domain summaries, source breakdowns, failure lists, trend data, and plain-language risk signals
- **Svelte 5 dashboard** – domain selector, summary cards, charts (doughnut + time series), sources table, failures table with suspicious IP highlighting

---

## Repository layout

```
DMARC-hark/
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── api.py          # Flask routes
│   │   ├── database.py     # SQLite helpers
│   │   ├── ingest.py       # IMAP fetcher
│   │   └── parser.py       # DMARC XML parser
│   ├── tests/
│   │   └── test_parser.py
│   ├── .env.example
│   ├── main.py
│   └── requirements.txt
└── frontend/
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

### 1 – Backend

```bash
cd backend

# Copy and edit environment variables
cp .env.example .env
# Fill in your IMAP credentials in .env

# Install dependencies
pip install -r requirements.txt

# Start the API server (port 5000)
python main.py
```

### 2 – Frontend

```bash
cd frontend
npm install
npm run dev        # dev server at http://localhost:5173
# or
npm run build      # production build → dist/
```

Open **http://localhost:5173** in your browser.

### 3 – Start both from the repo root

On Windows, you can launch both services from the root folder:

```powershell
./start.ps1
```

That opens one terminal for the Flask backend and one for the Vite frontend.

---

## Environment variables

Copy `backend/.env.example` to `backend/.env` and set:

| Variable | Description | Default |
|---|---|---|
| `IMAP_HOST` | IMAP server hostname | – |
| `IMAP_PORT` | IMAP port (SSL) | `993` |
| `IMAP_USER` | Mailbox username / email | – |
| `IMAP_PASS` | Mailbox password | – |
| `IMAP_FOLDER` | Folder to watch | `INBOX` |
| `DB_PATH` | Path to SQLite database file | `dmarc.db` |
| `KNOWN_MAIL_SOURCE_IPS` | Comma-separated trusted sending IPs/CIDRs (for first-party source flagging) | – |
| `MAILCAMPAIGNS_SOURCE_IPS` | Legacy alias for trusted sending IPs/CIDRs | – |
| `ENABLE_IP_GEOLOOKUP` | Enable IP geolocation enrichment on source rows (`1`/`0`) | `1` |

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
cd backend
python tests/test_parser.py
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
- SQLite only (no server-side DB needed)
- Pure stdlib for parsing (no extra XML/IMAP deps)
