"""Shared, read-only horizontal carousel observation primitives.

These helpers select an observed card-bearing rail only. They never scroll,
click, infer reward eligibility, classify claims, or mutate portal state.
"""
from __future__ import annotations

from typing import Any


def select_authoritative_horizontal_rail(
    containers: Any,
    *,
    cards_key: str = "captured_cards",
) -> tuple[dict[str, Any] | None, str]:
    """Select one uniquely highest-ranked card-bearing horizontal rail.

    Ranking deliberately mirrors the existing Progression diagnostic:
    max horizontal travel, semantic carousel-root signal, scrollable overflow,
    scroll-snap signal, scroll width, then observed card count. Equal best
    candidates are rejected rather than guessed.
    """
    if not isinstance(containers, list):
        return None, "no_container_candidates"

    candidates: list[tuple[tuple[int, ...], dict[str, Any]]] = []
    for container in containers:
        if not isinstance(container, dict):
            continue
        cards = container.get(cards_key)
        if not isinstance(cards, list) or not cards:
            continue
        try:
            max_scroll = int(container.get("max_scroll_left") or 0)
        except (TypeError, ValueError, OverflowError):
            max_scroll = 0
        try:
            scroll_width = int(container.get("scroll_width") or 0)
        except (TypeError, ValueError, OverflowError):
            scroll_width = 0
        max_scroll = max(0, min(max_scroll, 1_000_000))
        scroll_width = max(0, min(scroll_width, 1_000_000))
        semantic = bool(container.get("is_semantic_carousel_root"))
        overflow = str(container.get("overflow_x") or "").strip().casefold()
        snap = str(container.get("scroll_snap_type") or "").strip().casefold()
        rank = (
            max_scroll,
            int(semantic),
            int(overflow in {"auto", "scroll"}),
            int(bool(snap and snap != "none")),
            scroll_width,
            len(cards),
        )
        candidates.append((rank, container))

    if not candidates:
        return None, "no_card_bearing_container"
    best_rank = max(rank for rank, _ in candidates)
    best = [container for rank, container in candidates if rank == best_rank]
    if len(best) != 1:
        return None, "ambiguous_authoritative_rail"
    return best[0], "largest_observed_horizontal_rail"
