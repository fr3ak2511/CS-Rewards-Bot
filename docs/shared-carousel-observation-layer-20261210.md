# Shared carousel observation layer — 10-Dec-2026

## Scope

This increment extracts one read-only primitive from the existing Progression diagnostic: selecting a unique authoritative horizontal rail from already-observed card-bearing container metadata.

It does not add browser automation, scrolling, clicking, claim selection, reward eligibility, claim confirmation, or runtime mutation.

## What was reused

`progression_inspection_diagnostics._select_authoritative_rail` previously ranked observed candidates by:

1. maximum horizontal travel (`max_scroll_left`);
2. semantic carousel-root signal;
3. scrollable `overflow-x`;
4. non-none scroll-snap signal;
5. `scroll_width`; and
6. number of captured cards.

The ranking now lives in `carousel_observation.select_authoritative_horizontal_rail`. Progression delegates to this shared helper using its existing `captured_cards` schema. Equal best candidates remain ambiguous and are rejected.

The helper accepts a configurable card-list key so a Loyalty adapter can pass its tier observations without pretending Loyalty and Progression have identical card identity or status schemas.

## Deliberate non-changes

- `loyalty_rewards.py` was not modified.
- `master_claimer.py` was not modified.
- Progression claim execution and confirmation were not modified.
- Loyalty claim execution and confirmation were not modified.
- No eligibility logic, click logic, retries, scheduling, or reporting behavior was changed.

The existing Progression diagnostic JavaScript and traversal behavior remain unchanged. This is a narrow extraction of rail candidate selection, not a claim that the two live carousels have identical DOM structure or traversal behavior.

## Tests

`tests/test_carousel_observation.py` covers unique selection, tie rejection, empty/non-card-bearing candidates, and alternate card-list keys. The existing Progression diagnostic suite remains the regression guard for its caller.

## Next safe increment

Before adding Loyalty traversal, verify the live Loyalty page's candidate metadata against the shared selector. If its DOM does not expose the same semantics, build a Loyalty-specific metadata adapter. Keep the Loyalty tier parser, LP criteria, claim action, and same-tier Delivered confirmation independent.