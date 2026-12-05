# Issue #27 — concise decision brief for independent audit

Source: https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27  
Captured: 05-Dec-2026  
Issue body last updated: 04-Dec-2026 16:47 UTC  
The issue has 115 comments. Its older checkpoint blocks include stale branch SHAs, roster sizes and queue counts. Use the live source refs and 05-Dec evidence files for current state.

## Durable operating constraints

1. **Production source and mutable runtime state are separate.** `prod` is reviewed code. `runtime-state` holds the durable operational JSON. Do not treat a stale `prod/bot_meta.json` as the live state or write runtime data to `prod`.
2. The runtime-state authority includes `claim_history.json`, `bot_meta.json`, `grenade_balance_baselines.json`, and `portal_claim_audit.json`. Preserve the runtime-state helper, expected-base-SHA/fast-forward protections, and allowlisted file protocol.
3. Production changes go through reviewed PRs into protected `prod`. Do not bulk-merge diverged `dev` or `test`.
4. Keep reward systems distinct: Daily login reward, the three standard Store Daily Rewards-2 cards, free Store Promotions, Progression, Loyalty, and temporary/event rewards.
5. A click is not a claim. Require portal confirmation. Unknown layouts, ambiguous reward identities and unsafe popup/overlay conditions must fail closed.
6. Never bypass popup guards or use generic/ambiguous claim clicks. If an earlier claim may have been dispatched but is unconfirmed, preserve exact-target identity; do not fall back to a generic scan.
7. Progression deferred inspections are durable queue obligations in `bot_meta.json`, distinct from full-cycle coverage and claim history. Remove/resolve queue entries only on the evidence gate; an incomplete or momentarily empty snapshot alone is not proof that no Claimable reward exists.
8. Recovery is bounded, mode-aware and source-run-bound. Promotional-only runs do not substitute for a normal Primary Run for the full-claim recovery lane. Preserve shared concurrency and freshness gates.
9. Successful workflow completion, complete Daily + Store coverage, no hard failures, and full Progression inspection resolution are different metrics. Reporting must distinguish them.
10. For Progression closeout, the target is exhausting rewards currently marked Claimable, not attempting Locked/future milestones. Verify the same reward card becomes Delivered. Locked/unreached milestones are not failures.
11. Email and Copy Report should retain account traceability but distinguish confirmed, already claimed, pending/deferred, blocked, unavailable and not checked states. Do not conflate an informational or deferred state with a confirmed claim failure.
12. Owner instruction for this Gemini review: perform a read-only audit first. Do not edit files, create commits, open PRs, dispatch workflows or change settings until findings and the proposed plan are reviewed and approved.

## Current project context relevant to this audit

- PR #107 is already merged to `prod` at `e050ea412412a4c338df2ef4a730305e852452fe`.
- PR #107 is reporting-only: it reuses existing free Promotions observations for Temporary Rewards, adds read-only event-page context and Snowflake wallet reporting, and corrects Promotions accounting. It does not add or change reward-claim execution.
- Snowflake balance must be read from each account's live portal header; do not derive it from claim counts or assume a uniform award quantity.
- Purchase-linked Snowflake/RP/LP bonuses are not free Temporary Rewards. Their effect is reflected only in the actual current wallet balance.
- New Year Market redemption choices remain manual for individual clan members.
- If event context is not uniquely observed, report unavailable rather than inventing a reward-event association or expiry.
- Current production and runtime-state SHAs are recorded in the evidence README and JSON snapshot.

## Selected historical/source checkpoints to review

- The Issue #27 current body describes month-end closeout as exhausting currently Claimable PP and Loyalty rewards, with same-card Delivered confirmation and fresh final-day observations; Locked/unreached rewards are not failures.
- The November popup/overlay diagnostic and queue decisions deliberately kept unknown overlays fail-closed and retained deferred Progression inspections until adequate evidence was available.
- PR #87/#88 historical checkpoints describe the rule that a queued empty scan must not resolve without a complete stable captured-rail evidence gate; resolved history records must retain Player ID audit fields.
- PR #89 historical checkpoint adds a diagnostic start-at-left-edge adjustment but does not certify complete portal-wide inventory.
- Runtime-state separation and the shared rewards-claimer concurrency owner are enduring constraints.

## Important distinction for the current screenshots

The 05-Dec Primary email is a full-roster run. The Immediate PP Recovery email is a 7-account `progression_queue_only` run. Daily, Store, Promotions, Loyalty and temporary-event fields being Not checked for recovery accounts is expected for that processing mode, not evidence that those categories failed in that run.

This brief is a navigation aid, not a replacement for the full Issue #27 ledger or the current runtime-state JSON.
