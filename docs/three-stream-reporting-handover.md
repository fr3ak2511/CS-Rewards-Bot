# Three-stream reporting handover

**Checkpoint:** 09-Dec-2026, 20:47 IST (15:17 UTC)
**Purpose:** Durable handover for PR #142. This document supersedes earlier reporting-status summaries but does not replace the full historical issue ledger.

## Current decision and release state

- User approved implementation of the reporting redesign only. Approval did **not** authorize merge, production deployment, or a claim-capable production test.
- Work is on draft PR [#142 — lossless three-stream email reporting](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/142), branch `feat/lossless-three-stream-reporting`, targeting `prod`.
- The branch may advance with documentation-only checkpoint commits; the executable code tested by CI is identified explicitly below.
- PR is open and draft. Keep it draft. Do not merge, retarget, dispatch, or deploy without the separate approval required for that action.
- Production branch HEAD remains `649e1be02ce7367274b18ef90abe7576aec2232c`.
- Runtime-state branch HEAD remains `db2892b336da740e42214dd04441417c6233b189`. No runtime-state writes were made during this implementation pass.

## Safety snapshots — 09-Dec-2026, 20:47 IST

Created two repository-side backup refs before continuing the reporting review. Both refs were re-read from GitHub's Git References API and verified to point to the exact current live commit SHAs:

- Production code snapshot: [`backup/prod-2026-12-09-2047-ist`](https://github.com/fr3ak2511/CS-Rewards-Bot/tree/backup/prod-2026-12-09-2047-ist) → `649e1be02ce7367274b18ef90abe7576aec2232c`.
- Runtime-state snapshot: [`backup/runtime-state-2026-12-09-2047-ist`](https://github.com/fr3ak2511/CS-Rewards-Bot/tree/backup/runtime-state-2026-12-09-2047-ist) → `db2892b336da740e42214dd04441417c6233b189`.

These are immutable-in-intent branch pointers to the existing commits; no files or commits were written to `prod` or `runtime-state`. They preserve the Git snapshots and history but are **not independent offline backups**. Repository visibility was verified as **public**, so both refs inherit public visibility. For disaster recovery against repository/account loss, retain a separate offline archive in a controlled location; keep runtime-state data protected from unnecessary redistribution.

**Public-data exposure note:** A targeted inspection of the current runtime-state snapshot found raw player-ID fields in `bot_meta.json` and `portal_claim_audit.json`. No email addresses or obvious credential-like field names/values were detected in the three inspected JSON files (`bot_meta.json`, `portal_claim_audit.json`, `claim_history.json`); this was not a full repository secret audit. The runtime-state content was already present on the public `runtime-state` branch before these backup refs were created. Treat it as publicly readable and plan a separate privacy review/storage boundary; do not distribute the runtime-state ZIP casually.
- The runtime `bot_meta.json` currently has no `reporting_state` object; the new schema-v2 state is not live. Existing PR #140 `report_activity_baseline` remains present and was not overwritten.

## Exact-head validation

- Latest code validation: [CI #1600](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48328934738), success on exact code HEAD `6652e197ae18370363de76a34b0067b6d3df4138`: **793 Python tests passed** and **39 Node scheduler/recovery tests passed**.
- Documentation-only handover commits followed the tested code commit; no executable code changed after #1600.
- Immediately preceding code-validation run: [#1599](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48323718449), success on `c06279d3c6eee0b883ae590bf09f9a80af2c62eb`: 792 Python tests and 39 Node tests.
- Earlier failed runs #1595–#1598 were used to identify and fix implementation/test defects; do not treat those as the current result.

## Implemented on the feature branch

### Email 1 — Command Centre
- Full configured roster is shown on explicitly allowed full-roster runs; subset recoveries update only observed fields and carry forward the remaining accounts/categories with their original freshness.
- Full-roster eligibility now requires exact one-to-one Player ID set coverage, not merely matching result counts.
- Daily/Store reset-cycle status is distinct from Progression and Loyalty observations.
- Grenade balance freshness is independent of Progression inspection freshness; a fresh inspection does not refresh an old/unavailable balance.
- Includes pending bot retry targets separately from pending Progression inspections.
- Pre-existing claims are separated into direct evidence, player-attributed inference, and actor-unknown evidence.
- Snowflake, Store-promotion scan and configured-event scan freshness are rendered separately.
- Player IDs are hashed for report-state keys; report state/email views retain masked last-four only. Display names are sanitized if they contain the full Player ID.
- Each actual run retains its own Copy Report artifact/link. The tall mobile image attachment remains limited to the morning Primary email.

### Email 2 — Progression + Loyalty
- Adjacent Progression and Loyalty columns, rather than separate long tables.
- Changed-only comparisons use an independent cursor for Email 2.
- Grenade balance, Progression inspection, Loyalty LP/tier delivery and their observation timestamps remain distinct.
- Cursor advances only after that stream's SMTP send reports success.

### Email 3 — Temporary Rewards and Events
- Separate campaign/event identity and per-account/per-reward change tracking, with independent cursor per campaign.
- Store promotions enter the snapshot only via the existing Email V2-approved `promotion_summary_observations` projection. The latest change removes fallback to raw `promotions_observed`, which could contain paid/discounted or otherwise non-reportable cards.
- Configured event tiers carry explicit portal source and observation timestamp; event expiry is reflected in both programme and reward-tier rows.
- Event page/sidebar context remains explicitly **unlinked** and is never treated as a reward inventory or a claim.
- The configured event adapter currently contains the Lost Soul Rewards / Halloween 2026 programme only. New Year 2027 page context is not proof of reward identity; do not infer or attach a Store promotion to that event without explicit portal event ID/name plus reward ID/name and portal source/timestamp.

### Delivery and state
- Command Centre, Progression+Loyalty, and campaign streams have separate delivery checkpoints.
- Stable report event/message identities and same-Actions-run duplicate Command Centre suppression are implemented.
- Existing PR #140 reward-level comparison baseline is preserved as a distinct baseline and advances only after Command Centre delivery.
- Reporting failures remain reporting failures; they do not alter reward claim/retry eligibility or Progression queue state.
- Email routing is fail-closed for unknown/diagnostic/claim-test/manual runs without a full-roster opt-in. Full-roster manual opt-in requires exact roster coverage.
- Reporting state is schema v2 and is written into bot metadata only by the eventual deployed code path. It is not present in the live runtime-state branch at this checkpoint.

## Production operational checkpoint — 09-Dec-2026

Live runtime-state records show:
- Configured roster: 37 accounts.
- Morning Primary: 37 Daily, 108 standard Store, 35 free-promotion, and 2 Progression claims.
- Immediate Progression recovery: 1 additional Progression claim.
- Later promotional backups: 2 additional promotion claims.
- Cumulative recorded claims for the 9-Dec cycle: **185**.
- Latest run, Evening Full Run #2: 37/37 processed; 0 claims; 0 actual failures; 0 partial results; 0 unconfirmed claims; 185 standard rewards on cooldown and 7 promotional-unavailable observations. Email was recorded sent.
- Latest run finished at 18:20 IST. Recovery dispatcher #357 completed successfully after it; the dispatcher result is a no-op, not another claim run.
- The reporting feature branch did not participate in those production runs.

Relevant live runtime refs/blobs at this check:
- `bot_meta.json`: `4a109bb079e6941e9d94bdc05dc173a90fc6fe2a`
- `portal_claim_audit.json`: `60d74bf9a5cc6c7c002bdf7384980a3c85db8420`
- `claim_history.json`: `b357f44dc1d1d783d134122ab87ed39a0cf54372`
- Existing portal-claim audit contains 51 observations with distinct scopes/cycles (daily/store, Progression, Loyalty). Do not collapse those to the daily reset date.

## Remaining gates before a review-ready PR

1. CI #1600 completed successfully on exact code HEAD `6652e197...` (793 Python + 39 Node tests). Preserve that exact-head evidence when reviewing any later executable-code change; rerun CI whenever code changes.
2. Re-review promotion handling, event/reward identity, cycle-keyed attribution, and the report-state migration/privacy surface on the exact passing head.
3. Verify per-stream SMTP failure/retry behavior and persistence ordering. SMTP delivery occurs before bot metadata persistence; a process crash between those operations can cause a duplicate on a later run. Stable Message-ID is not a substitute for a durable transactional outbox. Decide whether that at-least-once limitation is acceptable or requires a separate outbox/delivery-ledger design before release.
4. Review whether a completed Store promotion scan that no longer contains a previously observed card should explicitly mark it absent/unavailable, or keep the last observation with its original timestamp. Do not silently turn absence into a claim or expiry.
5. Confirm the New Year 2027 event reward source only when authenticated portal evidence supplies the explicit event/reward identities required by `docs/temporary-rewards-reporting.md`.
6. Update this handover and the project issue/PR records after each substantive response/change. Keep all changes on the feature branch until reviewed and approved.

## Explicitly not done

- No merge or deployment.
- No changes to `prod`, scheduler configuration, portal claim logic, reward retry policy, Progression queue, claim history, or runtime-state files.
- No live email test or Gmail/mobile rendering acceptance test.
- No production workflow was dispatched for this reporting work.
