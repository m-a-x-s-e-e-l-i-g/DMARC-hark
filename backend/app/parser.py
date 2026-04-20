import xml.etree.ElementTree as ET


def _text(element, path, default=""):
    node = element.find(path)
    return node.text.strip() if node is not None and node.text else default


def _int(element, path, default=0):
    value = _text(element, path)
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


def _first(element, path):
    return element.find(path) if element is not None else None


def parse_dmarc_xml(xml_bytes):
    root = ET.fromstring(xml_bytes)

    meta = root.find("report_metadata")
    report_metadata = {
        "org_name": _text(meta, "org_name"),
        "email": _text(meta, "email"),
        "report_id": _text(meta, "report_id"),
        "date_begin": _int(meta, "date_range/begin"),
        "date_end": _int(meta, "date_range/end"),
    }

    pol = root.find("policy_published")
    policy_published = {
        "domain": _text(pol, "domain"),
        "adkim": _text(pol, "adkim", "r"),
        "aspf": _text(pol, "aspf", "r"),
        "p": _text(pol, "p", "none"),
        "sp": _text(pol, "sp", "none"),
        "pct": _int(pol, "pct", 100),
    }

    records = []
    for record in root.findall("record"):
        row = record.find("row")
        evaluated = row.find("policy_evaluated") if row is not None else None
        identifiers = record.find("identifiers")
        auth = record.find("auth_results")
        auth_dkim_node = _first(auth, "dkim")
        auth_spf_node = _first(auth, "spf")
        reason = _first(evaluated, "reason")

        # Evaluated results (DMARC policy outcome)
        eval_dkim = _text(evaluated, "dkim") if evaluated is not None else "fail"
        eval_spf = _text(evaluated, "spf") if evaluated is not None else "fail"

        # Auth results (raw authentication)
        auth_dkim = _text(auth_dkim_node, "result") if auth_dkim_node is not None else "fail"
        auth_spf = _text(auth_spf_node, "result") if auth_spf_node is not None else "fail"

        # policy_evaluated dkim/spf fields ARE the DMARC alignment results per RFC 7489
        dkim_alignment = eval_dkim
        spf_alignment = eval_spf

        records.append({
            "source_ip": _text(row, "source_ip") if row is not None else "",
            "count": _int(row, "count", 1) if row is not None else 1,
            "disposition": _text(evaluated, "disposition") if evaluated is not None else "none",
            "dkim_result": auth_dkim,
            "dkim_alignment": dkim_alignment,
            "spf_result": auth_spf,
            "spf_alignment": spf_alignment,
            "dkim_domain": _text(auth_dkim_node, "domain") if auth_dkim_node is not None else "",
            "dkim_selector": _text(auth_dkim_node, "selector") if auth_dkim_node is not None else "",
            "spf_domain": _text(auth_spf_node, "domain") if auth_spf_node is not None else "",
            "header_from": _text(identifiers, "header_from") if identifiers is not None else "",
            "envelope_from": _text(identifiers, "envelope_from") if identifiers is not None else "",
            "envelope_to": _text(identifiers, "envelope_to") if identifiers is not None else "",
            "override_reason_type": _text(reason, "type") if reason is not None else "",
            "override_reason_comment": _text(reason, "comment") if reason is not None else "",
        })

    return {
        "report_metadata": report_metadata,
        "policy_published": policy_published,
        "records": records,
    }
