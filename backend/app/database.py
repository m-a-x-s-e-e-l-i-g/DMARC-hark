import sqlite3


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
            header_from     TEXT
        );
    """)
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
            (policy_domain, org_name, email, report_id, date_begin, date_end, raw_xml)
        VALUES
            (:policy_domain, :org_name, :email, :report_id, :date_begin, :date_end, :raw_xml)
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
             dkim_result, dkim_alignment, spf_result, spf_alignment, header_from)
        VALUES
            (:report_id, :source_ip, :count, :disposition,
             :dkim_result, :dkim_alignment, :spf_result, :spf_alignment, :header_from)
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


def get_domain_summary(conn, domain):
    row = conn.execute(
        """
        SELECT
            SUM(rc.count)                                                          AS total_count,
            SUM(CASE WHEN rc.disposition = 'none'
                      AND rc.dkim_result = 'pass'
                      AND rc.spf_result  = 'pass' THEN rc.count ELSE 0 END)       AS pass_count,
            SUM(CASE WHEN rc.disposition != 'none'
                      OR  rc.dkim_result != 'pass'
                      OR  rc.spf_result  != 'pass' THEN rc.count ELSE 0 END)      AS fail_count,
            SUM(CASE WHEN rc.spf_result  = 'pass' THEN rc.count ELSE 0 END)       AS spf_pass,
            SUM(CASE WHEN rc.dkim_result = 'pass' THEN rc.count ELSE 0 END)       AS dkim_pass,
            COUNT(DISTINCT r.id)                                                   AS report_count
        FROM records rc
        JOIN reports r ON r.id = rc.report_id
        WHERE r.policy_domain = ?
        """,
        (domain,),
    ).fetchone()
    return dict(row) if row else {}


def get_domain_sources(conn, domain):
    rows = conn.execute(
        """
        SELECT
            rc.source_ip,
            rc.header_from,
            SUM(rc.count)                                                     AS total_count,
            SUM(CASE WHEN rc.dkim_result = 'pass' THEN rc.count ELSE 0 END)  AS dkim_pass,
            SUM(CASE WHEN rc.spf_result  = 'pass' THEN rc.count ELSE 0 END)  AS spf_pass,
            rc.disposition
        FROM records rc
        JOIN reports r ON r.id = rc.report_id
        WHERE r.policy_domain = ?
        GROUP BY rc.source_ip, rc.header_from, rc.disposition
        ORDER BY total_count DESC
        """,
        (domain,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_domain_failures(conn, domain):
    rows = conn.execute(
        """
        SELECT
            rc.source_ip,
            rc.count,
            rc.disposition,
            rc.dkim_result,
            rc.dkim_alignment,
            rc.spf_result,
            rc.spf_alignment,
            rc.header_from,
            r.date_begin,
            r.date_end,
            r.org_name
        FROM records rc
        JOIN reports r ON r.id = rc.report_id
        WHERE r.policy_domain = ?
          AND (rc.disposition != 'none'
               OR rc.dkim_result != 'pass'
               OR rc.spf_result  != 'pass')
        ORDER BY r.date_begin DESC
        """,
        (domain,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_failure_trend(conn, domain):
    rows = conn.execute(
        """
        SELECT
            DATE(r.date_begin, 'unixepoch') AS date,
            SUM(CASE WHEN rc.disposition != 'none'
                      OR  rc.dkim_result != 'pass'
                      OR  rc.spf_result  != 'pass' THEN rc.count ELSE 0 END) AS fail_count,
            SUM(rc.count) AS total_count
        FROM records rc
        JOIN reports r ON r.id = rc.report_id
        WHERE r.policy_domain = ?
        GROUP BY DATE(r.date_begin, 'unixepoch')
        ORDER BY date ASC
        """,
        (domain,),
    ).fetchall()
    return [dict(r) for r in rows]
