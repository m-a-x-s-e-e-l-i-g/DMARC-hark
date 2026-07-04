import os
import ipaddress
import imaplib
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError

from flask import Blueprint, Response, current_app, jsonify, request, stream_with_context

from app.database import (
    append_alert_delivery_events,
    clear_alert_delivery_events,
    create_ingest_event,
    create_ingest_run,
    delete_alerting_domain_override,
    delete_domain_investigation_checklist,
    delete_queue_workflow_entry,
    delete_source_trust_override,
    get_db,
    get_all_domains,
    get_alert_delivery_events,
    get_alerting_domain_overrides,
    get_alerting_settings,
    get_domain_investigation_checklists,
    upsert_alerting_settings,
    get_queue_workflow,
    get_source_trust_overrides,
    get_domain_daily_metrics,
    get_domain_source_signatures,
    get_database_size_bytes,
    get_overview_rows,
    get_domain_failures,
    get_ip_geo_cache,
    get_ip_geo_cache_bulk,
    get_ingest_events,
    get_ingest_runs,
    get_domain_sources,
    get_domain_summary,
    get_failure_trend,
    get_latest_ingest_run,
    get_latest_report_metadata,
    get_running_ingest_run,
    reset_database,
    upsert_alerting_domain_override,
    upsert_domain_investigation_checklist,
    upsert_ip_geo_cache,
    upsert_queue_workflow_entry,
    upsert_source_trust_override,
    update_ingest_run,
)
from app.ingest import is_ingest_running, request_ingest_stop, start_ingest_job

api = Blueprint("api", __name__)


def _geo_lookup_workers():
    raw = os.environ.get("IP_GEOLOOKUP_WORKERS", "2")
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return 2


def _allow_database_reset():
    return os.environ.get("ALLOW_DB_RESET", "0").strip().lower() in {"1", "true", "yes", "on"}


def _geo_lookup_queue_limit_per_request():
    raw = os.environ.get("IP_GEOLOOKUP_QUEUE_LIMIT_PER_REQUEST", "200")
    try:
        return max(0, min(int(raw), 5000))
    except (TypeError, ValueError):
        return 200


_GEO_LOOKUP_EXECUTOR = ThreadPoolExecutor(max_workers=_geo_lookup_workers())
_GEO_LOOKUP_PENDING = set()
_GEO_LOOKUP_PENDING_LOCK = threading.Lock()
_INGEST_STORAGE_CACHE = {
    "expires_at": 0.0,
    "payload": None,
}
_INGEST_STORAGE_CACHE_LOCK = threading.Lock()
_INGEST_STORAGE_CACHE_TTL_SECONDS = 180
_RFC822_SIZE_PATTERN = re.compile(rb"RFC822\.SIZE\s+(\d+)")


def api_route(path, **options):
    def decorator(func):
        api.route(path, **options)(func)
        api.route(f"/api{path}", **options)(func)
        return func

    return decorator


def _db():
    db_path = current_app.config["DB_PATH"]
    return get_db(db_path, db_backend="clickhouse")


def _classify_domain_health(total_count, fail_rate, fail_count, failing_source_count, protected_rate):
    if total_count <= 0:
        return "no_data"

    if fail_rate >= 30 or fail_count >= 100:
        return "critical"

    if fail_rate >= 10 or fail_count >= 20 or failing_source_count >= 3:
        return "watch"

    if fail_count > 0 and protected_rate < fail_rate:
        return "watch"

    return "healthy"


def _default_alerting_settings():
    return {
        "enabled": False,
        "recipients": [],
        "min_anomaly_score": 60.0,
        "min_incident_probability": 0.65,
        "send_frequency": "daily",
        "send_on_new_risky_source": True,
        "send_on_policy_advice": True,
        "updated_at": None,
    }


def _coerce_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return default


def _coerce_float(value, default):
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _clamp(value, minimum, maximum):
    return max(minimum, min(maximum, value))


def _normalize_recipients(value):
    if isinstance(value, list):
        candidates = value
    elif isinstance(value, str):
        candidates = value.replace("\n", ",").replace(";", ",").split(",")
    else:
        candidates = []

    recipients = []
    for candidate in candidates:
        email = str(candidate).strip()
        if not email or "@" not in email:
            continue
        recipients.append(email)

    return sorted(set(recipients))


def _normalize_alerting_settings_payload(payload):
    payload = payload if isinstance(payload, dict) else {}
    defaults = _default_alerting_settings()
    frequency = str(payload.get("send_frequency", defaults["send_frequency"]))
    frequency = frequency.strip().lower()
    if frequency not in {"realtime", "hourly", "daily"}:
        frequency = defaults["send_frequency"]

    return {
        "enabled": _coerce_bool(payload.get("enabled"), defaults["enabled"]),
        "recipients": _normalize_recipients(payload.get("recipients", defaults["recipients"])),
        "min_anomaly_score": _clamp(_coerce_float(payload.get("min_anomaly_score"), defaults["min_anomaly_score"]), 0.0, 100.0),
        "min_incident_probability": _clamp(_coerce_float(payload.get("min_incident_probability"), defaults["min_incident_probability"]), 0.0, 1.0),
        "send_frequency": frequency,
        "send_on_new_risky_source": _coerce_bool(payload.get("send_on_new_risky_source"), defaults["send_on_new_risky_source"]),
        "send_on_policy_advice": _coerce_bool(payload.get("send_on_policy_advice"), defaults["send_on_policy_advice"]),
    }


def _normalize_operator(value):
    if not isinstance(value, str):
        return None

    normalized = value.strip()
    if not normalized:
        return None

    return normalized[:120]


def _request_operator():
    return _normalize_operator(
        request.headers.get("X-Operator")
        or request.headers.get("X-User")
        or ""
    )


def _normalize_queue_status(value):
    status = str(value or "new").strip().lower()
    return status if status in {"new", "in_progress", "resolved"} else "new"


def _normalize_queue_workflow_payload(payload):
    payload = payload if isinstance(payload, dict) else {}
    snoozed_until = payload.get("snoozed_until")

    if isinstance(snoozed_until, str):
        snoozed_until = snoozed_until.strip() or None
    else:
        snoozed_until = None

    owner = payload.get("owner")
    owner = str(owner).strip()[:160] if owner is not None else ""

    notes = payload.get("notes")
    notes = str(notes).strip()[:4000] if notes is not None else ""

    return {
        "owner": owner,
        "status": _normalize_queue_status(payload.get("status")),
        "notes": notes,
        "snoozed_until": snoozed_until,
    }


def _normalize_checklist_focus(value):
    focus = str(value or "summary").strip().lower()
    allowed = {"summary", "policy", "sources", "failures", "trend", "drilldown"}
    return focus if focus in allowed else "summary"


def _normalize_domain_checklist_payload(payload):
    payload = payload if isinstance(payload, dict) else {}
    raw_state = payload.get("state") if isinstance(payload.get("state"), dict) else {}

    raw_steps = raw_state.get("steps")
    if not isinstance(raw_steps, list):
        raw_steps = payload.get("steps") if isinstance(payload.get("steps"), list) else []

    steps = []
    for index, item in enumerate(raw_steps):
        if not isinstance(item, dict):
            continue

        step_id = str(item.get("id") or f"step_{index + 1}").strip().lower()
        step_id = re.sub(r"[^a-z0-9_-]", "_", step_id)[:80] or f"step_{index + 1}"

        label = str(item.get("label") or item.get("title") or step_id).strip()[:180]
        note = str(item.get("note") or "").strip()[:1200]

        steps.append({
            "id": step_id,
            "label": label,
            "done": _coerce_bool(item.get("done"), False),
            "note": note,
        })

    summary_note_raw = raw_state.get("summary_note")
    if summary_note_raw is None:
        summary_note_raw = payload.get("summary_note")
    summary_note = str(summary_note_raw or "").strip()[:4000]

    focus_raw = raw_state.get("focus")
    if focus_raw is None:
        focus_raw = payload.get("focus")
    focus = _normalize_checklist_focus(focus_raw)

    source_ip_raw = raw_state.get("source_ip")
    if source_ip_raw is None:
        source_ip_raw = payload.get("source_ip")
    source_ip = str(source_ip_raw).strip()[:120] if source_ip_raw is not None else None
    if not source_ip:
        source_ip = None

    cue_raw = raw_state.get("cue")
    if cue_raw is None:
        cue_raw = payload.get("cue")
    cue = str(cue_raw or "").strip()[:500]

    return {
        "steps": steps,
        "summary_note": summary_note,
        "focus": focus,
        "source_ip": source_ip,
        "cue": cue,
    }


def _normalize_source_trust(value):
    trust = str(value or "unknown").strip().lower()
    allowed = {"known", "watchlist", "suppressed", "unknown"}
    return trust if trust in allowed else "unknown"


def _normalize_optional_datetime(value):
    if value is None:
        return None

    text = str(value).strip()
    if not text:
        return None

    normalized = text.replace(" ", "T")
    if normalized.endswith("Z"):
        normalized = f"{normalized[:-1]}+00:00"

    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = parsed.astimezone(timezone.utc)

    return parsed.isoformat()


def _normalize_alerting_override_payload(payload):
    payload = payload if isinstance(payload, dict) else {}

    mode = str(payload.get("mode") or "inherit").strip().lower()
    if mode not in {"inherit", "force_on", "force_off"}:
        mode = "inherit"

    min_anomaly_score = payload.get("min_anomaly_score")
    try:
        min_anomaly_score = float(min_anomaly_score) if min_anomaly_score is not None else None
    except (TypeError, ValueError):
        min_anomaly_score = None

    if min_anomaly_score is not None:
        min_anomaly_score = _clamp(min_anomaly_score, 0.0, 100.0)

    min_incident_probability = payload.get("min_incident_probability")
    try:
        min_incident_probability = float(min_incident_probability) if min_incident_probability is not None else None
    except (TypeError, ValueError):
        min_incident_probability = None

    if min_incident_probability is not None:
        min_incident_probability = _clamp(min_incident_probability, 0.0, 1.0)

    quiet_start_hour = payload.get("quiet_start_hour")
    quiet_end_hour = payload.get("quiet_end_hour")
    try:
        quiet_start_hour = int(quiet_start_hour) if quiet_start_hour is not None else 22
    except (TypeError, ValueError):
        quiet_start_hour = 22
    try:
        quiet_end_hour = int(quiet_end_hour) if quiet_end_hour is not None else 6
    except (TypeError, ValueError):
        quiet_end_hour = 6

    expires_at_raw = payload.get("expires_at")
    if isinstance(expires_at_raw, str):
        expires_at_raw = expires_at_raw.strip()
    expires_at = _normalize_optional_datetime(expires_at_raw)
    if expires_at_raw not in {None, ""} and expires_at is None:
        raise ValueError("expires_at must be an ISO-8601 datetime")

    return {
        "mode": mode,
        "min_anomaly_score": min_anomaly_score,
        "min_incident_probability": min_incident_probability,
        "quiet_hours_enabled": _coerce_bool(payload.get("quiet_hours_enabled"), False),
        "quiet_start_hour": _clamp(quiet_start_hour, 0, 23),
        "quiet_end_hour": _clamp(quiet_end_hour, 0, 23),
        "expires_at": expires_at,
    }


def _normalize_alert_delivery_entries(payload):
    payload = payload if isinstance(payload, dict) else {}
    raw_entries = payload.get("entries")
    if isinstance(raw_entries, dict):
        raw_entries = [raw_entries]
    if not isinstance(raw_entries, list):
        raw_entries = []

    normalized = []
    for item in raw_entries:
        if not isinstance(item, dict):
            continue

        outcome = str(item.get("outcome") or "sent").strip().lower()
        if outcome not in {"sent", "failed", "suppressed"}:
            outcome = "sent"

        metadata = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}

        domain = item.get("domain")
        if domain is not None:
            domain = str(domain).strip()[:255] or None

        trigger_summary = item.get("trigger_summary")
        if trigger_summary is not None:
            trigger_summary = str(trigger_summary).strip()[:500] or None

        reason = item.get("reason")
        if reason is not None:
            reason = str(reason).strip()[:2000] or None

        normalized.append({
            "created_at": item.get("created_at"),
            "domain": domain,
            "outcome": outcome,
            "trigger_summary": trigger_summary,
            "reason": reason,
            "metadata": metadata,
        })

    return normalized


def _parse_day(value):
    if value is None:
        return None

    text = str(value).strip()
    if not text:
        return None

    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _parse_domain_range_args():
    start_ts = request.args.get("start_ts", type=int)
    end_ts = request.args.get("end_ts", type=int)

    if start_ts is not None and start_ts < 0:
        return None, None, "start_ts must be a non-negative unix timestamp"

    if end_ts is not None and end_ts < 0:
        return None, None, "end_ts must be a non-negative unix timestamp"

    if start_ts is not None and end_ts is not None and start_ts > end_ts:
        return None, None, "start_ts cannot be greater than end_ts"

    return start_ts, end_ts, None


def _mean(values):
    return sum(values) / len(values) if values else 0.0


def _safe_round(value, digits=2):
    return round(float(value or 0.0), digits)


def _policy_name(value):
    text = str(value or "none").strip().lower()
    return text if text else "none"


def _build_incident_explainer(domain, anomaly_level, reasons, recent_fail_rate, baseline_fail_rate, risky_sources):
    if anomaly_level == "critical":
        headline = f"{domain} is critical because risk indicators spiked quickly."
    elif anomaly_level == "watch":
        headline = f"{domain} moved to watch due to early warning signals in DMARC behavior."
    else:
        headline = f"{domain} remains healthy with no high-confidence anomaly detected."

    detail = []
    if baseline_fail_rate > 0 or recent_fail_rate > 0:
        detail.append(
            f"Fail rate changed from {_safe_round(baseline_fail_rate)}% baseline to {_safe_round(recent_fail_rate)}% recently."
        )

    if risky_sources > 0:
        detail.append(f"Detected {risky_sources} newly seen risky source signature(s) in the last 14 days.")

    if reasons:
        detail.append(reasons[0])

    return " ".join([headline] + detail)


def _build_alerting_insights_payload(overview_rows, daily_rows, source_rows, domain_filter=None):
    overview_by_domain = {}
    for row in overview_rows:
        domain = row.get("domain")
        if domain:
            overview_by_domain[domain] = row

    metrics_by_domain = {}
    for row in daily_rows:
        domain = row.get("domain")
        day = _parse_day(row.get("date"))
        if not domain or day is None:
            continue

        total_count = float(row.get("total_count") or 0)
        pass_count = float(row.get("pass_count") or 0)
        fail_count = float(row.get("fail_count") or 0)
        fail_rate = (fail_count / total_count * 100.0) if total_count > 0 else 0.0
        pass_rate = (pass_count / total_count * 100.0) if total_count > 0 else 0.0

        metrics_by_domain.setdefault(domain, []).append({
            "date": day,
            "total_count": total_count,
            "pass_count": pass_count,
            "fail_count": fail_count,
            "fail_rate": fail_rate,
            "pass_rate": pass_rate,
            "failing_source_count": float(row.get("failing_source_count") or 0),
            "policy_p": _policy_name(row.get("policy_p")),
        })

    for entries in metrics_by_domain.values():
        entries.sort(key=lambda item: item["date"])

    sources_by_domain = {}
    for row in source_rows:
        domain = row.get("domain")
        if not domain:
            continue

        total_count = float(row.get("total_count") or 0)
        fail_count = float(row.get("fail_count") or 0)
        if total_count <= 0:
            continue

        fail_rate = (fail_count / total_count * 100.0) if total_count > 0 else 0.0
        risk_score = min(
            100.0,
            (fail_rate * 0.7) + min(25.0, fail_count / 3.0) + min(15.0, total_count / 30.0),
        )

        sources_by_domain.setdefault(domain, []).append({
            "source_ip": row.get("source_ip"),
            "header_from": row.get("header_from"),
            "first_seen": row.get("first_seen"),
            "first_seen_date": _parse_day(row.get("first_seen")),
            "last_seen": row.get("last_seen"),
            "fail_count": _safe_round(fail_count, 0),
            "total_count": _safe_round(total_count, 0),
            "fail_rate": _safe_round(fail_rate),
            "risk_score": _safe_round(risk_score),
        })

    for domain, entries in sources_by_domain.items():
        entries.sort(key=lambda item: (-item["risk_score"], -item["fail_count"], -(item["total_count"] or 0)))
        sources_by_domain[domain] = entries

    all_domains = sorted(set(overview_by_domain) | set(metrics_by_domain) | set(sources_by_domain))
    if domain_filter:
        all_domains = [domain for domain in all_domains if domain == domain_filter]

    today = datetime.now(timezone.utc).date()
    recent_cutoff = today - timedelta(days=7)
    baseline_cutoff = today - timedelta(days=35)
    new_source_cutoff = today - timedelta(days=14)

    domains_payload = []
    critical_count = 0
    watch_count = 0
    risky_source_total = 0

    for domain in all_domains:
        history = list(metrics_by_domain.get(domain, []))
        overview_row = overview_by_domain.get(domain, {})

        if not history and overview_row:
            total_count = float(overview_row.get("total_count") or 0)
            fail_count = float(overview_row.get("fail_count") or 0)
            pass_count = float(overview_row.get("pass_count") or max(total_count - fail_count, 0))
            history = [{
                "date": today,
                "total_count": total_count,
                "pass_count": pass_count,
                "fail_count": fail_count,
                "fail_rate": (fail_count / total_count * 100.0) if total_count > 0 else 0.0,
                "pass_rate": (pass_count / total_count * 100.0) if total_count > 0 else 0.0,
                "failing_source_count": float(overview_row.get("failing_source_count") or 0),
                "policy_p": _policy_name((overview_row.get("policy") or {}).get("policy_p")),
            }]

        recent = [item for item in history if item["date"] >= recent_cutoff]
        baseline = [item for item in history if baseline_cutoff <= item["date"] < recent_cutoff]

        if not baseline and len(history) > len(recent):
            baseline = history[: max(1, len(history) - len(recent))]
        if not recent:
            recent = history[-7:] if history else []

        baseline_fail_rate = _mean([item["fail_rate"] for item in baseline])
        recent_fail_rate = _mean([item["fail_rate"] for item in recent])
        baseline_pass_rate = _mean([item["pass_rate"] for item in baseline])
        recent_pass_rate = _mean([item["pass_rate"] for item in recent])
        baseline_volume = _mean([item["total_count"] for item in baseline])
        recent_volume = _mean([item["total_count"] for item in recent])
        baseline_failing_sources = _mean([item["failing_source_count"] for item in baseline])
        recent_failing_sources = _mean([item["failing_source_count"] for item in recent])

        latest_policy = _policy_name(
            history[-1]["policy_p"] if history else (overview_row.get("policy") or {}).get("policy_p")
        )
        baseline_policy = _policy_name(baseline[-1]["policy_p"] if baseline else latest_policy)
        policy_changed = bool(baseline and latest_policy != baseline_policy)

        anomaly_score = 0.0
        anomaly_reasons = []

        fail_delta = recent_fail_rate - baseline_fail_rate
        if fail_delta >= 4.0:
            points = min(34.0, fail_delta * 2.4)
            anomaly_score += points
            anomaly_reasons.append(
                f"Fail rate increased by {_safe_round(fail_delta)} points versus baseline."
            )

        volume_ratio = (recent_volume / baseline_volume) if baseline_volume > 0 else (2.0 if recent_volume > 0 else 1.0)
        if volume_ratio >= 1.8 and (recent_volume - baseline_volume) >= 20:
            points = min(20.0, (volume_ratio - 1.0) * 16.0)
            anomaly_score += points
            anomaly_reasons.append(
                f"Message volume spiked to {_safe_round(volume_ratio, 2)}x baseline."
            )

        if baseline_volume > 0 and volume_ratio <= 0.45 and (baseline_volume - recent_volume) >= 30:
            anomaly_score += 8.0
            anomaly_reasons.append("Message volume dropped sharply versus baseline.")

        failing_source_delta = recent_failing_sources - baseline_failing_sources
        if failing_source_delta >= 1.0:
            points = min(18.0, failing_source_delta * 5.5)
            anomaly_score += points
            anomaly_reasons.append(
                f"Failing source count increased by {_safe_round(failing_source_delta)}."
            )

        pass_drop = baseline_pass_rate - recent_pass_rate
        if pass_drop >= 5.0:
            points = min(16.0, pass_drop * 1.2)
            anomaly_score += points
            anomaly_reasons.append(
                f"Pass rate dropped by {_safe_round(pass_drop)} points from baseline."
            )

        if policy_changed:
            anomaly_score += 12.0
            anomaly_reasons.append(
                f"Policy changed from {baseline_policy} to {latest_policy} recently."
            )

        candidate_sources = sources_by_domain.get(domain, [])
        new_risky_sources = [
            source for source in candidate_sources
            if source["first_seen_date"] is not None
            and source["first_seen_date"] >= new_source_cutoff
            and (source["fail_rate"] >= 35.0 or source["fail_count"] >= 10)
        ]

        if new_risky_sources:
            anomaly_score += min(20.0, 5.0 * len(new_risky_sources))
            anomaly_reasons.append(
                f"{len(new_risky_sources)} new risky source signature(s) detected."
            )

        anomaly_score = _clamp(anomaly_score, 0.0, 100.0)

        if anomaly_score >= 70.0:
            anomaly_level = "critical"
            critical_count += 1
        elif anomaly_score >= 40.0:
            anomaly_level = "watch"
            watch_count += 1
        else:
            anomaly_level = "healthy"

        current_policy = latest_policy
        policy_recommendation = "Keep current DMARC policy."
        policy_reason = "Current health and trend indicators do not justify a policy change yet."
        advisor_confidence = 0.55

        if anomaly_level in {"watch", "critical"}:
            policy_recommendation = "Hold policy changes until anomaly indicators stabilize."
            policy_reason = "Operational volatility is elevated; prioritize investigation before tightening policy."
            advisor_confidence = 0.78 if anomaly_level == "critical" else 0.66
        else:
            if current_policy in {"none", ""} and recent_volume >= 100 and recent_fail_rate <= 2.0 and recent_failing_sources <= 1.0:
                policy_recommendation = "Consider moving to quarantine with a 25-50% rollout."
                policy_reason = "Sustained alignment health suggests the domain is ready for stronger enforcement."
                advisor_confidence = _clamp(0.7 + max(0.0, 2.0 - recent_fail_rate) / 10.0, 0.7, 0.92)
            elif current_policy == "quarantine" and recent_volume >= 100 and recent_fail_rate <= 1.0 and recent_failing_sources <= 0.5:
                policy_recommendation = "Consider moving to reject."
                policy_reason = "Quarantine performance is consistently strong with low residual failure risk."
                advisor_confidence = _clamp(0.72 + max(0.0, 1.0 - recent_fail_rate) / 8.0, 0.72, 0.94)

        slope_window = history[-14:] if len(history) >= 14 else history
        if len(slope_window) >= 2:
            slope_fail = (slope_window[-1]["fail_count"] - slope_window[0]["fail_count"]) / (len(slope_window) - 1)
            slope_total = (slope_window[-1]["total_count"] - slope_window[0]["total_count"]) / (len(slope_window) - 1)
            fail_start = slope_window[-1]["fail_count"]
            total_start = max(1.0, slope_window[-1]["total_count"])
        else:
            fail_start = recent[-1]["fail_count"] if recent else 0.0
            total_start = max(1.0, recent[-1]["total_count"] if recent else 1.0)
            slope_fail = 0.0
            slope_total = 0.0

        predicted_fail_count = 0.0
        predicted_total_count = 0.0
        for day_index in range(1, 8):
            predicted_fail_count += max(0.0, fail_start + slope_fail * day_index)
            predicted_total_count += max(1.0, total_start + slope_total * day_index)

        predicted_fail_rate = (predicted_fail_count / predicted_total_count * 100.0) if predicted_total_count > 0 else 0.0
        incident_probability = _clamp(
            0.08 + (anomaly_score / 125.0) + max(0.0, predicted_fail_rate - 5.0) / 125.0 + (0.12 if new_risky_sources else 0.0),
            0.03,
            0.98,
        )

        new_risky_sources = new_risky_sources[:6]
        for source in new_risky_sources:
            source.pop("first_seen_date", None)

        risky_source_total += len(new_risky_sources)

        domains_payload.append({
            "domain": domain,
            "anomaly": {
                "score": _safe_round(anomaly_score),
                "level": anomaly_level,
                "reasons": anomaly_reasons or ["No significant anomaly signals detected in the selected lookback window."],
                "metrics": {
                    "recent_fail_rate": _safe_round(recent_fail_rate),
                    "baseline_fail_rate": _safe_round(baseline_fail_rate),
                    "recent_pass_rate": _safe_round(recent_pass_rate),
                    "baseline_pass_rate": _safe_round(baseline_pass_rate),
                    "recent_volume": _safe_round(recent_volume, 0),
                    "baseline_volume": _safe_round(baseline_volume, 0),
                    "recent_failing_sources": _safe_round(recent_failing_sources),
                    "baseline_failing_sources": _safe_round(baseline_failing_sources),
                    "policy_changed": policy_changed,
                },
            },
            "new_risky_sources": new_risky_sources,
            "policy_advisor": {
                "current_policy": current_policy,
                "recommendation": policy_recommendation,
                "reason": policy_reason,
                "confidence": _safe_round(advisor_confidence, 3),
            },
            "forecast": {
                "predicted_fail_count_next_week": _safe_round(predicted_fail_count, 0),
                "predicted_fail_rate_next_week": _safe_round(predicted_fail_rate),
                "incident_probability": _safe_round(incident_probability, 3),
            },
            "incident_explainer": _build_incident_explainer(
                domain,
                anomaly_level,
                anomaly_reasons,
                recent_fail_rate,
                baseline_fail_rate,
                len(new_risky_sources),
            ),
        })

    domains_payload.sort(
        key=lambda row: (
            {"critical": 0, "watch": 1, "healthy": 2}.get(row["anomaly"]["level"], 99),
            -(row["anomaly"]["score"] or 0),
            row["domain"],
        )
    )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "summary": {
            "domains_analyzed": len(domains_payload),
            "critical_anomalies": critical_count,
            "watch_anomalies": watch_count,
            "new_risky_sources": risky_source_total,
        },
        "domains": domains_payload,
    }


def _reconcile_stale_running_run(conn, live_worker=None):
    """Cancel a dangling running row when no ingest worker thread is alive."""
    if live_worker is None:
        live_worker = is_ingest_running()

    running_run = get_running_ingest_run(conn)
    if not running_run or live_worker:
        return running_run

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
    return None


def _sse_encode(event_name, payload):
    return f"event: {event_name}\ndata: {json.dumps(payload, separators=(',', ':'))}\n\n"


def _imap_message_count(select_data):
    if not select_data:
        return 0

    raw_value = select_data[0]
    if raw_value in (None, b""):
        return 0

    if isinstance(raw_value, bytes):
        raw_value = raw_value.decode("utf-8", errors="replace")

    for token in str(raw_value).strip().split():
        if token.isdigit():
            return int(token)

    return 0


def _human_readable_bytes(size_bytes):
    size = float(size_bytes or 0)
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    unit_index = 0

    while size >= 1024 and unit_index < len(units) - 1:
        size /= 1024.0
        unit_index += 1

    if unit_index == 0:
        return f"{int(size)} {units[unit_index]}"

    return f"{size:.1f} {units[unit_index]}"


def _imap_inbox_size_snapshot():
    host = os.environ.get("IMAP_HOST")
    user = os.environ.get("IMAP_USER")
    password = os.environ.get("IMAP_PASS")
    folder = os.environ.get("IMAP_FOLDER", "INBOX")

    if not host or not user or not password:
        return {
            "bytes": None,
            "message_count": None,
            "folder": folder,
            "error": "IMAP credentials are not configured",
        }

    try:
        port = int(os.environ.get("IMAP_PORT", "993"))
    except ValueError:
        port = 993

    raw_batch_size = os.environ.get("IMAP_SIZE_FETCH_BATCH_SIZE", "500")
    try:
        batch_size = max(100, min(int(raw_batch_size), 2000))
    except (TypeError, ValueError):
        batch_size = 500

    mail = None
    try:
        mail = imaplib.IMAP4_SSL(host, port, timeout=12)
        mail.login(user, password)
        status, select_data = mail.select(folder, readonly=True)
        if status != "OK":
            raise RuntimeError(f"Unable to select mailbox folder '{folder}'")

        message_count = _imap_message_count(select_data)
        if message_count <= 0:
            return {
                "bytes": 0,
                "message_count": message_count,
                "folder": folder,
                "error": None,
            }

        total_bytes = 0
        for start in range(1, message_count + 1, batch_size):
            end = min(start + batch_size - 1, message_count)
            sequence = f"{start}:{end}"
            fetch_status, fetch_data = mail.fetch(sequence, "(RFC822.SIZE)")
            if fetch_status != "OK":
                raise RuntimeError("Unable to fetch message sizes from mailbox")

            for item in fetch_data or []:
                raw_line = None

                if isinstance(item, tuple):
                    raw_line = item[0]
                elif isinstance(item, bytes):
                    raw_line = item
                elif isinstance(item, str):
                    raw_line = item.encode("utf-8", errors="ignore")

                if not raw_line:
                    continue

                for match in _RFC822_SIZE_PATTERN.finditer(raw_line):
                    total_bytes += int(match.group(1))

        return {
            "bytes": total_bytes,
            "message_count": message_count,
            "folder": folder,
            "error": None,
        }
    except Exception as exc:
        return {
            "bytes": None,
            "message_count": None,
            "folder": folder,
            "error": str(exc),
        }
    finally:
        if mail is not None:
            try:
                mail.close()
            except Exception:
                pass
            try:
                mail.logout()
            except Exception:
                pass


def _build_ingest_storage_payload(conn):
    db_size_bytes = get_database_size_bytes(conn)
    inbox_snapshot = _imap_inbox_size_snapshot()
    inbox_size_bytes = inbox_snapshot.get("bytes")

    return {
        "database_size_bytes": db_size_bytes,
        "database_size_human": _human_readable_bytes(db_size_bytes),
        "inbox_size_bytes": inbox_size_bytes,
        "inbox_size_human": _human_readable_bytes(inbox_size_bytes) if inbox_size_bytes is not None else None,
        "inbox_message_count": inbox_snapshot.get("message_count"),
        "inbox_folder": inbox_snapshot.get("folder"),
        "inbox_error": inbox_snapshot.get("error"),
        "calculated_at": datetime.now(timezone.utc).isoformat(),
    }


def _load_known_source_networks():
    raw = os.environ.get("KNOWN_MAIL_SOURCE_IPS", "")
    if not raw:
        raw = os.environ.get("MAILCAMPAIGNS_SOURCE_IPS", "")

    networks = []
    for token in raw.replace(";", ",").split(","):
        value = token.strip()
        if not value:
            continue
        try:
            networks.append(ipaddress.ip_network(value, strict=False))
        except ValueError:
            continue
    return networks


def _is_known_source_ip(source_ip, known_networks):
    if not source_ip:
        return False

    try:
        candidate = ipaddress.ip_address(source_ip)
    except ValueError:
        return False

    return any(candidate in network for network in known_networks)


def _should_geo_lookup():
    return os.environ.get("ENABLE_IP_GEOLOOKUP", "1").lower() not in {"0", "false", "no"}


def _should_geo_lookup_live():
    return os.environ.get("ENABLE_IP_GEOLOOKUP_LIVE", "0").lower() in {"1", "true", "yes", "on"}


def _get_cached_geo(conn, source_ip):
    return get_ip_geo_cache(conn, source_ip)


def _save_cached_geo(conn, source_ip, geo):
    upsert_ip_geo_cache(conn, source_ip, geo)


def _apply_geo_to_row(row, geo):
    row["country_code"] = geo.get("country_code")
    row["country_name"] = geo.get("country_name") or "Unknown"
    row["latitude"] = geo.get("latitude")
    row["longitude"] = geo.get("longitude")
    row["geo_provider"] = geo.get("provider")


def _set_unknown_geo(row, provider="none"):
    row["country_code"] = None
    row["country_name"] = "Unknown"
    row["latitude"] = None
    row["longitude"] = None
    row["geo_provider"] = provider


def _schedule_geo_lookup(source_ip, db_path, db_backend):
    if not source_ip or not db_path:
        return

    with _GEO_LOOKUP_PENDING_LOCK:
        if source_ip in _GEO_LOOKUP_PENDING:
            return
        _GEO_LOOKUP_PENDING.add(source_ip)

    def run_lookup():
        worker_conn = None
        try:
            worker_conn = get_db(db_path, db_backend=db_backend)
            cached = _get_cached_geo(worker_conn, source_ip)
            if cached:
                return
            geo = _lookup_ip_geolocation(source_ip)
            _save_cached_geo(worker_conn, source_ip, geo)
        except Exception:
            # Geolocation is optional and should not impact request paths.
            pass
        finally:
            if worker_conn is not None:
                worker_conn.close()
            with _GEO_LOOKUP_PENDING_LOCK:
                _GEO_LOOKUP_PENDING.discard(source_ip)

    _GEO_LOOKUP_EXECUTOR.submit(run_lookup)


def _lookup_ip_geolocation(source_ip):
    if not source_ip:
        return {
            "country_code": None,
            "country_name": "Unknown",
            "latitude": None,
            "longitude": None,
            "provider": "none",
        }

    try:
        candidate = ipaddress.ip_address(source_ip)
        if not candidate.is_global:
            return {
                "country_code": "LAN",
                "country_name": "Private or reserved network",
                "latitude": None,
                "longitude": None,
                "provider": "local",
            }
    except ValueError:
        return {
            "country_code": None,
            "country_name": "Unknown",
            "latitude": None,
            "longitude": None,
            "provider": "none",
        }

    url = f"https://ipapi.co/{source_ip}/json/"
    request = Request(url, headers={"User-Agent": "DMARC-hark/1.0"})
    try:
        with urlopen(request, timeout=2.0) as response:
            payload = json.loads(response.read().decode("utf-8", errors="replace"))
            latitude = payload.get("latitude")
            longitude = payload.get("longitude")
            return {
                "country_code": payload.get("country_code") or None,
                "country_name": payload.get("country_name") or "Unknown",
                "latitude": float(latitude) if latitude not in (None, "") else None,
                "longitude": float(longitude) if longitude not in (None, "") else None,
                "provider": "ipapi.co",
            }
    except (URLError, HTTPError, TimeoutError, ValueError, json.JSONDecodeError):
        return {
            "country_code": None,
            "country_name": "Unknown",
            "latitude": None,
            "longitude": None,
            "provider": "none",
        }


def _enrich_source_with_geo(conn, row):
    source_ip = row.get("source_ip")
    cached = _get_cached_geo(conn, source_ip)
    if cached:
        _apply_geo_to_row(row, cached)
        return

    db_path = current_app.config.get("DB_PATH")

    if not _should_geo_lookup_live():
        _set_unknown_geo(row, provider="queued")
        _schedule_geo_lookup(source_ip, db_path, "clickhouse")
        return

    geo = _lookup_ip_geolocation(source_ip)
    _apply_geo_to_row(row, geo)
    _save_cached_geo(conn, source_ip, geo)


@api_route("/domains", methods=["GET"])
def domains():
    conn = _db()
    try:
        return jsonify(get_all_domains(conn))
    finally:
        conn.close()


@api_route("/overview", methods=["GET"])
def overview():
    conn = _db()
    try:
        overview_rows = get_overview_rows(conn)
        domains = []
        totals = {
            "domain_count": 0,
            "report_count": 0,
            "total_count": 0,
            "pass_count": 0,
            "fail_count": 0,
            "protected_count": 0,
            "failing_source_count": 0,
            "healthy_domains": 0,
            "watch_domains": 0,
            "critical_domains": 0,
            "no_data_domains": 0,
        }

        for row in overview_rows:
            domain = row.get("domain")
            if not domain:
                continue

            total_count = row.get("total_count") or 0
            pass_count = row.get("pass_count") or 0
            fail_count = row.get("fail_count") or 0
            reject_count = row.get("reject_count") or 0
            quarantine_count = row.get("quarantine_count") or 0
            protected_count = reject_count + quarantine_count
            failing_source_count = row.get("failing_source_count") or 0
            report_count = row.get("report_count") or 0

            pass_rate = round((pass_count / total_count) * 100, 2) if total_count else 0
            fail_rate = round((fail_count / total_count) * 100, 2) if total_count else 0
            protected_rate = round((protected_count / total_count) * 100, 2) if total_count else 0

            policy = {
                "policy_p": row.get("policy_p"),
                "policy_sp": row.get("policy_sp"),
                "policy_pct": row.get("policy_pct"),
                "policy_adkim": row.get("policy_adkim"),
                "policy_aspf": row.get("policy_aspf"),
            }

            top_failing_source_ip = row.get("top_failing_source_ip")
            if top_failing_source_ip in {None, "", "__unknown__"}:
                top_failing_source_ip = None

            top_failing_sender = row.get("top_failing_sender")
            if top_failing_sender in {None, "", "__unknown__"}:
                top_failing_sender = None

            latest_report = {
                "org_name": row.get("latest_org_name"),
                "email": row.get("latest_email"),
                "report_id": row.get("latest_report_id"),
                "date_begin": row.get("latest_date_begin"),
                "date_end": row.get("latest_date_end"),
            }

            status = _classify_domain_health(
                total_count=total_count,
                fail_rate=fail_rate,
                fail_count=fail_count,
                failing_source_count=failing_source_count,
                protected_rate=protected_rate,
            )

            domain_data = {
                "domain": domain,
                "report_count": report_count,
                "total_count": total_count,
                "pass_count": pass_count,
                "fail_count": fail_count,
                "pass_rate": pass_rate,
                "fail_rate": fail_rate,
                "protected_count": protected_count,
                "protected_rate": protected_rate,
                "failing_source_count": failing_source_count,
                "status": status,
                "policy": policy,
                "top_failing_source": {
                    "source_ip": top_failing_source_ip,
                    "sender": top_failing_sender,
                } if top_failing_source_ip or top_failing_sender else None,
                "latest_report": latest_report,
            }
            domains.append(domain_data)

            totals["report_count"] += report_count
            totals["total_count"] += total_count
            totals["pass_count"] += pass_count
            totals["fail_count"] += fail_count
            totals["protected_count"] += protected_count
            totals["failing_source_count"] += failing_source_count

            if status == "critical":
                totals["critical_domains"] += 1
            elif status == "watch":
                totals["watch_domains"] += 1
            elif status == "healthy":
                totals["healthy_domains"] += 1
            else:
                totals["no_data_domains"] += 1

        totals["domain_count"] = len(domains)
        total_messages = totals["total_count"]
        totals["pass_rate"] = round((totals["pass_count"] / total_messages) * 100, 2) if total_messages else 0
        totals["fail_rate"] = round((totals["fail_count"] / total_messages) * 100, 2) if total_messages else 0
        totals["protected_rate"] = round((totals["protected_count"] / total_messages) * 100, 2) if total_messages else 0

        status_priority = {
            "critical": 0,
            "watch": 1,
            "healthy": 2,
            "no_data": 3,
        }
        domains.sort(
            key=lambda row: (
                status_priority.get(row.get("status"), 99),
                -(row.get("fail_rate") or 0),
                -(row.get("fail_count") or 0),
                -(row.get("total_count") or 0),
                row.get("domain") or "",
            )
        )

        return jsonify({
            "totals": totals,
            "domains": domains,
        })
    finally:
        conn.close()


@api_route("/domain/<domain>/summary", methods=["GET"])
def domain_summary(domain):
    conn = _db()
    try:
        start_ts, end_ts, range_error = _parse_domain_range_args()
        if range_error:
            return jsonify({"error": range_error}), 400

        data = get_domain_summary(conn, domain, start_ts=start_ts, end_ts=end_ts)
        if not data or data.get("total_count") is None:
            return jsonify({"error": "Domain not found"}), 404

        total = data["total_count"] or 0
        pass_count = data["pass_count"] or 0
        fail_count = data["fail_count"] or 0
        spf_aligned = data["spf_aligned_count"] or 0
        dkim_aligned = data["dkim_aligned_count"] or 0
        spf_auth_pass = data["spf_auth_pass_count"] or 0
        dkim_auth_pass = data["dkim_auth_pass_count"] or 0
        reject_count = data["reject_count"] or 0
        quarantine_count = data["quarantine_count"] or 0
        none_count = data["none_count"] or 0
        protected_count = reject_count + quarantine_count

        latest_report = get_latest_report_metadata(conn, domain, start_ts=start_ts, end_ts=end_ts)

        return jsonify({
            "domain": domain,
            "total_count": total,
            "pass_count": pass_count,
            "fail_count": fail_count,
            "pass_rate": round(pass_count / total * 100, 2) if total else 0,
            "fail_rate": round(fail_count / total * 100, 2) if total else 0,
            "spf_aligned_count": spf_aligned,
            "dkim_aligned_count": dkim_aligned,
            "spf_aligned_rate": round(spf_aligned / total * 100, 2) if total else 0,
            "dkim_aligned_rate": round(dkim_aligned / total * 100, 2) if total else 0,
            "spf_auth_pass_count": spf_auth_pass,
            "dkim_auth_pass_count": dkim_auth_pass,
            "spf_auth_pass_rate": round(spf_auth_pass / total * 100, 2) if total else 0,
            "dkim_auth_pass_rate": round(dkim_auth_pass / total * 100, 2) if total else 0,
            "reject_count": reject_count,
            "quarantine_count": quarantine_count,
            "none_count": none_count,
            "protected_count": protected_count,
            "protected_rate": round(protected_count / total * 100, 2) if total else 0,
            "failing_source_count": data.get("failing_source_count") or 0,
            "policy": data.get("policy") or {},
            "report_count": data["report_count"] or 0,
            "latest_report": latest_report,
        })
    finally:
        conn.close()


@api_route("/domain/<domain>/sources", methods=["GET"])
def domain_sources(domain):
    conn = _db()
    try:
        start_ts, end_ts, range_error = _parse_domain_range_args()
        if range_error:
            return jsonify({"error": range_error}), 400

        known_networks = _load_known_source_networks()
        rows = get_domain_sources(conn, domain, start_ts=start_ts, end_ts=end_ts)
        include_geo = _should_geo_lookup()

        cached_geo_by_ip = {}
        live_geo_lookup = False
        queue_lookup_budget = 0
        db_path = current_app.config.get("DB_PATH")

        if include_geo:
            source_ips = [row.get("source_ip") for row in rows if row.get("source_ip")]
            cached_geo_by_ip = get_ip_geo_cache_bulk(conn, source_ips)
            live_geo_lookup = _should_geo_lookup_live()
            queue_lookup_budget = _geo_lookup_queue_limit_per_request()

        for row in rows:
            is_known = _is_known_source_ip(row.get("source_ip"), known_networks)
            row["is_known_source"] = is_known
            row["source_trust"] = "first_party" if is_known else "unknown"

            if not include_geo:
                _set_unknown_geo(row, provider="disabled")
                continue

            source_ip = row.get("source_ip")
            cached_geo = cached_geo_by_ip.get(source_ip)
            if cached_geo:
                _apply_geo_to_row(row, cached_geo)
                continue

            if live_geo_lookup:
                geo = _lookup_ip_geolocation(source_ip)
                _apply_geo_to_row(row, geo)
                if source_ip:
                    _save_cached_geo(conn, source_ip, geo)
                    cached_geo_by_ip[source_ip] = geo
                continue

            _set_unknown_geo(row, provider="queued" if source_ip else "none")
            if source_ip and queue_lookup_budget > 0:
                _schedule_geo_lookup(source_ip, db_path, "clickhouse")
                queue_lookup_budget -= 1

        return jsonify(rows)
    finally:
        conn.close()


@api_route("/domain/<domain>/failures", methods=["GET"])
def domain_failures(domain):
    conn = _db()
    try:
        start_ts, end_ts, range_error = _parse_domain_range_args()
        if range_error:
            return jsonify({"error": range_error}), 400

        return jsonify(get_domain_failures(conn, domain, start_ts=start_ts, end_ts=end_ts))
    finally:
        conn.close()


@api_route("/domain/<domain>/trend", methods=["GET"])
def domain_trend(domain):
    conn = _db()
    try:
        start_ts, end_ts, range_error = _parse_domain_range_args()
        if range_error:
            return jsonify({"error": range_error}), 400

        return jsonify(get_failure_trend(conn, domain, start_ts=start_ts, end_ts=end_ts))
    finally:
        conn.close()


@api_route("/alerting/settings", methods=["GET"])
def alerting_settings_get():
    conn = _db()
    try:
        defaults = _default_alerting_settings()
        stored = get_alerting_settings(conn)
        merged = {
            **defaults,
            **stored,
            "recipients": _normalize_recipients((stored or {}).get("recipients", defaults["recipients"])),
        }
        return jsonify(merged)
    finally:
        conn.close()


@api_route("/alerting/settings", methods=["POST"])
def alerting_settings_save():
    conn = _db()
    try:
        payload = request.get_json(silent=True) or {}
        normalized = _normalize_alerting_settings_payload(payload)
        saved = upsert_alerting_settings(conn, normalized)
        defaults = _default_alerting_settings()

        return jsonify({
            "saved": True,
            "settings": {
                **defaults,
                **saved,
                "recipients": _normalize_recipients((saved or {}).get("recipients", defaults["recipients"])),
            },
        })
    finally:
        conn.close()


@api_route("/queue/workflow", methods=["GET"])
def queue_workflow_get():
    conn = _db()
    try:
        return jsonify({"entries": get_queue_workflow(conn)})
    finally:
        conn.close()


@api_route("/queue/workflow", methods=["POST"])
def queue_workflow_save():
    payload = request.get_json(silent=True) or {}
    domain = str(payload.get("domain") or "").strip()
    if not domain:
        return jsonify({"error": "domain is required"}), 400

    normalized = _normalize_queue_workflow_payload(payload)
    normalized["updated_by"] = _normalize_operator(payload.get("updated_by")) or _request_operator()

    conn = _db()
    try:
        upsert_queue_workflow_entry(conn, domain, normalized)
        entry = get_queue_workflow(conn).get(domain)
        return jsonify({"saved": True, "domain": domain, "entry": entry})
    finally:
        conn.close()


@api_route("/queue/workflow", methods=["DELETE"])
def queue_workflow_delete():
    payload = request.get_json(silent=True) or {}
    domain = str(payload.get("domain") or "").strip()
    if not domain:
        return jsonify({"error": "domain is required"}), 400

    updated_by = _normalize_operator(payload.get("updated_by")) or _request_operator()

    conn = _db()
    try:
        delete_queue_workflow_entry(conn, domain, updated_by=updated_by)
        return jsonify({"deleted": True, "domain": domain})
    finally:
        conn.close()


@api_route("/domain/checklist", methods=["GET"])
def domain_checklist_get():
    domain = str(request.args.get("domain", default="", type=str) or "").strip()

    conn = _db()
    try:
        entries = get_domain_investigation_checklists(conn)
        if domain:
            return jsonify({"domain": domain, "entry": entries.get(domain)})

        return jsonify({"entries": entries})
    finally:
        conn.close()


@api_route("/domain/checklist", methods=["POST"])
def domain_checklist_save():
    payload = request.get_json(silent=True) or {}
    domain = str(payload.get("domain") or "").strip()
    if not domain:
        return jsonify({"error": "domain is required"}), 400

    normalized_state = _normalize_domain_checklist_payload(payload)
    updated_by = _normalize_operator(payload.get("updated_by")) or _request_operator()

    conn = _db()
    try:
        upsert_domain_investigation_checklist(
            conn,
            domain,
            normalized_state,
            updated_by=updated_by,
        )
        entry = get_domain_investigation_checklists(conn).get(domain)
        return jsonify({"saved": True, "domain": domain, "entry": entry})
    finally:
        conn.close()


@api_route("/domain/checklist", methods=["DELETE"])
def domain_checklist_delete():
    payload = request.get_json(silent=True) or {}
    domain = str(payload.get("domain") or "").strip()
    if not domain:
        return jsonify({"error": "domain is required"}), 400

    updated_by = _normalize_operator(payload.get("updated_by")) or _request_operator()

    conn = _db()
    try:
        delete_domain_investigation_checklist(conn, domain, updated_by=updated_by)
        return jsonify({"deleted": True, "domain": domain})
    finally:
        conn.close()


@api_route("/source-trust", methods=["GET"])
def source_trust_get():
    conn = _db()
    try:
        return jsonify({"entries": get_source_trust_overrides(conn)})
    finally:
        conn.close()


@api_route("/source-trust", methods=["POST"])
def source_trust_save():
    payload = request.get_json(silent=True) or {}
    source_ip = str(payload.get("source_ip") or "").strip()
    if not source_ip:
        return jsonify({"error": "source_ip is required"}), 400

    trust = _normalize_source_trust(payload.get("trust"))
    expires_at_raw = payload.get("expires_at")
    if isinstance(expires_at_raw, str):
        expires_at_raw = expires_at_raw.strip()
    expires_at = _normalize_optional_datetime(expires_at_raw)
    if expires_at_raw not in {None, ""} and expires_at is None:
        return jsonify({"error": "expires_at must be an ISO-8601 datetime"}), 400

    updated_by = _normalize_operator(payload.get("updated_by")) or _request_operator()

    conn = _db()
    try:
        if trust == "unknown":
            delete_source_trust_override(conn, source_ip, updated_by=updated_by)
            return jsonify({"saved": True, "source_ip": source_ip, "entry": None})

        upsert_source_trust_override(
            conn,
            source_ip,
            trust,
            updated_by=updated_by,
            expires_at=expires_at,
        )
        entry = get_source_trust_overrides(conn).get(source_ip)
        return jsonify({"saved": True, "source_ip": source_ip, "entry": entry})
    finally:
        conn.close()


@api_route("/source-trust", methods=["DELETE"])
def source_trust_delete():
    payload = request.get_json(silent=True) or {}
    source_ip = str(payload.get("source_ip") or "").strip()
    if not source_ip:
        return jsonify({"error": "source_ip is required"}), 400

    updated_by = _normalize_operator(payload.get("updated_by")) or _request_operator()

    conn = _db()
    try:
        delete_source_trust_override(conn, source_ip, updated_by=updated_by)
        return jsonify({"deleted": True, "source_ip": source_ip})
    finally:
        conn.close()


@api_route("/alerting/overrides", methods=["GET"])
def alerting_overrides_get():
    conn = _db()
    try:
        return jsonify({"entries": get_alerting_domain_overrides(conn)})
    finally:
        conn.close()


@api_route("/alerting/overrides", methods=["POST"])
def alerting_overrides_save():
    payload = request.get_json(silent=True) or {}
    domain = str(payload.get("domain") or "").strip()
    if not domain:
        return jsonify({"error": "domain is required"}), 400

    try:
        normalized = _normalize_alerting_override_payload(payload)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    normalized["updated_by"] = _normalize_operator(payload.get("updated_by")) or _request_operator()

    conn = _db()
    try:
        upsert_alerting_domain_override(conn, domain, normalized)
        entry = get_alerting_domain_overrides(conn).get(domain)
        return jsonify({"saved": True, "domain": domain, "entry": entry})
    finally:
        conn.close()


@api_route("/alerting/overrides", methods=["DELETE"])
def alerting_overrides_delete():
    payload = request.get_json(silent=True) or {}
    domain = str(payload.get("domain") or "").strip()
    if not domain:
        return jsonify({"error": "domain is required"}), 400

    updated_by = _normalize_operator(payload.get("updated_by")) or _request_operator()

    conn = _db()
    try:
        delete_alerting_domain_override(conn, domain, updated_by=updated_by)
        return jsonify({"deleted": True, "domain": domain})
    finally:
        conn.close()


@api_route("/alerting/history", methods=["GET"])
def alerting_history_get():
    outcome = str(request.args.get("outcome", default="") or "").strip().lower()
    if outcome not in {"sent", "failed", "suppressed"}:
        outcome = None

    domain = str(request.args.get("domain", default="") or "").strip()
    if not domain:
        domain = None

    event_type = str(request.args.get("event_type", default="") or "").strip().lower()
    if not event_type:
        event_type = None

    limit = request.args.get("limit", default=250, type=int)
    conn = _db()
    try:
        return jsonify({
            "events": get_alert_delivery_events(
                conn,
                limit=limit,
                outcome=outcome,
                domain=domain,
                event_type=event_type,
            )
        })
    finally:
        conn.close()


@api_route("/alerting/history", methods=["POST"])
def alerting_history_append():
    payload = request.get_json(silent=True) or {}
    entries = _normalize_alert_delivery_entries(payload)
    if len(entries) == 0:
        return jsonify({"error": "entries is required"}), 400

    conn = _db()
    try:
        append_alert_delivery_events(conn, entries)
        return jsonify({
            "saved": len(entries),
            "events": get_alert_delivery_events(conn, limit=250),
        })
    finally:
        conn.close()


@api_route("/alerting/history", methods=["DELETE"])
def alerting_history_clear():
    conn = _db()
    try:
        clear_alert_delivery_events(conn)
        return jsonify({"cleared": True})
    finally:
        conn.close()


@api_route("/alerting/insights", methods=["GET"])
def alerting_insights():
    conn = _db()
    try:
        domain = (request.args.get("domain", default="", type=str) or "").strip()
        lookback_days = request.args.get("lookback_days", default=120, type=int)

        daily_rows = get_domain_daily_metrics(conn, lookback_days=lookback_days)
        source_rows = get_domain_source_signatures(conn, lookback_days=max(lookback_days, 180))
        overview_rows = get_overview_rows(conn)

        payload = _build_alerting_insights_payload(
            overview_rows=overview_rows,
            daily_rows=daily_rows,
            source_rows=source_rows,
            domain_filter=domain or None,
        )

        return jsonify(payload)
    finally:
        conn.close()


@api_route("/ingest", methods=["POST"])
def ingest():
    required = ("IMAP_HOST", "IMAP_USER", "IMAP_PASS")
    missing = [k for k in required if not os.environ.get(k)]
    if missing:
        return jsonify({"error": f"Missing env vars: {', '.join(missing)}"}), 400

    config = {
        "IMAP_HOST": os.environ["IMAP_HOST"],
        "IMAP_PORT": os.environ.get("IMAP_PORT", "993"),
        "IMAP_USER": os.environ["IMAP_USER"],
        "IMAP_PASS": os.environ["IMAP_PASS"],
        "IMAP_FOLDER": os.environ.get("IMAP_FOLDER", "INBOX"),
    }
    db_path = current_app.config["DB_PATH"]
    conn = _db()

    try:
        live_worker = is_ingest_running()
        running_run = _reconcile_stale_running_run(conn, live_worker=live_worker)

        if running_run or live_worker:
            return jsonify({"error": "An ingest run is already in progress"}), 409

        run_id = create_ingest_run(conn, {
            "status": "running",
            "imap_folder": config["IMAP_FOLDER"],
        })

        create_ingest_event(conn, {
            "run_id": run_id,
            "level": "info",
            "stage": "scheduler",
            "message": f"Queued mailbox sync run #{run_id} for folder '{config['IMAP_FOLDER']}'.",
        })

        if not start_ingest_job(config, db_path, run_id, db_backend="clickhouse"):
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
            return jsonify({"error": "Unable to start background mailbox sync"}), 500

        create_ingest_event(conn, {
            "run_id": run_id,
            "level": "info",
            "stage": "scheduler",
            "message": "Background mailbox sync worker launched.",
        })

        latest_run = get_latest_ingest_run(conn)
        return jsonify({
            "run": latest_run,
            "started": True,
            "message": "Mailbox sync started",
        }), 202
    finally:
        conn.close()


@api_route("/ingest/stop", methods=["POST"])
def ingest_stop():
    conn = _db()
    try:
        running_run = get_running_ingest_run(conn)
        live_worker = is_ingest_running()

        if not (running_run or live_worker):
            return jsonify({"error": "No ingest run is currently active"}), 409

        if request_ingest_stop():
            if running_run:
                create_ingest_event(conn, {
                    "run_id": running_run["id"],
                    "level": "warning",
                    "stage": "scheduler",
                    "message": "Stop requested by user. Worker will stop after current step.",
                })
            return jsonify({
                "stopping": True,
                "message": "Mailbox sync stop requested",
            })

        if running_run:
            update_ingest_run(conn, running_run["id"], {
                "status": "cancelled",
                "fetched": running_run.get("fetched", 0),
                "imported": running_run.get("imported", 0),
                "skipped": running_run.get("skipped", 0),
                "errors": running_run.get("errors", 0),
                "error_message": "Mailbox sync stop requested after worker had already finished",
            })
            create_ingest_event(conn, {
                "run_id": running_run["id"],
                "level": "warning",
                "stage": "scheduler",
                "message": "Worker had already stopped; run marked as cancelled.",
            })
            return jsonify({
                "stopping": False,
                "message": "Mailbox sync was already finishing, and has been marked as stopped",
            })

        return jsonify({"error": "Unable to stop ingest right now"}), 409
    finally:
        conn.close()


@api_route("/database/reset", methods=["POST"])
def database_reset():
    if not _allow_database_reset():
        return jsonify({
            "error": "Database reset is disabled in production mode",
        }), 403

    conn = _db()
    try:
        live_worker = is_ingest_running()
        running_run = _reconcile_stale_running_run(conn, live_worker=live_worker)

        if running_run or live_worker:
            return jsonify({"error": "Stop mailbox sync before emptying the database"}), 409

        reset_database(conn)
        return jsonify({
            "reset": True,
            "message": "Database emptied",
        })
    finally:
        conn.close()


@api_route("/ingest/status", methods=["GET"])
def ingest_status():
    conn = _db()
    try:
        live_worker = is_ingest_running()
        _reconcile_stale_running_run(conn, live_worker=live_worker)

        runs = get_ingest_runs(conn)
        last_run = runs[0] if runs else None
        last_completed_run = next(
            (
                run for run in runs
                if run["status"] in {"completed", "completed_with_errors", "failed", "cancelled"}
            ),
            None,
        )

        return jsonify({
            "running": live_worker or any(run["status"] == "running" for run in runs),
            "last_run": last_run,
            "last_completed_run": last_completed_run,
            "runs": runs,
        })
    finally:
        conn.close()


@api_route("/ingest/storage", methods=["GET"])
def ingest_storage():
    refresh_requested = (request.args.get("refresh", default="0", type=str) or "").strip().lower() in {
        "1", "true", "yes", "on"
    }
    now = time.time()

    with _INGEST_STORAGE_CACHE_LOCK:
        cached_payload = _INGEST_STORAGE_CACHE.get("payload")
        expires_at = _INGEST_STORAGE_CACHE.get("expires_at", 0.0)
        if not refresh_requested and cached_payload and now < expires_at:
            return jsonify({
                **cached_payload,
                "cached": True,
            })

    conn = _db()
    try:
        payload = _build_ingest_storage_payload(conn)
    finally:
        conn.close()

    with _INGEST_STORAGE_CACHE_LOCK:
        _INGEST_STORAGE_CACHE["payload"] = payload
        _INGEST_STORAGE_CACHE["expires_at"] = time.time() + _INGEST_STORAGE_CACHE_TTL_SECONDS

    return jsonify({
        **payload,
        "cached": False,
    })


@api_route("/ingest/stream", methods=["GET"])
def ingest_stream():
    requested_run_id = request.args.get("run_id", type=int)
    since_id = request.args.get("since_id", default=0, type=int)

    def stream_events():
        conn = _db()
        active_run_id = requested_run_id
        last_event_id = max(0, int(since_id or 0))

        try:
            while True:
                live_worker = is_ingest_running()
                running_run = _reconcile_stale_running_run(conn, live_worker=live_worker)
                latest_run = get_latest_ingest_run(conn)

                next_run_id = active_run_id
                if next_run_id is None:
                    if running_run:
                        next_run_id = running_run.get("id")
                    elif latest_run:
                        next_run_id = latest_run.get("id")

                if next_run_id != active_run_id:
                    active_run_id = next_run_id
                    last_event_id = 0
                    yield _sse_encode("run", {"run_id": active_run_id})

                if active_run_id is not None:
                    events = get_ingest_events(conn, run_id=active_run_id, since_id=last_event_id, limit=250)
                    for event in events:
                        event_id = event.get("id")
                        if isinstance(event_id, int):
                            last_event_id = max(last_event_id, event_id)
                        yield _sse_encode("ingest_event", event)

                # Keep the connection alive for proxies and browser EventSource clients.
                yield ": ping\n\n"
                time.sleep(0.75)
        except GeneratorExit:
            return
        finally:
            conn.close()

    response = Response(stream_with_context(stream_events()), mimetype="text/event-stream")
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Connection"] = "keep-alive"
    response.headers["X-Accel-Buffering"] = "no"
    return response


@api_route("/ingest/logs", methods=["GET"])
def ingest_logs():
    conn = _db()
    try:
        requested_run_id = request.args.get("run_id", type=int)
        since_id = request.args.get("since_id", type=int)
        limit = request.args.get("limit", default=250, type=int)

        live_worker = is_ingest_running()
        running_run = _reconcile_stale_running_run(conn, live_worker=live_worker)
        latest_run = get_latest_ingest_run(conn)

        target_run_id = requested_run_id
        if target_run_id is None:
            if running_run:
                target_run_id = running_run["id"]
            elif latest_run:
                target_run_id = latest_run["id"]

        events = []
        if target_run_id is not None:
            events = get_ingest_events(conn, run_id=target_run_id, since_id=since_id, limit=limit)

        return jsonify({
            "run_id": target_run_id,
            "last_event_id": events[-1]["id"] if events else since_id,
            "running": live_worker or bool(running_run),
            "events": events,
            "last_run": latest_run,
        })
    finally:
        conn.close()
