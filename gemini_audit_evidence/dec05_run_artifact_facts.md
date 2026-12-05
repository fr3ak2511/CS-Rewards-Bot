# 05-Dec-2026 — facts from retained Production run artifacts

This note is a pointer/summary only. The full `run_summary.json`, `debug_email.html`, and `report.html` files are included unchanged in the attached audit evidence ZIP.

## Primary Run #3980
- Workflow run ID: `47451744246`; artifact ID: `15904378643`.
- Started 05-Dec-2026 05:35:39 IST; completed 06:12:16 IST.
- 37 configured / 37 processed; 208 claims; 0 actual failures; 0 partial results; 0 unconfirmed claims.
- Category totals: Daily 36; standard Store 107; Promotions 36; Progression 29; Loyalty 0; event rewards 0.
- Reconciliation: `matched`, scope `full_roster_primary`; no warnings.
- Cycle Health: Daily + Store 37 complete / 0 pending; 37 Grenade observations, all passed.
- Progression cycle health: 7 pending = 6 `blocked_by_overlay` + 1 `no_visible_claimable_card`.
- Progression diagnostic snapshot totals: 198 snapshots / 37 accounts; one account with a completed rail scan; aggregate cards Delivered 21, Claimable 0, Locked 25, Unknown 4; inventory completeness and delivery status not established.
- Email account-activity records contain 7 top-level attention accounts. Six are overlay-blocked Progression inspections. One is a different account whose Progression state is already confirmed/no longer pending; its next action is to preserve an unknown-provenance Daily reward as not attributed to the bot. Review why it contributes to the same Attention Required aggregate.
- The remaining empty-scan Progression item is below its next milestone and has 40 Grenades remaining; it is pending, but its Progression-level attention flag is false while the account record still carries it as pending.
- Promotions: Daily Snowflake observed/claimed on 36 accounts; First Purchaser Pack observed unavailable on 7 accounts.
- Temporary event context result: `invalid_event_context_result` on all 37 accounts.
- Snowflake Balance: all 37 account_activity records are `unavailable`; the reason is not retained in the account_activity representation. The raw player_results omit the `snowflake_balance` and `temporary_event_context` fields, so inspect the serialization/build path.

## Immediate Progression Recovery #3981
- Workflow run ID: `47456381456`; artifact ID: `15905410184`.
- Started 05-Dec-2026 06:13:24 IST; completed 06:15:16 IST.
- 7 accounts processed out of the configured 37; processing mode is Progression queue-only.
- 5 Progression claims; 4 partial results; 0 actual failures; 0 unconfirmed claims.
- Reconciliation: `matched`, scope `partial_or_mixed_run`.
- 4 account-level Attention Required / pending cases: three overlay-blocked inspections and one empty scan where 40 Grenades remain to the next milestone.
- This recovery-only run has no Daily/Store/Promotions/Loyalty/temp-event work; the related sections are Not checked by design.
- The raw artifacts should be the authority for exact per-account reasons; do not infer more from the screenshot than is present in those files.

## Live runtime-state snapshot (captured later on 05-Dec)
- Source: `runtime-state/bot_meta.json`, blob SHA `a3d4f44cb3ddff835cecc5fd7d3fd82bfe5fab04`.
- Last run metadata timestamp: 12:13:31 IST, `Promotional Check #1`.
- At that snapshot the active `progression_deferred_inspections` queue contains 3 entries (suffixes 62E4, 6061, B2D8). This is later than both screenshots and must not be treated as the exact queue state at 06:12/06:15.
- The same JSON includes `last_full_run`, `last_progression_recovery`, `full_claim_coverage`, and `progression_deferred_inspection_history`; inspect timestamps and source run labels before correlating.

## Provenance
- Both artifact archives were retrieved directly from GitHub Actions and their original archive SHA-256 values are in each run folder's `ARTIFACT_SOURCE.txt`.
