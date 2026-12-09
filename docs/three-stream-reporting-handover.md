# Three-stream reporting handover

**Checkpoint:** 09-Dec-2026, 21:10 IST (15:40 UTC)
**Purpose:** Durable handover for PR #142. This document supersedes earlier reporting-status summaries but does not replace the full historical issue ledger.

## Current decision and release state

- User approved implementation and readiness work. The user has not yet explicitly approved merge/deployment or a claim-capable production test; keep PR #142 open and draft until that approval is given.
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

**Player-ID risk acceptance:** The owner reviewed the concern about raw Player IDs already present in runtime-state and explicitly confirmed this is not considered a blocker. No runtime-state change was made for this reason. The repository is public; the user downloaded an offline production-code ZIP and accepted the Player-ID exposure as non-blocking.
- The runtime `bot_meta.json` currently has no `reporting_state` object; the new schema-v2 state is not live. Existing PR #140 `report_activity_baseline` remains present and was not overwritten.

## Exact-head validation

- Latest code validation: [CI #1611](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48338979950), success on exact current code HEAD `18cdf4c45068b3f323a022d25fc831cef332aa04`: **796 Python tests passed** and **39 Node scheduler/recovery tests passed** (0 failures).
- This CI run includes the new active-renderer Daily/Store portal-claimed list and explicit carried-forward freshness markers for promotion/event observations.
- The Python suite reported `Ran 796 tests`; the Node TAP summary reported `# tests 39`, `# pass 39`, `# fail 0`.
- The latest executable code is the tested head above. Subsequent handover/PR comments are documentation-only.

## Implemented on the feature branch

### Email 1 — Command Centre
- Full configured roster is shown on explicitly allowed full-roster runs; subset recoveries update only observed fields and carry forward the remaining accounts/categories with their original freshness.
- Full-roster eligibility now requires exact one-to-one Player ID set coverage, not merely matching result counts.
- Daily/Store reset-cycle status is distinct from Progression and Loyalty observations.
- Grenade balance freshness is independent of Progression inspection freshness; a fresh inspection does not refresh an old/unavailable balance.
- Includes pending bot retry targets separately from pending Progression inspections.
- Pre-existing claims are separated into direct evidence, player-attributed inference, and actor-unknown evidence.
- A dedicated current-run section explicitly lists Daily and standard Store rewards first observed as already claimed without current-run bot confirmation; it does not attribute the claimant or create retry targets. A later recovery does not repeat old observations as new.
- Snowflake, Store-promotion scan and configured-event scan freshness are rendered separately. Promotion summary distinguishes items observed this run from retained items and gives the latest carried-forward observation time.
- Player IDs are hashed for report-state keys; report state/email views retain masked last-four only. Display names are sanitized if they contain the full Player ID.
- Each actual run retains its own Copy Report artifact/link. The tall mobile image attachment remains limited to the morning Primary email.

### Email 2 — Progression + Loyalty
- Adjacent Progression and Loyalty columns, rather than separate long tables.
- Changed-only comparisons use an independent cursor for Email 2.
- Grenade balance, Progression inspection, Loyalty LP/tier delivery and their observation timestamps remain distinct.
- Cursor advances only after that stream's SMTP send reports success.

### Email 3 — Temporary Rewards and Events
- Separate campaign/event identity and per-account/per-reward change tracking, with independent cursor per campaign. Each row displays whether its observation was checked this run or carried forward, including the original observation timestamp.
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

## Release readiness and remaining gates

- Implementation and code review for the reporting changes are complete on the exact CI-green head. The two newly found issues (the inactive legacy list renderer and ambiguous carried-forward promotion/event freshness) have been corrected in the active reporting path and covered by regression tests.
- No code change is required for the morning monitoring rollout on the current scope. **The remaining hard gate is explicit owner approval to merge/deploy PR #142.** Without that, the new reporting state/three-stream email path remains off production.
- Operational acceptance item: live SMTP delivery and Gmail/mobile appearance have not yet been exercised for these three separate mails. The first authorized production Primary run should be treated as a monitored acceptance run; verify all three streams, artifact links, the dedicated portal-claimed section and mobile attachment policy from its artifacts/email.
- Known delivery limitation: SMTP can accept a message and the process can crash before bot metadata persists the cursor. This narrow window can cause a duplicate email on a later run. It cannot trigger reward claims or change claim retries. Stable Message-ID helps identify duplicates but is not a transactional outbox. **Recommendation for the 10-Dec monitoring rollout: accept this limited at-least-once email risk rather than introduce a new outbox subsystem tonight; monitor the stream cursors and delivery records.** A durable outbox can be a separate hardening change if exactly-once delivery becomes a requirement.
- Promotion card missing from a later completed scan: the system retains the last verified observation rather than guessing claimed/expired; current reports now label it carried-forward with its original timestamp.
- New Year 2027: page/sidebar context alone is not authenticated reward inventory. Email 3 will not invent or attach New Year rewards without explicit portal event ID/name, reward ID/name, source and timestamp. This is a source-evidence limitation, not a deployment blocker for the configured reporting scope.
- Before each later code change, rerun CI. Update this handover and PR/project issue records after substantive changes.

## Explicitly not done

- No merge or deployment has occurred yet; PR #142 remains draft/open.
- No changes to `prod`, scheduler configuration, portal claim logic, reward retry policy, Progression queue, claim history, or runtime-state files.
- No live email test or Gmail/mobile rendering acceptance test has occurred.
- No production workflow has been dispatched for this reporting work. The first production use must be the normal scheduled Primary run after an approved merge, not an ad hoc claim-capable test.
