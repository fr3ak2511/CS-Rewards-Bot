"""Read-only month-end reconciliation for Progression rail evidence.

This module evaluates an existing diagnostic artifact plus independently captured
closeout-date Grenade balances and display names. It never logs in, clicks, claims,
or reads/writes runtime state. A completed observed rail is not represented as a
complete portal inventory unless the source explicitly establishes that fact.
"""
from __future__ import annotations

import calendar
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any

_PLAYER_ID = re.compile(r"^[0-9A-F]{16}$")
_STATUSES = ("Delivered", "Claimable", "Locked", "Unknown")
_READ_ONLY_FLAGS = {
    "claim_actions_permitted": False,
    "claim_clicks_dispatched": 0,
    "claim_history_modified": False,
    "progression_queue_modified": False,
    "runtime_state_loaded": False,
    "runtime_state_persisted": False,
}


def _parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value or "").strip()[:10])
    except (TypeError, ValueError):
        return None


def _parse_timestamp(value: Any) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        # master_claimer.get_ist_time() stores naive timestamps that are IST by convention.
        from datetime import timezone, timedelta
        parsed = parsed.replace(tzinfo=timezone(timedelta(hours=5, minutes=30)))
    return parsed


def _player_id(value: Any) -> str | None:
    candidate = str(value or "").strip().upper()
    return candidate if _PLAYER_ID.fullmatch(candidate) else None


def _index_by_suffix(items: Any, *, label: str, errors: list[str]) -> dict[str, dict[str, Any]]:
    indexed: dict[str, dict[str, Any]] = {}
    if not isinstance(items, list):
        errors.append(f"{label}_not_a_list")
        return indexed
    for item in items:
        if not isinstance(item, dict):
            errors.append(f"{label}_record_not_an_object")
            continue
        suffix = str(item.get("player_id_last4") or "").strip().upper()
        if not re.fullmatch(r"[0-9A-F]{4}", suffix):
            errors.append(f"{label}_suffix_invalid")
            continue
        if suffix in indexed:
            errors.append(f"{label}_duplicate_suffix:{suffix}")
            continue
        indexed[suffix] = item
    return indexed


def _card_counts(cards: list[dict[str, Any]]) -> dict[str, int]:
    counts = Counter(card.get("status", card.get("classification")) for card in cards)
    return {status: int(counts.get(status, 0)) for status in _STATUSES}


def _validate_account(
    account: Mapping[str, Any],
    account_result: Mapping[str, Any],
    report_date: date,
) -> tuple[list[str], list[dict[str, Any]]]:
    errors: list[str] = []
    snapshots = account.get("snapshots")
    snapshot_count = account.get("snapshot_count")
    if (
        isinstance(snapshot_count, bool)
        or not isinstance(snapshot_count, int)
        or snapshot_count < 2
        or not isinstance(snapshots, list)
        or len(snapshots) != snapshot_count
    ):
        errors.append("snapshot_count_mismatch_or_insufficient")

    if account_result.get("login_status") != "authenticated":
        errors.append("account_login_not_authenticated")
    if account_result.get("page_status") != "authenticated_progression_page_observed":
        errors.append("account_progression_page_not_verified")
    if account_result.get("scroll_stop_reason") != "no_further_horizontal_movement_observed":
        errors.append("diagnostic_did_not_observe_horizontal_scroll_end")
    if account_result.get("snapshot_count") != snapshot_count:
        errors.append("account_result_snapshot_count_mismatch")
    if account_result.get("scroll_steps") != snapshot_count - 1:
        errors.append("diagnostic_scroll_step_count_mismatch")
    if isinstance(snapshots, list):
        for index, snapshot in enumerate(snapshots):
            observed = _parse_timestamp(snapshot.get("observed_at_ist")) if isinstance(snapshot, dict) else None
            if observed is None or observed.date() != report_date:
                errors.append(f"snapshot_not_observed_on_closeout_date:{index}")

    rail = account.get("normalized_progression_rail")
    if not isinstance(rail, dict):
        return errors + ["normalized_progression_rail_missing"], []

    if rail.get("captured_rail_scan_completed") is not True:
        errors.append("captured_rail_scan_not_completed")
    for field in (
        "inventory_stable_across_snapshots",
        "milestone_identity_valid_across_snapshots",
        "card_signatures_stable_across_snapshots",
    ):
        if rail.get(field) is not True:
            errors.append(f"rail_validation_failed:{field}")

    normalized = rail.get("rail_snapshots_normalized")
    expected = rail.get("rail_snapshots_expected")
    if (
        not isinstance(normalized, int) or isinstance(normalized, bool)
        or not isinstance(expected, int) or isinstance(expected, bool)
        or normalized < 2 or normalized != expected or normalized != snapshot_count
    ):
        errors.append("rail_snapshot_coverage_mismatch")

    selected = rail.get("selected_rail")
    if not isinstance(selected, dict) or selected.get("at_end_observed") is not True:
        errors.append("authoritative_rail_end_not_observed")

    raw_thresholds = rail.get("observed_milestone_thresholds")
    if not isinstance(raw_thresholds, list) or not raw_thresholds:
        errors.append("observed_milestone_thresholds_missing")
        thresholds: list[int] = []
    else:
        thresholds = raw_thresholds
        if any(isinstance(value, bool) or not isinstance(value, int) or value < 1 for value in thresholds):
            errors.append("observed_milestone_threshold_invalid")
        if len(thresholds) != len(set(thresholds)):
            errors.append("duplicate_observed_milestone_threshold")
        if thresholds != sorted(thresholds):
            errors.append("observed_milestone_thresholds_not_sorted")

    raw_cards = rail.get("milestone_cards")
    if not isinstance(raw_cards, list):
        errors.append("milestone_card_ledger_missing")
        raw_cards = []
    if len(raw_cards) != len(thresholds):
        errors.append("milestone_card_count_does_not_match_threshold_count")

    cards: list[dict[str, Any]] = []
    seen: set[int] = set()
    for raw in raw_cards:
        if not isinstance(raw, dict):
            errors.append("milestone_card_record_not_an_object")
            continue
        threshold = raw.get("threshold")
        if isinstance(threshold, bool) or not isinstance(threshold, int) or threshold < 1:
            errors.append("milestone_card_threshold_invalid")
            continue
        if threshold in seen:
            errors.append(f"duplicate_milestone_card_threshold:{threshold}")
            continue
        seen.add(threshold)
        status = raw.get("classification")
        if status not in _STATUSES:
            errors.append(f"milestone_card_status_invalid:{threshold}")
            continue
        signature = str(raw.get("card_signature") or "").strip()
        observations = raw.get("observations")
        sources = raw.get("evidence_sources")
        if not signature:
            errors.append(f"milestone_card_signature_missing:{threshold}")
        if isinstance(observations, bool) or not isinstance(observations, int) or observations < 1:
            errors.append(f"milestone_card_observation_count_invalid:{threshold}")
        if not isinstance(sources, list) or not sources or any(not isinstance(x, str) or not x.strip() for x in sources):
            errors.append(f"milestone_card_evidence_sources_missing:{threshold}")
            sources = []
        final_status = {
            "Delivered": "Claimed",
            "Locked": "Locked",
        }.get(status, status)
        cards.append({
            "threshold": threshold,
            "status": status,
            "source_status": status,
            "final_status": final_status,
            "card_signature": signature or None,
            "observations": observations if isinstance(observations, int) and not isinstance(observations, bool) else 0,
            "evidence_sources": sorted(set(sources)),
            "actionable": status == "Claimable",
        })

    if seen != set(thresholds):
        errors.append("milestone_card_threshold_set_mismatch")
    counts = _card_counts(cards)
    stated = rail.get("card_status_totals")
    if not isinstance(stated, dict) or any(stated.get(key) != counts[key] for key in _STATUSES):
        errors.append("account_card_status_totals_mismatch")
    signatures = [card["card_signature"] for card in cards if card["card_signature"]]
    if len(signatures) != len(set(signatures)):
        errors.append("duplicate_milestone_card_signature")

    cards.sort(key=lambda item: item["threshold"])
    return sorted(set(errors)), cards


def _validate_balance(record: Any, report_date: date) -> tuple[bool, int | None, str | None]:
    if not isinstance(record, Mapping):
        return False, None, "balance_observation_missing"
    observed = _parse_timestamp(record.get("observed_at_ist"))
    count = record.get("current_count")
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        return False, None, "balance_count_invalid"
    expected_cycle = report_date.strftime("%Y-%m")
    if record.get("valid_page") is not True:
        return False, count, "balance_page_not_validated"
    if record.get("cycle_id") != expected_cycle:
        return False, count, "balance_cycle_mismatch"
    if observed is None or observed.date() != report_date:
        return False, count, "balance_not_observed_on_closeout_date"
    return True, count, None


def build_progression_monthly_verification_report(
    diagnostic_summary: Any,
    *,
    roster_player_ids: Sequence[str],
    report_date: Any,
    balance_records: Mapping[str, Any] | None = None,
    display_names: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Reconcile a full-roster PP diagnostic without implying claim authority."""
    parsed_date = _parse_date(report_date)
    if parsed_date is None:
        return {"status": "ATTENTION_REQUIRED", "global_errors": ["report_date_invalid"], "accounts": []}
    if parsed_date.day != calendar.monthrange(parsed_date.year, parsed_date.month)[1]:
        return {
            "status": "NOT_MONTH_END",
            "report_date": parsed_date.isoformat(),
            "global_errors": ["report_date_is_not_last_calendar_day"],
            "accounts": [],
        }

    errors: list[str] = []
    roster: list[str] = []
    for raw in roster_player_ids if isinstance(roster_player_ids, (list, tuple)) else []:
        player_id = _player_id(raw)
        if player_id is None:
            errors.append("roster_contains_invalid_player_id")
        elif player_id in roster:
            errors.append("roster_contains_duplicate_player_id")
        else:
            roster.append(player_id)
    if not isinstance(roster_player_ids, (list, tuple)) or not roster:
        errors.append("roster_missing_or_invalid")
    suffixes = [pid[-4:] for pid in roster]
    if len(suffixes) != len(set(suffixes)):
        errors.append("roster_contains_ambiguous_player_id_suffix")

    diagnostic = diagnostic_summary if isinstance(diagnostic_summary, dict) else {}
    if not isinstance(diagnostic_summary, dict):
        errors.append("diagnostic_summary_not_an_object")
    if diagnostic.get("diagnostic_version") != 5:
        errors.append("diagnostic_version_mismatch")
    if diagnostic.get("read_only") is not True:
        errors.append("diagnostic_not_explicitly_read_only")
    for field, expected in _READ_ONLY_FLAGS.items():
        if diagnostic.get(field) != expected:
            errors.append(f"read_only_flag_mismatch:{field}")
    if diagnostic.get("run_mode") != "PROGRESSION_DIAGNOSTIC_ONLY":
        errors.append("diagnostic_run_mode_mismatch")
    if diagnostic.get("run_scope") != "all_configured_accounts":
        errors.append("diagnostic_scope_mismatch")
    expected_counts = {
        "configured_accounts": len(roster),
        "accounts_with_diagnostics": len(roster),
        "accounts_with_completed_rail_scan": len(roster),
        "configured_player_count": len(roster),
        "authenticated_progression_pages_observed": len(roster),
        "accounts_with_login_failure": 0,
        "accounts_with_diagnostic_error": 0,
    }
    for field, expected in expected_counts.items():
        if diagnostic.get(field) != expected:
            errors.append(f"diagnostic_summary_count_mismatch:{field}")
    if diagnostic.get("inventory_consistency_across_accounts") is not True:
        errors.append("cross_account_inventory_consistency_not_established")
    generated = _parse_timestamp(diagnostic.get("generated_at_ist"))
    if generated is None or generated.date() != parsed_date:
        errors.append("diagnostic_not_generated_on_closeout_date")

    accounts = _index_by_suffix(diagnostic.get("accounts"), label="diagnostic_account", errors=errors)
    results = _index_by_suffix(diagnostic.get("account_results"), label="diagnostic_account_result", errors=errors)
    expected_suffixes = set(suffixes)
    if set(accounts) != expected_suffixes:
        errors.append("diagnostic_account_roster_mismatch")
    if set(results) != expected_suffixes:
        errors.append("diagnostic_account_result_roster_mismatch")

    results_by_player = {
        player_id: results.get(player_id[-4:], {}) for player_id in roster
    }
    balances = balance_records if isinstance(balance_records, Mapping) else {
        player_id: results_by_player[player_id].get("grenade_balance")
        for player_id in roster
    }
    names = display_names if isinstance(display_names, Mapping) else {
        player_id: results_by_player[player_id].get("display_name")
        for player_id in roster
    }
    if balance_records is not None and not isinstance(balance_records, Mapping):
        errors.append("balance_records_not_a_mapping")
    if display_names is not None and not isinstance(display_names, Mapping):
        errors.append("display_names_not_a_mapping")

    rows = []
    totals = {key: 0 for key in _STATUSES}
    for player_id in roster:
        suffix = player_id[-4:]
        account = accounts.get(suffix, {})
        result = results.get(suffix, {})
        rail_errors, cards = _validate_account(account, result, parsed_date) if account and result else (["account_diagnostic_missing"], [])
        account_errors = list(rail_errors)
        balance_ok, balance_count, balance_error = _validate_balance(balances.get(player_id), parsed_date)
        if not balance_ok and balance_error:
            account_errors.append(balance_error)
        name = str(names.get(player_id) or names.get(suffix) or "").strip()
        if not name:
            name = "Name unavailable"
            account_errors.append("display_name_missing")
        for card in cards:
            totals[card["status"]] += 1
        claimable = [card for card in cards if card["status"] == "Claimable"]
        unknown = [card for card in cards if card["status"] == "Unknown"]
        row_status = "ATTENTION_REQUIRED" if account_errors or claimable or unknown else "INSPECTED"
        rows.append({
            "player_name": name[:80],
            "player_id_masked": f"…{suffix}",
            "player_id_last4": suffix,
            "balance": balance_count,
            "balance_fresh_for_closeout": balance_ok,
            "rail_scan_status": "COMPLETE" if not rail_errors else "INCOMPLETE",
            "observed_card_count": len(cards),
            "card_status_totals": _card_counts(cards),
            "final_status_totals": {
                "Claimed": sum(1 for card in cards if card["final_status"] == "Claimed"),
                "Locked": sum(1 for card in cards if card["final_status"] == "Locked"),
                "Claimable": sum(1 for card in cards if card["final_status"] == "Claimable"),
                "Unknown": sum(1 for card in cards if card["final_status"] == "Unknown"),
            },
            "claimable_cards": claimable,
            "locked_cards": [card for card in cards if card["final_status"] == "Locked"],
            "unknown_cards": unknown,
            "claimed_cards": [card for card in cards if card["final_status"] == "Claimed"],
            "source_delivered_cards": [card for card in cards if card["source_status"] == "Delivered"],
            "account_status": row_status,
            "validation_errors": sorted(set(account_errors)),
            "claim_actions_dispatched": 0,
        })

    source_completeness = diagnostic.get("completeness_established") is True
    source_delivery = diagnostic.get("delivery_status_established") is True
    if not source_completeness:
        errors.append("portal_inventory_completeness_not_established_by_source")
    if not source_delivery:
        errors.append("delivery_status_completeness_not_established_by_source")
    if any(row["account_status"] != "INSPECTED" for row in rows):
        errors.append("one_or_more_accounts_need_attention")
    if totals["Claimable"]:
        errors.append("claimable_cards_remain_actionable")
    if totals["Unknown"]:
        errors.append("unknown_card_statuses_remain")

    complete = not errors and len(rows) == len(roster)
    return {
        "report_version": 1,
        "status": "COMPLETE" if complete else "ATTENTION_REQUIRED",
        "report_date": parsed_date.isoformat(),
        "source": {
            "kind": "read_only_progression_dom_diagnostic",
            "diagnostic_version": diagnostic.get("diagnostic_version"),
            "generated_at_ist": diagnostic.get("generated_at_ist"),
        },
        "configured_account_count": len(roster),
        "accounts_inspected": sum(row["account_status"] == "INSPECTED" for row in rows),
        "totals": {
            **totals,
            "accounts_attention_required": sum(row["account_status"] == "ATTENTION_REQUIRED" for row in rows),
            "fresh_balance_accounts": sum(row["balance_fresh_for_closeout"] for row in rows),
            "claimable_cards_actionable": totals["Claimable"],
        },
        "portal_inventory_completeness_established": source_completeness,
        "delivery_status_completeness_established": source_delivery,
        "claim_actions_dispatched": 0,
        "claim_history_modified": False,
        "progression_queue_modified": False,
        "runtime_state_loaded": False,
        "runtime_state_persisted": False,
        "global_errors": sorted(set(errors)),
        "limitations": [
            "A completed selected-rail scan does not prove that the portal has no additional unrendered milestones.",
            "Claimable cards are reported as actionable; this report never clicks or claims them.",
            "Locked cards are non-actionable and do not independently cause attention.",
            "COMPLETE requires the source to explicitly establish portal inventory and delivery-status completeness.",
        ],
        "accounts": rows,
    }


__all__ = ["build_progression_monthly_verification_report"]
