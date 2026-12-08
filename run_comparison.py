"""Report-only comparison of consecutive eligible full-roster runs.

The comparison uses the existing last_full_run checkpoint. It does not mutate
bot_meta.json or any claim/retry/queue/scheduler state.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from html import escape
from typing import Any


FULL_ROSTER_RUN_LABELS = frozenset({
    "Primary Run",
    "Manual Run",
    "Afternoon Full Run #1",
    "Evening Full Run #2",
    "Afternoon Full Run #2",
    "Promotional Check #1",
    "Promotional Check #2",
    "Promotional Check #3",
    "Promotional Check #4",
})

_METRICS = (
    ("Confirmed claims", "claims_made", "count"),
    ("Run duration", "duration_seconds", "duration"),
    ("Average per account", "avg_time_per_player", "seconds"),
    ("Full-claim efficiency", "efficiency", "percent"),
    ("Actual failures", "actual_failures", "count"),
    ("Unconfirmed claims", "unconfirmed_claims", "count"),
    ("Retry candidates", "retry_player_count", "count"),
    ("Standard cooldown observations", "standard_rewards_on_cooldown", "count"),
    ("Daily claims", "per_type.daily", "count"),
    ("Standard Store claims", "per_type.store_daily", "count"),
    ("Progression claims", "per_type.progression", "count"),
    ("Loyalty claims", "per_type.loyalty", "count"),
    ("Promotion claims", "per_type.promotions", "count"),
    ("Event reward claims", "per_type.event_rewards", "count"),
)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if parsed >= 0 else None


def _signed_number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _integer(value: Any) -> int | None:
    parsed = _number(value)
    if parsed is None or not parsed.is_integer():
        return None
    return int(parsed)


def _get_value(record: dict[str, Any], path: str) -> Any:
    value: Any = record
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except (TypeError, ValueError, OverflowError):
        return None
    # All historical bot timestamps without an offset are stored in IST.
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone(timedelta(hours=5, minutes=30)))
    return parsed.astimezone(timezone.utc)


def _eligible_full_roster_run(record: Any) -> bool:
    if not isinstance(record, dict):
        return False
    if str(record.get("run_label") or "") not in FULL_ROSTER_RUN_LABELS:
        return False
    if record.get("daily_only_recovery") is True:
        return False
    if record.get("progression_queue_only") is True:
        return False

    configured = _integer(record.get("configured_player_count"))
    processed = _integer(record.get("accounts_processed"))
    full_claim = _integer(record.get("full_claim_accounts"))
    promotional_only = _integer(record.get("promotional_only_accounts"))
    backup_reconciliation = _integer(record.get("backup_reconciliation_accounts"))
    timestamp = _parse_timestamp(record.get("timestamp"))

    return bool(
        configured is not None
        and configured > 0
        and processed == configured
        and full_claim == configured
        and promotional_only == 0
        and backup_reconciliation == 0
        and timestamp is not None
    )


def _format_number(value: float, kind: str) -> str:
    if kind == "duration":
        seconds = int(round(value))
        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours:
            return f"{hours}h {minutes}m"
        if minutes:
            return f"{minutes}m {seconds}s"
        return f"{seconds}s"
    if kind == "seconds":
        return f"{value:,.1f}s"
    if kind == "percent":
        return f"{value:,.1f}%"
    return f"{int(round(value)):,}"


def _format_delta(value: float, kind: str) -> str:
    sign = "-" if value < 0 else "+" if value > 0 else ""
    magnitude = abs(value)
    if kind == "percent":
        return f"{sign}{magnitude:,.1f} pp"
    if kind == "seconds":
        return f"{sign}{magnitude:,.1f}s"
    return sign + _format_number(magnitude, kind)


def build_full_roster_run_comparison(
    current_run: Any,
    previous_full_run: Any,
    *,
    allow_current: bool = True,
) -> dict[str, Any]:
    """Compare this eligible full-roster run with the previous saved checkpoint.

    A same-sized configured roster and full_claim coverage are required on both
    sides. Historical account membership cannot be verified because the existing
    last_full_run record does not persist a roster fingerprint.
    """
    if not allow_current or not _eligible_full_roster_run(current_run):
        return {
            "status": "not_applicable",
            "note": (
                "This run is not an eligible full-roster, full_claim run. "
                "Recovery, subset, Progression-only, promotional-only, and mixed-mode "
                "runs do not participate in this comparison."
            ),
        }

    current_timestamp = _parse_timestamp(current_run.get("timestamp"))
    previous_timestamp = _parse_timestamp(
        previous_full_run.get("timestamp") if isinstance(previous_full_run, dict) else None
    )
    current_configured = _integer(current_run.get("configured_player_count"))

    if not _eligible_full_roster_run(previous_full_run):
        return {
            "status": "baseline_pending",
            "current": {
                "run_label": str(current_run.get("run_label") or ""),
                "timestamp": str(current_run.get("timestamp") or ""),
                "accounts_processed": _integer(current_run.get("accounts_processed")),
                "configured_player_count": current_configured,
            },
            "note": (
                "No eligible previous full-roster checkpoint is available. "
                "This run will establish the reference for the next eligible full-roster run."
            ),
        }

    previous_configured = _integer(previous_full_run.get("configured_player_count"))
    current_fingerprint = str(current_run.get("roster_fingerprint") or "").strip()
    previous_fingerprint = str(previous_full_run.get("roster_fingerprint") or "").strip()
    if bool(current_fingerprint) != bool(previous_fingerprint):
        return {
            "status": "baseline_pending",
            "current": {
                "run_label": str(current_run.get("run_label") or ""),
                "timestamp": str(current_run.get("timestamp") or ""),
                "accounts_processed": _integer(current_run.get("accounts_processed")),
                "configured_player_count": current_configured,
            },
            "baseline": {
                "run_label": str(previous_full_run.get("run_label") or ""),
                "timestamp": str(previous_full_run.get("timestamp") or ""),
                "accounts_processed": _integer(previous_full_run.get("accounts_processed")),
                "configured_player_count": previous_configured,
            },
            "note": (
                "Only one checkpoint contains a historical roster fingerprint. "
                "No aggregate deltas are shown until both runs can verify the same account identities."
            ),
        }
    if current_fingerprint and previous_fingerprint and current_fingerprint != previous_fingerprint:
        return {
            "status": "baseline_pending",
            "current": {
                "run_label": str(current_run.get("run_label") or ""),
                "timestamp": str(current_run.get("timestamp") or ""),
                "accounts_processed": _integer(current_run.get("accounts_processed")),
                "configured_player_count": current_configured,
            },
            "baseline": {
                "run_label": str(previous_full_run.get("run_label") or ""),
                "timestamp": str(previous_full_run.get("timestamp") or ""),
                "accounts_processed": _integer(previous_full_run.get("accounts_processed")),
                "configured_player_count": previous_configured,
            },
            "note": (
                "The full-roster account identities differ. No aggregate deltas are shown; "
                "this run establishes a new comparison baseline."
            ),
        }
    if previous_configured != current_configured:
        return {
            "status": "baseline_pending",
            "current": {
                "run_label": str(current_run.get("run_label") or ""),
                "timestamp": str(current_run.get("timestamp") or ""),
                "accounts_processed": _integer(current_run.get("accounts_processed")),
                "configured_player_count": current_configured,
            },
            "baseline": {
                "run_label": str(previous_full_run.get("run_label") or ""),
                "timestamp": str(previous_full_run.get("timestamp") or ""),
                "accounts_processed": _integer(previous_full_run.get("accounts_processed")),
                "configured_player_count": previous_configured,
            },
            "note": (
                "The saved full-roster checkpoint has a different configured account count. "
                "No deltas are shown; this run will establish a new reference."
            ),
        }

    if current_timestamp is None or previous_timestamp is None or previous_timestamp >= current_timestamp:
        return {
            "status": "baseline_pending",
            "current": {
                "run_label": str(current_run.get("run_label") or ""),
                "timestamp": str(current_run.get("timestamp") or ""),
                "accounts_processed": _integer(current_run.get("accounts_processed")),
                "configured_player_count": current_configured,
            },
            "baseline": {
                "run_label": str(previous_full_run.get("run_label") or ""),
                "timestamp": str(previous_full_run.get("timestamp") or ""),
                "accounts_processed": _integer(previous_full_run.get("accounts_processed")),
                "configured_player_count": previous_configured,
            },
            "note": (
                "The saved checkpoint is not older than this run or its timestamp is invalid. "
                "No deltas are shown; the next eligible run can establish a valid comparison."
            ),
        }

    metrics = []
    for label, path, kind in _METRICS:
        previous_value = _number(_get_value(previous_full_run, path))
        current_value = _number(_get_value(current_run, path))
        if previous_value is None or current_value is None:
            continue
        metrics.append({
            "label": label,
            "previous": previous_value,
            "current": current_value,
            "delta": current_value - previous_value,
            "format": kind,
        })

    if not metrics:
        return {
            "status": "baseline_pending",
            "current": {
                "run_label": str(current_run.get("run_label") or ""),
                "timestamp": str(current_run.get("timestamp") or ""),
                "accounts_processed": _integer(current_run.get("accounts_processed")),
                "configured_player_count": current_configured,
            },
            "baseline": {
                "run_label": str(previous_full_run.get("run_label") or ""),
                "timestamp": str(previous_full_run.get("timestamp") or ""),
                "accounts_processed": _integer(previous_full_run.get("accounts_processed")),
                "configured_player_count": previous_configured,
            },
            "note": "The saved checkpoint does not contain comparable metric values; no deltas are shown.",
        }

    return {
        "status": "available",
        "current": {
            "run_label": str(current_run.get("run_label") or ""),
            "timestamp": str(current_run.get("timestamp") or ""),
            "accounts_processed": _integer(current_run.get("accounts_processed")),
            "configured_player_count": current_configured,
        },
        "baseline": {
            "run_label": str(previous_full_run.get("run_label") or ""),
            "timestamp": str(previous_full_run.get("timestamp") or ""),
            "accounts_processed": _integer(previous_full_run.get("accounts_processed")),
            "configured_player_count": previous_configured,
        },
        "metrics": metrics,
        "roster_fingerprint_verified": bool(current_fingerprint and previous_fingerprint and current_fingerprint == previous_fingerprint),
        "note": (
            "Coverage checks confirm the same configured account count and full_claim processing "
            "on both runs. " +
            ("The same account identities are independently matched using a SHA-256 roster fingerprint. "
             if current_fingerprint and previous_fingerprint else
             "The existing checkpoint does not store a historical roster fingerprint, so identical account membership is not independently verified. ") +
            "Claim-volume deltas are operational observations, not a quality score."
        ),
    }


def render_full_roster_run_comparison(comparison: Any) -> str:
    """Render a compact, escaped HTML section for Email and Copy Report."""
    if not isinstance(comparison, dict):
        return ""
    status = str(comparison.get("status") or "")
    if status == "not_applicable" or status not in {"available", "baseline_pending"}:
        return ""

    if status == "baseline_pending":
        note = escape(str(comparison.get("note") or "No comparable previous run is available."))
        return (
            "<section class='v2-section v2-run-comparison' "
            "style='border:1px solid #dbe4ef;border-radius:12px;padding:13px;margin:12px 0;background:#fff'>"
            "<h2 style='margin:0 0 7px;font-size:14px'>Full-roster run comparison</h2>"
            f"<p class='v2-muted-note' style='margin:0;color:#64748b;font-size:12px;line-height:1.5'>{note}</p>"
            "</section>"
        )

    baseline = comparison.get("baseline") if isinstance(comparison.get("baseline"), dict) else {}
    label = escape(str(baseline.get("run_label") or "Previous full-roster run"))
    timestamp = escape(str(baseline.get("timestamp") or "Time unavailable"))
    processed = _integer(baseline.get("accounts_processed"))
    configured = _integer(baseline.get("configured_player_count"))
    coverage = (
        f"{processed}/{configured} accounts"
        if processed is not None and configured is not None else "Full-roster coverage"
    )
    rows = []
    for item in comparison.get("metrics", []) if isinstance(comparison.get("metrics"), list) else []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("format") or "count")
        previous = _number(item.get("previous"))
        current = _number(item.get("current"))
        raw_delta = _signed_number(item.get("delta"))
        if previous is None or current is None or raw_delta is None:
            continue
        metric_label = escape(str(item.get("label") or "Metric"))
        delta_text = escape(_format_delta(raw_delta, kind))
        rows.append(
            "<tr>"
            f"<td style='padding:6px 8px;border-top:1px solid #e8edf3'>{metric_label}</td>"
            f"<td style='padding:6px 8px;border-top:1px solid #e8edf3;text-align:right;white-space:nowrap'>{escape(_format_number(previous, kind))}</td>"
            f"<td style='padding:6px 8px;border-top:1px solid #e8edf3;text-align:right;white-space:nowrap'>{escape(_format_number(current, kind))}</td>"
            f"<td style='padding:6px 8px;border-top:1px solid #e8edf3;text-align:right;white-space:nowrap;font-weight:700'>{delta_text}</td>"
            "</tr>"
        )
    if not rows:
        return ""

    note = escape(str(comparison.get("note") or ""))
    return (
        "<section class='v2-section v2-run-comparison' "
        "style='border:1px solid #dbe4ef;border-radius:12px;padding:13px;margin:12px 0;background:#fff'>"
        "<h2 style='margin:0 0 5px;font-size:14px'>Full-roster run comparison</h2>"
        f"<p style='margin:0 0 8px;color:#64748b;font-size:11px;line-height:1.4'>Compared with {label} · {timestamp} · {coverage}</p>"
        "<div style='overflow-x:auto'>"
        "<table role='presentation' style='width:100%;border-collapse:collapse;font-size:11px'>"
        "<thead><tr>"
        "<th style='text-align:left;padding:6px 8px;color:#64748b'>Metric</th>"
        "<th style='text-align:right;padding:6px 8px;color:#64748b'>Previous</th>"
        "<th style='text-align:right;padding:6px 8px;color:#64748b'>Current</th>"
        "<th style='text-align:right;padding:6px 8px;color:#64748b'>Δ</th>"
        "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
        + (f"<p style='margin:8px 0 0;color:#64748b;font-size:10px;line-height:1.4'>{note}</p>" if note else "")
        + "</section>"
    )
