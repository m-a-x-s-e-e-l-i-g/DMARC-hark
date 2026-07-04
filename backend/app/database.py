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


def report_ids_exist(conn, report_ids):
    module = _module_for_connection(conn)
    return module.report_ids_exist(conn, report_ids)


def insert_report(conn, data):
    return _module_for_connection(conn).insert_report(conn, data)


def insert_reports_batch(conn, rows_data):
    module = _module_for_connection(conn)
    return module.insert_reports_batch(conn, rows_data)


def insert_record(conn, data):
    return _module_for_connection(conn).insert_record(conn, data)


def insert_records_batch(conn, rows_data):
    module = _module_for_connection(conn)
    return module.insert_records_batch(conn, rows_data)


def get_all_domains(conn):
    return _module_for_connection(conn).get_all_domains(conn)


def get_alerting_settings(conn):
    return _module_for_connection(conn).get_alerting_settings(conn)


def upsert_alerting_settings(conn, data):
    return _module_for_connection(conn).upsert_alerting_settings(conn, data)


def get_queue_workflow(conn):
    return _module_for_connection(conn).get_queue_workflow(conn)


def upsert_queue_workflow_entry(conn, domain, data):
    return _module_for_connection(conn).upsert_queue_workflow_entry(conn, domain, data)


def delete_queue_workflow_entry(conn, domain, updated_by=None):
    return _module_for_connection(conn).delete_queue_workflow_entry(conn, domain, updated_by=updated_by)


def get_domain_investigation_checklists(conn):
    return _module_for_connection(conn).get_domain_investigation_checklists(conn)


def upsert_domain_investigation_checklist(conn, domain, state, updated_by=None):
    return _module_for_connection(conn).upsert_domain_investigation_checklist(
        conn,
        domain,
        state,
        updated_by=updated_by,
    )


def delete_domain_investigation_checklist(conn, domain, updated_by=None):
    return _module_for_connection(conn).delete_domain_investigation_checklist(
        conn,
        domain,
        updated_by=updated_by,
    )


def get_source_trust_overrides(conn):
    return _module_for_connection(conn).get_source_trust_overrides(conn)


def upsert_source_trust_override(conn, source_ip, trust, updated_by=None, expires_at=None):
    return _module_for_connection(conn).upsert_source_trust_override(
        conn,
        source_ip,
        trust,
        updated_by=updated_by,
        expires_at=expires_at,
    )


def delete_source_trust_override(conn, source_ip, updated_by=None):
    return _module_for_connection(conn).delete_source_trust_override(conn, source_ip, updated_by=updated_by)


def get_alerting_domain_overrides(conn):
    return _module_for_connection(conn).get_alerting_domain_overrides(conn)


def upsert_alerting_domain_override(conn, domain, data):
    return _module_for_connection(conn).upsert_alerting_domain_override(conn, domain, data)


def delete_alerting_domain_override(conn, domain, updated_by=None):
    return _module_for_connection(conn).delete_alerting_domain_override(conn, domain, updated_by=updated_by)


def get_alert_delivery_events(conn, limit=250, outcome=None, domain=None, event_type=None):
    return _module_for_connection(conn).get_alert_delivery_events(
        conn,
        limit=limit,
        outcome=outcome,
        domain=domain,
        event_type=event_type,
    )


def append_alert_delivery_events(conn, entries):
    return _module_for_connection(conn).append_alert_delivery_events(conn, entries)


def clear_alert_delivery_events(conn):
    return _module_for_connection(conn).clear_alert_delivery_events(conn)


def get_domain_daily_metrics(conn, lookback_days=120):
    return _module_for_connection(conn).get_domain_daily_metrics(conn, lookback_days=lookback_days)


def get_domain_source_signatures(conn, lookback_days=365):
    return _module_for_connection(conn).get_domain_source_signatures(conn, lookback_days=lookback_days)


def get_database_size_bytes(conn):
    return _module_for_connection(conn).get_database_size_bytes(conn)


def get_overview_rows(conn):
    return _module_for_connection(conn).get_overview_rows(conn)


def get_domain_summary(conn, domain, start_ts=None, end_ts=None):
    return _module_for_connection(conn).get_domain_summary(conn, domain, start_ts=start_ts, end_ts=end_ts)


def get_domain_sources(conn, domain, start_ts=None, end_ts=None):
    return _module_for_connection(conn).get_domain_sources(conn, domain, start_ts=start_ts, end_ts=end_ts)


def get_domain_failures(conn, domain, start_ts=None, end_ts=None):
    return _module_for_connection(conn).get_domain_failures(conn, domain, start_ts=start_ts, end_ts=end_ts)


def get_failure_trend(conn, domain, start_ts=None, end_ts=None):
    return _module_for_connection(conn).get_failure_trend(conn, domain, start_ts=start_ts, end_ts=end_ts)


def get_latest_report_metadata(conn, domain, start_ts=None, end_ts=None):
    return _module_for_connection(conn).get_latest_report_metadata(
        conn,
        domain,
        start_ts=start_ts,
        end_ts=end_ts,
    )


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


def create_ingest_events_batch(conn, entries):
    module = _module_for_connection(conn)
    return module.create_ingest_events_batch(conn, entries)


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
