# Three-stream reporting handover

## Latest checkpoint — 10-Dec-2026 18:00 IST — PR #151 exact-head CI green; release gate still open

### Repository and release refs
- Protected production branch `prod`: `bcc5a7f60c8f2e60c3c0eb8600e6978d22529a21`.
- Reporting PR [#151 — executive dashboard and consolidated backup continuation](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/151) targets `prod` directly. Current code/test head before this documentation-only checkpoint: `ec9824248581fafcc3c15f781de898188e5dbd90`; 29 commits ahead, 0 behind; 9 changed files.
- Exact-head push CI #1690 and PR CI #1691 both passed on `ec9824248581fafcc3c15f781de898188e5dbd90`: **806 Python tests + 39 Node tests, zero failures**. The new regression specifically covers First Purchaser Pack exclusion when the reward name is stored in an event tier's `reward` array.
- The earlier exact-head CI #1689 passed 805 Python + 39 Node tests on the preceding head `785aeef`; it is superseded by #1690/#1691 for current validation.
- PR #151 changes only reporting modules, reporting tests and this handover. No workflow YAML, claim/browser interaction, retry eligibility, recovery dispatch, Progression queue execution, scheduler, roster, claim history or runtime-state file is changed. No claim-capable workflow was dispatched.

### Implemented reporting contract on PR #151
- **Mail 1:** colourful executive dashboard only; account coverage, Daily/Store/PP/Loyalty/Temporary counts, Attention Needed with account/reward, manual/portal claim observations with masked IDs and evidence-based attribution, and Snowflake wallet total/coverage. Detailed reward ledgers and Progression/Loyalty tables are excluded.
- **Mail 2:** combined Progression + Loyalty detail.
- **Mail 3:** one consolidated Temporary Rewards/campaign detail chain.
- Morning Primary only attaches the mobile PNG; secondary emails and backup continuations do not attach it.
- Afternoon/evening full-roster backups send one change-only continuation combining Daily/Store activity, PP/Loyalty, Temporary Rewards and comparable balance deltas. A no-change run sends one short confirmation.
- Delivery cursors and comparison baselines advance only after the corresponding SMTP send succeeds; same-run reruns are guarded against duplicate delivery.
- First/1st Purchaser Pack is excluded from promotion summaries, activity counts, attention/follow-ups and Temporary Rewards snapshots. The latest code correction also checks event reward arrays.

### Production incidents and current production base
- Morning Primary #4010 (workflow `48436472438`) completed 37/37 account processing with 178 confirmed claims, then failed during report assembly because the final `summarize_report_attention_count` call omitted a required argument. Immediate Recovery #4011 (`48441838015`) added one confirmed Progression claim and hit the same reporting-stage failure. Afternoon Full Run #1 #4012 (`48488552554`) processed 37/37 and made 2 confirmed promotional claims, then failed report preparation on two undefined `_dict(...)` call sites. Total confirmed claims across those three executions: **181**; the 185 cooldown observations in #4012 are not claims. Do not replay these claim-capable runs.
- PR #144 fixed the attention-summary call and was merged at `2518704520c0cf1d23152ce2135408bfb3d4cd08`; post-merge CI #1618 passed **797 Python + 39 Node tests**.
- PR #146 fixed both undefined `_dict(...)` report-comparison call sites and was merged at `88e70d6417eb3a9d912b073d55f810dac8aeeba3`; post-merge CI #1624 passed **798 Python + 39 Node tests**.
- PR #148 delivered the dashboard-first three-email production base, merged at `bcc5a7f60c8f2e60c3c0eb8600e6978d22529a21` at 16:29:34 IST. PR-head CI #1643 and post-merge Production CI #1644 both passed **800 Python + 39 Node tests**; #1644 was verified on the exact current `prod` SHA. This is the protected production base for PR #151.
- The 10-Dec report failures happened after reward processing; the current production hotfixes are deployed and automated tests are green. The next naturally scheduled full-roster run is the safe live acceptance point. Do not manually dispatch, rerun or replay a claim-capable run to test reporting.

### Cross-PR reconciliation
- PR #141 remains open on an older base (`649e1be`). It originally restored historical pre-existing and actor-unknown claim sections to the old change-only Email V2 path. PR #151 replaces the primary email with the dashboard and uses the change-only activity/PP/Loyalty/Temporary streams for backups. Before closing #141 as superseded, confirm its historical-claim requirement is fully represented in the new backup continuation; do not merge the stale branch directly.
- PR #147 remains open and documentation-only on an older base (`88e70d6`). Its PR #146 incident and PR #148 production checkpoint facts are summarized above. Do not merge the stale branch separately; after the PR #151 handover is current and merged, close #147 as superseded.
- Issue [#27](https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27) remains open. Its month-end closeout requirement is separate from PR #151: inspect the full available Progression chain and every Loyalty tier for every configured account; claim only currently claimable rewards; verify each same-card/portal Delivered confirmation; require no remaining claimable rewards and fresh month-end evidence before marking COMPLETE. Locked/unreached rewards are not failures. The parked PR #73 does not satisfy this requirement and must not be merged or merely retargeted. PR #151 does not implement the month-end evaluator or claim-confirmation workflow.

### Acceptance and production safety gates
- Exact-head automated CI is green. Renderer source and the fake-send test captures/assertions have been reviewed for the three primary emails and the backup/no-change paths.
- The Reward regression workflow does not publish standalone generated-email HTML artifacts. A visual inspection of saved Mail 1/2/3 and backup HTML, plus actual mobile PNG generation/attachment, is therefore **not yet evidenced** by CI. Do not claim that visual/live acceptance has passed.
- The PR's release note says that if this gate cannot be completed before the 18:05 production run, leave `prod` unchanged and let that scheduled run use the existing implementation. That is the current decision; do not merge before the 10-Dec 18:05 run.
- Do not manually dispatch, rerun or replay a claim-capable production workflow to test reporting. After release, use the next naturally scheduled eligible run to verify actual mail delivery, HTML/Copy Report artifact, morning-only mobile attachment, three stream cursors, change-only baseline advancement and runtime-state persistence.
- Keep the bot in **live acceptance pending**; do not declare Monitoring mode until those operational checks pass.

---


## Latest checkpoint — 10-Dec-2026 12:05 IST reporting crash; source fix prepared

### Incident
- Afternoon Full Run #1 [workflow run #4012](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48488552554), run ID `48488552554`, completed its browser/claim pass for **37/37 accounts**, recording **2 confirmed promotional claims, 0 actual claim failures, 0 partial results, and 0 unconfirmed claims**.
- The run then failed in final report preparation at `master_claimer.py:10814` with `NameError: name '_dict' is not defined`. The reporting tail also contained a second unguarded `_dict(prev_run)` use for `source_run_id`; both call sites required correction.
- This is distinct from the earlier 05:35 failure in run #4010. PR #144 corrected that earlier `summarize_report_attention_count` argument mismatch; the 12:05 traceback confirms that mismatch did not recur.
- Immediate Recovery Dispatcher #359 [run #48490408584](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48490408584) completed successfully and made **no dispatch**: the failed-ID lane had zero retry candidates, and its Progression lane did not accept this external full-roster source.
- The failed run's state-save step succeeded. Runtime-state `last_run` records run #4012, 37 accounts, 2 claims and zero actual/unconfirmed failures. Existing `report_activity_baseline` remains at 9-Dec run #48303114959; the 12:05 run failed before report delivery, so the baseline correctly did not advance. No final report artifact was produced.

### Source fix prepared for review
- Branch: `fix/report-comparison-dict-guard-20261210`.
- `master_claimer.py` now normalizes `run_comparison` with an explicit `isinstance(..., dict)` guard and reads `prev_run.run_id` through a separate explicit dict guard. Both unresolved `_dict(...)` calls are removed.
- New AST regression test: `tests/test_report_comparison_callsite.py`, which rejects calls to `_dict` unless the helper is defined or imported.
- No claim logic, retry eligibility, browser flow, scheduler, recovery workflow, GitHub workflow YAML, or runtime-state was changed.
- PR and safe regression CI status: pending. This PR should trigger the repository's test-only Reward regression workflow; it must not dispatch a claim-capable run.
- Keep live reporting acceptance pending until the fix is merged and a naturally scheduled eligible production run confirms email delivery, artifacts, and state persistence. Do not replay run #4012 or manually start a claim-capable workflow to test reporting.

---

## Latest checkpoint — 10-Dec-2026 hotfix merged; live reporting acceptance pending

**Production code merge:** PR [#144 — pass required inputs to report attention summary](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/144) was squash-merged on 10-Dec-2026 at **06:58:55 IST**. Merge commit: `2518704520c0cf1d23152ce2135408bfb3d4cd08`. GitHub confirms `prod` advanced to this exact merge commit.

### Incident and root cause
- Morning Primary [run #4010](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48436472438) and Immediate Recovery [run #4011](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48441838015) completed reward-processing work but failed during final reporting.
- The final `report_counts["attention_count"]` assignment had called `summarize_report_attention_count(account_activity_records)` with one argument. The helper requires both `player_results` and `activity_records`.
- The production call site now passes `results, account_activity_records`.
- Runtime-state for the 10-Dec cycle records 37/37 Primary full-claim coverage, 178 Primary claims, zero actual claim failures and zero unconfirmed claims. Immediate Recovery added one confirmed Progression claim. Cumulative known claims after Recovery: **179**.
- The reporting pipeline did not complete on those runs, and schema-v2 `reporting_state` was not persisted by that failed attempt. Do not treat those emails/stream cursors as accepted.

### Fix and validation
- PR #144 changed only three files: `master_claimer.py`, new `tests/test_report_attention_callsite.py`, and this handover document.
- The new AST regression test checks the exact final-summary assignment and enforces both required arguments.
- All three occurrences of `summarize_report_attention_count` in `master_claimer.py` were inspected; all now supply both required inputs.
- PR-head CI [run #1617](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48448189178) passed on exact head `632214a19443d9f3ef3df01c9226e7e940ef89f8`: **797 Python tests + 39 Node tests, zero failures**.
- Post-merge Production CI [run #1618](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48448736682) passed on the exact code merge commit `2518704520c0cf1d23152ce2135408bfb3d4cd08`: **797 Python tests + 39 Node tests, zero failures**.
- The merge triggered only the Reward regression tests workflow. No claimer/recovery workflow was dispatched as part of the hotfix.
- No claim logic, eligibility, retry policy, scheduler, Progression queue logic, or runtime-state file was changed by PR #144.

### Live acceptance and safe operating boundary
- No dedicated report-only execution path was found. The existing Progression diagnostic-only entry points are explicitly read-only and bypass the normal reporting dispatch; the normal reporting dispatch is reached only through the main run pipeline after reward processing.
- Do **not** rerun the full Primary or manually dispatch a claim-capable run just to test reporting. The 10-Dec Primary already has complete 37/37 coverage.
- The next naturally scheduled eligible production run is the correct live acceptance point. Inspect the actual email and persisted state for:
  1. Email 1 Command Centre delivery and exact full-roster/account coverage.
  2. The dedicated current-run Daily/standard Store portal-claimed-but-not-bot-confirmed list.
  3. The per-run Copy Report artifact/link and the morning-only mobile image attachment (not embedded in the email body).
  4. Email 2 Progression + Loyalty and Email 3 campaign/event delivery where an eligible initial/changed payload exists; their absence alone is not failure when no payload is eligible.
  5. Independent delivery cursors advancing only after successful sends, and schema-v2 `reporting_state` persisted in runtime-state.
- Keep the bot in **live-acceptance pending** state. Do not declare monitoring mode until the above live delivery and persistence checks pass.
- No full Primary rerun, manual claim, claim-capable run, or runtime-state write was performed for this hotfix.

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

## 10-Dec-2026 reporting correction — production-base validation

**Status:** reporting-only feature branch based on current production HEAD `bcc5a7f60c8f2e60c3c0eb8600e6978d22529a21`. Not merged or deployed. Require fresh CI on the PR head and inspection of generated email output before merge.

### Agreed email contract
- **Mail 1 — Executive Dashboard:** colourful, mobile-first dashboard based on the 08-Dec visual reference. Shows total account coverage; Daily, Store, PP, Loyalty and Temporary counts; Attention Needed with account name/masked ID/exact reward; manual/portal claims with account name/masked ID/reward/attribution; and a compact Snowflake wallet total with observed-account coverage. No detailed reward ledger, retry table, progression inspection table or campaign tables.
- **Mail 1 subject:** `🎮 CS Hub | DD Mon | Primary Full Run | X/Y Accounts`.
- **Mail 2:** combined Progression + Loyalty detail.
- **Mail 3:** one consolidated Temporary Rewards email for all campaigns/events. Production PR #148 already has an aggregate Temporary Rewards cursor; preserve it.
- **Screenshot:** only on morning Primary Mail 1.
- **Afternoon/evening:** one change-only continuation email per backup. It combines Daily/Store activity deltas, PP/Loyalty deltas, Temporary Rewards deltas and comparable balance changes. No-change runs send one short confirmation. No dashboard resend, separate detail emails or screenshot.
- **Delivery safety:** backup activity and category baselines advance only after the combined continuation email succeeds. Same-run reruns must not duplicate streams.
- **First/1st Purchaser Pack:** excluded from reportable promotion counts, attention, activity detail, run summaries and persistent follow-ups. It must not create an unavailable/unclaimed/Need Attention flag.

### Implementation boundary
- Reporting-only changes: `reporting_email_streams.py`, `account_activity_report.py`, `master_claimer.py`, `promotion_followups.py`, plus regression tests and this handover.
- No claim click/browser logic, retry eligibility, recovery dispatch, Progression queue execution, schedule/workflow YAML or runtime-state branch changes.
- No claim-capable workflow was manually dispatched.

### Acceptance gate
- Fresh full regression CI on the exact PR head.
- Inspect generated Mail 1/2/3 and backup HTML. Confirm Mail 1 has no detailed reward tables; Mail 2 contains combined PP/Loyalty detail; Mail 3 is one consolidated Temporary Rewards chain.
- Verify screenshot only on morning Mail 1, one backup continuation email, no-change confirmation, failed SMTP leaves baselines unchanged, reruns are idempotent, and First Purchaser Pack is absent from all reportable outputs.
- If this gate cannot be completed before the 18:05 production run, leave `prod` unchanged and let the scheduled run use the existing production implementation.
