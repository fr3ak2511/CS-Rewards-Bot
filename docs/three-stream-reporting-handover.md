# Three-stream reporting handover

## Latest checkpoint — 10-Dec-2026 reporting hotfix

**Current production HEAD:** `3b18db88b2935999cac254f01c1d0ac8c520f182` (PR #143 docs-only merge). Production has not yet received the hotfix below.

### 10-Dec morning execution finding
- Morning Primary [run #4010](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48436472438) and Immediate Recovery [run #4011](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48441838015) both completed their reward-processing work but failed during final reporting.
- Root cause: the final `report_counts["attention_count"]` assignment called `summarize_report_attention_count(account_activity_records)` with one argument, while the helper requires both `player_results` and `activity_records`.
- Runtime-state confirms Primary full-claim coverage for 37/37 accounts, 178 Primary claims, zero actual claim failures and zero unconfirmed claims. Immediate Recovery added one confirmed Progression claim. Cumulative known claims after Recovery: 179.
- Reporting initialization/delivery was not accepted: the new `reporting_state` key was not persisted. The job status failure is a reporting defect, not evidence that the Primary reward claims failed.
- **Do not rerun the full Primary** to obtain a green Actions status; its 37/37 coverage is already complete.

### Hotfix PR #144
- Open PR: [#144 — pass required inputs to report attention summary](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/144).
- Branch: `fix/report-attention-summary-args-20261210`.
- Production call site now passes `results, account_activity_records`.
- Added `tests/test_report_attention_callsite.py`, an AST regression test that checks the exact final-summary assignment and required arguments.
- Functional scope is limited to `master_claimer.py` and the new regression test; the third changed file is this handover update. No claim logic, retry policy, scheduler, or runtime-state file was changed.
- PR-head regression workflow [#1615](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48447930955) passed: **797 Python tests + 39 Node tests, zero failures**. The extra Python test is the new call-site regression guard.
- Hotfix code commit: `7776ded738871de651dbef5b203b97c48b665dc4`; PR head after adding the regression test: `67386f7579d18bda68b88c85152b242d9e959810`.
- PR #144 remains open and unmerged. Production remains on the pre-hotfix HEAD until an authorized merge is performed.

### Next safe steps
1. Review and merge PR #144 after the production owner authorizes merge.
2. Do not rerun a claim-capable Primary or Immediate Recovery solely to validate reporting.
3. After merge, identify and use a genuinely report-only validation path if one exists; otherwise validate on the next naturally scheduled eligible run, confirming Email 1, the current-run already-claimed list, Copy Report, mobile attachment handling, Email 2/3 eligibility, and independent delivery cursors.
4. Do not declare monitoring mode until live reporting delivery and persisted schema-v2 state have been verified.

---

**Checkpoint:** 09-Dec-2026, 21:16 IST (15:46 UTC)
**Purpose:** Durable handover for PR #142. This document supersedes earlier reporting-status summaries but does not replace the full historical issue ledger.

## Current decision and release state

- The owner explicitly approved merge and deployment after all required tests passed.
- PR [#142 — lossless three-stream email reporting](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/142) was marked ready and squash-merged at **09-Dec-2026 21:15:17 IST**.
- Production merge commit / current `prod` HEAD: `4b0b6b7e045a6c241e0f72f750daecf8c060f92c`.
- PR #142 is closed and merged. The reporting implementation is now in the protected production branch and will be used by the next normal scheduled production run.
- Runtime-state is intentionally unchanged at `db2892b336da740e42214dd04441417c6233b189`. The new schema-v2 `reporting_state` does not exist in the current `bot_meta.json`; it is expected to be initialized/persisted by the next allowlisted reporting run. Existing PR #140 `report_activity_baseline` remains present.
- The normal 10-Dec Primary is the first live execution of this release. No manual claim-capable production run or one-player claim test was dispatched.
- The existing production schedule is unchanged and active: the dispatcher starts at 03:00 IST, then targets a randomized Primary start between **05:35 and 06:00 IST**, with existing five-minute reset-window fallbacks. It is not a guaranteed fixed 05:35 start.
- PR #142 introduced no changes to scheduler cadence, claim policy, portal claim interactions, retry eligibility or Progression queue behaviour.
## Safety snapshots — 09-Dec-2026, 20:47 IST

Created two repository-side backup refs before continuing the reporting review. Both refs were re-read from GitHub's Git References API and verified to point to the exact current live commit SHAs:

- Production code snapshot: [`backup/prod-2026-12-09-2047-ist`](https://github.com/fr3ak2511/CS-Rewards-Bot/tree/backup/prod-2026-12-09-2047-ist) → `649e1be02ce7367274b18ef90abe7576aec2232c`.
- Runtime-state snapshot: [`backup/runtime-state-2026-12-09-2047-ist`](https://github.com/fr3ak2511/CS-Rewards-Bot/tree/backup/runtime-state-2026-12-09-2047-ist) → `db2892b336da740e42214dd04441417c6233b189`.

- Post-release production snapshot: [`backup/prod-post-reporting-release-2026-12-09-2146-ist`](https://github.com/fr3ak2511/CS-Rewards-Bot/tree/backup/prod-post-reporting-release-2026-12-09-2146-ist) → `4b0b6b7e045a6c241e0f72f750daecf8c060f92c`. This was re-read from GitHub and verified to match the new `prod` HEAD after merge.

These are immutable-in-intent branch pointers to the existing commits; no files or commits were written to `prod` or `runtime-state`. They preserve the Git snapshots and history but are **not independent offline backups**. Repository visibility was verified as **public**, so both refs inherit public visibility. For disaster recovery against repository/account loss, retain a separate offline archive in a controlled location; keep runtime-state data protected from unnecessary redistribution.

**Player-ID risk acceptance:** The owner reviewed the concern about raw Player IDs already present in runtime-state and explicitly confirmed this is not considered a blocker. No runtime-state change was made for this reason. The repository is public; the user downloaded an offline production-code ZIP and accepted the Player-ID exposure as non-blocking.
- The runtime `bot_meta.json` currently has no `reporting_state` object; the new schema-v2 state is not live. Existing PR #140 `report_activity_baseline` remains present and was not overwritten.

## Exact-head validation and post-merge production CI

- Final PR-head validation: [Actions run #48339587639](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48339587639), success on exact PR head `7b3dd439fdae463f68202deb023f08d14a5be200`.
- The exact executable code commit within that PR was `18cdf4c45068b3f323a022d25fc831cef332aa04`; [CI #1611](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48338979950) passed **796 Python tests** and **39 Node scheduler/recovery tests**.
- **Post-merge production CI:** [Actions run #48340319518](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48340319518) completed successfully on the exact production merge commit `4b0b6b7e045a6c241e0f72f750daecf8c060f92c`: **796 Python tests + 39 Node tests, zero failures**.
- Verified log summaries: Python `Ran 796 tests` / `OK`; Node `# tests 39`, `# pass 39`, `# fail 0`.
- The two new regression areas (active Email 1 current-run Daily/Store portal-claimed list and visible carried-forward promotion/event freshness) passed in both the PR and post-merge suites.

## Implemented in production code (PR #142, now merged)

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
- Reporting state is schema v2 and is now active in production code. The live `bot_meta.json` has not yet received the new object; the next allowlisted production run initializes and persists it. No manual state mutation was performed.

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

## Release status and 10-Dec morning monitoring

- PR #142 is merged into protected `prod`; production HEAD is `4b0b6b7e045a6c241e0f72f750daecf8c060f92c`.
- Post-merge production CI #48340319518 passed on that exact commit: 796 Python tests and 39 Node tests, zero failures.
- Runtime-state branch remains unchanged at `db2892b336da740e42214dd04441417c6233b189`. Schema-v2 reporting cursors initialize in `bot_meta.json` when the first allowlisted report dispatch succeeds.
- The 10-Dec normal scheduled Primary is the first live acceptance run. Verify the Command Centre and its dedicated current-run Daily/Store portal-claimed section, full Copy Report artifact/link, morning-only mobile PNG attachment, account/cycle freshness and report-stream delivery records.
- Email 2 and Email 3 are change-driven. A secondary email may correctly be absent when there is no initial observation or no change for its stream/campaign; absence alone is not a delivery failure. For any emitted stream, confirm its own successful delivery cursor advanced.
- Known accepted delivery limitation: SMTP may accept an email and the process may crash before bot metadata persists the delivery cursor. This narrow interval can cause a duplicate email on a later run. It cannot trigger reward claims or change retry behaviour. Stable Message-ID helps identify duplicates but is not a transactional outbox. This risk was accepted for the initial monitoring rollout; monitor delivery/cursor records. A durable outbox can be built separately if exactly-once delivery becomes necessary.
- Promotion absent from later completed scan: prior verified item is retained and now clearly labelled carried-forward with its original observation timestamp; it is not interpreted as claimed or expired.
- New Year 2027: page/sidebar context alone does not establish reward inventory. Email 3 will not invent or attribute New Year rewards without explicit portal event ID/name, reward ID/name, source and timestamp. This is a source-evidence boundary, not a blocker for the configured reporting scope.
- No manual claim-capable production test was performed. Preserve normal scheduler and run-mode protections during monitoring.
## Explicitly not done

- No manual claim-capable production test or manual full-claim run was dispatched for this release.
- No change was made to the production scheduler, reward claim policy, portal claim interactions, retry eligibility, Progression queue or claim history.
- No runtime-state mutation was performed during merge/deployment; the new reporting state awaits initialization by the next normal allowlisted run.
- Live SMTP/Gmail/mobile acceptance for the three streams has not yet occurred; tomorrow's scheduled Primary is the monitored acceptance run.
