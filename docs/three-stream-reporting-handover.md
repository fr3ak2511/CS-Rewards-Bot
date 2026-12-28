# Latest checkpoint — 28-Dec-2026 · Daily Grenade Balance reporting

**Implementation status:** PR [#184 — Daily Grenade Balance health in reward emails](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/184) is open against `prod`, based on production SHA `75820e79a21335c8fec03bb00dfa98d0b4a5a4a3`. Branch: `feat/daily-grenade-health-report-20261228`. Reporting code and regression tests at revision `daac0d5b2687627f45a4294f3337bfdc2760a226` passed workflow [#2076](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/52254121357) (902 Python tests + 39 JavaScript checks) and Mail 1 / Mail 2 previews were reviewed. Commits after that validation only update this handoff file; no Python source or test logic has changed since the passing run. PR remains open and unmerged; verify the latest PR workflow and obtain owner review before merging.

## Agreed daily Grenade reporting behavior

- **Mail 1 — Command Centre:** add a compact Grenade Balance Health strip beneath the six KPI tiles. It reports fresh-reading coverage, Green/on-track count, Red/below-minimum count, and Yellow/not-verified count. Only red and unverified accounts are expanded below the summary.
- **Mail 2 — Progression + Loyalty:** add a separate Grenade status line to each account's Progression cell. Fresh pass is Green, fresh below-minimum/regression is Red, and stale/missing/pending-baseline data is Yellow. The balance status does not replace or recolor the separate Progression claim/inspection state.
- **Mail 3:** unchanged; Grenade balances do not belong in the Temporary Rewards stream.
- A carried-forward reading is historical only. It must never be marked Green or Red as a current validation. Freshness requires the Grenade reading's own `observed_run_id` to match the current run ID; a new Progression inspection alone does not refresh a Grenade reading. Its last-observed date and historical milestone label are shown.
- The existing baseline calculation and stored validation status remain the source of truth. No calendar-day multiplication is added to the email renderer.

## Scope and safety boundary

Only `reporting_email_streams.py`, its focused regression tests and this checkpoint are changed. No claim clicks, browser interactions, reward eligibility, retry/recovery behavior, Progression queue, schedules, roster, claim history, or runtime-state branch is changed. Grenade status is informational and must not trigger a claim.

## Validation and continuation

- New tests cover fresh Green, fresh Red, carried-forward stale, missing balance, no-claim-trigger disclaimer, and the critical case where a new Progression inspection preserves an older Grenade reading.
- **Final implementation/test validation:** Reward regression workflow [#2076](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/52254121357) passed on code revision `daac0d5b2687627f45a4294f3337bfdc2760a226`: **902 Python tests passed** and **39 Node scheduler / immediate-recovery checks passed** (`# fail 0`). The stale-current-run guard, stale milestone label, and masked-ID de-duplication are included in this tested code revision.
- **Mail preview review:** CI-generated Mail 1 preview showed `Fresh readings 1/1 · 🟢 1 on track · 🔴 0 below minimum · 🟡 0 not verified`. Mail 2 preserved `157 Grenades · daily minimum 27 · Next milestone 186 · 29 remaining` and marked the fresh balance Green. Earlier intermediate CI runs exposed three assertions; all were corrected before the passing final run. The latest handoff-only update is documentation and does not alter the tested Python code.
- Do not dispatch a claim-capable production run to preview the reports. PR #184 remains open and unmerged pending owner review.
- Do not dispatch a claim-capable production run to preview the reports.
- The PR must remain unmerged until the full CI gate passes and the Mail 1 / Mail 2 output is reviewed.
- On resuming in a new chat: read this checkpoint first, verify the PR head and latest CI conclusion, inspect the diffs and test output, then continue reporting-only.

---

# Latest checkpoint — 27-Dec-2026 · PR #180 merged to production

**Release status: MERGED TO PROD.** PR [#180 — Reporting: group identical account outcomes and tighten Manual Claims evidence](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/180) was marked ready and squash-merged on 27-Dec-2026 at 11:11 UTC. Merge commit: `0ab6cd3b6c817807f930efd4e9b02078a630d36e`. The `prod` branch was verified at this exact SHA after merge. PR status: closed / merged.

**Pre-merge validation:** final PR head `edb39813b035c11377b2d7868ea5a8896a9f43f8` passed workflow [#52099327130](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/52099327130). Full Python suite: 899 tests, `OK`; scheduler and immediate-recovery JavaScript checks: success. CI generated acceptance previews for Mail 1, Mail 2 and Mail 3. Mail 2 fixture grouped 3 accounts into 2 exact-status groups; Mail 3 fixture grouped 3 accounts into 2 full-row groups while retaining all names and masked IDs. The Mobile PNG attachment tests also passed.

**Post-merge verification:** push-triggered production regression workflow [#52099701203](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/52099701203) was `in_progress` when this checkpoint was updated. Check its final conclusion before considering the production push gate complete. This is a test workflow, not a claim execution run.

**Production scope:** only `reporting_email_streams.py`, `tests/test_reporting_email_streams.py` and this reporting handoff were included in PR #180. No claim engine, reward eligibility, click sequence, claim history, retries, recovery dispatch, scheduler, roster or runtime-state logic was changed. No claim-capable workflow was manually dispatched. The normal future scheduled production cycles will load the merged `prod` code.

**Owner validation plan:** user will review the next natural morning emails on 28-Dec-2026 and send feedback. Review Mail 1 Manual Claims / grouped Bot Claimed / Issues and IST timestamps, Mail 2 exact Progression + Loyalty grouping, Mail 3 full-row grouping and attached mobile PNG. Afternoon/evening/backup layout feedback has not yet been provided; do not make speculative changes to those formats.

**Continuation in a new chat:** open this handoff and check `prod` SHA and workflow #52099701203. The next task is to inspect the owner's morning-mail feedback and adjust only reporting, unless the owner explicitly broadens scope. Do not launch a claim run for testing.

---
## Previous checkpoint — 27-Dec-2026 · Reporting compaction and Manual Claims evidence · PR #180 (pre-merge, superseded)

**Historical status when this checkpoint was first written:** implementation was on draft PR #180, before it was reviewed and merged. The subsequent post-merge production checkpoint immediately above supersedes this state.

## Owner feedback captured

- **Mail 1:** Replace raw ISO timestamps with readable IST date/time; group identical Bot Claimed reward sets, identical Issues / Retry statuses and identical Manual Claim reward/evidence rows; make Manual Claims evidence reliable; ensure the mobile screenshot attachment reflects the same HTML changes.
- **Mail 2:** Group accounts only when the complete rendered Progression and Loyalty cells match exactly. Different grenade balances, daily minimums, next milestones, remaining counts, LP balances or statuses must remain separate.
- **Mail 3:** Group accounts only when their complete rendered status vector across every campaign/reward column matches exactly. Preserve every player name and masked ID in the grouped row.
- Owner has not supplied feedback for afternoon/evening/backup email layouts yet. Do not invent additional changes for those streams.

## Implementation merged through PR #180

- Mail 1 Bot Claimed groups accounts by the exact complete displayed reward set. The total claim count remains per reward, and each player remains visible in the grouped Players / IDs cell.
- Mail 1 Issues / Retries group identical full reasons/statuses. Manual Claims group exact reward + evidence pairs. The durable outbox and its per-account/per-reward dedupe records remain ungrouped and unchanged; grouping is render-only.
- Mail 2 uses exact (Progression cell, Loyalty cell) rendered-value grouping.
- Mail 3 uses the complete rendered cell vector for all sorted campaign/reward columns. Accounts are grouped only if every visible portal state, bot claim status, attribution and quantity matches. Stable account keys remain the identity source; suffix collisions do not merge accounts unless their entire display vector also matches.
- Mail 1 start/completion timestamps are rendered as DD-MM-YYYY hh:mm:ss AM/PM IST; aware timestamps are converted to IST, naive historical values are treated as IST, and microseconds are removed.
- The mobile PNG still comes from the exact responsive HTML saved for the email via render_mobile_report_png / send_email; no independent screenshot template or claim code was changed.

## Manual Claims — corrected evidence standard

The portal does not identify the human actor. “Manual” remains an actor-unknown operational inference, not a portal audit assertion.

A new Manual row requires **all** of the following:
1. The exact stable reward identity is known.
2. The immediately previous comparable observation recorded that same reward as Available / Claimable in the same reset/event cycle.
3. The current comparable observation records that same reward as Claimed / Delivered.
4. Neither the previous same-cycle evidence nor the current reward record establishes a matching bot confirmation.

A reset-date change by itself is not eligibility evidence. A first observation of Claimed, a prior-cycle Available state, a carried-forward value, missing/unavailable/incomplete observation, ambiguous reward identity, or a bot-confirmed reward must not create a Manual row. In particular, the Daily / standard Store / daily Snowflake reset-only paths no longer classify rollover as a manual action. The user-facing report must not label these cases as Manual, and they must not be converted into claim retries. Genuine same-cycle Available → Claimed transitions remain reportable.

The existing Manual Claims outbox lifecycle is preserved: pending records still survive failed Primary Mail 1 and are cleared only after accepted morning Primary Mail 1 delivery. The record schema and delivery semantics are not changed by display grouping.

## Regression coverage added/updated

- Reset rollover alone no longer creates Manual claims for Daily / Store, daily-reset promotions or shared Daily Snowflake.
- Same-cycle exact reward Available → Claimed remains a valid Manual inference; same-cycle Bot confirmation suppresses it.
- Mail 1 groups identical reward sets while listing every player.
- Mail 2 groups identical Progression + Loyalty display tuples and keeps different values apart.
- Mail 3 groups only matching full campaign/reward status vectors and preserves player identity.
- Mail 1 timestamp uses readable IST format.
- Existing mobile PNG attachment tests continue to cover the single-HTML-source attachment path.

**Validation completed:** full 899-test Python suite plus scheduler / immediate-recovery JavaScript decision tests passed on PR head SHA 99787e9a5d60fe8a9d7bcbd602491c27bc615ceb (workflow #52099075664). The final PR-head workflow on SHA edb39813b035c11377b2d7868ea5a8896a9f43f8 also passed after the handoff update (workflow #52099327130). CI logs contain rendered HTML previews for Mail 1, Mail 2 and Mail 3; acceptance assertions verify grouping and identity preservation. Existing mobile PNG attachment tests passed; PNG rendering continues to use the same HTML body. PR #180 was squash-merged to prod as 0ab6cd3b6c817807f930efd4e9b02078a630d36e. The post-merge prod push regression workflow #52099701203 was running at the time of the checkpoint; verify its final result when resuming. Do not dispatch a claim-capable run just to preview emails.

**Continuation in a new chat:** start with the latest post-merge checkpoint at the top of this file. PR #180 is already merged. Confirm prod branch SHA 0ab6cd3b6c817807f930efd4e9b02078a630d36e and the result of post-merge workflow #52099701203. No manual claim run was dispatched. The next natural morning Mail 1 / Mail 2 / Mail 3 cycle is the first production email validation; owner plans to inspect those messages and provide feedback on 28-Dec-2026. Claim process remains explicitly out of scope.

---
# Latest checkpoint — 13-Dec-2026 — Mail 1 outbox hardening merged to prod

- PR [#178 — Preserve Mail 1 Manual Claims until delivery](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/178) is merged to `prod` as squash commit `91fcbc3f34ceb0cbfce7e71436d3236164c3ea1c` on 13-Dec-2026. The exact tested PR head was `dc3b87e8dc7d12545af3e6063b853c44297f971b`.
- **Release CI:** Reward regression workflow [#2036](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49145528670) passed on the tested PR head: 897 Python tests, plus scheduler and immediate-recovery decision tests.
- Both generated Mail 1 HTML previews were reviewed on that head: the full Bot Claimed / Issues & Retries / Manual Claims layout; and the claim-clear plus verification-open status layout with diagnostics kept hidden.
- Manual classification continues to use the immediately previous comparable observation, including Loyalty's exact prior-run profile. A compact `mail1_pending_manual_claims` outbox preserves the resulting masked, evidence-bearing rows across failed Mail 1 delivery and backups. Reward-cycle-aware dedupe prevents same-cycle repeats while keeping later-reset claims separate.
- Only a successful morning Primary Mail 1 clears the queue. Backup continuation, Mail 2, Mail 3 and suppressed diagnostic runs cannot clear it.
- Hero semantics: `CLAIMS CLEAR` / `CLAIM ATTENTION` describe operational claim outcomes; `VERIFICATION OPEN` separately signals report-only evidence gaps. These remain out of Issues / Retries and do not create claim retries.
- No claim-capable workflow was dispatched for release testing. The next natural scheduled Primary remains the live acceptance check for the 37-account roster after FREAK1125's approved removal; a live 37/37 run has not yet been verified.

---

# Latest checkpoint — 12-Dec-2026 — Temporary Rewards pivot table

- Email 3 now uses one pivoted HTML table: one row per account, one column per stable campaign/reward identity, with the account name and masked Player ID shown once.
- Reward cells preserve portal state, bot-claim status, attribution, quantity/unit, and available tier/balance/threshold facts.
- The table remains horizontally scrollable on mobile with a fixed account column; it does not stack into one card per reward.
- Campaign dates/expiry and the freshest countdown remain in a separate shared **Campaign timing** section, once per campaign. Full observation timestamps/freshness stay in the reporting snapshot/audit. `Verification Unavailable` is not shown as a reward lifecycle result.
- PR #160's campaign-level timing behaviour is preserved. No claim execution, eligibility, retry/recovery, scheduler, roster, queue, or runtime-state logic changes.

---

# Latest checkpoint — 12-Dec-2026 — Mail 1 compact empty-state panels

- Mail 1's **Attention Needed** and **Confirmed Manual Claims** panels now use a single-line empty-state message when there are no entries, removing the unused table-row height in the two empty panels.
- When either panel contains records, its existing table is retained. The six executive KPI tiles, their values, and Mail 2/Mail 3 table layouts are unchanged.
- The change is presentation-only. It does not alter claim evidence, retry targets, attribution, scheduling, or reporting delivery cursors.
- Candidate branch: `fix/mail1-empty-panels-one-line-20261212`. Require full exact-head CI and inspect the generated Mail 1 HTML before merging into protected `prod`.

---

# Latest checkpoint — 12-Dec-2026 — Email readability refinements (PR #160)

## Temporary Rewards timing presentation

- The Temporary Rewards renderer now groups expiry/countdown information at the campaign level and shows it once per campaign in a shared Campaign timing section.
- Account/reward rows no longer repeat expiry or countdown. They retain campaign/reward identity, account and masked ID, portal state, bot-claim status, attribution, verified quantity/unit, and account observation freshness.
- For a campaign with different reward-specific expiry values, the shared timing section identifies those distinct values rather than assigning one account's expiry to every row.
- When countdown observations differ slightly by account scan time, the shared section uses the latest observed countdown for that campaign.
- The same render_temporary_rewards_email renderer feeds standalone Mail 3 and the Temporary Rewards section embedded in backup/recovery continuation emails. The change therefore applies to both routes.
- No claim, eligibility, retry, recovery, scheduler or runtime-state behaviour is changed.

## Existing PR #160 scope and release gate

- PR [#160 — Simplify recovery outcomes and PP Loyalty email](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/160) now also includes the Temporary Rewards timing consolidation.
- The existing Recovery Outcomes and PP/Loyalty compact-rendering changes remain in scope.
- Keep prod unchanged until the exact PR head passes the full regression suite and the generated Temporary Rewards HTML preview is inspected. After merge, the next eligible scheduled report is the live email acceptance check; the 12:05 report already sent will not be retroactively changed.

---

# Latest checkpoint — 11-Dec-2026 — New Year / Daily Snowflake reporting + Arcade Mail 1 (PR #155)

## Current code and release state

- Production baseline: `prod` SHA `f31fd95254bf2ebcade50e8a641f9698c781ecb3`.
- Feature branch: `feat/new-year-daily-snowflake-reporting-20261211`.
- PR: [#155 — Report Daily Snowflake under its confirmed New Year event cycle](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/155). Based on `prod`, currently OPEN / DRAFT / UNMERGED pending the approved release transition.
- Exact latest tested head: `256c07774fa23d83eb314809307b4214500ed379`.
- Exact-head GitHub Actions workflow **#1769 PASSED**: **814 Python tests + 39 Node report/policy tests**, including scheduler and immediate-recovery decision tests.
- The PR diff touches only `account_activity_report.py`, `reporting_email_streams.py`, focused tests and Temporary Rewards / event-discovery / reporting handover documentation. No claim engine, claim clicks, eligibility, retries, recovery, scheduler, workflow YAML, roster or runtime-state files were changed.
- No production deployment, claim-capable run, browser interaction, purchase or runtime-state mutation has occurred in this increment.

## Mail 1 — arcade-style executive dashboard

The compact dashboard remains six tiles and executive-only. Its visual treatment is now gaming-oriented rather than corporate: arcade-themed hero, 🏆 run state, and purposeful 🎮 / 🎁 / 🧰 / 💣 / ⭐ / 👾 category markers. The mobile two-column tile layout and existing colour distinction are retained.

- Tiles: **Accounts Processed**, **Daily**, **Store**, **PP**, **Loyalty**, **Temporary Events**.
- The Attention Needed area lists only exact targets from the outstanding bot retry/follow-up queue. General attention classifications and pending inspections stay in Mail 2 / Copy Report.
- Manual claims are displayed only when the portal/claim audit provides direct player/manual evidence. Actor-unknown portal claims and two-actor-model inferred `player` attributions are excluded.
- The Snowflake wallet block is removed from Mail 1. Direct wallet balances remain a separate observation in detail/Copy Report; they are not claims.
- No detailed reward ledgers or PP/Loyalty tables are added to Mail 1.

## Owner-confirmed New Year 2027 facts

- The owner confirmed that every account receives **1 Snowflake per daily Daily Snowflake grant** during the event. On 11-Dec-2026, the event was on day 8, so the **inferred** inclusive start date is **04-Dec-2026**.
- The owner confirmed that the **Daily Snowflake** free Store promotion and the corresponding card on the New Year event page share one underlying claim state: claiming on either surface updates the other.
- The existing generic Store free-promotion scanner already discovers and safely claims that Store card, and confirms the resulting portal Claimed state. No additional event-specific claim adapter is required for the daily grant.
- The event page and Market show additional products priced in Snowflakes and a paid premium pack. These are purchase choices. The bot must not buy or redeem them.
- The live Snowflake wallet balance remains a separate direct portal read. It must not be calculated from event day count, daily claim quantity, purchase history or balance deltas.

## Temporary Rewards implementation on PR #155

- The reporting normalizer links only the exact Daily Snowflake card when a completed Store promotion scan and an authenticated New Year context have matching dynamic route/name years (for example `new-year-2027` + `New Year 2027`).
- The reward is represented **once** under Temporary Rewards, not duplicated under Promotions and the event stream. Unrelated free Store promotions remain unlinked.
- The cycle key is year-specific. A future `new-year-2028` creates a separate event instance and does not inherit 2027 start dates or the 2027 Daily Snowflake cross-surface linkage. Future linkage needs fresh evidence.
- The report records the confirmed daily award as 1 Snowflake and carries each account's observed portal countdown. A countdown-derived end timestamp is explicitly labelled **approximate** and **hour-level precision**; it is not an exact provider end timestamp.
- An hour-rounded `0d 0h` countdown is treated as **Ending soon**, not proof of **Ended**. Definitive closure requires explicit end evidence.
- If event context becomes unavailable/ambiguous, the existing event is marked **Verification unavailable** and stale countdown/end estimates are cleared. A partial Store promotion scan is not a complete event inventory; it cannot prove **No active events**.
- This is a narrow owner-confirmed reporting association, not generalized event catalogue discovery or a new event claim path. New Year Market purchases remain manual.

## Exact-head tests and release gate

- Workflow [#1769](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48767378947) passed on head `256c07774fa23d83eb314809307b4214500ed379`: **814 Python + 39 Node tests**; scheduler and immediate-recovery decision tests passed.
- Test coverage includes: arcade Mail 1 labels; direct-only manual attribution; exclusion of inferred/unknown claims; only exact queued retry targets in Attention Needed; no Snowflake Wallet in Mail 1; New Year 2027 Daily Snowflake linkage; no duplicate promotion/event snapshot; New Year 2028 cycle isolation; unrelated promotions remaining unlinked; 1 Snowflake award; inferred 04-Dec-2026 start date; countdown-derived approximate end; no countdown-only delta mail; and rounded `0d 0h` not being treated as definitive event end.
- The production base has not moved: PR #155 is 54 commits ahead and 0 behind `prod`; the eight changed files are limited to the reporting model, renderer, tests and documentation.
- Next: mark PR ready, squash-merge the exact tested head to `prod`, verify post-merge production CI, then allow the existing external 18:05 cron-job.org job to dispatch slot 2 against `ref: prod`. No manual claim-capable dispatch will be used for this validation.
- The external 18:05 scheduler is documented as a cron-job.org job. Its live dashboard/history is outside this GitHub connection; verify today's actual workflow run appears after the slot time. The previous 10-Dec 18:05 slot was run #4015.

---

# Three-stream reporting handover

## Latest checkpoint — 10-Dec-2026 18:24 IST — PR #151 deployed; post-merge CI green; live acceptance pending

### Production release refs
- Protected production branch `prod` is at `f4045bcaf22248ce218e1a96c14dc5d10d131aa4`.
- PR [#151 — executive dashboard and consolidated backup continuation](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/151) was squash-merged at **18:19:16 IST**. The merge is on `prod`; PR #151 is closed/merged.
- Exact-head PR CI #1706 passed **807 Python + 39 Node tests**. Post-merge Production CI #1707 passed **807 Python + 39 Node tests, zero failures** on the exact merge SHA `f4045bcaf22248ce218e1a96c14dc5d10d131aa4`.
- PR #151 was reporting-only. No workflow YAML, claim/browser interaction, retry eligibility, recovery dispatch, Progression queue execution, scheduler, roster, claim history or runtime-state file was changed.

### Deployed reporting contract
- **Mail 1:** colourful executive dashboard only; account coverage, Daily/Store/PP/Loyalty/Temporary counts, Attention Needed with account/reward, manual/portal claim observations with masked IDs and evidence-based attribution, and Snowflake wallet total/coverage. Detailed reward ledgers and Progression/Loyalty tables are excluded.
- **Mail 2:** combined Progression + Loyalty detail in the existing three-column, row-per-account table (Account | Progression | Loyalty). The Progression cell retains the concise status, Grenade balance, daily minimum, next milestone and remaining Grenades; the Loyalty cell retains its human-readable outcome and observed LP balance. A shared programme countdown is shown once when the account observations agree. Inspection-attempt/safe-slot/repeated-outcome diagnostics, observation timestamps and popup/safety explanations, plus Loyalty tier ladders and per-tier thresholds, remain in the internal audit and are not email fields.
- **Mail 3:** one consolidated Temporary Rewards/campaign detail chain when a reportable payload exists.
- Morning Primary only requests the mobile PNG attachment; secondary emails and backup continuations do not. The mobile image is not duplicated in the email body.
- Afternoon/evening full-roster backups send one change-only continuation combining Daily/Store activity, PP/Loyalty, Temporary Rewards and comparable balance deltas. A no-change run sends one short confirmation.
- Recovery-only runs append an **Immediate Recovery Outcomes** section to the same continuation. Its Account and Saved Target(s) columns stay unchanged; the Recovery outcome column contains only the bold status label (for example, **Inspection recorded** or **Deferred / held**). If the recovery run also changes PP/Loyalty data, the relevant compact PP/Loyalty delta table is appended to that same continuation; it is not sent as a separate Mail 2 on backup/recovery runs. Morning Primary sends the standalone Mail 2.
- Delivery cursors and comparison baselines advance only after the corresponding SMTP send succeeds; primary and backup same-run reruns are guarded against duplicate delivery.
- First/1st Purchaser Pack is excluded from promotion summaries, activity counts, attention/follow-ups and Temporary Rewards snapshots, including event reward arrays.
- Synthetic generated HTML previews were emitted from CI fake-send tests and inspected for Mail 1, Mail 2, Mail 3, backup continuation and no-change confirmation. Mail 1 preview includes both actor-unknown and player-attributed (inferred) claim rows; backup preview shows an explicit actor-unknown portal-claim transition. These are synthetic one-account fixtures, not live production email delivery.

### First post-release scheduled run — old revision
- The scheduled 18:05 run [#4015](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48547120400) completed successfully at **18:20:31 IST** on the pre-deployment SHA `bcc5a7f60c8f2e60c3c0eb8600e6978d22529a21`. It started before PR #151 merged and therefore does **not** validate the new reporting code.
- Coverage: **37/37 accounts processed**, 0 claims, 0 actual failures, 0 partial results, 0 unconfirmed claims, 0 login failures and 0 retry candidates. Standard Daily/Store rewards were already claimed/on cooldown (185 cooldown observations); Daily Snowflake was portal-claimed for all 37; 7 First Purchaser Pack unavailable observations were recorded.
- The portal audit contained **26 pre-existing claims**: 14 Loyalty and 12 Progression. Command Centre and Progression/Loyalty emails were sent; failed streams = 0. No Temporary Rewards detail stream was eligible. The report activity comparison recorded 2 reward changes and 0 balance changes.
- Artifact [cs-hub-run-report-48547120400](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48547120400/artifacts/16407606642) contains the run summary, Command Centre HTML, Progression/Loyalty HTML and full Copy Report. No mobile PNG is expected on this evening run.
- Progression diagnostics are **not complete inventory evidence**: 36 accounts had diagnostics, 0 completed rail scans, and both completeness and delivery status remain unestablished. One empty-scan deferred item remains. This run does not satisfy Issue #27's month-end closeout requirement.

### Cross-PR and Issue #27 reconciliation
- PR #141 remains open on an older base (`649e1be`). PR #151 now displays historical/player-attributed and current actor-unknown claims in Mail 1, and actor-unknown Daily/Store transitions in backup continuation deltas. Do not merge the stale #141 branch separately; leave it open until the owner confirms its historical-claim requirement is fully replaced in the new primary + backup presentation.
- PR #147 is **closed unmerged as superseded**. Its PR #146 incident and PR #148 production checkpoint facts are incorporated above; no code change was discarded.
- Issue [#27](https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27) remains open. Its month-end closeout is separate from PR #151: inspect the full available Progression chain and every Loyalty tier for every configured account; claim only currently claimable rewards; verify each same-card/portal Delivered confirmation; require no remaining claimable rewards and fresh month-end evidence before marking COMPLETE. Locked/unreached rewards are not failures.
- PR #73 is **closed unmerged as superseded**. Its 36-account assumption, Grenade-threshold-derived completion rules and missing Loyalty inventory/confirmation do not meet Issue #27. Any replacement month-end evaluator must be designed against current `prod` and fresh evidence. PR #151 does not implement this evaluator or claim-confirmation workflow.

### Live acceptance gates
- PR #151 is deployed and post-merge CI is green. The next natural eligible run is the first live execution of the new reporting implementation.
- Verify actual Mail 1/2/3 delivery where payloads exist, mobile PNG generation and attachment on the next morning Primary, Copy Report artifact/link, successful-send-only cursor advancement, backup change-only behaviour, same-run idempotency and runtime-state persistence.
- Do not manually dispatch, rerun or replay a claim-capable workflow to test reporting. Keep the bot in **live acceptance pending**; do not declare Monitoring mode until those operational checks pass.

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
