# Current checkpoint — 10-Dec-2026, PR #148 dashboard-first reporting merged

**Production branch:** prod now includes PR [#148 — dashboard-first three-email rewards reporting](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/148), squash merge commit bcc5a7f60c8f2e60c3c0eb8600e6978d22529a21. Merge completed at 16:29:34 IST on 10-Dec-2026.

## Final reporting contract

1. **Email 1 — Daily Rewards Dashboard:** compact, mobile-friendly dashboard with reconciled claims for Daily, standard Store, Progression, Loyalty, temporary Store promotions, temporary event rewards and the overall total. It also shows account coverage, failures/unconfirmed claims, pending retries/PP inspections, last-known Grenade/LP/Snowflake balances, temporary-reward inventory status, scan freshness, and manual/player-attributed or actor-unknown evidence. The full account-by-account matrix is removed from the email body; full detail remains in the run artifact.
2. **Email 2 — PP + Loyalty:** one consolidated table with adjacent Progression and Loyalty columns. It remains change-only; unchanged historical details are not resent.
3. **Email 3 — Temporary Rewards:** one consolidated drill-down email across all campaigns/events, rather than one email per campaign. It remains change-only. Existing per-campaign delivery cursors are migrated into an aggregate baseline; the aggregate cursor advances only after SMTP success.

Email 1's category totals are passed from the exact run reconciliation counters. Missing/unavailable/not-checked values must not be represented as zero. Portal claims without a matching bot confirmation remain actor-unknown unless a separate evidence record supports direct or inferred attribution.

## Fix and validation

- PR #148 changed only master_claimer.py, reporting_email_streams.py, and tests/test_reporting_email_streams.py.
- No browser/claim interaction, reward eligibility, retry target, recovery dispatch, scheduler, Progression queue, workflow YAML, or runtime-state behavior was changed.
- PR-head Reward regression workflow [run #1643](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48530519766) passed: **800 Python tests and 39 Node tests, zero failures**.
- No claim-capable workflow was dispatched for this fix.
- Post-merge production regression workflow [run #1644](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48530745700) was started by the merge; its final result must be checked before live acceptance is marked complete.

## 10-Dec live acceptance gate

- The next natural production checkpoint is the scheduled 18:05 IST run. Do not manually dispatch a claim-capable run to test reporting.
- Inspect the actual email bodies and artifacts:
  - Email 1 must be the compact all-rewards dashboard, include temporary reward totals, and show issues/manual-claim evidence clearly.
  - Email 2, if PP/Loyalty changes exist, must contain one account-level table with both columns.
  - Email 3, if temporary-reward changes exist, must be a single consolidated table covering all changed campaigns/events.
  - Verify report cursors advance only for successfully delivered emails and schema-v2 reporting state is persisted.
- Email 2/3 may legitimately be absent when their change-only streams have no eligible payload. This does not excuse a missing Email 1 dashboard.
- Do not declare Monitoring mode until the 18:05 live output and persisted reporting state pass this acceptance gate.

---

# Current checkpoint — 10-Dec-2026, PR #146 merged; live report acceptance pending

**Authoritative code branch:** `prod` at `88e70d6417eb3a9d912b073d55f810dac8aeeba3` (PR #146 squash merge). This checkpoint supersedes older status statements below where they conflict; historical checkpoints are retained unchanged.

## 10-Dec reporting incidents
- Morning Primary #4010 / run `48436472438`: 37/37 accounts processed; 178 confirmed claims; zero actual claim failures. Final reporting failed because `summarize_report_attention_count` was called with the wrong argument count.
- Immediate Recovery #4011 / run `48441838015`: one additional confirmed claim; the same reporting-stage failure occurred.
- Afternoon Full Run #1 #4012 / run `48488552554`: 37/37 accounts processed; 2 confirmed promotional claims; zero actual claim failures, partial results or unconfirmed claims. Report preparation failed with `NameError: name '_dict' is not defined` at `master_claimer.py:10814`; a second unresolved `_dict(prev_run)` call was also present.
- Total confirmed claims across those three executions: **181** (178 + 1 + 2). The 185 cooldown observations in #4012 are not claims.
- Recovery Dispatcher `48490408584` completed as a safe no-op: zero failed-ID retry candidates; no duplicate full-roster or claim-capable recovery dispatch.
- Runtime-state save for #4012 succeeded. The reward-level comparison baseline remains 9-Dec Evening Full Run #2 #4009 because the 12:05 report did not complete successfully.

## PR #146 — merged production hotfix
- [PR #146](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/146) is squash-merged to `prod`; merge SHA / production HEAD: `88e70d6417eb3a9d912b073d55f810dac8aeeba3`.
- Both undefined `_dict(...)` call sites were replaced with explicit dictionary guards.
- Added `tests/test_report_comparison_callsite.py` to prevent an undefined `_dict` helper call from returning.
- PR-head CI #1623 and post-merge Production CI [#1624](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48492009421) passed: **798 Python tests + 39 Node tests, zero failures**.
- The hotfix changed no claim logic, browser interactions, retry eligibility, scheduler, recovery policy, workflow YAML or runtime-state data.

## Live acceptance — still open
Do not declare Monitoring mode yet. The fix is deployed and automated tests are green, but a naturally scheduled eligible production run must still prove end-to-end reporting.

On the next natural eligible run, verify:
1. Exact workflow identity, schedule slot, branch and deployed SHA.
2. Full configured roster coverage (currently 37 accounts, unless the production roster changes).
3. Claim outcomes separately from cooldown observations.
4. No report-assembly exception; expected HTML Copy Report and `run_summary.json` artifacts.
5. Email HTML, mobile PNG attachment (where the run is eligible), send result, and recipient-side inbox/attachment visibility where accessible. SMTP acceptance alone is not inbox proof.
6. Change-only comparison against the 9-Dec baseline; missing observations must not be interpreted as zero.
7. Delivery cursor and comparison baseline advance only after successful delivery, followed by normal runtime-state persistence.
8. Reconciliation and Progression/Loyalty/manual-attention queues remain consistent.

**Safety:** Do not manually dispatch, rerun, retry or recover a claim-capable workflow just to validate reporting. Use the next naturally scheduled eligible production run. Do not make manual runtime-state edits. A successful recovery no-op is not proof of a claim or of report acceptance.

**Runtime-state reference:** last verified `runtime-state` HEAD `95b5214e6c70f4ea5d2eefa0a54039f795b4b2fb`; no manual runtime-state write was made for PR #146.

**Handover:** the separate full project handoff v63 (10-Dec-2026) retains the previous v62 history. Issue #27 also has a 10-Dec checkpoint comment.

---

# Three-stream reporting handover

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
