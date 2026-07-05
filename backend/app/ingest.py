import email
import gzip
import imaplib
import io
import os
import threading
import time
import zipfile
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from app.database import (
    create_ingest_run,
    create_ingest_event,
    create_ingest_events_batch,
    get_db,
    get_running_ingest_run,
    init_db,
    insert_records_batch,
    insert_reports_batch,
    report_ids_exist,
    update_ingest_run,
)
from app.parser import parse_dmarc_xml


_INGEST_LOCK = threading.Lock()
_INGEST_THREAD = None
_INGEST_CANCEL_EVENT = None
_INGEST_EVENT_BATCH_SIZE = 50
_INGEST_EVENT_FLUSH_INTERVAL_SECONDS = 0.5


def _ingest_poll_interval_seconds():
    raw = os.environ.get("IMAP_SYNC_POLL_SECONDS", "30")
    try:
        interval = int(raw)
    except (TypeError, ValueError):
        return 30
    return max(5, min(interval, 3600))


def _to_non_negative_int(value):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, parsed)


def _mark_stale_running_run(conn, running_run):
    if not running_run:
        return

    update_ingest_run(conn, running_run["id"], {
        "status": "cancelled",
        "fetched": running_run.get("fetched", 0),
        "imported": running_run.get("imported", 0),
        "skipped": running_run.get("skipped", 0),
        "errors": running_run.get("errors", 0),
        "error_message": "Mailbox sync worker was not running; stale run marked as cancelled",
    })
    create_ingest_event(conn, {
        "run_id": running_run["id"],
        "level": "warning",
        "stage": "scheduler",
        "message": "Detected stale running ingest state with no active worker. Run marked as cancelled.",
    })


def ensure_ingest_worker_running(config, db_path, db_backend="clickhouse"):
    conn = get_db(db_path, db_backend=db_backend)

    try:
        live_worker = is_ingest_running()
        running_run = get_running_ingest_run(conn)

        if running_run and not live_worker:
            _mark_stale_running_run(conn, running_run)
            running_run = None

        if live_worker:
            if running_run:
                return {
                    "started": False,
                    "run": running_run,
                    "message": "Mailbox sync is already running.",
                }

            return {
                "started": False,
                "run": None,
                "message": "Mailbox sync worker is already active.",
            }

        run_id = create_ingest_run(conn, {
            "status": "running",
            "imap_folder": config.get("IMAP_FOLDER", "INBOX"),
        })
        create_ingest_event(conn, {
            "run_id": run_id,
            "level": "info",
            "stage": "scheduler",
            "message": f"Queued mailbox sync run #{run_id} for folder '{config.get('IMAP_FOLDER', 'INBOX')}'.",
        })

        if not start_ingest_job(config, db_path, run_id, db_backend=db_backend):
            create_ingest_event(conn, {
                "run_id": run_id,
                "level": "error",
                "stage": "scheduler",
                "message": "Unable to start background mailbox sync worker.",
            })
            update_ingest_run(conn, run_id, {
                "status": "failed",
                "fetched": 0,
                "imported": 0,
                "skipped": 0,
                "errors": 1,
                "error_message": "Unable to start background mailbox sync",
            })
            return {
                "started": False,
                "run": None,
                "error": "Unable to start background mailbox sync",
            }

        create_ingest_event(conn, {
            "run_id": run_id,
            "level": "info",
            "stage": "scheduler",
            "message": "Background mailbox sync worker launched.",
        })

        return {
            "started": True,
            "run": get_running_ingest_run(conn),
            "message": "Mailbox sync is running.",
        }
    finally:
        conn.close()


def is_ingest_running():
    with _INGEST_LOCK:
        return _INGEST_THREAD is not None and _INGEST_THREAD.is_alive()


def request_ingest_stop():
    with _INGEST_LOCK:
        if _INGEST_CANCEL_EVENT is None or _INGEST_THREAD is None:
            return False
        _INGEST_CANCEL_EVENT.set()
        return True


def start_ingest_job(config, db_path, run_id, db_backend="clickhouse"):
    with _INGEST_LOCK:
        global _INGEST_THREAD, _INGEST_CANCEL_EVENT

        if _INGEST_THREAD is not None and _INGEST_THREAD.is_alive():
            return False

        _INGEST_CANCEL_EVENT = threading.Event()
        _INGEST_THREAD = threading.Thread(
            target=_run_ingest_job,
            args=(config, db_path, run_id, _INGEST_CANCEL_EVENT, db_backend),
            daemon=True,
            name="dmarc-ingest",
        )
        _INGEST_THREAD.start()
        return True


def _finish_ingest_job():
    with _INGEST_LOCK:
        global _INGEST_THREAD, _INGEST_CANCEL_EVENT
        _INGEST_THREAD = None
        _INGEST_CANCEL_EVENT = None


def _safe_message_uid(msg_id):
    if isinstance(msg_id, bytes):
        return msg_id.decode("utf-8", errors="replace")
    return str(msg_id)


def _parse_mailbox_message_count(select_data):
    if not select_data:
        return None

    raw_value = select_data[0]
    if raw_value in (None, b""):
        return 0

    if isinstance(raw_value, bytes):
        raw_value = raw_value.decode("utf-8", errors="replace")

    for token in str(raw_value).strip().split():
        if token.isdigit():
            return int(token)

    return None


def _search_unseen_message_ids(mail, total_messages, log_event, batch_size=None):
    if batch_size is None:
        raw_batch_size = os.environ.get("IMAP_SEARCH_BATCH_SIZE", "5000")
        try:
            batch_size = max(500, int(raw_batch_size))
        except (TypeError, ValueError):
            batch_size = 5000

    def run_search(*criteria):
        status, data = mail.search(None, *criteria)
        if status != "OK":
            raise RuntimeError("Mailbox search for unseen messages failed.")
        if not data or not data[0]:
            return []
        return data[0].split()

    if total_messages is None:
        log_event(
            "Unable to determine mailbox size from IMAP SELECT response. Falling back to single UNSEEN search.",
            level="warning",
            stage="imap",
        )
        return run_search("UNSEEN")

    if total_messages <= 0:
        return []

    if total_messages <= batch_size:
        return run_search("UNSEEN")

    total_batches = (total_messages + batch_size - 1) // batch_size
    log_event(
        (
            f"Mailbox has {total_messages} message(s). "
            f"Searching unseen mail in {total_batches} batch(es) of up to {batch_size}."
        ),
        stage="fetch",
    )

    message_ids = []
    for start in range(1, total_messages + 1, batch_size):
        end = min(start + batch_size - 1, total_messages)
        message_ids.extend(run_search(f"{start}:{end}", "UNSEEN"))

    return message_ids


def _record_ingest_event(conn, run_id, message, level="info", stage="worker"):
    try:
        create_ingest_event(conn, {
            "run_id": run_id,
            "level": level,
            "stage": stage,
            "message": message,
        })
    except Exception:
        # Logging is best-effort and should never block mailbox sync.
        pass


def _run_ingest_job(config, db_path, run_id, cancel_event, db_backend):
    conn = get_db(db_path, db_backend=db_backend)
    poll_interval_seconds = _ingest_poll_interval_seconds()
    totals = {
        "fetched": 0,
        "imported": 0,
        "skipped": 0,
        "errors": 0,
    }
    cycle_count = 0

    try:
        _record_ingest_event(
            conn,
            run_id,
            f"Mailbox sync worker started. Polling mailbox every {poll_interval_seconds} second(s).",
            stage="scheduler",
        )

        while not cancel_event.is_set():
            cycle_count += 1
            _record_ingest_event(conn, run_id, f"Starting mailbox sync pass #{cycle_count}.", stage="scheduler")

            try:
                stats = ingest_emails(
                    config,
                    db_path,
                    run_id=run_id,
                    cancel_event=cancel_event,
                    db_backend=db_backend,
                )
            except Exception as exc:
                stats = {
                    "fetched": 0,
                    "imported": 0,
                    "skipped": 0,
                    "errors": 1,
                    "cancelled": False,
                }
                _record_ingest_event(
                    conn,
                    run_id,
                    f"Mailbox sync pass #{cycle_count} crashed: {exc}",
                    level="error",
                    stage="summary",
                )

            totals["fetched"] += _to_non_negative_int(stats.get("fetched", 0))
            totals["imported"] += _to_non_negative_int(stats.get("imported", 0))
            totals["skipped"] += _to_non_negative_int(stats.get("skipped", 0))
            totals["errors"] += _to_non_negative_int(stats.get("errors", 0))

            if stats.get("cancelled") or cancel_event.is_set():
                break

            update_ingest_run(conn, run_id, {
                "status": "running",
                "fetched": totals["fetched"],
                "imported": totals["imported"],
                "skipped": totals["skipped"],
                "errors": totals["errors"],
                "error_message": None,
            })

            if cancel_event.wait(poll_interval_seconds):
                break

        update_ingest_run(conn, run_id, {
            "status": "cancelled",
            "fetched": totals["fetched"],
            "imported": totals["imported"],
            "skipped": totals["skipped"],
            "errors": totals["errors"],
            "error_message": "Mailbox sync stopped by user",
        })
        _record_ingest_event(
            conn,
            run_id,
            "Mailbox sync status updated to 'cancelled'.",
            level="warning",
            stage="scheduler",
        )
    except Exception as exc:
        totals["errors"] += 1
        update_ingest_run(conn, run_id, {
            "status": "failed",
            "fetched": totals["fetched"],
            "imported": totals["imported"],
            "skipped": totals["skipped"],
            "errors": totals["errors"],
            "error_message": str(exc),
        })
        _record_ingest_event(conn, run_id, f"Mailbox sync crashed: {exc}", level="error", stage="summary")
    finally:
        conn.close()
        _finish_ingest_job()


def _process_attachment(filename, payload):
    """Return a list of parsed DMARC reports plus raw XML for recognised attachments."""
    name_lower = filename.lower() if filename else ""

    if name_lower.endswith(".xml"):
        return [{"parsed": parse_dmarc_xml(payload), "raw_xml": payload.decode("utf-8", errors="replace")}]

    if name_lower.endswith(".xml.gz") or (
        name_lower.endswith(".gz") and not name_lower.endswith(".tar.gz")
    ):
        xml_bytes = gzip.decompress(payload)
        return [{"parsed": parse_dmarc_xml(xml_bytes), "raw_xml": xml_bytes.decode("utf-8", errors="replace")}]

    if name_lower.endswith(".zip"):
        results = []
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            for member in zf.namelist():
                if member.lower().endswith(".xml"):
                    with zf.open(member) as f:
                        xml_bytes = f.read()
                        results.append({
                            "parsed": parse_dmarc_xml(xml_bytes),
                            "raw_xml": xml_bytes.decode("utf-8", errors="replace"),
                        })
        return results if results else None

    return None


def _ingest_parse_worker_count():
    raw = os.environ.get("INGEST_PARSE_WORKERS", "4")
    try:
        workers = int(raw)
    except (TypeError, ValueError):
        return 4
    return max(1, min(workers, 16))


def _should_delete_processed_messages():
    return os.environ.get("IMAP_DELETE_PROCESSED", "1").strip().lower() in {"1", "true", "yes", "on"}


def _extract_reports_from_message(raw_email, message_uid, cancel_event=None):
    parsed_reports = []
    saw_attachment = False
    cancelled = False
    errors = 0
    events = []

    try:
        msg = email.message_from_bytes(raw_email)
    except Exception as exc:
        return {
            "parsed_reports": [],
            "cancelled": False,
            "errors": 1,
            "events": [{
                "message": f"Unable to parse message UID {message_uid}: {exc}",
                "level": "error",
                "stage": "parse",
            }],
        }

    for part in msg.walk():
        if cancel_event is not None and cancel_event.is_set():
            cancelled = True
            events.append({
                "message": "Stop requested while reading attachments.",
                "level": "warning",
                "stage": "worker",
            })
            break

        content_disposition = part.get("Content-Disposition", "")
        filename = part.get_filename()

        if not filename and "attachment" not in content_disposition:
            continue

        saw_attachment = True
        payload = part.get_payload(decode=True)
        if not payload:
            continue

        try:
            result = _process_attachment(filename, payload)
        except Exception as exc:
            errors += 1
            events.append({
                "message": f"Attachment parse failed for '{filename or 'unnamed'}' in UID {message_uid}: {exc}",
                "level": "error",
                "stage": "parse",
            })
            continue

        if result is None:
            continue

        events.append({
            "message": f"Attachment '{filename or 'unnamed'}' produced {len(result)} DMARC report(s).",
            "level": "info",
            "stage": "parse",
        })
        parsed_reports.extend(result)

    if saw_attachment and not parsed_reports and not cancelled:
        events.append({
            "message": f"No DMARC reports found in message UID {message_uid} attachments.",
            "level": "info",
            "stage": "parse",
        })

    return {
        "parsed_reports": parsed_reports,
        "cancelled": cancelled,
        "errors": errors,
        "events": events,
    }


def ingest_emails(config, db_path, run_id=None, cancel_event=None, db_backend="clickhouse"):
    host = config["IMAP_HOST"]
    port = int(config.get("IMAP_PORT", 993))
    user = config["IMAP_USER"]
    password = config["IMAP_PASS"]
    folder = config.get("IMAP_FOLDER", "INBOX")

    stats = {"fetched": 0, "imported": 0, "skipped": 0, "errors": 0, "deleted": 0, "cancelled": False}
    delete_processed_messages = _should_delete_processed_messages()

    conn = init_db(db_path, db_backend=db_backend)
    mail = None
    pending_events = []
    last_event_flush_at = time.monotonic()

    def flush_pending_events(force=False):
        nonlocal pending_events, last_event_flush_at

        if run_id is None or not pending_events:
            return

        now = time.monotonic()
        if not force:
            if len(pending_events) < _INGEST_EVENT_BATCH_SIZE:
                if now - last_event_flush_at < _INGEST_EVENT_FLUSH_INTERVAL_SECONDS:
                    return

        batch = pending_events
        pending_events = []

        try:
            create_ingest_events_batch(conn, batch)
        except Exception:
            for event in batch:
                _record_ingest_event(
                    conn,
                    event.get("run_id"),
                    event.get("message", ""),
                    level=event.get("level", "info"),
                    stage=event.get("stage", "worker"),
                )
        finally:
            last_event_flush_at = now

    def log_event(message, level="info", stage="worker"):
        if run_id is None:
            return
        pending_events.append({
            "run_id": run_id,
            "level": level,
            "stage": stage,
            "message": message,
        })
        flush_pending_events(force=False)

    try:
        log_event(f"Connecting to IMAP server {host}:{port}.", stage="imap")
        mail = imaplib.IMAP4_SSL(host, port)
        mail.login(user, password)
        log_event("Authenticated with mailbox provider.", stage="imap")

        select_status, select_data = mail.select(folder)
        if select_status != "OK":
            stats["errors"] += 1
            log_event(f"Unable to select mailbox folder '{folder}'.", level="error", stage="imap")
            return stats

        log_event(f"Watching folder '{folder}'.", stage="imap")

        total_messages = _parse_mailbox_message_count(select_data)
        message_ids = _search_unseen_message_ids(
            mail,
            total_messages,
            log_event,
        )
        stats["fetched"] = len(message_ids)
        log_event(f"Found {stats['fetched']} unseen message(s).", stage="fetch")

        if not message_ids:
            log_event("No new mailbox messages to process.", stage="summary")

        parse_workers = min(_ingest_parse_worker_count(), max(1, stats["fetched"]))
        log_event(
            f"Processing attachments with {parse_workers} background parser worker(s).",
            stage="scheduler",
        )
        if delete_processed_messages:
            log_event(
                "Processed mailbox messages will be deleted after successful import.",
                stage="scheduler",
            )
        else:
            log_event(
                "Processed mailbox messages will be kept (mark-as-seen only).",
                stage="scheduler",
            )

        completed_messages = 0

        def drain_parse_jobs(parse_jobs, wait_for_all=False):
            nonlocal completed_messages

            if not parse_jobs:
                return

            futures = set(parse_jobs.keys())
            if wait_for_all:
                done, _ = wait(futures)
            else:
                done, _ = wait(futures, return_when=FIRST_COMPLETED)

            for future in done:
                msg_id, message_uid = parse_jobs.pop(future)

                try:
                    parse_result = future.result()
                except Exception as exc:
                    stats["errors"] += 1
                    log_event(
                        f"Unexpected error while parsing message UID {message_uid}: {exc}",
                        level="error",
                        stage="worker",
                    )
                    continue

                stats["errors"] += parse_result.get("errors", 0)
                for event in parse_result.get("events", []):
                    message = event.get("message")
                    if not message:
                        continue
                    log_event(
                        message,
                        level=event.get("level", "info"),
                        stage=event.get("stage", "worker"),
                    )

                if parse_result.get("cancelled"):
                    stats["cancelled"] = True
                    continue

                parsed_reports = parse_result.get("parsed_reports", [])
                incoming_report_ids = []
                for report_entry in parsed_reports:
                    report_data = report_entry.get("parsed") if isinstance(report_entry, dict) else None
                    if not isinstance(report_data, dict):
                        continue
                    metadata = report_data.get("report_metadata") if isinstance(report_data.get("report_metadata"), dict) else {}
                    report_id = str(metadata.get("report_id") or "").strip()
                    if report_id:
                        incoming_report_ids.append(report_id)

                existing_report_ids = report_ids_exist(conn, incoming_report_ids)
                seen_report_ids = set()
                reports_to_insert = []
                records_to_insert = []

                for report_entry in parsed_reports:
                    if cancel_event is not None and cancel_event.is_set():
                        stats["cancelled"] = True
                        log_event(
                            "Stop requested while importing reports.",
                            level="warning",
                            stage="worker",
                        )
                        break

                    report_data = report_entry["parsed"]
                    meta = report_data["report_metadata"]
                    policy = report_data["policy_published"]
                    report_id = str(meta.get("report_id") or "").strip()

                    if not report_id:
                        stats["errors"] += 1
                        log_event(
                            f"Skipped report with missing report_id in message UID {message_uid}.",
                            level="warning",
                            stage="dedupe",
                        )
                        continue

                    if report_id in seen_report_ids:
                        stats["skipped"] += 1
                        log_event(
                            f"Skipped duplicate report '{report_id}' from the same message.",
                            stage="dedupe",
                        )
                        continue

                    seen_report_ids.add(report_id)

                    if report_id in existing_report_ids:
                        stats["skipped"] += 1
                        log_event(
                            f"Skipped duplicate report '{report_id}'.",
                            stage="dedupe",
                        )
                        continue

                    reports_to_insert.append({
                        "report_id": report_id,
                        "policy_domain": policy["domain"],
                        "record_count": len(report_data["records"]),
                        "records": report_data["records"],
                        "insert_data": {
                            "policy_domain": policy["domain"],
                            "org_name": meta["org_name"],
                            "email": meta["email"],
                            "report_id": report_id,
                            "date_begin": meta["date_begin"],
                            "date_end": meta["date_end"],
                            "policy_adkim": policy["adkim"],
                            "policy_aspf": policy["aspf"],
                            "policy_p": policy["p"],
                            "policy_sp": policy["sp"],
                            "policy_pct": policy["pct"],
                            "raw_xml": report_entry["raw_xml"],
                        },
                    })

                if stats["cancelled"]:
                    continue

                if reports_to_insert:
                    report_row_ids = insert_reports_batch(
                        conn,
                        [item["insert_data"] for item in reports_to_insert],
                    )

                    for item, report_row_id in zip(reports_to_insert, report_row_ids):
                        for record in item["records"]:
                            records_to_insert.append({
                                "report_id": report_row_id,
                                "source_ip": record["source_ip"],
                                "count": record["count"],
                                "disposition": record["disposition"],
                                "dkim_result": record["dkim_result"],
                                "dkim_alignment": record["dkim_alignment"],
                                "spf_result": record["spf_result"],
                                "spf_alignment": record["spf_alignment"],
                                "dkim_domain": record["dkim_domain"],
                                "dkim_selector": record["dkim_selector"],
                                "spf_domain": record["spf_domain"],
                                "header_from": record["header_from"],
                                "envelope_from": record["envelope_from"],
                                "envelope_to": record["envelope_to"],
                                "override_reason_type": record["override_reason_type"],
                                "override_reason_comment": record["override_reason_comment"],
                            })

                    if records_to_insert:
                        insert_records_batch(conn, records_to_insert)

                    stats["imported"] += len(reports_to_insert)

                    for item in reports_to_insert:
                        log_event(
                            (
                                f"Imported report '{item['report_id']}' for {item['policy_domain']} "
                                f"({item['record_count']} record(s))."
                            ),
                            stage="import",
                        )

                if stats["cancelled"]:
                    continue

                store_status, _ = mail.store(msg_id, "+FLAGS", "\\Seen")
                if store_status != "OK":
                    stats["errors"] += 1
                    log_event(
                        f"Processed message UID {message_uid}, but failed to mark it as seen.",
                        level="warning",
                        stage="fetch",
                    )
                else:
                    completed_messages += 1
                    log_event(
                        f"Finished message {completed_messages}/{stats['fetched']} (UID {message_uid}).",
                        stage="fetch",
                    )

                    if delete_processed_messages:
                        delete_status, _ = mail.store(msg_id, "+FLAGS", "\\Deleted")
                        if delete_status != "OK":
                            stats["errors"] += 1
                            log_event(
                                f"Processed message UID {message_uid}, but failed to mark it for deletion.",
                                level="warning",
                                stage="fetch",
                            )
                        else:
                            stats["deleted"] += 1
                            log_event(
                                f"Marked processed message UID {message_uid} for deletion.",
                                stage="fetch",
                            )

        max_in_flight = max(2, parse_workers * 2)
        with ThreadPoolExecutor(max_workers=parse_workers, thread_name_prefix="dmarc-parse") as parser_pool:
            parse_jobs = {}

            for index, msg_id in enumerate(message_ids, start=1):
                message_uid = _safe_message_uid(msg_id)

                if cancel_event is not None and cancel_event.is_set():
                    stats["cancelled"] = True
                    log_event("Stop requested. Exiting mailbox loop.", level="warning", stage="worker")
                    break

                try:
                    log_event(
                        f"Fetching message {index}/{stats['fetched']} (UID {message_uid}).",
                        stage="fetch",
                    )
                    status, msg_data = mail.fetch(msg_id, "(RFC822)")
                    if status != "OK":
                        stats["errors"] += 1
                        log_event(
                            f"Unable to fetch message UID {message_uid}.",
                            level="error",
                            stage="fetch",
                        )
                        continue

                    raw_email = msg_data[0][1]
                    future = parser_pool.submit(_extract_reports_from_message, raw_email, message_uid, cancel_event)
                    parse_jobs[future] = (msg_id, message_uid)

                    while len(parse_jobs) >= max_in_flight:
                        drain_parse_jobs(parse_jobs, wait_for_all=False)
                        if stats["cancelled"]:
                            break

                    if stats["cancelled"]:
                        break

                except Exception as exc:
                    stats["errors"] += 1
                    log_event(
                        f"Unexpected error while processing message UID {message_uid}: {exc}",
                        level="error",
                        stage="worker",
                    )

            while parse_jobs:
                drain_parse_jobs(parse_jobs, wait_for_all=True)

    except Exception as exc:
        stats["errors"] += 1
        log_event(f"Unable to complete IMAP sync: {exc}", level="error", stage="imap")
    finally:
        flush_pending_events(force=True)

        if mail is not None:
            if delete_processed_messages and stats["deleted"] > 0:
                try:
                    expunge_status, _ = mail.expunge()
                    if expunge_status == "OK":
                        log_event(
                            f"Mailbox expunge removed {stats['deleted']} processed message(s).",
                            stage="summary",
                        )
                    else:
                        stats["errors"] += 1
                        log_event(
                            "Mailbox expunge failed after marking messages for deletion.",
                            level="warning",
                            stage="summary",
                        )
                except Exception as exc:
                    stats["errors"] += 1
                    log_event(
                        f"Mailbox expunge failed: {exc}",
                        level="warning",
                        stage="summary",
                    )

            try:
                mail.logout()
                log_event("Disconnected from IMAP server.", stage="imap")
            except Exception:
                pass

        if stats["cancelled"]:
            log_event("Mailbox sync stopped before all messages were processed.", level="warning", stage="summary")
        else:
            summary_level = "warning" if stats["errors"] else "info"
            log_event(
                (
                    "Mailbox sync pass finished. "
                    f"fetched={stats['fetched']}, imported={stats['imported']}, "
                    f"skipped={stats['skipped']}, deleted={stats['deleted']}, errors={stats['errors']}"
                ),
                level=summary_level,
                stage="summary",
            )

        flush_pending_events(force=True)

        conn.close()

    return stats
