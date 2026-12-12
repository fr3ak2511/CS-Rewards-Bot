# Loyalty carousel visual reference — 2026-12-10

## Source and scope

Reference source: nine sequential mobile screenshots supplied by the project owner in the CS Rewards Bot conversation on 2026-12-10. They show the Loyalty Program carousel from Iron through Challenger.

This document records only what is visible in those screenshots. It is a visual reference, not authenticated DOM evidence and not proof of current status for other player accounts.

## Complete visible tier inventory

| Order | Tier | Required LP | Visible state in supplied screenshots |
|---:|---|---:|---|
| 1 | Iron | 10 | Delivered; green check is visible on the reward card |
| 2 | Bronze | 40 | Locked; lock icon visible |
| 3 | Silver | 70 | Locked; lock icon visible |
| 4 | Gold | 110 | Locked; lock icon visible |
| 5 | Platinum | 180 | Locked; lock icon visible |
| 6 | Diamond | 340 | Locked; lock icon visible |
| 7 | Master | 540 | Locked; lock icon visible |
| 8 | Grand Master | 820 | Locked; lock icon visible |
| 9 | Challenger | 1,220 | Locked; lock icon visible |

The screenshots also show an account balance of 24 LP and the current tier indicator as Iron. This is specific to the pictured account and must not be generalized to the 37-account roster.

## Visible reward contents

The screenshots show the following reward quantities. Names below describe the visible artwork; where the exact in-game item name is not legible, the item is identified visually rather than guessed.

| Tier | Visible rewards |
|---|---|
| Iron | Cash x50,000; currency/token x100; compass-like item x5; crate x1 |
| Bronze | Cash x80,000; currency/token x200; compass-like item x250; orange crate x5 |
| Silver | Cash x120K; currency/token x250; compass-like item x300; red crate x3 |
| Gold | Cash x200K; coins x400; compass-like item x400; pale crate x1 |
| Platinum | Cash x300K; coins x500; purple circular item x25; purple container x25; red crate x4 |
| Diamond | Cash x500K; coins x1,500; compass-like item x500; coin/token x100; red crate x5 |
| Master | Cash x800K; coins x2,000; compass-like item x2,000; parcel-like item x50; whistle-like item x50; pale crate x1 |
| Grand Master | Cash x2M; bag/container of currency x4,000; compass-like item x4,000; red crate x5 |
| Challenger | Cash x4M; bag/container of currency x5,000; compass-like item x5,000; coin/token x100; red crate x5 |

Reward artwork labels are descriptive only; do not use them as machine identifiers or as a substitute for portal/API tier keys.

## What this proves

- All nine expected Loyalty tier cards are visually represented in the supplied sequence.
- The visual order and LP thresholds match the nine-tier reference used in the month-end closeout work.
- The pictured account has an Iron card marked Delivered and the other eight cards marked Locked.

## What this does not prove

- It does not prove that all nine cards are present in one DOM snapshot.
- It does not identify the carousel root, scroll mechanism, arrow controls, or off-screen mounting behavior.
- It does not prove status for any other player ID, nor the status on a later date.
- It does not prove a complete or stable automated scan, exact card keys, claim action uniqueness, or portal-confirmed claim evidence.

## Implementation consequence

Keep the Loyalty monthly evaluator fail-closed. The production scanner must discover the live carousel structure rather than assume selectors or traversal mechanics. It must traverse and reconcile all nine tier identities, prove both boundaries, and repeat a stable second pass. The screenshots are the visual acceptance reference for tier identity, order, thresholds, and card presentation; they are not a replacement for live DOM evidence.
