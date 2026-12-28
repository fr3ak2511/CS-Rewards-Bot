"""Lossless, stateful orchestration for the three CS Rewards reporting streams.

This module is deliberately report-only. It consumes already-normalized account
activity and portal observations; it never opens a browser, claims rewards, changes
retry targets, or mutates the Progression inspection queue.

Stream checkpoints advance only after the corresponding SMTP delivery succeeds.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
import hashlib
import html
import json
import os
import re


SCHEMA_VERSION = 2
STORE_REWARDS = ("Gold Daily", "Cash Daily", "Luckyloon Daily")
REPORTABLE_FULL_ROSTER_RUNS = {
    "Primary Run",
    "Afternoon Full Run #1",
    "Evening Full Run #2",
}
REPORTABLE_RECOVERY_RUNS = {
    "Recovery Run",
    "Immediate Progression Recovery",
}
HARD_FAILURES = {"login failed", "error", "failed"}


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _text(value: Any, fallback: str = "") -> str:
    if value is None:
        return fallback
    value = str(value).strip()
    return value if value else fallback


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = int(str(value).replace(",", "").strip())
        return parsed if parsed >= 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def _safe(value: Any, fallback: str = "—") -> str:
    return html.escape(_text(value, fallback), quote=True)


def _account_key(player_id: Any) -> str:
    """Create a stable one-way key; raw Player IDs never enter report state."""
    normalized = _text(player_id).strip().upper()
    if not normalized:
        return ""
    return "acct_" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _player_suffix(player_id: Any) -> str:
    """Return the only account identifier allowed in report emails."""
    normalized = _text(player_id).strip()
    return normalized[-4:].upper() if len(normalized) >= 4 else "????"


def _safe_display_name(value: Any, player_id: Any) -> str:
    """Keep the IGN readable without echoing the account's full Player ID."""
    name = _text(value, "IGN unavailable")[:80]
    pid = _text(player_id).strip()
    if pid and pid.casefold() in name.casefold():
        name = re.sub(re.escape(pid), f"…{_player_suffix(pid)}", name, flags=re.IGNORECASE)
    return name


def _timestamp_epoch(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        # Event configuration uses Unix seconds. Millisecond values are normalized.
        return float(value) / 1000 if value > 10_000_000_000 else float(value)
    raw = _text(value)
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            # bot_meta stores IST wall-clock timestamps without an offset.
            parsed = parsed.replace(tzinfo=timezone(timedelta(hours=5, minutes=30)))
        return parsed.timestamp()
    except (TypeError, ValueError, OverflowError):
        return None


def _display_ist_timestamp(value: Any) -> str:
    """Render run timestamps in an unambiguous, readable IST format."""
    raw = _text(value)
    if not raw:
        return "Time unavailable"
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        ist = timezone(timedelta(hours=5, minutes=30))
        if parsed.tzinfo is None:
            # Historical run metadata may contain naive IST wall-clock values.
            parsed = parsed.replace(tzinfo=ist)
        else:
            parsed = parsed.astimezone(ist)
        return parsed.strftime("%d-%m-%Y %I:%M:%S %p IST")
    except (TypeError, ValueError, OverflowError):
        return raw


def _results_cover_roster(results: Any, roster: Any) -> bool:
    """Require exact one-to-one full Player-ID coverage for full-roster reporting."""
    result_rows = _list(results)
    roster_rows = _list(roster)
    if not result_rows or len(result_rows) != len(roster_rows):
        return False
    expected = [_account_key(_dict(item).get("player_id")) for item in roster_rows]
    actual = [_account_key(_dict(item).get("pid")) for item in result_rows]
    return (
        all(expected)
        and all(actual)
        and len(set(expected)) == len(expected)
        and len(set(actual)) == len(actual)
        and set(actual) == set(expected)
    )


def is_reportable_run(
    run_label: str,
    *,
    manual_daily_recovery: bool = False,
    manual_progression_recovery: bool = False,
    claim_test_only: bool = False,
    diagnostic_only: bool = False,
    recovery_mode: bool = False,
    manual_reporting_opt_in: bool = False,
    results: Any = None,
) -> bool:
    """Fail closed: only named production run modes with actual account results email."""
    label = _text(run_label)
    if diagnostic_only or claim_test_only or not _list(results):
        return False
    if label in REPORTABLE_FULL_ROSTER_RUNS:
        return True
    if label in REPORTABLE_RECOVERY_RUNS:
        return bool(recovery_mode)
    if label == "Manual Run":
        # Generic owner-started full runs require a separate explicit opt-in.
        # A manual recovery is permitted only when its exact recovery mode is set.
        return bool(manual_reporting_opt_in or (recovery_mode and (manual_daily_recovery or manual_progression_recovery)))
    return False


def is_morning_primary_run(run_label: str, *, recovery_mode: bool = False) -> bool:
    """Identify the morning Primary only for its phone-image attachment policy."""
    return _text(run_label) == "Primary Run" and not recovery_mode


def _default_account(player_id: str, reset_date: str) -> dict[str, Any]:
    return {
        "player_id_last4": _player_suffix(player_id),
        "display_name": "IGN unavailable",
        "last_processed_at": "",
        "last_processed_run": "",
        "reset_date": reset_date,
        "account_status": "Not yet observed",
        "attention_classification": "Not observed",
        "next_action": "",
        "daily": {"state": "not_observed", "detail": "No observation has been recorded.", "observed_at": "", "reset_date": ""},
        "store": {
            name: {"state": "not_observed", "detail": "No observation has been recorded.", "observed_at": "", "reset_date": ""}
            for name in STORE_REWARDS
        },
        "progression": {
            "state": "not_observed", "label": "Not yet observed", "detail": "",
            "observed_at": "", "grenades": {}, "inspection_attempts": 0,
            "slots_used": 0, "same_outcome_count": 0, "manual_attention_required": False,
        },
        "loyalty": {
            "status": "not_observed", "label": "Not yet observed",
            "profile": {}, "observed_at": "",
        },
        "promotions": {"items": {}, "scanned_at": ""},
        "events": {"programs": {}, "scanned_at": ""},
        "snowflake": {"state": "not_observed", "count": None, "observed_at": ""},
        "temporary_event_context": {},
        "preexisting_claims": [],
    }


def _merge_observed_field(
    target: dict[str, Any],
    source: dict[str, Any],
    *,
    observed_at: str,
    reset_date: str,
    run_id: str,
    run_label: str,
) -> None:
    target.update(deepcopy(source))
    target["observed_at"] = observed_at
    target["observed_run_id"] = str(run_id or "")
    target["observed_run_label"] = run_label
    target["reset_date"] = reset_date


def _is_excluded_first_purchaser_pack(item: Any) -> bool:
    row = _dict(item)
    labels = [
        row.get("title"), row.get("reward_name"), row.get("name"),
        row.get("card_text"),
    ]
    reward = row.get("reward")
    if isinstance(reward, list):
        labels.extend(reward)
    elif reward is not None:
        labels.append(reward)
    label = " ".join(_text(value) for value in labels if value is not None).casefold()
    normalized = re.sub(r"[^a-z0-9]+", " ", label).strip()
    return bool(re.search(r"\b(?:first|1st) purchaser pack\b", normalized))


def _promotion_identity(item: dict[str, Any]) -> str:
    stable = _text(item.get("key") or item.get("reward_id") or item.get("campaign_id"))
    title = _text(item.get("title") or item.get("reward_name"))
    return "promotion:" + (stable or title.casefold())


def _event_program_snapshot(item: dict[str, Any], observed_at: str) -> dict[str, Any]:
    program_id = _text(item.get("program_id"))
    name = _text(item.get("name"), program_id or "Event reward")
    end_at = item.get("end_at")
    end_epoch = _timestamp_epoch(end_at)
    tiers = {}
    for tier in _list(item.get("tiers")):
        tier = _dict(tier)
        threshold = _int(tier.get("threshold"))
        if threshold is None:
            continue
        tiers[str(threshold)] = {
            "threshold": threshold,
            "reward": deepcopy(_list(tier.get("reward"))),
            "status": _text(tier.get("status"), "unknown").casefold(),
            "claim_button_enabled": bool(tier.get("claim_button_enabled")),
            "source": "portal_event_rewards",
            "observed_at": observed_at,
        }
    for claim in _list(item.get("claims_this_run")):
        claim = _dict(claim)
        threshold = _int(claim.get("threshold"))
        if threshold is None:
            continue
        tiers.setdefault(str(threshold), {
            "threshold": threshold,
            "reward": deepcopy(_list(claim.get("reward"))),
        }).update({
            "status": "claimed_this_run",
            "source": "portal_event_rewards",
            "observed_at": observed_at,
        })
    status = _text(item.get("status"), "unknown").casefold()
    if status == "checked":
        status = "active"
    return {
        "program_id": program_id,
        "name": name,
        "slug": _text(item.get("slug")),
        "status": status,
        "balance": _int(item.get("balance")),
        "next_threshold": _int(item.get("next_threshold")),
        "tiers_total": _int(item.get("tiers_total")) or len(tiers),
        "tiers_delivered": _int(item.get("tiers_delivered")),
        "tiers": tiers,
        "end_at": end_at,
        "end_epoch": end_epoch,
        "retry_required": bool(item.get("retry_required")),
        "retry_thresholds": deepcopy(_list(item.get("retry_thresholds"))),
        "error": _text(item.get("error")),
        "observed_at": observed_at,
    }



def merge_reporting_state(
    *,
    roster: list[dict[str, Any]],
    results: list[dict[str, Any]],
    activity_records: list[dict[str, Any]],
    previous_state: Any,
    reset_date: str,
    observed_at: str,
    run_id: str,
    run_label: str,
    portal_claim_audit: Any = None,
) -> dict[str, Any]:
    """Merge only observations made by this run into a privacy-minimized roster state."""
    previous = _dict(previous_state)
    old_accounts = deepcopy(_dict(previous.get("accounts")))

    # Schema v1 used full Player IDs as dictionary keys and account fields. It was
    # never deployed, but this migration prevents a preview/test state from leaking
    # those identifiers into the v2 snapshot.
    accounts: dict[str, Any] = {}
    if previous.get("schema_version") == SCHEMA_VERSION:
        accounts = old_accounts
    elif previous.get("schema_version") == 1:
        for old_key, raw_account in old_accounts.items():
            raw_account = deepcopy(_dict(raw_account))
            legacy_pid = _text(raw_account.pop("player_id", "")) or _text(old_key)
            if not legacy_pid:
                continue
            key = _account_key(legacy_pid)
            raw_account["player_id_last4"] = _player_suffix(
                raw_account.get("player_id_last4") or legacy_pid
            )
            accounts[key] = raw_account

    # Keep raw IDs only in local variables for the duration of this merge. The
    # persisted roster and all account dictionary keys are SHA-256-derived.
    roster_ids: list[str] = []
    roster_keys: list[str] = []
    for raw in roster:
        raw = _dict(raw)
        pid = _text(raw.get("player_id")).upper()
        key = _account_key(pid)
        if not pid or not key or key in roster_keys:
            continue
        roster_ids.append(pid)
        roster_keys.append(key)
        if key not in accounts:
            accounts[key] = _default_account(pid, reset_date)
        accounts[key]["player_id_last4"] = _player_suffix(pid)
        accounts[key]["roster_status"] = "active"

    for key, raw_account in accounts.items():
        if key not in roster_keys:
            _dict(raw_account)["roster_status"] = "retired_or_removed_from_roster"

    # Activity rows preserve result order. Pair by index rather than suffix matching.
    for index, raw_result in enumerate(results):
        raw_result = _dict(raw_result)
        activity = _dict(activity_records[index]) if index < len(activity_records) else {}
        pid = _text(raw_result.get("pid")).upper()
        key = _account_key(pid)
        if not key:
            continue
        account = accounts.setdefault(key, _default_account(pid, reset_date))
        account["player_id_last4"] = _player_suffix(pid)

        name = _text(raw_result.get("display_name") or activity.get("display_name"))
        if name:
            account["display_name"] = _safe_display_name(name, pid)
        account["last_processed_at"] = observed_at
        account["last_processed_run"] = run_label
        account["last_run_id"] = str(run_id or "")
        account["reset_date"] = reset_date
        account["roster_status"] = "active" if key in roster_keys else "not_in_current_roster"
        account["account_status"] = _text(
            activity.get("account_status"),
            _text(raw_result.get("status"), "Status not recorded"),
        )
        account["attention_classification"] = _text(
            activity.get("attention_classification"), "Not classified"
        )
        account["next_action"] = _text(activity.get("next_action"))

        daily = _dict(activity.get("daily"))
        if _text(daily.get("state")) not in {"", "not_checked"}:
            _merge_observed_field(
                account["daily"], daily, observed_at=observed_at, reset_date=reset_date,
                run_id=run_id, run_label=run_label,
            )

        store = _dict(activity.get("store"))
        for item in _list(store.get("item_states")):
            item = _dict(item)
            reward_name = _text(item.get("name"))
            if reward_name not in STORE_REWARDS or _text(item.get("state")) == "not_checked":
                continue
            current = account["store"].setdefault(reward_name, {})
            _merge_observed_field(
                current, item, observed_at=observed_at, reset_date=reset_date,
                run_id=run_id, run_label=run_label,
            )

        progression = deepcopy(_dict(activity.get("progression")))
        progression_state = _text(progression.get("state"))
        has_progression_observation = progression_state not in {"", "not_checked"}
        if has_progression_observation:
            source_grenades = _dict(progression.get("grenades"))
            freshness = _text(source_grenades.get("freshness")).casefold()
            source_observation = _text(
                source_grenades.get("observed_at")
            )
            fresh_grenades_observed = bool(
                source_grenades.get("available") is True
                and source_grenades.get("count") is not None
                and not freshness.startswith("carried")
                and (freshness.startswith("fresh") or bool(source_observation))
            )
            old_grenades = deepcopy(_dict(account["progression"].get("grenades")))
            if not fresh_grenades_observed and old_grenades:
                # A fresh card inspection does not make an old balance fresh.
                progression["grenades"] = old_grenades
            progression["observed_at"] = observed_at
            progression["observed_run_id"] = str(run_id or "")
            progression["observed_run_label"] = run_label
            account["progression"].update(progression)
            if fresh_grenades_observed:
                account["progression"]["grenades"]["observed_at"] = (
                    source_observation or observed_at
                )
                account["progression"]["grenades"]["observed_run_id"] = str(run_id or "")
                account["progression"]["grenades"]["observed_run_label"] = run_label
        else:
            # A recovery outside Progression scope must not replace the inspection
            # state. A fresh Grenade read may still update the balance independently.
            grenades = _dict(progression.get("grenades"))
            freshness = _text(grenades.get("freshness")).casefold()
            source_observation = _text(
                grenades.get("observed_at")
            )
            fresh_grenades_observed = bool(
                grenades.get("available") is True
                and grenades.get("count") is not None
                and not freshness.startswith("carried")
                and (freshness.startswith("fresh") or bool(source_observation))
            )
            if fresh_grenades_observed:
                account["progression"]["grenades"] = deepcopy(grenades)
                account["progression"]["grenades"]["observed_at"] = source_observation or observed_at
                account["progression"]["grenades"]["observed_run_id"] = str(run_id or "")
                account["progression"]["grenades"]["observed_run_label"] = run_label

        loyalty_profile = _dict(activity.get("loyalty_profile"))
        loyalty_status = _text(loyalty_profile.get("status"), "not_checked")
        if loyalty_status != "not_checked":
            prior_profile = deepcopy(_dict(account["loyalty"].get("profile")))
            same_reported_run = bool(run_id and _text(previous.get("run_id")) == str(run_id))
            prior_run_id = (
                _text(previous.get("previous_run_id"))
                if same_reported_run else _text(previous.get("run_id"))
            )
            if not same_reported_run:
                if prior_run_id and _text(prior_profile.get("observed_run_id")) == prior_run_id:
                    account["loyalty"]["previous_run_profile"] = prior_profile
                    account["loyalty"]["previous_run_profile_run_id"] = prior_run_id
                else:
                    account["loyalty"]["previous_run_profile"] = {}
                    account["loyalty"]["previous_run_profile_run_id"] = prior_run_id
            account["loyalty"]["previous_run_id"] = prior_run_id
            account["loyalty"]["status"] = loyalty_status
            account["loyalty"]["label"] = _text(activity.get("loyalty"))
            account["loyalty"]["observed_at"] = observed_at
            account["loyalty"]["observed_run_id"] = str(run_id or "")
            account["loyalty"]["observed_run_label"] = run_label
            if loyalty_status == "observed":
                profile = deepcopy(loyalty_profile)
                profile["observed_run_id"] = str(run_id or "")
                profile["observed_run_label"] = run_label
                profile["previous_run_id"] = _text(
                    account["loyalty"].get("previous_run_id")
                )
                account["loyalty"]["profile"] = profile
            elif prior_profile:
                account["loyalty"]["last_observed_profile"] = prior_profile

        if raw_result.get("promotion_scan_completed") is True:
            promo_items = deepcopy(_dict(account.get("promotions")).get("items"))
            source_promotions = raw_result.get("promotion_summary_observations")
            # Fail closed: only the existing Email V2-approved free-offer projection
            # may enter this reporting state. Never fall back to raw scanner output,
            # which can contain paid/discounted or otherwise non-reportable cards.
            if not isinstance(source_promotions, list):
                source_promotions = []
            for item in _list(source_promotions):
                item = _dict(item)
                if not item:
                    continue
                identity = _promotion_identity(item)
                previous_promotion = _dict(promo_items.get(identity))
                same_promotion_cycle = bool(
                    _text(item.get("cycle_key") or item.get("campaign_id") or item.get("key") or identity)
                    == _text(previous_promotion.get("cycle_key") or previous_promotion.get("campaign_id") or previous_promotion.get("key") or identity)
                )
                bot_confirmed_history = bool(
                    same_promotion_cycle and (
                        previous_promotion.get("bot_confirmed") is True
                        or _text(previous_promotion.get("status")).casefold() == "claimed_this_run"
                    )
                )
                promotion_record = {
                    "identity": identity,
                    "bot_confirmed": bot_confirmed_history
                    or _text(item.get("status")).casefold() == "claimed_this_run",
                    "title": _text(item.get("title") or item.get("reward_name"), "Promotion"),
                    "status": _text(item.get("status"), "unknown").casefold(),
                    "key": _text(item.get("key")),
                    "campaign_id": _text(item.get("campaign_id")),
                    "cycle_key": _text(item.get("cycle_key") or item.get("campaign_id") or item.get("key") or identity),
                    "cycle_scope": _text(item.get("cycle_scope") or ("campaign" if _text(item.get("campaign_id")) else "promotion_identity")),
                    "event_id": _text(item.get("event_id")),
                    "event_name": _text(item.get("event_name")),
                    "reward_id": _text(item.get("reward_id")),
                    "reward_name": _text(item.get("reward_name")),
                    "quantity": _int(item.get("reward_quantity") or item.get("quantity")),
                    "unit": _text(item.get("reward_unit") or item.get("unit")),
                    "expires_at": item.get("expires_at") or item.get("available_until") or item.get("event_end_at"),
                    "attribution": _text(item.get("attribution")),
                    "attribution_basis": _text(item.get("attribution_basis")),
                    "source": _text(item.get("source")),
                    "observed_at": observed_at,
                    "observed_run_id": str(run_id or ""),
                    "observed_run_label": run_label,
                }
                promo_items[identity] = promotion_record
            account["promotions"] = {
                "items": promo_items,
                "scanned_at": observed_at,
                "observed_run_id": str(run_id or ""),
                "observed_run_label": run_label,
            }

        raw_events = raw_result.get("event_rewards")
        mode = _text(raw_result.get("processing_mode"), "full_claim")
        hard_failure = _text(raw_result.get("status")).casefold() in HARD_FAILURES
        if isinstance(raw_events, list) and mode in {"full_claim", "backup_reconciliation"} and not hard_failure:
            programs = deepcopy(_dict(account["events"].get("programs")))
            for item in raw_events:
                item = _dict(item)
                program_id = _text(item.get("program_id"))
                if not program_id:
                    continue
                program_snapshot = _event_program_snapshot(item, observed_at)
                program_snapshot["observed_run_id"] = str(run_id or "")
                program_snapshot["observed_run_label"] = run_label
                previous_program = _dict(programs.get(program_id))
                same_cycle = bool(
                    _text(program_snapshot.get("cycle_key") or program_id)
                    and _text(program_snapshot.get("cycle_key") or program_id)
                    == _text(previous_program.get("cycle_key") or program_id)
                )
                previous_tiers = _dict(previous_program.get("tiers"))
                # Preserve exact bot attribution when later portal observations
                # change the visible label from Claimed-this-run to Delivered.
                for reward_key, raw_tier in _dict(program_snapshot.get("tiers")).items():
                    tier_record = _dict(raw_tier)
                    previous_tier = _dict(previous_tiers.get(reward_key))
                    prior_bot_confirmation = bool(
                        same_cycle and (
                            previous_tier.get("bot_confirmed") is True
                            or _text(previous_tier.get("status")).casefold() == "claimed_this_run"
                        )
                    )
                    if prior_bot_confirmation and _text(tier_record.get("status")).casefold() in {
                        "claimed_this_run", "portal_claimed", "already_claimed", "delivered",
                    }:
                        tier_record["bot_confirmed"] = True
                        tier_record["bot_confirmation_source"] = "prior_same_cycle_report_observation"
                    tier_record["cycle_key"] = _text(
                        tier_record.get("cycle_key")
                        or program_snapshot.get("cycle_key")
                        or program_id
                    )
                    tier_record["cycle_scope"] = (
                        "daily_reset"
                        if _text(program_snapshot.get("linkage_basis"))
                        == "owner_confirmed_shared_claim_state_on_store_and_event_page"
                        else "event_cycle"
                    )
                    tier_record["observed_run_id"] = str(run_id or "")
                    tier_record["observed_run_label"] = run_label
                programs[program_id] = program_snapshot
            account["events"] = {
                "programs": programs,
                "scanned_at": observed_at,
                "observed_run_id": str(run_id or ""),
                "observed_run_label": run_label,
            }

        # These rows have already passed account_activity_report's explicit
        # event/reward identity + portal source/timestamp contract. A specifically
        # owner-confirmed Store/event shared claim may populate one event reward
        # row even though it is not a complete event-inventory scan.
        temporary_rewards = _list(activity.get("temporary_rewards"))
        if temporary_rewards:
            programs = deepcopy(_dict(account["events"].get("programs")))
            promo_items = deepcopy(_dict(_dict(account.get("promotions")).get("items")))
            for item in temporary_rewards:
                item = _dict(item)
                event_id = _text(item.get("event_id"))
                reward_id = _text(item.get("reward_id"))
                source = _text(item.get("source")).casefold()
                reward_observed_at = _text(item.get("observed_at"))
                if not event_id or not reward_id or not source.startswith("portal_") or not reward_observed_at:
                    continue
                time_remaining = _text(item.get("time_remaining"))
                timer_match = re.search(r"(\d+)\s*d(?:ays?)?\s*(\d+)\s*h(?:ours?)?", time_remaining, re.IGNORECASE)
                if timer_match:
                    hours_left = int(timer_match.group(1)) * 24 + int(timer_match.group(2))
                    # A day/hour countdown can display 0d 0h before the actual end.
                    # Only explicit end metadata may close an event; timer alone
                    # supports Active / Ending soon, never a definitive Ended state.
                    lifecycle = "ending_soon" if hours_left <= 72 else "active"
                else:
                    lifecycle = "verification_unavailable"
                program = programs.setdefault(event_id, {
                    "program_id": event_id,
                    "name": _text(item.get("event_name"), event_id),
                    "status": lifecycle,
                    "tiers": {},
                })
                daily_shared_reward = (
                    _text(item.get("linkage_basis"))
                    == "owner_confirmed_shared_claim_state_on_store_and_event_page"
                )
                reward_cycle_key = (
                    _text(reset_date)
                    if daily_shared_reward
                    else _text(item.get("cycle_key") or item.get("event_period") or item.get("event_start_at") or event_id)
                )
                previous_program = _dict(program)
                same_reward_cycle = bool(
                    reward_cycle_key
                    and reward_cycle_key == _text(previous_program.get("cycle_key"))
                )
                program["status"] = lifecycle
                program.update({
                    "cycle_key": reward_cycle_key,
                    "event_start_at": _text(item.get("event_start_at")),
                    "event_period": _text(item.get("event_period")),
                    "time_remaining": time_remaining,
                    "estimated_end_at": _text(item.get("event_end_estimate_at")),
                    "estimated_end_precision": _text(item.get("event_end_estimate_precision")),
                    "lifecycle_status": lifecycle,
                    "linkage_basis": _text(item.get("linkage_basis")),
                })
                previous_tier = _dict(_dict(previous_program.get("tiers")).get(reward_id))
                reward_status = _text(item.get("status"), "unknown").casefold()
                prior_bot_confirmation = bool(
                    same_reward_cycle and (
                        previous_tier.get("bot_confirmed") is True
                        or _text(previous_tier.get("status")).casefold() == "claimed_this_run"
                    )
                )
                program.setdefault("tiers", {})[reward_id] = {
                    "cycle_key": reward_cycle_key,
                    "cycle_scope": "daily_reset" if daily_shared_reward else "event_cycle",
                    "bot_confirmed": prior_bot_confirmation or reward_status == "claimed_this_run",
                    "bot_confirmation_source": (
                        "prior_same_cycle_report_observation" if prior_bot_confirmation else
                        "current_run_portal_confirmation" if reward_status == "claimed_this_run" else ""
                    ),
                    "threshold": reward_id,
                    "reward": [_text(item.get("reward_name"))],
                    "status": reward_status,
                    "quantity": _int(item.get("reward_quantity") or item.get("quantity")),
                    "unit": _text(item.get("reward_unit") or item.get("unit")),
                    "attribution": _text(item.get("attribution")),
                    "attribution_basis": _text(item.get("attribution_basis") or item.get("linkage_basis")),
                    "source": source,
                    "observed_at": reward_observed_at,
                    "time_remaining": time_remaining,
                    "estimated_end_at": _text(item.get("event_end_estimate_at")),
                    "estimated_end_precision": _text(item.get("event_end_estimate_precision")),
                    "event_start_at": _text(item.get("event_start_at")),
                    "event_period": _text(item.get("event_period")),
                    "observed_run_id": str(run_id or ""),
                    "observed_run_label": run_label,
                }
                program["observed_at"] = reward_observed_at
                program["observed_run_id"] = str(run_id or "")
                program["observed_run_label"] = run_label
                source_promo_id = _text(item.get("source_promotion_identity"))
                if source_promo_id and source_promo_id in promo_items:
                    promo_items[source_promo_id]["linked_to_event"] = True
            account["events"] = {
                "programs": programs,
                "scanned_at": observed_at,
                "observed_run_id": str(run_id or ""),
                "observed_run_label": run_label,
            }
            if promo_items != _dict(_dict(account.get("promotions")).get("items")):
                account["promotions"]["items"] = promo_items

        snowflake = _dict(activity.get("snowflake_balance"))
        if _text(snowflake.get("state")) == "observed" and snowflake.get("count") is not None:
            account["snowflake"] = {
                "state": "observed",
                "count": _int(snowflake.get("count")),
                "observed_at": _text(snowflake.get("observed_at"), observed_at),
                "observed_run_id": str(run_id or ""),
                "observed_run_label": run_label,
            }
        elif _text(snowflake.get("state")) == "unavailable":
            account["snowflake"]["latest_observation_status"] = "unavailable"
            account["snowflake"]["latest_attempt_at"] = observed_at
            account["snowflake"]["latest_attempt_run_id"] = str(run_id or "")
            account["snowflake"]["latest_attempt_run_label"] = run_label

        context = _dict(activity.get("temporary_event_context"))
        if (
            _text(context.get("status")).casefold() == "observed"
            and _text(context.get("source")).casefold().startswith("portal_")
            and _text(context.get("event_id"))
            and _text(context.get("event_name"))
            and _text(context.get("observed_at"))
        ):
            account["temporary_event_context"] = {
                "status": "observed",
                "source": _text(context.get("source")),
                "event_id": _text(context.get("event_id")),
                "event_name": _text(context.get("event_name")),
                "event_path": _text(context.get("event_path")),
                "time_remaining": _text(context.get("time_remaining")),
                "observed_at": _text(context.get("observed_at")),
                "observed_run_id": str(run_id or ""),
                "observed_run_label": run_label,
            }
        elif _text(context.get("status")).casefold() == "unavailable":
            # Keep the latest evidence state. A missing/ambiguous event link is
            # not proof that the event ended or that no other event is active.
            account["temporary_event_context"] = {
                "status": "unavailable",
                "source": _text(context.get("source")) or "portal_dom_navigation",
                "reason": _text(context.get("reason")),
                "observed_at": _text(context.get("observed_at"), observed_at),
                "observed_run_id": str(run_id or ""),
                "observed_run_label": run_label,
            }
            programs = deepcopy(_dict(_dict(account.get("events")).get("programs")))
            changed_event_status = False
            for program in programs.values():
                if _text(_dict(program).get("linkage_basis")) != "owner_confirmed_shared_claim_state_on_store_and_event_page":
                    continue
                program["status"] = "verification_unavailable"
                program["lifecycle_status"] = "verification_unavailable"
                program["time_remaining"] = ""
                program["estimated_end_at"] = ""
                program["estimated_end_precision"] = ""
                changed_event_status = True
            if changed_event_status:
                account["events"]["programs"] = programs

    # The source audit legitimately contains full IDs in runtime-state. The report
    # projection hashes account keys and strips raw identifiers before persistence.
    audit = _dict(portal_claim_audit)
    observations = _dict(audit.get("observations"))
    audit_by_player: dict[str, dict[str, dict[str, Any]]] = {}

    def claim_key(event: dict[str, Any]) -> str:
        category = _text(event.get("reward_category")).casefold()
        scope = _text(event.get("cycle_scope"))
        cycle = _text(event.get("cycle_key"))
        if not cycle:
            cycle = _text(event.get("reset_date"), reset_date)
        reward = _text(event.get("reward_key") or event.get("reward_name")).casefold()
        return "|".join((category, scope, cycle, reward))

    def normalize_claim(event: dict[str, Any], *, pid: str = "") -> dict[str, Any]:
        return {
            "player_id_last4": _player_suffix(pid or event.get("player_id") or event.get("player_id_last4")),
            "reward_category": _text(event.get("reward_category")),
            "reward_name": _text(event.get("reward_name") or event.get("reward_key")),
            "reward_key": _text(event.get("reward_key")),
            "actor": _text(event.get("actor"), "attribution_unresolved"),
            "attribution_basis": _text(event.get("attribution_basis")),
            "cycle_scope": _text(event.get("cycle_scope")),
            "cycle_key": _text(event.get("cycle_key")),
            "reset_date": _text(event.get("reset_date")),
            "first_observed_at": _text(event.get("first_observed_at_ist") or event.get("first_observed_at")),
            "last_observed_at": _text(event.get("last_observed_at_ist") or event.get("last_observed_at")),
            "observation_count": _int(event.get("observation_count")) or 1,
            "first_observed_run_label": _text(event.get("first_observed_run_label") or event.get("run_label")),
            "last_observed_run_label": _text(event.get("last_observed_run_label") or event.get("run_label")),
            "last_observed_run_id": _text(event.get("last_observed_run_id")),
            "source": _text(event.get("source")),
        }

    for raw_event in observations.values():
        event = _dict(raw_event)
        pid = _text(event.get("player_id")).upper()
        key = _account_key(pid)
        if not key:
            continue
        normalized = normalize_claim(event, pid=pid)
        audit_by_player.setdefault(key, {})[claim_key(normalized)] = normalized

    for raw_result in results:
        result = _dict(raw_result)
        pid = _text(result.get("pid")).upper()
        key = _account_key(pid)
        if not key:
            continue
        for raw_event in _list(result.get("preexisting_portal_claims")):
            event = _dict(raw_event)
            event_pid = _text(event.get("player_id"), pid).upper()
            if event_pid != pid:
                continue
            claim_id = claim_key(event)
            existing = _dict(audit_by_player.setdefault(key, {}).get(claim_id))
            new_claim = normalize_claim(event, pid=pid)
            if existing:
                # Prefer the detailed run-level two-actor classification but keep
                # the global ledger's first/latest observation coverage.
                for field in ("first_observed_at", "first_observed_run_label", "source"):
                    if not new_claim.get(field):
                        new_claim[field] = existing.get(field)
                new_claim["last_observed_at"] = (
                    new_claim.get("last_observed_at") or existing.get("last_observed_at")
                )
                new_claim["last_observed_run_label"] = (
                    new_claim.get("last_observed_run_label") or existing.get("last_observed_run_label")
                )
                new_claim["last_observed_run_id"] = (
                    new_claim.get("last_observed_run_id") or existing.get("last_observed_run_id")
                )
                new_claim["observation_count"] = max(
                    _int(new_claim.get("observation_count")) or 1,
                    _int(existing.get("observation_count")) or 1,
                )
            audit_by_player[key][claim_id] = new_claim

    for key, account in accounts.items():
        previous_claims = {
            claim_key(_dict(item)): deepcopy(_dict(item))
            for item in _list(account.get("preexisting_claims"))
        }
        previous_claims.update(audit_by_player.get(key, {}))
        account["preexisting_claims"] = list(previous_claims.values())

    previous_run_id = _text(previous.get("run_id"))
    if previous_run_id == str(run_id or ""):
        previous_run_id = _text(previous.get("previous_run_id"))
    return {
        "schema_version": SCHEMA_VERSION,
        "reset_date": reset_date,
        "run_id": str(run_id or ""),
        "previous_run_id": previous_run_id,
        "run_label": run_label,
        "observed_at": observed_at,
        "configured_account_keys": roster_keys,
        "configured_player_count": len(roster_keys),
        "stream_cursors": deepcopy(_dict(previous.get("stream_cursors"))),
        "accounts": accounts,
    }

def _progression_value(account: dict[str, Any]) -> dict[str, Any]:
    pp = _dict(account.get("progression"))
    grenades = _dict(pp.get("grenades"))
    return {
        "state": _text(pp.get("state"), "not_observed"),
        "label": _text(pp.get("label")),
        "detail": _text(pp.get("detail")),
        "grenades": grenades,
        "observed_at": _text(pp.get("observed_at")),
        "observed_run_id": _text(pp.get("observed_run_id")),
        "observed_run_label": _text(pp.get("observed_run_label")),
        "attempts": _int(pp.get("inspection_attempts")) or 0,
        "slots_used": _int(pp.get("slots_used")) or 0,
        "same_outcome_count": _int(pp.get("same_outcome_count")) or 0,
        "manual_attention_required": bool(pp.get("manual_attention_required")),
    }


def _loyalty_value(account: dict[str, Any]) -> dict[str, Any]:
    loyalty = _dict(account.get("loyalty"))
    profile = _dict(loyalty.get("profile"))
    last = _dict(loyalty.get("last_observed_profile"))
    if _text(loyalty.get("status")) != "observed" and last:
        profile = last
    return {
        "status": _text(loyalty.get("status"), "not_observed"),
        "label": _text(loyalty.get("label")),
        "observed_at": _text(profile.get("observed_at") or loyalty.get("observed_at")),
        "observed_run_id": _text(profile.get("observed_run_id") or loyalty.get("observed_run_id")),
        "observed_run_label": _text(profile.get("observed_run_label") or loyalty.get("observed_run_label")),
        "latest_check_at": _text(loyalty.get("observed_at")),
        "latest_check_run_label": _text(loyalty.get("observed_run_label")),
        "lp_balance": _int(profile.get("lp_balance")),
        "lp_balance_status": _text(profile.get("lp_balance_status")),
        "current_level": _text(profile.get("current_level")),
        "next_level_threshold": _int(profile.get("next_level_threshold")),
        "program_title": _text(profile.get("program_title")),
        "ends_in_text": _text(profile.get("ends_in_text")),
        "tiers": deepcopy(_list(profile.get("tiers")),),
    }



def _pp_loyalty_snapshot(state: dict[str, Any]) -> dict[str, Any]:
    accounts = {}
    for key, raw in _dict(state.get("accounts")).items():
        account = _dict(raw)
        accounts[key] = {
            "player_id_last4": _text(account.get("player_id_last4"), "????"),
            "display_name": _text(account.get("display_name"), "IGN unavailable"),
            "progression": _progression_value(account),
            "loyalty": _loyalty_value(account),
        }
    return {
        "schema_version": SCHEMA_VERSION,
        "reset_date": _text(state.get("reset_date")),
        "accounts": accounts,
    }


def _temporary_snapshot(state: dict[str, Any], now_epoch: float) -> dict[str, Any]:
    """Build event/campaign-scoped snapshots without linking page context to rewards."""
    campaigns: dict[str, dict[str, Any]] = {}

    def campaign_for(identity: str, title: str, kind: str) -> dict[str, Any]:
        return campaigns.setdefault(identity, {
            "identity": identity,
            "title": title or identity,
            "kind": kind,
            "accounts": {},
        })

    def add_item(campaign: dict[str, Any], account_key: str, account: dict[str, Any],
                 item_identity: str, item: dict[str, Any]) -> None:
        account_row = campaign["accounts"].setdefault(account_key, {
            "player_id_last4": _text(account.get("player_id_last4"), "????"),
            "display_name": _text(account.get("display_name"), "IGN unavailable"),
            "items": {},
        })
        account_row["items"][item_identity] = deepcopy(item)

    for account_key, raw in _dict(state.get("accounts")).items():
        account = _dict(raw)
        for identity, raw_item in _dict(_dict(account.get("promotions")).get("items")).items():
            item = deepcopy(_dict(raw_item))
            if not item or _is_excluded_first_purchaser_pack(item) or item.get("linked_to_event") is True:
                continue
            expiry = _timestamp_epoch(item.get("expires_at"))
            if expiry is not None and now_epoch >= expiry:
                item["status"] = "expired"
            title = _text(item.get("title"), "Store promotion")
            campaign_key = (
                "promotion-campaign:" + _text(item.get("campaign_id"))
                if _text(item.get("campaign_id"))
                else "promotion:" + _text(item.get("key"), _text(identity))
            )
            campaign = campaign_for(campaign_key, title, "Free Store Promotion")
            item.update({
                "kind": "Free Store Promotion",
                "identity": _text(identity),
                "title": title,
                "cycle_key": _text(item.get("cycle_key") or item.get("campaign_id") or item.get("key") or identity),
                "cycle_scope": _text(item.get("cycle_scope") or ("campaign" if _text(item.get("campaign_id")) else "promotion_identity")),
                "quantity": _int(item.get("quantity")),
                "unit": _text(item.get("unit")),
            })
            add_item(campaign, account_key, account, _text(identity), item)

        programs = _dict(_dict(account.get("events")).get("programs"))
        for program_id, raw_program in programs.items():
            program = deepcopy(_dict(raw_program))
            if not program:
                continue
            end_at = program.get("end_at")
            end_epoch = _timestamp_epoch(end_at or program.get("end_epoch"))
            status = _text(program.get("status"), "unknown")
            tiers = {
                key: value for key, value in deepcopy(_dict(program.get("tiers"))).items()
                if not _is_excluded_first_purchaser_pack(value)
            }
            if end_epoch is not None and now_epoch >= end_epoch:
                status = "expired"
                for tier in tiers.values():
                    tier = _dict(tier)
                    if _text(tier.get("status")) not in {"delivered", "claimed_this_run"}:
                        tier["status"] = "expired_or_unavailable_after_event_end"
            campaign_key = "event:" + _text(program_id)
            campaign_kind = (
                "Verified Temporary Event"
                if _text(program.get("linkage_basis")) else "Configured Event Reward"
            )
            campaign = campaign_for(
                campaign_key, _text(program.get("name"), _text(program_id)),
                campaign_kind,
            )
            item = {
                "kind": campaign_kind,
                "identity": _text(program_id),
                "title": _text(program.get("name"), _text(program_id)),
                "status": status,
                "balance": program.get("balance"),
                "next_threshold": program.get("next_threshold"),
                "end_at": end_at,
                "event_start_at": _text(program.get("event_start_at")),
                "event_period": _text(program.get("event_period")),
                "time_remaining": _text(program.get("time_remaining")),
                "estimated_end_at": _text(program.get("estimated_end_at")),
                "estimated_end_precision": _text(program.get("estimated_end_precision")),
                "cycle_key": _text(program.get("cycle_key") or program_id),
                "lifecycle_status": _text(program.get("lifecycle_status") or status),
                "linkage_basis": _text(program.get("linkage_basis")),
                "tiers": tiers,
                "observed_at": _text(program.get("observed_at")),
                "observed_run_id": _text(program.get("observed_run_id")),
                "observed_run_label": _text(program.get("observed_run_label")),
                "retry_required": bool(program.get("retry_required")),
            }
            # For the owner-confirmed Daily Snowflake mapping, the verified
            # reward row below already carries the event name, lifecycle and
            # date/countdown fields. Do not also emit a duplicate programme row.
            if not _text(program.get("linkage_basis")):
                add_item(campaign, account_key, account, "programme:" + _text(program_id), item)

            # Only rows carrying explicit portal reward-source evidence are
            # rendered as reward records. Sidebar context remains separate.
            for reward_id, raw_tier in tiers.items():
                tier = _dict(raw_tier)
                if not _text(tier.get("source")).casefold().startswith("portal_"):
                    continue
                if not _text(reward_id) or not _text(tier.get("observed_at")):
                    continue
                tier_item = {
                    **deepcopy(tier),
                    "kind": "Temporary Event Reward",
                    "identity": _text(reward_id),
                    "title": _text(_list(tier.get("reward"))[0]) if _list(tier.get("reward")) else _text(reward_id),
                    "status": _text(tier.get("status"), "unknown"),
                    "quantity": _int(tier.get("quantity")),
                    "unit": _text(tier.get("unit")),
                    "event_start_at": _text(tier.get("event_start_at") or program.get("event_start_at")),
                    "event_period": _text(tier.get("event_period") or program.get("event_period")),
                    "time_remaining": _text(tier.get("time_remaining") or program.get("time_remaining")),
                    "estimated_end_at": _text(tier.get("estimated_end_at") or program.get("estimated_end_at")),
                    "estimated_end_precision": _text(tier.get("estimated_end_precision") or program.get("estimated_end_precision")),
                    "lifecycle_status": _text(program.get("lifecycle_status") or status),
                    "event_id": _text(program_id),
                    "event_name": _text(program.get("name"), _text(program_id)),
                    "cycle_key": (
                        _text(state.get("reset_date"))
                        if _text(program.get("linkage_basis"))
                        == "owner_confirmed_shared_claim_state_on_store_and_event_page"
                        else _text(tier.get("cycle_key") or program.get("cycle_key") or program_id)
                    ),
                    "cycle_scope": (
                        "daily_reset"
                        if _text(program.get("linkage_basis"))
                        == "owner_confirmed_shared_claim_state_on_store_and_event_page"
                        else "event_cycle"
                    ),
                    "bot_confirmed": tier.get("bot_confirmed") is True,
                    "reward_id": _text(reward_id),
                    "reward_name": _text(_list(tier.get("reward"))[0]) if _list(tier.get("reward")) else _text(reward_id),
                }
                add_item(campaign, account_key, account, "reward:" + _text(reward_id), tier_item)

        context = _dict(account.get("temporary_event_context"))
        if (
            _text(context.get("status")).casefold() == "observed"
            and _text(context.get("event_id"))
            and _text(context.get("event_name"))
            and _text(context.get("source")).casefold().startswith("portal_")
        ):
            event_id = _text(context.get("event_id"))
            linked_program = _dict(
                _dict(_dict(account.get("events")).get("programs")).get(event_id)
            )
            if _text(linked_program.get("linkage_basis")) == "owner_confirmed_shared_claim_state_on_store_and_event_page":
                # The page context is already represented by the linked event/reward
                # campaign; do not create a second unlinked copy of the same event.
                continue
            campaign_key = "event-context:" + event_id
            campaign = campaign_for(
                campaign_key, _text(context.get("event_name")), "Event Page Context — unlinked"
            )
            context_item = {
                "kind": "Event Page Context",
                "identity": "event-page-context:" + event_id,
                "title": _text(context.get("event_name")),
                "status": "page_detected_reward_inventory_not_checked",
                "linkage": "reward linkage not established",
                "inventory_status": "not_checked",
                "time_remaining": _text(context.get("time_remaining")),
                "observed_at": _text(context.get("observed_at")),
                "observed_run_id": _text(context.get("observed_run_id")),
                "observed_run_label": _text(context.get("observed_run_label")),
                "source": _text(context.get("source")),
            }
            add_item(campaign, account_key, account, "context:" + event_id, context_item)

    return {"schema_version": SCHEMA_VERSION, "campaigns": campaigns}

def _flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    if isinstance(value, dict):
        for key, item in value.items():
            child = f"{prefix}.{key}" if prefix else str(key)
            flat.update(_flatten(item, child))
    elif isinstance(value, list):
        flat[prefix] = value
    else:
        flat[prefix] = value
    return flat



def _changed_accounts(previous: Any, current: Any, *, stream: str) -> list[dict[str, Any]]:
    old = _dict(previous)
    new = _dict(current)
    old_accounts = _dict(old.get("accounts"))
    new_accounts = _dict(new.get("accounts"))
    changed = []

    def comparable(value: Any) -> Any:
        if isinstance(value, dict):
            ignored = {
                "observed_at", "scanned_at", "last_observed_at", "last_processed_at",
                "freshness", "observed_run_id", "observed_run_label",
                "latest_check_at", "latest_check_run_label", "latest_attempt_at",
                "latest_attempt_run_id", "latest_attempt_run_label", "time_remaining",
                "estimated_end_at", "event_end_estimate_at", "ends_in_text",
            }
            return {k: comparable(v) for k, v in value.items() if k not in ignored}
        if isinstance(value, list):
            return [comparable(item) for item in value]
        return value

    for key in sorted(set(old_accounts) | set(new_accounts)):
        before = _dict(old_accounts.get(key))
        after = _dict(new_accounts.get(key))
        before_payload = {k: v for k, v in before.items() if k not in {"display_name", "player_id_last4"}}
        after_payload = {k: v for k, v in after.items() if k not in {"display_name", "player_id_last4"}}
        if comparable(before_payload) != comparable(after_payload):
            changed.append({
                "account_key": key,
                "player_id_last4": _text(after.get("player_id_last4") or before.get("player_id_last4"), "????"),
                "display_name": _text(after.get("display_name") or before.get("display_name"), "IGN unavailable"),
                "previous": before_payload,
                "current": after_payload,
                "new": not bool(before),
            })
    return changed

def _freshness_text(item: dict[str, Any], current_run_id: str) -> str:
    item = _dict(item)
    observed_at = _text(item.get("observed_at") or item.get("scanned_at"))
    run_label = _text(item.get("observed_run_label"), "Earlier run")
    run_id = _text(item.get("observed_run_id"))
    if not observed_at:
        return "Observation time unavailable"
    if run_id and run_id == str(current_run_id or ""):
        return "Checked this run · " + observed_at
    return "Carried forward · " + run_label + " · " + observed_at


def _state_label(state: Any) -> str:
    value = _text(state, "not_observed")
    labels = {
        "claimed_by_bot": "Bot confirmed",
        "claimed_by_bot_prior_cycle": "Bot confirmed earlier this cycle",
        "portal_claimed": "Portal says claimed · actor unknown",
        "portal_claimed_actor_unknown": "Portal says claimed · actor unknown",
        "retry_queued": "Pending bot retry",
        "available_not_claimed": "Available · not claimed",
        "unknown": "Unknown · not established",
        "not_checked": "Not checked in this run",
        "not_observed": "Not yet observed",
        "not_enrolled": "Not enrolled",
        "confirmed": "Confirmed",
        "checked_no_reward": "Checked · no reward confirmed",
        "pending": "Pending inspection",
        "blocked": "Blocked · inspection pending",
        "claim_unconfirmed": "Claim confirmation unresolved",
        "expired": "Event expired",
        "active": "Active",
        "attention_required": "Attention required",
    }
    return labels.get(value, value.replace("_", " ").capitalize())



def _confirmed_daily_store_coverage(reporting_state: dict[str, Any]) -> tuple[int, int, int]:
    """Count current-reset portal-confirmed Daily and standard Store coverage.

    A portal Claimed/cooldown state counts as reward coverage even when the actor
    is unknown. It is not reclassified as a bot claim. Stale reset-cycle states,
    unknowns, available cards and unconfirmed attempts do not count.
    """
    state = _dict(reporting_state)
    accounts = _dict(state.get("accounts"))
    roster = _list(state.get("configured_account_keys"))
    reset_date = _text(state.get("reset_date"))
    daily_confirmed_states = {"claimed_by_bot", "claimed_by_bot_prior_cycle", "portal_claimed"}
    store_confirmed_states = {"new_claim_confirmed", "claimed_by_bot_prior_cycle", "already_claimed"}
    daily_total = 0
    store_total = 0
    for key in roster:
        account = _dict(accounts.get(key))
        daily = _dict(account.get("daily"))
        if reset_date and _text(daily.get("reset_date")) == reset_date and _text(daily.get("state")).casefold() in daily_confirmed_states:
            daily_total += 1
        store = _dict(account.get("store"))
        for reward_name in STORE_REWARDS:
            item = _dict(store.get(reward_name))
            if reset_date and _text(item.get("reset_date")) == reset_date and _text(item.get("state")).casefold() in store_confirmed_states:
                store_total += 1
    return daily_total, store_total, len(roster)


def render_recovery_outcomes_email(results: list[dict[str, Any]], *, run_label: str, run_id: str) -> str:
    """Render saved recovery targets with a concise, bold-only outcome."""
    rows = []
    total_confirmed_claims = 0
    resolved_accounts = 0
    pending_accounts = 0

    for raw in _list(results):
        result = _dict(raw)
        recovery = _dict(result.get("immediate_recovery"))
        processing_mode = _text(result.get("processing_mode")).casefold()
        queue_only = processing_mode == "progression_queue_only"
        if not recovery and not queue_only and not (
            result.get("recovery_deferred") or result.get("daily_unconfirmed")
            or result.get("store_unconfirmed_indices") or result.get("progression_unconfirmed")
            or result.get("progression_deferred") or result.get("event_rewards_retry_required")
            or result.get("loyalty_unconfirmed") or result.get("loyalty_inspection_incomplete")
            or _text(result.get("status")).casefold() in HARD_FAILURES
        ):
            continue

        suffix = _player_suffix(result.get("pid"))
        name = _safe_display_name(result.get("display_name"), result.get("pid"))
        targets = [_text(value) for value in _list(recovery.get("categories")) if _text(value)]
        unresolved = [_text(value) for value in _list(recovery.get("unresolved_categories")) if _text(value)]
        deferred = [_text(value) for value in _list(recovery.get("deferred_checks")) if _text(value)]

        if not targets:
            if result.get("daily_unconfirmed"):
                targets.append("Daily Reward")
            store_labels = {1: "Gold Daily", 2: "Cash Daily", 3: "Luckyloon Daily"}
            for raw_index in _list(result.get("store_unconfirmed_indices")):
                try:
                    index = int(raw_index)
                except (TypeError, ValueError, OverflowError):
                    continue
                if index in store_labels:
                    targets.append("Store " + store_labels[index])
            if result.get("progression_unconfirmed") or result.get("progression_deferred") or queue_only:
                targets.append("Progression Program")
            if result.get("loyalty_unconfirmed") or result.get("loyalty_inspection_incomplete"):
                targets.append("Loyalty Program")
            if result.get("event_rewards_retry_required"):
                targets.append("Temporary Event Rewards")
            if _text(result.get("status")).casefold() in HARD_FAILURES:
                targets.append("Account login / processing")
        targets = list(dict.fromkeys(targets)) or ["Recovery outcome not classified"]

        confirmed_claims = _int(recovery.get("recovered_claims")) or 0
        if queue_only:
            if not recovery:
                confirmed_claims = _int(result.get("progression")) or 0
            if result.get("progression_unconfirmed"):
                unresolved.append("Progression Program · same-target confirmation missing")
            elif result.get("progression_deferred"):
                deferred.append("Progression Program · inspection deferred")
        if recovery.get("status") == "deferred" and not recovery.get("attempted") and unresolved:
            deferred.extend(unresolved)
            unresolved = []
        total_confirmed_claims += confirmed_claims

        if unresolved or recovery.get("status") == "unresolved" or result.get("progression_unconfirmed"):
            outcome = "Still pending"
            pending_accounts += 1
        elif recovery.get("status") == "deferred" or deferred:
            outcome = "Deferred / held"
            pending_accounts += 1
        elif recovery.get("status") == "resolved":
            outcome = "Resolved"
            resolved_accounts += 1
        elif queue_only and result.get("progression_checked"):
            outcome = "Inspection recorded"
            resolved_accounts += 1
        elif recovery.get("attempted"):
            outcome = "Attempted · outcome needs review"
            pending_accounts += 1
        else:
            outcome = "Not completed"
            pending_accounts += 1

        # Keep account and saved-target cells intact. The outcome column carries
        # only the short status label; investigation detail remains in the audit.
        rows.append(
            "<tr>"
            f"<td style='padding:8px 6px;border-top:1px solid #e8edf3'><strong>{_safe(name)}</strong><br><small>…{_safe(suffix)}</small></td>"
            f"<td style='padding:8px 6px;border-top:1px solid #e8edf3'>{_safe(', '.join(targets))}</td>"
            f"<td style='padding:8px 6px;border-top:1px solid #e8edf3'><strong>{_safe(outcome)}</strong></td>"
            "</tr>"
        )

    rows_html = "".join(rows) or "<tr><td colspan='3' style='padding:10px;color:#64748b'>No account-level recovery outcome was returned by this pass.</td></tr>"
    return (
        "<section class='section' style='background:#fff;border:1px solid #cbd5ff;border-radius:14px;padding:14px;margin:10px 0'>"
        "<h3 style='margin:0 0 6px;font-size:15px;color:#283b91'>🎮 🔁 Immediate Recovery Outcomes</h3>"
        f"<p style='margin:0 0 9px;color:#64748b;font-size:11px'>{_safe(run_label)} · Run #{_safe(run_id)} · "
        f"{len(rows)} account(s) in recovery scope · {resolved_accounts} resolved/inspected · {pending_accounts} still pending/deferred · "
        f"{total_confirmed_claims} new claim(s) portal-confirmed</p>"
        "<table role='presentation' style='width:100%;border-collapse:collapse;font-size:11px'>"
        "<thead><tr><th style='text-align:left;padding:6px'>Account</th><th style='text-align:left;padding:6px'>Saved target(s)</th>"
        "<th style='text-align:left;padding:6px'>Recovery outcome</th></tr></thead><tbody>"
        + rows_html +
        "</tbody></table>"
        "<p style='margin:9px 0 0;color:#64748b;font-size:10px'>Only portal-confirmed claims are included in the confirmed-claim total. Deferred and unresolved targets remain visible; a successful workflow or click alone is not a claim confirmation.</p>"
        "</section>"
    )


def _mail1_bot_claim_summary(activity_records: Any) -> dict[str, Any]:
    """Group only current-run, per-reward bot claims with positive portal confirmation."""
    grouped: dict[tuple[str, str, int], dict[str, Any]] = {}
    total = 0
    verification_gaps: list[dict[str, str]] = []

    for index, raw_activity in enumerate(_list(activity_records)):
        activity = _dict(raw_activity)
        name = _text(activity.get("display_name") or activity.get("account"), "IGN unavailable")
        suffix = _text(activity.get("player_id_last4"), "????")[-4:].upper()
        group_key = (suffix, name, index)
        group = grouped.setdefault(group_key, {
            "display_name": name,
            "player_id_last4": suffix,
            "rewards": [],
        })
        seen_labels: set[str] = set()
        seen_identities: set[str] = set()

        def add_claim(label: str, *, identity: str = "", quantity: int = 1) -> None:
            nonlocal total
            label = _text(label).strip()
            quantity = max(1, _int(quantity) or 1)
            identity = _text(identity).strip()
            if not label:
                return
            if identity and identity in seen_identities:
                return
            normalized = label.casefold()
            if not identity and normalized in seen_labels:
                return
            if identity:
                seen_identities.add(identity)
            seen_labels.add(normalized)
            group["rewards"].append(label)
            total += quantity

        daily = _dict(activity.get("daily"))
        if _text(daily.get("state")).casefold() == "claimed_by_bot" and (_int(daily.get("count")) or 0) > 0:
            add_claim("Daily Reward", identity="daily")

        store = _dict(activity.get("store"))
        claimed_indices = {
            _int(value) for value in _list(store.get("claimed_indices"))
            if _int(value) is not None
        }
        for item in _list(store.get("item_states")):
            item = _dict(item)
            reward_index = _int(item.get("index"))
            if (
                _text(item.get("state")).casefold() == "new_claim_confirmed"
                and reward_index is not None
                and reward_index in claimed_indices
            ):
                add_claim(_text(item.get("name")) or f"Store reward #{reward_index}", identity=f"store:{reward_index}")

        progression = _dict(activity.get("progression"))
        raw_confirmed_cards = [
            _dict(item) for item in _list(progression.get("confirmed_cards"))
            if _dict(item)
        ]
        progression_count = _int(progression.get("count")) or 0
        confirmed_cards = [
            card for card in raw_confirmed_cards
            if _text(card.get("card_signature"))
        ]
        if progression_count < len(confirmed_cards):
            verification_gaps.append({
                "display_name": name,
                "player_id_last4": suffix,
                "reason": (
                    "Progression · exact-card confirmation records exceed the current-run claim count; "
                    "PP Bot Claimed rows are held for verification."
                ),
            })
        else:
            for card in confirmed_cards:
                card_text = _text(card.get("card_text"))
                card_label = next((line.strip() for line in card_text.splitlines() if line.strip()), "")
                if not card_label:
                    card_label = f"Reward card …{_text(card.get('card_signature'))[-8:]}"
                add_claim(
                    f"PP · {card_label}",
                    identity=f"pp:{_text(card.get('cycle_key'))}:{_text(card.get('card_signature'))}",
                )
            missing_pp_identity = max(0, progression_count - len(confirmed_cards))
            if missing_pp_identity:
                verification_gaps.append({
                    "display_name": name,
                    "player_id_last4": suffix,
                    "reason": (
                        f"Progression · {missing_pp_identity} reported claim(s) lack a stable card signature; "
                        "omitted from Bot Claimed pending exact-card verification."
                    ),
                })

        loyalty_count = _int(activity.get("loyalty_claimed_this_run_count")) or 0
        loyalty_profile = _dict(activity.get("loyalty_profile"))
        confirmed_tiers = [
            _dict(item) for item in _list(loyalty_profile.get("confirmed_tiers_this_run"))
            if _dict(item)
            and _text(_dict(item).get("verification")).casefold() == "delivered"
            and _text(_dict(item).get("cycle_key"))
            and _text(_dict(item).get("tier_key"))
            and _text(_dict(item).get("tier_name"))
        ]
        if loyalty_count < len(confirmed_tiers):
            verification_gaps.append({
                "display_name": name,
                "player_id_last4": suffix,
                "reason": (
                    "Loyalty · exact-tier confirmation records exceed the current-run claim count; "
                    "Loyalty Bot Claimed rows are held for verification."
                ),
            })
        else:
            for tier in confirmed_tiers:
                tier_key = _text(tier.get("tier_key"))
                cycle_key = _text(tier.get("cycle_key"))
                tier_name = _text(tier.get("tier_name"), "Loyalty tier")
                threshold = _int(tier.get("threshold"))
                label = f"Loyalty · {tier_name}" + (f" ({threshold:,} LP)" if threshold is not None else "")
                add_claim(label, identity=f"loyalty:{cycle_key}:{tier_key}")
            missing_loyalty_identity = max(0, loyalty_count - len(confirmed_tiers))
            if missing_loyalty_identity:
                verification_gaps.append({
                    "display_name": name,
                    "player_id_last4": suffix,
                    "reason": (
                        f"Loyalty · {missing_loyalty_identity} confirmed tier(s) lack a stable tier identity; "
                        "omitted from Bot Claimed pending exact-tier verification."
                    ),
                })

        temporary_rewards = [
            _dict(item) for item in _list(activity.get("temporary_rewards"))
            if _dict(item) and _text(_dict(item).get("status")).casefold() == "claimed_this_run"
        ]
        linked_promotion_ids = {
            _text(item.get("source_promotion_identity")).casefold()
            for item in temporary_rewards
            if _text(item.get("source_promotion_identity"))
        }
        for item in _list(activity.get("reportable_promotion_observations")):
            item = _dict(item)
            if _text(item.get("status")).casefold() != "claimed_this_run" or _is_excluded_first_purchaser_pack(item):
                continue
            stable_key = _text(item.get("key") or item.get("reward_id") or item.get("campaign_id"))
            if stable_key and f"promotion:{stable_key}".casefold() in linked_promotion_ids:
                continue
            title = _text(item.get("title"), "Temporary Reward")
            add_claim(f"Temporary · {title}", identity=f"promotion:{stable_key}" if stable_key else "")

        event_identities: set[str] = set()
        for item in temporary_rewards:
            event_id = _text(item.get("event_id"))
            reward_id = _text(item.get("reward_id"))
            event_name = _text(item.get("event_name"), "Temporary Event")
            reward_name = _text(item.get("reward_name"), "Reward details unavailable")
            identity = f"event:{event_id}:{reward_id}" if event_id and reward_id else ""
            if identity:
                event_identities.add(identity)
            add_claim(f"{event_name} · {reward_name}", identity=identity)

        for item in _list(activity.get("confirmed_event_rewards")):
            item = _dict(item)
            if _text(item.get("status")).casefold() != "claimed_this_run":
                continue
            event_id = _text(item.get("event_id"))
            reward_id = _text(item.get("reward_id"))
            identity = f"event:{event_id}:{reward_id}" if event_id and reward_id else ""
            event_name = _text(item.get("event_name"), "Temporary Event")
            reward_name = _text(item.get("reward_name"), "Reward details unavailable")
            add_claim(f"{event_name} · {reward_name}", identity=identity)

    account_rows = [
        item for item in grouped.values()
        if item.get("rewards")
    ]
    # Collapse accounts only when their complete displayed reward set matches.
    # Every account remains individually traceable in the grouped player list.
    identical_claim_groups: dict[tuple[str, ...], dict[str, Any]] = {}
    for item in account_rows:
        rewards = sorted(
            (_text(value) for value in item.get("rewards", [])),
            key=lambda value: value.casefold(),
        )
        signature = tuple(value.casefold() for value in rewards)
        group = identical_claim_groups.setdefault(signature, {
            "rewards": rewards,
            "players": [],
        })
        group["players"].append({
            "display_name": item["display_name"],
            "player_id_last4": item["player_id_last4"],
        })

    accounts = list(identical_claim_groups.values())
    for group in accounts:
        group["players"].sort(
            key=lambda player: (
                _text(player.get("display_name")).casefold(),
                _text(player.get("player_id_last4")),
            )
        )
    accounts.sort(
        key=lambda item: (
            tuple(value.casefold() for value in item["rewards"]),
            tuple(player["display_name"].casefold() for player in item["players"]),
        )
    )
    return {
        "accounts": accounts,
        "total": total,
        "account_count": len(account_rows),
        "group_count": len(accounts),
        "verification_gaps": verification_gaps,
    }


def _mail1_temporary_reward_coverage(
    reporting_state: dict[str, Any],
    run_id: str,
    previous_reporting_state: Any = None,
) -> dict[str, Any] | None:
    """Summarize current-run, owner-confirmed shared daily rewards.

    A current portal Claimed state is covered, but it enters Manual Claims only
    when the same reward was observed Available/Claimable and then Claimed
    within the same explicit reset cycle, without matching bot confirmation.
    Reset rollover, unavailable and missing observations never imply a manual claim.
    """
    run_id = str(run_id or "")
    roster = _list(reporting_state.get("configured_account_keys"))
    accounts = _dict(reporting_state.get("accounts"))
    previous = _dict(previous_reporting_state)
    previous_accounts = _dict(previous.get("accounts"))
    current_reset_date = _text(reporting_state.get("reset_date"))
    previous_reset_date = _text(previous.get("reset_date"))
    same_reset_cycle = bool(
        current_reset_date and previous_reset_date
        and current_reset_date == previous_reset_date
    )
    reset_rolled = bool(
        current_reset_date and previous_reset_date
        and current_reset_date != previous_reset_date
    )
    if not run_id or not roster:
        return None

    expected_linkage = "owner_confirmed_shared_claim_state_on_store_and_event_page"
    expected_source = "portal_dom_store_promotion_owner_confirmed"
    groups: dict[tuple[str, str], dict[str, Any]] = {}

    for account_key in roster:
        account = _dict(accounts.get(account_key))
        programs = _dict(_dict(account.get("events")).get("programs"))
        for raw_event_id, raw_program in programs.items():
            program = _dict(raw_program)
            event_id = _text(program.get("program_id") or raw_event_id)
            if (
                not event_id
                or _text(program.get("linkage_basis")) != expected_linkage
                or _text(program.get("observed_run_id")) != run_id
            ):
                continue
            for raw_reward_id, raw_tier in _dict(program.get("tiers")).items():
                tier = _dict(raw_tier)
                reward_id = _text(tier.get("reward_id") or raw_reward_id)
                if (
                    not reward_id
                    or _text(tier.get("source")).casefold() != expected_source
                    or _text(tier.get("observed_run_id")) != run_id
                ):
                    continue
                group = groups.setdefault((event_id, reward_id), {
                    "event_name": _text(program.get("name"), event_id),
                    "reward_name": _text(
                        (_list(tier.get("reward")) or [reward_id])[0], reward_id
                    ),
                    "observations": {},
                })
                group["observations"][account_key] = tier

    if not groups:
        return None

    covered_statuses = {
        "claimed_this_run", "portal_claimed", "already_claimed", "delivered",
    }
    manual_statuses = {"portal_claimed", "already_claimed", "delivered"}
    attention: list[dict[str, str]] = []
    manual: list[dict[str, str]] = []
    covered_count = 0
    expected_count = len(roster) * len(groups)

    for (event_id, reward_id), group in sorted(groups.items()):
        event_name = group["event_name"]
        reward_name = group["reward_name"]
        observations = _dict(group.get("observations"))
        for account_key in roster:
            account = _dict(accounts.get(account_key))
            previous_account = _dict(previous_accounts.get(account_key))
            name = _text(account.get("display_name"), "IGN unavailable")
            suffix = _text(account.get("player_id_last4"), "????")[-4:].upper()
            tier = _dict(observations.get(account_key))
            status = _text(tier.get("status"), "not_observed").casefold()
            reward_label = f"{event_name} · {reward_name}"

            previous_program = _dict(
                _dict(_dict(previous_account.get("events")).get("programs")).get(event_id)
            )
            previous_tier = _dict(_dict(previous_program.get("tiers")).get(reward_id))
            previous_status = _text(previous_tier.get("status")).casefold()
            bot_already_claimed_same_cycle = bool(
                same_reset_cycle
                and (
                    previous_tier.get("bot_confirmed") is True
                    or previous_status == "claimed_this_run"
                )
            )

            if status in covered_statuses:
                covered_count += 1
                manual_candidate = bool(
                    status in manual_statuses
                    and tier.get("bot_confirmed") is not True
                    and same_reset_cycle
                    and not bot_already_claimed_same_cycle
                    and previous_status in {"available", "claimable"}
                )
                if manual_candidate:
                    manual.append({
                        "display_name": name,
                        "player_id_last4": suffix,
                        "reward": reward_label,
                        "evidence": (
                            "This exact reward was Available earlier in the same reset cycle and is now "
                            "portal-Claimed, with no matching bot confirmation. Actor is unknown."
                        ),
                        "dedupe_identity": f"shared_daily:{account_key}:{event_id}:{reward_id}:{current_reset_date}",
                    })
                continue

            if status in {"available", "claimable"}:
                reason = (
                    f"{reward_label} · still {status.title()} and not bot-confirmed; "
                    "claim action remains outstanding."
                )
            elif not tier:
                reason = (
                    f"{reward_label} · no current-run portal reward observation; "
                    "status unverified. No claim or retry is inferred."
                )
            else:
                reason = (
                    f"{reward_label} · portal status '{status}' does not establish a claim. "
                    "This is an observation gap, not a Manual Claim."
                )
            attention.append({
                "display_name": name,
                "player_id_last4": suffix,
                "reason": reason,
            })

    return {
        "value": f"{covered_count}/{expected_count}",
        "covered": covered_count,
        "expected": expected_count,
        "attention": attention,
        "manual": manual,
        "reward_identities": len(groups),
    }



def _grenade_health_html(
    reporting_state: dict[str, Any], current_run_id: str = ""
) -> str:
    """Render current-roster Grenade coverage without treating carried-forward data as fresh."""
    accounts = _dict(reporting_state.get("accounts"))
    roster = _list(reporting_state.get("configured_account_keys"))
    if not roster:
        return ""

    fresh_count = 0
    green_count = 0
    red_count = 0
    unknown_count = 0
    exceptions: list[str] = []

    for key in roster:
        account = _dict(accounts.get(str(key)))
        progression = _dict(account.get("progression"))
        grenades = _dict(progression.get("grenades"))
        count = _int(grenades.get("count"))
        minimum = _int(grenades.get("minimum"))
        status = _text(grenades.get("status")).casefold()
        freshness = _text(grenades.get("freshness"))
        is_fresh = bool(
            grenades.get("available") is True
            and count is not None
            and freshness.casefold().startswith("fresh")
            and bool(current_run_id)
            and _text(grenades.get("observed_run_id")) == str(current_run_id)
        )
        if is_fresh:
            fresh_count += 1

        if (
            is_fresh and minimum is not None and count is not None
            and status == "pass" and count >= minimum
        ):
            green_count += 1
            continue

        raw_name = _text(account.get("display_name"), "IGN unavailable")
        raw_suffix = _text(account.get("player_id_last4"), "????")
        name = _safe(raw_name, "IGN unavailable")
        suffix = _safe(raw_suffix, "????")
        suffix_already_in_name = bool(raw_suffix) and (
            raw_name.casefold().endswith(f"…{raw_suffix}".casefold())
            or raw_name.casefold().endswith(f"...{raw_suffix}".casefold())
        )
        identity = name if suffix_already_in_name else f"{name} · …{suffix}"

        if is_fresh and (
            status in {"below_minimum", "counter_regressed"}
            or (minimum is not None and count is not None and count < minimum)
        ):
            red_count += 1
            if status == "counter_regressed":
                detail = "counter regressed"
            else:
                short = max(0, minimum - count) if minimum is not None and count is not None else None
                detail = (
                    f"{count} / {minimum} · short {short}"
                    if short is not None else "below expected minimum"
                )
            state_label = "🔴 " + detail
        else:
            unknown_count += 1
            observed = _text(grenades.get("observed_date"))
            if count is not None and not is_fresh:
                detail = f"stale · last observed {observed or 'date unavailable'}"
            elif status == "pending_baseline":
                detail = f"{count if count is not None else '—'} observed · baseline pending"
            elif count is None:
                detail = "no fresh balance captured"
            else:
                detail = "not validated against a known minimum"
            state_label = "🟡 " + detail

        exceptions.append(
            f"<div class='grenade-exception'><strong>{identity}</strong>"
            f"<span>{_safe(state_label)}</span></div>"
        )

    total = len(roster)
    summary = (
        f"Fresh readings {fresh_count}/{total} · "
        f"🟢 {green_count} on track · 🔴 {red_count} below minimum · "
        f"🟡 {unknown_count} not verified"
    )
    exception_html = (
        "<div class='grenade-exceptions'>" + "".join(exceptions) + "</div>"
        if exceptions else
        "<p class='grenade-clear'>All fresh Grenade readings meet the expected minimum.</p>"
    )
    return (
        "<section class='section grenade-health'>"
        "<h2>💣 Grenade Balance Health</h2>"
        f"<p class='grenade-health-summary'>{_safe(summary)}</p>"
        f"{exception_html}"
        "<p class='grenade-health-note'>Only fresh portal readings are marked Green or Red. Stale, pending-baseline or missing readings remain Yellow; this is a reporting indicator, not a claim trigger.</p>"
        "</section>"
    )


def render_command_centre_email(
    *,
    reporting_state: dict[str, Any],
    run_label: str,
    run_id: str,
    started_at: str,
    finished_at: str,
    counts: dict[str, Any],
    outstanding_bot_followups: list[dict[str, Any]],
    morning_primary: bool,
    report_activity_comparison_html: str = "",
    lineage: dict[str, Any] | None = None,
    previous_reporting_state: Any = None,
    pending_manual_claims: Any = None,
    manual_claim_records: list[dict[str, Any]] | None = None,
    activity_records: Any = None,
) -> str:
    """Render the colourful executive-only dashboard; detailed tables belong in their own chains."""
    accounts = _dict(reporting_state.get("accounts"))
    roster = _list(reporting_state.get("configured_account_keys"))
    # Every new transition is classified against the immediately previous
    # observation. Pending rows are carried independently until Mail 1 succeeds.
    previous_state = _dict(previous_reporting_state)
    previous_accounts = _dict(previous_state.get("accounts"))
    previous_reset_date = _text(previous_state.get("reset_date"))
    current_reset_date = _text(reporting_state.get("reset_date"))
    configured = len(roster)
    processed = sum(
        1 for key in roster
        if _text(_dict(accounts.get(key)).get("last_run_id")) == str(run_id or "")
    )
    category_counts = dict(_dict(counts.get("category_counts")))
    daily_covered, store_covered, coverage_accounts = _confirmed_daily_store_coverage(reporting_state)
    category_counts["daily"] = f"{daily_covered}/{coverage_accounts}"
    category_counts["store"] = f"{store_covered}/{coverage_accounts * len(STORE_REWARDS)}"
    attention_rows: list[dict[str, str]] = []
    attention_keys: set[tuple[str, str, str]] = set()
    manual_rows: list[dict[str, str]] = []
    manual_keys: set[str] = set()
    manual_record_rows: list[dict[str, Any]] = []

    # Keep row-level evidence pending across Mail 1 delivery failures rather
    # than replaying stale account snapshots; this preserves immediate
    # observation semantics for categories such as Loyalty.
    def add_attention(name: str, suffix: str, reason: str) -> None:
        # Deduplicate by account + reward label, not diagnostic wording. A saved
        # retry and a direct portal observation may describe the same open item.
        reward_label = re.split(r"\s*[·—]\s*", reason, maxsplit=1)[0].casefold().strip()
        identity = (name, suffix, reward_label)
        if identity in attention_keys:
            return
        attention_keys.add(identity)
        attention_rows.append({
            "display_name": html.unescape(name),
            "player_id_last4": html.unescape(suffix),
            "reason": reason,
        })

    def add_manual(
        name: str,
        suffix: str,
        reward: str,
        attribution: str,
        *,
        dedupe_identity: str = "",
    ) -> None:
        # Prefer the reward's stable identity/cycle. The fallback still scopes
        # the visible reward to this reset so a later Daily claim is not folded
        # into an older undelivered row merely because its display label matches.
        stable_identity = dedupe_identity or "\x1f".join(
            (name, suffix, reward, current_reset_date)
        )
        dedupe_key = hashlib.sha256(stable_identity.encode("utf-8")).hexdigest()
        if dedupe_key in manual_keys:
            return
        manual_keys.add(dedupe_key)
        manual_record_rows.append({
            "dedupe_key": dedupe_key,
            "dedupe_identity": stable_identity,
            "display_name": name,
            "player_id_last4": suffix,
            "reward": reward,
            "evidence": attribution,
        })
        manual_rows.append({
            "display_name": html.unescape(name),
            "player_id_last4": html.unescape(suffix),
            "reward": html.unescape(reward),
            "evidence": html.unescape(attribution),
        })

    # Replay persisted rows first. The values in the outbox are generated by
    # this renderer and are HTML-escaped at rest; unescape/re-escape on replay
    # so even a manually edited runtime-state value cannot inject markup.
    for pending in _list(pending_manual_claims):
        item = _dict(pending)
        pending_name = _safe(html.unescape(_text(item.get("display_name"))), "IGN unavailable")
        pending_suffix = _safe(html.unescape(_text(item.get("player_id_last4"))), "????")
        pending_reward = _safe(html.unescape(_text(item.get("reward"))), "Reward unavailable")
        pending_evidence = _safe(html.unescape(_text(item.get("evidence"))), "Manual claim evidence retained.")
        if pending_name and pending_suffix and pending_reward:
            add_manual(
                pending_name, pending_suffix, pending_reward, pending_evidence,
                dedupe_identity=_text(item.get("dedupe_identity")),
            )

    temporary_coverage = _mail1_temporary_reward_coverage(
        reporting_state, run_id, previous_state
    )
    if temporary_coverage:
        category_counts["temporary"] = temporary_coverage["value"]

    for key in roster:
        account = _dict(accounts.get(key))
        name = _safe(account.get("display_name"), "IGN unavailable")
        suffix = _safe(account.get("player_id_last4"), "????")

        previous_account = _dict(previous_accounts.get(key))
        # Daily and standard Store rewards are reset-cycle scoped. A portal
        # Available state is actionable even when no saved retry target exists.
        daily = _dict(account.get("daily"))
        previous_daily = _dict(previous_account.get("daily"))
        previous_daily_state = _text(previous_daily.get("state")).casefold()
        previous_daily_reset = _text(previous_daily.get("reset_date"))
        if (
            _text(daily.get("observed_run_id")) == str(run_id or "")
            and current_reset_date
            and _text(daily.get("reset_date")) == current_reset_date
        ):
            daily_state = _text(daily.get("state")).casefold()
            if daily_state == "portal_claimed":
                daily_cycle_changed = bool(
                    current_reset_date and previous_daily_reset
                    and current_reset_date != previous_daily_reset
                )
                newly_claimed = bool(
                    not daily_cycle_changed
                    and previous_daily_reset == current_reset_date
                    and previous_daily_state in {"available", "available_not_claimed", "claimable"}
                )
                if newly_claimed and previous_daily_state not in {
                    "claimed_by_bot", "claimed_by_bot_prior_cycle", "new_claim_confirmed",
                }:
                    add_manual(
                        name, suffix, _safe("Daily Reward"),
                        _safe("This exact Daily reward was Available in the same reset cycle and is now portal-Claimed; no matching bot confirmation exists. Actor is unknown."),
                        dedupe_identity=f"daily:{key}:{current_reset_date}",
                    )
            elif daily_state == "available_not_claimed":
                add_attention(
                    name, suffix,
                    "Daily Reward · still Available; no bot-confirmed claim in the current reset cycle.",
                )

        store = _dict(account.get("store"))
        previous_store = _dict(previous_account.get("store"))
        for store_name, raw_item in store.items():
            item = _dict(raw_item)
            previous_item = _dict(previous_store.get(store_name))
            previous_store_state = _text(previous_item.get("state")).casefold()
            if (
                _text(item.get("observed_run_id")) == str(run_id or "")
                and current_reset_date
                and _text(item.get("reset_date")) == current_reset_date
            ):
                store_state = _text(item.get("state")).casefold()
                if store_state in {"already_claimed", "portal_claimed"}:
                    previous_store_reset = _text(previous_item.get("reset_date"))
                    store_cycle_changed = bool(
                        current_reset_date and previous_store_reset
                        and current_reset_date != previous_store_reset
                    )
                    newly_claimed = bool(
                        not store_cycle_changed
                        and previous_store_reset == current_reset_date
                        and previous_store_state in {"available", "available_not_claimed", "claimable"}
                    )
                    if newly_claimed and previous_store_state not in {
                        "claimed_by_bot", "claimed_by_bot_prior_cycle", "new_claim_confirmed",
                    }:
                        add_manual(
                            name, suffix, _safe(store_name),
                            _safe("This exact Store reward was Available in the same reset cycle and is now portal-Claimed; no matching bot confirmation exists. Actor is unknown."),
                            dedupe_identity=f"store:{key}:{store_name}:{current_reset_date}",
                        )
                elif store_state == "available":
                    add_attention(
                        name, suffix,
                        f"{store_name} · still Available; no bot-confirmed claim in the current reset cycle.",
                    )

        # Other reportable free Store promotions are Temporary Rewards too.
        # The exact New Year / Daily Snowflake shared card is also rendered from
        # the event record below; add_manual deduplicates the same account/reward.
        promotion_items = _dict(_dict(account.get("promotions")).get("items"))
        previous_promotion_items = _dict(
            _dict(previous_account.get("promotions")).get("items")
        )
        for promotion_identity, raw_promotion in promotion_items.items():
            promotion = _dict(raw_promotion)
            if (
                _text(promotion.get("observed_run_id")) != str(run_id or "")
                or _is_excluded_first_purchaser_pack(promotion)
                or promotion.get("linked_to_event") is True
            ):
                continue
            promotion_status = _text(promotion.get("status")).casefold()
            title = _text(promotion.get("title") or promotion.get("reward_name"), "Temporary Reward")
            if promotion_status in {"available", "claimable"}:
                add_attention(
                    name, suffix,
                    f"{title} · still {promotion_status.title()}; no bot-confirmed claim.",
                )
            elif promotion_status in {"portal_claimed", "already_claimed", "delivered"}:
                previous_promotion = _dict(previous_promotion_items.get(promotion_identity))
                previous_status = _text(previous_promotion.get("status")).casefold()
                current_stable_key = _text(
                    promotion.get("key") or promotion.get("reward_id") or promotion.get("campaign_id")
                )
                previous_stable_key = _text(
                    previous_promotion.get("key")
                    or previous_promotion.get("reward_id")
                    or previous_promotion.get("campaign_id")
                )
                current_cycle = _text(
                    promotion.get("cycle_key") or promotion.get("campaign_id")
                    or promotion.get("key") or promotion_identity
                )
                previous_cycle = _text(
                    previous_promotion.get("cycle_key") or previous_promotion.get("campaign_id")
                    or previous_promotion.get("key") or promotion_identity
                )
                same_reward_identity = bool(
                    current_stable_key and current_stable_key == previous_stable_key
                )
                same_cycle = bool(current_cycle and previous_cycle and current_cycle == previous_cycle)
                prior_bot_confirmation = bool(
                    same_cycle and (
                        previous_promotion.get("bot_confirmed") is True
                        or previous_status == "claimed_this_run"
                    )
                )
                current_bot_confirmation = bool(
                    promotion.get("bot_confirmed") is True
                    or _text(promotion.get("attribution")).casefold() == "bot"
                )
                newly_eligible = bool(
                    same_reward_identity
                    and same_cycle
                    and previous_status in {"available", "claimable"}
                )
                if newly_eligible and not prior_bot_confirmation and not current_bot_confirmation:
                    add_manual(
                        name, suffix, _safe(title),
                        _safe("The same reward identity became newly eligible after the previous observation and now shows Claimed; no matching bot confirmation exists for this cycle."),
                        dedupe_identity=f"promotion:{key}:{current_stable_key}:{current_cycle}",
                    )

        # Event rewards are classified by an exact event/tier transition.
        # The owner-confirmed daily Snowflake has its own reset-aware coverage
        # helper above; all other event tiers use their event-cycle identity.
        event_programs = _dict(_dict(account.get("events")).get("programs"))
        previous_event_programs = _dict(
            _dict(previous_account.get("events")).get("programs")
        )
        for event_id, raw_program in event_programs.items():
            program = _dict(raw_program)
            if _text(program.get("observed_run_id")) != str(run_id or ""):
                continue
            if _text(program.get("linkage_basis")) == "owner_confirmed_shared_claim_state_on_store_and_event_page":
                continue
            previous_program = _dict(previous_event_programs.get(event_id))
            same_event_cycle = (
                _text(program.get("cycle_key") or event_id)
                == _text(previous_program.get("cycle_key") or event_id)
            )
            event_name = _text(program.get("name") or event_id)
            for tier_key, raw_tier in _dict(program.get("tiers")).items():
                tier = _dict(raw_tier)
                tier_source = _text(tier.get("source")).casefold()
                tier_status = _text(tier.get("status")).casefold()
                if (
                    _text(tier.get("observed_run_id")) != str(run_id or "")
                    or not tier_source.startswith("portal_")
                ):
                    continue
                reward_names = _list(tier.get("reward"))
                reward_name = _text(reward_names[0] if reward_names else tier_key, "Temporary Reward")
                reward_label = f"{event_name} · {reward_name}"
                if tier_status in {"available", "claimable"}:
                    add_attention(
                        name, suffix,
                        f"{reward_label} · still {tier_status.title()}; no bot-confirmed claim.",
                    )
                elif tier_status in {"portal_claimed", "already_claimed", "delivered"} and same_event_cycle:
                    previous_tier = _dict(_dict(previous_program.get("tiers")).get(tier_key))
                    previous_status = _text(previous_tier.get("status")).casefold()
                    previous_balance = _int(previous_program.get("balance"))
                    current_balance = _int(program.get("balance"))
                    threshold = _int(tier.get("threshold"))
                    crossed_threshold = bool(
                        previous_status == "locked"
                        and previous_balance is not None
                        and current_balance is not None
                        and threshold is not None
                        and previous_balance < threshold <= current_balance
                    )
                    newly_eligible = previous_status == "claimable" or crossed_threshold
                    if (
                        newly_eligible
                        and tier.get("bot_confirmed") is not True
                        and tier.get("attribution") not in {"bot", "Bot"}
                    ):
                        add_manual(
                            name, suffix, _safe(reward_label),
                            _safe("This exact event reward was Available in the same event cycle and is now portal-Claimed; no matching bot confirmation exists. Actor is unknown."),
                            dedupe_identity=f"event:{key}:{event_id}:{_text(program.get('cycle_key') or event_id)}:{tier_key}",
                        )

        # Loyalty uses stable tier keys and the immediate previous-run profile.
        loyalty = _dict(account.get("loyalty"))
        profile = _dict(loyalty.get("profile"))
        previous_profile = _dict(loyalty.get("previous_run_profile"))
        previous_profile_run_id = _text(loyalty.get("previous_run_profile_run_id"))
        profile_observed_this_run = _text(profile.get("observed_run_id")) == str(run_id or "")
        previous_profile_is_immediate = bool(
            previous_profile
            and previous_profile_run_id
            and previous_profile_run_id == _text(loyalty.get("previous_run_id"))
        )
        same_loyalty_cycle = bool(
            _text(profile.get("cycle_key"))
            and _text(profile.get("cycle_key")) == _text(previous_profile.get("cycle_key"))
        )
        previous_tiers = {
            _text(item.get("tier_key")): _dict(item)
            for item in _list(previous_profile.get("tiers"))
            if isinstance(item, dict)
            and item.get("identity_unique") is True
            and _text(item.get("tier_key"))
        }
        if profile_observed_this_run:
            for tier in _list(profile.get("tiers")):
                tier = _dict(tier)
                tier_key = _text(tier.get("tier_key"))
                if not tier_key or tier.get("identity_unique") is not True:
                    continue
                tier_name = _text(tier.get("tier_name"), "Loyalty tier")
                threshold = tier.get("threshold")
                threshold_text = f" ({threshold} LP)" if isinstance(threshold, int) else ""
                reward_label = f"Loyalty · {tier_name}{threshold_text}"
                tier_status = _text(tier.get("status")).casefold()
                if tier_status == "claimable":
                    add_attention(
                        name, suffix,
                        f"{reward_label} · unlocked and still Claimable; no confirmed bot claim.",
                    )
                elif (
                    tier_status == "delivered"
                    and previous_profile_is_immediate
                    and same_loyalty_cycle
                    and tier.get("bot_confirmed") is not True
                ):
                    previous_tier = _dict(previous_tiers.get(tier_key))
                    previous_tier_status = _text(previous_tier.get("status")).casefold()
                    previous_lp = previous_profile.get("lp_balance")
                    current_lp = profile.get("lp_balance")
                    crossed_threshold = bool(
                        previous_tier_status == "locked"
                        and isinstance(previous_lp, int) and not isinstance(previous_lp, bool)
                        and isinstance(current_lp, int) and not isinstance(current_lp, bool)
                        and isinstance(threshold, int) and not isinstance(threshold, bool)
                        and previous_lp < threshold <= current_lp
                    )
                    newly_eligible = previous_tier_status == "claimable" or crossed_threshold
                    if newly_eligible:
                        add_manual(
                            name, suffix, _safe(reward_label),
                            _safe("This exact Loyalty tier became eligible in the same programme cycle and now shows Delivered, without matching bot confirmation. Actor is unknown."),
                            dedupe_identity=f"loyalty:{key}:{_text(profile.get('cycle_key'))}:{tier_key}",
                        )

    if temporary_coverage:
        for item in temporary_coverage["manual"]:
            add_manual(
                _safe(item.get("display_name"), "IGN unavailable"),
                _safe(item.get("player_id_last4"), "????"),
                _safe(item.get("reward")),
                _safe(item.get("evidence")),
                dedupe_identity=_text(item.get("dedupe_identity")),
            )
        for item in temporary_coverage["attention"]:
            add_attention(
                _safe(item.get("display_name"), "IGN unavailable"),
                _safe(item.get("player_id_last4"), "????"),
                _text(item.get("reason"), "Temporary Reward observation incomplete."),
            )

    for item in _list(outstanding_bot_followups):
        item = _dict(item)
        # Keep evidence/coverage gaps in the audit, not in Mail 1's operational alert panel.
        if item.get("report_only"):
            continue
        retry_name = _safe(item.get("display_name"), "IGN unavailable")
        retry_suffix = _safe(item.get("player_id_last4") or _player_suffix(item.get("player_id")), "????")
        targets = ", ".join(_list(item.get("targets"))) or "Reward target unavailable"
        reason = _text(item.get("reason") or item.get("status"), "Pending validation")
        add_attention(retry_name, retry_suffix, targets + " · " + reason)

    def tile(label: str, value: Any, tone: str) -> str:
        return (
            "<div class='tile " + tone + "'><span>" + label + "</span><strong>"
            + _safe(value, "—") + "</strong></div>"
        )

    bot_claim_summary = _mail1_bot_claim_summary(activity_records)
    for item in bot_claim_summary.get("verification_gaps", []):
        item = _dict(item)
        add_attention(
            _safe(item.get("display_name"), "IGN unavailable"),
            _safe(item.get("player_id_last4"), "????"),
            _text(item.get("reason"), "Reward identity verification is incomplete."),
        )
    def player_list_cell(players: list[dict[str, str]]) -> str:
        return "<br>".join(
            "<strong>" + _safe(player.get("display_name"), "IGN unavailable") + "</strong>"
            + " <small>…"
            + _safe(player.get("player_id_last4"), "????")
            + "</small>"
            for player in players
        )

    bot_claim_rows = []
    for item in bot_claim_summary["accounts"]:
        players = sorted(
            item.get("players", []),
            key=lambda player: (
                _text(player.get("display_name")).casefold(),
                _text(player.get("player_id_last4")),
            ),
        )
        rewards = " · ".join(_safe(value) for value in item.get("rewards", []))
        bot_claim_rows.append(
            "<tr><td>" + player_list_cell(players) + "</td><td>" + rewards + "</td></tr>"
        )
    bot_claims_html = (
        "<table><thead><tr><td><strong>Players / IDs</strong></td><td><strong>Identical portal-confirmed rewards</strong></td></tr></thead><tbody>"
        + "".join(bot_claim_rows) + "</tbody></table>"
        if bot_claim_rows
        else "<p class='empty-line'>No bot-claimed rewards were confirmed in this run.</p>"
    )

    attention_groups: dict[str, dict[str, Any]] = {}
    for item in attention_rows:
        reason = _text(item.get("reason"))
        group = attention_groups.setdefault(reason, {"reason": reason, "players": []})
        group["players"].append(item)
    attention_group_rows = []
    for reason, group in sorted(attention_groups.items(), key=lambda pair: pair[0].casefold()):
        players = sorted(
            group["players"],
            key=lambda player: (
                _text(player.get("display_name")).casefold(),
                _text(player.get("player_id_last4")),
            ),
        )
        attention_group_rows.append(
            "<tr><td>" + player_list_cell(players) + "</td><td>" + _safe(reason) + "</td></tr>"
        )
    attention_html = (
        "<table><thead><tr><td><strong>Players / IDs</strong></td><td><strong>Identical issue / status</strong></td></tr></thead><tbody>"
        + "".join(attention_group_rows) + "</tbody></table>"
        if attention_group_rows
        else "<p class='empty-line'>No unresolved reward issues or retries. GG! 🏆</p>"
    )

    manual_groups: dict[tuple[str, str], dict[str, Any]] = {}
    for item in manual_rows:
        signature = (_text(item.get("reward")), _text(item.get("evidence")))
        group = manual_groups.setdefault(signature, {
            "reward": signature[0], "evidence": signature[1], "players": [],
        })
        group["players"].append(item)
    manual_group_rows = []
    for signature, group in sorted(
        manual_groups.items(),
        key=lambda pair: (pair[0][0].casefold(), pair[0][1].casefold()),
    ):
        players = sorted(
            group["players"],
            key=lambda player: (
                _text(player.get("display_name")).casefold(),
                _text(player.get("player_id_last4")),
            ),
        )
        manual_group_rows.append(
            "<tr><td>" + player_list_cell(players) + "</td><td>"
            + _safe(group["reward"]) + "</td><td>" + _safe(group["evidence"]) + "</td></tr>"
        )
    manual_html = (
        "<table><thead><tr><td><strong>Players / IDs</strong></td><td><strong>Reward</strong></td><td><strong>Evidence</strong></td></tr></thead><tbody>"
        + "".join(manual_group_rows)
        + "</tbody></table>"
        if manual_group_rows
        else "<p class='empty-line'>No evidence-backed newly eligible rewards were observed as Claimed without matching bot confirmation.</p>"
    )
    if manual_claim_records is not None:
        manual_claim_records[:] = manual_record_rows
    try:
        date_text = datetime.fromisoformat(finished_at).strftime("%d %b %Y")
    except (TypeError, ValueError):
        date_text = finished_at[:10]
    status = "Attention Required" if (
        attention_rows or (_int(counts.get("actual_failures")) or 0)
        or (_int(counts.get("unconfirmed_claims")) or 0)
    ) else "Completed"
    # Evidence/coverage gaps are deliberately kept out of the actionable
    # Issues / Retries panel, but must remain visible in the hero status.
    verification_open = any(
        _dict(item).get("report_only") is True
        for item in _list(outstanding_bot_followups)
    )
    attention_count = len(attention_rows)
    scope = f"{processed}/{configured}"
    grenade_health_html = _grenade_health_html(reporting_state, run_id)
    started_at_display = _display_ist_timestamp(started_at)
    finished_at_display = _display_ist_timestamp(finished_at)

    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{{margin:0;padding:12px;background:#eef2ff;color:#172033;font:14px Arial,sans-serif}}
.shell{{max-width:760px;margin:auto}}.hero{{background:linear-gradient(135deg,#141b46,#244ca2 58%,#5b32a8);color:#fff;border:1px solid #6076d8;border-radius:18px;padding:22px;margin-bottom:14px;box-shadow:0 6px 20px #342d8a33}}
.brand{{font-size:11px;letter-spacing:1.5px;color:#cfe2ff;text-transform:uppercase}}h1{{font-size:25px;margin:12px 0 8px}}.meta{{font-size:12px;line-height:1.6;color:#dbeafe}}
.status{{display:inline-block;margin-top:12px;padding:7px 13px;border-radius:18px;background:{'#fee2e2' if status != 'Completed' else '#dcfce7'};color:{'#991b1b' if status != 'Completed' else '#166534'};font-weight:bold}}
.verification-status{{display:inline-block;margin:8px 0 0 7px;padding:6px 11px;border-radius:18px;background:#fef3c7;color:#92400e;font-size:11px;font-weight:bold}}
.tiles{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:12px 0}}
.tile{{border-radius:14px;padding:15px;min-height:68px;box-sizing:border-box}}.tile span{{display:block;font-size:11px;font-weight:bold;letter-spacing:.4px;text-transform:uppercase;color:#475569}}.tile strong{{display:block;font-size:27px;margin-top:8px;color:#172033}}
.blue{{background:#e6f0ff;border:1px solid #c6dbff}}.purple{{background:#f0eaff;border:1px solid #ddd0ff}}.green{{background:#e5f8ef;border:1px solid #c2ebd5}}.orange{{background:#fff2df;border:1px solid #f4ddb3}}.pink{{background:#ffe9f0;border:1px solid #f8cedb}}.teal{{background:#e2f7f7;border:1px solid #c4e9e9}}
.section{{background:#fff;border:1px solid #e4e9f1;border-radius:15px;padding:16px;margin:12px 0;box-shadow:0 2px 8px #1e293b08}}
.grenade-health-summary{{margin:0 0 8px;font-weight:bold;font-size:12px;line-height:1.5}}
.grenade-exceptions{{border-top:1px solid #edf0f5;padding-top:5px}}
.grenade-exception{{display:flex;justify-content:space-between;gap:10px;padding:5px 0;border-bottom:1px solid #f1f5f9;font-size:11px;line-height:1.4}}
.grenade-exception span{{text-align:right}}
.grenade-clear,.grenade-health-note{{font-size:10px;color:#64748b;margin:5px 0;line-height:1.45}}
h2{{font-size:17px;margin:0 0 12px}}table{{border-collapse:collapse;width:100%;font-size:12px}}td{{padding:9px 7px;border-bottom:1px solid #edf0f5;vertical-align:top}}small{{color:#64748b}}.empty{{color:#64748b;text-align:center;padding:14px}}.empty-line{{margin:0;padding:0;color:#64748b;font-size:11px;line-height:1.4}}.attention-head{{color:#9a3412}}.manual-head{{color:#1d4ed8}}.foot{{font-size:10px;color:#64748b;text-align:center;margin:14px}}
@media(max-width:420px){{body{{padding:6px}}.hero{{padding:17px}}h1{{font-size:22px}}.tile{{padding:12px}}.tile strong{{font-size:24px}}.section{{padding:12px}}}}
</style></head><body><main class="shell">
<header class="hero"><div class="brand">🎮 CS Rewards Bot · ARCADE REWARDS CENTER</div>
<h1>🏆 Rewards Run Report</h1><div class="meta">{_safe(run_label)} · Started {_safe(started_at_display)} · Completed {_safe(finished_at_display)} · {scope} Accounts</div>
<div class="status">{'🚨 CLAIM ATTENTION' if status != 'Completed' else '🏆 CLAIMS CLEAR'}</div>
{("<div class='verification-status'>🔎 VERIFICATION OPEN</div>" if verification_open else "")}</header>
<div class="tiles">
{tile("🎮 Accounts Processed", scope, "blue")}
{tile("🎁 Daily", category_counts.get("daily", "—"), "purple")}
{tile("🧰 Store", category_counts.get("store", "—"), "green")}
{tile("💣 PP", category_counts.get("progression", "—"), "orange")}
{tile("⭐ Loyalty", category_counts.get("loyalty", "—"), "pink")}
{tile("👾 Temporary Events", category_counts.get("temporary", "—"), "teal")}
</div>
{grenade_health_html}
<p class="foot">Manual Claims are actor-unknown inferences: the exact reward must be observed Available / Claimable and then Claimed / Delivered within the same reset or event cycle, with no matching bot confirmation. A reset rollover or first observation of Claimed is not enough.</p>
<section class="section"><h2 class="manual-head">🤖 Bot Claimed · {bot_claim_summary["total"]}</h2>
{bot_claims_html}
<p class="foot">Only rewards confirmed Delivered/Claimed by the portal after this run's bot action are listed here; previous claims and cooldowns are excluded.</p></section>
<section class="section"><h2 class="attention-head">🚨 Issues / Retries · {attention_count}</h2>
{attention_html}</section>
<section class="section"><h2 class="manual-head">🕹️ Manual Claims · {len(manual_rows)}</h2>
{manual_html}</section>
</main></body></html>"""

def _render_pp_cell(item: dict[str, Any], current_run_id: str = "") -> str:
    """Render Progression state plus an independent, freshness-aware Grenade status."""
    item = _dict(item)
    grenades = _dict(item.get("grenades"))
    bits = [_state_label(item.get("state"))]
    count = _int(grenades.get("count"))
    minimum = _int(grenades.get("minimum"))
    status = _text(grenades.get("status")).casefold()
    freshness = _text(grenades.get("freshness"))
    is_fresh = bool(
        grenades.get("available") is True
        and count is not None
        and freshness.casefold().startswith("fresh")
        and bool(current_run_id)
        and _text(grenades.get("observed_run_id")) == str(current_run_id)
    )

    if not grenades.get("available") or count is None:
        bits.append("🟡 NOT VERIFIED · Grenade balance not captured")
    elif not is_fresh:
        observed = _text(grenades.get("observed_date")) or "date unavailable"
        detail = f"{count} Grenades · last observed {observed} · historical only"
        if minimum is not None:
            detail += f" · daily minimum at that observation {minimum}"
        bits.append("🟡 STALE · " + detail)
    elif status == "pass" and minimum is not None and count >= minimum:
        bits.append(f"🟢 ON TRACK · {count} Grenades · daily minimum {minimum}")
    elif status in {"below_minimum", "counter_regressed"} or (
        minimum is not None and count < minimum
    ):
        if status == "counter_regressed":
            detail = f"{count} Grenades · daily minimum {_text(minimum, '—')} · counter regressed"
        elif minimum is not None:
            detail = f"{count} Grenades · daily minimum {minimum} · short {max(0, minimum - count)}"
        else:
            detail = f"{count} Grenades · below minimum"
        bits.append("🔴 BELOW MINIMUM · " + detail)
    else:
        bits.append(
            "🟡 CHECK · "
            + (f"{count} Grenades · baseline or validation pending" if count is not None
               else "Grenade balance not validated")
        )

    if grenades.get("available") and count is not None:
        milestone = _text(grenades.get("milestone"), "—")
        remaining = _text(grenades.get("remaining"), "—")
        milestone_label = "Next milestone" if is_fresh else "Next milestone at last check"
        bits.append(f"{milestone_label} {milestone} · {remaining} remaining")

    return "<br>".join(_safe(bit) for bit in bits)


def _render_loyalty_cell(item: dict[str, Any], current_run_id: str = "") -> str:
    """Render concise Loyalty status and LP balance only; tier inventory stays audited."""
    item = _dict(item)
    bits = [_safe(_text(item.get("label")) or _state_label(item.get("status")))]
    if (
        _text(item.get("status")).casefold() == "observed"
        and item.get("lp_balance") is not None
    ):
        bits.append(_safe(f"{item['lp_balance']} LP"))
    return "<br>".join(bits)


def render_pp_loyalty_email(
    *,
    current: dict[str, Any],
    changes: list[dict[str, Any]],
    initial: bool,
    run_label: str,
    finished_at: str,
    run_id: str = "",
) -> str:
    """Render the existing three-column account table with concise PP/Loyalty cells."""
    accounts = _dict(current.get("accounts"))
    countdowns = sorted({
        _text(_dict(_dict(row).get("loyalty")).get("ends_in_text"))
        for row in accounts.values()
        if _text(_dict(_dict(row).get("loyalty")).get("ends_in_text"))
    })
    countdown_text = countdowns[0] if len(countdowns) == 1 else ""
    if countdown_text and not countdown_text.casefold().startswith("ends in "):
        countdown_text = "Ends in " + countdown_text
    countdown_html = (
        f"<p class='countdown'>⏳ Programme countdown: {_safe(countdown_text)}</p>"
        if countdown_text else ""
    )

    grouped_rows: dict[tuple[str, str], dict[str, Any]] = {}
    for item in changes:
        suffix = _text(item.get("player_id_last4"), "????")
        curr = _dict(item.get("current"))
        progression_cell = (
            _render_pp_cell(_dict(curr.get("progression")), run_id)
            if initial or item.get("progression_changed")
            else "No Progression change since the previous Email 2."
        )
        loyalty_cell = (
            _render_loyalty_cell(_dict(curr.get("loyalty")), run_id)
            if initial or item.get("loyalty_changed")
            else "No Loyalty change since the previous Email 2."
        )
        signature = (progression_cell, loyalty_cell)
        group = grouped_rows.setdefault(signature, {
            "progression": progression_cell,
            "loyalty": loyalty_cell,
            "players": [],
        })
        group["players"].append({
            "display_name": _text(item.get("display_name"), "IGN unavailable"),
            "player_id_last4": suffix,
        })

    rows = []
    for signature, group in sorted(
        grouped_rows.items(),
        key=lambda pair: (
            pair[0][0].casefold(),
            pair[0][1].casefold(),
        ),
    ):
        players = sorted(
            group["players"],
            key=lambda player: (
                player["display_name"].casefold(),
                player["player_id_last4"],
            ),
        )
        account_cell = "<br>".join(
            "<strong>" + _safe(player["display_name"]) + "</strong>"
            + "<br><small>ID: …" + _safe(player["player_id_last4"]) + "</small>"
            for player in players
        )
        rows.append(
            "<tr>"
            f"<td data-label='Accounts with identical status'>{account_cell}</td>"
            f"<td data-label='Progression · Grenades & milestones'>{group['progression']}</td>"
            f"<td data-label='Loyalty · LP'>{group['loyalty']}</td>"
            "</tr>"
        )

    rows_html = "".join(rows) or "<tr><td colspan='3'>No Progression or Loyalty observations are available.</td></tr>"
    group_count = len(grouped_rows)
    heading = (
        f"Initial snapshot · {len(changes)} account(s) in {group_count} identical-status group(s)"
        if initial else
        f"{len(changes)} account(s) changed · {group_count} identical-status group(s) since the last successfully delivered PP + Loyalty email"
    )
    try:
        run_date = datetime.fromisoformat(finished_at).strftime("%d-%b-%Y")
    except (TypeError, ValueError):
        run_date = finished_at[:10]

    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{{margin:0;padding:12px;background:#eef2ff;color:#172033;font:13px Arial,sans-serif}}.shell{{max-width:1050px;margin:auto}}
.hero{{background:linear-gradient(135deg,#171b4b,#274ea4 58%,#7138a8);color:white;border:1px solid #6579d8;border-radius:15px;padding:17px}}h1{{font-size:19px;margin:0 0 6px}}.meta{{font-size:11px;color:#dbeafe}}
.countdown{{margin:9px 0 0;padding:7px 10px;border-radius:8px;background:#ffffff1f;color:#fff;font-size:12px;font-weight:bold;display:inline-block}}
.section{{background:#fff;border:1px solid #e1e8f0;border-radius:10px;padding:12px;margin-top:10px}}
table{{width:100%;border-collapse:collapse;table-layout:fixed;font-size:11px}}th,td{{padding:8px 7px;vertical-align:top;text-align:left;border-bottom:1px solid #e7edf4;overflow-wrap:anywhere}}
th{{background:#f1f5f9;text-transform:uppercase;font-size:10px;color:#475569}}th:first-child{{width:18%}}th:nth-child(2),th:nth-child(3){{width:41%}}
small{{color:#64748b;font-size:10px}}.note{{font-size:10px;color:#64748b;line-height:1.5}}
@media(max-width:640px){{body{{padding:6px}}table,thead,tbody{{display:block;width:100%}}thead{{display:none}}tr{{display:block;background:#fff;border:1px solid #d9e2ff;border-radius:11px;margin:0 0 9px;padding:5px}}td{{display:block;width:100% !important;padding:7px 6px;border-bottom:1px solid #edf0f7;font-size:10px}}td:last-child{{border-bottom:0}}td:before{{display:block;margin-bottom:3px;color:#5263a8;font-size:9px;font-weight:bold;text-transform:uppercase;letter-spacing:.4px;content:attr(data-label)}}}}
</style></head><body><main class="shell">
<header class="hero"><div style="font-size:10px;letter-spacing:1.4px;color:#dbeafe">🎮 CS REWARDS ARCADE · 💣 PROGRESSION ZONE</div><h1>⭐ Progression + Loyalty Intelligence</h1><div class="meta">{_safe(run_label)} · {_safe(run_date)} · Run #{_safe(run_id)}</div>{countdown_html}</header>
<section class="section"><p>{_safe(heading)}</p>
<table><thead><tr><th>Account</th><th>PROGRESSION · Grenades & milestones</th><th>LOYALTY · LP</th></tr></thead><tbody>{rows_html}</tbody></table></section>
</main></body></html>"""
def _temporary_date_label(value: Any) -> str:
    """Format source-backed dates without exposing verbose timestamps in the email."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            epoch = float(value)
            if epoch > 1_000_000_000_000:
                epoch /= 1000
            return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%d-%b-%Y")
        except (TypeError, ValueError, OverflowError, OSError):
            return ""
    raw = _text(value).strip()
    if not raw:
        return ""
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).strftime("%d-%b-%Y")
    except (TypeError, ValueError, OverflowError):
        pass
    for date_format in ("%Y-%m-%d", "%d-%b-%Y"):
        try:
            return datetime.strptime(raw, date_format).strftime("%d-%b-%Y")
        except (TypeError, ValueError, OverflowError):
            continue
    labelled_start = re.search(
        r"(?i)\bstart(?:\s+date)?\b[^:]*:\s*(\d{1,2}-[A-Za-z]{3}-\d{4}|\d{4}-\d{2}-\d{2})",
        raw,
    )
    if labelled_start:
        return _temporary_date_label(labelled_start.group(1))
    first_date = re.match(
        r"^\s*(\d{4}-\d{2}-\d{2}|\d{1,2}-[A-Za-z]{3}-\d{4})\b",
        raw,
    )
    if first_date:
        return _temporary_date_label(first_date.group(1))
    return ""


def _temporary_period_label(value: Any) -> str:
    """Return a concise date range only when both endpoints are explicit."""
    raw = _text(value).strip()
    date_token = r"(\d{4}-\d{2}-\d{2}|\d{1,2}-[A-Za-z]{3}-\d{4})"
    match = re.search(
        rf"(?i)(?<!\d){date_token}\s+(?:–|—|to|through)\s+{date_token}(?!\d)",
        raw,
    )
    if match:
        first = _temporary_date_label(match.group(1))
        last = _temporary_date_label(match.group(2))
        if first and last:
            return first + " – " + last
    single = _temporary_date_label(raw)
    return "Start: " + single if single else ""


def _render_temporary_cell(
    item: dict[str, Any], current_run_id: str = ""
) -> tuple[str, str, str, str]:
    """Render reward facts only; observation times and campaign timing stay shared/audited."""
    item = _dict(item)
    status = _text(item.get("status"), "unknown").casefold()
    outcome = _text(item.get("reporting_outcome")).casefold()
    if outcome == "bot_confirmed_this_run" or status == "claimed_this_run":
        claim = "Bot-confirmed this run"
        attribution = "Bot · portal confirmation"
    elif outcome == "bot_confirmed_prior_same_cycle" or item.get("bot_confirmed") is True:
        claim = "Bot-confirmed earlier in this reward cycle"
        attribution = "Bot · prior same-cycle confirmation"
    elif outcome == "manual_claimed_newly_eligible":
        claim = "Manual · newly eligible, now portal-claimed"
        attribution = "No matching bot confirmation for this reward/cycle"
    elif outcome == "attention_needed_claimable":
        claim = "Attention Needed · still claimable"
        attribution = "No bot-confirmed claim"
    elif status == "page_detected_reward_inventory_not_checked":
        claim = "No reward inventory scan; no claim inference"
        attribution = "Not a reward record · linkage not established"
    elif status in {"portal_claimed", "already_claimed", "delivered"}:
        claim = "Portal says Claimed · Actor unknown"
        attribution = "No current-run bot confirmation; no eligible-to-claimed transition evidenced"
    else:
        claim = _text(item.get("bot_claim_status"), "No bot claim confirmation recorded")
        attribution = _text(item.get("attribution"), "Not established")

    portal = (
        "Event page detected · reward inventory not checked"
        if status == "page_detected_reward_inventory_not_checked"
        else _state_label(status)
    )
    lifecycle = _text(item.get("lifecycle_status"))
    lifecycle_key = lifecycle.casefold().replace("-", "_").replace(" ", "_")
    if lifecycle and lifecycle_key != "verification_unavailable":
        portal += "\nEvent status: " + lifecycle.replace("_", " ").title()

    if item.get("tiers"):
        tier_bits = []
        for threshold, tier in _dict(item.get("tiers")).items():
            tier = _dict(tier)
            tier_bits.append(
                f"Tier {threshold}: {_text(tier.get('status'), 'unknown')} · "
                + ", ".join(_list(tier.get("reward")))
            )
        portal += "\n" + "\n".join(tier_bits)
    if item.get("balance") is not None:
        portal += f"\nEvent balance: {_text(item.get('balance'))}"
    if item.get("next_threshold") is not None:
        portal += f"\nNext threshold: {_text(item.get('next_threshold'))}"

    quantity = ""
    if item.get("quantity") is not None:
        quantity = f"{item['quantity']} {_text(item.get('unit'))}".strip()
    return portal, claim, attribution, quantity


def _temporary_campaign_timing(changes: list[dict[str, Any]]) -> str:
    """Render one concise timing block per campaign using the freshest countdown."""
    campaigns: dict[str, dict[str, Any]] = {}
    timing_fields = (
        "event_start_at", "event_end_at", "expires_at", "end_at",
        "event_period", "estimated_end_at", "time_remaining",
    )
    for change in changes:
        change = _dict(change)
        item = _dict(change.get("current"))
        campaign_id = _text(
            change.get("campaign_id"),
            _text(change.get("campaign_title"), "Temporary Rewards"),
        )
        campaign = campaigns.setdefault(campaign_id, {
            "title": _text(change.get("campaign_title"), campaign_id),
            "items": [],
        })
        if any(_text(item.get(field)) for field in timing_fields):
            campaign["items"].append(item)

    blocks = []
    for campaign in campaigns.values():
        candidates = sorted(
            campaign["items"],
            key=lambda item: _timestamp_epoch(item.get("observed_at")) or 0,
            reverse=True,
        )
        if not candidates:
            continue

        period_values: list[str] = []
        end_values: list[str] = []
        estimated_values: list[str] = []
        for item in candidates:
            period = (
                _temporary_period_label(item.get("event_period"))
                or _temporary_period_label(item.get("event_start_at"))
            )
            if period and period not in period_values:
                period_values.append(period)

            explicit_end = _temporary_date_label(
                item.get("event_end_at") or item.get("expires_at") or item.get("end_at")
            )
            if explicit_end and explicit_end not in end_values:
                end_values.append(explicit_end)

            estimated_end = _temporary_date_label(item.get("estimated_end_at"))
            if estimated_end and estimated_end not in estimated_values:
                estimated_values.append(estimated_end)

        bits = []
        if len(period_values) == 1:
            bits.append("Period: " + period_values[0])
        elif period_values:
            bits.append("Reward-specific periods: " + "; ".join(period_values))

        if len(end_values) == 1:
            bits.append("Ends: " + end_values[0])
        elif end_values:
            bits.append("Reward-specific expiries: " + "; ".join(end_values))

        if estimated_values:
            remaining_estimates = [
                value for value in estimated_values if value not in end_values
            ]
            if len(remaining_estimates) == 1:
                bits.append("Approx. end: " + remaining_estimates[0])
            elif remaining_estimates:
                bits.append("Reward-specific approximate ends: " + "; ".join(remaining_estimates))

        countdown_item = next(
            (item for item in candidates if _text(item.get("time_remaining"))),
            None,
        )
        if countdown_item:
            bits.append("Portal countdown: " + _text(countdown_item.get("time_remaining")))

        if bits:
            blocks.append(
                "<div class='timing-item'><strong>"
                + _safe(campaign["title"])
                + "</strong><div>"
                + _safe(" · ".join(bits))
                + "</div></div>"
            )

    if not blocks:
        return ""
    return (
        "<section class='section timing-section'><h2>⏳ Campaign timing</h2>"
        + "".join(blocks)
        + "</section>"
    )


def render_temporary_rewards_email(
    *,
    changes: list[dict[str, Any]],
    initial: bool,
    run_label: str,
    finished_at: str,
    campaign_title: str,
    campaign_kind: str,
    run_id: str = "",
    closure: bool = False,
) -> str:
    """Render one pivoted account table with one column per stable campaign/reward identity."""
    columns: dict[tuple[str, str], dict[str, Any]] = {}
    accounts: dict[str, dict[str, Any]] = {}
    run_date = _temporary_date_label(finished_at) or "Run date unavailable"

    for index, change in enumerate(changes):
        change = _dict(change)
        current = _dict(change.get("current"))
        campaign_id = _text(change.get("campaign_id")) or _text(
            change.get("campaign_title") or campaign_title
        )
        identity = _text(change.get("identity")) or _text(
            current.get("reward_id") or current.get("id") or current.get("title")
        )
        if not campaign_id or not identity:
            # Do not merge records whose stable campaign/reward identity is absent.
            campaign_id = campaign_id or "unidentified-campaign"
            identity = identity or f"unidentified-reward-{index + 1}"
        column_key = (campaign_id, identity)
        column = columns.setdefault(column_key, {
            "campaign_title": _text(change.get("campaign_title") or campaign_title or campaign_id),
            "reward_title": _text(current.get("title") or identity),
            "campaign_kind": _text(change.get("campaign_kind") or campaign_kind),
        })

        portal, bot_claim, attribution, quantity = _render_temporary_cell(current, run_id)

        account_key = _text(change.get("account_key"))
        if not account_key:
            display_name = _text(change.get("display_name"), "IGN unavailable")
            suffix = _text(change.get("player_id_last4"), "????")
            account_key = "fallback:" + display_name.casefold() + ":" + suffix.casefold()
            if not display_name or suffix == "????":
                # Missing identity is kept separate rather than risking an account collision.
                account_key += f":record:{index + 1}"
        account = accounts.setdefault(account_key, {
            "display_name": _text(change.get("display_name"), "IGN unavailable"),
            "player_id_last4": _text(change.get("player_id_last4"), "????"),
            "cells": {},
        })

        cell = {
            "portal": portal,
            "bot_claim": bot_claim,
            "attribution": attribution,
            "quantity": quantity,
            "observed_at": _text(current.get("observed_at")),
        }
        existing = account["cells"].get(column_key)
        if existing:
            previous_epoch = _timestamp_epoch(existing.get("observed_at")) or 0
            current_epoch = _timestamp_epoch(cell.get("observed_at")) or 0
            if current_epoch < previous_epoch:
                continue
        account["cells"][column_key] = cell

    ordered_columns = sorted(
        columns.items(),
        key=lambda pair: (
            pair[1]["campaign_title"].casefold(),
            pair[1]["reward_title"].casefold(),
            pair[0][0],
            pair[0][1],
        ),
    )
    ordered_accounts = sorted(
        accounts.items(),
        key=lambda pair: (
            pair[1]["display_name"].casefold(),
            pair[1]["player_id_last4"],
            pair[0],
        ),
    )

    header_cells = ["<th scope='col' class='account-head'>Account</th>"]
    for _, column in ordered_columns:
        header_cells.append(
            "<th scope='col'>"
            f"<strong>{_safe(column['campaign_title'])}</strong><br>"
            f"<span>{_safe(column['reward_title'])}</span>"
            + (
                f"<small>{_safe(column['campaign_kind'])}</small>"
                if column["campaign_kind"] else ""
            )
            + "</th>"
        )

    identical_status_groups: dict[tuple[Any, ...], dict[str, Any]] = {}
    for account_key, account in ordered_accounts:
        # Group only when every rendered reward cell matches exactly. Account
        # identity and observation timestamps are deliberately not part of
        # the signature; all player identities remain present in the grouped cell.
        signature_parts = []
        for column_key, _ in ordered_columns:
            item = account["cells"].get(column_key)
            if not item:
                signature_parts.append((column_key, "", "", "", ""))
            else:
                signature_parts.append((
                    column_key,
                    _text(item.get("portal")),
                    _text(item.get("bot_claim")),
                    _text(item.get("attribution")),
                    _text(item.get("quantity")),
                ))
        signature = tuple(signature_parts)
        group = identical_status_groups.setdefault(signature, {
            "players": [],
            "cells": account["cells"],
        })
        group["players"].append({
            "display_name": account["display_name"],
            "player_id_last4": account["player_id_last4"],
            "account_key": account_key,
        })

    grouped_accounts = sorted(
        identical_status_groups.items(),
        key=lambda pair: tuple(
            _text(player.get("display_name")).casefold()
            for player in sorted(
                pair[1]["players"],
                key=lambda player: (
                    _text(player.get("display_name")).casefold(),
                    _text(player.get("player_id_last4")),
                    _text(player.get("account_key")),
                ),
            )
        ),
    )

    rows = []
    for _, group in grouped_accounts:
        players = sorted(
            group["players"],
            key=lambda player: (
                _text(player.get("display_name")).casefold(),
                _text(player.get("player_id_last4")),
                _text(player.get("account_key")),
            ),
        )
        player_cell = "<br>".join(
            "<strong>" + _safe(player["display_name"]) + "</strong><br><small>ID: …"
            + _safe(player["player_id_last4"]) + "</small>"
            for player in players
        )
        cells = ["<td class='account-cell'>" + player_cell + "</td>"]
        for column_key, _ in ordered_columns:
            item = group["cells"].get(column_key)
            if not item:
                cells.append("<td class='empty-cell'>—</td>")
                continue
            facts = []
            if item["portal"]:
                facts.append("<strong>" + _safe(item["portal"]).replace("\n", "<br>") + "</strong>")
            if item["bot_claim"]:
                facts.append(_safe(item["bot_claim"]))
            if item["attribution"]:
                facts.append(_safe(item["attribution"]))
            if item["quantity"]:
                facts.append("<strong>" + _safe(item["quantity"]) + "</strong>")
            cells.append("<td>" + "<br>".join(facts or ["—"]) + "</td>")
        rows.append("<tr>" + "".join(cells) + "</tr>")

    if rows:
        rows_html = "".join(rows)
    else:
        rows_html = (
            "<tr><td colspan='"
            + str(max(1, len(ordered_columns) + 1))
            + "'>No reward observations are available.</td></tr>"
        )

    heading = (
        "Verified final event closure" if closure
        else (
            f"Initial event/reward snapshot · {len(accounts)} account(s) in {len(grouped_accounts)} identical-status group(s)"
            if initial else
            f"{len(changes)} reward change(s) across {len(accounts)} account(s) · {len(grouped_accounts)} identical-status group(s) since the last successfully delivered campaign email"
        )
    )
    context_note = (
        "Only portal-evidenced reward observations are shown. Event-page context alone does not establish a reward, quantity or claim."
    )
    timing_html = _temporary_campaign_timing(changes)
    table_html = (
        "<div class='table-wrap'><table><thead><tr>"
        + "".join(header_cells)
        + "</tr></thead><tbody>"
        + rows_html
        + "</tbody></table></div>"
    )

    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{{margin:0;padding:12px;background:#f3f6fa;color:#172033;font:13px Arial,sans-serif}}.shell{{max-width:1100px;margin:auto}}
.hero{{background:linear-gradient(135deg,#171b4b,#274ea4 58%,#7138a8);color:white;border:1px solid #6579d8;border-radius:12px;padding:16px}}h1{{font-size:19px;margin:0 0 6px}}h2{{font-size:15px;margin:0 0 9px}}.meta{{font-size:11px;color:#dbeafe}}
.section{{background:#fff;border:1px solid #e1e8f0;border-radius:10px;padding:12px;margin-top:10px}}
.table-wrap{{width:100%;overflow-x:auto;-webkit-overflow-scrolling:touch}}
table{{width:max-content;min-width:100%;border-collapse:collapse;table-layout:auto;font-size:11px}}
th,td{{min-width:190px;max-width:270px;padding:8px 7px;text-align:left;vertical-align:top;border-bottom:1px solid #e7edf4;overflow-wrap:anywhere;line-height:1.45}}
th{{background:#f1f5f9;color:#475569;text-transform:uppercase;font-size:10px}}
th strong,th span{{display:block;text-transform:none;color:#172033;font-size:11px}}
th small{{display:block;margin-top:4px;font-size:9px;color:#64748b;font-weight:normal;text-transform:none}}
.account-head,.account-cell{{min-width:145px;max-width:145px;position:sticky;left:0;z-index:2;background:#fff}}
.account-head{{z-index:3;background:#eaf0ff}}
.account-cell strong{{font-size:11px}}small{{font-size:10px;color:#64748b}}.empty-cell{{color:#94a3b8}}
.note{{font-size:10px;color:#64748b;line-height:1.5;margin:0 0 10px}}
.timing-item{{padding:8px 9px;background:#f1f5ff;border:1px solid #dbe5ff;border-radius:8px;margin-top:6px;line-height:1.5}}
.timing-item strong{{display:block;margin-bottom:2px;color:#33438a}}
@media(max-width:640px){{body{{padding:6px}}.hero{{padding:13px}}.section{{padding:8px}}.table-wrap{{display:block;width:100%;overflow-x:auto}}table{{min-width:max-content}}th,td{{min-width:185px;max-width:225px;padding:7px 6px;font-size:10px}}.account-head,.account-cell{{min-width:125px;max-width:125px}}}}
</style></head><body><main class="shell">
<header class="hero"><div style="font-size:10px;letter-spacing:1.4px;color:#dbeafe">🎮 CS REWARDS ARCADE · 👾 EVENT TRACKER</div><h1>🎯 Temporary Rewards &amp; Events</h1><div class="meta">{_safe(run_label)} · {_safe(run_date)} · Run #{_safe(run_id)}</div></header>
{timing_html}
<section class="section"><p>{_safe(heading)}</p><p class="note">{_safe(context_note)}</p>
{table_html}</section>
</main></body></html>"""


def _temporary_reward_changes(previous: Any, current: Any) -> list[dict[str, Any]]:
    """Compare stable reward identities and classify only evidenced transitions."""
    old_campaigns = _dict(_dict(previous).get("campaigns"))
    new_campaigns = _dict(_dict(current).get("campaigns"))
    changed: list[dict[str, Any]] = []

    def comparable(value: Any) -> Any:
        if isinstance(value, dict):
            ignored = {
                "observed_at", "scanned_at", "observed_run_id", "observed_run_label",
                "time_remaining", "estimated_end_at", "estimated_end_precision",
                "latest_check_at", "latest_check_run_label",
                "attribution", "attribution_basis", "bot_claim_status",
                "bot_confirmation_source", "reporting_outcome", "bot_confirmed",
            }
            result = {}
            for key, item in value.items():
                if key in ignored:
                    continue
                if key == "status":
                    status = _text(item).casefold()
                    if status in {"claimed_this_run", "portal_claimed", "already_claimed", "delivered"}:
                        item = "claimed"
                    elif status in {"available", "claimable"}:
                        item = "claimable"
                result[key] = comparable(item)
            return result
        if isinstance(value, list):
            return [comparable(item) for item in value]
        return value

    terminal_claimed = {"claimed_this_run", "portal_claimed", "already_claimed", "delivered"}
    eligible = {"available", "claimable"}

    for campaign_id in sorted(set(old_campaigns) | set(new_campaigns)):
        before_campaign = _dict(old_campaigns.get(campaign_id))
        after_campaign = _dict(new_campaigns.get(campaign_id))
        campaign = after_campaign or before_campaign
        old_accounts = _dict(before_campaign.get("accounts"))
        new_accounts = _dict(after_campaign.get("accounts"))

        for account_key in sorted(set(old_accounts) | set(new_accounts)):
            before_account = _dict(old_accounts.get(account_key))
            after_account = _dict(new_accounts.get(account_key))
            old_items = _dict(before_account.get("items"))
            new_items = _dict(after_account.get("items"))

            for identity in sorted(set(old_items) | set(new_items)):
                before = _dict(old_items.get(identity))
                after = _dict(new_items.get(identity))
                if not after:
                    continue
                previous_cycle = _text(before.get("cycle_key") or before.get("event_id") or campaign_id)
                current_cycle = _text(after.get("cycle_key") or after.get("event_id") or campaign_id)
                same_cycle = bool(previous_cycle and previous_cycle == current_cycle)
                previous_status = _text(before.get("status")).casefold()
                current_status = _text(after.get("status")).casefold()
                after_record = deepcopy(after)

                if current_status == "claimed_this_run":
                    after_record["reporting_outcome"] = "bot_confirmed_this_run"
                elif (
                    current_status in terminal_claimed
                    and same_cycle
                    and (
                        before.get("bot_confirmed") is True
                        or previous_status == "claimed_this_run"
                    )
                ):
                    after_record["bot_confirmed"] = True
                    after_record["reporting_outcome"] = "bot_confirmed_prior_same_cycle"
                elif (
                    current_status in terminal_claimed
                    and same_cycle
                    and previous_status in eligible
                ):
                    after_record["reporting_outcome"] = "manual_claimed_newly_eligible"
                elif current_status in eligible:
                    after_record["reporting_outcome"] = "attention_needed_claimable"
                elif current_status in {"locked"}:
                    after_record["reporting_outcome"] = "not_yet_eligible"
                else:
                    after_record["reporting_outcome"] = "not_established"

                # A status-label transition among terminal claim states is not a
                # new reward event. In particular Bot-confirmed -> portal Delivered
                # must preserve attribution without generating another Mail 3 row.
                before_for_compare = deepcopy(before)
                if _text(before_for_compare.get("status")).casefold() in terminal_claimed:
                    before_for_compare["status"] = "claimed"
                if _text(after.get("status")).casefold() in terminal_claimed:
                    after_for_compare = deepcopy(after)
                    after_for_compare["status"] = "claimed"
                elif _text(after.get("status")).casefold() in eligible:
                    after_for_compare = deepcopy(after)
                    after_for_compare["status"] = "claimable"
                else:
                    after_for_compare = deepcopy(after)
                if comparable(before_for_compare) == comparable(after_for_compare):
                    continue

                changed.append({
                    "campaign_id": campaign_id,
                    "campaign_title": _text(campaign.get("title"), campaign_id),
                    "campaign_kind": _text(campaign.get("kind"), "Temporary Reward"),
                    "account_key": account_key,
                    "player_id_last4": _text(
                        after_account.get("player_id_last4")
                        or before_account.get("player_id_last4"),
                        "????",
                    ),
                    "display_name": _text(
                        after_account.get("display_name")
                        or before_account.get("display_name"),
                        "IGN unavailable",
                    ),
                    "identity": identity,
                    "previous": before,
                    "current": after_record,
                    "new": not bool(before),
                })
    return changed


def _comparable_value(value: Any) -> Any:
    if isinstance(value, dict):
        ignored = {
            "observed_at", "scanned_at", "last_observed_at", "last_processed_at",
            "observed_run_id", "observed_run_label", "latest_check_at",
            "latest_check_run_label", "latest_attempt_at", "latest_attempt_run_id",
            "latest_attempt_run_label", "freshness", "time_remaining", "ends_in_text",
        }
        return {key: _comparable_value(item) for key, item in value.items() if key not in ignored}
    if isinstance(value, list):
        return [_comparable_value(item) for item in value]
    return value


def prepare_reporting_streams(
    *,
    reporting_state: dict[str, Any],
    run_label: str,
    run_id: str,
    observed_at: str,
) -> dict[str, Any]:
    """Prepare Email 2 and independently cursor-tracked campaign Email 3 messages."""
    cursors = deepcopy(_dict(reporting_state.get("stream_cursors")))
    now_epoch = _timestamp_epoch(observed_at)
    if now_epoch is None:
        now_epoch = datetime.now(timezone.utc).timestamp()

    pp_current = _pp_loyalty_snapshot(reporting_state)
    pp_cursor = _dict(cursors.get("progression_loyalty"))
    pp_previous = _dict(pp_cursor.get("baseline"))
    pp_initial = not bool(pp_previous)
    pp_changes = _changed_accounts(pp_previous, pp_current, stream="progression_loyalty")
    for change in pp_changes:
        previous_account = _dict(change.get("previous"))
        current_account = _dict(change.get("current"))
        change["progression_changed"] = (
            _comparable_value(previous_account.get("progression"))
            != _comparable_value(current_account.get("progression"))
        )
        change["loyalty_changed"] = (
            _comparable_value(previous_account.get("loyalty"))
            != _comparable_value(current_account.get("loyalty"))
        )
    pp_has_observation = any(
        _text(_dict(row.get("progression")).get("state")) not in {"", "not_observed"}
        or _text(_dict(row.get("loyalty")).get("status")) not in {"", "not_observed"}
        for row in _dict(pp_current.get("accounts")).values()
    )
    messages: list[dict[str, Any]] = []
    if pp_has_observation and (pp_initial or pp_changes):
        messages.append({
            "stream": "progression_loyalty",
            "cursor_key": "progression_loyalty",
            "subject_suffix": "Progression + Loyalty Intelligence",
            "html": render_pp_loyalty_email(
                current=pp_current, changes=pp_changes, initial=pp_initial,
                run_label=run_label, finished_at=observed_at, run_id=run_id,
            ),
            "snapshot": pp_current,
            "initial": pp_initial,
            "change_count": len(pp_changes),
        })

    temp_current = _temporary_snapshot(reporting_state, now_epoch)
    # One consolidated Email 3 covers every campaign/event. Migrate prior
    # per-campaign cursors into a comparable aggregate baseline on first use.
    temp_cursor = _dict(cursors.get("temporary_rewards_all"))
    previous_temp = _dict(temp_cursor.get("baseline"))
    if not previous_temp:
        legacy_cursors = _dict(cursors.get("temporary_rewards"))
        legacy_campaigns = {
            campaign_id: _dict(record).get("baseline")
            for campaign_id, record in legacy_cursors.items()
            if isinstance(_dict(record).get("baseline"), dict)
        }
        if legacy_campaigns:
            previous_temp = {"schema_version": SCHEMA_VERSION, "campaigns": legacy_campaigns}
    temp_initial = not bool(_dict(previous_temp.get("campaigns")))
    temp_changes = _temporary_reward_changes(previous_temp, temp_current)
    if temp_changes:
        statuses = [
            _text(_dict(item.get("current")).get("status")).casefold()
            for item in temp_changes
        ]
        explicit_expiry = any(
            status in {"expired", "expired_or_unavailable_after_event_end"}
            for status in statuses
        )
        terminal_statuses = {"expired", "expired_or_unavailable_after_event_end"}
        current_event_campaigns = [
            _dict(campaign) for campaign in _dict(temp_current.get("campaigns")).values()
            if _text(_dict(campaign).get("kind")) == "Configured Event Reward"
        ]
        all_events_expired = bool(current_event_campaigns) and all(
            _text(campaign.get("status")).casefold() == "expired"
            for campaign in current_event_campaigns
        )
        closure = bool(
            not temp_initial and statuses
            and all(status in terminal_statuses for status in statuses)
            and all_events_expired
        )
        changed_campaigns = {
            _text(item.get("campaign_id")) for item in temp_changes
            if _text(item.get("campaign_id"))
        }
        messages.append({
            "stream": "temporary_rewards",
            "cursor_key": "temporary_rewards_all",
            "campaign_id": "all-campaigns",
            "campaign_title": "All Temporary Rewards",
            "campaign_kind": "Consolidated campaigns and events",
            "subject_suffix": (
                "Temporary Rewards Closed" if closure
                else "Temporary Rewards Initial Snapshot" if temp_initial
                else f"Temporary Rewards Update · {len(temp_changes)} changes"
            ),
            "html": render_temporary_rewards_email(
                changes=temp_changes, initial=temp_initial,
                run_label=run_label, finished_at=observed_at,
                campaign_title="All Temporary Rewards",
                campaign_kind="Consolidated campaigns and events",
                run_id=run_id, closure=closure,
            ),
            "snapshot": temp_current,
            "initial": temp_initial,
            "closure": closure,
            "change_count": len(temp_changes),
            "campaign_count": len(changed_campaigns),
        })

    return {
        "messages": messages,
        "cursors": cursors,
        "snapshots": {
            "progression_loyalty": pp_current,
            "temporary_rewards": temp_current,
        },
    }


def _deterministic_message_id(report_event_id: str, stream_key: str) -> str:
    digest = hashlib.sha256(
        f"{report_event_id}|{stream_key}".encode("utf-8")
    ).hexdigest()
    return f"<{digest}@cs-rewards-bot.local>"


def _backup_activity_delta(document: str, *, dedicated_pp: bool, dedicated_temporary: bool) -> str:
    """Remove comparison rows owned by dedicated backup detail streams.

    Daily/Store transitions and directly observed balance deltas remain in the
    continuation. PP/Loyalty and temporary-event rows are rendered only by their
    dedicated streams, preventing the same account/reward from appearing twice.
    """
    source = document or ""
    if not (dedicated_pp or dedicated_temporary):
        return source
    excluded = set()
    if dedicated_pp:
        excluded.update({"Progression", "Loyalty"})
    if dedicated_temporary:
        excluded.update({"Promotions", "Event Rewards"})
    row_pattern = re.compile(r"(?is)<tr\b[^>]*>.*?</tr>")
    def keep_row(match: re.Match[str]) -> str:
        row = match.group(0)
        first_cell = re.search(r"(?is)<td\b[^>]*>(.*?)</td>", row)
        if not first_cell:
            return row
        category = re.sub(r"(?is)<.*?>", " ", first_cell.group(1))
        category = " ".join(html.unescape(category).split())
        return "" if any(category.startswith(label) for label in excluded) else row
    return row_pattern.sub(keep_row, source)


def dispatch_reporting_emails(
    *,
    run_label: str,
    run_id: str,
    started_at: str,
    finished_at: str,
    results: list[dict[str, Any]],
    counts: dict[str, Any],
    roster: list[dict[str, Any]],
    activity_records: list[dict[str, Any]],
    previous_reporting_state: Any,
    portal_claim_audit: Any,
    outstanding_bot_followups: list[dict[str, Any]],
    meta: dict[str, Any],
    send_email: Callable[..., bool],
    pending_manual_claims: Any = None,
    recovery_mode: bool = False,
    manual_daily_recovery: bool = False,
    manual_progression_recovery: bool = False,
    manual_reporting_opt_in: bool = False,
    claim_test_only: bool = False,
    diagnostic_only: bool = False,
    run_attempt: str = "1",
    source_run_id: str = "",
    report_activity_comparison_html: str = "",
) -> dict[str, Any]:
    """Build and independently deliver the explicitly allowed report streams."""
    full_roster_mode = run_label in REPORTABLE_FULL_ROSTER_RUNS
    full_roster_valid = bool(
        full_roster_mode
        and _results_cover_roster(results, roster)
        and all(
            _text(_dict(item).get("processing_mode"), "full_claim") == "full_claim"
            for item in results
        )
    )
    allowed = is_reportable_run(
        run_label,
        manual_daily_recovery=manual_daily_recovery,
        manual_progression_recovery=manual_progression_recovery,
        manual_reporting_opt_in=manual_reporting_opt_in,
        recovery_mode=recovery_mode,
        claim_test_only=claim_test_only,
        diagnostic_only=diagnostic_only,
        results=results,
    )
    if full_roster_mode and not full_roster_valid:
        allowed = False
    if run_label == "Manual Run" and manual_reporting_opt_in and not recovery_mode:
        # The opt-in is for a deliberate manual full-roster report, not a
        # one-account diagnostic or an accidental subset dispatch.
        manual_full_roster_valid = bool(
            _results_cover_roster(results, roster)
            and all(
                _text(_dict(item).get("processing_mode"), "full_claim") == "full_claim"
                for item in results
            )
        )
        if not manual_full_roster_valid:
            allowed = False
    if run_label in REPORTABLE_RECOVERY_RUNS and not recovery_mode:
        allowed = False
    if not allowed:
        return {
            "reporting_allowed": False,
            "report_policy": "SUPPRESS",
            "suppression_reason": (
                "diagnostic_or_claim_test" if diagnostic_only or claim_test_only
                else "no_account_results" if not _list(results)
                else "full_roster_coverage_or_processing_mode_mismatch" if full_roster_mode
                else "recovery_mode_not_verified" if run_label in REPORTABLE_RECOVERY_RUNS
                else "run_label_not_allowlisted_or_opt_in_missing"
            ),
            "command_centre_sent": False,
            "secondary": {},
            "reporting_state": _dict(previous_reporting_state),
            "failed_streams": [],
        }

    # Resolve account names in memory only. No full Player ID is copied into the
    # report-state object or any of the three email streams.
    roster_ids = [_text(_dict(row).get("player_id")).upper() for row in roster]
    display_names = _dict(meta.get("player_display_names"))
    enriched_retries = []
    for raw in outstanding_bot_followups:
        item = deepcopy(_dict(raw))
        raw_pid = _text(item.get("player_id")).upper()
        suffix = _text(item.get("player_id_last4"))[-4:].upper()
        if not suffix:
            suffix = _player_suffix(raw_pid)
        matches = [pid for pid in roster_ids if suffix and pid.endswith(suffix)]
        # Disambiguation is performed locally; even a unique match is never emitted.
        item.pop("player_id", None)
        item["player_id_last4"] = suffix
        matched_pid = raw_pid if raw_pid in roster_ids else (matches[0] if len(matches) == 1 else "")
        if not _text(item.get("display_name")) and matched_pid:
            item["display_name"] = _text(display_names.get(matched_pid), "IGN unavailable")
        if matched_pid:
            item["display_name"] = _safe_display_name(item.get("display_name"), matched_pid)
        else:
            for candidate_pid in roster_ids:
                item["display_name"] = _safe_display_name(item.get("display_name"), candidate_pid)
        enriched_retries.append(item)

    reset_date = _text(
        _dict(meta.get("daily_cycle_email_summary")).get("reset_date"),
        finished_at[:10],
    )
    reporting_state = merge_reporting_state(
        roster=roster,
        results=results,
        activity_records=activity_records,
        previous_state=previous_reporting_state,
        reset_date=reset_date,
        observed_at=finished_at,
        run_id=run_id,
        run_label=run_label,
        portal_claim_audit=portal_claim_audit,
    )

    previous_state = _dict(previous_reporting_state)
    same_cycle = _text(previous_state.get("reset_date")) == reset_date
    same_reported_run = str(previous_state.get("run_id") or "") == str(run_id or "") and bool(run_id)
    previous_sequence = _int(previous_state.get("sequence_number")) or 0
    sequence = (
        previous_sequence if same_cycle and same_reported_run
        else previous_sequence + 1 if same_cycle else 1
    )
    parent_run_id = _text(source_run_id)
    if not parent_run_id:
        previous_run = _dict(meta.get("last_run"))
        previous_id = _text(previous_run.get("run_id"))
        if previous_id and previous_id != str(run_id or ""):
            parent_run_id = previous_id
    # A GitHub workflow rerun retains the same report identity. The cursor
    # below suppresses an Email 1 already delivered for this run ID.
    report_event_id = hashlib.sha256(
        f"cs-rewards|{run_id}|{run_label}".encode("utf-8")
    ).hexdigest()[:24]
    processing_modes: dict[str, int] = {}
    for result in results:
        mode = _text(_dict(result).get("processing_mode"), "full_claim")
        processing_modes[mode] = processing_modes.get(mode, 0) + 1
    lineage = {
        "report_event_id": report_event_id,
        "daily_cycle_id": reset_date,
        "sequence_number": sequence,
        "source_run_id": parent_run_id,
        "source_run_label": _text(_dict(meta.get("last_run")).get("run_label")),
        "scope": {
            "processed_accounts": len(results),
            "configured_accounts": len(roster),
            "processing_modes": processing_modes,
        },
        "scope_label": f"{len(results)}/{len(roster)} processed · " + ", ".join(
            f"{mode}={count}" for mode, count in sorted(processing_modes.items())
        ),
    }
    reporting_state["report_event_id"] = report_event_id
    reporting_state["daily_cycle_id"] = reset_date
    reporting_state["sequence_number"] = sequence
    reporting_state["source_run_id"] = parent_run_id
    reporting_state["source_run_label"] = lineage["source_run_label"]
    reporting_state["actual_scope"] = deepcopy(lineage["scope"])

    command_counts = deepcopy(_dict(counts))
    cycle_summary = _dict(meta.get("daily_cycle_email_summary"))
    if cycle_summary.get("reset_date") == reset_date:
        command_counts["cycle_total_claims"] = _int(cycle_summary.get("total_claims"))
    command_counts.setdefault("attention_count", _int(counts.get("attention_count")))
    command_counts.setdefault("duration_seconds", _dict(meta.get("current_run_record")).get("duration_seconds"))
    command_counts["category_counts"] = {
        "daily": sum((_int(_dict(row).get("daily")) or 0) for row in results),
        "store": sum((_int(_dict(row).get("store")) or 0) for row in results),
        "progression": sum((_int(_dict(row).get("progression")) or 0) for row in results),
        "loyalty": sum((_int(_dict(row).get("loyalty")) or 0) for row in results),
        "temporary": (
            (_int(counts.get("promotional_claims_made")) or 0)
            + (_int(counts.get("event_reward_claims_made")) or 0)
        ),
    }

    morning_primary = is_morning_primary_run(run_label, recovery_mode=recovery_mode)
    manual_records: list[dict[str, Any]] = []
    command_html = render_command_centre_email(
        reporting_state=reporting_state,
        run_label=run_label,
        run_id=run_id,
        started_at=started_at,
        finished_at=finished_at,
        counts=command_counts,
        outstanding_bot_followups=enriched_retries,
        morning_primary=morning_primary,
        report_activity_comparison_html=report_activity_comparison_html,
        lineage=lineage,
        previous_reporting_state=previous_state,
        pending_manual_claims=pending_manual_claims,
        manual_claim_records=manual_records,
        activity_records=activity_records,
    )

    try:
        date_text = datetime.fromisoformat(finished_at).strftime("%d %b")
    except (TypeError, ValueError):
        date_text = finished_at[:10]
    roster_keys = _list(reporting_state.get("configured_account_keys"))
    configured = len(roster_keys)
    processed = sum(
        1 for key in roster_keys
        if _text(_dict(_dict(reporting_state.get("accounts")).get(key)).get("last_run_id")) == str(run_id or "")
    )
    scope_suffix = f"{processed}/{configured} processed · {configured} shown"
    health = "Attention" if (
        (_int(counts.get("actual_failures")) or 0)
        or (_int(counts.get("unconfirmed_claims")) or 0)
        or enriched_retries
    ) else "Completed"
    subject_run_label = (
        "Primary Full Run" if run_label == "Primary Run" and not recovery_mode
        else run_label.replace(" Full Run", " Backup")
    )
    command_subject = (
        f"🎮 CS Hub | {date_text} | {subject_run_label} | {processed}/{configured} Accounts"
    )

    delivery = {"command_centre": False, "secondary": {}, "failed_streams": []}
    command_cursor = _dict(_dict(previous_state.get("stream_cursors")).get("command_centre"))
    command_already_delivered = bool(
        run_id
        and _text(command_cursor.get("last_successful_run_id")) == str(run_id)
    )
    if command_already_delivered:
        delivery["command_centre"] = True
        delivery["command_centre_delivery_status"] = "already_delivered_for_run"

    prepared = prepare_reporting_streams(
        reporting_state=reporting_state,
        run_label=run_label,
        run_id=run_id,
        observed_at=finished_at,
    )
    cursors = deepcopy(prepared["cursors"])
    messages = prepared["messages"]
    pp_message = next((item for item in messages if item.get("stream") == "progression_loyalty"), None)
    temp_message = next((item for item in messages if item.get("stream") == "temporary_rewards"), None)
    pp_cursor = _dict(cursors.get("progression_loyalty"))
    temp_cursor = _dict(cursors.get("temporary_rewards_all"))
    legacy_temp_cursor = _dict(cursors.get("temporary_rewards"))
    legacy_temp_has_baseline = any(
        isinstance(_dict(record).get("baseline"), dict)
        for record in legacy_temp_cursor.values()
    )
    temp_has_baseline = bool(_dict(temp_cursor.get("baseline")).get("campaigns")) or legacy_temp_has_baseline

    def body_content(document: str) -> str:
        source = document or ""
        styles = "".join(re.findall(r"(?is)<style\b[^>]*>.*?</style>", source))
        match = re.search(r"(?is)<body[^>]*>(.*?)</body>", source)
        body = match.group(1) if match else source
        return styles + body

    def send_stream(body: str, subject: str, artifact: str, stream: str, cursor_key: str) -> bool:
        try:
            sent = bool(send_email(
                body,
                subject,
                artifact_name=artifact,
                attach_mobile_image=False,
                message_id=_deterministic_message_id(report_event_id, cursor_key),
                report_event_id=report_event_id,
                report_stream=stream,
            ))
        except Exception as exc:
            delivery["secondary"][cursor_key] = {"sent": False, "error": type(exc).__name__}
            delivery["failed_streams"].append(cursor_key)
            return False
        delivery["secondary"][cursor_key] = {"sent": sent}
        if not sent:
            delivery["failed_streams"].append(cursor_key)
        return sent

    def cursor_record(message: dict[str, Any], cursor_key: str) -> dict[str, Any]:
        return {
            "baseline": message["snapshot"],
            "last_successful_run_id": str(run_id or ""),
            "last_successful_run_label": run_label,
            "last_successful_at": finished_at,
            "message_id": _deterministic_message_id(report_event_id, cursor_key),
        }

    is_primary_report = morning_primary
    is_backup_report = not is_primary_report

    if is_primary_report:
        if not command_already_delivered:
            try:
                delivery["command_centre"] = bool(send_email(
                    command_html,
                    command_subject,
                    artifact_name="email_1_command_centre",
                    attach_mobile_image=True,
                    message_id=_deterministic_message_id(report_event_id, "command_centre"),
                    report_event_id=report_event_id,
                    report_stream="command_centre",
                ))
            except Exception as exc:
                delivery["failed_streams"].append("command_centre")
                delivery["command_centre_error"] = type(exc).__name__
        if delivery["command_centre"] and not command_already_delivered:
            command_record = {
                "last_successful_run_id": str(run_id or ""),
                "last_successful_run_label": run_label,
                "last_successful_at": finished_at,
                "report_event_id": report_event_id,
                "sequence_number": sequence,
            }
            cursors["command_centre"] = command_record
        elif not delivery["command_centre"] and "command_centre" not in delivery["failed_streams"]:
            delivery["failed_streams"].append("command_centre")

        # Mail 2: combined Progression + Loyalty detail, with no invented zeros.
        if pp_message:
            pp_subject = (
                f"🎮 CS Hub | {date_text} | PP + Loyalty | "
                + ("Initial Detail" if pp_message["initial"] else f"{pp_message['change_count']} Changes")
            )
            pp_sent = send_stream(
                pp_message["html"], pp_subject, "email_progression_loyalty",
                "progression_loyalty", "progression_loyalty",
            )
            if pp_sent:
                cursors["progression_loyalty"] = cursor_record(pp_message, "progression_loyalty")
        else:
            pp_has_baseline = bool(_dict(pp_cursor.get("baseline")))
            pp_status = "no_changes" if pp_has_baseline else "not_available"
            pp_status_already_delivered = (
                _text(pp_cursor.get("last_successful_run_id")) == str(run_id or "")
            )
            if pp_status_already_delivered:
                pp_sent = True
            else:
                pp_message_text = (
                    "No Progression/Loyalty changes since the previous successful detail email."
                    if pp_has_baseline else
                    "No verified Progression/Loyalty detail was available in this run. "
                    "Unobserved values are not treated as zero."
                )
                pp_fallback = (
                    "<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'></head><body style='margin:0;padding:12px;background:#eef2ff;font:14px Arial;color:#172033'><main style='max-width:680px;margin:auto;background:#fff;border:1px solid #d9e2ff;border-radius:14px;overflow:hidden'><header style='padding:18px;background:linear-gradient(135deg,#171b4b,#274ea4 58%,#7138a8);color:#fff'><div style='font-size:10px;letter-spacing:1.4px;color:#dbeafe'>🎮 CS REWARDS ARCADE</div><h2 style='margin:8px 0 0'>💣 Progression + Loyalty</h2></header><section style='padding:16px'><p>"
                    + pp_message_text + "</p></section></main></body></html>"
                )
                pp_sent = send_stream(
                    pp_fallback, f"🎮 CS Hub | {date_text} | PP + Loyalty | Status",
                    "email_progression_loyalty", "progression_loyalty", "progression_loyalty",
                )
            if pp_sent and not pp_status_already_delivered:
                pp_status_cursor = deepcopy(pp_cursor)
                pp_status_cursor.update({
                    "observation_status": pp_status,
                    "last_successful_run_id": str(run_id or ""),
                    "last_successful_run_label": run_label,
                    "last_successful_at": finished_at,
                    "message_id": _deterministic_message_id(report_event_id, "progression_loyalty"),
                })
                cursors["progression_loyalty"] = pp_status_cursor

        # Mail 3: PR #148 already consolidates all campaigns into one aggregate stream.
        if temp_message:
            temp_subject = (
                f"🎮 CS Hub | {date_text} | Temporary Rewards | "
                + ("Initial Detail" if temp_message["initial"] else f"{temp_message['change_count']} Changes")
            )
            temp_sent = send_stream(
                temp_message["html"], temp_subject, "email_3_temporary_rewards",
                "temporary_rewards", "temporary_rewards_all",
            )
            if temp_sent:
                cursors["temporary_rewards_all"] = cursor_record(temp_message, "temporary_rewards_all")
        else:
            temp_status = "no_changes" if temp_has_baseline else "not_available"
            temp_status_already_delivered = (
                _text(temp_cursor.get("last_successful_run_id")) == str(run_id or "")
            )
            if temp_status_already_delivered:
                temp_sent = True
            else:
                temp_message_text = (
                    "No Temporary Rewards changes since the previous successful detail email."
                    if temp_has_baseline else
                    "No reportable Temporary Rewards campaign or reward observations were available in this run."
                )
                temp_fallback = (
                    "<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'></head><body style='margin:0;padding:12px;background:#eef2ff;font:14px Arial;color:#172033'><main style='max-width:680px;margin:auto;background:#fff;border:1px solid #d9e2ff;border-radius:14px;overflow:hidden'><header style='padding:18px;background:linear-gradient(135deg,#171b4b,#274ea4 58%,#7138a8);color:#fff'><div style='font-size:10px;letter-spacing:1.4px;color:#dbeafe'>🎮 CS REWARDS ARCADE</div><h2 style='margin:8px 0 0'>👾 Temporary Rewards</h2></header><section style='padding:16px'><p>"
                    + temp_message_text + "</p></section></main></body></html>"
                )
                temp_sent = send_stream(
                    temp_fallback, f"🎮 CS Hub | {date_text} | Temporary Rewards | Status",
                    "email_3_temporary_rewards", "temporary_rewards", "temporary_rewards_all",
                )
            if temp_sent and not temp_status_already_delivered:
                temp_status_cursor = deepcopy(temp_cursor)
                temp_status_cursor.update({
                    "observation_status": temp_status,
                    "last_successful_run_id": str(run_id or ""),
                    "last_successful_run_label": run_label,
                    "last_successful_at": finished_at,
                    "message_id": _deterministic_message_id(report_event_id, "temporary_rewards_all"),
                })
                cursors["temporary_rewards_all"] = temp_status_cursor

    elif is_backup_report:
        # One continuation message carries all category deltas. No category cursor advances
        # unless this combined message is accepted by SMTP.
        delta_parts = []

        # Recovery-only messages must show exact account outcomes even when a
        # partial scope is intentionally excluded from the full-roster delta baseline.
        if recovery_mode:
            delta_parts.append(body_content(
                render_recovery_outcomes_email(results, run_label=run_label, run_id=run_id)
            ))
        if report_activity_comparison_html:
            activity_delta = body_content(report_activity_comparison_html)
            activity_delta = _backup_activity_delta(
                activity_delta,
                dedicated_pp=bool(pp_message),
                dedicated_temporary=bool(temp_message),
            )
            if (
                "No reward-state transitions or comparable balance changes were detected." not in activity_delta
                and re.search(r"(?is)<tr\b[^>]*>.*?<td\b", activity_delta)
            ):
                delta_parts.append(activity_delta)
            elif "No reward-state transitions or comparable balance changes were detected." in activity_delta and not (pp_message or temp_message):
                delta_parts.append(activity_delta)
        if pp_message:
            delta_parts.append(body_content(pp_message["html"]))
        if temp_message:
            delta_parts.append(body_content(temp_message["html"]))

        pp_status_pending = bool(
            not pp_message and not _dict(pp_cursor.get("baseline"))
            and not _text(pp_cursor.get("observation_status"))
        )
        temp_status_pending = bool(
            not temp_message and not temp_has_baseline
            and not _text(temp_cursor.get("observation_status"))
        )
        if pp_status_pending:
            delta_parts.append(
                "<h3>Progression + Loyalty</h3><p>No verified detail was available in the previous report. "
                "The status is being carried forward; unobserved values are not treated as zero.</p>"
            )
        if temp_status_pending:
            delta_parts.append(
                "<h3>Temporary Rewards</h3><p>No verified campaign/reward observation was available in the previous report.</p>"
            )

        if delta_parts:
            backup_body = (
                "<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
                "<style>body{margin:0;padding:10px;font:13px Arial;background:#eef2ff;color:#172033}"
                ".wrap{max-width:760px;margin:auto}.hero{background:linear-gradient(135deg,#171b4b,#274ea4 58%,#7138a8);color:#fff;border:1px solid #6579d8;border-radius:15px;padding:17px}"
                ".section{background:#fff;border:1px solid #d9e2ff;border-radius:12px;padding:14px;margin:10px 0}</style></head><body><main class='wrap'>"
                "<header class='hero'><div>🎮 CS REWARDS ARCADE · 👾 RUN CONTINUATION</div><h2>🏆 Run Update</h2></header>"
                f"<p>{_safe(run_label)} · {processed}/{configured} accounts processed · changes since last successful report</p>"
                + "".join("<section class='section'>" + part + "</section>" for part in delta_parts)
                + "</main></body></html>"
            )
            change_note = f"{len(delta_parts)} change section(s)"
        else:
            backup_body = (
                "<!doctype html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'></head><body style='margin:0;padding:12px;background:#eef2ff;font:14px Arial;color:#172033'><main style='max-width:680px;margin:auto;background:#fff;border:1px solid #d9e2ff;border-radius:14px;overflow:hidden'><header style='padding:18px;background:linear-gradient(135deg,#171b4b,#274ea4 58%,#7138a8);color:#fff'><div style='font-size:10px;letter-spacing:1.4px;color:#dbeafe'>🎮 CS REWARDS ARCADE · 👾 RUN CONTINUATION</div><h2 style='margin:8px 0 0'>🏆 Run Update</h2></header><section style='padding:16px'>"
                f"<p>{_safe(run_label)} completed: {processed}/{configured} accounts processed. "
                "No reportable changes since the previous successful report.</p></section></main></body></html>"
            )
            change_note = "No changes"

        backup_subject = (
            f"🎮 CS Hub | {date_text} | {subject_run_label} | {processed}/{configured} Accounts"
        )
        backup_sent = True if command_already_delivered else send_stream(
            backup_body, backup_subject, "email_backup_continuation",
            "backup_continuation", "backup_continuation",
        )
        delivery["command_centre"] = backup_sent
        delivery["backup_continuation"] = {"sent": backup_sent, "summary": change_note}
        if backup_sent:
            if pp_message:
                cursors["progression_loyalty"] = cursor_record(pp_message, "progression_loyalty")
            elif pp_status_pending:
                cursors["progression_loyalty"] = {
                    "observation_status": "not_available",
                    "last_successful_run_id": str(run_id or ""),
                    "last_successful_run_label": run_label,
                    "last_successful_at": finished_at,
                    "message_id": _deterministic_message_id(report_event_id, "progression_loyalty"),
                }
            if temp_message:
                cursors["temporary_rewards_all"] = cursor_record(temp_message, "temporary_rewards_all")
            elif temp_status_pending:
                cursors["temporary_rewards_all"] = {
                    "observation_status": "not_available",
                    "last_successful_run_id": str(run_id or ""),
                    "last_successful_run_label": run_label,
                    "last_successful_at": finished_at,
                    "message_id": _deterministic_message_id(report_event_id, "temporary_rewards_all"),
                }
            if not command_already_delivered:
                cursors["command_centre"] = {
                    "last_successful_run_id": str(run_id or ""),
                    "last_successful_run_label": run_label,
                    "last_successful_at": finished_at,
                    "report_event_id": report_event_id,
                    "sequence_number": sequence,
                }
        elif "backup_continuation" not in delivery["failed_streams"]:
            delivery["failed_streams"].append("backup_continuation")

    reporting_state["stream_cursors"] = cursors
    reporting_state["last_reporting_run_id"] = str(run_id or "")
    reporting_state["last_reporting_run_label"] = run_label
    reporting_state["last_reporting_at"] = finished_at
    reporting_state["last_report_event_id"] = report_event_id

    return {
        "reporting_allowed": True,
        "report_policy": "ALLOW",
        "report_run_classification": {
            "full_roster_mode": full_roster_mode,
            "full_roster_valid": full_roster_valid,
            "morning_primary": morning_primary,
            "backup_continuation": is_backup_report,
        },
        "command_centre_sent": delivery["command_centre"],
        "secondary": delivery["secondary"],
        "failed_streams": list(dict.fromkeys(delivery["failed_streams"])),
        "reporting_state": reporting_state,
        "pending_manual_claims": manual_records,
        "morning_primary_copyable_report": morning_primary,
        "roster_count": configured,
        "processed_count": processed,
        "report_event_id": report_event_id,
        "lineage": lineage,
    }

