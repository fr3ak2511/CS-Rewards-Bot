# CS Rewards Bot — Reward Claims & Email Notifications Checkpoint

**Checkpoint date:** 13-Dec-2026 (IST)  
**Repository:** \`fr3ak2511/CS-Rewards-Bot\`  
**Production branch:** \`prod\`  
**Project ledger:** [Issue #27](https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27)  
**Latest previous full handover reviewed:** v75, 12-Dec-2026 20:40 IST  
**Scope:** reward-claim operations, reporting, email streams, and Issue #27 closeout requirements. This checkpoint excludes unrelated workstreams.

> This is the current working checkpoint. Older handovers and earlier Issue #27 body snapshots are historical context; use this document for the state recorded below. Do not infer a claim, a missed reward, a complete inventory, or a successful cycle closeout unless the evidence stated here supports it.

---

## 1. Current production and roster state

- Reporting code baseline: PR [#172](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/172), merged to `prod` on 13-Dec-2026 at 18:19 IST (squash commit `86f8ce766a08a91d6c0bb39dcc7a6c2243c399eb`). This remains the deployed reporting implementation before the open PR #178 changes.
- Latest roster change: owner-approved PR [#176](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/176) removed only `FREAK1125,true` from `players.csv`; no other roster row or flag changed.
- Current `players.csv` on `prod`: **37 data rows and 37 unique Player IDs**; `FREAK1125` is absent. The corresponding Supabase portal member remains suspended and its audit history is preserved.
- PR #176 exact-head Reward regression workflow [#1992](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49139009129) passed. Documentation-only PR #177 exact-head workflow [#1993](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49139288391) passed before merge. PR #177 was merged as documentation-only squash commit `7616513e4732c2fa14faf9f3b37b874c8a510540`.
- Current `prod` HEAD after the documentation-only merge is `7616513e4732c2fa14faf9f3b37b874c8a510540`; the executable reporting/claim code remains the PR #176 production baseline.
- **Roster acceptance boundary:** the latest full operational Primary reviewed below predates the FREAK1125 removal. Do not claim the current 37-ID roster has passed live 37/37 acceptance until the next natural scheduled Primary verifies it.

## 2. Latest live full-roster run reviewed

**Primary Run #4029** — [GitHub Actions run](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49043683905)  
**Run artifact:** [cs-hub-run-report-49043683905](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49043683905/artifacts/16646944323)  
**Production SHA used:** \`5034d1897fda74eb777f4374b802dcbef9c402a4\`  
**Run time:** 13-Dec-2026, 05:35:46–06:04:40 IST  
**Configured roster at run time:** 37; **processed:** 37/37  
**Result:** 35 Success, 2 Partial; zero login failures, zero hard failures, zero actual claim failures, zero unconfirmed claims, and zero saved retry candidates. The runtime-state commit and report-artifact upload steps both succeeded.

### Claim totals

| Category | Confirmed claims made in this run |
|---|---:|
| Daily | 37 |
| Standard Store rewards | 109 |
| Daily Snowflake free promotion | 35 |
| Progression | 1 |
| Loyalty | 0 |
| Separate event-page reward claims | 0 |
| **Total** | **182** |

Important distinctions:

- Mail 1 showed **Daily 37/37** and **Store 111/111** as current-reset portal-confirmed coverage. The Store fraction is coverage of the three regular Store slots per account; it is not a statement that 111 Store clicks occurred in this run. The run summary records 109 standard Store claims made in this run.
- The **Temporary Events 35** tile and Mail 3 rows are the owner-confirmed New Year 2027 **Daily Snowflake** free grant, surfaced through the existing Store promotion claim path. Each confirmed grant is one Snowflake. It is not a second claim from the event page.
- The event page / New Year Market purchase options are not free claims. The bot must not purchase or redeem Market products.
- The run's portal audit contained 28 pre-existing claims (19 Progression, 9 Loyalty). These were classified as pre-existing/player-attributed because no matching bot claim or attempt existed in the relevant category ledger. That is an attribution inference, not direct proof of a manual action. These are historical PP/Loyalty records, not current-run Daily/Store/Temporary already-claimed observations, so they remain excluded from Mail 1 Manual Claims.

### Partial and observation outcomes

The two Partial account results are inspection limitations, not confirmed failed reward claims:

- **FREAKv20 (…D7E6):** Daily, all three standard Store rewards, and Daily Snowflake were confirmed. A promotional discount dialog had an unidentified fullscreen overlay with no unambiguous safe close target. The popup guard failed closed; Loyalty inspection was blocked and the Progression recheck was deferred. No unsafe dismissal or click-through was attempted.
- **VaR88 (…AF81):** Daily, all three standard Store rewards, and Daily Snowflake were confirmed. The Loyalty page produced no tier cards. Its queued Progression inspection had already consumed the eligible slot / reached the attempt cap, so no new Progression click was attempted. The account remains a manual-inspection / deferred-evidence case, not a confirmed missed reward.

**Progression queue:** 7 inspections remained pending at the end of the run: 5 popup/overlay-blocked and 2 with no visible claimable card. These are inspection obligations, not confirmed claim failures. The run diagnostic captured 36/37 accounts, but only 1/37 completed a rail scan; authoritative inventory and delivery completeness remain unestablished. One Progression claim was made in the run.

**Grenade validation:** 36 accounts were observed and all 36 passed the daily minimum check; one account was not checked in this run. Grenade balance is supporting evidence, not proof that a milestone reward was delivered.

**Loyalty audit:** the run recorded 315 tier observations, with status totals of 10 Delivered, 237 Locked and 68 No Visible Action. It reported 68 unresolved tier states across 34 accounts and two accounts without usable Loyalty tier-page evidence. **Zero accounts had a complete nine-tier inventory established.** The visible-card snapshot is not proof of complete carousel traversal; No Visible Action is not Locked or Claimed.

**Daily Snowflake observation boundary:** 35 accounts had a Daily Snowflake claim record, all 35 confirmed this run. No Daily Snowflake observation was recorded for suffixes …F932 and …A8F7. The 35 observed offer records lacked stable campaign/reward/URL identity. The audit therefore leaves cross-account missing-offer inference uncertain: absence is not classified as a missed claim, manual claim, or successful pre-existing claim.

The overall report observation audit was \`ATTENTION_REQUIRED\` because evidence coverage was incomplete. Its five follow-up items were explicitly \`report_only\`; they did not become reward retry targets.

---

## 3. Email notifications — current deployed contract and live acceptance

Run #4029 is the first live acceptance run reviewed here after the reporting corrections through PR #164. Its logs and artifact show that all three email streams were sent successfully, with no failed streams.

### Mail 1 — arcade executive dashboard

- Six compact tiles: Accounts Processed, Daily, Store, PP, Loyalty, Temporary Events.
- Run #4029 values: **37/37, 37/37, 111/111, 1, 0, 35** respectively.
- The mobile \`CS-Hub-Mobile-Report.png\` was generated and attached to Mail 1.
- **As actually sent on #4029 (before PR #171): Attention Needed 0; Confirmed Manual Claims 0.** This missed the two missing current-run New Year / Daily Snowflake observations described below. Generic `report_only` audit rows were correctly excluded, but the event-specific cohort gaps were not surfaced in Mail 1.
- **PR #171 correction is now merged to `prod`:** the Temporary Events tile uses observed current-run coverage, so the #4029 evidence maps to **35/37** rather than the claim-only count 35. The two unobserved accounts (…F932 and …A8F7) are listed in **Attention Needed** with status unverified. They are not labelled missed, manually claimed, or retryable.
- **Owner-confirmed reward-cycle rule (13-Dec):** Manual Claims is a newly claimed activity list, not "everything the bot did not claim today". Daily and the three standard Store rewards use the current reset cycle: a new cycle with portal Claimed and no same-cycle bot confirmation, or a prior-run Available/Claimable → current Claimed transition, can be listed as Manual. A reward already observed Claimed in the same cycle is not repeated. If still Available/Claimable and not bot-confirmed, it remains Attention Needed.
- **PP / Loyalty / Temporary eligibility rule:** track the exact milestone, tier or event-reward identity and its cycle. A prior bot-confirmed reward remains bot-confirmed; it never becomes Manual just because the bot did not claim it again in the current run. Manual requires that exact reward to become eligible after the immediately prior observed run and then appear Claimed/Delivered without a matching bot confirmation. Claimable remains Attention Needed. Locked/below-threshold is Not Yet Eligible. Unavailable, missing or incomplete observations are verification gaps, not claims.
- **Actor language:** the portal does not identify the human actor. "Manual" is an operational inference from the exact eligibility transition plus the absence of a same-cycle bot confirmation; it is not a portal audit assertion.
- **Progression limitation:** the activity report currently lacks a complete, stable per-milestone inventory for every account. Account-level grenade totals or claim counts cannot justify individual PP Manual/Attention classifications. Until authoritative card identity and full rail coverage exist, report the inventory gap rather than inventing per-milestone outcomes.
- Genuine saved-target bot follow-ups remain in Attention Needed. The existing generic `report_only` exclusion remains in place; only the exact owner-confirmed shared New Year event/reward identity is used to surface Temporary Reward coverage gaps.
- Mail 1 remains the six-tile executive dashboard. No detailed PP/Loyalty or reward-ledger tables were added.

The generated image says **RUN CLEARED** even though the underlying run summary has two Partial account results caused by incomplete inspections. The claims themselves had zero actual failures and zero unconfirmed claims. This distinction is recorded for an owner decision; do not silently change the badge semantics.

### Mail 2 — Progression + Loyalty detail

- One combined account-level Progression/Loyalty detail stream.
- Keeps concise Progression facts (status, Grenade balance, daily minimum, next milestone and remaining) and the human-readable Loyalty outcome / observed LP balance.
- Shared programme countdown is shown once in the heading when observations agree.
- Inspection-attempt diagnostics, safety explanations, per-tier ladders and repetitive countdown-only account deltas stay out of the email and remain in audit evidence.
- Run #4029 sent Mail 2 with **9 accounts changed** since the prior successfully delivered PP/Loyalty stream.

### Mail 3 — Temporary Rewards / Events

- One consolidated, pivoted account table: one row per account and one column per stable campaign/reward identity.
- Campaign timing/expiry/countdown appears once in a shared Campaign timing block per campaign, not repeated in account cells.
- Run #4029 sent 35 Daily Snowflake rows under **New Year 2027**, with one Snowflake per confirmed grant. The report showed the event start as 04-Dec-2026, inferred from the owner-confirmed fact that 11-Dec was event day 8. No exact end time should be inferred from a missing/ambiguous countdown.
- The Store Daily Snowflake card and New Year event-page card share one underlying claim state, per owner confirmation. The report represents this once, not as duplicate Store and event claims.
- Mail 2 and Mail 3 remain under the owner's review. PR #171 changed neither stream's rendering, tables, comparisons, contents or delivery cursors; no further Mail 2 / Mail 3 edits are authorized until the owner confirms the requested changes.

### Backup and recovery notifications

- Afternoon/evening full-roster backups send one change-only continuation, not a second Mail 1 dashboard.
- Daily/Store deltas and directly observed balance changes are retained. PP/Loyalty and Temporary Rewards are not duplicated in the continuation when their dedicated detail streams own those changes.
- Recovery outcomes, PP/Loyalty deltas and Temporary Rewards deltas are combined into that same continuation when present.
- A no-change backup sends one short confirmation.
- Delivery baselines/cursors advance only after the relevant SMTP send succeeds; same-run reruns are guarded against duplicate stream delivery.
- Accepted delivery limitation: SMTP can accept a message and the process can fail before its cursor is persisted, which can cause a duplicate on a later run. This is not exactly-once delivery; a durable transactional outbox is separate work.

---

## 4. Reporting changes already in production

The following merged changes are part of the current production reporting line:

- **PR #155:** arcade Mail 1, evidence-based manual attribution, New Year 2027 / Daily Snowflake reporting association.
- **PR #156:** Immediate Recovery Outcomes in continuation mail and Daily/Store coverage fractions.
- **PR #157:** backup category de-duplication and mobile presentation for detail/continuation emails.
- **PR #158:** report-only observation-gap audit, exact roster-scope checks, and uncertainty for unstable offer identities / incomplete Loyalty and Progression evidence.
- **PR #153:** read-only Claimed/Locked monthly evidence evaluators and closeout specification; foundation only, not an end-to-end closeout runner.
- **PR #160:** compact Recovery Outcomes and PP/Loyalty email content; campaign timing consolidated once per Temporary Rewards campaign.
- **PR #161:** single-line empty states for Mail 1 Attention Needed and Confirmed Manual Claims panels.
- **PR #162:** current-production pivoted Mail 3 table, one row per account.
- **PR #163:** \`report_only\` observation gaps excluded from Mail 1's red operational panel; countdown-only Loyalty movement no longer creates Mail 2 account deltas.
- **PR #164:** Copy Report separates Loyalty Verification Incomplete from operational Action Required; full-claim efficiency is N/A when there are no eligible claim targets.
- **PR #171:** Mail 1 Temporary Events coverage fraction, per-account Attention Needed for the two unobserved New Year / Daily Snowflake records, and current-run Manual Claims classification with historical/carry-forward exclusion. Merged 13-Dec-2026 at `b8a86044dcf0c096f25438d2f0fcb9d0cafc0cd6`.
  - Exact PR-head workflow [#1924 / 49081122388](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49081122388): **874 Python tests passed + 39/39 Node tests passed**.
  - Post-merge Production workflow [#1925 / 49081277804](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49081277804): **success — 874 Python tests + 39/39 Node tests, zero failures**.
  - The CI-generated exact-case Mail 1 preview for a 37-account roster showed **Temporary Events 35/37**, **Attention Needed 2**, **Confirmed Manual Claims 0**. Both missing accounts were masked and labelled status unverified, with no claim/retry inference.

These are reporting/presentation or evidence-validation changes. They do not authorize broad claims, retries, new purchases, queue bypasses or unreviewed changes to the normal scheduler.

---

## 5. Issue #27 — owner-approved cycle-end safety nets

The 11-Dec owner clarification in [Issue #27 comment #7626302631](https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7626302631) supersedes the earlier single PP/Loyalty framing. The requirement is three separate closeout email streams, independent of normal daily claiming and routine Mail 1/2/3.

### A. Calendar-month closeout — Progression + Daily + Store

- Run on the final calendar day of each month, before the Progression reset.
- Independently inspect the complete available Progression chain for every configured account.
- Claim only a reward actually marked Claimable; verify Delivered on that exact same reward card.
- Preserve genuinely Locked/unreached rewards as Locked with evidence; they are not failures.
- Reconcile every Daily reset and the expected three regular Store reward slots for every account across the whole calendar month, including the final day's opportunity.
- A durable per-account/per-reset evidence ledger is required. The current latest-cycle-only \`daily_cycle_email_summary\` and last-claim fields in \`claim_history.json\` cannot reconstruct every historical day. Never infer historical success from today's portal state.

### B. Loyalty cycle closeout — separate email

- Trigger from the actual Loyalty cycle end shown by the portal, not the calendar month.
- Inspect all nine known tiers for every configured account: Iron, Bronze, Silver, Gold, Platinum, Diamond, Master, Challenger and Grand Master.
- Require full carousel start/end traversal, stable repeated inventory and explicit tier identity/threshold evidence.
- Claim only a uniquely identified enabled Claim/Free target; re-read the same tier and require explicit Delivered confirmation.
- Cooldown may resolve to Locked only with verified active-lock evidence and a valid timestamp/unlock condition. No Visible Action, Unknown, missing tiers, ambiguous state or stale evidence remains unresolved.

### C. Temporary Event closeout — separate email

- Run a final inventory/claimability sweep before each active event's actual end/expiry.
- Show account coverage, expected inventory, confirmed, eligible/missed, locked and unresolved outcomes.
- Do not assume a generic active-event catalogue from the old Halloween configuration.
- Existing \`event_closeout.py\` is a **one-off Halloween 2026** implementation, not a generic New Year or future-event closeout service. It must not be presented as a generic event solution.

### Completion gate for each closeout

- \`COMPLETE\` only with exact full-roster coverage, complete authoritative inventory, fresh evidence on the correct closeout date/cycle, every item resolved to Claimed or evidence-backed Locked, every attempted claim confirmed on the same reward, and zero unresolved/claimable items.
- Any missing account, partial inventory, stale/ambiguous/blocked observation, unsupported cooldown, remaining Claimable reward or unconfirmed attempt means \`ATTENTION_REQUIRED\`.
- A click is not confirmation. A balance threshold is not delivery proof. A missing button is not proof of Locked or Claimed.

---

## 6. Engineering state and next work

### What exists

- The normal daily claimer, card-bound safe claim paths and same-card confirmation rules remain in place.
- Progression's deferred-inspection queue is separate from claim history, failed IDs and normal retry candidates. It has per-reset/run-label attempt caps and preserves blocked/partial inspection obligations.
- \`progression_monthly_verification.py\` and \`loyalty_monthly_verification.py\` are pure read-only evaluators. They validate evidence supplied to them; they do not create that evidence, drive Selenium, or run claims.
- \`loyalty_rewards.py\` currently captures visible \`[data-slider-item-id]\` cards. It does not establish the actual carousel root, both horizontal boundaries or a complete stable nine-tier traversal.
- \`event_closeout.py\` is scoped to Halloween 2026 only.

### Still required — do not call the closeout feature complete

1. **First:** let the next natural production Primary run use the 38-account roster. Verify 38/38 processing, claims, failures/partials, all applicable email deliveries, Mail 1 PNG, artifacts and runtime-state persistence. Do not manually dispatch a claim-capable workflow just to test formatting.
2. **Progression inventory:** establish authoritative complete inventory for every account. The 13-Dec run's 1/37 complete rail scans and incomplete diagnostic coverage do not satisfy this. Preserve all fail-closed completeness gates.
3. **Loyalty inventory:** perform read-only live DOM reconnaissance to identify the actual horizontal rail/scroll mechanism, then implement and test two-pass nine-tier traversal. Do not guess selectors or copy Progression selectors without live evidence.
4. **Daily/Store monthly ledger:** design durable per-account/per-reset evidence for the full calendar month without changing ordinary claim decisions.
5. **Separate closeout coordinators/emails:** build the PP + Daily + Store, Loyalty, and Temporary Event closeout flows separately; add triggers only after their collectors, validators, exact-target claim tests and safety reviews pass.
6. **Mail 1 status semantics:** obtain owner direction on whether the hero should say RUN CLEARED when a run has no failed/unconfirmed claims but still contains Partial inspection results. No wording change is made by this checkpoint.

### Safety / change boundary

The checkpoint file is documentation/evidence reconciliation. The separately reviewed PR #171 changed only `reporting_email_streams.py` and its tests, and is now merged. It did not dispatch a claim-capable workflow or alter claim execution, eligibility, retry/recovery, queue policy, scheduling, roster, claim history, runtime-state or Mail 2/Mail 3. The next natural Primary run is the live Mail 1 acceptance point; the already-sent #4029 emails are not retroactively resent.

---

## 7. Primary source links

- [Issue #27 — project ledger](https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27)
- [Issue #27 — 11-Dec owner cycle-end clarification](https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7626302631)
- [Primary Run #4029](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49043683905)
- [Run #4029 artifact](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49043683905/artifacts/16646944323)
- [PR #169 — current 38-account roster addition](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/169)
- [PR #153 — month-end evidence-validation foundation](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/153)
- [PR #155 — New Year / Daily Snowflake reporting](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/155)
- [PR #158 — observation-gap evidence audit](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/158)
- [PR #160 — compact recovery, PP/Loyalty and campaign timing](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/160)
- [PR #162 — Temporary Rewards pivot table](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/162)
- [PR #163 — Mail 1 / Mail 2 noise correction](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/163)
- [PR #164 — Copy Report verification classification / efficiency](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/164)
- [PR #171 — Mail 1 Temporary Rewards coverage and current-run Manual Claims](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/171)
- [PR #171 post-merge regression run #1925](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49081277804)
- [PR #172 — reward-cycle reporting classification (merged to prod; PR and post-merge push CI passed)](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/172)
- [Three-stream reporting handover](https://github.com/fr3ak2511/CS-Rewards-Bot/blob/prod/docs/three-stream-reporting-handover.md)
- [Month-end closeout foundation](https://github.com/fr3ak2511/CS-Rewards-Bot/blob/prod/docs/month-end-closeout-foundation.md)
- [Loyalty carousel DOM inspection](https://github.com/fr3ak2511/CS-Rewards-Bot/blob/prod/docs/loyalty-carousel-dom-inspection-20261210.md)


---

## 8. Reward-cycle reporting redesign — PR #172 (13-Dec-2026)

**PR:** [#172](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/172)  
**Branch:** `fix/reporting-reward-cycle-classification` → `prod`  
**State at checkpoint:** PR #172 merged to `prod` on 13-Dec-2026 at 18:19 IST. Reporting release squash commit: `86f8ce766a08a91d6c0bb39dcc7a6c2243c399eb`; `prod` was verified identical immediately after merge. Later handover-only documentation PRs (including #173 and #174) updated this checkpoint file without changing reporting code. Post-merge production push regression [#1987 / 49111572994](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49111572994) passed.

### Agreed classification model

The classification is based on four separate facts: reward eligibility, cycle identity, bot confirmation history, and the current portal observation. No email is permitted to infer one of these facts from another.

- **Bot Claimed:** bot action and same-reward portal confirmation in this run, or an authoritative prior bot confirmation for the same reward and cycle.
- **Manual:** the exact reward became eligible after the immediately prior observed run (or the daily reward cycle reset) and the portal now shows Claimed/Delivered without a matching bot confirmation.
- **Attention Needed:** the exact eligible reward remains Available/Claimable and has no bot confirmation.
- **Not Yet Eligible:** locked or below its PP/LP/event threshold.
- **Verification Required / Not Observed:** missing, unavailable, incomplete, stale or inconclusive evidence. This must not be treated as zero, claimed, manually claimed or available.

### Changes in PR #172

- Mail 1 daily and standard Store Manual rows now use daily-cycle and previous-observation transitions; already-claimed rows are not repeated every run. Current Available rows remain Attention Needed.
- Mail 1 temporary rewards now require newly eligible → Claimed/Delivered evidence for Manual. Unavailable is no longer used as a claim state.
- Loyalty profile reporting retains stable tier identity and marks bot-confirmed tiers from the same-cycle Loyalty claim ledger. Mail 1 uses the immediate prior observed Loyalty profile and LP threshold crossing to classify newly unlocked Delivered tiers; Claimable tiers are Attention Needed.
- Temporary Rewards comparison normalises equivalent terminal claim labels, preserving same-cycle Bot attribution when a later portal read says Claimed/Delivered. The owner-confirmed Daily Snowflake uses the current daily reset as its cycle so the next day's reward is not confused with yesterday's claim.
- Backup reporting uses the same outcome vocabulary and cycle comparisons. Its snapshot schema is now version 2, intentionally requiring one new baseline rather than comparing old schema-1 rows with the new classification rules.
- Grenade balance merge now accepts fresh source data when the source supplies an explicit Fresh classification or source observation date, without requiring an `observed_at` key that may be absent. Carried-forward Grenade data is not refreshed as though it were new.
- Attention rows are deduplicated by account + reward label.

### Explicitly not claimed as solved

Progression reporting still lacks a complete stable per-card inventory. PR #172 does not infer PP Manual/Attention outcomes from the account-level claim counter or grenade total. Full PP milestone-level classification requires authoritative card identity, current eligibility evidence and a complete rail scan. Historical PP claims remain in their existing ledger; this PR does not pretend that ledger supplies a complete current inventory.

### Validation / deployment boundary

- Added regression tests for Daily/Store transitions, repeat suppression, Temporary unavailable vs newly eligible, Loyalty tier unlocks, same-cycle Bot claim preservation and Daily Snowflake reset.
- Exact code-tested head `d24e22283ec028ada67eee341ebbb510c9ae9bdd`: push run [#1984](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49110541399) and PR run [#1985](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49110544898) passed **891 Python tests + 39/39 Node scheduler/immediate-recovery tests**.
- Final PR head `943765a9b06cbb00d9f5b01ad64d84a12fa191e9` added only the handover update; exact-head PR workflow [#1986](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49110718581) passed the complete suite: **891 Python tests + 39/39 Node tests**.
- Post-merge `prod` squash commit `86f8ce766a08a91d6c0bb39dcc7a6c2243c399eb` passed production push workflow [#1987](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49111572994): **891 Python tests + 39/39 Node tests; zero failures**.
- Mail 1 regression acceptance asserts **6 Bot Claimed / 3 Issues & Retries / 1 Manual Claim**, covering Daily, Store, PP, Loyalty, Promotion and Temporary Event; it also tests deduplication and newly eligible Manual classification. Separate tests guard PP/Loyalty aggregate counts without stable reward identities.
- The CI workflow does not upload the synthetic HTML preview as a downloadable artifact. Its output is covered by passing acceptance tests; it is not a live email. The next scheduled Primary run remains the live operational acceptance point.
- This PR was reporting/classification-only. No claim-capable workflow, retry/recovery dispatch, scheduler change, runtime-state write, claim-history write, Progression queue mutation or roster change was performed.


---

## 9. Mail 1 three-list acceptance — 13-Dec-2026

**Owner-confirmed Mail 1 contract:** the executive email contains three separate, account-level lists in this order: **Bot Claimed**, **Issues / Retries**, and **Manual Claims**. The Manual Claims list is retained; it is not replaced by totals or moved to Mail 2/3.

### Bot Claimed

- Lists the player, masked ID and exact reward name for claims confirmed by the portal after a bot action in the current run.
- Daily requires the current-run \`claimed_by_bot\` state and positive confirmed count.
- Standard Store requires the exact item state \`new_claim_confirmed\` and its item index in the current-run confirmed indices.
- Progression requires the exact target card to transition to portal-confirmed Delivered; the card signature/text is carried to reporting from the guarded claim path.
- Loyalty requires the exact tier to transition to Delivered in the current run; the tier key/name and same-tier verification are carried from the Loyalty claim result. The master-reporting sanitizer preserves \`identity_unique\` so the downstream Manual classifier does not turn valid unique tier identities into ambiguous rows.
- Free promotions and Temporary/Configured Event rewards require current-run \`claimed_this_run\` portal evidence. Duplicate Store/Event representations of the same event/reward are deduplicated. First Purchaser Pack remains excluded.
- Previous-run claims, same-cycle bot claims merely observed again as Delivered/Claimed, cooldowns, clicks without confirmation, and aggregate counters alone are not included.
- **PP/Loyalty identity gap guard:** an aggregate PP or Loyalty claim count is not enough to name a reward. Every Bot Claimed PP row requires a nonempty exact card signature; every Bot Claimed Loyalty row requires the exact cycle key, tier key and tier name with same-tier Delivered verification. If the counts exceed identifiable confirmed cards/tiers, or identities are ambiguous/missing, those counts are excluded from Bot Claimed and appear in Issues / Retries as a verification gap. No generic "additional reward" row is invented.

### Issues / Retries

- Keeps actionable Available/Claimable items, failed or unconfirmed targets, blocked/action-required states and saved retry targets visible with player and reward context.
- Missing, unavailable, stale, partial or inconclusive observations remain verification/observation gaps. They are not silently counted as claims or Manual.
- PP/Loyalty identity gaps (including aggregate count without stable reward identity) appear here rather than being misrepresented as a named Bot Claimed reward.
- Report-only inventory diagnostics stay out of the operational retry panel; they must not create or mutate retry targets.

### Manual Claims

- Keeps the existing account/reward/evidence table in Mail 1.
- A reward is Manual only when the exact reward became newly eligible after the immediately previous comparable observation (or a supported daily-reset cycle transition), is now portal-Claimed/Delivered, and has no matching bot confirmation for that reward/cycle.
- The report's Manual label is an evidence-based actor-unknown classification. The portal does not identify which human clicked.
- Progression Manual outcomes are deliberately **not inferred** from Grenade balance, aggregate claim counters or incomplete card scans. A PP Manual row requires exact stable card identity plus evidence of the prior eligible state and the current same-card Delivered state. Until that evidence exists, no PP Manual attribution is invented.

### Acceptance preview and validation

- Added an acceptance fixture that renders all three Mail 1 sections together: six current-run bot-confirmed rewards across Daily, Store, PP, Loyalty, Promotion and Temporary Event; three separate issue/retry rows; and one newly eligible Manual Store reward.
- The fixture confirms that the same Winter Event reward appearing in both Temporary/Event evidence paths is counted once, and that the pre-existing Available Gold Daily → Claimed transition is Manual rather than Bot Claimed.
- Added a second regression fixture proving that aggregate PP/Loyalty counts with missing stable card/tier identity are omitted from Bot Claimed and reported under Issues / Retries.
- Added a data-path regression proving that the master-reporting Loyalty payload preserves \`identity_unique\`, the stable tier identity and same-run Delivered confirmation into the account-activity profile.
- The generated CI HTML preview is named \`email_1_bot_claimed_issues_manual_acceptance\`; it is a synthetic acceptance fixture, not a sent email.
- Exact code-tested branch head: \`d24e22283ec028ada67eee341ebbb510c9ae9bdd\`.
- Push regression run [#1984](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49110541399) and PR regression run [#1985](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49110544898) passed: **891 Python tests + 39/39 Node scheduler/immediate-recovery tests**.

### Release boundary

PR #172 was merged to `prod` on 13-Dec-2026 at 18:19 IST (squash commit `86f8ce766a08a91d6c0bb39dcc7a6c2243c399eb`); `prod` was verified identical to that commit. Post-merge push workflow #1987 passed 891 Python tests and 39/39 Node tests with zero failures. No claim-capable workflow, claim, retry, recovery dispatch, scheduler change, runtime-state write, claim-history write, Progression queue mutation or roster change was performed for this reporting release. Mail 2 (PP + Loyalty detail), Mail 3 (consolidated Temporary Rewards) and change-only Backup delivery remain separate streams.


---

## 10. Production roster removal — FREAK1125 (13-Dec-2026)

- Owner-approved removal PR [#176](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/176) merged to `prod` at 17:15 IST as squash commit `41700f3a785b4b6dce27df133438d2b309ab8bea`.
- Exact-head Reward regression workflow [#1992](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49139009129) passed. The complete repository test suite and scheduler/immediate-recovery decision tests all completed successfully.
- PR scope was exactly one deletion in `players.csv`: `FREAK1125,true`. One file changed, zero additions, one deletion; no other roster row, flag, ordering or file changed.
- Verified after merge on `prod`: `players.csv` has **37 data rows and 37 unique Player IDs**; `FREAK1125` is absent. PR #176 code/roster merge used `41700f3a785b4b6dce27df133438d2b309ab8bea`; documentation-only PR #177 subsequently advanced `prod` to `7616513e4732c2fa14faf9f3b37b874c8a510540`.
- Supabase `portal_members` retains the `FREAK1125` record with status `suspended`. The portal record and its historical economic snapshot/review evidence are intentionally preserved for audit integrity; no Supabase deletion or data mutation was made.
- No bot claim code, eligibility logic, retry/recovery behavior, scheduler, runtime-state, claim history or Progression queue was changed. No claim-capable workflow was dispatched.
- **Operational boundary:** the roster change is deployed, but do not claim the new 37-ID roster has been operationally exercised until the next natural scheduled Primary run reports 37/37. No manual claim run was launched for validation.



---

## 11. Mail 1 Manual Claims outbox and verification-status hardening — PR #178 (13-Dec-2026)

**Status:** PR [#178](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/178) merged to `prod` on 13-Dec-2026 as squash commit `91fcbc3f34ceb0cbfce7e71436d3236164c3ea1c`. The tested PR head was `dc3b87e8dc7d12545af3e6063b853c44297f971b`, based on production SHA `7616513e4732c2fa14faf9f3b37b874c8a510540`.

### Manual Claims delivery outbox

- Manual transitions continue to be classified against the immediately previous comparable observation. The existing reward-specific rules remain intact, including Loyalty's immediate previous-run profile / tier identity checks and the owner-confirmed shared Daily Snowflake reset logic.
- Each reportable run builds a compact pending Manual Claims outbox: masked Player suffix, display name, reward label, evidence text, reward-cycle identity and a deterministic dedupe hash. Dedupe uses reset-scoped Daily/Store identities, stable promotion/event identities, exact Loyalty tier-cycle identity and shared Snowflake event/reward identity. It does not persist a second copy of the reporting snapshot or a full Player ID.
- The cycle-aware dedupe prevents repeated observations of the same reward/cycle from producing duplicate rows, while allowing the same named Daily/Store reward to appear again when manually claimed in a later reset.
- Existing pending rows are rendered first in Mail 1 and deduplicated against newly observed transitions. New transitions discovered on backups are appended to the outbox, even though backups send only the existing change-only continuation email.
- A failed morning Primary Mail 1 leaves the outbox pending. Successful backup continuation, Mail 2 or Mail 3 delivery cannot clear it.
- Only an accepted morning Primary Mail 1 clears the outbox. The subsequent report starts with an empty Manual Claims panel unless a genuinely new transition is observed.
- A suppressed diagnostic/claim-test run does not mutate or clear the outbox. Initial rollout starts empty; the first observed Claimed state without a comparable prior Available/newly-eligible observation is not invented as Manual.
- Manual remains evidence-based and actor-unknown: the portal still does not identify which person clicked.

### Claim execution vs verification completeness

- The Mail 1 hero distinguishes `🏆 CLAIMS CLEAR` / `🚨 CLAIM ATTENTION` from the separate `🔎 VERIFICATION OPEN` indicator.
- `VERIFICATION OPEN` appears when report-only observation gaps exist, such as incomplete Progression or Loyalty evidence.
- These report-only items stay out of actionable Issues / Retries and do not create claim retries. The badge does not claim all inspections are complete when verification is open.
- No separate “verification complete” claim is inferred from the absence of the badge.

### Regression and release boundary

- Added a Mail 1 delivery-failure regression covering: failed Primary Mail 1, successful intervening backup, later Primary retry retaining queued Daily/Store and exact Loyalty Manual rows, and suppression after successful Primary acknowledgement.
- A dedicated unit test proves that a failed Primary or successful backup retains pending rows, a successful morning Primary clears them, and a suppressed run cannot clear them.
- Added tests for shared Daily Snowflake classification against the immediate prior observation, report-only verification badge visibility, and the clean-state absence of that badge.
- CI emits both the full three-section `email_1_bot_claimed_issues_manual_acceptance` preview and the dedicated `email_1_verification_status_acceptance` preview (claim-clear with verification-open).
- **Release gate passed:** exact PR-head Reward regression workflow [#2036](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/49145528670) on `dc3b87e8dc7d12545af3e6063b853c44297f971b` completed successfully. Complete Python suite: **897 tests passed**; scheduler and immediate-recovery decision tests also passed.
- Reviewed both CI-emitted HTML previews on that tested head. The full Mail 1 fixture retained Bot Claimed, Issues / Retries and Manual Claims together; the verification fixture showed `CLAIMS CLEAR` + `VERIFICATION OPEN` and did not expose report-only diagnostic account/reward rows.
- The code is merged to `prod`; no claim-capable workflow was dispatched to validate it. The next natural scheduled Primary is still required to confirm live 37/37 roster coverage and exercise delivery against the production runtime.
- No claim-capable workflow, claim, retry/recovery dispatch, scheduler change, roster change, or browser interaction was performed for PR #178. Runtime-state changes are limited to the new small `mail1_pending_manual_claims` outbox field.

