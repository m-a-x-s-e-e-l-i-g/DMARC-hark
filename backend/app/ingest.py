import email
import gzip
import imaplib
import io
import threading
import zipfile

from app.database import get_db, init_db, insert_record, insert_report, report_exists, update_ingest_run
from app.parser import parse_dmarc_xml


_INGEST_LOCK = threading.Lock()
_INGEST_THREAD = None
_INGEST_CANCEL_EVENT = None


def is_ingest_running():
    with _INGEST_LOCK:
        return _INGEST_THREAD is not None and _INGEST_THREAD.is_alive()


def request_ingest_stop():
    with _INGEST_LOCK:
        if _INGEST_CANCEL_EVENT is None or _INGEST_THREAD is None:
            return False
        _INGEST_CANCEL_EVENT.set()
        return True


def start_ingest_job(config, db_path, run_id):
    with _INGEST_LOCK:
        global _INGEST_THREAD, _INGEST_CANCEL_EVENT

        if _INGEST_THREAD is not None and _INGEST_THREAD.is_alive():
            return False

        _INGEST_CANCEL_EVENT = threading.Event()
        _INGEST_THREAD = threading.Thread(
            target=_run_ingest_job,
            args=(config, db_path, run_id, _INGEST_CANCEL_EVENT),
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


def _run_ingest_job(config, db_path, run_id, cancel_event):
    conn = get_db(db_path)
    try:
        try:
            stats = ingest_emails(config, db_path, cancel_event=cancel_event)
            if stats.get("cancelled"):
                run_status = "cancelled"
                error_message = "Mailbox sync stopped by user"
            else:
                run_status = "completed_with_errors" if stats.get("errors") else "completed"
                error_message = None

            update_ingest_run(conn, run_id, {
                "status": run_status,
                "fetched": stats.get("fetched", 0),
                "imported": stats.get("imported", 0),
                "skipped": stats.get("skipped", 0),
                "errors": stats.get("errors", 0),
                "error_message": error_message,
            })
        except Exception as exc:
            update_ingest_run(conn, run_id, {
                "status": "failed",
                "fetched": 0,
                "imported": 0,
                "skipped": 0,
                "errors": 1,
                "error_message": str(exc),
            })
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


def ingest_emails(config, db_path, cancel_event=None):
    host = config["IMAP_HOST"]
    port = int(config.get("IMAP_PORT", 993))
    user = config["IMAP_USER"]
    password = config["IMAP_PASS"]
    folder = config.get("IMAP_FOLDER", "INBOX")

    stats = {"fetched": 0, "imported": 0, "skipped": 0, "errors": 0, "cancelled": False}

    conn = init_db(db_path)
    mail = None

    try:
        mail = imaplib.IMAP4_SSL(host, port)
        mail.login(user, password)
        mail.select(folder)

        status, data = mail.search(None, "UNSEEN")
        if status != "OK":
            return stats

        message_ids = data[0].split()
        stats["fetched"] = len(message_ids)

        for msg_id in message_ids:
            if cancel_event is not None and cancel_event.is_set():
                stats["cancelled"] = True
                break

            try:
                status, msg_data = mail.fetch(msg_id, "(RFC822)")
                if status != "OK":
                    stats["errors"] += 1
                    continue

                raw_email = msg_data[0][1]
                msg = email.message_from_bytes(raw_email)

                parsed_reports = []
                for part in msg.walk():
                    if cancel_event is not None and cancel_event.is_set():
                        stats["cancelled"] = True
                        break

                    content_disposition = part.get("Content-Disposition", "")
                    filename = part.get_filename()

                    if not filename and "attachment" not in content_disposition:
                        continue

                    payload = part.get_payload(decode=True)
                    if not payload:
                        continue

                    result = _process_attachment(filename, payload)
                    if result is None:
                        continue
                    parsed_reports.extend(result)

                for report_entry in parsed_reports:
                    if cancel_event is not None and cancel_event.is_set():
                        stats["cancelled"] = True
                        break

                    report_data = report_entry["parsed"]
                    meta = report_data["report_metadata"]
                    policy = report_data["policy_published"]

                    if report_exists(conn, meta["report_id"]):
                        stats["skipped"] += 1
                        continue

                    report_row_id = insert_report(conn, {
                        "policy_domain": policy["domain"],
                        "org_name": meta["org_name"],
                        "email": meta["email"],
                        "report_id": meta["report_id"],
                        "date_begin": meta["date_begin"],
                        "date_end": meta["date_end"],
                        "policy_adkim": policy["adkim"],
                        "policy_aspf": policy["aspf"],
                        "policy_p": policy["p"],
                        "policy_sp": policy["sp"],
                        "policy_pct": policy["pct"],
                        "raw_xml": report_entry["raw_xml"],
                    })

                    for record in report_data["records"]:
                        insert_record(conn, {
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

                    stats["imported"] += 1

                if stats["cancelled"]:
                    break

                # Mark email as SEEN
                mail.store(msg_id, "+FLAGS", "\\Seen")

            except Exception:
                stats["errors"] += 1

    except Exception:
        stats["errors"] += 1
    finally:
        if mail is not None:
            try:
                mail.logout()
            except Exception:
                pass
        conn.close()

    return stats
