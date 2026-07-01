import argparse
import os
import sqlite3
import sys
from datetime import datetime, timezone

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.database import init_db, reset_database


TABLE_ORDER = [
    "reports",
    "records",
    "ingest_runs",
    "ingest_events",
    "ip_geo_cache",
]


def _utc_now():
    return datetime.now(timezone.utc)


def _to_int(value, default=None):
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_float(value, default=None):
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_datetime(value, fallback_now=False):
    if value in (None, ""):
        return _utc_now() if fallback_now else None

    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    text = str(value).strip()
    if not text:
        return _utc_now() if fallback_now else None

    # Normalize common sqlite datetime variants such as ISO8601 with T or trailing Z.
    text = text.replace("T", " ")
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"

    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        if "." in text:
            text = text.split(".", 1)[0]
            parsed = datetime.fromisoformat(text)
        else:
            raise

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _sqlite_count(conn, table_name):
    row = conn.execute(f"SELECT COUNT(*) AS c FROM {table_name}").fetchone()
    return int(row["c"])


def _clickhouse_count(conn, table_name):
    result = conn.client.query(f"SELECT count() FROM {table_name}")
    if not result.result_rows:
        return 0
    return int(result.result_rows[0][0])


def _fetchmany(conn, query, batch_size):
    cursor = conn.execute(query)
    while True:
        rows = cursor.fetchmany(batch_size)
        if not rows:
            break
        yield [dict(row) for row in rows]


def _transform_reports(rows):
    transformed = []
    for row in rows:
        transformed.append([
            _to_int(row.get("id"), default=0),
            row.get("policy_domain") or "",
            row.get("org_name"),
            row.get("email"),
            row.get("report_id") or "",
            _to_int(row.get("date_begin")),
            _to_int(row.get("date_end")),
            row.get("policy_adkim"),
            row.get("policy_aspf"),
            row.get("policy_p"),
            row.get("policy_sp"),
            _to_int(row.get("policy_pct")),
            row.get("raw_xml"),
            _to_datetime(row.get("created_at"), fallback_now=True),
        ])
    return transformed


def _transform_records(rows):
    transformed = []
    for row in rows:
        transformed.append([
            _to_int(row.get("id"), default=0),
            _to_int(row.get("report_id"), default=0),
            row.get("source_ip"),
            _to_int(row.get("count"), default=0),
            row.get("disposition"),
            row.get("dkim_result"),
            row.get("dkim_alignment"),
            row.get("spf_result"),
            row.get("spf_alignment"),
            row.get("dkim_domain"),
            row.get("dkim_selector"),
            row.get("spf_domain"),
            row.get("header_from"),
            row.get("envelope_from"),
            row.get("envelope_to"),
            row.get("override_reason_type"),
            row.get("override_reason_comment"),
        ])
    return transformed


def _transform_ingest_runs(rows):
    transformed = []
    for row in rows:
        transformed.append([
            _to_int(row.get("id"), default=0),
            row.get("status") or "completed",
            row.get("imap_folder"),
            _to_int(row.get("fetched"), default=0),
            _to_int(row.get("imported"), default=0),
            _to_int(row.get("skipped"), default=0),
            _to_int(row.get("errors"), default=0),
            row.get("error_message"),
            _to_datetime(row.get("started_at"), fallback_now=True),
            _to_datetime(row.get("finished_at"), fallback_now=False),
            _utc_now(),
        ])
    return transformed


def _transform_ingest_events(rows):
    transformed = []
    for row in rows:
        transformed.append([
            _to_int(row.get("id"), default=0),
            _to_int(row.get("run_id"), default=0),
            row.get("level") or "info",
            row.get("stage") or "worker",
            row.get("message") or "",
            _to_datetime(row.get("created_at"), fallback_now=True),
        ])
    return transformed


def _transform_ip_geo_cache(rows):
    transformed = []
    for row in rows:
        transformed.append([
            row.get("ip_address") or "",
            row.get("country_code"),
            row.get("country_name"),
            _to_float(row.get("latitude")),
            _to_float(row.get("longitude")),
            row.get("provider"),
            _to_datetime(row.get("updated_at"), fallback_now=True),
        ])
    return transformed


def _migrate_table(sqlite_conn, clickhouse_conn, table_name, query, columns, transform, batch_size):
    inserted = 0

    for chunk in _fetchmany(sqlite_conn, query, batch_size=batch_size):
        payload = transform(chunk)
        if not payload:
            continue

        clickhouse_conn.client.insert(table_name, payload, column_names=columns)
        inserted += len(payload)

    return inserted


def parse_args():
    parser = argparse.ArgumentParser(
        description="One-shot migration from SQLite to ClickHouse for DMARC-hark data.",
    )
    parser.add_argument(
        "--sqlite-path",
        default=os.environ.get("DB_PATH", "dmarc.db"),
        help="Path to source SQLite database file.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=1000,
        help="Rows per batch inserted into ClickHouse.",
    )
    parser.add_argument(
        "--truncate-target",
        action="store_true",
        help="Truncate ClickHouse tables before migration.",
    )
    parser.add_argument(
        "--allow-append",
        action="store_true",
        help="Allow migration into non-empty ClickHouse tables.",
    )
    return parser.parse_args()


def main():
    args = parse_args()

    sqlite_path = os.path.abspath(args.sqlite_path)
    if not os.path.exists(sqlite_path):
        raise SystemExit(f"Source SQLite database not found: {sqlite_path}")

    if args.batch_size < 1:
        raise SystemExit("--batch-size must be >= 1")

    sqlite_conn = sqlite3.connect(sqlite_path)
    sqlite_conn.row_factory = sqlite3.Row

    clickhouse_conn = init_db(db_path=None, db_backend="clickhouse")

    try:
        source_counts = {table_name: _sqlite_count(sqlite_conn, table_name) for table_name in TABLE_ORDER}
        target_counts_before = {table_name: _clickhouse_count(clickhouse_conn, table_name) for table_name in TABLE_ORDER}

        target_total = sum(target_counts_before.values())
        if target_total > 0 and not args.truncate_target and not args.allow_append:
            raise SystemExit(
                "Target ClickHouse database is not empty. Use --truncate-target for one-shot replace, "
                "or --allow-append to append data."
            )

        if args.truncate_target:
            reset_database(clickhouse_conn)
            target_counts_before = {table_name: 0 for table_name in TABLE_ORDER}

        migrations = [
            {
                "table": "reports",
                "query": "SELECT id, policy_domain, org_name, email, report_id, date_begin, date_end, policy_adkim, policy_aspf, policy_p, policy_sp, policy_pct, raw_xml, created_at FROM reports ORDER BY id",
                "columns": [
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
                    "created_at",
                ],
                "transform": _transform_reports,
            },
            {
                "table": "records",
                "query": "SELECT id, report_id, source_ip, count, disposition, dkim_result, dkim_alignment, spf_result, spf_alignment, dkim_domain, dkim_selector, spf_domain, header_from, envelope_from, envelope_to, override_reason_type, override_reason_comment FROM records ORDER BY id",
                "columns": [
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
                "transform": _transform_records,
            },
            {
                "table": "ingest_runs",
                "query": "SELECT id, status, imap_folder, fetched, imported, skipped, errors, error_message, started_at, finished_at FROM ingest_runs ORDER BY id",
                "columns": [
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
                "transform": _transform_ingest_runs,
            },
            {
                "table": "ingest_events",
                "query": "SELECT id, run_id, level, stage, message, created_at FROM ingest_events ORDER BY id",
                "columns": [
                    "id",
                    "run_id",
                    "level",
                    "stage",
                    "message",
                    "created_at",
                ],
                "transform": _transform_ingest_events,
            },
            {
                "table": "ip_geo_cache",
                "query": "SELECT ip_address, country_code, country_name, latitude, longitude, provider, updated_at FROM ip_geo_cache ORDER BY ip_address",
                "columns": [
                    "ip_address",
                    "country_code",
                    "country_name",
                    "latitude",
                    "longitude",
                    "provider",
                    "updated_at",
                ],
                "transform": _transform_ip_geo_cache,
            },
        ]

        print("Starting migration from SQLite to ClickHouse")
        print(f"Source SQLite: {sqlite_path}")
        print(f"Batch size: {args.batch_size}")
        print(f"Truncate target: {args.truncate_target}")
        print(f"Allow append: {args.allow_append}")

        inserted_counts = {}
        for migration in migrations:
            table_name = migration["table"]
            inserted = _migrate_table(
                sqlite_conn,
                clickhouse_conn,
                table_name=table_name,
                query=migration["query"],
                columns=migration["columns"],
                transform=migration["transform"],
                batch_size=args.batch_size,
            )
            inserted_counts[table_name] = inserted
            print(f"Migrated {inserted} row(s) into {table_name}")

        target_counts_after = {table_name: _clickhouse_count(clickhouse_conn, table_name) for table_name in TABLE_ORDER}

        print("Migration finished")
        print("Table counts (source -> target before -> inserted -> target after):")
        for table_name in TABLE_ORDER:
            print(
                f"  {table_name}: "
                f"{source_counts[table_name]} -> {target_counts_before[table_name]} -> "
                f"{inserted_counts.get(table_name, 0)} -> {target_counts_after[table_name]}"
            )
    finally:
        sqlite_conn.close()
        clickhouse_conn.close()


if __name__ == "__main__":
    main()
