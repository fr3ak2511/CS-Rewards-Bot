"""Canonical per-account activity data shared by the email and Copy Report.

This module is report-only. It never changes claim, retry, queue, or scheduler state.
Player identifiers are reduced to their last four characters before rendering.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from html import escape
import re
from typing import Any

MAX_PROGRESS_INSPECTION_SLOTS = 4
_HARD_FAILURES = {"login failed", "error", "failed"}
_PORTAL_CLAIMED = {
    "portal_claimed", "claimed", "already_claimed", "already claimed",
    "cooldown", "on_cooldown", "already_claimed_on_portal",
}


def _integer(value: Any) -> int:
    try:
        if isinstance(value, bool):
            return 0
        return max(0, int(value or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _is_excluded_first_purchaser_pack(item: Any) -> bool:
    row = item if isinstance(item, dict) else {}
    label = _text(
        row.get("reward_name") or row.get("title") or row.get("name")
        or row.get("card_text") or row.get("button_text")
    ).casefold()
    normalized = re.sub(r"[^a-z0-9]+", " ", label).strip()
    return bool(re.search(r"\b(?:first|1st) purchaser pack\b", normalized))


def _first_value(player: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in player and player.get(key) is not None:
            return player.get(key)
    return default


def _player_suffix(player: dict[str, Any]) -> str:
    raw = _text(_first_value(player, "pid", "player_id", default=""))
    if not raw:
        raw = _text(_first_value(player, "player_id_last4", default=""))
    return raw[-4:] if raw else ""


def _account_label(player: dict[str, Any]) -> str:
    name = _text(player.get("display_name"))[:80]
    suffix = _player_suffix(player)
    if name and suffix:
        return f"{name} · …{suffix}"
    if name:
        return name
    return f"Player …{suffix}" if suffix else "Unknown player"


def _portal_claimed(value: Any) -> bool:
    return _text(value).casefold() in _PORTAL_CLAIMED


def _is_hard_failure(player: dict[str, Any]) -> bool:
    return _text(player.get("status")).casefold() in _HARD_FAILURES


def report_visible_confirmed_claim_total(
    players: Any,
    *,
    reportable_promotion_claims: Any = 0,
    event_claims: Any = None,
    recovery_rollup_total: Any = None,
) -> int:
    """Return the canonical confirmed-claims figure shown in Email and Copy Report.

    Temporary Store telemetry is deliberately excluded. Free/actionable promotion
    claims are supplied by the report visibility filter, while paid/discounted
    promotions remain internal telemetry. Recovery rollups are an explicit
    override because they represent the current cycle rather than this run alone.
    """
    rows = [row for row in players if isinstance(row, dict)] if isinstance(players, list) else []

    standard_checked = [
        row for row in rows
        if (
            bool(row.get("standard_rewards_checked"))
            or (
                row.get("processing_mode", "full_claim") == "full_claim"
                and not _is_hard_failure(row)
            )
        )
    ]
    progression_checked = [
        row for row in rows
        if (
            (bool(row.get("progression_checked")) and not row.get("progression_deferred"))
            or (
                row.get("processing_mode", "full_claim") == "full_claim"
                and not _is_hard_failure(row)
                and not row.get("progression_deferred")
            )
            or (
                bool(row.get("progression_deferred"))
                and _integer(_first_value(
                    row, "progression", "progression_claimed_this_run", default=0
                )) > 0
            )
        )
    ]
    loyalty_checked = [
        row for row in rows
        if (
            row.get("processing_mode", "full_claim") == "full_claim"
            and not _is_hard_failure(row)
            and bool(row.get("has_loyalty"))
        )
    ]

    daily = sum(
        _integer(_first_value(row, "daily", "daily_claimed_this_run", default=0))
        for row in standard_checked
    )
    store = sum(
        _integer(_first_value(row, "store", "standard_store_claimed_this_run", default=0))
        for row in standard_checked
    )
    progression = sum(
        _integer(_first_value(row, "progression", "progression_claimed_this_run", default=0))
        for row in progression_checked
    )
    loyalty = sum(
        _integer(_first_value(row, "loyalty", "loyalty_claimed_this_run", default=0))
        for row in loyalty_checked
    )

    if event_claims is None:
        events = sum(
            _integer(row.get("event_reward_claims_this_run"))
            if row.get("event_reward_claims_this_run") is not None
            else sum(
                len(item.get("claims_this_run", []) or [])
                for item in (row.get("event_rewards") or [])
                if isinstance(item, dict)
            )
            for row in rows
        )
    else:
        events = _integer(event_claims)

    total = (
        daily + store + progression + loyalty
        + _integer(reportable_promotion_claims) + events
    )
    return _integer(recovery_rollup_total) if recovery_rollup_total is not None else total


def _standard_rewards_checked(player: dict[str, Any]) -> bool:
    explicit = player.get("standard_rewards_checked")
    if isinstance(explicit, bool):
        return explicit
    mode = _text(player.get("processing_mode") or "full_claim").casefold()
    return mode == "full_claim" and not _is_hard_failure(player)


def _daily_audit_present(player: dict[str, Any]) -> bool:
    events = player.get("preexisting_portal_claims")
    if not isinstance(events, list):
        return False
    return any(
        isinstance(event, dict)
        and (
            _text(event.get("reward_category")).casefold() == "daily"
            or _text(event.get("reward_key")).casefold() == "daily"
        )
        for event in events
    )


def _history_claim_is_in_reset_cycle(record: Any, reset_at: Any) -> bool:
    """Return True only for a bot-ledger claim in the current reset cycle.

    A later same-cycle attempt supersedes earlier confirmation, because the
    claim path clears last_claim when the portal does not confirm that attempt.
    Missing or malformed evidence never grants bot attribution.
    """
    if not isinstance(record, dict):
        return False

    def _parse(value: Any) -> datetime | None:
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(str(value))
            if parsed.tzinfo is not None:
                parsed = parsed.replace(tzinfo=None)
            return parsed
        except (TypeError, ValueError, OverflowError):
            return None

    boundary = _parse(reset_at)
    last_claim = _parse(record.get("last_claim"))
    if boundary is None or last_claim is None or last_claim < boundary:
        return False

    status = _text(record.get("status")).casefold()
    if status in {"unconfirmed", "claim_unconfirmed", "click_failed", "available"}:
        return False

    last_attempt = _parse(record.get("last_attempt_at"))
    if last_attempt is not None and last_attempt > last_claim and last_attempt >= boundary:
        return False
    return True


def _daily_activity(
    player: dict[str, Any], *, prior_cycle_bot_claim: bool = False
) -> dict[str, Any]:
    count = _integer(_first_value(player, "daily", "daily_claimed_this_run", default=0))
    portal = _text(player.get("daily_portal_status") or "unknown").casefold()
    unconfirmed = bool(player.get("daily_unconfirmed"))
    audited = _daily_audit_present(player)
    checked = _standard_rewards_checked(player)
    if not checked:
        count = 0
        unconfirmed = False

    if not checked:
        state = "not_checked"
        label = "Not checked"
        detail = "Daily was outside this account's scope in this run."
        action = ""
        attention = False
    elif count:
        state = "claimed_by_bot"
        label = "Claimed by bot"
        detail = f"{count} Daily reward{'s' if count != 1 else ''} confirmed by the portal after the bot action."
        action = ""
        attention = False
    elif unconfirmed:
        state = "retry_queued"
        label = "Retry queued"
        detail = "The Daily reward was not confirmed by the portal; it remains a retry candidate."
        action = "Use only the existing saved-target recovery path for this Daily reward."
        attention = True
    elif _portal_claimed(portal) and prior_cycle_bot_claim:
        state = "claimed_by_bot_prior_cycle"
        label = "Bot-confirmed earlier this cycle"
        detail = "The bot's authoritative claim history confirms this reward earlier in the current reset cycle; this run observed claimed/cooldown."
        action = ""
        attention = False
    elif _portal_claimed(portal):
        state = "portal_claimed"
        label = "Portal says claimed"
        if audited:
            detail = "Claimed/cooldown was observed before bot interaction; the portal does not identify the actor."
            action = ""
            attention = False
        else:
            detail = "The portal reports Claimed/cooldown, but no pre-interaction audit event was recorded. Actor is unknown; no bot claim is credited. No retry is safe while the portal reports claimed."
            # Unknown actor provenance is informational: no safe human action exists
            # while the portal itself reports the reward as claimed.
            action = ""
            attention = False
    elif portal in {"available", "claimable"}:
        state = "available_not_claimed"
        label = "Available · not confirmed"
        detail = "The portal state was available, but no confirmed claim is recorded."
        action = "Review the exact Daily outcome; do not count it as claimed."
        attention = True
    elif portal == "not_checked":
        state = "not_checked"
        label = "Not checked"
        detail = "Daily was outside this account's scope in this run."
        action = ""
        attention = False
    elif _is_hard_failure(player):
        state = "not_checked"
        label = "Not checked · login/processing failed"
        detail = "No conclusive Daily portal state was captured."
        action = "Review the account's login/processing failure before treating the cycle as complete."
        attention = True
    else:
        state = "unknown"
        label = "Unknown · status not established"
        detail = "The run did not record a conclusive Daily portal status."
        action = "Review the run evidence; do not convert an unknown state into a successful claim."
        attention = True

    return {
        "state": state, "label": label, "detail": detail, "count": count,
        "attention_required": attention, "next_action": action,
    }


def _store_activity(
    player: dict[str, Any], *,
    history_store: Any = None,
    reset_at: Any = None,
) -> dict[str, Any]:
    count = _integer(_first_value(
        player, "store", "standard_store_claimed_this_run", default=0
    ))
    raw_unconfirmed = _first_value(
        player, "store_unconfirmed_indices", "standard_store_unconfirmed_indices", default=[]
    )
    unconfirmed = sorted({
        _integer(item) for item in (raw_unconfirmed or [])
        if _integer(item) > 0
    })
    raw_claimed = _first_value(
        player, "store_claimed_indices", "standard_store_claimed_indices", default=[]
    )
    claimed_indices = sorted({
        _integer(item) for item in (raw_claimed or [])
        if _integer(item) > 0
    })
    raw_states = _first_value(
        player, "store_portal_status", "standard_store_portal_status", default=[]
    )
    states = [_text(item).casefold() for item in (raw_states or [])]
    checked = _standard_rewards_checked(player)
    store_item_names = {1: "Gold Daily", 2: "Cash Daily", 3: "Luckyloon Daily"}
    store_item_states = []
    for index in range(1, 4):
        portal_state = states[index - 1] if index <= len(states) else "unknown"
        if not checked or portal_state == "not_checked":
            item_state = "not_checked"
        elif index in claimed_indices:
            item_state = "new_claim_confirmed"
        elif index in unconfirmed:
            item_state = "claim_unconfirmed"
        elif _portal_claimed(portal_state) and _history_claim_is_in_reset_cycle(
            (history_store.get(f"reward_{index}") if isinstance(history_store, dict) else None),
            reset_at,
        ):
            item_state = "claimed_by_bot_prior_cycle"
        elif _portal_claimed(portal_state):
            item_state = "already_claimed"
        elif portal_state in {"available", "claimable"}:
            item_state = "available"
        else:
            item_state = "unknown"
        store_item_states.append({
            "index": index,
            "name": store_item_names[index],
            "state": item_state,
            "portal_state": portal_state if checked else "not_checked",
        })
    if not checked:
        count = 0
        unconfirmed = []
        state = "not_checked"
        label = "Not checked"
        detail = "Standard Store rewards were outside this account's scope in this run."
        action = ""
        attention = False
    elif count and unconfirmed:
        item_note = (
            " · confirmed item(s) " + ", ".join(f"#{item}" for item in claimed_indices)
            if claimed_indices else ""
        )
        state = "retry_queued"
        label = f"{count} confirmed · retry queued"
        detail = (
            f"{count} standard Store reward(s) were confirmed by the portal after the bot action{item_note}. "
            "Unconfirmed Store item(s): " + ", ".join(f"#{item}" for item in unconfirmed) + "."
        )
        action = "Keep the listed Store item(s) on the existing saved-target recovery path; do not retry confirmed items."
        attention = True
    elif count:
        item_note = (
            " · confirmed item(s) " + ", ".join(f"#{item}" for item in claimed_indices)
            if claimed_indices else ""
        )
        state = "claimed_by_bot"
        label = f"Claimed by bot · {count}/3 confirmed"
        detail = f"{count} standard Store reward(s) confirmed by the portal after the bot action{item_note}."
        action = ""
        attention = False
    elif unconfirmed:
        state = "retry_queued"
        label = "Retry queued"
        detail = "Unconfirmed Store item(s): " + ", ".join(f"#{item}" for item in unconfirmed) + "."
        action = "Use only the existing saved-target recovery path for the listed Store item(s)."
        attention = True
    elif (
        store_item_states
        and all(
            item["state"] in {"new_claim_confirmed", "claimed_by_bot_prior_cycle", "not_checked"}
            for item in store_item_states
        )
        and any(item["state"] == "claimed_by_bot_prior_cycle" for item in store_item_states)
    ):
        state = "claimed_by_bot_prior_cycle"
        label = "Bot-confirmed earlier this cycle"
        detail = "The authoritative claim history confirms the checked Store item(s) earlier in the current reset cycle."
        action = ""
        attention = False
    elif states and all(_portal_claimed(item) for item in states):
        state = "portal_claimed"
        label = "Portal says claimed"
        detail = "The Store portal shows Claimed/cooldown; the portal does not identify the actor."
        action = "Do not credit these items as bot claims unless the authoritative claim history confirms this cycle."
        attention = False
    elif any(item == "not_checked" for item in states):
        state = "not_checked"
        label = "Not checked"
        detail = "Standard Store rewards were outside this account's scope in this run."
        action = ""
        attention = False
    elif any(item in {"available", "claimable"} for item in states):
        state = "available_not_claimed"
        label = "Available · not confirmed"
        detail = "At least one Store item was observed available without a confirmed claim."
        action = "Review the exact Store item state; do not count it as claimed."
        attention = True
    else:
        state = "unknown"
        label = "Unknown · status not established"
        detail = "No bot-confirmed Store claim or conclusive portal state was recorded."
        action = "Review the Store evidence before treating these rewards as complete."
        attention = True

    return {
        "state": state, "label": label, "detail": detail, "count": count,
        "claimed_indices": claimed_indices, "unconfirmed_indices": unconfirmed,
        "item_states": store_item_states,
        "attention_required": attention, "next_action": action,
    }


def _progression_reason(player: dict[str, Any]) -> str:
    outcome = _text(player.get("progression_last_outcome_category")).casefold()
    raw = _text(player.get("progression_last_reason") or player.get("progression_deferred_reason"))
    if outcome == "overlay_blocked" or "unknown_fullscreen_overlay" in raw.casefold():
        return "Blocked by an on-screen popup or overlay. The safety guard did not click through."
    if outcome == "empty_scan" or "no currently visible claimable reward" in raw.casefold():
        return (
            "No claimable reward card visible in the captured scan. An empty scan is not proof "
            "that the full reward inventory has no claimable reward."
        )
    if outcome == "incomplete_scan":
        return "The Progression inspection did not capture a complete, reliable reward rail."
    if outcome == "login_failed":
        return "The account could not authenticate for the Progression inspection."
    if outcome == "claim_unconfirmed":
        return "A Progression claim was attempted, but the portal did not confirm the same card as Delivered."
    if not raw:
        return ""
    # Popup details can include a large DOM snapshot. Never copy that into a report.
    raw = raw.split("popup_context=", 1)[0].split(";", 1)[0].strip().rstrip(" ,")
    if raw.endswith("("):
        raw = raw[:-1].rstrip()
    if "(" in raw and not raw.endswith(")"):
        raw = raw.split("(", 1)[0].strip()
    return raw[:180].rstrip()


def _grenade_activity(player: dict[str, Any]) -> dict[str, Any]:
    live = player.get("grenade_balance")
    carry = player.get("grenade_balance_carry_forward")
    live = live if isinstance(live, dict) else {}
    carry = carry if isinstance(carry, dict) else {}

    if live.get("current_count") is not None:
        count = _integer(live.get("current_count"))
        minimum = live.get("expected_minimum")
        milestone = live.get("next_milestone")
        remaining = live.get("remaining_to_next_milestone")
        status = _text(live.get("status") or "not_validated")
        freshness = "Fresh · captured in this run"
        observed_date = _text(live.get("last_observed_date"))
    elif carry.get("last_observed_count") is not None:
        count = _integer(carry.get("last_observed_count"))
        minimum_at_observation = carry.get("expected_minimum_at_observation")
        current_minimum = carry.get("expected_minimum_as_of")
        # The saved count is compared with the minimum that applied when it was
        # observed. A newer date minimum is shown separately and is not treated
        # as a fresh validation of the carried-forward count.
        minimum = (
            minimum_at_observation if minimum_at_observation is not None
            else current_minimum
        )
        milestone = carry.get("next_milestone_at_observation")
        remaining = carry.get("remaining_to_milestone_at_observation")
        status = _text(carry.get("status_at_observation") or "not_validated")
        observed_date = _text(carry.get("last_observed_date"))
        freshness = "Carried forward" + (f" · last observed {observed_date}" if observed_date else "")
    else:
        return {
            "available": False, "count": None, "minimum": None,
            "milestone": None, "remaining": None,
            "status": "not_captured", "freshness": "Not captured",
            "detail": "Grenade balance not captured.",
        }

    minimum_text = str(_integer(minimum)) if minimum is not None else "not available"
    milestone_text = str(_integer(milestone)) if milestone is not None else "not available"
    ratio_text = (
        f"{count} / {minimum_text} at observation"
        if freshness.startswith("Carried forward") and minimum is not None
        else f"{count} / {minimum_text} vs date minimum"
        if minimum is not None else "date minimum not available"
    )
    if remaining is None and milestone is not None:
        remaining = max(0, _integer(milestone) - count)
    remaining_text = f"{_integer(remaining)} to go" if remaining is not None else "remaining not available"
    status_labels = {
        "pass": (
            "Above date minimum" if minimum is not None and count > _integer(minimum)
            else "At date minimum" if minimum is not None
            else "Validated"
        ),
        "below_minimum": "Below date minimum",
        "counter_regressed": "Counter regressed",
        "pending_baseline": "Pending baseline",
        "status_not_retained": "Status not retained",
        "not_validated": "Not validated",
    }
    status_label = status_labels.get(status, status.replace("_", " ").title())
    if freshness.startswith("Carried forward"):
        current_minimum_text = (
            str(_integer(current_minimum)) if current_minimum is not None else "not available"
        )
        minimum_context = f"current date minimum {current_minimum_text}"
        if status == "pass":
            status_label = "validated at observation"
    else:
        minimum_context = f"date minimum {minimum_text}"
    detail = (
        f"{count} Grenades · {ratio_text} · {freshness} · {minimum_context} · "
        f"Next milestone {milestone_text} · {remaining_text} · {status_label}"
    )
    return {
        "available": True, "count": count, "minimum": minimum,
        "milestone": milestone, "remaining": remaining,
        "status": status, "freshness": freshness, "observed_date": observed_date,
        "detail": detail,
    }


def _progression_activity(player: dict[str, Any]) -> dict[str, Any]:
    count = _integer(_first_value(
        player, "progression", "progression_claimed_this_run", default=0
    ))
    deferred = bool(player.get("progression_deferred"))
    unconfirmed = bool(player.get("progression_unconfirmed"))
    mode = _text(player.get("processing_mode") or "full_claim").casefold()
    checked_value = player.get("progression_checked")
    # Only an explicit per-account flag supports a no-claim "checked" outcome.
    # Full-claim mode alone does not prove that Progression inspection completed.
    checked = checked_value is True
    reinspection_attempted = bool(player.get("progression_reinspection_attempted"))
    outcome = _text(player.get("progression_last_outcome_category")).casefold()
    reason = _progression_reason(player)
    slots_used = _integer(player.get("progression_inspection_slots_used"))
    attempts = _integer(player.get("progression_inspection_attempts"))
    same_count = _integer(player.get("progression_same_outcome_count"))
    manual_attention = bool(player.get("progression_manual_attention_required"))
    grenade = _grenade_activity(player)

    progression_in_scope = (
        mode != "promotional_only"
        and (
            checked_value is True or (mode == "full_claim" and count > 0)
            or deferred or unconfirmed
            or bool(player.get("progression_claim_attempted"))
            or reinspection_attempted
        )
    )
    if not progression_in_scope:
        count = 0

    milestone_wait = bool(
        deferred
        and outcome == "empty_scan"
        and grenade.get("available")
        and _text(grenade.get("freshness")).startswith("Fresh")
        and grenade.get("status") == "pass"
        and grenade.get("remaining") is not None
        and _integer(grenade.get("remaining")) > 0
    )
    blocked_outcome = bool(
        outcome == "overlay_blocked"
        or "popup/overlay" in reason.casefold()
        or "fullscreen_overlay" in reason.casefold()
        or "on-screen popup or overlay" in reason.casefold()
    )
    # Safe empty scans remain Pending Reinspection. A popup/overlay that blocks
    # inspection, an unexpected inspection exception, or the queue's explicit
    # manual-escalation flag require attention. The queue sets that durable flag
    # when safe inspection opportunities are exhausted. A valid below-milestone
    # wait overrides these flags because no claim action is available yet.
    inspection_exception = any(
        token in reason.casefold()
        for token in ("exception", "runtimeerror", "traceback", "inspection failed", "scan failed")
    )
    # The queue-owned manual_attention flag escalates repeated safe deferrals.
    # Only known processing failures, unconfirmed claims, and explicit inspection
    # exceptions are actionable before that durable flag is set.
    actionable_failure_outcome = outcome in {
        "login_failed", "processing_failed", "claim_unconfirmed"
    }
    escalated = bool(
        manual_attention
        or inspection_exception
        or actionable_failure_outcome
    )
    # A milestone wait is informational only when no durable hold or inspection
    # failure exists. The queue-owned manual-attention flag must never be hidden
    # by a fresh below-milestone balance.
    if escalated:
        milestone_wait = False

    if unconfirmed:
        state = "claim_unconfirmed"
        label = f"{count} confirmed · another claim unconfirmed" if count else "Claim attempted · portal confirmation missing"
        detail = reason or "The exact Progression reward was not confirmed as Delivered."
        action = "Keep the exact target pending; require the same card to show Delivered in the portal. Do not broaden the retry."
        attention = True
        pending = True
    elif deferred:
        if count and blocked_outcome:
            label = f"{count} confirmed · reinspection blocked by overlay"
        elif count:
            label = f"{count} confirmed · inspection still pending"
        elif milestone_wait:
            label = f"No claimable reward · { _integer(grenade.get('remaining')) } to next milestone"
        elif blocked_outcome:
            label = "Pending · blocked by overlay"
        elif outcome == "empty_scan" or "no currently visible claimable reward" in reason.casefold():
            label = "Pending · empty scan"
        else:
            label = "Pending inspection"
        state = "blocked" if blocked_outcome else "pending"
        detail_parts = (
            [f"Current balance is below the next milestone; { _integer(grenade.get('remaining')) } more Grenades required."]
            if milestone_wait else ([reason] if reason else [])
        )
        if blocked_outcome and not milestone_wait:
            detail_parts.insert(0, "Blocked by an on-screen popup or overlay.")
        if outcome and not milestone_wait:
            detail_parts.append(f"latest outcome: {outcome.replace('_', ' ')}")
        if same_count > 1 and not milestone_wait:
            detail_parts.append(f"same outcome {same_count}x")
        if attempts:
            detail_parts.append(f"{attempts} inspection attempts recorded")
        if slots_used:
            detail_parts.append(f"{slots_used}/{MAX_PROGRESS_INSPECTION_SLOTS} safe slots used this reset")
        if manual_attention and not milestone_wait:
            detail_parts.append("manual attention required")
        detail = " · ".join(detail_parts) or "Inspection is deferred; no claim is inferred."
        if milestone_wait:
            action = "No claim action is available before the next milestone. Reassess when the Grenade balance changes."
        elif slots_used >= MAX_PROGRESS_INSPECTION_SLOTS:
            if state == "blocked":
                action = (
                    f"Hold: all {MAX_PROGRESS_INSPECTION_SLOTS}/{MAX_PROGRESS_INSPECTION_SLOTS} safe inspection slots "
                    "are used this reset. Keep pending; do not bypass the unidentified overlay."
                )
            else:
                action = (
                    f"Hold: all {MAX_PROGRESS_INSPECTION_SLOTS}/{MAX_PROGRESS_INSPECTION_SLOTS} safe inspection slots "
                    "are used this reset; an empty scan is not proof that no reward exists."
                )
        elif state == "blocked":
            action = "Keep pending until the overlay is identified and safely dismissible. Do not click through."
        else:
            action = "Keep pending for another eligible safe inspection. An empty scan is not proof that no reward exists."
        if manual_attention and not milestone_wait:
            action = "Manual attention required. " + action
        elif escalated and not milestone_wait:
            action = "Action Required: inspection outcome needs review. " + action
        attention = bool(not milestone_wait and escalated)
        pending = True
    elif count:
        state = "confirmed"
        label = f"{count} Progression reward{'s' if count != 1 else ''} confirmed"
        detail = "Portal confirmed the reward(s) delivered."
        action = ""
        attention = False
        pending = False
    elif checked:
        state = "checked_no_reward"
        label = "Outcome recorded · no reward confirmed"
        detail = (
            "The Progression claim flow returned without a confirmed reward. "
            "This does not prove that the complete captured rail or portal inventory was scanned."
        )
        action = ""
        attention = False
        pending = False
    else:
        state = "not_checked"
        label = "Not checked"
        detail = (
            "A queued inspection is pending but was not attempted in this run."
            if deferred else "Progression was outside this account's scope in this run."
        )
        action = ""
        attention = False
        pending = False

    if grenade.get("available") and grenade.get("status") in {"below_minimum", "counter_regressed"}:
        attention = True
        if not action:
            action = "Review the Grenade balance discrepancy against its date minimum."

    confirmed_cards = []
    for item in player.get("progression_confirmed_cards", []) if isinstance(player.get("progression_confirmed_cards"), list) else []:
        if not isinstance(item, dict):
            continue
        card_text = _text(item.get("card_text"))[:1400]
        signature = _text(item.get("card_signature"))[:180]
        if not card_text and not signature:
            continue
        confirmed_cards.append({
            "cycle_key": _text(item.get("cycle_key")),
            "card_signature": signature,
            "card_text": card_text,
        })

    return {
        "state": state, "label": label, "detail": detail, "count": count,
        "confirmed_cards": confirmed_cards,
        "pending_inspection": pending, "attention_required": attention,
        "next_action": action, "grenades": grenade,
        "outcome": outcome, "slots_used": slots_used,
        "inspection_attempts": attempts, "same_outcome_count": same_count,
        "manual_attention_required": manual_attention,
        "reinspection_attempted": reinspection_attempted,
        "milestone_wait": milestone_wait,
        "blocked_outcome": blocked_outcome,
        "escalated": escalated,
    }


_NEW_YEAR_EVENT_ID = re.compile(r"^new-year-(20\d{2})$", re.IGNORECASE)
_NEW_YEAR_EVENT_NAME = re.compile(r"^new year (20\d{2})$", re.IGNORECASE)
# The owner confirmed that day 8 was 11-Dec-2026, establishing this cycle's
# start date as 04-Dec-2026. Future cycles must supply their own evidence.
_OWNER_VERIFIED_EVENT_START_DATES = {"new-year-2027": "2026-12-04"}
# The cross-surface shared-claim relationship is confirmed for this cycle only.
_OWNER_VERIFIED_DAILY_SNOWFLAKE_CYCLES = {"new-year-2027"}


def _owner_verified_new_year_context(player: dict[str, Any]) -> dict[str, str]:
    """Normalize the owner-confirmed New Year page identity for this account."""
    context = player.get("temporary_event_context")
    if not isinstance(context, dict):
        return {}
    if _text(context.get("status")).casefold() != "observed":
        return {}
    if not _text(context.get("source")).casefold().startswith("portal_"):
        return {}
    if not _text(context.get("observed_at")):
        return {}
    name = _text(context.get("event_name"))
    raw_id = _text(context.get("event_id") or context.get("event_path"))
    event_id = raw_id.strip("/").split("/")[-1].casefold()
    name_match = _NEW_YEAR_EVENT_NAME.fullmatch(name.casefold())
    id_match = _NEW_YEAR_EVENT_ID.fullmatch(event_id)
    if not name_match or not id_match or name_match.group(1) != id_match.group(1):
        return {}
    return {
        "event_id": event_id,
        "event_name": name,
        "event_year": id_match.group(1),
        "event_start_at": _OWNER_VERIFIED_EVENT_START_DATES.get(event_id, ""),
        "time_remaining": _text(context.get("time_remaining")),
        "observed_at": _text(context.get("observed_at")),
    }


def _is_owner_linked_daily_snowflake(item: Any, context: dict[str, str]) -> bool:
    """Only the exact free Daily Snowflake card is linked to a New Year cycle."""
    row = item if isinstance(item, dict) else {}
    title = _text(row.get("title") or row.get("reward_name") or row.get("name"))
    return (
        bool(context)
        and context.get("event_id") in _OWNER_VERIFIED_DAILY_SNOWFLAKE_CYCLES
        and title.casefold() == "daily snowflake"
    )


def _estimated_event_end_at(observed_at: str, time_remaining: str) -> str:
    """Return an explicitly approximate end timestamp from the portal countdown."""
    match = re.fullmatch(
        r"\s*(\d+)\s*d(?:ays?)?\s*(\d+)\s*h(?:ours?)?(?:\s*(\d+)\s*m(?:in(?:utes?)?)?)?\s*",
        _text(time_remaining),
        re.IGNORECASE,
    )
    if not match:
        return ""
    try:
        observed = datetime.fromisoformat(str(observed_at).replace("Z", "+00:00"))
        if observed.tzinfo is None:
            return ""
        return (
            observed + timedelta(
                days=int(match.group(1)),
                hours=int(match.group(2)),
                minutes=int(match.group(3) or 0),
            )
        ).isoformat(timespec="minutes")
    except (TypeError, ValueError, OverflowError):
        return ""


def _temporary_reward_observations(player: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize verified temporary rewards, including the owner-confirmed shared claim surface.

    The owner confirmed that the exact Daily Snowflake free card on Store and the
    New Year event page is one shared claim record. Other Store cards are not linked
    merely because a New Year page is visible. This function is report-only.
    """
    supplied = player.get("temporary_rewards")
    raw = list(supplied) if isinstance(supplied, list) else []
    promotions = player.get("promotion_summary_observations")
    promotions = promotions if isinstance(promotions, list) else []
    owner_context = _owner_verified_new_year_context(player)

    for promo in promotions:
        if not isinstance(promo, dict):
            continue
        if (
            player.get("promotion_scan_completed") is True
            and _is_owner_linked_daily_snowflake(promo, owner_context)
        ):
            observed_at = (
                _text(promo.get("observed_at"))
                or _text(player.get("promotion_scan_completed_at_ist"))
                or owner_context["observed_at"]
            )
            promotion_key = _text(
                promo.get("key") or promo.get("reward_id") or promo.get("campaign_id")
            )
            if not observed_at:
                continue
            # Canonical event/reward identity is cycle-specific (route slug) and
            # reward-specific. It is not derived from the wallet balance.
            event_id = owner_context["event_id"]
            reward_id = "daily-snowflake"
            if any(
                isinstance(existing, dict)
                and _text(existing.get("event_id")) == event_id
                and _text(existing.get("reward_id")) == reward_id
                for existing in raw
            ):
                continue
            raw.append({
                "event_id": event_id,
                "event_name": owner_context["event_name"],
                "reward_id": reward_id,
                "reward_name": "Daily Snowflake",
                "status": _text(promo.get("status") or "unknown"),
                "source": "portal_dom_store_promotion_owner_confirmed",
                "observed_at": observed_at,
                "event_start_at": owner_context.get("event_start_at") or "",
                "event_period": (
                    "Start date inferred from owner-confirmed day 8: 04-Dec-2026"
                    if owner_context.get("event_start_at") else ""
                ),
                "time_remaining": owner_context.get("time_remaining") or "",
                "event_end_estimate_at": _estimated_event_end_at(
                    owner_context["observed_at"], owner_context.get("time_remaining", "")
                ),
                "event_end_estimate_precision": (
                    "minute" if re.search(r"\b\d+\s*m\b", owner_context.get("time_remaining", ""), re.IGNORECASE)
                    else "hour"
                ) if owner_context.get("time_remaining") else "",
                "reward_quantity": 1,
                "reward_unit": "Snowflakes",
                "linkage_basis": "owner_confirmed_shared_claim_state_on_store_and_event_page",
                "source_promotion_identity": "promotion:" + (
                    promotion_key or _text(promo.get("title")).casefold()
                ),
            })
            continue

        # Preserve explicit event/reward metadata supplied by other portal adapters.
        explicit_identity = all(
            _text(promo.get(key))
            for key in ("event_id", "event_name")
        ) and bool(_text(promo.get("key") or promo.get("reward_id") or promo.get("campaign_id")))
        explicit_event = any(_text(promo.get(key)) for key in (
            "event_period", "event_start_at", "event_end_at",
            "expires_at", "available_until",
        )) or any(
            promo.get(key) is True
            for key in ("is_temporary", "temporary", "is_event_reward")
        )
        if explicit_identity and explicit_event:
            observed_at = (
                _text(player.get("promotion_scan_completed_at_ist"))
                or _text(promo.get("observed_at"))
            )
            raw.append({
                "event_id": _text(promo.get("event_id")),
                "event_name": _text(promo.get("event_name")),
                "reward_id": _text(promo.get("reward_id") or promo.get("key") or promo.get("campaign_id")),
                "reward_name": _text(promo.get("title") or promo.get("reward_name")),
                "status": _text(promo.get("status") or "unknown"),
                "source": "portal_dom_store_promotion",
                "observed_at": observed_at,
                "event_period": _text(promo.get("event_period")),
                "event_start_at": _text(promo.get("event_start_at")),
                "event_end_at": _text(promo.get("event_end_at")),
                "reward_quantity": promo.get("reward_quantity"),
                "reward_unit": _text(promo.get("reward_unit")),
            })

    observations: list[dict[str, Any]] = []
    allowed_statuses = {
        "claimed_this_run", "portal_claimed", "already_claimed",
        "available", "claimable", "unavailable",
        "claim_unconfirmed", "click_failed", "popup_blocked",
    }
    for item in raw:
        if not isinstance(item, dict):
            continue
        event_name = _text(item.get("event_name") or item.get("event"))
        event_id = _text(item.get("event_id"))
        reward_name = _text(item.get("reward_name") or item.get("title"))
        reward_id = _text(item.get("reward_id"))
        source = _text(item.get("source")).casefold()
        observed_at = _text(item.get("observed_at"))
        # Stable event and reward identity are required. A year-bearing
        # navigation label alone does not establish reward attribution.
        if not all((event_id, event_name, reward_id, reward_name, observed_at)) or not source.startswith("portal_"):
            continue
        status = _text(item.get("status") or "unknown").casefold()
        if status not in allowed_statuses:
            status = "unknown"
        period = _text(item.get("event_period") or item.get("period_label"))
        start_at = _text(item.get("event_start_at") or item.get("start_at"))
        end_at = _text(item.get("event_end_at") or item.get("end_at"))
        raw_quantity = item.get("reward_quantity", item.get("quantity", item.get("amount")))
        if isinstance(raw_quantity, bool):
            reward_quantity = None
        elif isinstance(raw_quantity, int):
            reward_quantity = raw_quantity if raw_quantity >= 0 else None
        elif isinstance(raw_quantity, str) and re.fullmatch(r"\d+", raw_quantity.strip()):
            reward_quantity = int(raw_quantity.strip())
        else:
            reward_quantity = None
        reward_unit = _text(
            item.get("reward_unit")
            or item.get("currency_name")
            or item.get("currency")
            or item.get("unit")
        )
        if not period and (start_at or end_at):
            period = f"{start_at or 'Start not supplied'} – {end_at or 'End not supplied'}"
        observations.append({
            "event_id": event_id,
            "event_name": event_name,
            "reward_id": reward_id,
            "reward_name": reward_name,
            "status": status,
            "source": source,
            "observed_at": observed_at,
            "event_period": period,
            "event_start_at": start_at,
            "event_end_at": end_at,
            "reward_quantity": reward_quantity,
            "reward_unit": reward_unit,
            "time_remaining": _text(item.get("time_remaining")),
            "event_end_estimate_at": _text(item.get("event_end_estimate_at")),
            "event_end_estimate_precision": _text(item.get("event_end_estimate_precision")),
            "linkage_basis": _text(item.get("linkage_basis")),
            "source_promotion_identity": _text(item.get("source_promotion_identity")),
        })
    return observations


def _snowflake_balance(player: dict[str, Any]) -> dict[str, Any]:
    """Accept only a timestamped, direct portal read; never derive a balance."""
    raw = player.get("snowflake_balance")
    if not isinstance(raw, dict):
        return {"state": "not_checked", "count": None, "observed_at": ""}

    source = _text(raw.get("source")).casefold()
    observed_at = _text(raw.get("observed_at"))
    status = _text(raw.get("status")).casefold()
    value = raw.get("value", raw.get("current_count", raw.get("count")))

    # The source must explicitly identify a portal DOM/API observation. This
    # rejects claim-count arithmetic and other locally calculated estimates.
    valid_source = source.startswith("portal_")
    valid_status = status in {"observed", "read", "portal_confirmed"}
    if isinstance(value, bool):
        parsed = None
    elif isinstance(value, int):
        parsed = value if value >= 0 else None
    elif isinstance(value, str):
        normalized = value.strip()
        if re.fullmatch(r"\d{1,3}(?:,\d{3})+", normalized):
            normalized = normalized.replace(",", "")
        parsed = int(normalized) if re.fullmatch(r"\d+", normalized) else None
    else:
        parsed = None

    reason = _text(raw.get("reason"))[:120]
    if not (valid_source and valid_status and observed_at and parsed is not None):
        return {
            "state": "unavailable", "count": None, "observed_at": observed_at,
            "source": source, "reason": reason or "portal_balance_observation_unavailable",
        }
    return {
        "state": "observed", "count": parsed, "observed_at": observed_at,
        "source": source, "reason": "",
    }


def _temporary_rewards_summary(rows: list[dict[str, Any]]) -> dict[str, str]:
    """Group temporary reward observations by event and reward identity."""
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    scanned_accounts: set[str] = set()
    status_keys = ("claimed", "already_claimed", "available", "unavailable", "pending", "unknown")

    for row in rows:
        account = _text(row.get("account")) or "Unknown player"
        if row.get("temporary_reward_scan_completed") is True:
            scanned_accounts.add(account)
        observations = row.get("temporary_rewards")
        if not isinstance(observations, list):
            continue
        if observations:
            scanned_accounts.add(account)
        for item in observations:
            if not isinstance(item, dict) or _is_excluded_first_purchaser_pack(item):
                continue
            event_name = _text(item.get("event_name"))
            reward_name = _text(item.get("reward_name"))
            if not event_name or not reward_name:
                continue
            event_id = _text(item.get("event_id")) or event_name.casefold()
            reward_id = _text(item.get("reward_id")) or reward_name.casefold()
            key = (event_id, reward_id)
            group = groups.setdefault(key, {
                "event_name": event_name,
                "reward_name": reward_name,
                "accounts": set(),
                "statuses": {name: set() for name in status_keys},
                "periods": set(),
                "awards": set(),
                "time_remaining": set(),
                "estimated_end_at": set(),
                "estimated_end_precision": set(),
            })
            group["accounts"].add(account)
            status = _text(item.get("status") or "unknown").casefold()
            status_key = {
                "claimed_this_run": "claimed",
                "portal_claimed": "already_claimed",
                "already_claimed": "already_claimed",
                "available": "available",
                "claimable": "available",
                "unavailable": "unavailable",
                "claim_unconfirmed": "pending",
                "click_failed": "pending",
                "popup_blocked": "pending",
            }.get(status, "unknown")
            group["statuses"][status_key].add(account)
            period = _text(item.get("event_period"))
            if period:
                group["periods"].add(period)
            quantity = item.get("reward_quantity")
            unit = _text(item.get("reward_unit"))
            if isinstance(quantity, int) and not isinstance(quantity, bool) and unit:
                group["awards"].add(f"{quantity:,} {unit}")
            remaining = _text(item.get("time_remaining"))
            if remaining:
                group["time_remaining"].add(remaining)
            estimated_end = _text(item.get("event_end_estimate_at"))
            if estimated_end:
                group["estimated_end_at"].add(estimated_end)
            estimate_precision = _text(item.get("event_end_estimate_precision"))
            if estimate_precision:
                group["estimated_end_precision"].add(estimate_precision)

    if not groups and not scanned_accounts:
        return {"value": "Not checked", "detail": ""}

    event_ids = {
        key[0] for key in groups
        if key[0] != "event-context-unavailable"
    }
    confirmed = sum(len(group["statuses"]["claimed"]) for group in groups.values())
    event_label = f"{len(event_ids)} verified event(s)"
    if groups and not event_ids:
        event_label += " · event context unavailable"
    value = (
        f"{event_label} · {len(groups)} temporary reward(s) · "
        f"{confirmed} confirmed claim(s) · {len(scanned_accounts)} account(s) scanned"
    )

    details = []
    for group in sorted(groups.values(), key=lambda item: (
        item["event_name"].casefold(), item["reward_name"].casefold()
    )):
        statuses = group["statuses"]
        parts = []
        for key, label in (
            ("claimed", "claimed this run"),
            ("already_claimed", "already claimed"),
            ("available", "available"),
            ("unavailable", "unavailable"),
            ("pending", "pending confirmation"),
            ("unknown", "status unknown"),
        ):
            if statuses[key]:
                parts.append(f"{len(statuses[key])} {label}")
        outcome = ", ".join(parts) if parts else "no outcome recorded"
        period = (
            next(iter(group["periods"])) if len(group["periods"]) == 1
            else "Event period varies across observations" if len(group["periods"]) > 1
            else "Event period not verified"
        )
        line = f"{group['event_name']} — {group['reward_name']}: {outcome} · Event period: {period}"
        if len(group["awards"]) == 1:
            line += f" · Award per claim: {next(iter(group['awards']))}"
        elif len(group["awards"]) > 1:
            line += " · Award per claim: varies across observations"
        if group["time_remaining"]:
            remaining = (
                next(iter(group["time_remaining"])) if len(group["time_remaining"]) == 1
                else "varies across observations"
            )
            line += f" · Time remaining: {remaining}"
        if group["estimated_end_at"]:
            estimated = (
                next(iter(group["estimated_end_at"])) if len(group["estimated_end_at"]) == 1
                else "varies across observations"
            )
            precision = (
                next(iter(group["estimated_end_precision"]))
                if len(group["estimated_end_precision"]) == 1 else "unknown"
            )
            line += f" · Approximate end ({precision}-level, countdown-derived): {estimated}"
        details.append(line)

    return {"value": value, "detail": "\n".join(details)}


def _temporary_event_context_summary(
    rows: list[dict[str, Any]],
    *,
    linked_event_ids: set[str] | None = None,
) -> dict[str, str]:
    """Return active campaign metadata for nesting inside Temporary Rewards."""
    linked_ids = linked_event_ids if isinstance(linked_event_ids, set) else set()
    contexts: dict[tuple[str, str], dict[str, Any]] = {}
    unavailable: list[str] = []
    for row in rows:
        account = _text(row.get("account")) or "Unknown player"
        context = row.get("temporary_event_context")
        if not isinstance(context, dict):
            continue
        if (
            _text(context.get("status")).casefold() == "observed"
            and _text(context.get("source")).casefold().startswith("portal_")
            and _text(context.get("event_name"))
            and _text(context.get("event_id"))
            and _text(context.get("observed_at"))
        ):
            key = (_text(context.get("event_id")), _text(context.get("event_name")))
            group = contexts.setdefault(key, {"accounts": set(), "remaining": set()})
            group["accounts"].add(account)
            if _text(context.get("time_remaining")):
                group["remaining"].add(_text(context.get("time_remaining")))
        elif _text(context.get("status")).casefold() == "unavailable":
            unavailable.append(account)
    if not contexts:
        # An unavailable/ambiguous navigation read is not a campaign identity.
        # Keep Temporary Rewards Not checked rather than inventing a campaign,
        # but retain the unavailable observation in the same category's detail.
        detail = ""
        if unavailable:
            detail = (
                f"Campaign context unavailable for {len(set(unavailable))} account(s): "
                + ", ".join(sorted(set(unavailable), key=str.casefold))
            )
        return {"value": "Not checked", "detail": detail}

    details = []
    for (event_id, event_name), group in sorted(contexts.items()):
        remaining = group["remaining"]
        remaining_text = (
            next(iter(remaining)) if len(remaining) == 1
            else "varies across accounts" if remaining
            else "not verified"
        )
        owner_confirmed_link = any(
            isinstance(item, dict)
            and _text(item.get("event_id")) == event_id
            and _text(item.get("linkage_basis")) == "owner_confirmed_shared_claim_state_on_store_and_event_page"
            for row in rows
            for item in (row.get("temporary_rewards") if isinstance(row.get("temporary_rewards"), list) else [])
        )
        linkage = (
            "owner-confirmed shared claim link"
            if owner_confirmed_link else
            "matches a linked portal reward identity"
            if event_id in linked_ids else "reward linkage not established"
        )
        details.append(
            f"Campaign: {event_name} · event page detected for {len(group['accounts'])} account(s) "
            f"· navigation timer: {remaining_text} · {linkage}"
        )
    if unavailable:
        details.append(
            f"Campaign context unavailable for {len(set(unavailable))} account(s): "
            + ", ".join(sorted(set(unavailable), key=str.casefold))
        )

    names = sorted({name for _event_id, name in contexts}, key=str.casefold)
    if len(names) == 1:
        value = f"Campaign: {names[0]}"
    elif names:
        value = "Campaigns: " + ", ".join(names)
    else:
        value = "Campaign context unavailable"
    if contexts:
        observed_accounts = len(set().union(*(group["accounts"] for group in contexts.values())))
        value += f" · page context on {observed_accounts} account(s)"
    if unavailable:
        value += f" · context unavailable for {len(set(unavailable))} account(s)"
    return {"value": value, "detail": "\n".join(details)}



def _snowflake_balance_summary(rows: list[dict[str, Any]]) -> dict[str, str]:
    """Group direct portal Snowflake readings; unreadable values are never zero."""
    groups: dict[int, list[str]] = {}
    unavailable: list[str] = []
    not_checked: list[str] = []
    observed_at: list[str] = []

    for row in rows:
        account = _text(row.get("account")) or "Unknown player"
        balance = row.get("snowflake_balance")
        balance = balance if isinstance(balance, dict) else {"state": "not_checked"}
        state = _text(balance.get("state")).casefold()
        if state == "observed" and isinstance(balance.get("count"), int) and not isinstance(balance.get("count"), bool):
            groups.setdefault(balance["count"], []).append(account)
            if _text(balance.get("observed_at")):
                observed_at.append(_text(balance.get("observed_at")))
        elif state == "unavailable":
            unavailable.append(account)
        else:
            not_checked.append(account)

    observed_count = sum(len(accounts) for accounts in groups.values())
    if observed_count == 0 and not unavailable:
        return {"value": "Not checked", "detail": ""}

    value = (
        f"{observed_count} account(s) read · {len(groups)} balance group(s) · "
        f"{len(unavailable)} unavailable · {len(not_checked)} not checked"
    )
    details = []
    for count in sorted(groups, reverse=True):
        accounts = sorted(set(groups[count]), key=str.casefold)
        details.append(
            f"{count:,} Snowflakes — {len(accounts)} account(s): " + ", ".join(accounts)
        )
    if unavailable:
        details.append(
            f"Unreadable — {len(unavailable)} account(s): "
            + ", ".join(sorted(set(unavailable), key=str.casefold))
            + " (not treated as zero)"
        )
    if not_checked:
        details.append(
            f"Not checked — {len(not_checked)} account(s): "
            + ", ".join(sorted(set(not_checked), key=str.casefold))
        )
    if observed_at:
        details.append(f"Latest portal observation: {max(observed_at)}")
    return {"value": value, "detail": "\n".join(details)}



def _loyalty_profile_activity(player: dict[str, Any]) -> dict[str, Any]:
    """Normalize read-only LP/cycle evidence; do not mix LP with RP or Snowflakes."""
    mode = _text(player.get("processing_mode") or "full_claim").casefold()
    if mode not in {"full_claim", "backup_reconciliation"} or _is_hard_failure(player):
        return {"status": "not_checked", "lp_balance_status": "not_checked", "tiers": []}
    if player.get("has_loyalty") is False:
        return {"status": "not_enrolled", "lp_balance_status": "not_enrolled", "tiers": []}
    program = player.get("loyalty_program")
    if not isinstance(program, dict):
        return {"status": "unavailable", "lp_balance_status": "unavailable", "tiers": []}
    snapshot = program.get("snapshot")
    if not isinstance(snapshot, dict) or _text(snapshot.get("status")).casefold() != "observed":
        return {"status": "unavailable", "lp_balance_status": "unavailable", "tiers": []}
    balance = snapshot.get("lp_balance") if isinstance(snapshot.get("lp_balance"), dict) else {}
    raw_value = balance.get("value")
    valid = (
        _text(balance.get("status")).casefold() == "observed"
        and isinstance(raw_value, int) and not isinstance(raw_value, bool) and raw_value >= 0
    )
    tiers = []
    raw_tiers = snapshot.get("tiers")
    for tier in raw_tiers if isinstance(raw_tiers, list) else []:
        if not isinstance(tier, dict):
            continue
        threshold = tier.get("threshold")
        state = _text(tier.get("status")).casefold()
        tiers.append({
            "tier_key": _text(tier.get("tier_key"))[:160],
            "identity_unique": tier.get("identity_unique") is True,
            "tier_name": _text(tier.get("tier_name"))[:80] or "Unknown tier",
            "threshold": threshold if isinstance(threshold, int) and not isinstance(threshold, bool) and threshold >= 0 else None,
            "status": state if state in {"delivered", "cooldown", "claimable", "locked", "unknown", "no_visible_action"} else "unknown",
        })
    confirmed_tiers_this_run = []
    raw_confirmed_tiers = program.get("confirmed_tiers_this_run")
    for item in raw_confirmed_tiers if isinstance(raw_confirmed_tiers, list) else []:
        if not isinstance(item, dict):
            continue
        tier_key = _text(item.get("tier_key"))
        tier_name = _text(item.get("tier_name"))
        cycle = _text(item.get("cycle_key")) or _text(snapshot.get("cycle_key"))
        if not tier_key or not tier_name or not cycle or _text(item.get("verification")).casefold() != "delivered":
            continue
        threshold = item.get("threshold")
        confirmed_tiers_this_run.append({
            "cycle_key": cycle,
            "tier_key": tier_key,
            "tier_name": tier_name,
            "threshold": threshold if isinstance(threshold, int) and not isinstance(threshold, bool) and threshold >= 0 else None,
            "verification": "delivered",
        })
    return {
        "status": "observed",
        "lp_balance_status": "observed" if valid else "unavailable",
        "lp_balance": raw_value if valid else None,
        "current_level": _text(snapshot.get("current_level"))[:80],
        "next_level_threshold": (
            balance.get("next_level_threshold")
            if isinstance(balance.get("next_level_threshold"), int)
            and not isinstance(balance.get("next_level_threshold"), bool)
            and balance.get("next_level_threshold") >= 0 else None
        ),
        "program_title": _text(snapshot.get("program_title"))[:120] or "Loyalty Program",
        "ends_in_text": _text(snapshot.get("ends_in_text"))[:80],
        "observed_at": _text(snapshot.get("observed_at"))[:50],
        "cycle_identity_available": bool(_text(snapshot.get("cycle_key"))),
        "cycle_key": _text(snapshot.get("cycle_key"))[:120],
        "tiers": tiers,
        "confirmed_tiers_this_run": confirmed_tiers_this_run,
    }


def _loyalty_profile_summary(rows: list[dict[str, Any]]) -> dict[str, str]:
    """Compact summary of LP balance, observed cycle countdown and visible tier states."""
    observed = [r for r in rows if _text((r.get("loyalty_profile") or {}).get("status")) == "observed"]
    unavailable = [r for r in rows if _text((r.get("loyalty_profile") or {}).get("status")) == "unavailable"]
    not_checked = [r for r in rows if _text((r.get("loyalty_profile") or {}).get("status")) == "not_checked"]
    not_enrolled = [r for r in rows if _text((r.get("loyalty_profile") or {}).get("status")) == "not_enrolled"]
    balances: dict[tuple[Any, ...], list[str]] = {}
    cycles: dict[tuple[str, str], dict[str, Any]] = {}
    tiers: dict[tuple[str, int | None, str], int] = {}
    for row in observed:
        profile = row.get("loyalty_profile") if isinstance(row.get("loyalty_profile"), dict) else {}
        account = _text(row.get("account")) or "Unknown account"
        if profile.get("lp_balance_status") == "observed":
            key = (profile.get("lp_balance"), _text(profile.get("current_level")), profile.get("next_level_threshold"))
            balances.setdefault(key, []).append(account)
        countdown = _text(profile.get("ends_in_text"))
        if countdown:
            key = (_text(profile.get("program_title")) or "Loyalty Program", countdown)
            item = cycles.setdefault(key, {"accounts": 0, "latest": ""})
            item["accounts"] += 1
            stamp = _text(profile.get("observed_at"))
            if stamp > item["latest"]:
                item["latest"] = stamp
        seen = set()
        for tier in profile.get("tiers", []) if isinstance(profile.get("tiers"), list) else []:
            name = _text(tier.get("tier_name")) or "Unknown tier"
            threshold = tier.get("threshold") if isinstance(tier.get("threshold"), int) else None
            state = _text(tier.get("status")).casefold() or "unknown"
            key = (name, threshold, state)
            if key not in seen:
                tiers[key] = tiers.get(key, 0) + 1
                seen.add(key)
    details = []
    for (balance, level, next_threshold), accounts in sorted(
        balances.items(), key=lambda item: (-len(set(item[1])), item[0][0], item[0][1].casefold())
    )[:8]:
        names = sorted(set(accounts), key=str.casefold)
        label = f"{balance:,} LP" + (f" · {level}" if level else "")
        if next_threshold is not None:
            label += f" · next {next_threshold:,} LP"
        line = f"{label} — {len(names)} account(s)"
        if len(names) <= 2:
            line += " (" + ", ".join(names) + ")"
        details.append(line)
    for (title, countdown), item in sorted(cycles.items()):
        line = f"{title} cycle: {countdown} · {item['accounts']} account(s)"
        if item["latest"]:
            line += f" · observed {item['latest']}"
        details.append(line)
    ordered_tiers = sorted(tiers.items(), key=lambda item: (-item[1], item[0][0].casefold(), item[0][2]))
    if ordered_tiers:
        state_labels = {
            "delivered": "Delivered", "cooldown": "Cooldown",
            "claimable": "Claimable", "locked": "Locked",
            "unknown": "Unknown", "no_visible_action": "No visible action",
        }
        states = [
            f"{name}" + (f" ({threshold:,} LP)" if threshold is not None else "")
            + f": {state_labels.get(state, state.replace('_', ' ').title())} — {count} account(s)"
            for (name, threshold, state), count in ordered_tiers[:12]
        ]
        details.append("Visible tier-card states only: " + "; ".join(states))
        if len(ordered_tiers) > 12:
            details.append(f"+ {len(ordered_tiers) - 12} additional visible tier-state group(s)")
    lp_missing = [
        _text(r.get("account")) or "Unknown account" for r in observed
        if _text((r.get("loyalty_profile") or {}).get("lp_balance_status")) != "observed"
    ]
    if lp_missing:
        details.append("LP balance unavailable (not treated as zero): " + ", ".join(sorted(set(lp_missing), key=str.casefold)))
    if unavailable:
        details.append("Loyalty page unavailable: " + ", ".join(sorted({_text(r.get("account")) or "Unknown account" for r in unavailable}, key=str.casefold)))
    if not_checked:
        details.append(f"{len(not_checked)} account(s) not checked for Loyalty in this run")
    if not_enrolled:
        details.append(f"{len(not_enrolled)} account(s) explicitly not enrolled")
    if any(not (r.get("loyalty_profile") or {}).get("cycle_identity_available") for r in observed):
        details.append("Programme cycle identity unavailable for one or more observations; tier claims are held rather than assigned to an unknown cycle")
    return {
        "value": f"{len(observed)} profile(s) observed · {len(unavailable)} unavailable · {len(not_checked)} not checked · {len(not_enrolled)} not enrolled",
        "detail": "\n".join(details),
    }


def _other_activity(player: dict[str, Any]) -> dict[str, Any]:
    mode = _text(player.get("processing_mode") or "full_claim").casefold()
    hard_failure = _is_hard_failure(player)
    loyalty_count = _integer(_first_value(player, "loyalty", "loyalty_claimed_this_run", default=0))
    has_loyalty = player.get("has_loyalty")
    loyalty_program_result = player.get("loyalty_program")
    loyalty_program_result = loyalty_program_result if isinstance(loyalty_program_result, dict) else {}
    loyalty_status = _text(loyalty_program_result.get("status")).casefold()
    loyalty_snapshot = loyalty_program_result.get("snapshot")
    loyalty_snapshot = loyalty_snapshot if isinstance(loyalty_snapshot, dict) else {}
    loyalty_tiers = loyalty_snapshot.get("tiers")
    loyalty_tiers = loyalty_tiers if isinstance(loyalty_tiers, list) else []
    unresolved_loyalty_tiers = [
        item for item in loyalty_tiers
        if isinstance(item, dict)
        and _text(item.get("status")).casefold()
            in {"unknown", "no_visible_action", "cooldown", "claimable"}
    ]
    loyalty_tier_observation_incomplete = bool(unresolved_loyalty_tiers)
    loyalty_claim_pending = bool(
        loyalty_program_result.get("unconfirmed_tiers")
        or player.get("loyalty_unconfirmed")
        or loyalty_status in {"click_failed", "claim_unconfirmed"}
    )
    loyalty_inspection_incomplete = bool(
        player.get("loyalty_inspection_incomplete")
        or loyalty_status in {
            "blocked", "unavailable", "inspection_incomplete", "error", "claim_limit_reached",
        }
    )
    loyalty_attention = (
        loyalty_claim_pending or loyalty_inspection_incomplete
        or loyalty_tier_observation_incomplete
    )
    loyalty_verification_incomplete = bool(
        loyalty_tier_observation_incomplete
        and not loyalty_claim_pending
        and not loyalty_inspection_incomplete
    )
    if loyalty_count:
        loyalty = f"{loyalty_count} confirmed by the portal"
    elif mode not in {"full_claim", "backup_reconciliation"} or hard_failure:
        loyalty = "Not checked"
    elif has_loyalty is False:
        loyalty = "Not enrolled"
    else:
        loyalty = "Checked · no claim confirmed"
    loyalty_next_action = ""
    if loyalty_claim_pending:
        loyalty += " · Claim attempted; same-tier Delivered confirmation is pending"
        loyalty_next_action = (
            "Review the Loyalty tier claim attempt; count it only after the same tier is "
            "observed as Delivered."
        )
    elif loyalty_tier_observation_incomplete:
        loyalty_next_action = (
            f"{len(unresolved_loyalty_tiers)} Loyalty tier state(s) are not terminal. "
            "Unknown, No Visible Action, Cooldown and Claimable are not evidence of "
            "Locked or Delivered; review the tier evidence. Report-only; no claim retry scheduled."
        )
    elif loyalty_inspection_incomplete:
        if loyalty_status == "inspection_incomplete":
            loyalty += " · Loyalty Program inspection incomplete; unclassified tier cards were not clicked"
            loyalty_next_action = (
                "Review the Loyalty Program tier labels/inspection evidence; unclassified cards "
                "were left untouched and no claim was inferred."
            )
        elif loyalty_status == "claim_limit_reached":
            loyalty += " · Per-visit claim limit reached; remaining tiers were not inspected"
            loyalty_next_action = (
                "Review the remaining Loyalty tiers in a later controlled inspection; "
                "the per-visit claim limit was reached."
            )
        elif loyalty_status == "error":
            loyalty += " · Loyalty inspection error; review the run log"
            loyalty_next_action = "Review the Loyalty Program inspection error in the workflow log."
        else:
            loyalty += " · Loyalty inspection unavailable or blocked"
            loyalty_next_action = (
                "Review the Loyalty Program page/overlay availability; do not infer a claim "
                "from an unavailable snapshot."
            )

    raw_promotions = player.get("promotions_observed")
    raw_promotions = raw_promotions if isinstance(raw_promotions, list) else []
    owner_event_context = _owner_verified_new_year_context(player)
    if isinstance(player.get("reportable_promotions"), list):
        promotions = [
            item for item in player["reportable_promotions"]
            if isinstance(item, dict)
            and not _is_excluded_first_purchaser_pack(item)
            and not _is_owner_linked_daily_snowflake(item, owner_event_context)
        ]
    else:
        # Without the production reportability annotation, fail closed: only the
        # generic blocker with no offer identity/details may enter user-facing output.
        promotions = [
            item for item in raw_promotions
            if isinstance(item, dict)
            and not _is_excluded_first_purchaser_pack(item)
            and not _is_owner_linked_daily_snowflake(item, owner_event_context)
            and _text(item.get("status")).casefold() == "popup_blocked"
            and (
                _text(item.get("key")) == "store-popup-blocked"
                or (not _text(item.get("card_text")) and not _text(item.get("button_text")))
            )
        ]
    promo_scanned = bool(player.get("promotion_scan_completed"))
    report_observation_gaps = player.get("report_observation_gaps")
    report_observation_gaps = (
        report_observation_gaps if isinstance(report_observation_gaps, list) else []
    )
    summary_promotions = player.get("promotion_summary_observations")
    if not isinstance(summary_promotions, list):
        summary_promotions = promotions
    summary_promotions = [
        item for item in summary_promotions
        if isinstance(item, dict)
        and not _is_excluded_first_purchaser_pack(item)
        and not _is_owner_linked_daily_snowflake(item, owner_event_context)
    ]
    promo_claimed = sum(
        1 for item in summary_promotions
        if _text(item.get("status")).casefold() == "claimed_this_run"
    )
    promo_already_claimed = sum(
        1 for item in summary_promotions
        if _text(item.get("status")).casefold() == "portal_claimed"
    )
    promo_unavailable = sum(
        1 for item in summary_promotions
        if _text(item.get("status")).casefold() == "unavailable"
    )
    popup_observations = [
        item for item in promotions
        if isinstance(item, dict) and _text(item.get("status")).casefold() == "popup_blocked"
    ]
    reportable_promotion_issue = bool(
        player.get("promotion_detail_attention")
        if isinstance(player.get("promotion_detail_attention"), bool)
        else popup_observations or player.get("promotion_detection_failed")
    )
    reportable_promotion_issue = (
        reportable_promotion_issue
        or bool(player.get("promotion_detection_failed"))
        or bool(report_observation_gaps)
    )
    popup_blocked = bool(reportable_promotion_issue and popup_observations)
    promo_details = []
    if popup_blocked:
        promo_details.append(
            "Safety popup blocked Store promotion inspection before any claim click; no claim was attempted."
        )
    if reportable_promotion_issue and any(
        isinstance(item, dict)
        and _text(item.get("status")).casefold() in {"claim_unconfirmed", "click_failed", "available"}
        for item in promotions
    ):
        promo_details.append("A free/actionable promotional offer needs portal confirmation.")
    if reportable_promotion_issue and player.get("promotion_detection_failed"):
        promo_details.append("Promotional offer detection was incomplete.")
    promo_text = (
        f"Scanned · {len(summary_promotions)} offer observation(s) · {promo_claimed} confirmed claim(s)"
        + (f" · {promo_already_claimed} already claimed" if promo_already_claimed else "")
        + (f" · {promo_unavailable} unavailable" if promo_unavailable else "")
        if promo_scanned else "Not checked"
    )
    promotion_status_labels = {
        "claimed_this_run": "claimed this run",
        "portal_claimed": "already claimed",
        "unavailable": "unavailable",
        "claim_unconfirmed": "claim unconfirmed",
        "click_failed": "click failed",
        "available": "claimable",
        "popup_blocked": "popup blocked",
    }
    promotion_details = []
    seen_promotion_details = set()
    for item in summary_promotions if promo_scanned else []:
        title = _text(item.get("title") or item.get("reward_name"))
        if not title:
            continue
        status = _text(item.get("status")).casefold()
        label = promotion_status_labels.get(status, "status unconfirmed")
        detail = f"{title} ({label})"
        if detail.casefold() not in seen_promotion_details:
            seen_promotion_details.add(detail.casefold())
            promotion_details.append(detail)
    if promo_scanned and promotion_details:
        visible_details = promotion_details[:5]
        if len(promotion_details) > 5:
            visible_details.append(f"+ {len(promotion_details) - 5} more")
        promo_text += " · Offers: " + "; ".join(visible_details)

    if popup_blocked:
        promo_text += " · safety popup blocked before click; no claim attempted"
    if player.get("promotion_detection_failed") and reportable_promotion_issue:
        promo_text += " · scan incomplete"
    if promo_details:
        promo_text += " · " + " ".join(promo_details)

    events = player.get("event_rewards")
    events = events if isinstance(events, list) else []
    confirmed_event_rewards = []
    for event in events:
        if not isinstance(event, dict):
            continue
        event_name = (_text(event.get("name") or event.get("program_name") or event.get("program_id")) or "Temporary Event")
        event_id = _text(event.get("program_id") or event.get("event_id"))
        for claim in event.get("claims_this_run", []) if isinstance(event.get("claims_this_run"), list) else []:
            if not isinstance(claim, dict) or _text(claim.get("status")).casefold() != "claimed_this_run":
                continue
            reward_values = claim.get("reward") if isinstance(claim.get("reward"), list) else []
            reward_name = "; ".join(_text(value) for value in reward_values if _text(value))
            if not reward_name:
                reward_name = _text(claim.get("reward_name")) or "Reward details unavailable"
            confirmed_event_rewards.append({
                "event_id": event_id,
                "event_name": event_name,
                "reward_id": _text(claim.get("reward_id") or claim.get("threshold")),
                "reward_name": reward_name,
                "threshold": _integer(claim.get("threshold")),
                "status": "claimed_this_run",
            })
    temporary_rewards = _temporary_reward_observations(player)
    temporary_claims = sum(
        1 for item in temporary_rewards
        if _text(item.get("status")).casefold() == "claimed_this_run"
    )
    event_count = _integer(_first_value(
        player, "event_reward_claims", "event_reward_claims_this_run", default=0
    )) + temporary_claims
    temporary_reward_attention = any(
        _text(item.get("status")).casefold() in {
            "available", "claimable", "claim_unconfirmed", "click_failed", "popup_blocked",
        }
        for item in temporary_rewards
    )
    event_retry = (
        any(isinstance(item, dict) and bool(item.get("retry_required")) for item in events)
        or temporary_reward_attention
    )
    events_checked = mode in {"full_claim", "backup_reconciliation"} and not hard_failure
    event_text = (
        f"{event_count} confirmed claim(s)" if event_count
        else ("Checked · no claim confirmed" if events_checked else "Not checked")
    )
    if event_retry:
        event_text += " · confirmation pending"

    recovery = player.get("immediate_recovery")
    recovery = recovery if isinstance(recovery, dict) else {}
    recovery_text = ""
    if recovery.get("attempted"):
        recovery_status = _text(recovery.get("status") or "pending").replace("_", " ").title()
        resolved_categories = recovery.get("resolved_categories")
        resolved_categories = [
            _text(item) for item in resolved_categories if _text(item)
        ] if isinstance(resolved_categories, list) else []
        recovered_claims = _integer(recovery.get("recovered_claims"))
        recovery_parts = [f"Targeted Recovery · Post-run Recovery: {recovery_status}"]
        if resolved_categories:
            recovery_parts.append(
                "Replayed exact saved target(s): " + ", ".join(resolved_categories)
            )
        if recovered_claims:
            recovery_parts.append(f"{recovered_claims} claim(s) confirmed")
        if _text(recovery.get("reason")):
            recovery_parts.append(_text(recovery.get("reason"))[:100])
        recovery_text = " · ".join(recovery_parts)

    return {
        "loyalty": loyalty,
        "loyalty_claimed_this_run_count": loyalty_count,
        "loyalty_attention": loyalty_attention,
        "loyalty_next_action": loyalty_next_action,
        "loyalty_tier_observation_incomplete": loyalty_tier_observation_incomplete,
        "loyalty_verification_incomplete": loyalty_verification_incomplete,
        "loyalty_unresolved_tier_count": len(unresolved_loyalty_tiers),
        "promotion_observation_gap": bool(report_observation_gaps),
        "loyalty_profile": _loyalty_profile_activity(player),
        "promotions": promo_text,
        "promotion_details": promotion_details if promo_scanned else [],
        "reportable_promotion_observations": [
            {
                "key": _text(item.get("key"))[:160],
                "reward_id": _text(item.get("reward_id"))[:160],
                "campaign_id": _text(item.get("campaign_id"))[:160],
                "cycle_key": _text(item.get("cycle_key"))[:180],
                "cycle_scope": _text(item.get("cycle_scope"))[:60],
                "title": _text(item.get("title") or item.get("reward_name"))[:120],
                "status": _text(item.get("status")).casefold()[:40],
                "source": _text(item.get("source"))[:100],
                "linkage_basis": _text(item.get("linkage_basis"))[:120],
            }
            for item in summary_promotions
            if _text(item.get("title") or item.get("reward_name"))
        ] if promo_scanned else [],
        "recovery_status": _text(recovery.get("status") or "not_attempted").casefold(),
        "promotion_attention": bool(reportable_promotion_issue),
        "promotion_popup_blocked": popup_blocked,
        "promotion_observation_count": len(summary_promotions) if promo_scanned else 0,
        "promotion_claim_count": promo_claimed if promo_scanned else 0,
        "promotion_already_claimed_count": promo_already_claimed if promo_scanned else 0,
        "promotion_unavailable_count": promo_unavailable if promo_scanned else 0,
        "events": event_text,
        "event_attention": event_retry,
        "temporary_rewards": temporary_rewards,
        "confirmed_event_rewards": confirmed_event_rewards,
        # A Store promotion scan is not a Temporary Event reward inventory scan.
        # Keep the explicit event-scan flag separate from promotion_scan_completed.
        "temporary_reward_scan_completed": bool(
            player.get("temporary_reward_scan_completed")
        ),
        "temporary_event_context": (
            dict(player.get("temporary_event_context"))
            if isinstance(player.get("temporary_event_context"), dict) else {}
        ),
        "snowflake_balance": _snowflake_balance(player),
        "recovery": recovery_text,
    }


def build_account_activity_records(
    players: Any, *,
    claim_history: Any = None,
    reset_at: Any = None,
) -> list[dict[str, Any]]:
    """Create canonical report rows, carrying forward only validated same-cycle claims."""
    history = claim_history if isinstance(claim_history, dict) else {}
    records: list[dict[str, Any]] = []
    for player in players if isinstance(players, list) else []:
        if not isinstance(player, dict):
            continue
        pid = str(player.get("pid") or "").strip().upper()
        player_history = history.get(pid, {})
        player_history = player_history if isinstance(player_history, dict) else {}
        daily_history = player_history.get("daily")
        store_history = player_history.get("store")
        prior_daily_claim = _history_claim_is_in_reset_cycle(daily_history, reset_at)
        daily = _daily_activity(player, prior_cycle_bot_claim=prior_daily_claim)
        store = _store_activity(
            player, history_store=store_history, reset_at=reset_at
        )
        progression = _progression_activity(player)
        other = _other_activity(player)
        loyalty_profile = other.get("loyalty_profile")
        if isinstance(loyalty_profile, dict):
            loyalty_history = player_history.get("loyalty")
            loyalty_history = loyalty_history if isinstance(loyalty_history, dict) else {}
            confirmed_tiers = loyalty_history.get("confirmed_tiers")
            confirmed_tiers = confirmed_tiers if isinstance(confirmed_tiers, list) else []
            confirmed_keys = {
                (
                    _text(item.get("cycle_key")),
                    _text(item.get("tier_key")),
                )
                for item in confirmed_tiers
                if isinstance(item, dict)
                and _text(item.get("cycle_key"))
                and _text(item.get("tier_key"))
                and _text(item.get("verification")).casefold() == "delivered"
            }
            cycle_key = _text(loyalty_profile.get("cycle_key"))
            for tier in loyalty_profile.get("tiers", []):
                if not isinstance(tier, dict):
                    continue
                tier_key = _text(tier.get("tier_key"))
                tier["bot_confirmed"] = bool(
                    tier.get("identity_unique") is True
                    and cycle_key
                    and tier_key
                    and (cycle_key, tier_key) in confirmed_keys
                )
        hard_failure = _is_hard_failure(player)
        status = _text(player.get("status")) or "Status not recorded"
        raw_status = _text(player.get("status")).casefold()
        raw_fail_reason = _text(player.get("fail_reason"))
        hidden_promotion_only = (
            "at least one observed promotional claim was not confirmed by the portal"
            in raw_fail_reason.casefold()
            and not other["promotion_attention"]
        )
        existing_detail = " ".join([
            _text(daily.get("detail")), _text(store.get("detail")),
            _text(progression.get("detail")), _text(other.get("loyalty")),
            _text(other.get("promotions")),
        ]).casefold()
        failure_reason_action = (
            "Run exception: " + raw_fail_reason[:180]
            if raw_fail_reason and not hidden_promotion_only
            and raw_fail_reason.casefold() not in existing_detail
            and not (
                "progression" in raw_fail_reason.casefold()
                and any(term in raw_fail_reason.casefold() for term in ("no currently visible", "inspection remains queued", "overlay"))
            )
            else ""
        )
        promotion_next_action = (
            "Keep the promotion observation pending until the overlay is identified and safely dismissible; "
            "no claim was attempted. Do not click through."
            if other["promotion_popup_blocked"] else
            "Review promotional scan evidence; offer detection was incomplete."
            if other["promotion_attention"] else ""
        )
        next_actions = [
            item for item in (
                daily.get("next_action"),
                store.get("next_action"),
                progression.get("next_action"),
                other.get("loyalty_next_action"),
                promotion_next_action,
                failure_reason_action,
                "Review event reward confirmation; at least one event claim remains pending."
                    if other["event_attention"] else "",
                f"Recovery: {other['recovery']}" if other["recovery"] and other.get("recovery_status") not in {"resolved", "not_required"} else "",
                "Review the account's login/processing failure before treating the cycle as complete."
                    if hard_failure else "",
            ) if item
        ]
        if next_actions:
            next_action = " ".join(dict.fromkeys(next_actions))
        else:
            next_action = "No account-level follow-up required from this run."

        fail_reason = raw_fail_reason.casefold()
        # When the only recorded failure is a hidden paid/discounted promotion,
        # absent Daily/Store portal states are not independent claim failures.
        # Explicit retry, availability, audit, Progression, event or login issues
        # still remain actionable.
        daily_attention = bool(
            daily["attention_required"]
            and not (hidden_promotion_only and daily.get("state") == "unknown")
        )
        store_attention = bool(
            store["attention_required"]
            and not (hidden_promotion_only and store.get("state") == "unknown")
        )
        loyalty_operational_attention = bool(
            other["loyalty_attention"] and not other["loyalty_verification_incomplete"]
        )
        specific_attention = bool(
            daily_attention
            or store_attention
            or progression["attention_required"]
            or loyalty_operational_attention
            or other["promotion_attention"]
            or other["event_attention"]
            or hard_failure
        )
        progression_is_safe_pending = bool(
            progression.get("pending_inspection")
            and not progression.get("attention_required")
            and not progression.get("milestone_wait")
        )
        verification_incomplete_only = bool(
            other["loyalty_verification_incomplete"]
            and not (
                daily_attention or store_attention
                or progression["attention_required"] or progression_is_safe_pending
                or progression.get("milestone_wait")
                or other["promotion_attention"] or other["event_attention"]
                or hard_failure
                or (
                    raw_status in {"partial", "no rewards"}
                    and not _text(progression.get("label")).startswith("No claimable reward")
                )
                or (bool(player.get("retry_required")) and bool(fail_reason))
            )
        )
        generic_attention = (
            not specific_attention
            and not verification_incomplete_only
            and not hidden_promotion_only
            and not progression_is_safe_pending
            and not progression.get("milestone_wait")
            and (
                (
                    raw_status in {"partial", "no rewards"}
                    and not _text(progression.get("label")).startswith("No claimable reward")
                )
                or (bool(player.get("retry_required")) and bool(fail_reason))
            )
        )
        attention = specific_attention or generic_attention
        if attention:
            attention_classification = "Action Required"
        elif verification_incomplete_only:
            attention_classification = "Verification Incomplete"
        elif progression_is_safe_pending:
            attention_classification = "Pending Reinspection"
        elif progression.get("milestone_wait") or daily.get("state") == "portal_claimed" or other.get("recovery_status") == "resolved":
            attention_classification = "Informational"
        else:
            attention_classification = "No Action"
        if generic_attention:
            next_actions.append(
                "Review the run-level exception in the workflow log; do not infer a successful claim."
            )
        account_status = (
            "Needs attention" if attention else
            "Verification incomplete" if verification_incomplete_only else
            "Pending inspection" if progression["pending_inspection"] else
            status
        )
        records.append({
            "account": _account_label(player),
            "display_name": _text(player.get("display_name"))[:80] or "IGN unavailable",
            "player_id_last4": _player_suffix(player),
            "run_status": status,
            "account_status": account_status,
            "processing_mode": _text(player.get("processing_mode") or "full_claim").casefold(),
            "daily": daily,
            "store": store,
            "progression": progression,
            "loyalty": other["loyalty"],
            "loyalty_claimed_this_run_count": other.get("loyalty_claimed_this_run_count", 0),
            "loyalty_attention": other["loyalty_attention"],
            "loyalty_profile": other["loyalty_profile"],
            "promotions": other["promotions"],
            "promotion_details": other.get("promotion_details", []),
            "reportable_promotion_observations": other.get("reportable_promotion_observations", []),
            "promotion_observation_gap": bool(other.get("promotion_observation_gap")),
            "loyalty_tier_observation_incomplete": bool(other.get("loyalty_tier_observation_incomplete")),
            "loyalty_verification_incomplete": bool(other.get("loyalty_verification_incomplete")),
            "verification_incomplete_only": verification_incomplete_only,
            "loyalty_unresolved_tier_count": int(other.get("loyalty_unresolved_tier_count", 0) or 0),
            "promotion_observation_count": other["promotion_observation_count"],
            "promotion_claim_count": other["promotion_claim_count"],
            "promotion_already_claimed_count": other["promotion_already_claimed_count"],
            "promotion_unavailable_count": other["promotion_unavailable_count"],
            "events": other["events"],
            "temporary_rewards": other["temporary_rewards"],
            "confirmed_event_rewards": other.get("confirmed_event_rewards", []),
            "temporary_reward_scan_completed": other["temporary_reward_scan_completed"],
            "temporary_event_context": other["temporary_event_context"],
            "snowflake_balance": other["snowflake_balance"],
            "recovery": other["recovery"],
            "next_action": next_action,
            "attention_required": attention,
            "attention_classification": attention_classification,
            "pending_reinspection": attention_classification == "Pending Reinspection",
            "informational": attention_classification == "Informational",
            "pending_inspection": bool(progression["pending_inspection"]),
            "milestone_wait": bool(progression.get("milestone_wait")),
            "recovery_status": other.get("recovery_status", "not_attempted"),
        })
    return records


def summarize_attention_classifications(records: Any) -> dict[str, int]:
    """Count mutually exclusive account-level reporting classifications.

    New activity rows carry an explicit classification. The fallbacks preserve
    sensible behaviour for older saved Copy Reports that predate that field.
    """
    counts = {
        "Action Required": 0,
        "Verification Incomplete": 0,
        "Pending Reinspection": 0,
        "Informational": 0,
        "No Action": 0,
    }
    rows = records if isinstance(records, list) else []
    for row in rows:
        if not isinstance(row, dict):
            continue
        classification = _text(row.get("attention_classification"))
        if classification not in counts:
            progression = row.get("progression") if isinstance(row.get("progression"), dict) else {}
            daily = row.get("daily") if isinstance(row.get("daily"), dict) else {}
            recovery_status = _text(row.get("recovery_status")).casefold()
            if bool(row.get("verification_incomplete_only")):
                classification = "Verification Incomplete"
            elif bool(row.get("attention_required")):
                classification = "Action Required"
            elif bool(row.get("pending_reinspection")) or (
                bool(row.get("pending_inspection")) and not bool(row.get("attention_required"))
            ):
                classification = "Pending Reinspection"
            elif (
                bool(row.get("informational"))
                or bool(row.get("milestone_wait"))
                or bool(progression.get("milestone_wait"))
                or daily.get("state") == "portal_claimed"
                or recovery_status in {"resolved", "not_required"}
            ):
                classification = "Informational"
            else:
                classification = "No Action"
        counts[classification] += 1
    counts["total"] = sum(counts.values())
    return {
        "action_required": counts["Action Required"],
        "verification_incomplete": counts["Verification Incomplete"],
        "pending_reinspection": counts["Pending Reinspection"],
        "informational": counts["Informational"],
        "no_action": counts["No Action"],
        "total": counts["total"],
    }


def summarize_report_attention_count(
    player_results: Any,
    activity_records: Any,
    *,
    promotional_followup_items: Any = None,
    pending_player_last4: Any = None,
) -> int:
    """Count unique actionable accounts identically for Email and Copy Report.

    Canonical activity classifications are augmented by durable open promotion
    follow-ups and same-cycle recovery obligations. Full IDs are used only
    in-memory for de-duplication; only the resulting count is persisted.
    """
    players = (
        [row for row in player_results if isinstance(row, dict)]
        if isinstance(player_results, list) else []
    )
    records = (
        [row for row in activity_records if isinstance(row, dict)]
        if isinstance(activity_records, list) else []
    )

    player_ids_by_suffix: dict[str, set[str]] = {}
    for player in players:
        player_id = _text(_first_value(player, "pid", "player_id", default="")).strip()
        if player_id:
            player_ids_by_suffix.setdefault(player_id[-4:], set()).add(player_id)

    attention_keys: set[str] = set()
    for index, (player, activity) in enumerate(zip(players, records)):
        if not activity.get("attention_required"):
            continue
        player_id = _text(_first_value(player, "pid", "player_id", default="")).strip()
        attention_keys.add(player_id or _account_label(activity) or f"account:{index}")

    followups = promotional_followup_items if isinstance(promotional_followup_items, list) else []
    for item in followups:
        if not isinstance(item, dict):
            continue
        player_id = _text(_first_value(item, "player_key", "player_id", default="")).strip()
        if player_id:
            suffix = player_id[-4:]
            matching = player_ids_by_suffix.get(suffix, set())
            if len(matching) == 1:
                attention_keys.add(next(iter(matching)))
            else:
                attention_keys.add(
                    player_id if len(player_id) > 4
                    else "followup:" + (suffix or str(item.get("key") or item.get("title") or "unknown"))
                )
        else:
            attention_keys.add(
                f"followup:{item.get('key', item.get('title', 'unknown'))}"
            )

    pending_suffixes = (
        pending_player_last4
        if isinstance(pending_player_last4, (list, tuple, set)) else []
    )
    for raw_suffix in pending_suffixes:
        suffix = _text(raw_suffix)[-4:]
        if not suffix:
            continue
        matching = player_ids_by_suffix.get(suffix, set())
        if len(matching) == 1:
            attention_keys.add(next(iter(matching)))
        elif not matching or not matching.intersection(attention_keys):
            attention_keys.add("pending:" + suffix)

    return len(attention_keys)


def _category_summary(records: list[dict[str, Any]], key: str) -> str:
    values = [record.get(key, {}) for record in records]
    states = [value.get("state") for value in values if isinstance(value, dict)]
    not_checked = states.count("not_checked")
    if not states or not_checked == len(states):
        return "Not checked"
    bot_count = sum(
        _integer(value.get("count")) for value in values
        if isinstance(value, dict) and (
            value.get("state") in {"claimed_by_bot", "retry_queued", "confirmed"}
            or (key == "progression" and value.get("state") in {"pending", "blocked", "claim_unconfirmed"})
        )
    )
    prior_bot_count = sum(
        1 for value in values
        if isinstance(value, dict) and value.get("state") == "claimed_by_bot_prior_cycle"
    )
    portal_count = sum(1 for value in values if isinstance(value, dict) and value.get("state") == "portal_claimed")
    retry_count = sum(1 for value in values if isinstance(value, dict) and value.get("state") == "retry_queued")
    action_required_count = sum(
        1 for value in values
        if isinstance(value, dict) and value.get("attention_required")
    )
    pending_count = sum(
        1 for value in values
        if isinstance(value, dict)
        and value.get("pending_inspection")
        and not value.get("attention_required")
    )
    other_attention = sum(
        1 for value in values if isinstance(value, dict)
        and value.get("state") in {"unknown", "available_not_claimed", "claim_unconfirmed"}
    )
    checked_count = len(states) - not_checked
    parts = []
    if key == "progression" and states and not_checked < len(states):
        parts.append(f"{bot_count} confirmed")
    elif bot_count:
        parts.append(f"{bot_count} bot-confirmed")
    if prior_bot_count:
        parts.append(f"{prior_bot_count} bot-confirmed earlier this cycle")
    if portal_count:
        parts.append(f"{portal_count} portal says claimed")
    if retry_count:
        parts.append(f"{retry_count} retry queued")
    if action_required_count:
        parts.append(f"{action_required_count} action required")
    if pending_count:
        parts.append(f"{pending_count} pending")
        if key == "progression":
            account_word = "account" if pending_count == 1 else "accounts"
            parts.append(f"{pending_count} {account_word} remain open")
    if other_attention:
        parts.append(f"{other_attention} needs review")
    if not parts:
        parts.append(f"{checked_count} checked")
    if not_checked:
        parts.append(f"{not_checked} not checked")
    return " · ".join(parts)



def _store_reward_summary(rows: list[dict[str, Any]], index: int) -> dict[str, str]:
    """Summarize one standard Store reward independently of the other two."""
    names = {1: "Gold Daily", 2: "Cash Daily", 3: "Luckyloon Daily"}
    name = names[index]
    observations = []
    for row in rows:
        store = row.get("store") if isinstance(row.get("store"), dict) else {}
        items = store.get("item_states") if isinstance(store.get("item_states"), list) else []
        item = next(
            (entry for entry in items
             if isinstance(entry, dict) and _integer(entry.get("index")) == index),
            None,
        )
        if item is None:
            continue
        state = _text(item.get("state")).casefold()
        if state not in {
            "new_claim_confirmed", "claimed_by_bot_prior_cycle",
            "claim_unconfirmed", "already_claimed",
            "available", "not_checked", "unknown",
        }:
            state = "unknown"
        observations.append((row, state))

    if not observations or all(state == "not_checked" for _, state in observations):
        return {"label": name, "value": "Not checked", "detail": ""}

    counts = {
        state: sum(1 for _, observed in observations if observed == state)
        for state in (
            "new_claim_confirmed", "claimed_by_bot_prior_cycle",
            "already_claimed", "claim_unconfirmed",
            "available", "unknown", "not_checked",
        )
    }
    checked_count = len(observations) - counts["not_checked"]
    parts = [f"{checked_count} account(s) checked"]
    if counts["new_claim_confirmed"]:
        parts.append(f"{counts['new_claim_confirmed']} bot-confirmed this run")
    if counts["claimed_by_bot_prior_cycle"]:
        parts.append(f"{counts['claimed_by_bot_prior_cycle']} bot-confirmed earlier this cycle")
    if counts["already_claimed"]:
        parts.append(f"{counts['already_claimed']} already claimed before bot check · actor unknown")
    if counts["claim_unconfirmed"]:
        parts.append(f"{counts['claim_unconfirmed']} unconfirmed")
    if counts["available"]:
        parts.append(f"{counts['available']} available · not confirmed")
    if counts["unknown"]:
        parts.append(f"{counts['unknown']} unknown")
    if counts["not_checked"]:
        parts.append(f"{counts['not_checked']} not checked")

    labels = {
        "already_claimed": "Already claimed before bot check · actor unknown",
        "claim_unconfirmed": "Claim not confirmed",
        "available": "Available · not confirmed",
        "unknown": "Portal state unknown",
    }
    details = [
        f"{_text(row.get('account')) or 'Unknown player'} — {labels[state]}"
        for row, state in observations if state in labels
    ]
    detail = " · ".join(details[:8])
    if len(details) > 8:
        detail += f" · + {len(details) - 8} more"
    return {"label": name, "value": " · ".join(parts), "detail": detail}


def summarize_account_activity(records: Any) -> list[dict[str, str]]:
    """Produce scope-aware category cards without turning Not checked into zero."""
    rows = records if isinstance(records, list) else []
    categories = [
        {"label": "Daily Reward", "value": _category_summary(rows, "daily"), "primary": True},
        {**_store_reward_summary(rows, 1), "primary": True},
        {**_store_reward_summary(rows, 2), "primary": True},
        {**_store_reward_summary(rows, 3), "primary": True},
        {"label": "Progression Program", "value": _category_summary(rows, "progression"), "primary": True},
    ]

    checked_loyalty = [str(row.get("loyalty") or "") for row in rows if row.get("loyalty") != "Not checked"]
    if checked_loyalty:
        loyalty_claims = sum(
            _integer(value.split(" confirmed", 1)[0])
            for value in checked_loyalty if " confirmed" in value
        )
        not_enrolled = sum(1 for value in checked_loyalty if value == "Not enrolled")
        loyalty_value = f"{loyalty_claims} confirmed · {not_enrolled} not enrolled · {len(checked_loyalty)} checked"
    else:
        loyalty_value = "Not checked"
    categories.append({"label": "Loyalty Tier Delivery", "value": loyalty_value, "primary": True})
    loyalty_profile = _loyalty_profile_summary(rows)
    categories.append({
        "label": "Loyalty Program — LP progress",
        "value": loyalty_profile["value"],
        "detail": loyalty_profile["detail"],
        "primary": True,
    })

    scanned = [
        str(row.get("promotions") or "") for row in rows
        if "Scanned ·" in str(row.get("promotions") or "")
    ]
    if scanned:
        def extract_count(row: dict[str, Any], value: str, marker: str, field: str) -> int:
            if field in row:
                return _integer(row.get(field))
            match = re.search(
                rf"(\d+)\s+(?:reportable\s+)?{re.escape(marker)}",
                value,
                flags=re.IGNORECASE,
            )
            return _integer(match.group(1)) if match else 0

        offer_count = sum(
            extract_count(
                row, str(row.get("promotions") or ""),
                "offer observation", "promotion_observation_count",
            )
            for row in rows
            if "Scanned ·" in str(row.get("promotions") or "")
        )
        confirmed_count = sum(
            extract_count(
                row, str(row.get("promotions") or ""),
                "confirmed claim", "promotion_claim_count",
            )
            for row in rows
            if "Scanned ·" in str(row.get("promotions") or "")
        )
        already_claimed_count = sum(
            _integer(row.get("promotion_already_claimed_count"))
            if "promotion_already_claimed_count" in row else (
                int((re.search(r"(\d+)\s+already claimed", str(row.get("promotions") or ""), re.IGNORECASE) or [None, 0])[1])
            )
            for row in rows
            if "Scanned ·" in str(row.get("promotions") or "")
        )
        unavailable_count = sum(
            _integer(row.get("promotion_unavailable_count"))
            if "promotion_unavailable_count" in row else (
                int((re.search(r"(\d+)\s+unavailable", str(row.get("promotions") or ""), re.IGNORECASE) or [None, 0])[1])
            )
            for row in rows
            if "Scanned ·" in str(row.get("promotions") or "")
        )
        promo_value = (
            f"{len(scanned)} account(s) scanned · {offer_count} offer observation(s) · "
            f"{confirmed_count} confirmed claim(s)"
            + (f" · {already_claimed_count} already claimed" if already_claimed_count else "")
            + (f" · {unavailable_count} unavailable" if unavailable_count else "")
        )
    else:
        promo_value = "Not checked"
    promotion_detail_values = []
    seen_promotion_detail_values = set()
    for row in rows:
        details = row.get("promotion_details")
        if not isinstance(details, list):
            continue
        for detail in details:
            value = _text(detail)
            if value and value.casefold() not in seen_promotion_detail_values:
                seen_promotion_detail_values.add(value.casefold())
                promotion_detail_values.append(value)
    promotion_detail_text = "; ".join(promotion_detail_values[:12])
    if len(promotion_detail_values) > 12:
        promotion_detail_text += f"; + {len(promotion_detail_values) - 12} more"
    categories.append({
        "label": "Promotions",
        "value": promo_value,
        "detail": promotion_detail_text,
        "primary": False,
    })

    checked_events = [str(row.get("events") or "") for row in rows if row.get("events") != "Not checked"]
    if checked_events:
        event_claims = sum(
            _integer(value.split(" confirmed claim", 1)[0])
            for value in checked_events if " confirmed claim" in value
        )
        event_pending = sum(1 for value in checked_events if "pending" in value.casefold())
        event_value = f"{event_claims} confirmed claim(s) · {len(checked_events)} account(s) checked"
        if event_pending:
            event_value += f" · {event_pending} pending"
    else:
        event_value = "Not checked"
    categories.append({"label": "Event rewards", "value": event_value, "primary": False})

    temporary_summary = _temporary_rewards_summary(rows)
    linked_event_ids = {
        _text(item.get("event_id"))
        for row in rows
        for item in (row.get("temporary_rewards") if isinstance(row.get("temporary_rewards"), list) else [])
        if isinstance(item, dict) and _text(item.get("event_id"))
    }
    event_context_summary = _temporary_event_context_summary(
        rows, linked_event_ids=linked_event_ids
    )
    if event_context_summary["value"] != "Not checked":
        if temporary_summary["value"] == "Not checked":
            temporary_summary["value"] = (
                event_context_summary["value"] + " · reward inventory not checked"
            )
        else:
            temporary_summary["value"] += " · " + event_context_summary["value"]
        temporary_summary["detail"] = "\n".join(
            part for part in (
                event_context_summary["detail"], temporary_summary["detail"]
            ) if part
        )
    elif event_context_summary["detail"]:
        temporary_summary["detail"] = "\n".join(
            part for part in (
                event_context_summary["detail"], temporary_summary["detail"]
            ) if part
        )
    categories.append({
        "label": "Temporary Rewards",
        "value": temporary_summary["value"],
        "detail": temporary_summary["detail"],
        "primary": False,
    })

    snowflake_summary = _snowflake_balance_summary(rows)
    categories.append({
        "label": "Snowflake Balance",
        "value": snowflake_summary["value"],
        "detail": snowflake_summary["detail"],
        "primary": False,
    })

    completed_recoveries = [
        row for row in rows
        if _text(row.get("recovery"))
        and _text(row.get("recovery_status")).casefold() in {"resolved", "not_required"}
    ]
    if completed_recoveries:
        recovery_details = " · ".join(
            f"{_text(row.get('account')) or 'Unknown player'} — {_text(row.get('recovery'))}"
            for row in completed_recoveries
        )
        categories.append({
            "label": "Recovery Results",
            "value": (
                f"{len(completed_recoveries)} completed"
                if len(completed_recoveries) != 1 else "1 completed"
            ),
            "detail": recovery_details,
            "primary": False,
        })

    return categories


def _shared_progression_detail(progression: dict[str, Any]) -> str:
    """Return the common inspection reason, excluding per-account attempt counters."""
    detail = _text(progression.get("detail"))
    for marker in (" · latest outcome:", " · same outcome ", " · "):
        if marker in detail:
            detail = detail.split(marker, 1)[0].strip()
            break
    return detail


def _account_activity_group_key(row: dict[str, Any]) -> tuple[Any, ...]:
    """Group only records with identical reward states, explanations and next action.

    Grenade readings and Progression attempt counters remain account-specific and
    are rendered alongside the grouped account names rather than splitting an
    otherwise identical operational group.
    """
    daily = row.get("daily") if isinstance(row.get("daily"), dict) else {}
    store = row.get("store") if isinstance(row.get("store"), dict) else {}
    progression = row.get("progression") if isinstance(row.get("progression"), dict) else {}

    daily_key = tuple(
        daily.get(key) for key in
        ("state", "label", "detail", "count", "attention_required", "next_action")
    )
    store_key = tuple(
        (tuple(store.get(key) or []) if key in {"claimed_indices", "unconfirmed_indices"}
         else store.get(key))
        for key in
        ("state", "label", "detail", "count", "claimed_indices",
         "unconfirmed_indices", "attention_required", "next_action")
    )
    progression_key = (
        progression.get("state"),
        progression.get("label"),
        _shared_progression_detail(progression),
        progression.get("count"),
        progression.get("pending_inspection"),
        progression.get("attention_required"),
        progression.get("next_action"),
    )
    return (
        _text(row.get("account_status")),
        daily_key,
        store_key,
        progression_key,
        _text(row.get("loyalty")),
        _text(row.get("promotions")),
        _text(row.get("events")),
        _text(row.get("recovery")),
        _text(row.get("next_action")),
        bool(row.get("attention_required")),
        bool(row.get("pending_inspection")),
    )


def _grouped_account_label(row: dict[str, Any], include_inspection_history: bool) -> str:
    """Keep each masked account identifiable and retain its own PP retry counters."""
    label = _text(row.get("account")) or "Unknown account"
    if not include_inspection_history:
        return label
    progression = row.get("progression") if isinstance(row.get("progression"), dict) else {}
    if not progression.get("pending_inspection"):
        return label
    notes = []
    slots = _integer(progression.get("slots_used"))
    attempts = _integer(progression.get("inspection_attempts"))
    repeats = _integer(progression.get("same_outcome_count"))
    if slots:
        notes.append(f"{slots}/{MAX_PROGRESS_INSPECTION_SLOTS} slots")
    if attempts:
        notes.append(f"{attempts} total attempts")
    if repeats > 1:
        notes.append(f"same outcome {repeats}x")
    if (
        progression.get("manual_attention_required")
        and not _text(progression.get("label")).startswith("No claimable reward")
    ):
        notes.append("manual review")
    return label + (f" ({'; '.join(notes)})" if notes else "")


def _render_group_grenade_balances(group: list[dict[str, Any]]) -> str:
    """Render a shared balance once, or map differing balances to their accounts."""
    balances: dict[str, list[str]] = {}
    for row in group:
        progression = row.get("progression") if isinstance(row.get("progression"), dict) else {}
        grenade = progression.get("grenades") if isinstance(progression.get("grenades"), dict) else {}
        detail = _text(grenade.get("detail")) or "Grenade balance not captured."
        balances.setdefault(detail, []).append(
            _text(row.get("account")) or "Unknown account"
        )
    if not balances:
        return ""
    if len(balances) == 1:
        return (
            "<div style='margin-top:3px'><strong>Grenades:</strong> "
            + escape(next(iter(balances))) + "</div>"
        )
    parts = []
    for detail, accounts in balances.items():
        parts.append(
            "<div style='margin-top:3px'><strong>"
            + escape(detail)
            + ":</strong> "
            + escape(", ".join(accounts))
            + "</div>"
        )
    return "<div style='margin-top:3px'><strong>Grenade balances by account:</strong>" + "".join(parts) + "</div>"



def _render_progression_milestone_dashboard(rows: list[dict[str, Any]]) -> str:
    """Render compact, grouped Grenade-to-milestone progress for Email and Copy Report."""
    grouped: dict[tuple[Any, ...], list[str]] = {}
    for row in rows:
        progression = row.get("progression") if isinstance(row.get("progression"), dict) else {}
        grenade = progression.get("grenades") if isinstance(progression.get("grenades"), dict) else {}
        if not grenade.get("available"):
            continue

        count = grenade.get("count")
        minimum = grenade.get("minimum")
        milestone = grenade.get("milestone")
        remaining = grenade.get("remaining")
        count = _integer(count) if count is not None else None
        minimum = _integer(minimum) if minimum is not None else None
        milestone = _integer(milestone) if milestone is not None else None
        remaining = (
            _integer(remaining) if remaining is not None
            else max(0, milestone - count) if milestone is not None and count is not None
            else None
        )

        progression_state = _text(progression.get("state")).casefold()
        outcome = _text(progression.get("outcome")).casefold()
        if progression_state == "confirmed":
            claim_label = (
                f"{_integer(progression.get('count'))} confirmed"
                if _integer(progression.get("count")) > 0 else "Reward confirmed"
            )
            tone = "green"
        elif progression_state == "claim_unconfirmed":
            claim_label, tone = "Claim confirmation unresolved · require the same card to show Delivered", "red"
        elif progression.get("manual_attention_required") and (
            progression_state == "blocked" or outcome == "overlay_blocked"
        ):
            slots_used = _integer(
                progression.get("slots_used") or progression.get("inspection_slots_used")
            )
            slot_note = (
                f" · all {slots_used}/{MAX_PROGRESS_INSPECTION_SLOTS} safe inspection slots used"
                if slots_used >= MAX_PROGRESS_INSPECTION_SLOTS else ""
            )
            claim_label = "Blocked by an on-screen overlay · manual attention required" + slot_note
            tone = "red"
        elif progression.get("manual_attention_required"):
            claim_label, tone = "Manual attention required", "red"
        elif progression.get("milestone_wait"):
            claim_label, tone = "Below next milestone · no claim action yet", "neutral"
        elif progression_state == "blocked" or outcome == "overlay_blocked":
            claim_label, tone = "Blocked by an on-screen popup or overlay", "yellow"
        elif progression_state == "pending" and outcome == "empty_scan":
            slots_used = _integer(
                progression.get("slots_used") or progression.get("inspection_slots_used")
            )
            claim_label = (
                "Inspection held · safe slots used"
                if slots_used >= MAX_PROGRESS_INSPECTION_SLOTS
                else "No claimable card seen · safe recheck pending"
            )
            tone = "yellow"
        elif progression_state == "pending":
            claim_label, tone = "Inspection pending", "yellow"
        elif progression_state == "checked_no_reward":
            claim_label, tone = "Outcome recorded · no claimable card seen", "neutral"
        else:
            claim_label = _text(progression.get("label")) or "Not checked"
            tone = "red" if progression.get("attention_required") else "neutral"

        balance_status = _text(grenade.get("status")).casefold() or "not_validated"
        if balance_status in {"below_minimum", "counter_regressed"}:
            tone = "red"
        freshness = _text(grenade.get("freshness")) or "Freshness not recorded"
        if freshness.startswith("Fresh"):
            freshness_label = "Read in this run"
        elif freshness.casefold().startswith("carried forward"):
            freshness_label = "Carried forward"
        else:
            freshness_label = "Not validated"
        key = (count, minimum, milestone, remaining, balance_status, claim_label, tone, freshness_label)
        account = _text(row.get("account")) or "Unknown account"
        # Display names are portal-provided untrusted text. If a value resembles
        # markup rather than a normal player name, show the masked account label.
        if "<" in account or ">" in account:
            suffix = _text(row.get("player_id_last4"))[-4:]
            account = f"Player …{suffix}" if suffix else "Unknown player"
        grouped.setdefault(key, []).append(account)

    if not grouped:
        return ""

    rows_html = []
    for key in sorted(
        grouped,
        key=lambda item: (
            item[2] if item[2] is not None else 10**12,
            item[0] if item[0] is not None else 10**12,
            item[5].casefold(),
        ),
    ):
        count, minimum, milestone, remaining, balance_status, claim_label, tone, freshness = key
        count_text = "—" if count is None else f"{count:,}"
        minimum_text = "—" if minimum is None else f"{minimum:,}"
        milestone_text = "—" if milestone is None else f"{milestone:,}"
        remaining_text = "Reached" if remaining == 0 else "—" if remaining is None else f"{remaining:,} more"
        dot_color = {"green": "#16a34a", "yellow": "#d97706", "red": "#dc2626", "neutral": "#64748b"}[tone]
        names = "".join(
            "<span style='display:inline-block;margin:3px 4px 2px 0;padding:3px 7px;"
            "border-radius:12px;background:#f1f5f9;color:#334155;font-size:10px;line-height:1.35'>"
            + escape(name) + "</span>"
            for name in sorted(set(grouped[key]), key=str.casefold)
        )
        balance_label = {
            "pass": (
                "Above expected daily minimum"
                if count is not None and minimum is not None and count > minimum
                else "Meets expected daily minimum"
            ),
            "below_minimum": "Below expected daily minimum",
            "counter_regressed": "Counter lower than previous reading",
            "pending_baseline": "Pending baseline",
            "not_validated": "Not validated",
            "status_not_retained": "Previous validation unavailable",
        }.get(balance_status, balance_status.replace("_", " ").title())
        rows_html.append(
            "<tr>"
            f"<td style='padding:8px 7px;border-top:1px solid #e2e8f0;vertical-align:top'><strong>{count_text}</strong></td>"
            f"<td style='padding:8px 7px;border-top:1px solid #e2e8f0;vertical-align:top'>{minimum_text}</td>"
            f"<td style='padding:8px 7px;border-top:1px solid #e2e8f0;vertical-align:top'>{milestone_text}</td>"
            f"<td style='padding:8px 7px;border-top:1px solid #e2e8f0;vertical-align:top'>{remaining_text}</td>"
            "<td style='padding:8px 7px;border-top:1px solid #e2e8f0;vertical-align:top'>"
            f"<span style='color:{dot_color};font-weight:700'>●</span> "
            f"<strong>{escape(claim_label)} · {len(set(grouped[key]))} account(s)</strong>"
            f"<br><small style='color:#64748b'>{escape(balance_label)} · {escape(freshness)}</small>"
            f"<div style='margin-top:3px'>{names}</div></td>"
            "</tr>"
        )

    return (
        "<section class='progression-milestone-dashboard' style='margin-top:12px;padding:13px;"
        "border:1px solid #dbe4ef;border-radius:10px;background:#fff'>"
        "<h3 style='font-size:14px;margin:0 0 5px;color:#172b4d'>Progression Program — Grenade progress</h3>"
        "<p style='font-size:11px;color:#64748b;margin:0 0 9px;line-height:1.4'>"
        "Accounts with the same Grenade count, next milestone and outcome are grouped together. "
        "The milestone is a reward threshold, not proof that a claimable card is currently visible.</p>"
        "<table role='presentation' width='100%' cellpadding='0' cellspacing='0' border='0' "
        "style='width:100%;border-collapse:collapse;table-layout:fixed;font-size:11px'>"
        "<tr style='background:#f8fafc'>"
        "<th align='left' style='padding:7px'>Grenades</th>"
        "<th align='left' style='padding:7px'>Expected daily minimum</th>"
        "<th align='left' style='padding:7px'>Next milestone</th>"
        "<th align='left' style='padding:7px'>To go</th>"
        "<th align='left' style='padding:7px'>Progression status / accounts</th>"
        "</tr>"
        + "".join(rows_html)
        + "</table></section>"
    )




def build_backup_compact_summary(records: Any) -> dict[str, Any]:
    """Build denominator-complete, exception-focused summaries for full-roster backup reports."""
    rows = [row for row in records if isinstance(row, dict)] if isinstance(records, list) else []
    account_count = len(rows)
    profile_statuses = {"observed": 0, "unavailable": 0, "not_checked": 0, "not_enrolled": 0}
    lp_groups: dict[int, int] = {}
    nonzero_lp_accounts: list[dict[str, Any]] = []
    tier_status_counts: dict[str, int] = {}
    progression_states: dict[str, int] = {}
    progression_claimable = progression_unknown = progression_blockers = 0
    progression_unconfirmed = progression_empty_scans = progression_confirmed_claims = 0
    progression_status_recorded = 0
    grenade_groups: dict[int, list[str]] = {}
    grenade_details: dict[str, dict[str, str]] = {}
    grenade_exceptions: list[dict[str, Any]] = []
    grenade_unavailable = 0
    wallet_groups: dict[int, list[str]] = {}
    wallet_unavailable: list[str] = []
    wallet_not_checked: list[str] = []

    for row in rows:
        account = _text(row.get("account")) or "Unknown account"
        profile = row.get("loyalty_profile") if isinstance(row.get("loyalty_profile"), dict) else {}
        profile_status = _text(profile.get("status")).casefold()
        if profile_status not in profile_statuses:
            profile_status = "not_checked"
        profile_statuses[profile_status] += 1
        if profile_status == "observed":
            if profile.get("lp_balance_status") == "observed":
                balance = profile.get("lp_balance")
                if isinstance(balance, int) and not isinstance(balance, bool) and balance >= 0:
                    lp_groups[balance] = lp_groups.get(balance, 0) + 1
                    if balance > 0:
                        nonzero_lp_accounts.append({"account": account, "balance": balance})
            for tier in profile.get("tiers", []) if isinstance(profile.get("tiers"), list) else []:
                if isinstance(tier, dict):
                    state = _text(tier.get("status")).casefold() or "unknown"
                    tier_status_counts[state] = tier_status_counts.get(state, 0) + 1

        progression = row.get("progression") if isinstance(row.get("progression"), dict) else {}
        state = _text(progression.get("state")).casefold() or "not_checked"
        progression_states[state] = progression_states.get(state, 0) + 1
        if state != "not_checked":
            progression_status_recorded += 1
        progression_confirmed_claims += _integer(progression.get("count"))
        outcome = _text(progression.get("outcome")).casefold()
        if state == "claimable" or outcome in {"claimable", "claimable_card_found", "reward_claimable"}:
            progression_claimable += 1
        if state == "unknown" or outcome in {"unknown", "incomplete", "unknown_inventory"}:
            progression_unknown += 1
        if progression.get("blocked_outcome") or state == "blocked" or outcome == "overlay_blocked":
            progression_blockers += 1
        if state == "claim_unconfirmed" or outcome == "claim_unconfirmed":
            progression_unconfirmed += 1
        if outcome == "empty_scan":
            progression_empty_scans += 1

        grenade = progression.get("grenades") if isinstance(progression.get("grenades"), dict) else {}
        grenade_count = grenade.get("count")
        if grenade.get("available") and isinstance(grenade_count, int) and not isinstance(grenade_count, bool):
            grenade_groups.setdefault(grenade_count, []).append(account)
            freshness = _text(grenade.get("freshness"))
            status = _text(grenade.get("status")).casefold() or "not_validated"
            grenade_details[account] = {
                "status": status, "freshness": freshness or "Freshness unavailable",
            }
            if status != "pass" or not freshness.startswith("Fresh"):
                grenade_exceptions.append({
                    "account": account, "balance": grenade_count, "status": status,
                    "freshness": freshness or "Freshness unavailable",
                })
        elif grenade:
            grenade_unavailable += 1

        wallet = row.get("snowflake_balance") if isinstance(row.get("snowflake_balance"), dict) else {"state": "not_checked"}
        wallet_state = _text(wallet.get("state")).casefold()
        wallet_count = wallet.get("count")
        if wallet_state == "observed" and isinstance(wallet_count, int) and not isinstance(wallet_count, bool) and wallet_count >= 0:
            wallet_groups.setdefault(wallet_count, []).append(account)
        elif wallet_state == "unavailable":
            wallet_unavailable.append(account)
        else:
            wallet_not_checked.append(account)

    def distribution(groups: dict[int, list[str]]) -> list[dict[str, int]]:
        return [
            {"balance": value, "count": len(accounts)}
            for value, accounts in sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))
        ]

    grenade_distribution = distribution(grenade_groups)
    wallet_distribution = distribution(wallet_groups)
    wallet_observed = sum(len(accounts) for accounts in wallet_groups.values())
    grenade_observed = sum(len(accounts) for accounts in grenade_groups.values())
    wallet_dominant = wallet_distribution[0] if wallet_distribution else None
    grenade_dominant = grenade_distribution[0] if grenade_distribution else None
    existing_grenade_exception_keys = {
        (item.get("account"), item.get("balance")) for item in grenade_exceptions
    }
    for balance, accounts in grenade_groups.items():
        for account in accounts:
            key = (account, balance)
            if (
                (grenade_dominant is not None and balance != grenade_dominant["balance"])
                or key in existing_grenade_exception_keys
            ) and key not in existing_grenade_exception_keys:
                detail = grenade_details.get(account, {})
                grenade_exceptions.append({
                    "account": account, "balance": balance,
                    "status": detail.get("status", "not_validated"),
                    "freshness": detail.get("freshness", "Freshness unavailable"),
                })
    grenade_exceptions.sort(key=lambda item: str(item["account"]).casefold())
    return {
        "account_count": account_count,
        "loyalty": {
            "profile_statuses": profile_statuses,
            "lp_distribution": [{"balance": value, "count": count} for value, count in sorted(lp_groups.items())],
            "nonzero_lp_accounts": sorted(nonzero_lp_accounts, key=lambda item: (-item["balance"], str(item["account"]).casefold())),
            "tier_status_counts": tier_status_counts,
        },
        "progression": {
            # Keep the legacy key for existing artifact readers; new rendering uses
            # the explicit state-recorded name, not an inferred inspection claim.
            "checked_accounts": progression_status_recorded,
            "accounts_with_recorded_state": progression_status_recorded,
            "state_counts": progression_states,
            "claimable_accounts": progression_claimable, "unknown_accounts": progression_unknown,
            "blocker_accounts": progression_blockers, "unconfirmed_accounts": progression_unconfirmed,
            "empty_scan_accounts": progression_empty_scans, "confirmed_claims": progression_confirmed_claims,
            "grenade_distribution": grenade_distribution, "grenade_observed_accounts": grenade_observed,
            "grenade_exceptions": sorted(grenade_exceptions, key=lambda item: str(item["account"]).casefold()),
            "grenade_unavailable_accounts": grenade_unavailable,
        },
        "wallet": {
            "observed_accounts": wallet_observed,
            "unavailable_accounts": sorted(set(wallet_unavailable), key=str.casefold),
            "not_checked_accounts": sorted(set(wallet_not_checked), key=str.casefold),
            "distribution": wallet_distribution, "dominant": wallet_dominant,
            "exceptions": [
                {"balance": value, "accounts": sorted(set(accounts), key=str.casefold)}
                for value, accounts in sorted(wallet_groups.items(), key=lambda item: (-len(item[1]), item[0]))
                if wallet_dominant is not None and value != wallet_dominant["balance"]
            ],
        },
    }


def render_progression_inspection_diagnostic_summary(
    summary: Any, *, include_account_rows: bool = False
) -> str:
    """Render diagnostic evidence without implying captured-rail or portal-wide completeness."""
    if not isinstance(summary, dict):
        return ""

    configured = _integer(summary.get("configured_accounts"))
    accounts_with_diagnostics = _integer(summary.get("accounts_with_diagnostics"))
    snapshot_count = _integer(summary.get("snapshot_count"))
    completed_rail_scans = _integer(summary.get("accounts_with_completed_rail_scan"))
    card_totals = summary.get("card_status_totals")
    card_totals = card_totals if isinstance(card_totals, dict) else {}
    status_labels = ("Delivered", "Claimable", "Locked", "Unknown")
    status_text = " · ".join(
        f"{label} {_integer(card_totals.get(label))}" for label in status_labels
    )
    inventory_consistency = (
        "Consistent across completed captured rails"
        if summary.get("inventory_consistency_across_accounts") is True
        else "Not established"
    )
    inventory_completeness = (
        "Established" if summary.get("completeness_established") is True
        else "Not established"
    )
    delivery_completeness = (
        "Established" if summary.get("delivery_status_established") is True
        else "Not established"
    )
    note = _text(summary.get("note")) or (
        "A completed scan covers only the selected captured rail; it does not prove "
        "portal-wide inventory or delivery completeness."
    )

    account_rows = ""
    if include_account_rows:
        diagnostic_accounts = summary.get("accounts")
        diagnostic_accounts = diagnostic_accounts if isinstance(diagnostic_accounts, list) else []
        rows_html = []
        for item in diagnostic_accounts:
            if not isinstance(item, dict):
                continue
            rail = item.get("normalized_progression_rail")
            rail = rail if isinstance(rail, dict) else {}
            totals = rail.get("card_status_totals")
            totals = totals if isinstance(totals, dict) else {}
            last4 = _text(item.get("player_id_last4"))[-4:]
            rows_html.append(
                "<tr>"
                f"<td style='padding:5px 7px;border-bottom:1px solid #e2e8f0'>…{escape(last4 or '????')}</td>"
                f"<td style='padding:5px 7px;border-bottom:1px solid #e2e8f0;text-align:right'>{_integer(item.get('snapshot_count'))}</td>"
                f"<td style='padding:5px 7px;border-bottom:1px solid #e2e8f0'>{'Yes' if rail.get('captured_rail_scan_completed') is True else 'No'}</td>"
                f"<td style='padding:5px 7px;border-bottom:1px solid #e2e8f0'>"
                f"D {_integer(totals.get('Delivered'))} · C {_integer(totals.get('Claimable'))} · "
                f"L {_integer(totals.get('Locked'))} · U {_integer(totals.get('Unknown'))}</td>"
                "</tr>"
            )
        if rows_html:
            account_rows = (
                "<h4 style='margin:12px 0 5px;font-size:12px'>Per-account diagnostic evidence "
                "(masked Player ID suffix)</h4>"
                "<table role='presentation' style='width:100%;border-collapse:collapse;font-size:11px'>"
                "<thead><tr>"
                "<th align='left' style='padding:5px 7px;border-bottom:1px solid #cbd5e1'>Account</th>"
                "<th align='right' style='padding:5px 7px;border-bottom:1px solid #cbd5e1'>Snapshots</th>"
                "<th align='left' style='padding:5px 7px;border-bottom:1px solid #cbd5e1'>Captured rail complete</th>"
                "<th align='left' style='padding:5px 7px;border-bottom:1px solid #cbd5e1'>Card status totals</th>"
                "</tr></thead><tbody>" + "".join(rows_html) + "</tbody></table>"
            )
        else:
            account_rows = "<p>No per-account diagnostic snapshots were recorded.</p>"

    return (
        "<section class='v2-section progression-inspection-evidence' "
        "style='padding:10px 12px;margin:0 0 9px;border:1px solid #dbe3ee;border-radius:9px;background:#fff'>"
        "<strong style='display:block;font-size:12px;color:#172b4d'>Progression inspection evidence</strong>"
        f"<p style='margin:5px 0;font-size:11px;line-height:1.45;color:#475569'>"
        f"Diagnostic snapshots: {accounts_with_diagnostics}/{configured} accounts · {snapshot_count} snapshots. "
        f"Captured reward-rail scans completed: {completed_rail_scans}/{configured} accounts.</p>"
        f"<p style='margin:5px 0;font-size:11px;line-height:1.45;color:#475569'>"
        f"Observed card classifications: {escape(status_text)}. "
        f"Cross-account captured-rail consistency: {escape(inventory_consistency)}. "
        f"Portal inventory completeness: {escape(inventory_completeness)}. "
        f"Delivery-status completeness: {escape(delivery_completeness)}.</p>"
        f"<p style='margin:5px 0;font-size:10px;line-height:1.4;color:#64748b'>{escape(note)}</p>"
        + account_rows
        + "</section>"
    )


def render_backup_compact_summary(summary: Any) -> str:
    """Render compact Loyalty, Progression/Grenade and wallet outcomes with explicit denominators."""
    if not isinstance(summary, dict):
        return ""
    account_count = _integer(summary.get("account_count"))
    loyalty = summary.get("loyalty") if isinstance(summary.get("loyalty"), dict) else {}
    progression = summary.get("progression") if isinstance(summary.get("progression"), dict) else {}
    wallet = summary.get("wallet") if isinstance(summary.get("wallet"), dict) else {}
    profiles = loyalty.get("profile_statuses") if isinstance(loyalty.get("profile_statuses"), dict) else {}
    lp_distribution = loyalty.get("lp_distribution") if isinstance(loyalty.get("lp_distribution"), list) else []
    lp_text = " · ".join(
        f"{_integer(item.get('balance')):,} LP ({_integer(item.get('count'))})"
        for item in lp_distribution if isinstance(item, dict)
    ) or "No observed LP balances"
    nonzero = loyalty.get("nonzero_lp_accounts") if isinstance(loyalty.get("nonzero_lp_accounts"), list) else []
    nonzero_text = " · ".join(
        f"{_text(item.get('account'))} — {_integer(item.get('balance')):,} LP"
        for item in nonzero if isinstance(item, dict)
    )
    tiers = loyalty.get("tier_status_counts") if isinstance(loyalty.get("tier_status_counts"), dict) else {}
    tier_labels = {"delivered": "Delivered", "locked": "Locked", "claimable": "Claimable", "cooldown": "Cooldown", "no_visible_action": "No visible action", "unknown": "Unknown"}
    tier_text = " · ".join(
        f"{tier_labels.get(key, key.replace('_', ' ').title())} {_integer(tiers.get(key))}"
        for key in ("delivered", "locked", "claimable", "cooldown", "no_visible_action", "unknown") if _integer(tiers.get(key))
    ) or "No visible tier states captured"
    recorded = _integer(progression.get(
        "accounts_with_recorded_state", progression.get("checked_accounts")
    ))
    progression_text = (
        f"{recorded}/{account_count} accounts with a Progression state recorded · "
        f"{_integer(progression.get('confirmed_claims'))} confirmed claim(s) · "
        f"{_integer(progression.get('claimable_accounts'))} claimable account outcome(s) · "
        f"{_integer(progression.get('unknown_accounts'))} account-level state unknown · "
        f"{_integer(progression.get('blocker_accounts'))} blocked · "
        f"{_integer(progression.get('unconfirmed_accounts'))} unconfirmed · "
        f"{_integer(progression.get('empty_scan_accounts'))} empty scan(s) · "
        f"{max(0, account_count - recorded)} with no state recorded"
    )

    def balance_html(distribution: Any, observed: int, label: str, exceptions: Any) -> str:
        groups = [item for item in distribution if isinstance(item, dict)] if isinstance(distribution, list) else []
        if not groups or observed <= 0:
            return f"{label}: no validated readings"
        dominant = groups[0]
        count = _integer(dominant.get("count"))
        line = f"{_integer(dominant.get('balance')):,} {label} — {count}/{observed} observed account(s)"
        other_count = max(0, observed - count)
        line += (
            f"; all other {other_count} observed account(s) are listed individually below"
            if other_count else "; all observed accounts share this balance"
        )
        details = []
        for item in exceptions if isinstance(exceptions, list) else []:
            if not isinstance(item, dict):
                continue
            if "accounts" in item:
                details.append(
                    f"{_integer(item.get('balance')):,} {label}: "
                    + ", ".join(_text(name) for name in item.get("accounts", []) if _text(name))
                )
            else:
                details.append(
                    f"{_text(item.get('account'))}: {_integer(item.get('balance')):,} Grenades · "
                    f"{_text(item.get('status'))} · {_text(item.get('freshness'))}"
                )
        if details:
            line += "<ul>" + "".join("<li>" + escape(item) + "</li>" for item in details) + "</ul>"
        return line

    grenade_observed = _integer(progression.get("grenade_observed_accounts"))
    grenade_coverage = (
        f"Grenade balance coverage: {grenade_observed}/{account_count} validated · "
        f"{max(0, account_count - grenade_observed)} unavailable/not validated"
    )
    grenade_html = escape(grenade_coverage) + "<br>" + balance_html(
        progression.get("grenade_distribution"), grenade_observed,
        "Grenades", progression.get("grenade_exceptions"),
    )
    wallet_observed = _integer(wallet.get("observed_accounts"))
    wallet_unavailable = wallet.get("unavailable_accounts") if isinstance(wallet.get("unavailable_accounts"), list) else []
    wallet_not_checked = wallet.get("not_checked_accounts") if isinstance(wallet.get("not_checked_accounts"), list) else []
    wallet_coverage = (
        f"Wallet coverage: {wallet_observed}/{account_count} read · {len(wallet_unavailable)} unavailable · {len(wallet_not_checked)} not checked"
    )
    if wallet_unavailable:
        wallet_coverage += " · unavailable: " + ", ".join(_text(item) for item in wallet_unavailable)
    if wallet_not_checked:
        wallet_coverage += " · not checked: " + ", ".join(_text(item) for item in wallet_not_checked)
    wallet_html = balance_html(wallet.get("distribution"), wallet_observed, "Snowflakes", wallet.get("exceptions"))

    def card(title: str, body: str) -> str:
        return (
            "<div style='padding:9px 10px;margin:0 0 7px;border:1px solid #e2e8f0;border-radius:8px;background:#fff'>"
            "<strong style='display:block;color:#172b4d;font-size:12px'>" + escape(title) + "</strong>"
            "<div style='margin-top:4px;color:#475569;font-size:11px;line-height:1.45'>" + body + "</div></div>"
        )

    loyalty_body = (
        f"Profile coverage: {_integer(profiles.get('observed'))}/{account_count} observed · "
        f"{_integer(profiles.get('unavailable'))} unavailable · {_integer(profiles.get('not_checked'))} not checked · "
        f"{_integer(profiles.get('not_enrolled'))} not enrolled"
        + "<br>LP distribution: " + escape(lp_text)
        + ("<br>Non-zero LP accounts: " + escape(nonzero_text) if nonzero_text else "<br>No non-zero LP account exceptions")
        + "<br>Visible tier totals only: " + escape(tier_text)
    )
    grenade_coverage = (
        f"Grenade balance coverage: {_integer(progression.get('grenade_observed_accounts'))}/{account_count} validated · "
        f"{max(0, account_count - _integer(progression.get('grenade_observed_accounts')))} unavailable/not validated"
    )
    progression_body = escape(progression_text) + "<br>" + escape(grenade_coverage) + "<br>Grenade distribution: " + grenade_html
    wallet_body = escape(wallet_coverage) + "<br>Balance distribution: " + wallet_html
    return (
        "<section class='backup-compact-summary' style='margin:0 0 12px'>"
        "<h2 style='font-size:15px;margin:0 0 8px;color:#172b4d'>Backup Cycle Detail — Compact</h2>"
        + card("Loyalty Program", loyalty_body)
        + card("Progression Program and Grenade Balance", progression_body)
        + card("Snowflake Wallet Balance", wallet_body)
        + "<p style='margin:0;color:#64748b;font-size:10px'>Counts cover every account processed in this run. Account names are shown only for non-zero LP and exception balances; full account-to-reward mapping and tier/observation history remain in Copy Report.</p>"
        "</section>"
    )


def render_outstanding_bot_followups(entries: Any, *, show_empty: bool = False) -> str:
    """Render current-reset bot retry candidates; never infer live reward availability."""
    rows = [item for item in entries if isinstance(item, dict)] if isinstance(entries, list) else []
    if not rows and not show_empty:
        return ""
    if not rows:
        return (
            "<section class='outstanding-bot-followups' style='margin:0 0 12px'>"
            "<h2 style='font-size:15px;margin:0 0 6px;color:#172b4d'>Outstanding Bot Follow-ups</h2>"
            "<p style='margin:0;color:#166534;font-size:11px'>No current-reset bot retry targets remain outstanding.</p>"
            "</section>"
        )
    items = []
    for item in rows:
        name = _text(item.get("display_name")) or "IGN unavailable"
        suffix = _text(item.get("player_id_last4"))[-4:]
        identity = escape(name[:80]) + (f" · …{escape(suffix)}" if suffix else "")
        targets = item.get("targets") if isinstance(item.get("targets"), list) else []
        target_text = " · ".join(escape(_text(target)) for target in targets if _text(target))
        source = _text(item.get("source_run_label"))
        source_text = f" · source: {escape(source)}" if source else ""
        status = _text(item.get("status")) or "Verification required"
        items.append(
            "<div style='padding:7px 0;border-top:1px solid #e2e8f0'>"
            f"<strong>{identity}</strong><div style='margin-top:3px;color:#334155;font-size:11px'>{target_text}</div>"
            f"<small style='display:block;margin-top:3px;color:#92400e'>{escape(status)}{source_text}</small></div>"
        )
    return (
        "<section class='outstanding-bot-followups' style='margin:0 0 12px;padding:10px;border:1px solid #f4d2a4;border-radius:9px;background:#fffbeb'>"
        "<h2 style='font-size:15px;margin:0 0 5px;color:#78350f'>Outstanding Bot Follow-ups</h2>"
        "<p style='margin:0 0 5px;color:#78350f;font-size:10px'>Only current-reset accounts whose bot retry coverage is still pending are listed. A saved target is not proof it is still available; portal availability has not been revalidated here. Verify the same reward before any retry. Player-claimed historical observations are excluded.</p>"
        + "".join(items) + "</section>"
    )


def render_snowflake_balance_section(records: Any) -> str:
    """Render canonical direct portal wallet observations as a first-class section."""
    rows = [row for row in records if isinstance(row, dict)] if isinstance(records, list) else []
    if not rows:
        return ""
    groups: dict[int, list[str]] = {}
    timestamps: list[str] = []
    unavailable: list[str] = []
    not_checked: list[str] = []
    for row in rows:
        account = _text(row.get("account")) or "Unknown player"
        balance = row.get("snowflake_balance")
        balance = balance if isinstance(balance, dict) else {"state": "not_checked"}
        state = _text(balance.get("state")).casefold()
        count = balance.get("count")
        if state == "observed" and isinstance(count, int) and not isinstance(count, bool) and count >= 0:
            groups.setdefault(count, []).append(account)
            observed_at = _text(balance.get("observed_at"))
            if observed_at:
                timestamps.append(observed_at)
        elif state == "unavailable":
            unavailable.append(account)
        else:
            not_checked.append(account)
    total_read = sum(len(v) for v in groups.values())
    if total_read == 0 and not unavailable:
        return ""
    distinct = len(groups)
    value = (
        f"{total_read} account(s) read · {distinct} wallet balance group(s) · "
        f"{len(unavailable)} unavailable · {len(not_checked)} not checked"
    )
    detail_rows = []
    for count in sorted(groups, reverse=True):
        accounts = sorted(set(groups[count]), key=str.casefold)
        account_chips = "".join(
            "<span style='display:inline-block;margin:3px 4px 2px 0;padding:3px 7px;"
            "border-radius:12px;background:#f1f5f9;color:#334155;font-size:10px;line-height:1.35'>"
            + escape(account) + "</span>"
            for account in accounts
        )
        detail_rows.append(
            "<div class='wallet-balance-row' style='padding:8px 0;border-top:1px solid #e2e8f0'>"
            f"<strong>{count:,} Snowflakes</strong> · {len(accounts)} account(s):"
            + "<div style='margin-top:3px'>" + account_chips + "</div></div>"
        )
    if unavailable:
        detail_rows.append(
            "<div style='padding:8px 0;border-top:1px solid #e2e8f0'><strong>Unavailable</strong> · "
            + escape(", ".join(sorted(set(unavailable), key=str.casefold)))
            + " (not treated as zero)</div>"
        )
    if not_checked:
        detail_rows.append(
            "<div style='padding:8px 0;border-top:1px solid #e2e8f0'><strong>Not checked</strong> · "
            + escape(", ".join(sorted(set(not_checked), key=str.casefold)))
            + "</div>"
        )
    if timestamps:
        detail_rows.append(
            "<p style='margin:8px 0 0;color:#64748b;font-size:11px'>Latest portal observation: "
            + escape(max(timestamps)) + "</p>"
        )
    return (
        "<section class='snowflake-wallet-section' style='margin:0 0 12px;padding:14px;border:1px solid #dbe4ef;border-radius:12px;background:#fff'>"
        "<div style='font-size:15px;font-weight:700;color:#172b4d'>Snowflake Wallet Balance</div>"
        "<div style='margin-top:5px;font-size:12px;color:#475569'>"
        + escape(value)
        + "</div><p style='margin:7px 0 0;color:#64748b;font-size:11px'>"
        "Direct read from the portal wallet header. This is the current balance, not the number of Daily Snowflake claims, "
        "and is never inferred from reward activity.</p>"
        + "".join(detail_rows)
        + "</section>"
    )



def render_unresolved_portal_claims_email_section(records: Any) -> str:
    """Render account-level Daily/Store portal claims not confirmed by this bot cycle.

    The portal does not expose claimant identity. These observations must remain
    actor-unknown and must not be credited as bot claims or treated as retry targets.
    """
    observations: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    rows = records if isinstance(records, list) else []

    def add(account: str, reward: str) -> None:
        key = (account.casefold(), reward.casefold())
        if key not in seen:
            seen.add(key)
            observations.append((account, reward))

    for row in rows:
        if not isinstance(row, dict):
            continue
        account = _text(row.get("account")) or "Unknown player"
        daily = row.get("daily") if isinstance(row.get("daily"), dict) else {}
        if _text(daily.get("state")).casefold() == "portal_claimed":
            add(account, "Daily Reward")

        store = row.get("store") if isinstance(row.get("store"), dict) else {}
        items = store.get("item_states") if isinstance(store.get("item_states"), list) else []
        for item in items:
            if not isinstance(item, dict):
                continue
            if _text(item.get("state")).casefold() != "already_claimed":
                continue
            reward = _text(item.get("name")) or f"Store reward #{_integer(item.get('index'))}"
            add(account, reward)

    if not observations:
        return ""

    observations.sort(key=lambda item: (item[0].casefold(), item[1].casefold()))
    rows_html = "".join(
        "<div style='padding:7px 0;border-top:1px solid #e2e8f0;font-size:12px;line-height:1.4'>"
        "<strong style='display:block;color:#253b5b'>" + escape(account) + "</strong>"
        "<span style='color:#475569'>" + escape(reward) + " · Actor unknown</span>"
        "</div>"
        for account, reward in observations
    )
    count = len(observations)
    return (
        "<section class='v2-section v2-portal-claims' "
        "style='margin-top:10px;padding:12px;border:1px solid #e2e8f0;border-radius:9px'>"
        "<h2 style='font-size:15px;margin:0 0 6px;color:#253b5b'>"
        + f"Unresolved portal-claimed rewards · {count} observation(s)</h2>"
        "<p style='margin:0 0 6px;color:#64748b;font-size:11px;line-height:1.45'>"
        "The portal showed these Daily/Store rewards as claimed, but there is no matching current-cycle "
        "bot confirmation. The portal does not identify the claimant, so these are not attributed to the "
        "player or counted as bot claims. This status is not a retry instruction.</p>"
        + rows_html
        + "</section>"
    )


def render_account_activity_section(
    records: Any,
    *,
    exclude_categories: set[str] | None = None,
    include_progression_balance_summary: bool = True,
    progression_only_scope: bool = False,
    include_progression_dashboard: bool = True,
    include_portal_claimed_summary: bool = True,
    include_verification_incomplete: bool = False,
) -> str:
    """Render category-first outcomes and only actionable account-level exceptions.

    exclude_categories is presentation-only and lets the email omit aggregate
    categories that are already rendered in their own detailed section.
    """
    excluded = {_text(label).casefold() for label in (exclude_categories or set())}
    rows = [row for row in records if isinstance(row, dict)] if isinstance(records, list) else []
    if not rows:
        return (
            "<section class='account-activity-section'>"
            "<h2>Reward Summary</h2>"
            "<p>No per-account activity records were available for this run.</p>"
            "</section>"
        )

    if progression_only_scope:
        excluded.update({
            "daily", "store", "daily reward", "gold daily", "cash daily", "luckyloon daily",
            "loyalty", "loyalty tier delivery", "loyalty program — lp progress",
            "promotions", "event rewards",
            "temporary rewards", "active temporary event", "temporary event context", "snowflake balance",
            "recovery results",
        })
    categories = [
        item for item in summarize_account_activity(rows)
        if _text(item.get("label")).casefold() not in excluded
    ]
    primary_categories = [item for item in categories if item.get("primary")]
    supplemental_categories = [item for item in categories if not item.get("primary")]
    def _category_cards(items):
        return "".join(
            "<div class='reward-category' style='padding:9px 10px;margin:0 0 6px;border:1px solid #e2e8f0;border-radius:8px'>"
            "<strong style='display:block;font-size:12px;color:#172b4d'>" + escape(item["label"]) + "</strong>"
            "<span style='display:block;margin-top:3px;font-size:12px;color:#334155'>" + escape(item["value"]) + "</span>"
            + ("<small style='display:block;margin-top:4px;font-size:11px;color:#64748b;line-height:1.4;white-space:pre-line'>" + escape(item["detail"]) + "</small>" if item.get("detail") else "")
            + "</div>"
            for item in items
        )
    scope_note = (
        "<p class='scope-note' style='margin:0 0 9px;color:#64748b;font-size:11px'>"
        "Progression-only inspection: Daily, standard Store, Promotions, temporary events "
        "and the Snowflake wallet were outside this run's scope.</p>"
        if progression_only_scope else ""
    )
    category_html = _category_cards(primary_categories)
    supplemental_html = (
        "<div class='supplemental-reward-summary' style='margin-top:8px'><strong style='font-size:11px;color:#64748b'>Supplemental activity</strong>"
        + _category_cards(supplemental_categories) + "</div>"
        if supplemental_categories else ""
    )

    progressions = [
        row.get("progression", {}) for row in rows
        if isinstance(row.get("progression"), dict)
    ]
    balance_rows = [
        item.get("grenades", {}) for item in progressions
        if isinstance(item.get("grenades"), dict) and item["grenades"].get("available")
    ]
    fresh_balance_rows = [
        item for item in balance_rows
        if _text(item.get("freshness")).startswith("Fresh")
    ]
    fresh_balance_passed = sum(
        1 for item in fresh_balance_rows if item.get("status") == "pass"
    )
    balance_below = sum(
        1 for item in balance_rows
        if item.get("status") in {"below_minimum", "counter_regressed"}
    )
    balance_above = sum(
        1 for item in fresh_balance_rows
        if item.get("status") == "pass" and item.get("count") is not None
        and item.get("minimum") is not None and _integer(item.get("count")) > _integer(item.get("minimum"))
    )
    balance_pending_baseline = sum(1 for item in balance_rows if item.get("status") == "pending_baseline")
    balance_not_validated = sum(1 for item in balance_rows if item.get("status") in {"not_validated", "status_not_retained"})

    portal_claimed: list[str] = []
    verification_incomplete_entries: list[str] = []
    actionable: dict[str, list[str]] = {
        "Daily": [], "Store": [], "Progression": [],
        "Loyalty": [], "Promotions": [], "Event rewards": [], "Run / recovery": [],
    }
    empty_scan_pending = 0
    pending_reinspection_details: dict[tuple[str, str], list[str]] = {}
    queued_attempts = sum(_integer(item.get("inspection_attempts")) for item in progressions)
    if queued_attempts == 0:
        queued_attempts = sum(1 for item in progressions if item.get("reinspection_attempted"))

    for row in rows:
        account = _text(row.get("account")) or "Unknown player"
        daily_item = row.get("daily") if isinstance(row.get("daily"), dict) else {}
        if _text(daily_item.get("state")) == "portal_claimed":
            portal_claimed.append(f"Daily — {account}")

        store_item = row.get("store") if isinstance(row.get("store"), dict) else {}
        store_states = store_item.get("item_states") if isinstance(store_item.get("item_states"), list) else []
        for reward in store_states:
            if not isinstance(reward, dict) or _text(reward.get("state")) != "already_claimed":
                continue
            reward_name = _text(reward.get("name")) or f"Store reward #{_integer(reward.get('index'))}"
            portal_claimed.append(f"{reward_name} — {account}")

        for key, label, item in (
            ("daily", "Daily", daily_item),
            ("store", "Store", store_item),
        ):
            state = _text(item.get("state"))
            if state == "portal_claimed":
                continue
            if item.get("attention_required"):
                status_label = _text(item.get("label")) or "Needs review"
                detail = _text(item.get("detail"))
                if (state in {"retry_queued", "claim_unconfirmed"} or "confirmation missing" in _text(item.get("label")).casefold()) and label == "Daily":
                    status_label = "Portal confirmation missing"
                elif (state in {"retry_queued", "claim_unconfirmed"} or "unconfirmed" in _text(item.get("label")).casefold()) and label == "Store":
                    match = re.search(r"Unconfirmed Store item\(s\):\s*([^.]*)", detail, re.I)
                    status_label = (
                        "Unconfirmed Store item(s) " + match.group(1).strip()
                        if match else "Store portal confirmation pending"
                    )
                actionable[label].append(account + " — " + status_label)

        pp = row.get("progression") if isinstance(row.get("progression"), dict) else {}
        if row.get("pending_reinspection"):
            outcome = _text(pp.get("outcome")).casefold()
            if pp.get("manual_attention_required"):
                if outcome == "overlay_blocked":
                    pending_detail = "Manual attention required · blocked by an on-screen popup or overlay"
                elif outcome == "empty_scan":
                    pending_detail = "Manual attention required · repeated empty scan"
                else:
                    pending_detail = "Manual attention required · Progression inspection"
            elif outcome == "overlay_blocked" or _text(pp.get("state")).casefold() == "blocked":
                pending_detail = "Blocked by an on-screen popup or overlay"
            elif (
                outcome == "empty_scan"
                or _text(pp.get("label")).casefold() == "pending · empty scan"
                or "no currently visible claimable reward" in _text(pp.get("detail")).casefold()
                or "no claimable reward card visible" in _text(pp.get("detail")).casefold()
            ):
                pending_detail = "No claimable reward card was visible · safe recheck pending"
            else:
                pending_detail = "Safe Progression inspection pending"
            pending_key = (pending_detail, "")
            pending_reinspection_details.setdefault(pending_key, []).append(account)
        if (
            pp.get("pending_inspection")
            and not pp.get("manual_attention_required")
            and (
                _text(pp.get("outcome")) == "empty_scan"
                or _text(pp.get("label")).casefold() == "pending · empty scan"
                or "no claimable reward card visible" in _text(pp.get("detail")).casefold()
            or "no currently visible claimable reward" in _text(pp.get("detail")).casefold()
            )
            and not (
                isinstance(pp.get("grenades"), dict)
                and pp["grenades"].get("status") in {"below_minimum", "counter_regressed"}
            )
        ):
            empty_scan_pending += 1
        elif pp.get("attention_required") or pp.get("manual_attention_required"):
            outcome = _text(pp.get("outcome")).casefold()
            grenade = pp.get("grenades") if isinstance(pp.get("grenades"), dict) else {}
            if pp.get("state") == "claim_unconfirmed":
                detail = "Claim confirmation unresolved · same reward card must show Delivered"
            elif outcome == "overlay_blocked" or pp.get("state") == "blocked":
                detail = (
                    "Blocked by an on-screen popup or overlay · manual attention required"
                    if pp.get("manual_attention_required")
                    else "Blocked by an on-screen popup or overlay"
                )
            elif pp.get("manual_attention_required"):
                detail = "Manual attention required"
            elif grenade.get("available") and grenade.get("status") in {"below_minimum", "counter_regressed"}:
                detail = "Grenade balance below expected minimum"
            else:
                raw_reason = _text(pp.get("detail"))
                error_type = next(
                    (token for token in ("RuntimeError", "TimeoutError", "WebDriverException", "ValueError")
                     if token.casefold() in raw_reason.casefold()),
                    "",
                )
                detail = "Inspection exception · " + error_type if error_type else "Progression inspection needs review"
            actionable["Progression"].append(account + " — " + detail)

        if row.get("loyalty_verification_incomplete"):
            unresolved_tiers = _integer(row.get("loyalty_unresolved_tier_count"))
            verification_incomplete_entries.append(
                account + " — " + str(unresolved_tiers)
                + " non-terminal Loyalty tier state(s); ambiguous states are not proof of Claimed or Locked"
            )
        elif row.get("loyalty_attention") or (
            _text(row.get("loyalty")) not in {"", "Not checked", "Not enrolled"}
            and (
                "pending" in _text(row.get("loyalty")).casefold()
                or "unconfirmed" in _text(row.get("loyalty")).casefold()
            )
        ):
            actionable["Loyalty"].append(account + " — Loyalty claim / inspection needs review")

        if "safety popup blocked" in _text(row.get("promotions")).casefold() or (
            "incomplete" in _text(row.get("promotions")).casefold()
        ):
            actionable["Promotions"].append(
                account + " — " + (
                    "Promotion popup blocked" if "safety popup blocked" in _text(row.get("promotions")).casefold()
                    else "Promotion scan incomplete"
                )
            )

        if "pending" in _text(row.get("events")).casefold():
            actionable["Event rewards"].append(account + " — Event reward needs review")
        if (
            _text(row.get("recovery"))
            and _text(row.get("recovery_status")).casefold() not in {"resolved", "not_required"}
        ):
            actionable["Run / recovery"].append(account + " — Recovery follow-up required")

        has_category_attention = (
            any(
                isinstance(row.get(k), dict) and row[k].get("attention_required")
                for k in ("daily", "store", "progression")
            )
            or (
                bool(row.get("loyalty_attention"))
                and not bool(row.get("loyalty_verification_incomplete"))
            )
        )
        has_promo_attention = (
            "safety popup blocked" in _text(row.get("promotions")).casefold()
            or "incomplete" in _text(row.get("promotions")).casefold()
        )
        has_event_attention = "pending" in _text(row.get("events")).casefold()
        if row.get("attention_required") and not (
            has_category_attention or has_promo_attention or has_event_attention
        ):
            run_reason = " ".join([
                _text(row.get("run_status")),
                _text(row.get("next_action")),
            ]).casefold()
            if "portal confirmation pending" in run_reason or "confirmation missing" in run_reason:
                detail = "Portal confirmation pending"
            elif "login" in run_reason:
                detail = "Login / processing failure"
            else:
                detail = "Run outcome needs review"
            actionable["Run / recovery"].append(account + " — " + detail)

    sections = []
    for label, entries in actionable.items():
        unique_entries = list(dict.fromkeys(entries))
        if unique_entries:
            account_rows = "".join(
                "<div style='display:inline-block;margin:3px 4px 2px 0;padding:4px 8px;"
                "border-radius:12px;background:#fff1f2;color:#7f1d1d;font-size:10px;line-height:1.35'>"
                + escape(entry) + "</div>"
                for entry in unique_entries
            )
            sections.append(
                "<div style='padding:9px 10px;margin:0 0 7px;border:1px solid #fecaca;"
                "border-radius:8px;background:#fffafa'>"
                "<strong style='font-size:11px;color:#991b1b'>"
                "<span style='color:#dc2626'>●</span> " + escape(label)
                + f" · {len(unique_entries)} item(s)</strong>"
                + "<div style='margin-top:4px'>" + account_rows + "</div></div>"
            )

    verification_incomplete_html = (
        "<div class='verification-incomplete' style='padding:9px 10px;margin:0 0 7px;"
        "border:1px solid #fde68a;border-radius:8px;background:#fffbeb;font-size:11px;color:#78350f'>"
        "<span style='color:#d97706'>●</span> "
        f"<strong>Verification Incomplete · {len(verification_incomplete_entries)} account(s)</strong>"
        "<div style='margin-top:4px'>"
        + "".join(
            "<div style='margin-top:3px'>" + escape(entry) + "</div>"
            for entry in list(dict.fromkeys(verification_incomplete_entries))
        )
        + "</div><p style='margin:5px 0 0;font-size:10px;color:#92400e'>"
        "Observation gaps only. No claim retry is scheduled and no ambiguous tier state is inferred as Claimed or Locked.</p></div>"
        if include_verification_incomplete and verification_incomplete_entries else ""
    )

    carried_balance_rows = len(balance_rows) - len(fresh_balance_rows)
    balance_summary_parts = [
        f"{len(balance_rows)} account(s) checked",
        f"{len(fresh_balance_rows)} readings captured in this run",
        f"{carried_balance_rows} carried forward from an earlier reading",
        f"{balance_below} below the expected minimum",
    ]
    if balance_above:
        balance_summary_parts.append(f"{balance_above} above the expected minimum")
    if balance_pending_baseline:
        balance_summary_parts.append(f"{balance_pending_baseline} awaiting a tracking baseline")
    if balance_not_validated:
        balance_summary_parts.append(f"{balance_not_validated} could not be validated")
    balance_summary = (
        "<div class='progression-balance-summary' style='margin-top:10px;padding:9px 10px;background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;font-size:11px'>"
        "<strong>Grenade balance vs expected minimum</strong><p style='margin:4px 0 0;color:#475569'>"
        + escape(" · ".join(balance_summary_parts))
        + "</p></div>"
        if include_progression_balance_summary and balance_rows else ""
    )
    pending_progression_count = sum(
        len(accounts) for accounts in pending_reinspection_details.values()
    )
    if empty_scan_pending:
        queue_note = (
            f"<p class='queue-note' style='font-size:11px;color:#64748b'>Progression reinspection queue: {empty_scan_pending} account(s) pending "
            f"after a valid empty scan. 0 Progression rewards confirmed in this run; {empty_scan_pending} "
            + ("account remains open" if empty_scan_pending == 1 else "accounts remain open")
            + ". No claimable reward card was visible in the captured scan; these remain queued for a later safe pass and are not account-level failures."
            + (
                f" {queued_attempts} queued reinspection "
                + ("attempt made." if queued_attempts == 1 else "attempts made.")
                if queued_attempts else ""
            ) + "</p>"
        )
    elif pending_progression_count:
        queue_note = (
            "<p class='queue-note' style='font-size:11px;color:#64748b'>"
            f"Progression reinspection queue: {pending_progression_count} account(s) pending. "
            "Confirmed claims remain credited; use another eligible safe inspection to check any remaining reward cards."
            "</p>"
        )
    else:
        queue_note = ""
    pending_reinspection_entries = []
    for (pending_detail, pending_action), accounts in sorted(
        pending_reinspection_details.items(),
        key=lambda item: (item[0][0].casefold(), item[0][1].casefold()),
    ):
        account_labels = ", ".join(sorted(set(accounts), key=str.casefold))
        entry = account_labels
        if pending_detail:
            entry += " — " + pending_detail
        if pending_action:
            entry += " Next: " + pending_action
        pending_reinspection_entries.append(entry)
    pending_reinspection_html = (
        "<div class='exception-group pending-reinspection' style='margin:0 0 9px;font-size:11px'>"
        "<strong>Pending Reinspection — safe follow-up</strong>"
        f"<span style='color:#92400e'> · {pending_progression_count} account(s)</span>"
        + (f"<span style='color:#92400e'> · {queued_attempts} inspection attempt(s)</span>" if queued_attempts else "")
        + "<div style='margin-top:4px'>" + "".join(
            "<div style='margin-top:3px'>" + escape(entry) + "</div>"
            for entry in pending_reinspection_entries
        ) + "</div></div>"
        if pending_reinspection_entries else ""
    )
    unresolved_portal_claims = list(dict.fromkeys(portal_claimed))
    unresolved_count = len(unresolved_portal_claims)
    visible_unresolved = unresolved_portal_claims[:12]
    claimed_chips = "".join(
        "<span style='display:inline-block;margin:3px 4px 2px 0;padding:3px 7px;"
        "border-radius:12px;background:#fef3c7;color:#78350f;font-size:10px;line-height:1.35'>"
        + escape(item) + "</span>"
        for item in visible_unresolved
    )
    if unresolved_count > len(visible_unresolved):
        claimed_chips += (
            "<span style='display:inline-block;margin:3px 4px 2px 0;padding:3px 7px;"
            "border-radius:12px;background:#fef3c7;color:#78350f;font-size:10px;line-height:1.35'>"
            + f"+{unresolved_count - len(visible_unresolved)} more" + "</span>"
        )
    portal_claimed_html = (
        "<div style='padding:8px 10px;margin:0 0 7px;border:1px solid #fde68a;"
        "border-radius:8px;background:#fffbeb;font-size:11px;color:#78350f'>"
        "<span style='color:#d97706'>●</span> "
        f"<strong>Unresolved portal-claimed rewards · {unresolved_count} observation(s)</strong>"
        " · actor unknown; no matching current-cycle bot confirmation was found."
        + "<div style='margin-top:3px'>" + claimed_chips + "</div></div>"
        if unresolved_portal_claims else ""
    )
    pending_account_chips = []
    for (pending_detail, _pending_action), accounts in sorted(
        pending_reinspection_details.items(),
        key=lambda item: item[0][0].casefold(),
    ):
        chips = "".join(
            "<span style='display:inline-block;margin:3px 4px 2px 0;padding:3px 7px;"
            "border-radius:12px;background:#fef3c7;color:#78350f;font-size:10px;line-height:1.35'>"
            + escape(account) + "</span>"
            for account in sorted(set(accounts), key=str.casefold)
        )
        pending_account_chips.append(
            "<div style='margin-top:4px'><strong>" + escape(pending_detail) + "</strong><br>" + chips + "</div>"
        )
    pending_run_attempts = sum(
        1 for item in progressions if item.get("reinspection_attempted")
    )
    pending_reinspection_html = (
        "<div style='padding:8px 10px;margin:0 0 7px;border:1px solid #fde68a;"
        "border-radius:8px;background:#fffbeb;font-size:11px;color:#78350f'>"
        "<span style='color:#d97706'>●</span> "
        "<strong>Pending Reinspection — safe follow-up</strong>"
        f"<strong style='margin-left:5px'>{pending_progression_count} account(s)</strong>"
        + (f"<span style='margin-left:5px'>{pending_run_attempts} reinspection attempt(s) this run</span>" if pending_run_attempts else "")
        + "<div style='margin-top:4px'>"
        + "".join(
            "<div style='margin-top:3px'>" + escape(entry) + "</div>"
            for entry in pending_reinspection_entries
        )
        + "</div>"
        + "<p style='margin:5px 0 0;font-size:10px;color:#92400e'>Another eligible safe inspection can check for remaining reward cards.</p>"
        + ("<p style='margin:5px 0 0;font-size:10px;color:#92400e'>A safe scan with no visible claimable card does not prove the inventory is empty.</p>" if empty_scan_pending else "")
        + "</div>"
        if pending_progression_count else ""
    )
    exceptions = (
        "<section class='report-exceptions' style='margin-top:12px;padding-top:10px;border-top:1px solid #e2e8f0'>"
        "<h3 style='font-size:14px;margin:0 0 8px'>Exceptions &amp; follow-up</h3>"
        + ("".join(sections) if sections else (
            "<div style='padding:9px 10px;border:1px solid #bbf7d0;border-radius:8px;"
            "background:#f0fdf4;font-size:11px;color:#166534'><span style='color:#16a34a'>●</span> "
            "No red Action Required flags; pending checks are listed separately.</div>"
        ))
        + verification_incomplete_html
        + (portal_claimed_html if include_portal_claimed_summary else "")
        + pending_reinspection_html + "</section>"
    )

    return (
        "<section class='account-activity-section'>"
        "<h2>Reward Summary</h2>"
        + scope_note
        + exceptions
        + "<div class='reward-categories' style='margin-top:8px'>" + category_html + "</div>"
        + supplemental_html
        + (_render_progression_milestone_dashboard(rows) if include_progression_dashboard else "")
        + balance_summary + "</section>"
    )
