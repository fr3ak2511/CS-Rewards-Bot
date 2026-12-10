# Loyalty carousel DOM inspection — handover

**Date:** 10-Dec-2026 (IST)  
**Branch:** `feat/month-end-closeout-foundation-20261210`  
**Inspected commit:** `7fcb3325e0c8be5dc960f29bbcd39f55dff6a0a0`  
**Scope:** static source and test inspection only. No browser session, portal login, account, claim, or runtime state was touched.

## Executive finding

The current Loyalty Selenium collector is a **visible-card snapshot**, not a carousel inventory scanner. It cannot establish that all nine Loyalty tiers have been inspected.

### What the source proves

In `loyalty_rewards.py`:

- `_LOYALTY_SNAPSHOT_SCRIPT` selects visible cards with `[data-slider-item-id]`.
- It extracts each card's `data-slider-item-id`, heading, text, visible Claim/Free controls, disabled state, and whether a unique enabled control is topmost.
- `capture_loyalty_snapshot()` classifies only the cards returned by that DOM script and marks duplicate/missing keys non-unique.
- `claim_loyalty_rewards()` calls `scrollIntoView()` on a selected Claim/Free button before re-reading that same card. This is target positioning for a claim, **not** horizontal carousel traversal.
- The routine does not identify a carousel root, measure `scrollWidth/clientWidth/scrollLeft`, establish left/right boundaries, advance through horizontal positions, or collect a stable multi-position inventory.

### Test evidence

`tests/test_loyalty_rewards.py` includes a zero-purchase case whose four initial visible cards are Iron, Bronze, Silver, and Gold. The test comment explicitly says later horizontal positions are not exposed. The test validates those four cards only; it does not assert complete nine-tier coverage.

This is the concrete reason the monthly evaluator must continue to reject partial Loyalty inventories. A successful routine status of `checked` in the normal claim flow is not proof of nine-tier inventory completeness.

## What is not established

Static source does **not** reveal the live portal's actual Loyalty carousel container, its arrow/button selectors, whether it uses native horizontal overflow or a translated track, or whether off-screen cards are lazily mounted. The selector `[data-slider-item-id]` identifies card elements only; it does not identify their parent rail.

No live authenticated DOM snapshot was available during this inspection. Therefore, do not hardcode a guessed rail selector, arrow selector, class name, or number of scroll steps.

## Existing reusable pattern

The Progression diagnostic pipeline already records useful rail metadata in `progression_inspection_diagnostics.py`, including candidate container identity, overflow direction, scroll-snap metadata, dimensions, `client_width`, `scroll_width`, `scroll_left`, `max_scroll_left`, start/end flags, and captured card hints. Its evidence policy deliberately leaves completeness and delivery verdicts as `not_established` until stronger evidence is supplied.

That is a useful *diagnostic design pattern*, not evidence that the Loyalty page uses the same DOM structure or that Progression's selectors can be copied unchanged.

## Required next implementation increment

1. **Read-only live DOM reconnaissance:** on an authenticated Loyalty page, enumerate horizontal-scroll candidates and capture only sanitized metadata: tag, bounded class/test-id/ARIA attributes, rectangle, computed `overflow-x`, `scroll-snap-type`, `display`, `flex-direction`, `clientWidth`, `scrollWidth`, `scrollLeft`, and direct/visible child counts.
2. **Select one rail only:** require one unambiguous candidate whose geometry and horizontal overflow explain the visible tier-card positions. If zero or multiple candidates remain, stop and report ambiguity.
3. **Prove boundaries:** record the rail at its left edge, traverse it using observed geometry, and prove the terminal right edge from `scrollLeft` versus `scrollWidth - clientWidth` (with a small measured tolerance). If the page uses a translated track or arrow controls instead of native overflow, discover and verify that behavior from the live DOM before implementing it.
4. **Capture every position:** at each position, collect all currently mounted/visible `[data-slider-item-id]` cards and their tier identity, threshold, raw text, status evidence, CTA count and enabled state. Deduplicate only by stable card key; preserve conflicting duplicates as an error.
5. **Reconcile the inventory:** require the nine known identities — Iron, Bronze, Silver, Gold, Platinum, Diamond, Master, Challenger, Grand Master — each exactly once, with a valid threshold and unambiguous status. Do not infer a missing tier from LP balance, account eligibility, or the absence of a button.
6. **Repeat the scan:** return to the start and perform a second full pass. Require matching tier keys, names, thresholds, cycle identity, and status evidence; retain per-pass timestamps and start/end boundaries.
7. **Keep scanning read-only:** no Claim/Free clicks, no claim-history writes, no queue/runtime mutations. Unit tests must simulate multiple horizontal positions, lazy mounting, duplicate/missing cards, ambiguous rails, failed boundary proof, and inconsistent second passes.

Only after the live DOM reconnaissance identifies the actual Loyalty rail should the scanner implementation be written. Keep the monthly completeness evaluator fail-closed until the scanner's evidence contract is wired and tested.

## Current status / safety

- PR #153 remains DRAFT / OPEN / NOT MERGED.
- This inspection made no production change and dispatched no workflow.
- No Loyalty claims or browser actions were performed.
- The latest PR head's green CI validates the evaluator increment only; it does not validate carousel traversal.
- Next action: run a separate read-only DOM diagnostic against the authenticated portal, then implement the scanner against the observed DOM rather than guessed selectors.
