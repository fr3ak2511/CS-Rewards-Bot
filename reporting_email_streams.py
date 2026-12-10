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
            fresh_grenades_observed = bool(
                source_grenades.get("available")
                and source_grenades.get("count") is not None
                and _text(source_grenades.get("observed_at"))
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
                account["progression"]["grenades"]["observed_at"] = _text(
                    source_grenades.get("observed_at"), observed_at
                )
                account["progression"]["grenades"]["observed_run_id"] = str(run_id or "")
                account["progression"]["grenades"]["observed_run_label"] = run_label
        else:
            # A recovery outside Progression scope must not replace the inspection
            # state. A fresh Grenade read may still update the balance independently.
            grenades = _dict(progression.get("grenades"))
            if grenades.get("available"):
                account["progression"]["grenades"] = deepcopy(grenades)
                account["progression"]["grenades"]["observed_at"] = observed_at
                account["progression"]["grenades"]["observed_run_id"] = str(run_id or "")
                account["progression"]["grenades"]["observed_run_label"] = run_label

        loyalty_profile = _dict(activity.get("loyalty_profile"))
        loyalty_status = _text(loyalty_profile.get("status"), "not_checked")
        if loyalty_status != "not_checked":
            prior_profile = deepcopy(_dict(account["loyalty"].get("profile")))
            account["loyalty"]["status"] = loyalty_status
            account["loyalty"]["label"] = _text(activity.get("loyalty"))
            account["loyalty"]["observed_at"] = observed_at
            account["loyalty"]["observed_run_id"] = str(run_id or "")
            account["loyalty"]["observed_run_label"] = run_label
            if loyalty_status == "observed":
                profile = deepcopy(loyalty_profile)
                profile["observed_run_id"] = str(run_id or "")
                profile["observed_run_label"] = run_label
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
                promo_items[identity] = {
                    "identity": identity,
                    "title": _text(item.get("title") or item.get("reward_name"), "Promotion"),
                    "status": _text(item.get("status"), "unknown").casefold(),
                    "key": _text(item.get("key")),
                    "campaign_id": _text(item.get("campaign_id")),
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
                programs[program_id] = program_snapshot
            account["events"] = {
                "programs": programs,
                "scanned_at": observed_at,
                "observed_run_id": str(run_id or ""),
                "observed_run_label": run_label,
            }

        # These rows have already passed account_activity_report's explicit
        # event/reward ID + portal source/timestamp contract.
        temporary_rewards = _list(activity.get("temporary_rewards"))
        if activity.get("temporary_reward_scan_completed") is True and temporary_rewards:
            programs = deepcopy(_dict(account["events"].get("programs")))
            for item in temporary_rewards:
                item = _dict(item)
                event_id = _text(item.get("event_id"))
                reward_id = _text(item.get("reward_id"))
                source = _text(item.get("source")).casefold()
                reward_observed_at = _text(item.get("observed_at"))
                if not event_id or not reward_id or not source.startswith("portal_") or not reward_observed_at:
                    continue
                program = programs.setdefault(event_id, {
                    "program_id": event_id,
                    "name": _text(item.get("event_name"), event_id),
                    "status": "active",
                    "tiers": {},
                })
                program.setdefault("tiers", {})[reward_id] = {
                    "threshold": reward_id,
                    "reward": [_text(item.get("reward_name"))],
                    "status": _text(item.get("status"), "unknown").casefold(),
                    "quantity": _int(item.get("reward_quantity") or item.get("quantity")),
                    "unit": _text(item.get("reward_unit") or item.get("unit")),
                    "attribution": _text(item.get("attribution")),
                    "attribution_basis": _text(item.get("attribution_basis")),
                    "source": source,
                    "observed_at": reward_observed_at,
                    "observed_run_id": str(run_id or ""),
                    "observed_run_label": run_label,
                }
                program["observed_at"] = reward_observed_at
                program["observed_run_id"] = str(run_id or "")
                program["observed_run_label"] = run_label
            account["events"] = {
                "programs": programs,
                "scanned_at": observed_at,
                "observed_run_id": str(run_id or ""),
                "observed_run_label": run_label,
            }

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

    return {
        "schema_version": SCHEMA_VERSION,
        "reset_date": reset_date,
        "run_id": str(run_id or ""),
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
            if not item:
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
            tiers = deepcopy(_dict(program.get("tiers")))
            if end_epoch is not None and now_epoch >= end_epoch:
                status = "expired"
                for tier in tiers.values():
                    tier = _dict(tier)
                    if _text(tier.get("status")) not in {"delivered", "claimed_this_run"}:
                        tier["status"] = "expired_or_unavailable_after_event_end"
            campaign_key = "event:" + _text(program_id)
            campaign = campaign_for(
                campaign_key, _text(program.get("name"), _text(program_id)),
                "Configured Event Reward",
            )
            item = {
                "kind": "Configured Event Reward",
                "identity": _text(program_id),
                "title": _text(program.get("name"), _text(program_id)),
                "status": status,
                "balance": program.get("balance"),
                "next_threshold": program.get("next_threshold"),
                "end_at": end_at,
                "tiers": tiers,
                "observed_at": _text(program.get("observed_at")),
                "observed_run_id": _text(program.get("observed_run_id")),
                "observed_run_label": _text(program.get("observed_run_label")),
                "retry_required": bool(program.get("retry_required")),
            }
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
                    "event_id": _text(program_id),
                    "event_name": _text(program.get("name"), _text(program_id)),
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
) -> str:
    """Render all configured accounts with explicit per-category freshness."""
    accounts = _dict(reporting_state.get("accounts"))
    roster = _list(reporting_state.get("configured_account_keys"))
    configured = len(roster)
    processed_this_run = sum(
        1 for key in roster
        if _text(_dict(accounts.get(key)).get("last_run_id")) == str(run_id or "")
    )
    total_claims = _int(counts.get("claims_made")) or 0
    failures = _int(counts.get("actual_failures")) or 0
    unconfirmed = _int(counts.get("unconfirmed_claims")) or 0
    retries = _list(outstanding_bot_followups)
    lineage = _dict(lineage)

    def cell_state(item: dict[str, Any], current_reset: str) -> str:
        state = _state_label(item.get("state"))
        if item.get("reset_date") and item.get("reset_date") != current_reset:
            state = "Prior cycle · not checked this reset"
        return state + " · " + _freshness_text(item, run_id)

    rows = []
    inspection_rows = []
    portal_claim_rows = []
    direct_rows, inferred_rows, unknown_rows = [], [], []
    attention_count = 0

    def add_current_unresolved_portal_claim(
        account: dict[str, Any], suffix: str, category: str,
        reward_name: str, observation: dict[str, Any],
    ) -> None:
        portal_claim_rows.append(
            "<tr>"
            f"<td>{_safe(account.get('display_name'))}</td>"
            f"<td>…{_safe(suffix)}</td>"
            f"<td>{_safe(category)}</td>"
            f"<td>{_safe(reward_name)}</td>"
            f"<td>{_safe(observation.get('observed_at'), 'Observation time unavailable')}</td>"
            "<td>Portal reports claimed before this run's bot confirmation; claimant not identified.</td>"
            "</tr>"
        )

    for key in roster:
        account = _dict(accounts.get(key)) or _default_account("????", _text(reporting_state.get("reset_date")))
        suffix = _text(account.get("player_id_last4"), "????")
        daily = _dict(account.get("daily"))
        store = _dict(account.get("store"))
        pp = _dict(account.get("progression"))
        loyalty = _dict(account.get("loyalty"))
        lp = _loyalty_value(account)
        promotions = _dict(_dict(account.get("promotions")).get("items"))
        event_programs = _dict(_dict(account.get("events")).get("programs"))

        daily_state = cell_state(daily, _text(reporting_state.get("reset_date")))
        if (
            run_id
            and _text(daily.get("state")).casefold() == "portal_claimed"
            and _text(daily.get("observed_run_id")) == str(run_id)
        ):
            add_current_unresolved_portal_claim(
                account, suffix, "Daily", "Daily Reward", daily
            )
        store_cells = []
        for reward_name in STORE_REWARDS:
            item = _dict(store.get(reward_name))
            store_cells.append(cell_state(item, _text(reporting_state.get("reset_date"))))
            if (
                run_id
                and _text(item.get("state")).casefold() == "already_claimed"
                and _text(item.get("observed_run_id")) == str(run_id)
            ):
                add_current_unresolved_portal_claim(
                    account, suffix, "Store", reward_name, item
                )

        grenades = _dict(pp.get("grenades"))
        if grenades.get("available"):
            progression_text = (
                f"{_state_label(pp.get('state'))}; {grenades.get('count')} Grenades; "
                f"expected minimum {grenades.get('minimum', '—')}; "
                f"next milestone {grenades.get('milestone', '—')} "
                f"({grenades.get('remaining', '—')} remaining); "
                f"{_freshness_text(grenades, run_id)}"
            )
        else:
            progression_text = _state_label(pp.get("state")) + " · balance unavailable/not observed"
        progression_text += " · inspection " + _freshness_text(pp, run_id)

        if lp.get("lp_balance") is not None:
            loyalty_text = (
                f"{lp['lp_balance']} LP; {lp.get('current_level') or 'level unavailable'}; "
                f"next threshold {lp.get('next_level_threshold') or '—'}; "
                f"{_freshness_text(lp, run_id)}"
            )
        else:
            loyalty_text = _text(loyalty.get("label"), _state_label(loyalty.get("status")))
            loyalty_text += " · " + _freshness_text(lp, run_id)

        snowflake = _dict(account.get("snowflake"))
        snowflake_text = (
            f"{snowflake.get('count')} · {_freshness_text(snowflake, run_id)}"
            if snowflake.get("count") is not None else _state_label(snowflake.get("state"))
        )
        if snowflake.get("latest_observation_status") == "unavailable":
            snowflake_text += " · latest read unavailable at " + _text(snowflake.get("latest_attempt_at"))

        promo_statuses: dict[str, int] = {}
        for promo in promotions.values():
            status = _text(_dict(promo).get("status"), "unknown")
            promo_statuses[status] = promo_statuses.get(status, 0) + 1
        promo_summary = ", ".join(
            f"{name.replace('_', ' ')}: {count}" for name, count in sorted(promo_statuses.items())
        ) or "No promotion observations"
        if promotions:
            current_promo_count = sum(
                1 for item in promotions.values()
                if _text(_dict(item).get("observed_run_id")) == str(run_id or "")
            )
            carried_promo_items = [
                _dict(item) for item in promotions.values()
                if _text(_dict(item).get("observed_run_id")) != str(run_id or "")
            ]
            promo_summary += (
                f"; {current_promo_count} item(s) observed this run; "
                f"{len(carried_promo_items)} carried-forward item(s)"
            )
            carried_observations = sorted(
                _text(item.get("observed_at")) for item in carried_promo_items
                if _text(item.get("observed_at"))
            )
            if carried_observations:
                promo_summary += f" (latest carried observation {carried_observations[-1]})"
        promo_scan = _dict(account.get("promotions"))
        promo_freshness = (
            _freshness_text(promo_scan, run_id)
            if _text(promo_scan.get("scanned_at")) else "Store promotions not yet scanned"
        )
        event_scan = _dict(account.get("events"))
        event_freshness = (
            _freshness_text({
                "observed_at": event_scan.get("scanned_at"),
                "observed_run_id": event_scan.get("observed_run_id"),
                "observed_run_label": event_scan.get("observed_run_label"),
            }, run_id)
            if _text(event_scan.get("scanned_at")) else "Configured events not yet scanned"
        )
        event_details = []
        for program_id, raw_program in event_programs.items():
            program = _dict(raw_program)
            delivered = sum(
                1 for tier in _list(program.get("tiers"))
                if _text(_dict(tier).get("status")).casefold() == "delivered"
            )
            tier_total = len(_list(program.get("tiers")))
            event_details.append(
                f"{_text(program.get('name'), program_id)}: "
                f"{_state_label(program.get('status'))}; "
                f"balance { _text(program.get('balance'), 'not captured') }; "
                f"next milestone { _text(program.get('next_threshold'), '—') }; "
                f"{delivered}/{tier_total} tiers Delivered; "
                f"{_freshness_text(program, run_id)}"
            )
        context = _dict(account.get("temporary_event_context"))
        if _text(context.get("status")) == "observed":
            context_note = (
                f"Event page detected: {_text(context.get('event_name'))}; "
                "reward inventory not checked; reward linkage not established; "
                + _freshness_text(context, run_id)
            )
        else:
            context_note = "No verified event-page context"
        event_summary = "; ".join(event_details) or "No configured event programme details"
        promotions_events = (
            f"{len(promotions)} Store promotion(s): {promo_summary}; "
            f"Store scan: {promo_freshness}; {len(event_programs)} configured event programme(s); "
            f"event scan: {event_freshness}; {event_summary}. {context_note}"
        )

        health = _text(account.get("attention_classification"), "Not classified")
        if health.casefold() not in {"no action", "not classified", "not observed"}:
            attention_count += 1
        freshness = (
            "Processed in this run" if _text(account.get("last_run_id")) == str(run_id or "")
            else "Carried forward · " + _text(account.get("last_processed_run"), "prior run")
        )
        rows.append(
            "<tr>"
            f"<td><strong>{_safe(account.get('display_name'), 'IGN unavailable')}</strong>"
            f"<br><small>ID: …{_safe(suffix)}</small><br><small>{_safe(freshness)}</small>"
            f"<br><small>Last processed: {_safe(account.get('last_processed_at'), 'Not processed yet')}</small></td>"
            f"<td>{_safe(daily_state)}</td>"
            f"<td>{_safe(store_cells[0])}</td>"
            f"<td>{_safe(store_cells[1])}</td>"
            f"<td>{_safe(store_cells[2])}</td>"
            f"<td>{_safe(progression_text)}</td>"
            f"<td>{_safe(loyalty_text)}</td>"
            f"<td>{_safe(snowflake_text)}</td>"
            f"<td>{_safe(promotions_events)}</td>"
            f"<td>{_safe(health)}</td>"
            "</tr>"
        )

        pp_state = _text(pp.get("state"), "not_observed")
        pending = bool(pp.get("pending_inspection")) or pp_state in {
            "pending", "blocked", "claim_unconfirmed"
        }
        manual_attention = bool(pp.get("manual_attention_required"))
        if pending or manual_attention:
            attempts = _int(pp.get("inspection_attempts")) or 0
            slots = _int(pp.get("inspection_slots_used") or pp.get("slots_used")) or 0
            inspection_rows.append(
                "<tr>"
                f"<td>{_safe(account.get('display_name'))}</td>"
                f"<td>…{_safe(suffix)}</td>"
                f"<td>{_safe(pp.get('label') or pp_state)}</td>"
                f"<td>{_safe(grenades.get('count') if grenades.get('available') else 'Balance not captured')} Grenades</td>"
                f"<td>{attempts} attempt(s) · {slots} safe slot(s) · same outcome {_int(pp.get('same_outcome_count')) or 0}x</td>"
                f"<td>{_safe(pp.get('detail') or pp.get('next_action') or 'Inspection remains pending')}</td>"
                "</tr>"
            )

        for event in _list(account.get("preexisting_claims")):
            event = _dict(event)
            claim_reset = _text(event.get("reset_date"))
            if claim_reset and claim_reset != _text(reporting_state.get("reset_date")):
                continue
            actor = _text(event.get("actor"), "attribution_unresolved").casefold()
            basis = _text(event.get("attribution_basis")).casefold()
            row = (
                "<tr>"
                f"<td>{_safe(account.get('display_name'))}</td>"
                f"<td>…{_safe(event.get('player_id_last4') or suffix)}</td>"
                f"<td>{_safe(event.get('reward_category'))}</td>"
                f"<td>{_safe(event.get('reward_name'))}</td>"
                f"<td>{_safe(event.get('first_observed_at'))}</td>"
                f"<td>{_safe(event.get('last_observed_at'))}</td>"
                f"<td>{_safe(event.get('observation_count'))}</td>"
                f"<td>{_safe(event.get('attribution_basis') or actor)}</td>"
                "</tr>"
            )
            if "direct" in basis or actor in {"manual_direct", "player_direct", "manual"}:
                direct_rows.append(row)
            elif actor == "player":
                inferred_rows.append(row)
            else:
                unknown_rows.append(row)

    retry_rows = []
    for item in retries:
        item = _dict(item)
        suffix = _text(item.get("player_id_last4"), _player_suffix(item.get("player_id")))
        retry_rows.append(
            "<tr>"
            f"<td>{_safe(item.get('display_name'))}</td>"
            f"<td>…{_safe(suffix)}</td>"
            f"<td>{_safe(', '.join(_list(item.get('targets'))))}</td>"
            f"<td>{_safe(item.get('reason') or item.get('status'), 'Reason not recorded')}</td>"
            f"<td>{_safe(item.get('attempt_count'), 'Not recorded')} · {_safe(item.get('last_result'), 'Last result not recorded')}</td>"
            f"<td>{_safe(item.get('next_action'), 'Revalidate exact saved target before any retry')}</td>"
            "</tr>"
        )

    queued_count = len(inspection_rows)
    rows_html = "".join(rows) or "<tr><td colspan='10'>No configured account rows were available.</td></tr>"
    retry_html = "".join(retry_rows) or "<tr><td colspan='6'>No outstanding bot retry targets.</td></tr>"
    inspection_html = "".join(inspection_rows) or "<tr><td colspan='6'>No pending Progression inspections.</td></tr>"
    portal_claim_html = "".join(portal_claim_rows) or "<tr><td colspan='6'>No Daily/Store rewards were first observed as already claimed in this run without bot confirmation.</td></tr>"
    direct_html = "".join(direct_rows) or "<tr><td colspan='8'>No direct manual/player evidence recorded.</td></tr>"
    inferred_html = "".join(inferred_rows) or "<tr><td colspan='8'>No inferred player-attributed observations recorded.</td></tr>"
    unknown_html = "".join(unknown_rows) or "<tr><td colspan='8'>No actor-unknown observations recorded.</td></tr>"

    cycle_total = counts.get("cycle_total_claims")
    cycle_total_text = _text(cycle_total, "Not available")
    duration_text = _text(counts.get("duration_seconds"), "Not available")
    reconciliation = _text(counts.get("reconciliation_status"), "Not available")
    report_event_id = _text(lineage.get("report_event_id"))
    sequence = _text(lineage.get("sequence_number"))
    parent = _text(lineage.get("parent_run_id"), "No verified parent run")
    scope = _text(lineage.get("scope_label"), f"{processed_this_run}/{configured} processed")

    copy_link = ""
    if run_id.isdigit():
        repository = _text(os.getenv("GITHUB_REPOSITORY"))
        if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            url = f"https://github.com/{repository}/actions/runs/{run_id}#artifacts"
            copy_link = (
                f"<p><a href='{html.escape(url, quote=True)}'>Open this run's full Copy Report and artifacts</a></p>"
                "<p class='note'>The Copy Report remains available for full-roster and recovery runs.</p>"
            )

    category_totals = _dict(counts.get("category_totals"))
    daily_claims = category_totals.get("daily_claimed_this_run")
    store_claims = category_totals.get("standard_store_claimed_this_run")
    pp_claims = category_totals.get("progression_claimed_this_run")
    loyalty_claims = category_totals.get("loyalty_claimed_this_run")
    promo_claims = category_totals.get("promotional_claims_this_run")
    event_claims = category_totals.get("event_reward_claims_this_run")
    temp_claims = (_int(promo_claims) or 0) + (_int(event_claims) or 0) if promo_claims is not None and event_claims is not None else None
    all_claims = category_totals.get("all_claims_this_run")
    grenade_values, lp_values, snowflake_values = [], [], []
    temp_statuses: dict[str, int] = {}
    temp_snapshot = _temporary_snapshot(reporting_state, _timestamp_epoch(finished_at) or datetime.now(timezone.utc).timestamp())
    for account in accounts.values():
        account = _dict(account)
        grenade = _dict(_dict(account.get("progression")).get("grenades"))
        if grenade.get("available") and grenade.get("count") is not None:
            value = _int(grenade.get("count"))
            if value is not None: grenade_values.append(value)
        lp = _loyalty_value(account).get("lp_balance")
        if lp is not None: lp_values.append(_int(lp) or 0)
        wallet = _dict(account.get("snowflake"))
        if wallet.get("count") is not None:
            value = _int(wallet.get("count"))
            if value is not None: snowflake_values.append(value)
    for campaign in _dict(temp_snapshot.get("campaigns")).values():
        for account_row in _dict(_dict(campaign).get("accounts")).values():
            for item in _dict(_dict(account_row).get("items")).values():
                item = _dict(item)
                if _text(item.get("kind")) == "Event Page Context": continue
                status = _text(item.get("status"), "unknown").casefold()
                temp_statuses[status] = temp_statuses.get(status, 0) + 1
    def kpi(value: Any, label: str) -> str:
        return f"<div class='kpi'><strong>{_safe(value, 'N/A')}</strong>{_safe(label)}</div>"
    promotion_observed_this_run = 0
    promotion_carried = 0
    promotion_latest_carried = ""
    promotion_scans_checked = 0
    event_scans_checked = 0
    for account in accounts.values():
        account = _dict(account)
        promo_state = _dict(account.get("promotions"))
        if _text(promo_state.get("scanned_at")):
            if _text(promo_state.get("observed_run_id")) == str(run_id or ""):
                promotion_scans_checked += 1
            for item in _dict(promo_state.get("items")).values():
                item = _dict(item)
                if _text(item.get("observed_run_id")) == str(run_id or ""):
                    promotion_observed_this_run += 1
                else:
                    promotion_carried += 1
                    stamp = _text(item.get("observed_at"))
                    if stamp > promotion_latest_carried: promotion_latest_carried = stamp
        event_state = _dict(account.get("events"))
        if _text(event_state.get("scanned_at")) and _text(event_state.get("observed_run_id")) == str(run_id or ""):
            event_scans_checked += 1
    promo_freshness_summary = (
        f"Store scan: {promotion_scans_checked} account(s) checked this run; "
        f"{promotion_observed_this_run} item(s) observed this run; "
        f"{promotion_carried} carried-forward item(s)"
        + (f" (latest carried observation {promotion_latest_carried})" if promotion_latest_carried else "")
    )
    event_freshness_summary = f"Configured event scan: {event_scans_checked} account(s) checked this run"
    dashboard_kpis = "".join([
        kpi(daily_claims, "Daily claims"), kpi(store_claims, "Standard Store claims"),
        kpi(pp_claims, "Progression claims"), kpi(loyalty_claims, "Loyalty claims"),
        kpi(promo_claims, "Temporary Store promotion claims"),
        kpi(event_claims, "Temporary event reward claims"),
        kpi(temp_claims, "Total temporary reward claims"), kpi(all_claims, "All confirmed claims"),
        kpi(f"{processed_this_run}/{configured}", "Accounts processed"),
        kpi(failures, "Actual failures"), kpi(unconfirmed, "Unconfirmed claims"),
        kpi(len(retries), "Pending bot retries"), kpi(queued_count, "Pending PP inspections"),
        kpi(_int(counts.get("attention_count")) if counts.get("attention_count") is not None else attention_count, "Attention accounts"),
        kpi(f"{sum(grenade_values)} / {len(grenade_values)}", "Last-known Grenades / accounts"),
        kpi(f"{sum(lp_values)} / {len(lp_values)}", "Last-known Loyalty LP / accounts"),
        kpi(f"{sum(snowflake_values)} · {len(snowflake_values)}", "Last-known Snowflake wallet / accounts"),
        kpi(sum(temp_statuses.values()), "Tracked temporary reward records"),
        kpi(temp_statuses.get("available", 0), "Temporary rewards available"),
        kpi(temp_statuses.get("claimed_this_run", 0) + temp_statuses.get("delivered", 0) + temp_statuses.get("portal_claimed", 0) + temp_statuses.get("already_claimed", 0), "Temporary rewards claimed/delivered"),
        kpi(temp_statuses.get("expired", 0) + temp_statuses.get("expired_or_unavailable_after_event_end", 0), "Temporary rewards expired"),
    ])
    manual_sections = ""
    if portal_claim_rows:
        manual_sections += f"<section class='section'><h2>Already claimed before bot confirmation · {len(portal_claim_rows)} observation(s)</h2><p class='note'>Portal shows these Daily/Store rewards as claimed, but does not identify the claimant. They are not bot claims or retry targets.</p><table><thead><tr><th>Account</th><th>ID</th><th>Category</th><th>Reward</th><th>Observed</th><th>Attribution</th></tr></thead><tbody>{portal_claim_html}</tbody></table></section>"
    else:
        manual_sections += "<section class='section'><h2>Already claimed before bot confirmation · 0 observation(s)</h2><p class='note'>No new Daily/Store rewards were first observed as already claimed without bot confirmation in this run.</p></section>"
    if direct_rows or inferred_rows:
        manual_sections += f"<section class='section'><h2>Manual/player-attributed evidence · {len(direct_rows) + len(inferred_rows)}</h2><h3>Direct evidence</h3><table><tbody>{direct_html}</tbody></table><h3>player-attributed (inferred) · not direct portal proof</h3><table><tbody>{inferred_html}</tbody></table></section>"
    if unknown_rows:
        manual_sections += f"<section class='section'><h2>actor unknown · {len(unknown_rows)}</h2><table><tbody>{unknown_html}</tbody></table></section>"
    issues_section = ""
    if retries or inspection_rows or failures or unconfirmed:
        issues_section = f"<section class='section'><h2>Issues requiring attention</h2><p>Failures: <strong>{failures}</strong> · Unconfirmed: <strong>{unconfirmed}</strong> · Pending retries: <strong>{len(retries)}</strong> · Pending PP inspections: <strong>{queued_count}</strong></p><h3>Bot retry targets</h3><table><tbody>{retry_html}</tbody></table><h3>Pending Progression inspections · not claim retries</h3><table><tbody>{inspection_html}</tbody></table></section>"
    report_event_id = _text(lineage.get("report_event_id"))
    sequence = _text(lineage.get("sequence_number"))
    parent = _text(lineage.get("parent_run_id"), "No verified parent run")
    scope = _text(lineage.get("scope_label"), f"{processed_this_run}/{configured} processed")
    copy_link = ""
    if run_id.isdigit():
        repository = _text(os.getenv("GITHUB_REPOSITORY"))
        if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            url = f"https://github.com/{repository}/actions/runs/{run_id}#artifacts"
            copy_link = f"<p><a href='{html.escape(url, quote=True)}'>Open full Copy Report and account-level evidence</a></p>"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{{margin:0;padding:12px;background:#f3f6fa;color:#172033;font:13px Arial,sans-serif}}.shell{{max-width:900px;margin:auto}}
.hero{{background:#17365d;color:white;border-radius:12px;padding:18px;margin-bottom:12px}}h1{{font-size:21px;margin:0 0 8px}}h2{{font-size:15px;margin:0 0 10px}}h3{{font-size:12px;margin:12px 0 6px}}.meta{{font-size:11px;line-height:1.5;color:#dbeafe}}
.kpis{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:7px;margin-top:12px}}.kpi{{background:#fff;color:#17365d;border-radius:8px;padding:9px;min-width:0}}.kpi strong{{display:block;font-size:18px;overflow-wrap:anywhere}}
.section{{background:#fff;border:1px solid #e1e8f0;border-radius:10px;padding:13px;margin:10px 0}}table{{border-collapse:collapse;width:100%;font-size:11px;table-layout:fixed}}th,td{{padding:7px 6px;text-align:left;vertical-align:top;border-bottom:1px solid #e7edf4;overflow-wrap:anywhere}}th{{background:#f1f5f9;color:#475569;font-size:10px;text-transform:uppercase}}.note{{font-size:11px;color:#64748b;line-height:1.5}}
@media(max-width:600px){{body{{padding:6px}}.section{{padding:8px}}.kpis{{grid-template-columns:repeat(2,minmax(0,1fr))}}td,th{{padding:5px 4px;font-size:10px}}}}
</style></head><body><main class="shell">
<header class="hero"><h1>CS Rewards · Daily Dashboard</h1>
<div class="meta">{_safe(run_label)} · {_safe(started_at)} to {_safe(finished_at)} · Run #{_safe(run_id)}</div>
<div class="meta">Cycle {_safe(reporting_state.get('reset_date'))} · Report sequence {_safe(sequence)} · Parent/source run {_safe(parent)} · {_safe(scope)}</div>
<div class="kpis">{dashboard_kpis}</div></header>
<section class="section"><h2>Daily overview</h2>
<p><strong>Confirmed claims this run:</strong> {_safe(all_claims, 'N/A')} · <strong>Cumulative cycle claims:</strong> {_safe(counts.get('cycle_total_claims'), 'Not available')} · <strong>Reconciliation:</strong> {_safe(counts.get('reconciliation_status'), 'Not available')} · <strong>Duration:</strong> {_safe(counts.get('duration_seconds'), 'Not available')} seconds</p>
<p class="note">Claim totals use reconciled category counters. Grenade, Loyalty LP and Snowflake figures are last-known observed balances; the denominator shows how many accounts contributed. Unknown, unavailable and not checked are never converted to zero.</p>
<p class="note">{_safe(promo_freshness_summary)} · {_safe(event_freshness_summary)}.</p>
<p class="note">Temporary rewards: {sum(temp_statuses.values())} tracked records · {temp_statuses.get('available', 0)} available · {temp_statuses.get('claimed_this_run', 0) + temp_statuses.get('delivered', 0) + temp_statuses.get('portal_claimed', 0) + temp_statuses.get('already_claimed', 0)} claimed/delivered · {temp_statuses.get('expired', 0) + temp_statuses.get('expired_or_unavailable_after_event_end', 0)} expired.</p></section>
{manual_sections}
{issues_section}
<footer class="note">CS Rewards Bot · This is the all-rewards dashboard. PP/Loyalty and Temporary Rewards emails are account-level drill-downs for changes only. Full evidence remains in the run artifact. Reporting is read-only.</footer>
{copy_link}</main></body></html>"""



def _render_pp_cell(item: dict[str, Any], current_run_id: str = "") -> str:
    item = _dict(item)
    grenades = _dict(item.get("grenades"))
    bits = [_state_label(item.get("state"))]
    if grenades.get("available"):
        bits.append(f"{grenades.get('count')} Grenades · expected daily minimum {grenades.get('minimum', '—')}")
        bits.append(
            f"Next milestone {grenades.get('milestone', '—')} · "
            f"{grenades.get('remaining', '—')} remaining"
        )
        bits.append(_freshness_text(grenades, current_run_id))
    else:
        bits.append("Grenade balance not currently available")
    if item.get("attempts"):
        bits.append(f"{item['attempts']} inspection attempts · {item.get('slots_used', 0)} safe slots used")
    if item.get("same_outcome_count", 0):
        bits.append(f"same outcome {item['same_outcome_count']}x")
    if item.get("manual_attention_required"):
        bits.append("Manual attention required")
    if item.get("observed_at"):
        bits.append("Inspection observed " + _freshness_text(item, current_run_id))
    if item.get("detail"):
        bits.append(item["detail"])
    return "<br>".join(_safe(bit) for bit in bits)


def _render_loyalty_cell(item: dict[str, Any], current_run_id: str = "") -> str:
    item = _dict(item)
    bits = [_state_label(item.get("status"))]
    if item.get("lp_balance") is not None:
        bits.append(f"{item['lp_balance']} LP")
    if item.get("current_level"):
        bits.append(f"Current tier: {item['current_level']}")
    if item.get("next_level_threshold") is not None:
        bits.append(f"Next tier threshold: {item['next_level_threshold']}")
        if item.get("lp_balance") is not None:
            bits.append(f"{max(0, int(item['next_level_threshold']) - int(item['lp_balance']))} LP to next tier")
    if item.get("program_title"):
        bits.append(item["program_title"])
    if item.get("ends_in_text"):
        bits.append("Programme countdown: " + item["ends_in_text"])
    for tier in _list(item.get("tiers")):
        tier = _dict(tier)
        bits.append(
            f"{_text(tier.get('tier_name'), 'Tier')} · "
            f"{_text(tier.get('status'), 'unknown')} · threshold {_text(tier.get('threshold'), '—')}"
        )
    if item.get("observed_at"):
        bits.append("Last balance/tier observation · " + _freshness_text(item, current_run_id))
    if item.get("latest_check_at") and item.get("status") != "observed":
        bits.append(
            "Latest Loyalty check " + _text(item.get("status"), "unavailable")
            + " at " + _text(item.get("latest_check_at"))
            + " · " + _text(item.get("latest_check_run_label"), "latest run")
        )
    if item.get("label"):
        bits.append(item["label"])
    return "<br>".join(_safe(bit) for bit in bits)



def render_pp_loyalty_email(
    *,
    current: dict[str, Any],
    changes: list[dict[str, Any]],
    initial: bool,
    run_label: str,
    finished_at: str,
    run_id: str = "",
) -> str:
    """Render Progression and Loyalty in adjacent columns, never separate tall tables."""
    rows = []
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
        rows.append(
            "<tr>"
            f"<td><strong>{_safe(item.get('display_name'))}</strong><br><small>ID: …{_safe(suffix)}</small></td>"
            f"<td>{progression_cell}</td>"
            f"<td>{loyalty_cell}</td>"
            "</tr>"
        )
    rows_html = "".join(rows) or "<tr><td colspan='3'>No Progression or Loyalty observations are available.</td></tr>"
    heading = "Initial snapshot" if initial else f"{len(changes)} account(s) changed since the last successfully delivered PP + Loyalty email"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{{margin:0;padding:12px;background:#f3f6fa;color:#172033;font:13px Arial,sans-serif}}.shell{{max-width:1050px;margin:auto}}
.hero{{background:#17365d;color:white;border-radius:12px;padding:16px}}h1{{font-size:19px;margin:0 0 6px}}.meta{{font-size:11px;color:#dbeafe}}
.section{{background:#fff;border:1px solid #e1e8f0;border-radius:10px;padding:12px;margin-top:10px}}
table{{width:100%;border-collapse:collapse;table-layout:fixed;font-size:11px}}th,td{{padding:8px 7px;vertical-align:top;text-align:left;border-bottom:1px solid #e7edf4;overflow-wrap:anywhere}}
th{{background:#f1f5f9;text-transform:uppercase;font-size:10px;color:#475569}}th:first-child{{width:18%}}th:nth-child(2),th:nth-child(3){{width:41%}}
small{{color:#64748b;font-size:10px}}.note{{font-size:10px;color:#64748b;line-height:1.5}}
@media(max-width:640px){{body{{padding:6px}}table{{font-size:10px}}th,td{{padding:5px 4px}}th:first-child{{width:20%}}th:nth-child(2),th:nth-child(3){{width:40%}}}}
</style></head><body><main class="shell">
<header class="hero"><h1>Progression + Loyalty Intelligence</h1><div class="meta">{_safe(run_label)} · {_safe(finished_at)} · Run #{_safe(run_id)}</div></header>
<section class="section"><p>{_safe(heading)}</p><p class="note">Progression inspections, Grenade balances and Loyalty LP/tier observations retain independent freshness. Carried-forward values retain their original observation time. Not checked is not zero. LP is separate from Reward Points and Snowflake wallet balances.</p>
<table><thead><tr><th>Account</th><th>PROGRESSION · Grenades · milestone · inspection</th><th>LOYALTY · LP · tier · delivery</th></tr></thead><tbody>{rows_html}</tbody></table></section>
</main></body></html>"""


def _render_temporary_cell(
    item: dict[str, Any], current_run_id: str = ""
) -> tuple[str, str, str, str]:
    item = _dict(item)
    status = _text(item.get("status"), "unknown").casefold()
    if status == "claimed_this_run":
        claim = "Bot-confirmed this run"
        attribution = "Bot · portal confirmation"
    elif status in {"portal_claimed", "already_claimed", "delivered"}:
        claim = "No current-run bot confirmation"
        attribution = _text(item.get("attribution"), "Actor unknown")
    elif status == "page_detected_reward_inventory_not_checked":
        claim = "No reward inventory scan; no claim inference"
        attribution = "Not a reward record · linkage not established"
    else:
        claim = _text(item.get("bot_claim_status"), "No bot claim confirmation recorded")
        attribution = _text(item.get("attribution"), "Not established")
    portal = _state_label(status)
    if item.get("tiers"):
        tier_bits = []
        for threshold, tier in _dict(item.get("tiers")).items():
            tier = _dict(tier)
            tier_bits.append(
                f"Tier {threshold}: {_text(tier.get('status'), 'unknown')} · "
                + ", ".join(_list(tier.get("reward")))
            )
        portal += "<br>" + "<br>".join(_safe(bit) for bit in tier_bits)
    if item.get("balance") is not None:
        portal += f"<br>Event balance: {_safe(item.get('balance'))}"
    if item.get("next_threshold") is not None:
        portal += f"<br>Next threshold: {_safe(item.get('next_threshold'))}"
    quantity = ""
    if item.get("quantity") is not None:
        quantity = f"{item['quantity']} {_text(item.get('unit'))}".strip()
    expiry = _text(item.get("expires_at") or item.get("end_at"))
    if not expiry and _text(item.get("time_remaining")):
        expiry = "Portal countdown: " + _text(item.get("time_remaining"))
    if not expiry:
        expiry = "No verified expiry supplied"
    if status == "page_detected_reward_inventory_not_checked":
        portal = "Event page detected · reward inventory not checked"
    portal += "<br><small>Observation: " + _safe(
        _freshness_text(item, current_run_id)
    ) + "</small>"
    return portal, claim, attribution, quantity + "\n" + expiry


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
    rows = []
    for change in changes:
        current = _dict(change.get("current"))
        portal, bot_claim, attribution, quantity_expiry = _render_temporary_cell(current, run_id)
        quantity, _, expiry = quantity_expiry.partition("\n")
        rows.append(
            "<tr>"
            f"<td><strong>{_safe(change.get('campaign_title') or campaign_title)}</strong><br>{_safe(current.get('title') or change.get('identity'))}<br><small>{_safe(change.get('campaign_kind') or campaign_kind)}</small></td>"
            f"<td>{_safe(change.get('display_name'))}<br><small>ID: …{_safe(change.get('player_id_last4'), '????')}</small></td>"
            f"<td>{portal}</td>"
            f"<td>{_safe(bot_claim)}</td>"
            f"<td>{_safe(attribution)}</td>"
            f"<td>{_safe(quantity)}</td>"
            f"<td>{_safe(expiry)}</td>"
            "</tr>"
        )
    rows_html = "".join(rows) or "<tr><td colspan='7'>No reward observations are available.</td></tr>"
    heading = (
        "Verified final event closure" if closure
        else ("Initial event/reward snapshot" if initial
              else f"{len(changes)} account/reward change(s) since the last successfully delivered campaign email")
    )
    context_note = (
        "Event page context is not a reward inventory. A page label alone does not establish a linked reward, "
        "quantity, claimant or claim. Unlinked context is shown explicitly as such."
    )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{{margin:0;padding:12px;background:#f3f6fa;color:#172033;font:13px Arial,sans-serif}}.shell{{max-width:1100px;margin:auto}}
.hero{{background:#17365d;color:white;border-radius:12px;padding:16px}}h1{{font-size:19px;margin:0 0 6px}}.meta{{font-size:11px;color:#dbeafe}}
.section{{background:#fff;border:1px solid #e1e8f0;border-radius:10px;padding:12px;margin-top:10px}}
table{{width:100%;border-collapse:collapse;font-size:11px;table-layout:fixed}}th,td{{padding:8px 7px;text-align:left;vertical-align:top;border-bottom:1px solid #e7edf4;overflow-wrap:anywhere}}
th{{background:#f1f5f9;color:#475569;text-transform:uppercase;font-size:10px}}small{{font-size:10px;color:#64748b}}
.note{{font-size:10px;color:#64748b;line-height:1.5}}
@media(max-width:640px){{body{{padding:6px}}th,td{{padding:5px 4px;font-size:10px}}}}
</style></head><body><main class="shell">
<header class="hero"><h1>Temporary Rewards &amp; Events · {_safe(campaign_title)}</h1><div class="meta">{_safe(campaign_kind)} · {_safe(run_label)} · {_safe(finished_at)} · Run #{_safe(run_id)}</div></header>
<section class="section"><p>{_safe(heading)}</p><p class="note">{_safe(context_note)}</p>
<table><thead><tr><th>Campaign / reward</th><th>Account</th><th>Portal state</th><th>Bot claim status</th><th>Attribution</th><th>Verified quantity / unit</th><th>Verified expiry / countdown</th></tr></thead><tbody>{rows_html}</tbody></table></section>
</main></body></html>"""



def _temporary_reward_changes(previous: Any, current: Any) -> list[dict[str, Any]]:
    """Compare event/campaign snapshots, excluding observation-only metadata."""
    old_campaigns = _dict(_dict(previous).get("campaigns"))
    new_campaigns = _dict(_dict(current).get("campaigns"))
    changed: list[dict[str, Any]] = []

    def comparable(value: Any) -> Any:
        if isinstance(value, dict):
            ignored = {
                "observed_at", "scanned_at", "observed_run_id", "observed_run_label",
                "time_remaining", "latest_check_at", "latest_check_run_label",
            }
            return {
                key: comparable(item)
                for key, item in value.items()
                if key not in ignored
            }
        if isinstance(value, list):
            return [comparable(item) for item in value]
        return value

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
                if comparable(before) == comparable(after):
                    continue
                # Absence in a partial scan is not closure. A terminal state must
                # be directly observed and compared as an explicit status transition.
                if not after:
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
                    "current": after,
                    "new": not bool(before),
                })
    return changed


def _comparable_value(value: Any) -> Any:
    if isinstance(value, dict):
        ignored = {
            "observed_at", "scanned_at", "last_observed_at", "last_processed_at",
            "observed_run_id", "observed_run_label", "latest_check_at",
            "latest_check_run_label", "latest_attempt_at", "latest_attempt_run_id",
            "latest_attempt_run_label", "freshness", "time_remaining",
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

    morning_primary = is_morning_primary_run(run_label, recovery_mode=recovery_mode)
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
    )

    try:
        date_text = datetime.fromisoformat(finished_at).strftime("%d-%m-%Y")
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
    command_subject = (
        f"[CS Rewards] Command Centre{' Update' if recovery_mode else ''} | "
        f"{date_text} | {run_label} | {scope_suffix} | {health}"
    )

    delivery = {"command_centre": False, "secondary": {}, "failed_streams": []}
    command_cursor = _dict(_dict(previous_state.get("stream_cursors")).get("command_centre"))
    command_already_delivered = bool(
        run_id
        and _text(command_cursor.get("last_successful_run_id")) == str(run_id)
    )
    if command_already_delivered:
        # The same Actions run ID has already had its Command Centre delivered.
        # Still evaluate Email 2/3 below: a prior attempt may have failed either.
        delivery["command_centre"] = True
        delivery["command_centre_delivery_status"] = "already_delivered_for_run"
    else:
        try:
            delivery["command_centre"] = bool(send_email(
                command_html,
                command_subject,
                artifact_name="email_1_command_centre",
                attach_mobile_image=morning_primary,
                message_id=_deterministic_message_id(report_event_id, "command_centre"),
                report_event_id=report_event_id,
                report_stream="command_centre",
            ))
        except Exception as exc:
            delivery["failed_streams"].append("command_centre")
            delivery["command_centre_error"] = type(exc).__name__
    if delivery["command_centre"] and not command_already_delivered:
        reporting_state.setdefault("stream_cursors", {})["command_centre"] = {
            "last_successful_run_id": str(run_id or ""),
            "last_successful_run_label": run_label,
            "last_successful_at": finished_at,
            "report_event_id": report_event_id,
            "sequence_number": sequence,
        }
    elif not delivery["command_centre"] and "command_centre" not in delivery["failed_streams"]:
        delivery["failed_streams"].append("command_centre")

    prepared = prepare_reporting_streams(
        reporting_state=reporting_state,
        run_label=run_label,
        run_id=run_id,
        observed_at=finished_at,
    )
    cursors = deepcopy(prepared["cursors"])
    for message in prepared["messages"]:
        stream = message["stream"]
        cursor_key = _text(message.get("cursor_key"), stream)
        message_id = _deterministic_message_id(report_event_id, cursor_key)
        if stream == "progression_loyalty":
            if message["initial"]:
                subject = (
                    f"[CS Rewards] Progression + Loyalty | {date_text} | "
                    f"Initial Snapshot | {len(message['snapshot'].get('accounts', {}))} accounts"
                )
            else:
                previous_at = _text(_dict(cursors.get(stream)).get("last_successful_at"), "previous delivery")
                subject = (
                    f"[CS Rewards] Progression + Loyalty Changes | {date_text} | "
                    f"{message['change_count']} changes | Since {previous_at}"
                )
            artifact = "email_progression_loyalty"
        else:
            campaign = _text(message.get("campaign_title"), "Temporary Rewards")
            campaign_count = _int(message.get("campaign_count")) or 0
            if message.get("closure"):
                subject = f"[CS Rewards] Temporary Rewards | {date_text} | Verified closure · {message['change_count']} changes"
            elif message.get("initial"):
                subject = f"[CS Rewards] Temporary Rewards | {date_text} | Initial snapshot · {campaign_count} campaigns"
            else:
                subject = f"[CS Rewards] Temporary Rewards | {date_text} | {message['change_count']} changes · {campaign_count} campaigns"
            artifact = "email_3_temporary_rewards"

        try:
            sent = bool(send_email(
                message["html"],
                subject,
                artifact_name=artifact,
                attach_mobile_image=False,
                message_id=message_id,
                report_event_id=report_event_id,
                report_stream=stream,
                report_campaign_id=_text(message.get("campaign_id")),
            ))
        except Exception as exc:
            sent = False
            delivery["secondary"][cursor_key] = {"sent": False, "error": type(exc).__name__}
        else:
            delivery["secondary"][cursor_key] = {
                "sent": sent,
                "change_count": message["change_count"],
                "campaign_title": _text(message.get("campaign_title")),
            }

        if sent:
            cursor_record = {
                "baseline": message["snapshot"],
                "last_successful_run_id": str(run_id or ""),
                "last_successful_run_label": run_label,
                "last_successful_at": finished_at,
                "message_id": message_id,
            }
            if stream == "progression_loyalty":
                cursors["progression_loyalty"] = cursor_record
            else:
                cursors["temporary_rewards_all"] = cursor_record
        else:
            delivery["failed_streams"].append(cursor_key)

    reporting_state["stream_cursors"] = cursors
    reporting_state["last_reporting_run_id"] = str(run_id or "")
    reporting_state["last_reporting_run_label"] = run_label
    reporting_state["last_reporting_at"] = finished_at
    reporting_state["last_report_event_id"] = report_event_id

    return {
        "reporting_allowed": True,
        "report_policy": "ALLOW",
        "command_centre_sent": delivery["command_centre"],
        "secondary": delivery["secondary"],
        "failed_streams": list(dict.fromkeys(delivery["failed_streams"])),
        "reporting_state": reporting_state,
        "morning_primary_copyable_report": morning_primary,
        "roster_count": configured,
        "processed_count": processed,
        "report_event_id": report_event_id,
        "lineage": lineage,
    }

