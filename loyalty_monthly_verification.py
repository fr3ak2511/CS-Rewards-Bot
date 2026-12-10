"""Fail-closed validation of complete, fresh Loyalty tier inventory evidence.

This pure evaluator consumes a future full-carousel diagnostic artifact. It does
not drive Selenium, click rewards, or mutate claim/runtime state.
"""
from __future__ import annotations

import calendar
import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any

LOYALTY_TIERS = (
    "Iron", "Bronze", "Silver", "Gold", "Platinum",
    "Diamond", "Master", "Challenger", "Grand Master",
)
_ALLOWED_FINAL_STATUSES = {"claimed", "locked"}
_OBSERVED_STATUSES = {
    "delivered", "locked", "cooldown", "claimable", "unknown", "no_visible_action",
}
_ALL_STATUSES = {
    "claimed", "locked", "cooldown", "claimable", "unknown", "no_visible_action",
}
_PLAYER_ID = re.compile(r"^[0-9A-F]{16}$")


def _date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value or "")[:10])
    except (TypeError, ValueError):
        return None


def _timestamp(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        # Portal timestamps without an offset are IST by project convention.
        from datetime import timedelta, timezone
        parsed = parsed.replace(tzinfo=timezone(timedelta(hours=5, minutes=30)))
    return parsed


def _validate_snapshot(snapshot: Any, closeout_date: date) -> tuple[list[str], dict[str, dict[str, Any]]]:
    errors: list[str] = []
    if not isinstance(snapshot, Mapping):
        return ["snapshot_not_an_object"], {}
    if snapshot.get("status") != "observed":
        errors.append("loyalty_snapshot_not_observed")
    observed = _timestamp(snapshot.get("observed_at"))
    if observed is None or observed.date() != closeout_date:
        errors.append("loyalty_snapshot_not_fresh_for_closeout_date")
    if not str(snapshot.get("cycle_key") or "").strip():
        errors.append("loyalty_cycle_identity_missing")
    raw_tiers = snapshot.get("tiers")
    if not isinstance(raw_tiers, list):
        return errors + ["loyalty_tier_list_missing"], {}
    by_name: dict[str, dict[str, Any]] = {}
    seen_keys: set[str] = set()
    seen_thresholds: set[int] = set()
    for raw in raw_tiers:
        if not isinstance(raw, Mapping):
            errors.append("loyalty_tier_record_not_an_object")
            continue
        name = str(raw.get("tier_name") or "").strip()
        key = str(raw.get("tier_key") or "").strip()
        threshold = raw.get("threshold")
        source_status = str(raw.get("status") or "").strip().casefold()
        status = source_status
        lock_reason = None
        lock_evidence_summary = None
        if source_status == "delivered":
            status = "claimed"
        elif source_status == "locked":
            lock_reason = str(raw.get("lock_reason") or "portal_locked").strip()
        elif source_status == "cooldown":
            lock_evidence = raw.get("lock_evidence")
            raw_locked_until = (
                str(lock_evidence.get("locked_until") or "").strip()
                if isinstance(lock_evidence, Mapping) else ""
            )
            locked_until = _timestamp(raw_locked_until) if raw_locked_until else None
            unlock_condition = (
                str(lock_evidence.get("unlock_condition") or "").strip()
                if isinstance(lock_evidence, Mapping) else ""
            )
            timestamp_proves_active_lock = (
                bool(raw_locked_until)
                and locked_until is not None
                and observed is not None
                and locked_until > observed
            )
            condition_proves_lock = not raw_locked_until and bool(unlock_condition)
            evidence_ok = (
                isinstance(lock_evidence, Mapping)
                and lock_evidence.get("verified") is True
                and lock_evidence.get("reason") == "cooldown_active"
                and bool(str(lock_evidence.get("evidence_source") or "").strip())
                and (timestamp_proves_active_lock or condition_proves_lock)
            )
            if evidence_ok:
                status = "locked"
                lock_reason = "cooldown"
                lock_evidence_summary = {
                    "reason": "cooldown_active",
                    "evidence_source": str(lock_evidence.get("evidence_source")).strip(),
                    "locked_until": lock_evidence.get("locked_until"),
                    "unlock_condition": unlock_condition or None,
                }
            else:
                errors.append(f"loyalty_cooldown_lock_evidence_missing:{name}")
        if name not in LOYALTY_TIERS or raw.get("tier_name_known") is not True:
            errors.append("loyalty_tier_identity_unknown")
            continue
        if name in by_name:
            errors.append(f"duplicate_loyalty_tier:{name}")
            continue
        if not key or raw.get("identity_unique") is not True or key in seen_keys:
            errors.append(f"loyalty_tier_key_not_unique:{name}")
        if isinstance(threshold, bool) or not isinstance(threshold, int) or threshold < 0:
            errors.append(f"loyalty_tier_threshold_invalid:{name}")
        elif threshold in seen_thresholds:
            errors.append(f"duplicate_loyalty_tier_threshold:{threshold}")
        if source_status not in _OBSERVED_STATUSES:
            errors.append(f"loyalty_tier_status_invalid:{name}")
        tier = {
            "tier_name": name,
            "tier_key": key,
            "threshold": threshold if isinstance(threshold, int) and not isinstance(threshold, bool) else None,
            "status": status,
            "source_status": source_status,
            "lock_reason": lock_reason,
            "lock_evidence": lock_evidence_summary,
        }
        by_name[name] = tier
        if key:
            seen_keys.add(key)
        if isinstance(threshold, int) and not isinstance(threshold, bool):
            seen_thresholds.add(threshold)
    missing = sorted(set(LOYALTY_TIERS) - set(by_name))
    if missing:
        errors.extend(f"loyalty_tier_missing:{name}" for name in missing)
    if len(raw_tiers) != len(LOYALTY_TIERS):
        errors.append("loyalty_tier_count_not_nine")
    return sorted(set(errors)), by_name


def build_loyalty_monthly_verification_report(
    observations_by_player: Any,
    *,
    roster_player_ids: Sequence[str],
    report_date: Any,
) -> dict[str, Any]:
    """Validate complete nine-tier inventory evidence for the entire roster.

    Each account record must contain:
      scan: status=complete, at_start_observed/at_end_observed/stable_across_passes
            true, traversal_steps >= 1, expected_tier_count=captured_tier_count=9
      snapshots: at least two independent full-inventory snapshots on report_date
      claim_attempts: optional records with same-tier portal Delivered confirmation.
      Raw Delivered is normalized to final status Claimed. Raw Cooldown is
      accepted as final Locked only with explicit verified lock evidence.
    """
    closeout_date = _date(report_date)
    if closeout_date is None:
        return {"status": "ATTENTION_REQUIRED", "global_errors": ["report_date_invalid"], "accounts": []}
    if closeout_date.day != calendar.monthrange(closeout_date.year, closeout_date.month)[1]:
        return {"status": "NOT_MONTH_END", "report_date": closeout_date.isoformat(),
                "global_errors": ["report_date_is_not_last_calendar_day"], "accounts": []}
    global_errors: list[str] = []
    roster: list[str] = []
    if not isinstance(roster_player_ids, (list, tuple)):
        roster_player_ids = ()
        global_errors.append("roster_missing_or_invalid")
    for raw in roster_player_ids:
        pid = str(raw or "").strip().upper()
        if not _PLAYER_ID.fullmatch(pid):
            global_errors.append("roster_contains_invalid_player_id")
        elif pid in roster:
            global_errors.append("roster_contains_duplicate_player_id")
        else:
            roster.append(pid)
    if not roster:
        global_errors.append("roster_empty")
    suffixes = [pid[-4:] for pid in roster]
    if len(suffixes) != len(set(suffixes)):
        global_errors.append("roster_contains_ambiguous_player_id_suffix")
    if not isinstance(observations_by_player, Mapping):
        observations_by_player = {}
        global_errors.append("observations_not_a_mapping")
    if set(observations_by_player) != set(roster):
        global_errors.append("loyalty_observation_roster_mismatch")

    rows: list[dict[str, Any]] = []
    totals = {status: 0 for status in sorted(_ALL_STATUSES)}
    for pid in roster:
        record = observations_by_player.get(pid)
        errors: list[str] = []
        scan = record.get("scan") if isinstance(record, Mapping) else None
        if not isinstance(scan, Mapping):
            errors.append("loyalty_scan_metadata_missing")
            scan = {}
        expected_scan = {
            "status": "complete",
            "at_start_observed": True,
            "at_end_observed": True,
            "stable_across_passes": True,
            "expected_tier_count": len(LOYALTY_TIERS),
            "captured_tier_count": len(LOYALTY_TIERS),
        }
        for field, expected in expected_scan.items():
            if scan.get(field) != expected:
                errors.append(f"loyalty_scan_gate_failed:{field}")
        steps = scan.get("traversal_steps")
        if isinstance(steps, bool) or not isinstance(steps, int) or steps < 1:
            errors.append("loyalty_carousel_traversal_not_proven")

        snapshots = record.get("snapshots") if isinstance(record, Mapping) else None
        if not isinstance(snapshots, list) or len(snapshots) < 2:
            errors.append("loyalty_snapshot_count_insufficient")
            snapshots = snapshots if isinstance(snapshots, list) else []
        normalized: list[dict[str, dict[str, Any]]] = []
        cycle_keys: set[str] = set()
        snapshot_times: set[datetime] = set()
        for snapshot in snapshots:
            snapshot_errors, tiers = _validate_snapshot(snapshot, closeout_date)
            errors.extend(snapshot_errors)
            normalized.append(tiers)
            if isinstance(snapshot, Mapping):
                if snapshot.get("cycle_key"):
                    cycle_keys.add(str(snapshot["cycle_key"]))
                observed_at = _timestamp(snapshot.get("observed_at"))
                if observed_at is not None:
                    snapshot_times.add(observed_at)
        if len(cycle_keys) != 1:
            errors.append("loyalty_cycle_identity_not_stable")
        if len(snapshot_times) < 2:
            errors.append("loyalty_snapshots_not_independent")
        if normalized:
            baseline = normalized[0]
            for index, current in enumerate(normalized[1:], start=1):
                if current != baseline:
                    errors.append(f"loyalty_inventory_changed_between_snapshots:{index}")
        else:
            baseline = {}

        attempts = record.get("claim_attempts", []) if isinstance(record, Mapping) else []
        if not isinstance(attempts, list):
            errors.append("loyalty_claim_attempts_not_a_list")
            attempts = []
        seen_attempt_tier_keys: set[str] = set()
        for attempt in attempts:
            if not isinstance(attempt, Mapping):
                errors.append("loyalty_claim_attempt_record_invalid")
                continue
            tier_name = str(attempt.get("tier_name") or "").strip()
            attempt_tier_key = str(attempt.get("tier_key") or "").strip()
            if not attempt_tier_key or attempt_tier_key in seen_attempt_tier_keys:
                errors.append(f"loyalty_duplicate_or_missing_claim_attempt_tier_key:{tier_name or 'unknown'}")
            if attempt_tier_key:
                seen_attempt_tier_keys.add(attempt_tier_key)
            final_tier = baseline.get(tier_name)
            attempted_at = _timestamp(attempt.get("attempted_at"))
            if (
                attempt.get("pre_claim_status") != "claimable"
                or attempt.get("claim_action_unique") is not True
                or attempt.get("claim_action_enabled") is not True
                or attempted_at is None
                or attempted_at.date() != closeout_date
                or not str(attempt.get("confirmation_source") or "").strip()
                or attempt.get("status") != "portal_confirmed_delivered"
                or attempt.get("same_tier_delivered_verified") is not True
                or final_tier is None
                or final_tier.get("status") != "claimed"
                or attempt.get("tier_key") != final_tier.get("tier_key")
            ):
                errors.append(f"loyalty_claim_not_confirmed_on_same_tier:{tier_name or 'unknown'}")

        for tier in baseline.values():
            status = tier["status"]
            totals[status] += 1
            if status not in _ALLOWED_FINAL_STATUSES:
                errors.append(f"loyalty_tier_not_closed:{tier['tier_name']}:{status}")
        rows.append({
            "player_id_masked": f"…{pid[-4:]}",
            "player_id_last4": pid[-4:],
            "tier_count": len(baseline),
            "tier_status_totals": {
                status: sum(1 for tier in baseline.values() if tier["status"] == status)
                for status in sorted(_ALL_STATUSES)
            },
            "tiers": [baseline[name] for name in LOYALTY_TIERS if name in baseline],
            "claim_attempt_count": len(attempts),
            "account_status": "INSPECTED" if not errors else "ATTENTION_REQUIRED",
            "validation_errors": sorted(set(errors)),
        })

    if any(row["account_status"] != "INSPECTED" for row in rows):
        global_errors.append("one_or_more_accounts_need_attention")
    complete = not global_errors and len(rows) == len(roster)
    return {
        "report_version": 1,
        "status": "COMPLETE" if complete else "ATTENTION_REQUIRED",
        "report_date": closeout_date.isoformat(),
        "configured_account_count": len(roster),
        "accounts_inspected": sum(row["account_status"] == "INSPECTED" for row in rows),
        "totals": totals,
        "global_errors": sorted(set(global_errors)),
        "accounts": rows,
        "claim_actions_dispatched": 0,
        "read_only": True,
    }
