"""Read-only parser for the Progression Program API evidence.

This module is intentionally standalone. It does not import or call the claim
engine, browser driver, inspection queue, recovery dispatcher, or runtime-state.
It never interprets an unclaimed tier as claimable or locked.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

_MAX_TIERS = 100
_MAX_ITEMS_PER_TIER = 20


def _positive_integer(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _non_negative_integer_or_none(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _safe_label(value: Any, *, limit: int = 120) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split()).strip()
    return text[:limit] if text else None


def _opaque_identifier(value: Any) -> str | None:
    """Validate an opaque identifier without changing its identity."""
    if not isinstance(value, str) or not value.strip():
        return None
    return value


def _normalize_expected_thresholds(values: Any) -> tuple[list[int], list[str]]:
    errors: list[str] = []
    if not isinstance(values, (list, tuple)) or not values:
        return [], ["expected_ui_thresholds_missing_or_invalid"]

    normalized: list[int] = []
    for value in values:
        threshold = _positive_integer(value)
        if threshold is None:
            errors.append("expected_ui_threshold_invalid")
        else:
            normalized.append(threshold)

    if len(normalized) != len(set(normalized)):
        errors.append("expected_ui_thresholds_contain_duplicates")
    if normalized != sorted(normalized):
        errors.append("expected_ui_thresholds_not_sorted")
    return normalized, errors


def _normalize_rewards(
    tier: Mapping[str, Any], threshold: int, errors: list[str]
) -> list[dict[str, Any]]:
    raw_items = tier.get("items")
    raw_items_read = tier.get("items_read")
    if not isinstance(raw_items, list) or not isinstance(raw_items_read, list):
        errors.append(f"reward_item_arrays_invalid:{threshold}")
        return []
    if len(raw_items) > _MAX_ITEMS_PER_TIER or len(raw_items_read) > _MAX_ITEMS_PER_TIER:
        errors.append(f"reward_item_count_exceeds_limit:{threshold}")
        return []
    if len(raw_items) != len(raw_items_read):
        errors.append(f"reward_item_array_length_mismatch:{threshold}")

    # Resolve reward details by the exact portal item ID, never by array position.
    # A missing or duplicate ID is ambiguous and must not be paired by fallback.
    resolved_by_id: dict[str, Mapping[str, Any]] = {}
    ambiguous_ids: set[str] = set()
    for index, raw_resolved in enumerate(raw_items_read):
        if not isinstance(raw_resolved, Mapping):
            errors.append(f"reward_item_detail_invalid:{threshold}:{index}")
            continue
        resolved_id = _opaque_identifier(raw_resolved.get("id"))
        if resolved_id is None:
            errors.append(f"reward_item_resolved_id_missing:{threshold}:{index}")
            continue
        if resolved_id in resolved_by_id:
            errors.append(f"reward_item_resolved_id_duplicate:{threshold}:{resolved_id}")
            ambiguous_ids.add(resolved_id)
            resolved_by_id.pop(resolved_id, None)
        elif resolved_id not in ambiguous_ids:
            resolved_by_id[resolved_id] = raw_resolved

    configured_ids: set[str] = set()
    ambiguous_configured_ids: set[str] = set()
    configured_records: list[tuple[int, Mapping[str, Any], str | None]] = []
    for index, raw_item in enumerate(raw_items):
        if not isinstance(raw_item, Mapping):
            errors.append(f"reward_item_record_invalid:{threshold}:{index}")
            continue
        item_id = _opaque_identifier(raw_item.get("item_id"))
        if item_id is None:
            errors.append(f"reward_item_id_missing:{threshold}:{index}")
        elif item_id in configured_ids:
            errors.append(f"reward_item_configured_id_duplicate:{threshold}:{item_id}")
            ambiguous_configured_ids.add(item_id)
        else:
            configured_ids.add(item_id)
        configured_records.append((index, raw_item, item_id))

    for resolved_id in sorted(set(resolved_by_id) - configured_ids):
        errors.append(f"reward_item_resolved_id_unmatched:{threshold}:{resolved_id}")

    rewards: list[dict[str, Any]] = []
    for index, raw_item, item_id in configured_records:
        if item_id is None:
            continue
        if item_id in ambiguous_configured_ids:
            errors.append(f"reward_item_configured_id_ambiguous:{threshold}:{item_id}")
            resolved: Mapping[str, Any] = {}
        elif item_id in ambiguous_ids:
            errors.append(f"reward_item_detail_ambiguous:{threshold}:{item_id}")
            resolved = {}
        else:
            resolved = resolved_by_id.get(item_id, {})
            if not resolved:
                errors.append(f"reward_item_detail_missing:{threshold}:{item_id}")

        configured_quantity = _non_negative_integer_or_none(raw_item.get("quantity"))
        if raw_item.get("quantity") is not None and configured_quantity is None:
            errors.append(f"reward_item_quantity_invalid:{threshold}:{index}")

        resolved_quantity = _non_negative_integer_or_none(resolved.get("quantity"))
        if resolved.get("quantity") is not None and resolved_quantity is None:
            errors.append(f"reward_item_resolved_quantity_invalid:{threshold}:{index}")

        rewards.append({
            "item_id": item_id,
            "configured_quantity": configured_quantity,
            "resolved_name": _safe_label(resolved.get("name")),
            "resolved_sku": _safe_label(resolved.get("sku"), limit=80),
            "resolved_type": _safe_label(resolved.get("type"), limit=40),
            "resolved_quantity": resolved_quantity,
        })
    return rewards


def build_progression_api_evidence_summary(
    payload: Any, *, expected_ui_thresholds: Sequence[int] | None = None
) -> dict[str, Any]:
    """Normalize a Progression API response without granting claim authority.

    Inventory completeness is established only when the API tier thresholds
    exactly match a separately supplied, independently observed UI threshold
    list. A tier with is_claimed=false is reported as not_claimed; it is not
    classified as Claimable, Locked, pending, or unresolved. claim_enabled is
    retained as a separate boolean signal and is never used to infer is_claimed.
    """
    inventory_errors: list[str] = []
    metadata_errors: list[str] = []

    if not isinstance(payload, Mapping):
        return {
            "schema_valid": False,
            "inventory_completeness_established": False,
            "portal_claim_status_complete": False,
            "inventory_errors": ["payload_not_an_object"],
            "metadata_errors": [],
            "tiers": [],
            "read_only": True,
            "claim_actions_permitted": False,
        }

    raw_tiers = payload.get("tiers_read")
    if not isinstance(raw_tiers, list):
        raw_tiers = []
        inventory_errors.append("tiers_read_missing_or_not_a_list")
    elif not raw_tiers:
        inventory_errors.append("tiers_read_empty")
    elif len(raw_tiers) > _MAX_TIERS:
        inventory_errors.append("tiers_read_exceeds_safety_limit")

    tiers: list[dict[str, Any]] = []
    seen_thresholds: set[int] = set()
    portal_status_complete = bool(raw_tiers) and len(raw_tiers) <= _MAX_TIERS

    for index, raw_tier in enumerate(raw_tiers[:_MAX_TIERS]):
        if not isinstance(raw_tier, Mapping):
            inventory_errors.append(f"tier_record_not_an_object:{index}")
            portal_status_complete = False
            continue

        threshold = _positive_integer(raw_tier.get("value"))
        if threshold is None:
            inventory_errors.append(f"tier_threshold_invalid:{index}")
            portal_status_complete = False
            continue
        if threshold in seen_thresholds:
            inventory_errors.append(f"duplicate_tier_threshold:{threshold}")
        seen_thresholds.add(threshold)

        is_claimed = raw_tier.get("is_claimed")
        claim_enabled = raw_tier.get("claim_enabled")
        if not isinstance(is_claimed, bool):
            inventory_errors.append(f"tier_is_claimed_not_boolean:{threshold}")
            portal_status_complete = False
            claim_state = "unknown"
        else:
            claim_state = "claimed" if is_claimed else "not_claimed"

        if not isinstance(claim_enabled, bool):
            inventory_errors.append(f"tier_claim_enabled_not_boolean:{threshold}")
            claim_enabled_signal = None
        else:
            claim_enabled_signal = claim_enabled

        rewards = _normalize_rewards(raw_tier, threshold, metadata_errors)
        tiers.append({
            "threshold": threshold,
            "is_claimed": is_claimed if isinstance(is_claimed, bool) else None,
            "portal_claim_state": claim_state,
            "claim_enabled": claim_enabled_signal,
            "rewards": rewards,
        })

    thresholds = [tier["threshold"] for tier in tiers]
    if thresholds != sorted(thresholds):
        inventory_errors.append("tier_thresholds_not_sorted")
    if len(thresholds) != len(set(thresholds)):
        # The per-record duplicate error above is more useful; retain a stable
        # collection-level marker as well.
        inventory_errors.append("tier_threshold_collection_not_unique")

    expected, expected_errors = _normalize_expected_thresholds(expected_ui_thresholds)
    inventory_errors.extend(expected_errors)
    inventory_matches_ui = (
        bool(expected)
        and not expected_errors
        and thresholds == expected
        and not any(
            error.startswith((
                "tiers_read_", "tier_record_", "tier_threshold_", "duplicate_tier_"
            ))
            for error in inventory_errors
        )
    )

    return {
        "schema_valid": not inventory_errors and not metadata_errors,
        "program": {
            "id": _safe_label(payload.get("id"), limit=100),
            "name": _safe_label(payload.get("name"), limit=120),
        },
        "tier_count": len(tiers),
        "thresholds": thresholds,
        "inventory_matches_independently_observed_ui": inventory_matches_ui,
        "inventory_completeness_established": inventory_matches_ui,
        "portal_claim_status_complete": portal_status_complete,
        "claimed_tier_count": sum(tier["is_claimed"] is True for tier in tiers),
        "not_claimed_tier_count": sum(tier["is_claimed"] is False for tier in tiers),
        "unknown_claim_status_tier_count": sum(tier["is_claimed"] is None for tier in tiers),
        "inventory_errors": sorted(set(inventory_errors)),
        "metadata_errors": sorted(set(metadata_errors)),
        "tiers": tiers,
        "read_only": True,
        "claim_actions_permitted": False,
        "claim_clicks_dispatched": 0,
        "claim_history_modified": False,
        "progression_queue_modified": False,
        "runtime_state_loaded": False,
        "runtime_state_persisted": False,
        "note": (
            "is_claimed is the portal-native claim-state signal. claim_enabled is "
            "reported independently and is not used to infer claim state or claim "
            "eligibility. not_claimed does not mean Claimable, Locked, pending, or "
            "unresolved. This parser does not authorize claims or queue resolution."
        ),
    }


__all__ = ["build_progression_api_evidence_summary"]
