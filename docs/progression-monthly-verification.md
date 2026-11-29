# Progression monthly verification

## Purpose

Produce a read-only, full-roster Progression evidence report for the final calendar day of a month. The report is an inventory/reconciliation aid; it is not a claim workflow and does not mutate operational state.

## Manual execution

1. Open **Actions** in the repository.
2. Select **One-time Progression Diagnostic**.
3. Run it on the protected `prod` branch.
4. Set `confirm_read_only=true`.
5. Wait for the workflow to finish, then download the `cs-hub-progression-diagnostic-<run-id>` artifact.
6. Inspect both:
   - `progression_diagnostic_summary.json`
   - `progression_monthly_verification_report.json`

The workflow is manually dispatched only. It uses the shared `rewards-claimer` concurrency group with queued execution so it cannot overlap another claim owner.

## Evidence captured

For each configured Player ID, the diagnostic captures:
- authenticated Progression page status;
- the display name and masked Player ID suffix;
- bounded snapshots of the selected horizontal reward rail;
- per-card milestone identity, signature, status classification and evidence sources;
- the observed Reward Chain balance, cycle ID and timestamp.

The rail scan starts from the identified rail's left edge, advances horizontally until no further movement is observed, and has a hard cap of 24 snapshots. Reaching the cap is not a completed scan; the report records attention rather than assuming the rail was exhausted.

## Status semantics

| Card status | Meaning | Monthly treatment |
|---|---|---|
| Delivered | Explicit card-bound Delivered evidence | Count as observed Delivered |
| Claimable | Explicit enabled Claim/Claim All control bound to the card | Actionable; report only |
| Locked | Explicit lock semantics on the card | Non-actionable; does not independently require attention |
| Unknown | Missing, conflicting or ambiguous card evidence | Attention required |

The report also requires a valid Reward Chain page and a balance observation from the closeout date and expected month cycle. Missing display name, stale/mismatched balance, login failure, incomplete scroll, unstable card identity, or incomplete roster coverage produces account-level attention.

## Completion limitation — do not remove

The existing v5 diagnostic explicitly sets both `completeness_established=false` and `delivery_status_established=false`. A completed scan proves only that the selected rendered horizontal rail was traversed and its captured card identities/statuses were stable. It does **not** prove that the portal has no additional unrendered milestones or that the complete portal inventory is exhausted.

Accordingly, this report must remain `ATTENTION_REQUIRED` until a separately validated source can establish portal inventory and delivery-status completeness. Do not change those source flags or weaken this gate merely to obtain a green COMPLETE result.

## Safety boundary

This workflow:
- does not click Claim, Free, or any reward control;
- does not invoke the claim process;
- does not update claim history or the Progression inspection queue;
- does not load or persist runtime-state;
- does not change retry, recovery, scheduling, or popup policy.

If Claimable cards are found, preserve the exact card/account evidence and handle any later claim decision separately under explicit authorization.
