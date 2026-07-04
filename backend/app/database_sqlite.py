import sqlite3


def is_connection(conn):
    return isinstance(conn, sqlite3.Connection)


def _table_columns(conn, table_name):
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {row["name"] for row in rows}


def _ensure_columns(conn, table_name, columns):
    existing = _table_columns(conn, table_name)
    for column_name, definition in columns.items():
        if column_name in existing:
            continue
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}")


def init_db(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    cursor.executescript("""
        CREATE TABLE IF NOT EXISTS reports (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            policy_domain TEXT NOT NULL,
            org_name    TEXT,
            email       TEXT,
            report_id   TEXT UNIQUE NOT NULL,
            date_begin  INTEGER,
            date_end    INTEGER,
            policy_adkim TEXT,
            policy_aspf TEXT,
            policy_p    TEXT,
            policy_sp   TEXT,
            policy_pct  INTEGER,
            raw_xml     TEXT,
            created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS records (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            report_id       INTEGER NOT NULL REFERENCES reports(id),
            source_ip       TEXT,
            count           INTEGER DEFAULT 0,
            disposition     TEXT,
            dkim_result     TEXT,
            dkim_alignment  TEXT,
            spf_result      TEXT,
            spf_alignment   TEXT,
            dkim_domain     TEXT,
            dkim_selector   TEXT,
            spf_domain      TEXT,
            header_from     TEXT,
            envelope_from   TEXT,
            envelope_to     TEXT,
            override_reason_type TEXT,
            override_reason_comment TEXT
        );

        CREATE TABLE IF NOT EXISTS ingest_runs (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            status          TEXT NOT NULL,
            imap_folder     TEXT,
            fetched         INTEGER DEFAULT 0,
            imported        INTEGER DEFAULT 0,
            skipped         INTEGER DEFAULT 0,
            errors          INTEGER DEFAULT 0,
            error_message   TEXT,
            started_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
            finished_at     DATETIME
        );

        CREATE TABLE IF NOT EXISTS ingest_events (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id          INTEGER NOT NULL REFERENCES ingest_runs(id),
            level           TEXT NOT NULL DEFAULT 'info',
            stage           TEXT NOT NULL,
            message         TEXT NOT NULL,
            created_at      DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS ip_geo_cache (
            ip_address       TEXT PRIMARY KEY,
            country_code     TEXT,
            country_name     TEXT,
            latitude         REAL,
            longitude        REAL,
            provider         TEXT,
            updated_at       DATETIME DEFAULT CURRENT_TIMESTAMP
        );
    """)

    _ensure_columns(conn, "reports", {
        "policy_adkim": "TEXT",
        "policy_aspf": "TEXT",
        "policy_p": "TEXT",
        "policy_sp": "TEXT",
        "policy_pct": "INTEGER",
    })
    _ensure_columns(conn, "records", {
        "dkim_domain": "TEXT",
        "dkim_selector": "TEXT",
        "spf_domain": "TEXT",
        "envelope_from": "TEXT",
        "envelope_to": "TEXT",
        "override_reason_type": "TEXT",
        "override_reason_comment": "TEXT",
    })

    conn.commit()
    return conn


def get_db(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def report_exists(conn, report_id):
    row = conn.execute(
        "SELECT id FROM reports WHERE report_id = ?", (report_id,)
    ).fetchone()
    return row is not None


def insert_report(conn, data):
    cursor = conn.execute(
        """
        INSERT INTO reports
            (policy_domain, org_name, email, report_id, date_begin, date_end,
             policy_adkim, policy_aspf, policy_p, policy_sp, policy_pct, raw_xml)
        VALUES
            (:policy_domain, :org_name, :email, :report_id, :date_begin, :date_end,
             :policy_adkim, :policy_aspf, :policy_p, :policy_sp, :policy_pct, :raw_xml)
        """,
        data,
    )
    conn.commit()
    return cursor.lastrowid


def insert_record(conn, data):
    conn.execute(
        """
        INSERT INTO records
            (report_id, source_ip, count, disposition,
             dkim_result, dkim_alignment, spf_result, spf_alignment,
             dkim_domain, dkim_selector, spf_domain,
             header_from, envelope_from, envelope_to,
             override_reason_type, override_reason_comment)
        VALUES
            (:report_id, :source_ip, :count, :disposition,
             :dkim_result, :dkim_alignment, :spf_result, :spf_alignment,
             :dkim_domain, :dkim_selector, :spf_domain,
             :header_from, :envelope_from, :envelope_to,
             :override_reason_type, :override_reason_comment)
        """,
        data,
    )
    conn.commit()


def get_all_domains(conn):
    rows = conn.execute(
        """
        SELECT policy_domain AS domain, COUNT(*) AS report_count
        FROM reports
        GROUP BY policy_domain
        ORDER BY policy_domain
        """
    ).fetchall()
    return [dict(r) for r in rows]


def get_domain_summary(conn, domain, start_ts=None, end_ts=None):
    where_parts = ["r.policy_domain = ?"]
    params = [domain]

    if start_ts is not None:
        where_parts.append("COALESCE(r.date_begin, 0) >= ?")
        params.append(int(start_ts))

    if end_ts is not None:
        where_parts.append("COALESCE(r.date_begin, 0) <= ?")
        params.append(int(end_ts))

    where_clause = " AND ".join(where_parts)

    row = conn.execute(
        f"""
        SELECT
            SUM(rc.count)                                                          AS total_count,
            SUM(CASE WHEN rc.dkim_alignment = 'pass'
                      OR  rc.spf_alignment  = 'pass' THEN rc.count ELSE 0 END)    AS pass_count,
            SUM(CASE WHEN COALESCE(rc.dkim_alignment, 'fail') != 'pass'
                      AND COALESCE(rc.spf_alignment, 'fail')  != 'pass'
                     THEN rc.count ELSE 0 END)                                     AS fail_count,
            SUM(CASE WHEN rc.spf_alignment = 'pass' THEN rc.count ELSE 0 END)     AS spf_aligned_count,
            SUM(CASE WHEN rc.dkim_alignment = 'pass' THEN rc.count ELSE 0 END)    AS dkim_aligned_count,
            SUM(CASE WHEN rc.spf_result = 'pass' THEN rc.count ELSE 0 END)        AS spf_auth_pass_count,
            SUM(CASE WHEN rc.dkim_result = 'pass' THEN rc.count ELSE 0 END)       AS dkim_auth_pass_count,
            SUM(CASE WHEN rc.disposition = 'reject' THEN rc.count ELSE 0 END)     AS reject_count,
            SUM(CASE WHEN rc.disposition = 'quarantine' THEN rc.count ELSE 0 END) AS quarantine_count,
            SUM(CASE WHEN COALESCE(rc.disposition, 'none') = 'none'
                     THEN rc.count ELSE 0 END)                                     AS none_count,
            COUNT(DISTINCT CASE
                WHEN COALESCE(rc.dkim_alignment, 'fail') != 'pass'
                 AND COALESCE(rc.spf_alignment, 'fail')  != 'pass'
                THEN COALESCE(NULLIF(rc.source_ip, ''), '__unknown__')
            END)                                                                   AS failing_source_count,
            COUNT(DISTINCT r.id)                                                   AS report_count
        FROM records rc
        JOIN reports r ON r.id = rc.report_id
        WHERE {where_clause}
        """,
        tuple(params),
    ).fetchone()
    if not row:
        return {}

    latest_policy_params = [domain]
    latest_policy_filters = ["policy_domain = ?"]
    if start_ts is not None:
        latest_policy_filters.append("COALESCE(date_begin, 0) >= ?")
        latest_policy_params.append(int(start_ts))
    if end_ts is not None:
        latest_policy_filters.append("COALESCE(date_begin, 0) <= ?")
        latest_policy_params.append(int(end_ts))
    latest_policy_where = " AND ".join(latest_policy_filters)

    summary = dict(row)
    latest_policy = conn.execute(
        f"""
        SELECT policy_p, policy_sp, policy_pct, policy_adkim, policy_aspf
        FROM reports
        WHERE {latest_policy_where}
        ORDER BY date_end DESC, id DESC
        LIMIT 1
        """,
        tuple(latest_policy_params),
    ).fetchone()
    summary["policy"] = dict(latest_policy) if latest_policy else {}
    return summary


def get_domain_sources(conn, domain, start_ts=None, end_ts=None):
    where_parts = ["r.policy_domain = ?"]
    params = [domain]

    if start_ts is not None:
        where_parts.append("COALESCE(r.date_begin, 0) >= ?")
        params.append(int(start_ts))

    if end_ts is not None:
        where_parts.append("COALESCE(r.date_begin, 0) <= ?")
        params.append(int(end_ts))

    where_clause = " AND ".join(where_parts)

    rows = conn.execute(
        f"""
        SELECT
            rc.source_ip,
            rc.header_from,
            rc.envelope_from,
            rc.envelope_to,
            SUM(rc.count)                                                       AS total_count,
            SUM(CASE WHEN rc.dkim_alignment = 'pass' THEN rc.count ELSE 0 END) AS dkim_aligned_count,
            SUM(CASE WHEN rc.spf_alignment  = 'pass' THEN rc.count ELSE 0 END) AS spf_aligned_count,
            SUM(CASE WHEN rc.dkim_result = 'pass' THEN rc.count ELSE 0 END)    AS dkim_auth_pass_count,
            SUM(CASE WHEN rc.spf_result  = 'pass' THEN rc.count ELSE 0 END)    AS spf_auth_pass_count,
            SUM(CASE WHEN rc.dkim_alignment = 'pass'
                      OR  rc.spf_alignment  = 'pass' THEN rc.count ELSE 0 END)  AS pass_count,
            SUM(CASE WHEN COALESCE(rc.dkim_alignment, 'fail') != 'pass'
                      AND COALESCE(rc.spf_alignment, 'fail')  != 'pass'
                     THEN rc.count ELSE 0 END)                                   AS fail_count,
            SUM(CASE WHEN rc.disposition = 'reject' THEN rc.count ELSE 0 END)   AS reject_count,
            SUM(CASE WHEN rc.disposition = 'quarantine' THEN rc.count ELSE 0 END) AS quarantine_count,
            SUM(CASE WHEN COALESCE(rc.disposition, 'none') = 'none'
                     THEN rc.count ELSE 0 END)                                   AS none_count
        FROM records rc
        JOIN reports r ON r.id = rc.report_id
        WHERE {where_clause}
        GROUP BY rc.source_ip, rc.header_from, rc.envelope_from, rc.envelope_to
        ORDER BY total_count DESC
        """,
        tuple(params),
    ).fetchall()
    return [dict(r) for r in rows]


def get_domain_failures(conn, domain, start_ts=None, end_ts=None):
    where_parts = [
        "r.policy_domain = ?",
        "(COALESCE(rc.dkim_alignment, 'fail') != 'pass' AND COALESCE(rc.spf_alignment, 'fail') != 'pass')",
    ]
    params = [domain]

    if start_ts is not None:
        where_parts.append("COALESCE(r.date_begin, 0) >= ?")
        params.append(int(start_ts))

    if end_ts is not None:
        where_parts.append("COALESCE(r.date_begin, 0) <= ?")
        params.append(int(end_ts))

    where_clause = " AND ".join(where_parts)

    rows = conn.execute(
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
        JOIN reports r ON r.id = rc.report_id
        WHERE {where_clause}
        ORDER BY r.date_begin DESC
        """,
        tuple(params),
    ).fetchall()
    return [dict(r) for r in rows]


def get_failure_trend(conn, domain, start_ts=None, end_ts=None):
    where_parts = ["r.policy_domain = ?"]
    params = [domain]

    if start_ts is not None:
        where_parts.append("COALESCE(r.date_begin, 0) >= ?")
        params.append(int(start_ts))

    if end_ts is not None:
        where_parts.append("COALESCE(r.date_begin, 0) <= ?")
        params.append(int(end_ts))

    where_clause = " AND ".join(where_parts)

    rows = conn.execute(
        f"""
        SELECT
            DATE(r.date_begin, 'unixepoch') AS date,
            SUM(CASE WHEN COALESCE(rc.dkim_alignment, 'fail') != 'pass'
                      AND COALESCE(rc.spf_alignment, 'fail') != 'pass'
                     THEN rc.count ELSE 0 END) AS fail_count,
            SUM(rc.count) AS total_count
        FROM records rc
        JOIN reports r ON r.id = rc.report_id
        WHERE {where_clause}
        GROUP BY DATE(r.date_begin, 'unixepoch')
        ORDER BY date ASC
        """,
        tuple(params),
    ).fetchall()
    return [dict(r) for r in rows]


def get_latest_report_metadata(conn, domain, start_ts=None, end_ts=None):
    where_parts = ["policy_domain = ?"]
    params = [domain]

    if start_ts is not None:
        where_parts.append("COALESCE(date_begin, 0) >= ?")
        params.append(int(start_ts))

    if end_ts is not None:
        where_parts.append("COALESCE(date_begin, 0) <= ?")
        params.append(int(end_ts))

    where_clause = " AND ".join(where_parts)

    row = conn.execute(
        f"""
        SELECT org_name, email, report_id, date_begin, date_end
        FROM reports
        WHERE {where_clause}
        ORDER BY date_end DESC, id DESC
        LIMIT 1
        """,
        tuple(params),
    ).fetchone()
    return dict(row) if row else None


def get_ip_geo_cache(conn, source_ip):
    if not source_ip:
        return None

    row = conn.execute(
        """
        SELECT country_code, country_name, latitude, longitude, provider
        FROM ip_geo_cache
        WHERE ip_address = ?
        """,
        (source_ip,),
    ).fetchone()
    return dict(row) if row else None


def upsert_ip_geo_cache(conn, source_ip, geo):
    if not source_ip or geo is None:
        return

    conn.execute(
        """
        INSERT INTO ip_geo_cache (ip_address, country_code, country_name, latitude, longitude, provider, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(ip_address) DO UPDATE SET
            country_code = excluded.country_code,
            country_name = excluded.country_name,
            latitude = excluded.latitude,
            longitude = excluded.longitude,
            provider = excluded.provider,
            updated_at = CURRENT_TIMESTAMP
        """,
        (
            source_ip,
            geo.get("country_code"),
            geo.get("country_name"),
            geo.get("latitude"),
            geo.get("longitude"),
            geo.get("provider"),
        ),
    )
    conn.commit()


def reset_database(conn):
    conn.execute("DELETE FROM records")
    conn.execute("DELETE FROM reports")
    conn.execute("DELETE FROM ingest_runs")
    conn.execute("DELETE FROM ingest_events")
    conn.execute("DELETE FROM sqlite_sequence WHERE name IN ('records', 'reports', 'ingest_runs', 'ingest_events')")
    conn.commit()


def create_ingest_run(conn, data):
    cursor = conn.execute(
        """
        INSERT INTO ingest_runs (status, imap_folder)
        VALUES (:status, :imap_folder)
        """,
        data,
    )
    conn.commit()
    return cursor.lastrowid


def update_ingest_run(conn, run_id, data):
    conn.execute(
        """
        UPDATE ingest_runs
        SET
            status = :status,
            fetched = :fetched,
            imported = :imported,
            skipped = :skipped,
            errors = :errors,
            error_message = :error_message,
            finished_at = CURRENT_TIMESTAMP
        WHERE id = :id
        """,
        {
            "id": run_id,
            "status": data.get("status", "completed"),
            "fetched": data.get("fetched", 0),
            "imported": data.get("imported", 0),
            "skipped": data.get("skipped", 0),
            "errors": data.get("errors", 0),
            "error_message": data.get("error_message"),
        },
    )
    conn.commit()


def create_ingest_event(conn, data):
    cursor = conn.execute(
        """
        INSERT INTO ingest_events (run_id, level, stage, message)
        VALUES (:run_id, :level, :stage, :message)
        """,
        {
            "run_id": data["run_id"],
            "level": data.get("level", "info"),
            "stage": data.get("stage", "worker"),
            "message": data["message"],
        },
    )
    conn.commit()
    return cursor.lastrowid


def get_ingest_events(conn, run_id=None, since_id=None, limit=250):
    safe_limit = max(1, min(int(limit), 500))

    query = [
        """
        SELECT id, run_id, level, stage, message, created_at
        FROM ingest_events
        """
    ]
    params = []
    conditions = []

    if run_id is not None:
        conditions.append("run_id = ?")
        params.append(run_id)

    if since_id is not None:
        conditions.append("id > ?")
        params.append(since_id)

    if conditions:
        query.append("WHERE " + " AND ".join(conditions))

    query.append("ORDER BY id DESC LIMIT ?")
    params.append(safe_limit)

    rows = conn.execute("\n".join(query), tuple(params)).fetchall()
    events = [dict(row) for row in rows]
    events.reverse()
    return events


def get_latest_ingest_run(conn):
    row = conn.execute(
        """
        SELECT *
        FROM ingest_runs
        ORDER BY id DESC
        LIMIT 1
        """
    ).fetchone()
    return dict(row) if row else None


def get_ingest_runs(conn, limit=10):
    rows = conn.execute(
        """
        SELECT *
        FROM ingest_runs
        ORDER BY id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def has_running_ingest_run(conn):
    row = conn.execute(
        """
        SELECT id
        FROM ingest_runs
        WHERE status = 'running'
        ORDER BY id DESC
        LIMIT 1
        """
    ).fetchone()
    return row is not None


def get_running_ingest_run(conn):
    row = conn.execute(
        """
        SELECT *
        FROM ingest_runs
        WHERE status = 'running'
        ORDER BY id DESC
        LIMIT 1
        """
    ).fetchone()
    return dict(row) if row else None
