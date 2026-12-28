# Deferred Progression Inspection Queue

## Purpose

A Progression inspection can be deferred by the popup/overlay safety guard before any claim click is dispatched. That is not a failed claim and must not be written into `claim_history.json` as `unconfirmed`, or used to make `full_claim_coverage` pending.

This queue records the separate obligation to inspect Progression again. It does not itself authorise a click.

## Runtime state

The queue is stored inside `bot_meta.json` under `progression_deferred_inspections`, which is already persisted by the normal runtime-state branch workflow.

Each entry is keyed by exact Player ID and records:

- status: `deferred` or `claim_unconfirmed`;
- first and latest defer timestamps, source run label and run ID;
- a concise, popup-context-free reason;
- optional exact `target_card_signature` plus `requires_exact_target`;
- per-reset attempted run labels and a cumulative attempt count.

Resolved entries are moved to `progression_deferred_inspection_history`; the archive is capped at 50 entries. This is separate from claim history, full-claim coverage, retry candidates and failed-player IDs.

## Lifecycle

1. Every normal full-claim result is checked for `progression_deferred`. A deferred inspection is queued automatically, including its source run ID.
2. On a `Primary Run`, `Manual Run`, or a promotional backup slot, the claimer checks for a queue entry and reserves that run label once for the current reset. For a promotional backup, other covered accounts remain promotional-only; only queued accounts receive the scoped Progression inspection.
3. The queued Progression inspection is executed inside the account's existing authenticated browser session. Normal promotional discovery and event checks still run; no second browser login is added.
4. A pure deferred inspection with no earlier click target may use the existing card-bound Progression claim routine. A previously dispatched but unconfirmed click must carry its exact saved card signature. The routine will inspect only that exact target.
5. If the popup guard still blocks the inspection, the queue remains for a later eligible slot/reset. If the exact card is missing or ambiguous, the routine refuses to click another card. A confirmed same-card Delivered state resolves the target. A fully completed inspection with no claimable reward also resolves a pure deferred item.
6. Repeated recoverable inspection outcomes (empty scan, popup/overlay block, incomplete scan, login/processing failure, or ambiguous multi-card rail) do **not** create a permanent manual hold. The existing four-attempt-per-reset limit bounds retries; a new reset opens a fresh bounded retry window. The repeated outcome count remains reportable. Only a dispatched-but-unconfirmed claim (`claim_unconfirmed`) is hard-held for owner review, because an exact prior click may have succeeded.
6. A login or processing failure does not resolve the queue.

## Retry limits and isolation

- Each account can consume a given eligible run label once per reset date (`Primary Run`, `Manual Run`, `Afternoon Full Run #1`, `Evening Full Run #2`, `Immediate Progression Recovery`, or one of the four legacy `Promotional Check` slots). Afternoon and evening full-roster runs are eligible queue servicing slots; they reserve the actual run label so retries are not skipped by a label mismatch.
- The queue permits at most four distinct attempts per reset date across those run labels. The original run that first records the deferral also consumes its own eligible run-label slot; for example, a deferral first observed during `Primary Run` counts as attempt 1. This prevents a duplicate dispatch with the same run label from immediately spending another attempt.
- Each later slot is written to the run's local `bot_meta.json` snapshot before browser processing. The workflow's `always()` runtime-state save then commits that snapshot to `runtime-state`, guarded by the loaded branch SHA; the existing `rewards-claimer` concurrency group prevents overlapping claim sessions. A later run sees the committed slot marker and cannot repeat the same slot.
- If a previously dispatched claim is still unconfirmed, it remains an exact-target queue item and is held for owner review until reconciled. A queued Progression target is not immediately retried a second time in the same slot. Immediate recovery for unrelated Daily/Store/Event targets remains available.
- Legacy `manual_attention_required` flags attached to ordinary `deferred` entries do not suppress the next inspection. A fresh retry result clears that legacy flag. `claim_unconfirmed` entries remain blocked.
- The queue does not change `full_claim_coverage`, `claim_history`, daily streak, full-claim retry IDs, or the normal recovery observer.
- A dedicated Daily-only recovery remains strictly Daily-only and does not service the Progression queue. In a scheduled promotional backup carrying Daily-only mode, the exact pending Daily target is processed through the saved-target Daily path; all other accounts stay promotional-only, including accounts with incomplete full-claim coverage. Their Progression queue entries are preserved, not serviced. Manual Daily recovery is restricted to its one validated Player ID. The next eligible Primary/Manual/Promotional run can service the queue.
- The general post-run failed-ID observer does not replay a queue-owned Progression target. It may still recover unrelated saved Daily/Store/Event targets.
- The existing popup/overlay guard and same-card Delivered confirmation remain mandatory. There is no JavaScript click fallback or broad click when target identity is uncertain.

## Reporting

When an inspection remains deferred, the result carries `progression_deferred` and the existing email/Copy Report warning added in PR #51 surfaces it as review work. If a click was dispatched but not confirmed, the normal unconfirmed-claim signal remains visible while the separate queue retains its exact target.

## Regression coverage

`tests/test_progression_inspection_queue.py` covers state separation, sanitised reasons, slot deduplication, per-reset caps, exact-target retention, resolution/archive behaviour and non-resolution after login failure.

`tests/test_workflow_branch_safety.py` asserts that the queue is integrated into backup processing without adding it to the broad full-claim recovery predicate.
