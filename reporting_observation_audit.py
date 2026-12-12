"""Read-only reporting audit for incomplete portal observations.

This module adds reporting warnings only. It never changes claim decisions,
claim history, retry targets, queue state, workflow policy, or browser actions.
"""
from __future__ import annotations

import math
import re
from typing import Any, Mapping

_PROMOTION_COHORT_MIN_SHARE = 0.95
_PROMOTION_OBSERVED_STATES = {
    "claimed_this_run", "portal_claimed", "unavailable",
    "claim_unconfirmed", "click_failed", "available",
}
_LOYALTY_UNRESOLVED_STATES = {"unknown", "no_visible_action", "cooldown", "claimable"}
_EXPECTED_LOYALTY_THRESHOLDS = {
    "iron": 10,
    "bronze": 40,
    "silver": 70,
    "gold": 110,
    "platinum": 180,
    "diamond": 340,
    "master": 540,
    "grand master": 820,
    "challenger": 1220,
}
_ALLOWED_FULL_ROSTER_MODES = {"full_claim", "backup_reconciliation"}


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _account_id(row: Mapping[str, Any]) -> str:
    return _text(row.get("pid") or row.get("player_id")).upper()


def _normal_title(value: Any) -> str:
    return _text(value).casefold()


def _full_roster_scope(
    results: Any, configured_player_count: Any, configured_player_ids: Any
) -> tuple[bool, int, list[dict[str, Any]], dict[str, Any]]:
    raw_rows = results if isinstance(results, list) else []
    rows = [row for row in raw_rows if isinstance(row, dict)]
    try:
        configured = int(configured_player_count)
    except (TypeError, ValueError, OverflowError):
        configured = 0

    raw_expected = (
        list(configured_player_ids)
        if isinstance(configured_player_ids, (list, tuple, set, frozenset))
        else []
    )
    expected_ids = [_text(value).upper() for value in raw_expected if _text(value)]
    expected_set = set(expected_ids)
    expected_roster_valid = bool(
        configured > 0
        and len(raw_expected) == configured
        and len(expected_ids) == configured
        and len(expected_set) == configured
    )

    ids = [_account_id(row) for row in rows]
    observed_set = set(ids)
    duplicate_count = max(0, len(ids) - len(observed_set))
    roster_matches = bool(
        expected_roster_valid
        and len(raw_rows) == configured
        and len(rows) == configured
        and all(ids)
        and duplicate_count == 0
        and observed_set == expected_set
    )
    complete = bool(
        roster_matches
        and all(
            _text(row.get("processing_mode") or "full_claim").casefold()
            in _ALLOWED_FULL_ROSTER_MODES
            for row in rows
        )
    )
    scope = {
        "configured_roster_ids_valid": expected_roster_valid,
        "configured_roster_matches_results": roster_matches,
        "missing_configured_accounts": (
            len(expected_set - observed_set) if expected_roster_valid else None
        ),
        "unexpected_processed_accounts": (
            len(observed_set - expected_set) if expected_roster_valid else None
        ),
        "duplicate_processed_accounts": duplicate_count,
        "non_dict_result_rows": max(0, len(raw_rows) - len(rows)),
    }
    return complete, max(0, configured), rows, scope


def _promotion_cohort_identity(item: Mapping[str, Any], normalized_title: str) -> str | None:
    """Build a cross-account key only from a stable offer identifier.

    Titles are qualifiers, never identities. A title-only observation is deliberately
    left unmatched so two unrelated campaigns with the same title cannot be merged.
    """
    campaign_id = _text(item.get("campaign_id")).casefold()
    event_id = _text(item.get("event_id")).casefold()
    reward_id = _text(item.get("reward_id")).casefold()
    if reward_id:
        if event_id:
            stable = f"event_reward:{event_id}:{reward_id}"
        elif campaign_id:
            stable = f"campaign_reward:{campaign_id}:{reward_id}"
        else:
            stable = f"reward_id:{reward_id}"
        return f"{stable}|title:{normalized_title}"
    if campaign_id:
        return f"campaign_id:{campaign_id}|title:{normalized_title}"

    identity_source = _text(item.get("observation_identity_source")).casefold()
    identity_key = _text(item.get("observation_identity_key")).casefold()
    if identity_source == "href" and identity_key:
        return f"href:{identity_key}|title:{normalized_title}"
    return None


def _promotion_observation_gaps(
    rows: list[dict[str, Any]], configured: int, *, full_roster: bool
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    if not full_roster:
        return [], [], 0

    cohorts: dict[str, dict[str, Any]] = {}
    identity_uncertain: dict[tuple[str, str], dict[str, Any]] = {}
    identity_uncertain_accounts: set[str] = set()
    for row in rows:
        pid = _account_id(row)
        observed = row.get("promotions_observed")
        if not isinstance(observed, list):
            continue
        seen_identities: set[str] = set()
        for raw in observed:
            item = _dict(raw)
            title = _text(item.get("title") or item.get("reward_name"))
            status = _text(item.get("status")).casefold()
            if not title or status not in _PROMOTION_OBSERVED_STATES:
                continue
            if re.search(r"\b(?:first|1st) purchaser pack\b", title, re.I):
                continue
            normalized = _normal_title(title)
            cohort_key = _promotion_cohort_identity(item, normalized)
            if not cohort_key:
                uncertain_key = (pid, normalized)
                identity_uncertain[uncertain_key] = {
                    "player_id_last4": pid[-4:],
                    "display_name": _text(row.get("display_name")) or "IGN unavailable",
                    "title": title,
                    "status": "identity_uncertain",
                    "report_only": True,
                    "reason": (
                        "The offer was observed, but no stable campaign ID, reward ID "
                        "or URL identity was captured; cross-account absence comparison was suppressed."
                    ),
                }
                identity_uncertain_accounts.add(pid)
                continue
            if cohort_key in seen_identities:
                continue
            seen_identities.add(cohort_key)
            cohort = cohorts.setdefault(cohort_key, {
                "title": title,
                "accounts": set(),
                "example": item,
                "identity_key": cohort_key,
            })
            cohort["accounts"].add(pid)

    # A near-roster-wide observation is a useful signal of a missing observation,
    # but still does not prove that the absent account was eligible or should have
    # claimed the reward.
    minimum = max(2, math.ceil(configured * _PROMOTION_COHORT_MIN_SHARE))
    gaps: list[dict[str, Any]] = []
    for cohort_key, cohort in cohorts.items():
        observed_ids = cohort["accounts"]
        if len(observed_ids) < minimum:
            continue
        example = _dict(cohort.get("example"))
        for row in rows:
            pid = _account_id(row)
            if pid in observed_ids:
                continue
            diagnostics = _dict(row.get("promotion_scan_diagnostics"))
            visible_controls = diagnostics.get("visible_action_nodes")
            recognized_controls = diagnostics.get("recognized_action_nodes")
            try:
                visible_controls = int(visible_controls)
                recognized_controls = int(recognized_controls)
            except (TypeError, ValueError, OverflowError):
                visible_controls = recognized_controls = None
            scanner_inconclusive = (
                visible_controls is not None and visible_controls > 0
                and recognized_controls == 0
            )
            scan_complete = row.get("promotion_scan_completed") is True
            if not scan_complete:
                reason = "Promotion scan did not complete; reward state and eligibility are unknown."
            elif scanner_inconclusive:
                reason = (
                    "Reward was not observed. The Store scanner saw "
                    f"{visible_controls} visible controls but recognized none; "
                    "claim state and eligibility are unknown."
                )
            else:
                reason = (
                    "Reward was not observed for this account although it appeared "
                    "in the same run's stable-identity cohort; claim state and "
                    "eligibility are unknown."
                )
            gaps.append({
                "player_id": pid,
                "player_id_last4": pid[-4:],
                "display_name": _text(row.get("display_name")) or "IGN unavailable",
                "title": cohort["title"],
                "normalized_title": _normal_title(cohort["title"]),
                "status": "not_observed",
                "reason": reason,
                "report_only": True,
                "scanner_inconclusive": scanner_inconclusive,
                "scanner_diagnostics": {
                    "visible_action_nodes": visible_controls,
                    "recognized_action_nodes": recognized_controls,
                    "daily_snowflake_title_leaves": diagnostics.get("daily_snowflake_title_leaves"),
                },
                "promotion_summary_observation": {
                    "key": _text(example.get("key")),
                    "campaign_id": _text(example.get("campaign_id")),
                    "event_id": _text(example.get("event_id")),
                    "event_name": _text(example.get("event_name")),
                    "reward_id": _text(example.get("reward_id")),
                    "observation_identity_key": cohort["identity_key"],
                    "title": cohort["title"],
                    "status": "not_observed",
                    "observation_gap": True,
                    "reason": reason,
                    "source": "run_roster_cohort_reconciliation",
                    "attribution": "not established",
                    "attribution_basis": "not_observed",
                },
            })
    uncertain_rows = list(identity_uncertain.values())
    return gaps, uncertain_rows, len(identity_uncertain_accounts)


def _promotion_observation_gaps(
    rows: list[dict[str, Any]], configured: int, *, full_roster: bool
) -> list[dict[str, Any]]:
    if not full_roster:
        return []

    cohorts: dict[str, dict[str, Any]] = {}
    for row in rows:
        pid = _account_id(row)
        observed = row.get("promotions_observed")
        if not isinstance(observed, list):
            continue
        seen_titles: set[str] = set()
        for raw in observed:
            item = _dict(raw)
            title = _text(item.get("title") or item.get("reward_name"))
            status = _text(item.get("status")).casefold()
            if not title or status not in _PROMOTION_OBSERVED_STATES:
                continue
            if re.search(r"\b(?:first|1st) purchaser pack\b", title, re.I):
                continue
            normalized = _normal_title(title)
            if normalized in seen_titles:
                continue
            seen_titles.add(normalized)
            cohort = cohorts.setdefault(normalized, {
                "title": title,
                "accounts": set(),
                "example": item,
            })
            cohort["accounts"].add(pid)

    # Use a deliberately high threshold. A near-roster-wide observation is a
    # useful signal of a missing *observation*, but still does not prove that
    # the absent account was eligible or should have claimed the reward.
    minimum = max(2, math.ceil(configured * _PROMOTION_COHORT_MIN_SHARE))
    gaps: list[dict[str, Any]] = []
    for normalized, cohort in cohorts.items():
        observed_ids = cohort["accounts"]
        if len(observed_ids) < minimum:
            continue
        example = _dict(cohort.get("example"))
        for row in rows:
            pid = _account_id(row)
            if pid in observed_ids:
                continue
            diagnostics = _dict(row.get("promotion_scan_diagnostics"))
            visible_controls = diagnostics.get("visible_action_nodes")
            recognized_controls = diagnostics.get("recognized_action_nodes")
            try:
                visible_controls = int(visible_controls)
                recognized_controls = int(recognized_controls)
            except (TypeError, ValueError, OverflowError):
                visible_controls = recognized_controls = None
            scanner_inconclusive = (
                visible_controls is not None and visible_controls > 0
                and recognized_controls == 0
            )
            scan_complete = row.get("promotion_scan_completed") is True
            if not scan_complete:
                reason = "Promotion scan did not complete; reward state and eligibility are unknown."
            elif scanner_inconclusive:
                reason = (
                    "Reward was not observed. The Store scanner saw "
                    f"{visible_controls} visible controls but recognized none; "
                    "claim state and eligibility are unknown."
                )
            else:
                reason = (
                    "Reward was not observed for this account although it appeared "
                    "in the same run's broad account cohort; claim state and "
                    "eligibility are unknown."
                )
            gaps.append({
                "player_id": pid,
                "player_id_last4": pid[-4:],
                "display_name": _text(row.get("display_name")) or "IGN unavailable",
                "title": cohort["title"],
                "normalized_title": normalized,
                "status": "not_observed",
                "reason": reason,
                "report_only": True,
                "scanner_inconclusive": scanner_inconclusive,
                "scanner_diagnostics": {
                    "visible_action_nodes": visible_controls,
                    "recognized_action_nodes": recognized_controls,
                    "daily_snowflake_title_leaves": diagnostics.get("daily_snowflake_title_leaves"),
                },
                "promotion_summary_observation": {
                    "key": _text(example.get("key")),
                    "campaign_id": _text(example.get("campaign_id")),
                    "event_id": _text(example.get("event_id")),
                    "event_name": _text(example.get("event_name")),
                    "reward_id": _text(example.get("reward_id")),
                    "title": cohort["title"],
                    "status": "not_observed",
                    "observation_gap": True,
                    "reason": reason,
                    "source": "run_roster_cohort_reconciliation",
                    "attribution": "not established",
                    "attribution_basis": "not_observed",
                },
            })
    return gaps


def _loyalty_observation_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    unresolved_accounts: dict[str, dict[str, Any]] = {}
    not_observed_accounts: list[dict[str, Any]] = []
    status_totals: dict[str, int] = {}
    total_tiers = 0
    expected_profiles = 0
    observed_profiles = 0
    complete_inventory_profiles = 0
    for row in rows:
        mode = _text(row.get("processing_mode") or "full_claim").casefold()
        if mode not in _ALLOWED_FULL_ROSTER_MODES:
            # Promotional-only subsets deliberately do not visit Loyalty.
            continue
        if row.get("has_loyalty") is False:
            continue
        expected = row.get("has_loyalty") is True
        if expected:
            expected_profiles += 1
        program = _dict(row.get("loyalty_program"))
        snapshot = _dict(program.get("snapshot"))
        if _text(snapshot.get("status")).casefold() != "observed":
            if expected:
                pid = _account_id(row)
                not_observed_accounts.append({
                    "player_id_last4": pid[-4:],
                    "display_name": _text(row.get("display_name")) or "IGN unavailable",
                    "reason": "Enrolled Loyalty page snapshot was not observed in this run.",
                })
            continue
        tiers = snapshot.get("tiers")
        if not isinstance(tiers, list) or not tiers:
            if expected:
                pid = _account_id(row)
                not_observed_accounts.append({
                    "player_id_last4": pid[-4:],
                    "display_name": _text(row.get("display_name")) or "IGN unavailable",
                    "reason": "Loyalty page was observed but no tier cards were captured.",
                })
            continue
        scan = _dict(program.get("inventory_scan") or snapshot.get("inventory_scan"))
        observed_thresholds = {
            _text(_dict(item).get("tier_name")).casefold(): _dict(item).get("threshold")
            for item in tiers if _text(_dict(item).get("tier_name"))
        }
        tier_keys = [
            _text(_dict(item).get("tier_key")) for item in tiers
            if _text(_dict(item).get("tier_key"))
        ]
        thresholds = [
            _dict(item).get("threshold") for item in tiers
            if isinstance(_dict(item).get("threshold"), int)
            and not isinstance(_dict(item).get("threshold"), bool)
        ]
        identity_complete = (
            len(tiers) == 9
            and observed_thresholds == _EXPECTED_LOYALTY_THRESHOLDS
            and len(tier_keys) == 9 and len(set(tier_keys)) == 9
            and len(thresholds) == 9 and len(set(thresholds)) == 9
        )
        traversal_steps = scan.get("traversal_steps")
        try:
            traversal_steps = int(traversal_steps)
        except (TypeError, ValueError, OverflowError):
            traversal_steps = 0
        scan_complete = bool(
            scan.get("status") == "complete"
            and scan.get("at_start_observed") is True
            and scan.get("at_end_observed") is True
            and scan.get("stable_across_passes") is True
            and scan.get("expected_tier_count") == 9
            and scan.get("captured_tier_count") == 9
            and traversal_steps >= 1
            and identity_complete
        )
        if expected and scan_complete:
            complete_inventory_profiles += 1
        observed_profiles += 1
        pid = _account_id(row)
        unresolved = []
        for raw_tier in tiers:
            tier = _dict(raw_tier)
            name = _text(tier.get("tier_name")) or "Unknown tier"
            status = _text(tier.get("status")).casefold() or "unknown"
            total_tiers += 1
            status_totals[status] = status_totals.get(status, 0) + 1
            if status in _LOYALTY_UNRESOLVED_STATES:
                unresolved.append({"tier_name": name, "status": status})
        if unresolved:
            unresolved_accounts[pid] = {
                "player_id_last4": pid[-4:],
                "display_name": _text(row.get("display_name")) or "IGN unavailable",
                "unresolved_tiers": unresolved,
            }
    unresolved_count = sum(len(row["unresolved_tiers"]) for row in unresolved_accounts.values())
    return {
        "profiles_expected": expected_profiles,
        "profiles_observed": observed_profiles,
        "profiles_not_observed": len(not_observed_accounts),
        "not_observed_accounts": not_observed_accounts,
        "profiles_with_complete_nine_tier_inventory": complete_inventory_profiles,
        "profiles_without_complete_nine_tier_inventory": max(0, expected_profiles - complete_inventory_profiles),
        "tier_observations": total_tiers,
        "status_totals": dict(sorted(status_totals.items())),
        "unresolved_tier_count": unresolved_count,
        "unresolved_account_count": len(unresolved_accounts),
        "unresolved_accounts": unresolved_accounts,
        "unresolved_statuses": sorted(_LOYALTY_UNRESOLVED_STATES),
    }


def build_reporting_observation_audit(
    results: Any,
    *,
    configured_player_count: Any,
    configured_player_ids: Any = None,
    progression_diagnostic_summary: Any = None,
    cycle_health_overview: Any = None,
) -> dict[str, Any]:
    """Return fail-closed observation warnings for one reporting run.

    Cohort absence is labelled NOT_OBSERVED, never as a missed/manual/claimed
    reward. Only an exact full-roster run can establish a cohort comparison.
    """
    full_roster, configured, rows, roster_scope = _full_roster_scope(
        results, configured_player_count, configured_player_ids
    )
    promotion_gaps, promotion_identity_uncertain, identity_uncertain_accounts = (
        _promotion_observation_gaps(rows, configured, full_roster=full_roster)
    )
    loyalty = _loyalty_observation_summary(rows)

    diagnostics = _dict(progression_diagnostic_summary)
    completed_scans = diagnostics.get("accounts_with_completed_rail_scan")
    try:
        completed_scans = int(completed_scans)
    except (TypeError, ValueError, OverflowError):
        completed_scans = 0
    def _count(value: Any) -> int:
        try:
            return int(value)
        except (TypeError, ValueError, OverflowError):
            return -1

    diagnostic_configured = _count(diagnostics.get("configured_accounts"))
    diagnostic_accounts = _count(diagnostics.get("accounts_with_diagnostics"))
    diagnostic_inventory_consistent = diagnostics.get("inventory_consistency_across_accounts") is True
    diagnostic_roster_complete = (
        diagnostic_configured == configured
        and diagnostic_accounts == configured
        and diagnostic_inventory_consistent
    )
    inventory_complete = (
        full_roster
        and diagnostic_roster_complete
        and diagnostics.get("completeness_established") is True
        and diagnostics.get("delivery_status_established") is True
        and completed_scans >= configured
    )
    cycle = _dict(cycle_health_overview)
    pp_queue = _dict(cycle.get("progression"))
    try:
        pp_pending = max(0, int(pp_queue.get("pending") or 0))
    except (TypeError, ValueError, OverflowError):
        pp_pending = 0

    warnings: list[dict[str, Any]] = []
    if promotion_identity_uncertain:
        warnings.append({
            "category": "temporary_reward_identity_uncertain",
            "status": "ATTENTION_REQUIRED",
            "affected_accounts": identity_uncertain_accounts,
            "affected_rewards": len(promotion_identity_uncertain),
            "message": (
                f"{len(promotion_identity_uncertain)} observed offer/account record(s) "
                f"across {identity_uncertain_accounts} account(s) lacked a stable campaign, "
                "reward or URL identity. Title-only cohort comparison was suppressed."
            ),
        })
    if promotion_gaps:
        warnings.append({
            "category": "temporary_reward_observation",
            "status": "ATTENTION_REQUIRED",
            "affected_accounts": len({item["player_id"] for item in promotion_gaps}),
            "affected_rewards": len(promotion_gaps),
            "message": (
                f"{len(promotion_gaps)} account/reward observation gap(s): "
                "the reward was not observed; claim state and eligibility remain unknown."
            ),
        })
    if loyalty["profiles_without_complete_nine_tier_inventory"]:
        warnings.append({
            "category": "loyalty_inventory_completeness",
            "status": "ATTENTION_REQUIRED",
            "affected_accounts": loyalty["profiles_without_complete_nine_tier_inventory"],
            "inventory_completeness_established": False,
            "message": (
                f"Complete nine-tier Loyalty inventory is not established for "
                f"{loyalty['profiles_without_complete_nine_tier_inventory']} of "
                f"{loyalty['profiles_expected']} enrolled account(s). The current "
                "visible-card snapshot does not prove both carousel boundaries or "
                "a stable second traversal."
            ),
        })
    if loyalty["unresolved_tier_count"]:
        warnings.append({
            "category": "loyalty_tier_observation",
            "status": "ATTENTION_REQUIRED",
            "affected_accounts": loyalty["unresolved_account_count"],
            "affected_rewards": loyalty["unresolved_tier_count"],
            "message": (
                f"{loyalty['unresolved_tier_count']} Loyalty tier state(s) across "
                f"{loyalty['unresolved_account_count']} account(s) are not terminal. "
                "Unknown, No Visible Action, Cooldown and Claimable are not treated "
                "as Locked or Delivered."
            ),
        })
    if loyalty["profiles_not_observed"]:
        warnings.append({
            "category": "loyalty_profile_observation",
            "status": "ATTENTION_REQUIRED",
            "affected_accounts": loyalty["profiles_not_observed"],
            "message": (
                f"Loyalty page evidence is missing for {loyalty['profiles_not_observed']} "
                f"of {loyalty['profiles_expected']} enrolled account(s); no tier state is inferred."
            ),
        })
    if full_roster and not inventory_complete:
        warnings.append({
            "category": "progression_inventory_completeness",
            "status": "ATTENTION_REQUIRED",
            "affected_accounts": configured if configured else None,
            "completed_rail_scans": completed_scans,
            "configured_accounts": configured,
            "diagnostic_configured_accounts": diagnostic_configured,
            "diagnostic_accounts_with_observations": diagnostic_accounts,
            "inventory_consistency_across_accounts": diagnostic_inventory_consistent,
            "inventory_completeness_established": diagnostics.get("completeness_established") is True,
            "delivery_completeness_established": diagnostics.get("delivery_status_established") is True,
            "message": (
                f"Progression full inventory/delivery evidence is not established: "
                f"{completed_scans}/{configured or 'unknown'} authoritative rail scans completed; "
                f"diagnostic roster coverage "
                f"{diagnostic_accounts if diagnostic_accounts >= 0 else 'unknown'}/"
                f"{configured or 'unknown'}."
            ),
        })
    if full_roster and pp_pending:
        warnings.append({
            "category": "progression_reinspection_queue",
            "status": "ATTENTION_REQUIRED",
            "pending_accounts": pp_pending,
            "blocked_by_overlay": _dict(cycle.get("progression")).get("blocked_by_overlay", 0),
            "no_visible_claimable_card": _dict(cycle.get("progression")).get("no_visible_claimable_card", 0),
            "message": (
                f"{pp_pending} Progression inspection(s) remain queued; these are "
                "pending inspections, not confirmed claim failures."
            ),
        })

    attention_items: list[dict[str, Any]] = []
    if promotion_identity_uncertain:
        identity_warning = next(
            item for item in warnings
            if item["category"] == "temporary_reward_identity_uncertain"
        )
        attention_items.append({
            "display_name": "Temporary reward identity audit",
            "player_id_last4": "ROSTER",
            "targets": [
                f"{len(promotion_identity_uncertain)} observed offer/account record(s) lack stable identity"
            ],
            "reason": identity_warning["message"] + " Report-only; no claim retry is scheduled.",
            "status": "report_only_observation_gap",
            "report_only": True,
        })
    for gap in promotion_gaps:
        attention_items.append({
            "display_name": gap["display_name"],
            "player_id_last4": gap["player_id_last4"],
            "targets": [gap["title"] + " · not observed"],
            "reason": gap["reason"] + " Report-only; no claim retry is scheduled.",
            "status": "report_only_observation_gap",
            "report_only": True,
        })
    if loyalty["profiles_not_observed"]:
        profile_warning = next(item for item in warnings if item["category"] == "loyalty_profile_observation")
        attention_items.append({
            "display_name": "Loyalty page observation",
            "player_id_last4": "ROSTER",
            "targets": [f"{loyalty['profiles_not_observed']} enrolled account(s) not observed"],
            "reason": profile_warning["message"] + " Report-only; no claim retry is scheduled.",
            "status": "report_only_observation_gap",
            "report_only": True,
        })
    if loyalty["profiles_without_complete_nine_tier_inventory"]:
        inventory_warning = next(item for item in warnings if item["category"] == "loyalty_inventory_completeness")
        attention_items.append({
            "display_name": "Loyalty carousel inventory",
            "player_id_last4": "ROSTER",
            "targets": [
                f"Nine-tier traversal not established for "
                f"{loyalty['profiles_without_complete_nine_tier_inventory']} account(s)"
            ],
            "reason": inventory_warning["message"] + " Report-only; no claim retry is scheduled.",
            "status": "report_only_observation_gap",
            "report_only": True,
        })
    if loyalty["unresolved_tier_count"]:
        loyalty_warning = next(item for item in warnings if item["category"] == "loyalty_tier_observation")
        attention_items.append({
            "display_name": "Loyalty Program observation",
            "player_id_last4": "ROSTER",
            "targets": [
                f"{loyalty['unresolved_tier_count']} unresolved tier state(s) "
                f"across {loyalty['unresolved_account_count']} account(s)"
            ],
            "reason": loyalty_warning["message"] + " Report-only; no claim retry is scheduled.",
            "status": "report_only_observation_gap",
            "report_only": True,
        })
    if full_roster and not inventory_complete:
        warning = next(item for item in warnings if item["category"] == "progression_inventory_completeness")
        queue_warning = next((item for item in warnings if item["category"] == "progression_reinspection_queue"), None)
        reason = warning["message"]
        if queue_warning:
            reason += " " + queue_warning["message"]
        attention_items.append({
            "display_name": "Progression inventory audit",
            "player_id_last4": "ROSTER",
            "targets": [f"Authoritative inventory: {completed_scans}/{configured or 'unknown'} rail scans"],
            "reason": reason + " Report-only; no claim retry is scheduled.",
            "status": "report_only_observation_gap",
            "report_only": True,
        })

    status = (
        "NOT_FULL_ROSTER_SCOPE" if not full_roster
        else "ATTENTION_REQUIRED" if warnings else "NO_REPORTING_GAPS"
    )
    return {
        "schema_version": 1,
        "status": status,
        "scope": {
            "configured_accounts": configured,
            "results_account_count": len(rows),
            **roster_scope,
            "full_roster_scope_established": full_roster,
        },
        "promotion_observation_gaps": promotion_gaps,
        "promotion_identity_uncertain": promotion_identity_uncertain,
        "loyalty": loyalty,
        "progression": {
            "completed_rail_scans": completed_scans,
            "configured_accounts": configured,
            "diagnostic_configured_accounts": diagnostic_configured,
            "diagnostic_accounts_with_observations": diagnostic_accounts,
            "inventory_consistency_across_accounts": diagnostic_inventory_consistent,
            "inventory_completeness_established": diagnostics.get("completeness_established") is True,
            "delivery_completeness_established": diagnostics.get("delivery_status_established") is True,
            "pending_reinspections": pp_pending,
        },
        "warnings": warnings,
        "attention_items": attention_items,
        "claim_actions_dispatched_by_audit": 0,
        "claim_history_modified_by_audit": False,
        "recovery_policy_modified_by_audit": False,
    }


def attach_promotion_observation_gaps(results: Any, audit: Mapping[str, Any]) -> None:
    """Attach report-only observation-gap metadata without changing claim fields."""
    if not isinstance(results, list):
        return
    gaps = audit.get("promotion_observation_gaps")
    if not isinstance(gaps, list):
        return
    by_id = {_account_id(row): row for row in results if isinstance(row, dict) and _account_id(row)}
    for gap in gaps:
        if not isinstance(gap, dict):
            continue
        row = by_id.get(_text(gap.get("player_id")).upper())
        if row is None:
            continue
        existing = row.setdefault("report_observation_gaps", [])
        record = {
            "category": "temporary_reward_observation",
            "title": _text(gap.get("title")),
            "status": "not_observed",
            "reason": _text(gap.get("reason")),
            "report_only": True,
            "scanner_inconclusive": bool(gap.get("scanner_inconclusive")),
            "scanner_diagnostics": dict(_dict(gap.get("scanner_diagnostics"))),
        }
        if record not in existing:
            existing.append(record)


def sanitize_reporting_observation_audit(audit: Any) -> dict[str, Any]:
    """Return a persisted-safe copy without full Player IDs."""
    from copy import deepcopy

    safe = deepcopy(_dict(audit))
    for gap in safe.get("promotion_observation_gaps", []) if isinstance(safe.get("promotion_observation_gaps"), list) else []:
        if isinstance(gap, dict):
            gap.pop("player_id", None)
    loyalty = _dict(safe.get("loyalty"))
    unresolved = _dict(loyalty.get("unresolved_accounts"))
    redacted: dict[str, Any] = {}
    used: set[str] = set()
    for index, raw in enumerate(unresolved.values(), start=1):
        row = _dict(raw)
        suffix = _text(row.get("player_id_last4"))[-4:] or "????"
        key = f"…{suffix}"
        if key in used:
            key = f"account_{index} · …{suffix}"
        used.add(key)
        redacted[key] = row
    if unresolved:
        loyalty["unresolved_accounts"] = redacted
        safe["loyalty"] = loyalty
    return safe
