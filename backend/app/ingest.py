import email
import gzip
import imaplib
import io
import zipfile

from app.database import get_db, init_db, insert_record, insert_report, report_exists
from app.parser import parse_dmarc_xml


def _process_attachment(filename, payload):
    """Return parsed DMARC report dict or None if not a recognised attachment."""
    name_lower = filename.lower() if filename else ""

    if name_lower.endswith(".xml"):
        return parse_dmarc_xml(payload)

    if name_lower.endswith(".xml.gz") or (
        name_lower.endswith(".gz") and not name_lower.endswith(".tar.gz")
    ):
        xml_bytes = gzip.decompress(payload)
        return parse_dmarc_xml(xml_bytes)

    if name_lower.endswith(".zip"):
        results = []
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            for member in zf.namelist():
                if member.lower().endswith(".xml"):
                    with zf.open(member) as f:
                        results.append(parse_dmarc_xml(f.read()))
        return results if results else None

    return None


def ingest_emails(config, db_path):
    host = config["IMAP_HOST"]
    port = int(config.get("IMAP_PORT", 993))
    user = config["IMAP_USER"]
    password = config["IMAP_PASS"]
    folder = config.get("IMAP_FOLDER", "INBOX")

    stats = {"fetched": 0, "imported": 0, "skipped": 0, "errors": 0}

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
            try:
                status, msg_data = mail.fetch(msg_id, "(RFC822)")
                if status != "OK":
                    stats["errors"] += 1
                    continue

                raw_email = msg_data[0][1]
                msg = email.message_from_bytes(raw_email)

                parsed_reports = []
                for part in msg.walk():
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
                    if isinstance(result, list):
                        parsed_reports.extend(result)
                    else:
                        parsed_reports.append(result)

                for report_data in parsed_reports:
                    meta = report_data["report_metadata"]
                    policy = report_data["policy_published"]

                    if report_exists(conn, meta["report_id"]):
                        stats["skipped"] += 1
                        continue

                    raw_xml = None
                    report_row_id = insert_report(conn, {
                        "policy_domain": policy["domain"],
                        "org_name": meta["org_name"],
                        "email": meta["email"],
                        "report_id": meta["report_id"],
                        "date_begin": meta["date_begin"],
                        "date_end": meta["date_end"],
                        "raw_xml": raw_xml,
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
                            "header_from": record["header_from"],
                        })

                    stats["imported"] += 1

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
