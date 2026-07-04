import os
import re
import json
import time
import threading
from datetime import datetime, timezone

try:
    import clickhouse_connect
except ImportError:  # pragma: no cover - handled at runtime when clickhouse mode is enabled
    clickhouse_connect = None


_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_HOT_PATH_ID_TABLES = {"reports", "records", "ingest_events"}
_HOT_PATH_ID_STATE = {}
_HOT_PATH_ID_LOCK = threading.Lock()


def _utc_now():
    return datetime.now(timezone.utc)


def _normalize_timestamp(value):
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return value


def _normalize_row(row):
    return {key: _normalize_timestamp(value) for key, value in row.items()}


def _safe_identifier(identifier, field_name):
    if not _IDENTIFIER_PATTERN.match(identifier):
        raise ValueError(f"Invalid {field_name}: {identifier}")
    return identifier


def _quote(value):
    if value is None:
        return "NULL"

    text = str(value)
    text = text.replace("\\", "\\\\")
    text = text.replace("'", "\\'")
    return f"'{text}'"


def _to_int(value, default=None):
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _parse_datetime(value):
    if value in (None, ""):
        return None

    if isinstance(value, datetime):
        return value

    text = str(value).strip()
    if not text:
        return None

    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"

    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)

    return parsed.astimezone(timezone.utc)


def _domain_time_predicates(start_ts=None, end_ts=None, column_expr="ifNull(r.date_begin, 0)"):
    clauses = []

    start_value = _to_int(start_ts, default=None)
    if start_value is not None:
        clauses.append(f"{column_expr} >= {start_value}")

    end_value = _to_int(end_ts, default=None)
    if end_value is not None:
        clauses.append(f"{column_expr} <= {end_value}")

    return clauses


def _env_flag(name, default=False):
    raw = os.environ.get(name)
    if raw is None:
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def _settings():
    db_name = _safe_identifier(os.environ.get("CLICKHOUSE_DB", "dmarc"), "CLICKHOUSE_DB")
    return {
        "host": os.environ.get("CLICKHOUSE_HOST", "localhost"),
        "port": int(os.environ.get("CLICKHOUSE_PORT", "8123")),
        "username": os.environ.get("CLICKHOUSE_USER", "default"),
        "password": os.environ.get("CLICKHOUSE_PASSWORD", ""),
        "database": db_name,
        "secure": _env_flag("CLICKHOUSE_SECURE", default=False),
    }


def _require_clickhouse_module():
    if clickhouse_connect is None:
        raise RuntimeError(
            "ClickHouse backend requested but clickhouse-connect is not installed. "
            "Install backend requirements first."
        )


def _make_client(database=None):
    _require_clickhouse_module()
    settings = _settings()
    kwargs = {
        "host": settings["host"],
        "port": settings["port"],
        "username": settings["username"],
        "password": settings["password"],
        "secure": settings["secure"],
    }
    if database is not None:
        kwargs["database"] = database

    return clickhouse_connect.get_client(**kwargs)


def _bootstrap_database():
    settings = _settings()
    bootstrap = _make_client(database="default")
    try:
        bootstrap.command(f"CREATE DATABASE IF NOT EXISTS {settings['database']}")
    finally:
        bootstrap.close()


class ClickHouseConnection:
    def __init__(self, client):
        self.client = client

    def close(self):
        self.client.close()


def is_connection(conn):
    return isinstance(conn, ClickHouseConnection)


def _query_rows_raw(conn, query):
    result = conn.client.query(query)
    columns = result.column_names
    rows = []
    for row in result.result_rows:
        rows.append({column: row[index] for index, column in enumerate(columns)})
    return rows


def _query_one_raw(conn, query):
    rows = _query_rows_raw(conn, query)
    return rows[0] if rows else None


def _query_rows(conn, query):
    return [_normalize_row(row) for row in _query_rows_raw(conn, query)]


def _query_one(conn, query):
    row = _query_one_raw(conn, query)
    return _normalize_row(row) if row else None


def _next_id(conn, table_name):
    next_ids = _next_id_batch(conn, table_name, 1)
    return next_ids[0]


def _id_time_seed():
    # Keep IDs monotonic and JS-safe (< Number.MAX_SAFE_INTEGER).
    return int(time.time_ns() // 1000)


def _next_id_batch(conn, table_name, count):
    if count <= 0:
        return []

    if table_name not in _HOT_PATH_ID_TABLES:
        row = _query_one_raw(conn, f"SELECT coalesce(max(id), 0) AS max_id FROM {table_name}")
        current = _to_int(row.get("max_id") if row else 0, default=0)
        first_id = current + 1
        return [first_id + offset for offset in range(count)]

    with _HOT_PATH_ID_LOCK:
        last_id = _HOT_PATH_ID_STATE.get(table_name)
        if last_id is None:
            row = _query_one_raw(conn, f"SELECT coalesce(max(id), 0) AS max_id FROM {table_name}")
            persisted_max = _to_int(row.get("max_id") if row else 0, default=0)
            last_id = max(persisted_max, _id_time_seed())

        first_id = max(last_id + 1, _id_time_seed())
        end_id = first_id + count - 1
        _HOT_PATH_ID_STATE[table_name] = end_id

    return [first_id + offset for offset in range(count)]


def _create_tables(client):
    client.command(
        """
        CREATE TABLE IF NOT EXISTS reports (
            id UInt64,
            policy_domain String,
            org_name Nullable(String),
            email Nullable(String),
            report_id String,
            date_begin Nullable(Int64),
            date_end Nullable(Int64),
            policy_adkim Nullable(String),
            policy_aspf Nullable(String),
            policy_p Nullable(String),
            policy_sp Nullable(String),
            policy_pct Nullable(Int32),
            raw_xml Nullable(String),
            created_at DateTime DEFAULT now()
        ) ENGINE = MergeTree()
        ORDER BY (policy_domain, report_id, id)
        """
    )

    client.command(
        """
        CREATE TABLE IF NOT EXISTS records (
            id UInt64,
            report_id UInt64,
            source_ip Nullable(String),
            count Int64,
            disposition Nullable(String),
            dkim_result Nullable(String),
            dkim_alignment Nullable(String),
            spf_result Nullable(String),
            spf_alignment Nullable(String),
            dkim_domain Nullable(String),
            dkim_selector Nullable(String),
            spf_domain Nullable(String),
            header_from Nullable(String),
            envelope_from Nullable(String),
            envelope_to Nullable(String),
            override_reason_type Nullable(String),
            override_reason_comment Nullable(String)
        ) ENGINE = MergeTree()
        ORDER BY (report_id, id)
        """
    )

    client.command(
        """
        CREATE TABLE IF NOT EXISTS ingest_runs (
            id UInt64,
            status String,
            imap_folder Nullable(String),
            fetched Int64,
            imported Int64,
            skipped Int64,
            errors Int64,
            error_message Nullable(String),
            started_at DateTime,
            finished_at Nullable(DateTime),
            version DateTime DEFAULT now()
        ) ENGINE = ReplacingMergeTree(version)
        ORDER BY (id)
        """
    )

    client.command(
        """
        CREATE TABLE IF NOT EXISTS ingest_events (
            id UInt64,
            run_id UInt64,
            level String,
            stage String,
            message String,
            created_at DateTime DEFAULT now()
        ) ENGINE = MergeTree()
        ORDER BY (run_id, id)
        """
    )

    client.command(
        """
        CREATE TABLE IF NOT EXISTS ip_geo_cache (
            ip_address String,
            country_code Nullable(String),
            country_name Nullable(String),
            latitude Nullable(Float64),
            longitude Nullable(Float64),
            provider Nullable(String),
            updated_at DateTime DEFAULT now()
        ) ENGINE = ReplacingMergeTree(updated_at)
        ORDER BY (ip_address)
        """
    )

    client.command(
        """
        CREATE TABLE IF NOT EXISTS alerting_settings (
            id UInt8,
            enabled UInt8,
            recipients_json String,
            min_anomaly_score Float64,
            min_incident_probability Float64,
            send_frequency String,
            send_on_new_risky_source UInt8,
            send_on_policy_advice UInt8,
            updated_at DateTime DEFAULT now()
        ) ENGINE = ReplacingMergeTree(updated_at)
        ORDER BY (id)
        """
    )

    client.command(
        """
        CREATE TABLE IF NOT EXISTS queue_workflow (
            domain String,
            owner Nullable(String),
            status String,
            notes Nullable(String),
            snoozed_until Nullable(DateTime),
            updated_by Nullable(String),
            is_deleted UInt8 DEFAULT 0,
            updated_at DateTime DEFAULT now()
        ) ENGINE = ReplacingMergeTree(updated_at)
        ORDER BY (domain)
        """
    )

    client.command(
        """
        CREATE TABLE IF NOT EXISTS domain_investigation_checklists (
            domain String,
            state_json String,
            updated_by Nullable(String),
            is_deleted UInt8 DEFAULT 0,
            updated_at DateTime DEFAULT now()
        ) ENGINE = ReplacingMergeTree(updated_at)
        ORDER BY (domain)
        """
    )

    client.command(
        """
        CREATE TABLE IF NOT EXISTS source_trust_overrides (
            source_ip String,
            trust String,
            updated_by Nullable(String),
            expires_at Nullable(DateTime),
            is_deleted UInt8 DEFAULT 0,
            updated_at DateTime DEFAULT now()
        ) ENGINE = ReplacingMergeTree(updated_at)
        ORDER BY (source_ip)
        """
    )

    client.command(
        """
        CREATE TABLE IF NOT EXISTS alerting_domain_overrides (
            domain String,
            mode String,
            min_anomaly_score Nullable(Float64),
            min_incident_probability Nullable(Float64),
            quiet_hours_enabled UInt8,
            quiet_start_hour Nullable(Int32),
            quiet_end_hour Nullable(Int32),
            updated_by Nullable(String),
            expires_at Nullable(DateTime),
            is_deleted UInt8 DEFAULT 0,
            updated_at DateTime DEFAULT now()
        ) ENGINE = ReplacingMergeTree(updated_at)
        ORDER BY (domain)
        """
    )

    client.command(
        """
        CREATE TABLE IF NOT EXISTS alert_delivery_events (
            id UInt64,
            created_at DateTime,
            domain Nullable(String),
            outcome String,
            trigger_summary Nullable(String),
            reason Nullable(String),
            metadata_json String
        ) ENGINE = MergeTree()
        ORDER BY (created_at, id)
        """
    )


def _ingest_runs_snapshot_query():
    return """
        SELECT
            id,
            argMax(status, version) AS status,
            argMax(imap_folder, version) AS imap_folder,
            toInt64(argMax(fetched, version)) AS fetched,
            toInt64(argMax(imported, version)) AS imported,
            toInt64(argMax(skipped, version)) AS skipped,
            toInt64(argMax(errors, version)) AS errors,
            argMax(error_message, version) AS error_message,
            argMax(started_at, version) AS started_at,
            argMax(finished_at, version) AS finished_at
        FROM ingest_runs
        GROUP BY id
    """


def _get_ingest_run_raw(conn, run_id):
    run_id = _to_int(run_id, default=0)
    return _query_one_raw(
        conn,
        f"""
        SELECT *
        FROM ({_ingest_runs_snapshot_query()})
        WHERE id = {run_id}
        LIMIT 1
        """
    )


def init_db(db_path=None):
    _bootstrap_database()
    settings = _settings()
    client = _make_client(database=settings["database"])
    _create_tables(client)
    client.command(
        """
        ALTER TABLE source_trust_overrides
        ADD COLUMN IF NOT EXISTS expires_at Nullable(DateTime) AFTER updated_by
        """
    )
    client.command(
        """
        ALTER TABLE alerting_domain_overrides
        ADD COLUMN IF NOT EXISTS expires_at Nullable(DateTime) AFTER updated_by
        """
    )
    return ClickHouseConnection(client)


def get_db(db_path=None):
    settings = _settings()
    client = _make_client(database=settings["database"])
    return ClickHouseConnection(client)


def report_exists(conn, report_id):
    row = _query_one(conn, f"SELECT id FROM reports WHERE report_id = {_quote(report_id)} LIMIT 1")
    return row is not None


def report_ids_exist(conn, report_ids):
    if not isinstance(report_ids, (list, tuple, set)):
        return set()

    normalized_ids = sorted({str(value).strip() for value in report_ids if str(value).strip()})
    if not normalized_ids:
        return set()

    report_ids_q = ", ".join(_quote(report_id) for report_id in normalized_ids)
    rows = _query_rows(
        conn,
        f"""
        SELECT report_id
        FROM reports
        WHERE report_id IN ({report_ids_q})
        """
    )

    return {
        str(row["report_id"])
        for row in rows
        if row.get("report_id")
    }


def insert_report(conn, data):
    report_ids = insert_reports_batch(conn, [data])
    return report_ids[0]


def insert_reports_batch(conn, rows_data):
    if not rows_data:
        return []

    report_ids = _next_id_batch(conn, "reports", len(rows_data))
    rows = []

    for report_id, data in zip(report_ids, rows_data):
        rows.append([
            report_id,
            data["policy_domain"],
            data.get("org_name"),
            data.get("email"),
            data["report_id"],
            _to_int(data.get("date_begin")),
            _to_int(data.get("date_end")),
            data.get("policy_adkim"),
            data.get("policy_aspf"),
            data.get("policy_p"),
            data.get("policy_sp"),
            _to_int(data.get("policy_pct")),
            data.get("raw_xml"),
        ])

    conn.client.insert(
        "reports",
        rows,
        column_names=[
            "id",
            "policy_domain",
            "org_name",
            "email",
            "report_id",
            "date_begin",
            "date_end",
            "policy_adkim",
            "policy_aspf",
            "policy_p",
            "policy_sp",
            "policy_pct",
            "raw_xml",
        ],
    )

    return report_ids


def insert_record(conn, data):
    insert_records_batch(conn, [data])


def insert_records_batch(conn, rows_data):
    if not rows_data:
        return

    record_ids = _next_id_batch(conn, "records", len(rows_data))
    rows = []

    for record_id, data in zip(record_ids, rows_data):
        rows.append([
            record_id,
            _to_int(data.get("report_id"), default=0),
            data.get("source_ip"),
            _to_int(data.get("count"), default=0),
            data.get("disposition"),
            data.get("dkim_result"),
            data.get("dkim_alignment"),
            data.get("spf_result"),
            data.get("spf_alignment"),
            data.get("dkim_domain"),
            data.get("dkim_selector"),
            data.get("spf_domain"),
            data.get("header_from"),
            data.get("envelope_from"),
            data.get("envelope_to"),
            data.get("override_reason_type"),
            data.get("override_reason_comment"),
        ])

    conn.client.insert(
        "records",
        rows,
        column_names=[
            "id",
            "report_id",
            "source_ip",
            "count",
            "disposition",
            "dkim_result",
            "dkim_alignment",
            "spf_result",
            "spf_alignment",
            "dkim_domain",
            "dkim_selector",
            "spf_domain",
            "header_from",
            "envelope_from",
            "envelope_to",
            "override_reason_type",
            "override_reason_comment",
        ],
    )


def get_alerting_settings(conn):
    row = _query_one(
        conn,
        """
        SELECT
            enabled,
            recipients_json,
            min_anomaly_score,
            min_incident_probability,
            send_frequency,
            send_on_new_risky_source,
            send_on_policy_advice,
            updated_at
        FROM alerting_settings
        ORDER BY updated_at DESC
        LIMIT 1
        """
    )
    if not row:
        return {}

    recipients = []
    raw_recipients = row.get("recipients_json") or "[]"
    try:
        parsed = json.loads(raw_recipients)
        if isinstance(parsed, list):
            recipients = [str(value).strip() for value in parsed if str(value).strip()]
    except json.JSONDecodeError:
        recipients = []

    return {
        "enabled": bool(_to_int(row.get("enabled"), default=0)),
        "recipients": recipients,
        "min_anomaly_score": float(row.get("min_anomaly_score") or 60.0),
        "min_incident_probability": float(row.get("min_incident_probability") or 0.65),
        "send_frequency": row.get("send_frequency") or "daily",
        "send_on_new_risky_source": bool(_to_int(row.get("send_on_new_risky_source"), default=1)),
        "send_on_policy_advice": bool(_to_int(row.get("send_on_policy_advice"), default=1)),
        "updated_at": row.get("updated_at"),
    }


def upsert_alerting_settings(conn, data):
    recipients = data.get("recipients") if isinstance(data.get("recipients"), list) else []
    recipients_clean = [str(value).strip() for value in recipients if str(value).strip()]

    conn.client.insert(
        "alerting_settings",
        [[
            1,
            1 if data.get("enabled", False) else 0,
            json.dumps(recipients_clean, separators=(",", ":")),
            float(data.get("min_anomaly_score", 60.0)),
            float(data.get("min_incident_probability", 0.65)),
            str(data.get("send_frequency", "daily")),
            1 if data.get("send_on_new_risky_source", True) else 0,
            1 if data.get("send_on_policy_advice", True) else 0,
            _utc_now(),
        ]],
        column_names=[
            "id",
            "enabled",
            "recipients_json",
            "min_anomaly_score",
            "min_incident_probability",
            "send_frequency",
            "send_on_new_risky_source",
            "send_on_policy_advice",
            "updated_at",
        ],
    )

    return get_alerting_settings(conn)


def get_queue_workflow(conn):
    rows = _query_rows(
        conn,
        """
        SELECT *
        FROM (
            SELECT
                domain,
                argMax(owner, updated_at) AS owner,
                argMax(status, updated_at) AS status,
                argMax(notes, updated_at) AS notes,
                argMax(snoozed_until, updated_at) AS snoozed_until,
                argMax(updated_by, updated_at) AS updated_by,
                argMax(is_deleted, updated_at) AS is_deleted,
                max(updated_at) AS latest_updated_at
            FROM queue_workflow
            GROUP BY domain
        )
        WHERE is_deleted = 0
        ORDER BY domain
        """
    )

    return {
        row["domain"]: {
            "owner": row.get("owner") or "",
            "status": row.get("status") or "new",
            "notes": row.get("notes") or "",
            "snoozed_until": row.get("snoozed_until"),
            "updated_by": row.get("updated_by"),
            "updated_at": row.get("latest_updated_at"),
        }
        for row in rows
        if row.get("domain")
    }


def upsert_queue_workflow_entry(conn, domain, data):
    if not domain:
        return

    snoozed_until = _parse_datetime(data.get("snoozed_until"))

    conn.client.insert(
        "queue_workflow",
        [[
            domain,
            data.get("owner"),
            data.get("status") or "new",
            data.get("notes"),
            snoozed_until,
            data.get("updated_by"),
            0,
            _utc_now(),
        ]],
        column_names=[
            "domain",
            "owner",
            "status",
            "notes",
            "snoozed_until",
            "updated_by",
            "is_deleted",
            "updated_at",
        ],
    )


def delete_queue_workflow_entry(conn, domain, updated_by=None):
    if not domain:
        return

    conn.client.insert(
        "queue_workflow",
        [[
            domain,
            None,
            "deleted",
            None,
            None,
            updated_by,
            1,
            _utc_now(),
        ]],
        column_names=[
            "domain",
            "owner",
            "status",
            "notes",
            "snoozed_until",
            "updated_by",
            "is_deleted",
            "updated_at",
        ],
    )


def get_domain_investigation_checklists(conn):
    rows = _query_rows(
        conn,
        """
        SELECT *
        FROM (
            SELECT
                domain,
                argMax(state_json, updated_at) AS state_json,
                argMax(updated_by, updated_at) AS updated_by,
                argMax(is_deleted, updated_at) AS is_deleted,
                max(updated_at) AS latest_updated_at
            FROM domain_investigation_checklists
            GROUP BY domain
        )
        WHERE is_deleted = 0
        ORDER BY domain
        """
    )

    entries = {}
    for row in rows:
        domain = row.get("domain")
        if not domain:
            continue

        state = {}
        raw_state = row.get("state_json")
        if isinstance(raw_state, str) and raw_state.strip():
            try:
                parsed = json.loads(raw_state)
                if isinstance(parsed, dict):
                    state = parsed
            except json.JSONDecodeError:
                state = {}

        entries[domain] = {
            "state": state,
            "updated_by": row.get("updated_by"),
            "updated_at": row.get("latest_updated_at"),
        }

    return entries


def upsert_domain_investigation_checklist(conn, domain, state, updated_by=None):
    if not domain:
        return

    normalized_state = state if isinstance(state, dict) else {}
    state_json = json.dumps(normalized_state, separators=(",", ":"))

    conn.client.insert(
        "domain_investigation_checklists",
        [[
            domain,
            state_json,
            updated_by,
            0,
            _utc_now(),
        ]],
        column_names=[
            "domain",
            "state_json",
            "updated_by",
            "is_deleted",
            "updated_at",
        ],
    )


def delete_domain_investigation_checklist(conn, domain, updated_by=None):
    if not domain:
        return

    conn.client.insert(
        "domain_investigation_checklists",
        [[
            domain,
            "{}",
            updated_by,
            1,
            _utc_now(),
        ]],
        column_names=[
            "domain",
            "state_json",
            "updated_by",
            "is_deleted",
            "updated_at",
        ],
    )


def get_source_trust_overrides(conn):
    rows = _query_rows(
        conn,
        """
        SELECT *
        FROM (
            SELECT
                source_ip,
                argMax(trust, updated_at) AS trust,
                argMax(updated_by, updated_at) AS updated_by,
                argMax(expires_at, updated_at) AS expires_at,
                argMax(is_deleted, updated_at) AS is_deleted,
                max(updated_at) AS latest_updated_at
            FROM source_trust_overrides
            GROUP BY source_ip
        )
        WHERE is_deleted = 0
          AND (expires_at IS NULL OR expires_at > now())
        ORDER BY source_ip
        """
    )

    return {
        row["source_ip"]: {
            "trust": row.get("trust") or "unknown",
            "updated_by": row.get("updated_by"),
            "updated_at": row.get("latest_updated_at"),
            "expires_at": row.get("expires_at"),
        }
        for row in rows
        if row.get("source_ip")
    }


def upsert_source_trust_override(conn, source_ip, trust, updated_by=None, expires_at=None):
    if not source_ip:
        return

    normalized_expires_at = _parse_datetime(expires_at)

    conn.client.insert(
        "source_trust_overrides",
        [[
            source_ip,
            trust or "unknown",
            updated_by,
            normalized_expires_at,
            0,
            _utc_now(),
        ]],
        column_names=[
            "source_ip",
            "trust",
            "updated_by",
            "expires_at",
            "is_deleted",
            "updated_at",
        ],
    )


def delete_source_trust_override(conn, source_ip, updated_by=None):
    if not source_ip:
        return

    conn.client.insert(
        "source_trust_overrides",
        [[
            source_ip,
            "unknown",
            updated_by,
            None,
            1,
            _utc_now(),
        ]],
        column_names=[
            "source_ip",
            "trust",
            "updated_by",
            "expires_at",
            "is_deleted",
            "updated_at",
        ],
    )


def get_alerting_domain_overrides(conn):
    rows = _query_rows(
        conn,
        """
        SELECT *
        FROM (
            SELECT
                domain,
                argMax(mode, updated_at) AS mode,
                argMax(min_anomaly_score, updated_at) AS min_anomaly_score,
                argMax(min_incident_probability, updated_at) AS min_incident_probability,
                argMax(quiet_hours_enabled, updated_at) AS quiet_hours_enabled,
                argMax(quiet_start_hour, updated_at) AS quiet_start_hour,
                argMax(quiet_end_hour, updated_at) AS quiet_end_hour,
                argMax(updated_by, updated_at) AS updated_by,
                argMax(expires_at, updated_at) AS expires_at,
                argMax(is_deleted, updated_at) AS is_deleted,
                max(updated_at) AS latest_updated_at
            FROM alerting_domain_overrides
            GROUP BY domain
        )
        WHERE is_deleted = 0
          AND (expires_at IS NULL OR expires_at > now())
        ORDER BY domain
        """
    )

    return {
        row["domain"]: {
            "mode": row.get("mode") or "inherit",
            "min_anomaly_score": row.get("min_anomaly_score"),
            "min_incident_probability": row.get("min_incident_probability"),
            "quiet_hours_enabled": bool(_to_int(row.get("quiet_hours_enabled"), default=0)),
            "quiet_start_hour": _to_int(row.get("quiet_start_hour"), default=22),
            "quiet_end_hour": _to_int(row.get("quiet_end_hour"), default=6),
            "updated_by": row.get("updated_by"),
            "updated_at": row.get("latest_updated_at"),
            "expires_at": row.get("expires_at"),
        }
        for row in rows
        if row.get("domain")
    }


def upsert_alerting_domain_override(conn, domain, data):
    if not domain:
        return

    min_anomaly_score = data.get("min_anomaly_score")
    if min_anomaly_score is not None:
        try:
            min_anomaly_score = float(min_anomaly_score)
        except (TypeError, ValueError):
            min_anomaly_score = None

    min_incident_probability = data.get("min_incident_probability")
    if min_incident_probability is not None:
        try:
            min_incident_probability = float(min_incident_probability)
        except (TypeError, ValueError):
            min_incident_probability = None

    expires_at = _parse_datetime(data.get("expires_at"))

    conn.client.insert(
        "alerting_domain_overrides",
        [[
            domain,
            data.get("mode") or "inherit",
            min_anomaly_score,
            min_incident_probability,
            1 if data.get("quiet_hours_enabled") else 0,
            _to_int(data.get("quiet_start_hour"), default=22),
            _to_int(data.get("quiet_end_hour"), default=6),
            data.get("updated_by"),
            expires_at,
            0,
            _utc_now(),
        ]],
        column_names=[
            "domain",
            "mode",
            "min_anomaly_score",
            "min_incident_probability",
            "quiet_hours_enabled",
            "quiet_start_hour",
            "quiet_end_hour",
            "updated_by",
            "expires_at",
            "is_deleted",
            "updated_at",
        ],
    )


def delete_alerting_domain_override(conn, domain, updated_by=None):
    if not domain:
        return

    conn.client.insert(
        "alerting_domain_overrides",
        [[
            domain,
            "inherit",
            None,
            None,
            0,
            None,
            None,
            updated_by,
            None,
            1,
            _utc_now(),
        ]],
        column_names=[
            "domain",
            "mode",
            "min_anomaly_score",
            "min_incident_probability",
            "quiet_hours_enabled",
            "quiet_start_hour",
            "quiet_end_hour",
            "updated_by",
            "expires_at",
            "is_deleted",
            "updated_at",
        ],
    )


def get_alert_delivery_events(conn, limit=250, outcome=None, domain=None, event_type=None):
    safe_limit = max(1, min(int(limit), 500))

    filters = []
    if outcome:
        filters.append(f"outcome = {_quote(outcome)}")
    if domain:
        filters.append(f"domain = {_quote(domain)}")
    if event_type:
        filters.append(f"JSONExtractString(metadata_json, 'event_type') = {_quote(event_type)}")

    where_clause = f"WHERE {' AND '.join(filters)}" if filters else ""

    rows = _query_rows(
        conn,
        f"""
        SELECT id, created_at, domain, outcome, trigger_summary, reason, metadata_json
        FROM alert_delivery_events
        {where_clause}
        ORDER BY id DESC
        LIMIT {safe_limit}
        """
    )

    events = []
    for row in rows:
        metadata = {}
        raw_metadata = row.get("metadata_json")
        if raw_metadata:
            try:
                parsed = json.loads(raw_metadata)
                if isinstance(parsed, dict):
                    metadata = parsed
            except json.JSONDecodeError:
                metadata = {}

        events.append({
            "id": row.get("id"),
            "created_at": row.get("created_at"),
            "domain": row.get("domain"),
            "outcome": row.get("outcome") or "sent",
            "trigger_summary": row.get("trigger_summary"),
            "reason": row.get("reason"),
            "metadata": metadata,
        })

    return events


def append_alert_delivery_events(conn, entries):
    if not isinstance(entries, list) or len(entries) == 0:
        return

    next_event_id = _next_id(conn, "alert_delivery_events")
    rows = []

    for index, entry in enumerate(entries):
        item = entry if isinstance(entry, dict) else {}
        metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
        created_at = _parse_datetime(item.get("created_at")) or _utc_now()

        rows.append([
            next_event_id + index,
            created_at,
            item.get("domain"),
            str(item.get("outcome") or "sent"),
            item.get("trigger_summary"),
            item.get("reason"),
            json.dumps(metadata, separators=(",", ":")),
        ])

    conn.client.insert(
        "alert_delivery_events",
        rows,
        column_names=[
            "id",
            "created_at",
            "domain",
            "outcome",
            "trigger_summary",
            "reason",
            "metadata_json",
        ],
    )


def clear_alert_delivery_events(conn):
    conn.client.command("TRUNCATE TABLE alert_delivery_events")


def get_domain_daily_metrics(conn, lookback_days=120):
    safe_days = max(14, min(_to_int(lookback_days, default=120), 1825))
    return _query_rows(
        conn,
        f"""
        SELECT
            r.policy_domain AS domain,
            formatDateTime(toDateTime(ifNull(r.date_begin, 0)), '%Y-%m-%d') AS date,
            sum(ifNull(rc.count, 0)) AS total_count,
            sum(if(rc.dkim_alignment = 'pass' OR rc.spf_alignment = 'pass', ifNull(rc.count, 0), 0)) AS pass_count,
            sum(
                if(
                    ifNull(rc.dkim_alignment, 'fail') != 'pass'
                    AND ifNull(rc.spf_alignment, 'fail') != 'pass',
                    ifNull(rc.count, 0),
                    0
                )
            ) AS fail_count,
            uniqExactIf(
                coalesce(nullIf(rc.source_ip, ''), '__unknown__'),
                isNotNull(rc.id)
                AND ifNull(rc.dkim_alignment, 'fail') != 'pass'
                AND ifNull(rc.spf_alignment, 'fail') != 'pass'
            ) AS failing_source_count,
            argMax(r.policy_p, tuple(ifNull(r.date_end, 0), r.id)) AS policy_p
        FROM reports r
        LEFT JOIN records rc ON rc.report_id = r.id
        WHERE toDateTime(ifNull(r.date_begin, 0)) >= now() - INTERVAL {safe_days} DAY
        GROUP BY r.policy_domain, date
        ORDER BY r.policy_domain, date
        """
    )


def get_domain_source_signatures(conn, lookback_days=365):
    safe_days = max(30, min(_to_int(lookback_days, default=365), 3650))
    return _query_rows(
        conn,
        f"""
        SELECT
            r.policy_domain AS domain,
            coalesce(nullIf(rc.source_ip, ''), '__unknown__') AS source_ip,
            coalesce(nullIf(rc.header_from, ''), '__unknown__') AS header_from,
            formatDateTime(min(toDateTime(ifNull(r.date_begin, 0))), '%Y-%m-%d') AS first_seen,
            formatDateTime(max(toDateTime(ifNull(r.date_begin, 0))), '%Y-%m-%d') AS last_seen,
            sum(ifNull(rc.count, 0)) AS total_count,
            sum(
                if(
                    ifNull(rc.dkim_alignment, 'fail') != 'pass'
                    AND ifNull(rc.spf_alignment, 'fail') != 'pass',
                    ifNull(rc.count, 0),
                    0
                )
            ) AS fail_count
        FROM records rc
        INNER JOIN reports r ON r.id = rc.report_id
        WHERE toDateTime(ifNull(r.date_begin, 0)) >= now() - INTERVAL {safe_days} DAY
        GROUP BY domain, source_ip, header_from
        HAVING total_count > 0
        ORDER BY domain ASC, fail_count DESC, total_count DESC
        """
    )


def get_database_size_bytes(conn):
    db_name = _settings()["database"]
    row = _query_one_raw(
        conn,
        f"""
        SELECT toInt64(coalesce(sumIf(bytes_on_disk, active), 0)) AS total_bytes
        FROM system.parts
        WHERE database = {_quote(db_name)}
        """
    )
    return _to_int(row.get("total_bytes") if row else 0, default=0) or 0


def get_all_domains(conn):
    return _query_rows(
        conn,
        """
        SELECT policy_domain AS domain, count() AS report_count
        FROM reports
        GROUP BY policy_domain
        ORDER BY policy_domain
        """
    )


def get_overview_rows(conn):
    return _query_rows(
        conn,
        """
        SELECT
            r.policy_domain AS domain,
            uniqExact(r.id) AS report_count,
            sum(ifNull(rc.count, 0)) AS total_count,
            sum(if(rc.dkim_alignment = 'pass' OR rc.spf_alignment = 'pass', ifNull(rc.count, 0), 0)) AS pass_count,
            sum(
                if(
                    ifNull(rc.dkim_alignment, 'fail') != 'pass'
                    AND ifNull(rc.spf_alignment, 'fail') != 'pass',
                    ifNull(rc.count, 0),
                    0
                )
            ) AS fail_count,
            sum(if(rc.disposition = 'reject', ifNull(rc.count, 0), 0)) AS reject_count,
            sum(if(rc.disposition = 'quarantine', ifNull(rc.count, 0), 0)) AS quarantine_count,
            uniqExactIf(
                coalesce(nullIf(rc.source_ip, ''), '__unknown__'),
                isNotNull(rc.id)
                AND ifNull(rc.dkim_alignment, 'fail') != 'pass'
                AND ifNull(rc.spf_alignment, 'fail') != 'pass'
            ) AS failing_source_count,
            argMaxIf(
                coalesce(nullIf(rc.source_ip, ''), '__unknown__'),
                ifNull(rc.count, 0),
                ifNull(rc.dkim_alignment, 'fail') != 'pass'
                AND ifNull(rc.spf_alignment, 'fail') != 'pass'
            ) AS top_failing_source_ip,
            argMaxIf(
                coalesce(nullIf(rc.header_from, ''), nullIf(rc.envelope_from, ''), '__unknown__'),
                ifNull(rc.count, 0),
                ifNull(rc.dkim_alignment, 'fail') != 'pass'
                AND ifNull(rc.spf_alignment, 'fail') != 'pass'
            ) AS top_failing_sender,
            argMax(r.policy_p, tuple(ifNull(r.date_end, 0), r.id)) AS policy_p,
            argMax(r.policy_sp, tuple(ifNull(r.date_end, 0), r.id)) AS policy_sp,
            argMax(r.policy_pct, tuple(ifNull(r.date_end, 0), r.id)) AS policy_pct,
            argMax(r.policy_adkim, tuple(ifNull(r.date_end, 0), r.id)) AS policy_adkim,
            argMax(r.policy_aspf, tuple(ifNull(r.date_end, 0), r.id)) AS policy_aspf,
            argMax(r.org_name, tuple(ifNull(r.date_end, 0), r.id)) AS latest_org_name,
            argMax(r.email, tuple(ifNull(r.date_end, 0), r.id)) AS latest_email,
            argMax(r.report_id, tuple(ifNull(r.date_end, 0), r.id)) AS latest_report_id,
            argMax(r.date_begin, tuple(ifNull(r.date_end, 0), r.id)) AS latest_date_begin,
            argMax(r.date_end, tuple(ifNull(r.date_end, 0), r.id)) AS latest_date_end
        FROM reports r
        LEFT JOIN records rc ON rc.report_id = r.id
        GROUP BY r.policy_domain
        ORDER BY r.policy_domain
        """
    )


def get_domain_summary(conn, domain, start_ts=None, end_ts=None):
    domain_q = _quote(domain)
    report_time_filters = _domain_time_predicates(
        start_ts=start_ts,
        end_ts=end_ts,
        column_expr="ifNull(date_begin, 0)",
    )
    report_where_clause = " AND ".join([f"policy_domain = {domain_q}", *report_time_filters])

    exists = _query_one(conn, f"SELECT id FROM reports WHERE {report_where_clause} LIMIT 1")
    if not exists:
        return {}

    joined_time_filters = _domain_time_predicates(start_ts=start_ts, end_ts=end_ts)
    joined_where_clause = " AND ".join([f"r.policy_domain = {domain_q}", *joined_time_filters])

    summary = _query_one(
        conn,
        f"""
        SELECT
            sum(rc.count) AS total_count,
            sum(if(rc.dkim_alignment = 'pass' OR rc.spf_alignment = 'pass', rc.count, 0)) AS pass_count,
            sum(if(ifNull(rc.dkim_alignment, 'fail') != 'pass'
                  AND ifNull(rc.spf_alignment, 'fail') != 'pass', rc.count, 0)) AS fail_count,
            sum(if(rc.spf_alignment = 'pass', rc.count, 0)) AS spf_aligned_count,
            sum(if(rc.dkim_alignment = 'pass', rc.count, 0)) AS dkim_aligned_count,
            sum(if(rc.spf_result = 'pass', rc.count, 0)) AS spf_auth_pass_count,
            sum(if(rc.dkim_result = 'pass', rc.count, 0)) AS dkim_auth_pass_count,
            sum(if(rc.disposition = 'reject', rc.count, 0)) AS reject_count,
            sum(if(rc.disposition = 'quarantine', rc.count, 0)) AS quarantine_count,
            sum(if(ifNull(rc.disposition, 'none') = 'none', rc.count, 0)) AS none_count,
            uniqExactIf(
                coalesce(nullIf(rc.source_ip, ''), '__unknown__'),
                ifNull(rc.dkim_alignment, 'fail') != 'pass'
                AND ifNull(rc.spf_alignment, 'fail') != 'pass'
            ) AS failing_source_count,
            uniqExact(r.id) AS report_count
        FROM records rc
        INNER JOIN reports r ON r.id = rc.report_id
        WHERE {joined_where_clause}
        """
    )

    latest_policy = _query_one(
        conn,
        f"""
        SELECT policy_p, policy_sp, policy_pct, policy_adkim, policy_aspf
        FROM reports
        WHERE {report_where_clause}
        ORDER BY ifNull(date_end, 0) DESC, id DESC
        LIMIT 1
        """
    )

    summary = summary or {}
    summary["policy"] = latest_policy or {}
    return summary


def get_domain_sources(conn, domain, start_ts=None, end_ts=None):
    domain_q = _quote(domain)
    where_clause = " AND ".join([
        f"r.policy_domain = {domain_q}",
        *_domain_time_predicates(start_ts=start_ts, end_ts=end_ts),
    ])

    return _query_rows(
        conn,
        f"""
        SELECT
            rc.source_ip,
            rc.header_from,
            rc.envelope_from,
            rc.envelope_to,
            sum(rc.count) AS total_count,
            sum(if(rc.dkim_alignment = 'pass', rc.count, 0)) AS dkim_aligned_count,
            sum(if(rc.spf_alignment = 'pass', rc.count, 0)) AS spf_aligned_count,
            sum(if(rc.dkim_result = 'pass', rc.count, 0)) AS dkim_auth_pass_count,
            sum(if(rc.spf_result = 'pass', rc.count, 0)) AS spf_auth_pass_count,
            sum(if(rc.dkim_alignment = 'pass' OR rc.spf_alignment = 'pass', rc.count, 0)) AS pass_count,
            sum(if(ifNull(rc.dkim_alignment, 'fail') != 'pass'
                  AND ifNull(rc.spf_alignment, 'fail') != 'pass', rc.count, 0)) AS fail_count,
            sum(if(rc.disposition = 'reject', rc.count, 0)) AS reject_count,
            sum(if(rc.disposition = 'quarantine', rc.count, 0)) AS quarantine_count,
            sum(if(ifNull(rc.disposition, 'none') = 'none', rc.count, 0)) AS none_count
        FROM records rc
        INNER JOIN reports r ON r.id = rc.report_id
        WHERE {where_clause}
        GROUP BY rc.source_ip, rc.header_from, rc.envelope_from, rc.envelope_to
        ORDER BY total_count DESC
        """
    )


def get_domain_failures(conn, domain, start_ts=None, end_ts=None):
    domain_q = _quote(domain)
    where_clauses = [
        f"r.policy_domain = {domain_q}",
        *_domain_time_predicates(start_ts=start_ts, end_ts=end_ts),
        "ifNull(rc.dkim_alignment, 'fail') != 'pass'",
        "ifNull(rc.spf_alignment, 'fail') != 'pass'",
    ]
    where_clause = " AND ".join(where_clauses)

    return _query_rows(
        conn,
        f"""
        SELECT
            rc.source_ip,
            rc.count,
            rc.disposition,
            rc.dkim_result,
            rc.dkim_alignment,
            rc.dkim_domain,
            rc.dkim_selector,
            rc.spf_result,
            rc.spf_alignment,
            rc.spf_domain,
            rc.header_from,
            rc.envelope_from,
            rc.envelope_to,
            rc.override_reason_type,
            rc.override_reason_comment,
            r.date_begin,
            r.date_end,
            r.org_name
        FROM records rc
        INNER JOIN reports r ON r.id = rc.report_id
        WHERE {where_clause}
        ORDER BY r.date_begin DESC
        """
    )


def get_failure_trend(conn, domain, start_ts=None, end_ts=None):
    domain_q = _quote(domain)
    where_clause = " AND ".join([
        f"r.policy_domain = {domain_q}",
        *_domain_time_predicates(start_ts=start_ts, end_ts=end_ts),
    ])

    return _query_rows(
        conn,
        f"""
        SELECT
            formatDateTime(toDateTime(ifNull(r.date_begin, 0)), '%Y-%m-%d') AS date,
            sum(if(ifNull(rc.dkim_alignment, 'fail') != 'pass'
                  AND ifNull(rc.spf_alignment, 'fail') != 'pass', rc.count, 0)) AS fail_count,
            sum(rc.count) AS total_count
        FROM records rc
        INNER JOIN reports r ON r.id = rc.report_id
        WHERE {where_clause}
        GROUP BY date
        ORDER BY date ASC
        """
    )


def get_latest_report_metadata(conn, domain, start_ts=None, end_ts=None):
    domain_q = _quote(domain)
    where_clause = " AND ".join([
        f"policy_domain = {domain_q}",
        *_domain_time_predicates(
            start_ts=start_ts,
            end_ts=end_ts,
            column_expr="ifNull(date_begin, 0)",
        ),
    ])

    return _query_one(
        conn,
        f"""
        SELECT org_name, email, report_id, date_begin, date_end
        FROM reports
        WHERE {where_clause}
        ORDER BY ifNull(date_end, 0) DESC, id DESC
        LIMIT 1
        """
    )


def get_ip_geo_cache(conn, source_ip):
    if not source_ip:
        return None

    source_ip_q = _quote(source_ip)
    return _query_one(
        conn,
        f"""
        SELECT country_code, country_name, latitude, longitude, provider
        FROM ip_geo_cache
        WHERE ip_address = {source_ip_q}
        ORDER BY updated_at DESC
        LIMIT 1
        """
    )


def get_ip_geo_cache_bulk(conn, source_ips):
    if not isinstance(source_ips, (list, tuple, set)):
        return {}

    normalized_ips = sorted({str(value).strip() for value in source_ips if str(value).strip()})
    if not normalized_ips:
        return {}

    ips_q = ", ".join(_quote(ip) for ip in normalized_ips)
    rows = _query_rows(
        conn,
        f"""
        SELECT
            ip_address,
            argMax(country_code, updated_at) AS country_code,
            argMax(country_name, updated_at) AS country_name,
            argMax(latitude, updated_at) AS latitude,
            argMax(longitude, updated_at) AS longitude,
            argMax(provider, updated_at) AS provider
        FROM ip_geo_cache
        WHERE ip_address IN ({ips_q})
        GROUP BY ip_address
        """
    )

    return {
        row["ip_address"]: {
            "country_code": row.get("country_code"),
            "country_name": row.get("country_name"),
            "latitude": row.get("latitude"),
            "longitude": row.get("longitude"),
            "provider": row.get("provider"),
        }
        for row in rows
        if row.get("ip_address")
    }


def upsert_ip_geo_cache(conn, source_ip, geo):
    if not source_ip or geo is None:
        return

    conn.client.insert(
        "ip_geo_cache",
        [[
            source_ip,
            geo.get("country_code"),
            geo.get("country_name"),
            geo.get("latitude"),
            geo.get("longitude"),
            geo.get("provider"),
            _utc_now(),
        ]],
        column_names=[
            "ip_address",
            "country_code",
            "country_name",
            "latitude",
            "longitude",
            "provider",
            "updated_at",
        ],
    )


def reset_database(conn):
    for table_name in (
        "records",
        "reports",
        "ingest_runs",
        "ingest_events",
        "ip_geo_cache",
        "alerting_settings",
        "queue_workflow",
        "domain_investigation_checklists",
        "source_trust_overrides",
        "alerting_domain_overrides",
        "alert_delivery_events",
    ):
        conn.client.command(f"TRUNCATE TABLE {table_name}")


def create_ingest_run(conn, data):
    run_id = _next_id(conn, "ingest_runs")
    now = _utc_now()
    conn.client.insert(
        "ingest_runs",
        [[
            run_id,
            data.get("status", "running"),
            data.get("imap_folder"),
            0,
            0,
            0,
            0,
            None,
            now,
            None,
            now,
        ]],
        column_names=[
            "id",
            "status",
            "imap_folder",
            "fetched",
            "imported",
            "skipped",
            "errors",
            "error_message",
            "started_at",
            "finished_at",
            "version",
        ],
    )
    return run_id


def update_ingest_run(conn, run_id, data):
    run_id = _to_int(run_id, default=0)
    existing = _get_ingest_run_raw(conn, run_id)

    now = _utc_now()
    started_at = existing["started_at"] if existing else now
    imap_folder = data.get("imap_folder") if "imap_folder" in data else (existing.get("imap_folder") if existing else None)

    conn.client.insert(
        "ingest_runs",
        [[
            run_id,
            data.get("status", "completed"),
            imap_folder,
            _to_int(data.get("fetched"), default=_to_int(existing.get("fetched") if existing else 0, default=0)),
            _to_int(data.get("imported"), default=_to_int(existing.get("imported") if existing else 0, default=0)),
            _to_int(data.get("skipped"), default=_to_int(existing.get("skipped") if existing else 0, default=0)),
            _to_int(data.get("errors"), default=_to_int(existing.get("errors") if existing else 0, default=0)),
            data.get("error_message"),
            started_at,
            now,
            now,
        ]],
        column_names=[
            "id",
            "status",
            "imap_folder",
            "fetched",
            "imported",
            "skipped",
            "errors",
            "error_message",
            "started_at",
            "finished_at",
            "version",
        ],
    )


def create_ingest_event(conn, data):
    event_ids = create_ingest_events_batch(conn, [data])
    return event_ids[0]


def create_ingest_events_batch(conn, entries):
    if not isinstance(entries, list) or len(entries) == 0:
        return []

    event_ids = _next_id_batch(conn, "ingest_events", len(entries))
    rows = []

    for event_id, entry in zip(event_ids, entries):
        data = entry if isinstance(entry, dict) else {}
        message = data.get("message")
        if message is None:
            message = ""

        rows.append([
            event_id,
            _to_int(data.get("run_id"), default=0),
            data.get("level", "info"),
            data.get("stage", "worker"),
            str(message),
            _utc_now(),
        ])

    conn.client.insert(
        "ingest_events",
        rows,
        column_names=["id", "run_id", "level", "stage", "message", "created_at"],
    )

    return event_ids


def get_ingest_events(conn, run_id=None, since_id=None, limit=250):
    safe_limit = max(1, min(int(limit), 500))

    filters = []
    if run_id is not None:
        filters.append(f"run_id = {_to_int(run_id, default=0)}")
    if since_id is not None:
        filters.append(f"id > {_to_int(since_id, default=0)}")

    where_clause = f"WHERE {' AND '.join(filters)}" if filters else ""

    events = _query_rows(
        conn,
        f"""
        SELECT id, run_id, level, stage, message, created_at
        FROM ingest_events
        {where_clause}
        ORDER BY id DESC
        LIMIT {safe_limit}
        """
    )
    events.reverse()
    return events


def get_latest_ingest_run(conn):
    runs = get_ingest_runs(conn, limit=1)
    return runs[0] if runs else None


def get_ingest_runs(conn, limit=10):
    safe_limit = max(1, int(limit))
    return _query_rows(
        conn,
        f"""
        SELECT *
        FROM ({_ingest_runs_snapshot_query()})
        ORDER BY id DESC
        LIMIT {safe_limit}
        """
    )


def has_running_ingest_run(conn):
    return get_running_ingest_run(conn) is not None


def get_running_ingest_run(conn):
    return _query_one(
        conn,
        f"""
        SELECT *
        FROM ({_ingest_runs_snapshot_query()})
        WHERE status = 'running'
        ORDER BY id DESC
        LIMIT 1
        """
    )
