"""Change-only reporting for comparable full-roster CS Rewards runs.

This module is report-only. It builds a masked, compact snapshot from canonical
account activity and compares it with the last successfully emailed full-roster
snapshot. It never reads or writes claim, retry, recovery, queue, or scheduler
state. Missing observations are never interpreted as zero or as a state change.
"""
from __future__ import annotations

from html import escape
from typing import Any


SCHEMA_VERSION = 2


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if result >= 0 else None


def _signed_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _display_state(value: Any) -> str:
    raw = _text(value)
    labels = {
        "portal_claimed_actor_unknown": "Already claimed before bot check · actor unknown",
        "portal_claimed": "Already claimed before bot check · actor unknown",
        "already_claimed": "Already claimed before bot check · actor unknown",
        "bot_confirmed": "Bot confirmed",
        "claimed_by_bot": "Bot confirmed",
        "claimed_by_bot_prior_cycle": "Bot confirmed earlier this cycle",
        "new_claim_confirmed": "Bot confirmed",
        "available_not_claimed": "Available · not claimed",
        "claim_unconfirmed": "Claim unconfirmed",
        "checked_no_claim": "Checked · no claim",
        "not_checked": "Not checked",
        "claimed": "Portal says Claimed · actor not established",
        "claimed_this_run": "Bot-confirmed this run",
        "bot_confirmed": "Bot confirmed",
        "bot_confirmed_prior_same_cycle": "Bot confirmed earlier this reward cycle",
        "manual_claimed": "Manual · newly eligible, then claimed",
        "attention_needed": "Attention Needed · still claimable",
        "not_yet_eligible": "Not yet eligible",
        "delivered": "Portal says Delivered · actor not established",
        "expired": "Expired",
        "unavailable": "Unavailable",
    }
    return labels.get(raw.casefold(), raw or "Unknown · not established")


def _normalize_daily_store(state: Any) -> str:
    value = _text(state).casefold()
    if value in {"claimed_by_bot", "claimed_by_bot_prior_cycle", "new_claim_confirmed"}:
        return "bot_confirmed"
    labels = {
        "portal_claimed": "portal_claimed_actor_unknown",
        "already_claimed": "portal_claimed_actor_unknown",
        "available": "attention_needed",
        "claimable": "attention_needed",
        "claim_unconfirmed": "claim_unconfirmed",
        "retry_queued": "claim_unconfirmed",
        "checked_no_reward": "checked_no_claim",
        "not_checked": "not_checked",
        "unknown": "unknown",
    }
    return labels.get(value, value or "unknown")


def _promotion_status(detail: Any) -> tuple[str, str] | None:
    value = _text(detail)
    if not value.endswith(")") or " (" not in value:
        return None
    title, raw = value.rsplit(" (", 1)
    raw = raw[:-1].strip().casefold()
    state = {
        "claimed this run": "bot_confirmed",
        "already claimed": "portal_claimed_actor_unknown",
        "claimed": "portal_claimed_actor_unknown",
        "unavailable": "unavailable",
        "claim unconfirmed": "claim_unconfirmed",
        "click failed": "click_failed",
        "claimable": "attention_needed",
        "popup blocked": "popup_blocked",
    }.get(raw, "unknown")
    title = _text(title)
    return (title, state) if title else None


def _fresh_grenade(progression: dict[str, Any]) -> int | None:
    grenade = _dict(progression.get("grenades"))
    if grenade.get("available") is not True:
        return None
    if not _text(grenade.get("freshness")).casefold().startswith("fresh"):
        return None
    return _int(grenade.get("count"))


def build_report_activity_snapshot(
    records: Any,
    *,
    run_id: Any,
    run_label: Any,
    timestamp: Any,
    reset_date: Any,
    configured_player_count: Any,
) -> dict[str, Any]:
    """Build a small privacy-minimized per-account baseline snapshot.

    Only the last four account-ID characters are retained. Observation times,
    observation counters, display-name history and raw IDs are deliberately
    excluded because they are not reward-state changes.
    """
    configured = _int(configured_player_count)
    accounts: dict[str, Any] = {}
    duplicate_suffixes: set[str] = set()
    for row in _list(records):
        if not isinstance(row, dict):
            continue
        suffix = _text(row.get("player_id_last4"))[-4:].upper()
        if not suffix:
            continue
        if suffix in accounts:
            duplicate_suffixes.add(suffix)
            continue

        daily = _dict(row.get("daily"))
        store = _dict(row.get("store"))
        progression = _dict(row.get("progression"))
        loyalty = _dict(row.get("loyalty_profile"))
        snowflake = _dict(row.get("snowflake_balance"))

        rewards: dict[str, dict[str, str]] = {}
        daily_state = _normalize_daily_store(daily.get("state"))
        if daily_state != "not_checked":
            rewards["Daily Reward"] = {"category": "Daily", "state": daily_state}

        for item in _list(store.get("item_states")):
            if not isinstance(item, dict):
                continue
            state = _normalize_daily_store(item.get("state"))
            if state == "not_checked":
                continue
            name = _text(item.get("name")) or f"Store reward #{_int(item.get('index')) or 0}"
            index = _int(item.get("index"))
            identity = f"Store reward #{index}" if index is not None and index > 0 else name
            rewards[identity] = {"category": "Store", "label": name, "state": state}

        promotion_scanned = _text(row.get("promotions")).casefold().startswith("scanned")
        if promotion_scanned:
            for detail in _list(row.get("promotion_details")):
                parsed = _promotion_status(detail)
                if parsed:
                    title, state = parsed
                    rewards[f"Promotion: {title}"] = {
                        "category": "Promotions", "state": state,
                        "cycle_key": "promotion:" + title.casefold(),
                    }

        cycle_key = _text(loyalty.get("cycle_key"))
        loyalty_observed = (
            _text(loyalty.get("status")) == "observed"
            and loyalty.get("cycle_identity_available") is True
            and bool(cycle_key)
        )
        if loyalty_observed:
            for tier in _list(loyalty.get("tiers")):
                if not isinstance(tier, dict):
                    continue
                name = _text(tier.get("tier_name")) or "Unknown tier"
                threshold = _int(tier.get("threshold"))
                raw_state = _text(tier.get("status")).casefold() or "unknown"
                state = (
                    "bot_confirmed" if tier.get("bot_confirmed") is True
                    else "portal_claimed_actor_unknown" if raw_state == "delivered"
                    else "attention_needed" if raw_state == "claimable"
                    else "not_yet_eligible" if raw_state == "locked"
                    else raw_state
                )
                tier_key = _text(tier.get("tier_key"))
                identity = (
                    f"Loyalty tier [{tier_key}]"
                    if tier.get("identity_unique") is True and tier_key
                    else f"Loyalty: {name}" + (f" ({threshold} LP)" if threshold is not None else "")
                )
                rewards[identity] = {
                    "category": "Loyalty",
                    "state": state,
                    "cycle_key": cycle_key,
                    "tier_key": tier_key,
                    "identity_unique": tier.get("identity_unique") is True,
                    "threshold": threshold,
                }

        event_scanned = row.get("temporary_reward_scan_completed") is True
        if event_scanned:
            for item in _list(row.get("temporary_rewards")):
                if not isinstance(item, dict):
                    continue
                event_id = _text(item.get("event_id"))
                reward_id = _text(item.get("reward_id"))
                event_name = _text(item.get("event_name"))
                reward_name = _text(item.get("reward_name"))
                if not all((event_id, reward_id, event_name, reward_name)):
                    continue
                event_identity = f"{event_id}|{reward_id}"
                identity = f"Event reward [{event_identity}]"
                raw_event_state = _text(item.get("status")).casefold() or "unknown"
                event_state = (
                    "bot_confirmed" if item.get("bot_confirmed") is True or raw_event_state == "claimed_this_run"
                    else "portal_claimed_actor_unknown" if raw_event_state in {"portal_claimed", "already_claimed", "delivered"}
                    else "attention_needed" if raw_event_state in {"available", "claimable"}
                    else "not_yet_eligible" if raw_event_state == "locked"
                    else raw_event_state
                )
                is_daily_shared = (
                    _text(item.get("linkage_basis"))
                    == "owner_confirmed_shared_claim_state_on_store_and_event_page"
                )
                event_cycle_key = (
                    _text(reset_date) if is_daily_shared
                    else _text(item.get("cycle_key") or item.get("event_period") or item.get("event_start_at") or event_id)
                )
                rewards[identity] = {
                    "category": "Event Rewards",
                    "label": f"{event_name} / {reward_name}",
                    "state": event_state,
                    "event_identity": event_identity,
                    "cycle_key": event_cycle_key,
                    "cycle_scope": "daily_reset" if is_daily_shared else "event_cycle",
                    "threshold": _int(item.get("threshold")),
                }

        # Progression has no stable per-card identity in this canonical row.
        # Track only an actionable account-level inspection state, never claim
        # counts or transient "checked/no claim" outcomes.
        pp_state = _text(progression.get("state")).casefold()
        pp_actionable = bool(
            progression.get("attention_required")
            or progression.get("pending_inspection")
            or pp_state in {"pending", "blocked", "claim_unconfirmed"}
        )
        if pp_actionable:
            rewards["Progression inspection"] = {
                "category": "Progression",
                "state": pp_state or "pending",
            }

        balances: dict[str, Any] = {}
        grenade_count = _fresh_grenade(progression)
        if grenade_count is not None:
            balances["Grenades"] = {
                "value": grenade_count,
                "status": _text(_dict(progression.get("grenades")).get("status")) or "observed",
            }
        if _text(snowflake.get("state")) == "observed" and _int(snowflake.get("count")) is not None:
            balances["Snowflakes"] = {"value": _int(snowflake.get("count")), "status": "observed"}
        lp_balance = _int(loyalty.get("lp_balance"))
        if loyalty_observed and _text(loyalty.get("lp_balance_status")) == "observed" and lp_balance is not None:
            balances["Loyalty Points"] = {
                "value": lp_balance,
                "status": "observed",
                "cycle_key": cycle_key,
            }

        accounts[suffix] = {
            "account": _text(row.get("display_name"))[:80] or "IGN unavailable",
            "rewards": rewards,
            "balances": balances,
            "promotion_scan_completed": promotion_scanned,
            "event_scan_completed": event_scanned,
            "progression_observed": pp_state not in {"", "not_checked"},
            "loyalty_cycle_key": cycle_key if loyalty_observed else "",
        }

    for suffix in duplicate_suffixes:
        accounts.pop(suffix, None)

    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": _text(run_id),
        "run_label": _text(run_label),
        "timestamp": _text(timestamp),
        "reset_date": _text(reset_date),
        "configured_player_count": configured,
        "account_count": len(accounts),
        "ambiguous_suffix_count": len(duplicate_suffixes),
        "accounts": accounts,
    }


def build_report_activity_baseline(snapshot: Any) -> dict[str, Any]:
    """Return the persisted, privacy-minimized comparison checkpoint.

    Current-run display names are used only while rendering that run's email.
    The durable baseline retains masked account suffixes, comparable reward
    states and directly observed balances, but never account display names.
    """
    source = _dict(snapshot)
    accounts: dict[str, Any] = {}
    for raw_suffix, raw_account in _dict(source.get("accounts")).items():
        suffix = _text(raw_suffix)[-4:].upper()
        account = _dict(raw_account)
        if len(suffix) != 4:
            continue
        rewards: dict[str, Any] = {}
        for identity, raw_reward in _dict(account.get("rewards")).items():
            reward = _dict(raw_reward)
            rewards[_text(identity)] = {
                key: reward[key]
                for key in (
                    "category", "state", "cycle_key", "event_identity", "label",
                    "tier_key", "threshold", "cycle_scope",
                )
                if key in reward
            }
        balances: dict[str, Any] = {}
        for label, raw_balance in _dict(account.get("balances")).items():
            balance = _dict(raw_balance)
            balances[_text(label)] = {
                key: balance[key]
                for key in ("value", "status", "cycle_key")
                if key in balance
            }
        accounts[suffix] = {
            "rewards": rewards,
            "balances": balances,
            "promotion_scan_completed": account.get("promotion_scan_completed") is True,
            "event_scan_completed": account.get("event_scan_completed") is True,
            "progression_observed": account.get("progression_observed") is True,
            "loyalty_cycle_key": _text(account.get("loyalty_cycle_key")),
        }

    return {
        "schema_version": source.get("schema_version"),
        "run_id": _text(source.get("run_id")),
        "run_label": _text(source.get("run_label")),
        "timestamp": _text(source.get("timestamp")),
        "reset_date": _text(source.get("reset_date")),
        "configured_player_count": _int(source.get("configured_player_count")),
        "account_count": len(accounts),
        "ambiguous_suffix_count": _int(source.get("ambiguous_suffix_count")) or 0,
        "accounts": accounts,
    }


def compare_report_activity_snapshots(
    current: Any,
    previous: Any,
) -> dict[str, Any]:
    """Compare compatible baselines, using only positive, comparable evidence."""
    current = _dict(current)
    previous = _dict(previous)
    if current.get("schema_version") != SCHEMA_VERSION or previous.get("schema_version") != SCHEMA_VERSION:
        return {"status": "baseline_pending", "note": "No compatible reward-state baseline is available; this run will establish it."}

    current_count = _int(current.get("configured_player_count"))
    previous_count = _int(previous.get("configured_player_count"))
    current_accounts = _dict(current.get("accounts"))
    previous_accounts = _dict(previous.get("accounts"))
    if not current_count or current_count != previous_count or len(current_accounts) != current_count or len(previous_accounts) != previous_count:
        return {
            "status": "baseline_pending",
            "note": "The saved reward-state baseline does not match the configured roster coverage. No reward deltas are inferred; this run establishes a fresh baseline.",
        }

    common = set(current_accounts) & set(previous_accounts)
    if len(common) != current_count:
        return {
            "status": "baseline_pending",
            "note": "The saved reward-state baseline does not match the current masked account set. No reward deltas are inferred; this run establishes a fresh baseline.",
        }

    reset_changed = _text(current.get("reset_date")) != _text(previous.get("reset_date"))
    reward_changes: list[dict[str, str]] = []
    balance_changes: list[dict[str, Any]] = []

    def add_reward(suffix: str, category: str, reward: str, old: str, new: str) -> None:
        account = _dict(current_accounts.get(suffix))
        reward_changes.append({
            "account": _text(account.get("account")) or "IGN unavailable",
            "suffix": suffix,
            "category": category,
            "reward": reward,
            "previous": old,
            "current": new,
        })

    for suffix in sorted(common):
        old_account = _dict(previous_accounts[suffix])
        new_account = _dict(current_accounts[suffix])
        old_rewards = _dict(old_account.get("rewards"))
        new_rewards = _dict(new_account.get("rewards"))

        # Daily and standard Store are reset-scoped. A new daily reset is not
        # misreported as hundreds of reward transitions; the claim KPI shows it.
        for identity in sorted(set(old_rewards) | set(new_rewards)):
            old_item = _dict(old_rewards.get(identity))
            new_item = _dict(new_rewards.get(identity))
            category = _text(new_item.get("category") or old_item.get("category"))
            if reset_changed and category in {"Daily", "Store"}:
                continue
            if category == "Promotions" and not (
                old_account.get("promotion_scan_completed") is True
                and new_account.get("promotion_scan_completed") is True
            ):
                continue
            if category == "Event Rewards" and not (
                old_account.get("event_scan_completed") is True
                and new_account.get("event_scan_completed") is True
            ):
                continue
            cycle_changed = False
            if category in {"Loyalty", "Event Rewards", "Promotions"}:
                old_cycle = _text(
                    old_item.get("cycle_key")
                    or (old_account.get("loyalty_cycle_key") if category == "Loyalty" else "")
                )
                new_cycle = _text(
                    new_item.get("cycle_key")
                    or (new_account.get("loyalty_cycle_key") if category == "Loyalty" else "")
                )
                if not old_cycle or not new_cycle:
                    continue
                cycle_changed = old_cycle != new_cycle
                if cycle_changed and not (
                    category == "Event Rewards"
                    and _text(new_item.get("cycle_scope")).casefold() == "daily_reset"
                ):
                    continue
            old_state = _text(old_item.get("state"))
            new_state = _text(new_item.get("state"))
            if category in {"Daily", "Store"}:
                # Standard Daily/Store rows can be absent or unknown when an
                # account was not conclusively inspected. Missing/unknown data
                # is not proof that a previously observed reward was resolved.
                comparable_states = {
                    "bot_confirmed", "portal_claimed_actor_unknown",
                    "attention_needed", "available_not_claimed",
                    "claim_unconfirmed", "checked_no_claim",
                }
                if identity not in new_rewards or new_state not in comparable_states:
                    continue
                if old_item and old_state not in comparable_states:
                    continue
            # Preserve bot attribution if the portal later renders the same
            # same-cycle claim as Delivered/Claimed without another bot action.
            if (
                old_state == "bot_confirmed"
                and new_state == "portal_claimed_actor_unknown"
                and not cycle_changed
                and not (reset_changed and category in {"Daily", "Store"})
            ):
                continue

            # A non-bot claim is Manual only when newly available eligibility is
            # evidenced between comparable runs. A daily-reset event reward is a
            # new eligible reward after its cycle key changes.
            loyalty_identity_valid = (
                category != "Loyalty"
                or (
                    bool(_text(new_item.get("tier_key")))
                    and new_item.get("identity_unique") is True
                )
            )
            if (
                new_state == "portal_claimed_actor_unknown"
                and loyalty_identity_valid
                and (
                    old_state in {"attention_needed", "available_not_claimed", "claimable"}
                    and not cycle_changed
                    or (
                        cycle_changed
                        and category == "Event Rewards"
                        and _text(new_item.get("cycle_scope")).casefold() == "daily_reset"
                    )
                )
            ):
                new_state = "manual_claimed"

            # A Loyalty tier can move directly from Locked to Delivered between
            # snapshots. Only a uniquely identified tier can use LP threshold evidence.
            if (
                category == "Loyalty"
                and loyalty_identity_valid
                and new_state == "portal_claimed_actor_unknown"
                and old_state == "not_yet_eligible"
            ):
                threshold = _int(new_item.get("threshold"))
                old_lp = _int(_dict(_dict(old_account.get("balances")).get("Loyalty Points")).get("value"))
                new_lp = _int(_dict(_dict(new_account.get("balances")).get("Loyalty Points")).get("value"))
                if threshold is not None and old_lp is not None and new_lp is not None and old_lp < threshold <= new_lp:
                    new_state = "manual_claimed"

            if old_state == new_state:
                continue
            # Disappearance is not proof of resolution for page-scanned rewards.
            if identity not in new_rewards and category in {"Promotions", "Event Rewards", "Loyalty"}:
                continue
            # A progression pending item is resolved only after the current run
            # records an actual inspection outcome; a skipped inspection is not closure.
            if identity == "Progression inspection" and not new_account.get("progression_observed"):
                continue
            if not old_state:
                old_state = "not previously observed"
            if not new_state:
                new_state = "no longer outstanding"
            reward_label = _text(new_item.get("label") or old_item.get("label") or identity)
            add_reward(suffix, category, reward_label, old_state, new_state)

        old_balances = _dict(old_account.get("balances"))
        new_balances = _dict(new_account.get("balances"))
        for label in sorted(set(old_balances) & set(new_balances)):
            old_item = _dict(old_balances.get(label))
            new_item = _dict(new_balances.get(label))
            if label == "Loyalty Points":
                old_cycle = _text(old_item.get("cycle_key"))
                new_cycle = _text(new_item.get("cycle_key"))
                if not old_cycle or old_cycle != new_cycle:
                    continue
            old_value = _int(old_item.get("value"))
            new_value = _int(new_item.get("value"))
            if old_value is None or new_value is None or old_value == new_value:
                continue
            balance_changes.append({
                "account": _text(new_account.get("account")) or "IGN unavailable",
                "suffix": suffix,
                "label": label,
                "previous": old_value,
                "current": new_value,
                "delta": new_value - old_value,
            })

    return {
        "status": "available",
        "baseline": {
            "run_id": _text(previous.get("run_id")),
            "run_label": _text(previous.get("run_label")),
            "timestamp": _text(previous.get("timestamp")),
            "reset_date": _text(previous.get("reset_date")),
        },
        "current": {
            "run_id": _text(current.get("run_id")),
            "run_label": _text(current.get("run_label")),
            "timestamp": _text(current.get("timestamp")),
            "reset_date": _text(current.get("reset_date")),
        },
        "reward_changes": reward_changes,
        "balance_changes": balance_changes,
        "daily_store_reset_changed": reset_changed,
        "accounts_compared": len(common),
        "note": (
            "Daily and standard Store reset rollover is reported through the current-run claim totals, not repeated as historical reward changes. "
            "Unavailable or unobserved balances are not treated as zero."
            if reset_changed else
            "Only comparable observed states and direct balance readings are shown. Full account-level history remains in the Copy Report."
        ),
    }


def render_report_activity_comparison(comparison: Any) -> str:
    """Render the concise change-only section for Email V2 and Copy Report."""
    comparison = _dict(comparison)
    status = _text(comparison.get("status"))
    if status == "baseline_pending":
        note = escape(_text(comparison.get("note")) or "A comparable reward-state baseline is not yet available.")
        return (
            "<section class='v2-section v2-activity-changes' style='border:1px solid #dbe4ef;border-radius:12px;padding:13px;margin:12px 0;background:#fff'>"
            "<h2 style='margin:0 0 7px;font-size:14px'>Reward and balance changes</h2>"
            f"<p style='margin:0;color:#64748b;font-size:12px;line-height:1.5'>{note}</p>"
            "</section>"
        )
    if status != "available":
        return ""

    baseline = _dict(comparison.get("baseline"))
    label = escape(_text(baseline.get("run_label")) or "Previous full-roster run")
    timestamp = escape(_text(baseline.get("timestamp")) or "time unavailable")
    reward_changes = [item for item in _list(comparison.get("reward_changes")) if isinstance(item, dict)]
    balance_changes = [item for item in _list(comparison.get("balance_changes")) if isinstance(item, dict)]
    total = len(reward_changes) + len(balance_changes)

    # Group identical state transitions across accounts to keep the email compact
    # without dropping exception identities.
    groups: dict[tuple[str, str, str, str], list[str]] = {}
    for item in reward_changes:
        key = (
            _text(item.get("category")), _text(item.get("reward")),
            _text(item.get("previous")), _text(item.get("current")),
        )
        suffix = _text(item.get("suffix"))[-4:]
        account = _text(item.get("account")) or "IGN unavailable"
        groups.setdefault(key, []).append(account + (f" · …{suffix}" if suffix else ""))

    reward_html = []
    for (category, reward, old, new), accounts in sorted(groups.items()):
        names = ", ".join(escape(name) for name in sorted(accounts, key=str.casefold))
        reward_html.append(
            "<tr>"
            f"<td style='padding:7px 6px;border-top:1px solid #e8edf3'><strong>{escape(category)}</strong><br>{escape(reward)}</td>"
            f"<td style='padding:7px 6px;border-top:1px solid #e8edf3'>{escape(_display_state(old))} → {escape(_display_state(new))}</td>"
            f"<td style='padding:7px 6px;border-top:1px solid #e8edf3'>{names}</td>"
            "</tr>"
        )

    balance_html = []
    for item in sorted(balance_changes, key=lambda row: (str(row.get("label")), str(row.get("account")))):
        suffix = _text(item.get("suffix"))[-4:]
        account = _text(item.get("account")) or "IGN unavailable"
        delta = _signed_int(item.get("delta"))
        if delta is None:
            continue
        sign = "+" if delta > 0 else ""
        balance_html.append(
            "<tr>"
            f"<td style='padding:7px 6px;border-top:1px solid #e8edf3'><strong>{escape(_text(item.get('label')))}</strong></td>"
            f"<td style='padding:7px 6px;border-top:1px solid #e8edf3'>{_int(item.get('previous')):,} → {_int(item.get('current')):,} ({sign}{delta:,})</td>"
            f"<td style='padding:7px 6px;border-top:1px solid #e8edf3'>{escape(account)} · …{escape(suffix)}</td>"
            "</tr>"
        )

    if not total:
        body = (
            "<p style='margin:7px 0;color:#166534;font-size:12px;line-height:1.5'>"
            "No reward-state transitions or comparable balance changes were detected."
            "</p>"
        )
    else:
        body = (
            f"<p style='margin:7px 0;color:#475569;font-size:12px'>"
            f"{len(reward_changes)} reward-state change(s) · {len(balance_changes)} balance change(s)</p>"
        )
        if reward_html:
            body += (
                "<table role='presentation' style='width:100%;border-collapse:collapse;font-size:11px'>"
                "<thead><tr><th style='text-align:left;padding:6px'>Reward</th>"
                "<th style='text-align:left;padding:6px'>State change</th>"
                "<th style='text-align:left;padding:6px'>Account(s)</th></tr></thead><tbody>"
                + "".join(reward_html) + "</tbody></table>"
            )
        if balance_html:
            body += (
                "<table role='presentation' style='width:100%;border-collapse:collapse;font-size:11px;margin-top:8px'>"
                "<thead><tr><th style='text-align:left;padding:6px'>Balance</th>"
                "<th style='text-align:left;padding:6px'>Change</th>"
                "<th style='text-align:left;padding:6px'>Account</th></tr></thead><tbody>"
                + "".join(balance_html) + "</tbody></table>"
            )

    note = escape(_text(comparison.get("note")))
    return (
        "<section class='v2-section v2-activity-changes' style='border:1px solid #dbe4ef;border-radius:12px;padding:13px;margin:12px 0;background:#fff'>"
        "<h2 style='margin:0 0 5px;font-size:14px'>Reward and balance changes</h2>"
        f"<p style='margin:0;color:#64748b;font-size:11px;line-height:1.4'>Compared with {label} · {timestamp} · "
        f"{_int(comparison.get('accounts_compared')) or 0} accounts compared</p>"
        + body
        + (f"<p style='margin:8px 0 0;color:#64748b;font-size:10px;line-height:1.4'>{note}</p>" if note else "")
        + "<p style='margin:8px 0 0;color:#64748b;font-size:10px;line-height:1.4'>Unchanged historical reward details and full account mapping remain in the Copy Report artifact.</p>"
        "</section>"
    )
