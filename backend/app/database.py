import os

from app import database_clickhouse


def _normalize_backend_name(db_backend=None):
    selected = (db_backend or os.environ.get("DB_BACKEND", "clickhouse")).strip().lower()
    if selected and selected != "clickhouse":
        raise ValueError("Only ClickHouse is supported as the runtime database backend.")
    return "clickhouse"


def _module_for_backend(db_backend=None):
    _normalize_backend_name(db_backend)
    return database_clickhouse


def _module_for_connection(conn):
    if database_clickhouse.is_connection(conn):
        return database_clickhouse
    raise TypeError("Unsupported database connection type. Expected ClickHouse connection.")


def init_db(db_path, db_backend=None):
    module = _module_for_backend(db_backend)
    return module.init_db(db_path)


def get_db(db_path, db_backend=None):
    module = _module_for_backend(db_backend)
    return module.get_db(db_path)


def report_exists(conn, report_id):
    return _module_for_connection(conn).report_exists(conn, report_id)


def insert_report(conn, data):
    return _module_for_connection(conn).insert_report(conn, data)


def insert_record(conn, data):
    return _module_for_connection(conn).insert_record(conn, data)


def get_all_domains(conn):
    return _module_for_connection(conn).get_all_domains(conn)


def get_alerting_settings(conn):
    return _module_for_connection(conn).get_alerting_settings(conn)


def upsert_alerting_settings(conn, data):
    return _module_for_connection(conn).upsert_alerting_settings(conn, data)


def get_domain_daily_metrics(conn, lookback_days=120):
    return _module_for_connection(conn).get_domain_daily_metrics(conn, lookback_days=lookback_days)


def get_domain_source_signatures(conn, lookback_days=365):
    return _module_for_connection(conn).get_domain_source_signatures(conn, lookback_days=lookback_days)


def get_database_size_bytes(conn):
    return _module_for_connection(conn).get_database_size_bytes(conn)


def get_overview_rows(conn):
    return _module_for_connection(conn).get_overview_rows(conn)


def get_domain_summary(conn, domain):
    return _module_for_connection(conn).get_domain_summary(conn, domain)


def get_domain_sources(conn, domain):
    return _module_for_connection(conn).get_domain_sources(conn, domain)


def get_domain_failures(conn, domain):
    return _module_for_connection(conn).get_domain_failures(conn, domain)


def get_failure_trend(conn, domain):
    return _module_for_connection(conn).get_failure_trend(conn, domain)


def get_latest_report_metadata(conn, domain):
    return _module_for_connection(conn).get_latest_report_metadata(conn, domain)


def get_ip_geo_cache(conn, source_ip):
    return _module_for_connection(conn).get_ip_geo_cache(conn, source_ip)


def get_ip_geo_cache_bulk(conn, source_ips):
    return _module_for_connection(conn).get_ip_geo_cache_bulk(conn, source_ips)


def upsert_ip_geo_cache(conn, source_ip, geo):
    return _module_for_connection(conn).upsert_ip_geo_cache(conn, source_ip, geo)


def reset_database(conn):
    return _module_for_connection(conn).reset_database(conn)


def create_ingest_run(conn, data):
    return _module_for_connection(conn).create_ingest_run(conn, data)


def update_ingest_run(conn, run_id, data):
    return _module_for_connection(conn).update_ingest_run(conn, run_id, data)


def create_ingest_event(conn, data):
    return _module_for_connection(conn).create_ingest_event(conn, data)


def get_ingest_events(conn, run_id=None, since_id=None, limit=250):
    return _module_for_connection(conn).get_ingest_events(conn, run_id=run_id, since_id=since_id, limit=limit)


def get_latest_ingest_run(conn):
    return _module_for_connection(conn).get_latest_ingest_run(conn)


def get_ingest_runs(conn, limit=10):
    return _module_for_connection(conn).get_ingest_runs(conn, limit=limit)


def has_running_ingest_run(conn):
    return _module_for_connection(conn).has_running_ingest_run(conn)


def get_running_ingest_run(conn):
    return _module_for_connection(conn).get_running_ingest_run(conn)
