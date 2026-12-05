# GitHub Issue #27 — key decisions and project constraints

Repository: https://github.com/fr3ak2511/CS-Rewards-Bot
Issue: https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27
Issue title: Project status — 29 November 2026 (month-end closeout requirements clarified)
Issue body last updated: 2026-12-04T16:47:01Z
Comment count captured: 115

## Current authority warning
The issue body contains historical checkpoints, some of which are stale. Use the live branch refs and the runtime-state JSON included with this evidence set for current state. Do not treat old dates, roster sizes, branch SHAs, queue counts, or schedules in historical sections as current without checking their timestamp.

## Durable project rules extracted from Issue #27

1. Development and production source are separated: `prod` contains reviewed source; mutable operational state lives on `runtime-state`. Do not write routine runtime JSON to `prod`.
2. Runtime-state's authoritative files include `claim_history.json`, `bot_meta.json`, `grenade_balance_baselines.json`, and `portal_claim_audit.json`; use the established runtime-state helper/protocol and preserve its allowlist / fast-forward safeguards.
3. Production changes go through reviewable PRs into protected `prod`. Do not bulk-merge diverged `dev` or `test` branches.
4. Keep all reward areas distinct: Daily, the three Store Daily Rewards-2 cards, free Store Promotions, Progression, Loyalty, and temporary event rewards.
5. Never infer a successful claim from a click. Require portal confirmation; ambiguous targets, unknown layouts, and unsafe popup/overlay states must fail closed.
6. Do not bypass the popup guard, invent selectors, or use generic/ambiguous clicks. A safe inspection may be deferred; a previously dispatched but unconfirmed reward must retain exact-target identity and must not fall back to a generic claim scan.
7. Progression deferred inspections are durable queue obligations in `bot_meta.json`, separate from full-claim coverage and claim history. Queue entries are removed only on evidence-gated resolution; empty/incomplete snapshots alone are not proof of no claimable reward.
8. Recovery is bounded, source-run-bound and mode-aware. Promotional-only runs are not substitutes for a normal Primary Run in the full-claim recovery lane; retain existing concurrency and freshness gates.
9. A successful workflow run or zero hard failures does not necessarily mean all Progression inspections resolved. Distinguish full-cycle coverage, confirmed claims, pending/deferred inspections, blocked inspections, and manual attention.
10. Email and Copy Report must preserve account traceability and distinguish checked, not checked, confirmed, already claimed, unavailable, and unresolved outcomes. Do not collapse distinct states into one ambiguous metric.
11. For Progression/closeout work, the target is exhausting currently claimable rewards, not attempting locked/future milestones. Locked or unreached rewards are not failures. Claims require same-card Delivered confirmation.
12. Current owner instruction for this audit: read-only independent audit first; do not modify code, create commits, open PRs, dispatch workflows, or alter settings until the owner approves the implementation plan.

## Recent source decisions relevant to the current audit

- PR #107 is merged to `prod` at `e050ea412412a4c338df2ef4a730305e852452fe`. Its scope is reporting-only: promotion observation accounting, Temporary Rewards aggregation from the existing Promotions scanner, read-only event-context hint, and a read-only Snowflake header observer. It did not redesign claim execution.
- Temporary Rewards must reuse existing free Promotions observations; do not introduce a second claim or discovery path.
- The Snowflake balance must be read directly from the persistent portal profile header; never calculate it from claims or assume common quantities. Paid purchase bonuses are not free Temporary Rewards; their effect is naturally reflected in the live wallet balance.
- New Year Market purchases/redemptions remain manual for individual clan members.
- If no unique temporary event page context is detected, report event context unavailable rather than inventing an event mapping or expiry.

## Selected Issue #27 comments

### Comment 1 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7348017973
## 2-Dec-2026 — existing overlay diagnostics reviewed; blocker is an empty fullscreen layer

### Live repository state
- `prod`: `e0a012a00c4267cc927cf80c1cb89209e814c0b3`.
- `runtime-state`: `abeb5460aafdce0ee2decf36da7984260033dbe6`.
- Open PRs: none.
- No code, claim, report, queue, scheduler, or runtime-state changes were made.

### Existing diagnostics found
The current `reward_popup_guard.py` already has `_POPUP_CONTEXT_DIAGNOSTICS_JS` and `_popup_context_diagnostics()`. The path is invoked when the exact promotional upsell cannot be safely identified. It records bounded/sanitized overlay metadata, ancestors, visible controls, dimensions and z-index; it excludes HTML, form values, arbitrary attributes and page-wide text. Existing coverage is in:
- `tests/test_reward_popup_guard_overlay_diagnostics.py`
- `tests/test_reward_popup_guard_diagnostics.py`

Therefore a second diagnostics subsystem would duplicate existing functionality.

### Actual production DOM evidence
Reviewed the `Run Master Claimer` logs for:
- Promotional Check #1 #3964, job `143270546205`: https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/46825804430
- Promotional Check #2 #3965, job `143465379988`: https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/46882583380

The captured fullscreen blocker on the Progression page is:
- `div.fixed.inset-0.z-900...` with `position: fixed`, `z-index: 900`, and viewport-sized bounds (1905×993 in the captured run).
- `dialogRootCount=0`.
- The top blocker has `directChildCount=0`, `descendantCount=0`, and `descendantControls=[]`.
- No explicit close candidate was identified.

This is not evidence of a close selector mismatch. The blocker itself is empty at capture time; broadening the selector or clicking the underlying page would be unsafe.

### Decision / next step
- Keep all dismissal behavior fail-closed; no arbitrary X, Escape, backdrop click, or generic topmost-button fallback.
- Do not add another general diagnostics subsystem.
- The only low-risk behavior worth evaluating separately is a short, bounded, read-only wait/reinspection when this exact empty fullscreen layer is first observed, to test whether its modal content mounts asynchronously. If it remains empty, continue to defer. This must not refresh/restart a page after a Progression claim click has been dispatched or alter same-card confirmation.
- Any such wait must be isola

### Comment 2 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7348126727
## 2-Dec-2026 — PR #104 opened; bounded read-only promotion reinspection

### Live state
- `prod`: `e0a012a00c4267cc927cf80c1cb89209e814c0b3` (unchanged).
- `runtime-state`: `abeb5460aafdce0ee2decf36da7984260033dbe6` (unchanged).
- PR [#104](https://github.com/fr3ak2511/CS-Rewards-Bot/pull/104) is open, ready for review, not merged.
- Branch: `fix/promotion-overlay-bounded-readonly-wait`.
- Head: `89ad42b0afe9d5e5136748abd702546282555f73`.
- Base: `prod` at `e0a012a00c4267cc927cf80c1cb89209e814c0b3`.
- Compare: 2 commits ahead, 0 behind; merge base equals prod.

### Change scope
Files:
- `reward_popup_guard.py`
- `tests/test_reward_popup_guard.py`

The known promotional-up sell handler now allows a maximum 0.9-second read-only reinspection window when its exact close candidate is initially not found. It rechecks page URL and popup state. It proceeds only if the existing strict exact-heading/purchase-copy/unique enabled top-right close/topmost-hit-test candidate is found. If the overlay clears naturally, it returns clear only after fresh inspection. A different dialog, URL change, inspection error, ambiguous candidate, or persistent overlay remains blocked.

No page refresh, navigation, new click target, selector broadening, claim behavior, same-card confirmation, retry policy, Progression queue/recovery, scheduling, reporting, or runtime-state behavior changed.

### CI
- Push run #1021 / ID `46899275427`: success on source commit `e5ee7a1f3f1c4d7d96ee6aaf0d8da6c4fc94c87b`.
- Push run #1022 / ID `46899283160`: success on exact PR head `89ad42b0afe9d5e5136748abd702546282555f73`.
- PR run #1023 / ID `46899434589`: success on exact PR head `89ad42b0afe9d5e5136748abd702546282555f73`.
- Python: 526 tests passed.
- Node scheduler/recovery policy: 34 passed, 0 failed.
- All workflow steps passed.

### Review / authorization
- PR is ready for review; GitHub reports `mergeable=true`.
- No merge performed. Explicit user authorization is still required after reviewing exact head/base, review state and CI.
- No claim-capable production workflow was dispatched and no runtime-state mutation was made.

### Comment 3 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7348249700
## 2-Dec-2026 — PR #104 approved and merged

### Merge verification
- User explicitly approved PR #104 in chat.
- PR: https://github.com/fr3ak2511/CS-Rewards-Bot/pull/104
- Merge method: squash.
- Reviewed head: `89ad42b0afe9d5e5136748abd702546282555f73`.
- Base before merge: `prod` at `e0a012a00c4267cc927cf80c1cb89209e814c0b3`.
- Merge SHA: `499335179258fb0b13025bfd9f03a8a2aaa38271`.
- Live `prod` ref verified at merge SHA `499335179258fb0b13025bfd9f03a8a2aaa38271`.
- `runtime-state` remains `abeb5460aafdce0ee2decf36da7984260033dbe6`.
- PR is closed/merged.

### CI
- Pre-merge exact-head PR run #1023 / ID `46899434589`: passed.
- Pre-merge exact-head push run #1022 / ID `46899283160`: passed.
- Python: 526 passed; Node: 34 passed, 0 failed.
- Post-merge run #1024 / ID `46900425852` is running on exact merge SHA `499335179258fb0b13025bfd9f03a8a2aaa38271`. It has not yet been verified passed. Do not mark post-merge CI complete until confirmed.

### Operational decision
User confirms the next scheduled production run is tomorrow morning at 05:35 local time. Wait for that scheduled run; do not dispatch a claim-capable run solely to test this change. After the run, inspect actual logs for the four previously deferred accounts and determine whether the bounded read-only wait helped. Keep claim outcomes, same-card verification, and queue resolution evidence-based. Do not manually mutate `runtime-state`.

### Remaining actions
1. Verify post-merge CI #1024 passes on exact merge SHA.
2. Wait for the scheduled 05:35 run tomorrow; verify exact run and commit SHA before interpreting outcomes.
3. Inspect account-level evidence for FREAKv20 `…D7E6`, VENØMØùS `…1E03`, RITZEE17 `…9D39`, and ArcO4 `…0587`.
4. Refresh handoff after CI result and tomorrow's operational evidence.

### Comment 4 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7348263939
### Post-merge CI completion — 2-Dec-2026
- Workflow #1024 / run ID `46900425852` completed successfully on exact merge SHA `499335179258fb0b13025bfd9f03a8a2aaa38271`.
- All workflow steps passed.
- Python regression suite: 526 passed.
- Node scheduler/recovery policy suite: 34 passed, 0 failed.
- `prod` remains at merge SHA `499335179258fb0b13025bfd9f03a8a2aaa38271`.
- `runtime-state` remains unchanged at `abeb5460aafdce0ee2decf36da7984260033dbe6`.
- No claim-capable production run was dispatched. Next validation remains the scheduled run tomorrow at 05:35 local time.

### Comment 5 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7378885273
## 3-Dec-2026 — PR #104 production validation and four-account Progression queue resolution

### Live repository state
- `prod` remains at `499335179258fb0b13025bfd9f03a8a2aaa38271` (PR #104 squash merge); no production code change since merge.
- `runtime-state` now points to `5b169d268163fce660e6e837c90ea383485eec22`, committed by `github-actions[bot]` at 12:42:14Z. The runtime-state commit changed `bot_meta.json` and `claim_history.json`; no manual state edit was made.
- Latest `bot_meta.json` blob SHA: `e2212e1ea930f453cbfa612d5e7efc2ccb0982fa`.
- Active `progression_deferred_inspections`: 0. `progression_deferred_inspection_history`: 50 records.
- Open PRs: none. PR #104 remains closed/merged.
- PR #104 post-merge Reward regression run #1024 / ID `46900425852` passed on exact merge SHA: 526 Python tests; 34 Node scheduler/recovery tests; all workflow steps passed.

### 05:35 IST Primary Run #3968
- Run: https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/47000289312
- Code SHA: `499335179258fb0b13025bfd9f03a8a2aaa38271`.
- GitHub event: `workflow_dispatch`; scheduler gate classified it as `external morning primary` after the 05:30 reset.
- 37/37 accounts processed in full-claim mode.
- 143 confirmed claims: 36 Daily, 107 Store, 0 Progression, 0 Loyalty.
- 0 partial results, 0 actual failures, 0 unconfirmed claims; email sent.
- FREAKv20 `…D7E6`: queued Progression captured rail fully traversed; no Claimable or Unknown cards; resolved in Primary Run #3968 using `no_claimable_in_captured_rail`.
- VENØMØùS `…1E03`, RITZEE17 `…9D39`, ArcO4 `…0587`: their Primary inspections remained blocked by `blocking_dialog_has_no_unambiguous_safe_close`; the captured diagnostics had a dialog root and a close candidate rejected as not topmost.

### Automatic Immediate Progression Recovery #3969
- Run: https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/47004279761
- Automatically dispatched through Immediate Recovery Dispatcher #323; no manual queue mutation or runtime-state edit.
- 12 queued accounts processed; 0 claims; 0 actual failures; 0 unconfirmed claims; email sent.
- The three remaining target accounts each completed a full captured-rail traversal with no Claimable or Unknown cards:
  - VENØMØùS `…1E03`: resolved at 06:05:09 IST.
  - RITZEE17 `…9D39`: resolved at 06:05:58 IST.
  - ArcO4 `…0587`: resolved at 06:06:49 IST.
- All three history records use 

### Comment 6 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7378906910
## 3-Dec-2026 — read-only review of the existing Progression completeness path

Reviewed current `prod` at `499335179258fb0b13025bfd9f03a8a2aaa38271`; no files were changed.

### Existing implementation and tests
- `progression_inspection_diagnostics.py`: per-account normalized rail evidence explicitly sets `inventory_completeness_established=false`; the summary explicitly sets both `completeness_established=false` and `delivery_status_established=false`. Its note states that a full observed rail scan and cross-account consistency do not prove an independently complete portal inventory.
- `progression_v5_evidence_adapter.py`: validates those flags as explicitly false and reports blockers for missing portal inventory completeness, delivery-status completeness, and the absence of a normal claim-flow completion signal. It is a deterministic dry-run evidence ledger, not a resolution authority.
- `progression_v5_queue_resolution_policy.py`: queue resolution is scoped to the selected horizontal rail at diagnostic time; it explicitly leaves queue mutation, claim-history mutation, and claim actions false and requires separate authorization for runtime-state mutation.
- `progression_monthly_verification.py`: report status remains `ATTENTION_REQUIRED` unless the source independently establishes both portal inventory and delivery-status completeness.
- `docs/progression-monthly-verification.md`: documents the read-only full-roster workflow and explicitly prohibits removing the completion limitation.
- Existing tests cover the false completeness flags, incomplete/unstable scans, Unknown/Claimable cards, roster coverage, and the ATTENTION_REQUIRED result.

### Assessment
The current implementation is internally consistent and fail-closed. The missing requirement is not a permissive report condition or a queue-resolution bug: it is a separately validated source capable of establishing the complete portal inventory and delivery provenance. Do not set the existing flags true, weaken the report gate, or infer completeness from a complete selected-rail scan.

### Next investigation
Identify whether the authenticated portal exposes an authoritative inventory/delivery source beyond the currently captured DOM rail. First gather sanitized, reproducible evidence and define how it maps every reward card to a stable account/card identity and status. Only then consider a narrowly sco

### Comment 7 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7379498715
## 3-Dec-2026 — Progression authoritative-source investigation, source-code reconnaissance

### Live GitHub state revalidated
- `prod`: `499335179258fb0b13025bfd9f03a8a2aaa38271`.
- `runtime-state`: `5b169d268163fce660e6e837c90ea383485eec22`.
- Open PRs: none.
- Current Project Sources search still surfaces the 2-Dec handoff; use this issue ledger and live GitHub as the newer checkpoint. The 3-Dec handoff generated in the prior chat is not currently attached as a Project Source.
- No workflow was dispatched and no files or runtime state were changed in this reconnaissance.

### Code inspected on exact production SHA
- `master_claimer.py` (blob `3359586d96f6ea446f1eed69c9d3232146be693c`): Progression access is through Selenium navigation to `https://hub.vertigogames.co/progression-program` and JavaScript DOM inspection in `_progression_claim_snapshot()` (around lines 3348–3770). It reads visible buttons, card text/signatures, status elements, SVG/icon hints, milestone-number hints and horizontal-scroll geometry. It does not capture browser Network events, Performance resource entries, XHR/fetch calls, response bodies, GraphQL operations, or portal API payloads.
- `create_driver()` (around lines 1290–1350) does not enable Chrome performance/network logging or CDP Network capture.
- `progression_inspection_diagnostics.py` (blob `b2d74a4b4db2c945ef7c91ac8283cb6cecedcd65`) sanitizes DOM snapshots and intentionally leaves `inventory_completeness_established=false`, `completeness_established=false`, and `delivery_status_established=false`.
- `progression_v5_evidence_adapter.py` (blob `c1d12f493a799cbc85f7673081b5bdede52e8383`) validates evidence and remains a read-only dry-run ledger; it is not a portal data source or resolution authority.
- `progression_monthly_verification.py` retains `ATTENTION_REQUIRED` unless a source independently establishes complete inventory and delivery status.
- `docs/progression-monthly-verification.md` documents the existing DOM-only read-only diagnostic and explicitly prohibits weakening the completion limitation.
- `tests/test_progression_diagnostic_only.py` verifies no claims, claim-history changes, queue mutation, or runtime-state load/persist in diagnostic mode. Existing tests do not establish the portal's underlying API contract.

### Finding
The current repository contains no identified authoritative Progression inventory/delive

### Comment 8 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7379838658
## 3-Dec-2026 — authenticated Progression API response captured (read-only)

Owner-operated DevTools Network evidence was supplied for the page-load request:
- Method/status: `GET 200 OK`.
- Host/path: `hub-api.aghanim.com/hub/v1/websites/hub.vertigogames.com/progression_programs/{program_id}` (program ID redacted in this ledger entry).
- Program: `December Reward Chain`.
- Response includes `balance`, `pp_granting_items`, `tiers_read`, `main_item_id`, `cycle`, and `next_reset_at`.
- The supplied `tiers_read` array contains 25 milestone entries, each with a milestone `value`, reward `items` / `items_read`, and `is_claimed` plus `claim_enabled` flags. Two entries in the supplied response have `is_claimed=true`; the remaining entries shown have `is_claimed=false`.

### Assessment / evidence boundary
This is a promising backend source for the configured reward-chain inventory and a server-returned per-tier claim-state signal. It is materially stronger than the currently inspected visible DOM rail. However, this single response does not yet prove that the returned tiers are guaranteed to be the complete active-program inventory, explain whether pagination or additional section endpoints exist, establish account binding, or establish successful downstream delivery. `is_claimed` must not be relabelled as Delivered without validating its semantics and a same-reward delivery signal.

### Next read-only evidence
Inspect the page-load `sections` request's Headers and Preview/Response, with identifiers and credentials redacted. Determine whether it supplies additional reward sections, pagination, account context, or status data. No reward controls should be clicked.

### Change boundary
No code, tests, workflows, claims, queue, recovery, scheduling, report behavior, or runtime-state changed. No workflow was dispatched. Existing completeness and delivery gates remain fail-closed pending endpoint-contract validation.

### Comment 9 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7379871557
## 3-Dec-2026 — `sections` endpoint inspected; navigation-only response

Owner supplied the Preview/Response structure for the page-load `sections` request. It returns an array of 13 visible navigation entries, including:
- `page` / `Progression Program` / slug `progression-program`;
- `page` / `Loyalty Program` / slug `loyalty-program`;
- `Daily Rewards`, Store, Content Creator Program, and other navigation entries.

The supplied response contains no reward-card or milestone records, per-card claim/delivery state, pagination/cursor/total-count fields, or account-level inventory context. It is navigation configuration, not a reward inventory endpoint. It confirms Progression and Loyalty are separate portal sections; do not assume the Progression Program endpoint covers Loyalty tiers.

### Decision
No change to completeness or delivery gates. Continue investigating the Progression Program response contract and identify a separate Loyalty data source only as a distinct scope. Next useful evidence is the full sanitized `pgp` response shape (including whether `tiers_read` is a complete collection) and any additional Fetch/XHR requests triggered by normal page load or passive scrolling, without clicking reward controls.

No code, tests, workflows, claims, queue, recovery, scheduling, report behavior, or runtime-state changed; no workflow was dispatched.

### Comment 10 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7380063096
## 3-Dec-2026 — Progression tier-level response fields inspected

Owner supplied an expanded Preview view for `tiers_read[0]` from the authenticated `GET /hub/v1/websites/hub.vertigogames.com/progression_programs/{program_id}` response.

Observed fields for tier index 0:
- `value: 3`
- `claim_enabled: false`
- `is_claimed: true`
- `items`: one reward item with an `item_id` and `quantity: 20000`
- `items_read`: present but not yet expanded
- `rank_name`: empty string

This confirms that at least one tier object exposes separate server-returned eligibility and claimed flags, plus reward item identity/quantity. It does not establish that all 25 tier objects carry identical fields, nor that `is_claimed` means downstream inventory delivery. The semantics of `items_read` remain unknown.

### Next evidence requested
Expand tier index 1 (the next row, milestone value 6) to compare its status fields with the claimed tier. Then expand `items_read` on tier 0 if convenient. No reward controls should be clicked.

### Change boundary
No code, tests, workflows, claims, queue, recovery, scheduling, report behavior, or runtime-state changed. Existing completeness/delivery gates remain fail-closed.

### Comment 11 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7380107920
## 3-Dec-2026 — second tier comparison and `items_read` inspection

Owner supplied expanded DevTools Preview screenshots for `tiers_read[1]` and its nested `items_read[0]`.

### Tier index 1
The second inspected tier (milestone `value: 6`) exposes the same observed status shape as tier index 0: `claim_enabled: false`, `is_claimed: true`, `items` with `item_id`/quantity, and `items_read`. This is evidence of structural consistency across two tiers only; it is not yet proof that every tier has the same schema or that the flags have been independently semantically validated.

### Nested `items_read`
The expanded reward item is a `PublicItemRead` catalog object named `Gold`, with descriptive/catalog fields including `description`, `currency: USD`, `is_currency: true`, `is_stackable: true`, item ID, and metadata `playfab_virtual_currency: true`. These describe the reward item definition. No transaction/grant receipt, inventory mutation record, delivery timestamp, or per-account fulfillment record is visible in the supplied fields.

### Assessment
The program endpoint is a strong candidate source for configured tier definitions and server-returned claimed/claim-enabled flags. `items_read` is catalog enrichment, not delivery provenance. Do not equate `is_claimed=true` with verified downstream fulfillment. Inventory completeness still requires endpoint-contract evidence that all configured tiers are returned for the active program (including any hidden/archived/future states) and that no pagination or alternate tier source exists.

### Next read-only investigation
Inspect the separate `loyalty` request only if pursuing Loyalty as a distinct scope, or identify a backend transaction/inventory-history source for validating actual reward delivery. For Progression, a useful next step is comparing all 25 tier objects' status-field presence and checking for additional page-load requests that provide claim/fulfillment history. No reward controls should be clicked.

No code, tests, workflows, claims, queue, recovery, scheduling, report behavior, or runtime-state changed.

### Comment 12 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7380131055
## 3-Dec-2026 — separate Loyalty endpoint inspected (read-only)

Owner supplied the authenticated DevTools Preview for the page-load `loyalty` request. The response identifies `Critical Strike CS: Online FPS Loyalty Program` and includes:
- `balance: 0`;
- program description, `start_at` / `ends_at`, and `image_url`;
- `tiers` definitions with tier names and points thresholds (visible examples: Iron, Bronze, Silver).

### Assessment / scope boundary
This appears to be Loyalty program configuration plus a loyalty balance field. The balance is not a transaction or fulfillment history and cannot be interpreted as evidence that Progression rewards were or were not delivered. The `tiers` array has not yet been expanded, and this response does not show Progression tier inventory or per-reward delivery receipts. Keep Loyalty separate from Progression in any future adapter or evaluator design.

### Next read-only evidence
Expand the `tiers` array if Loyalty schema is in scope, to inspect whether it contains only tier definitions/thresholds or any user-specific progress fields. For the Progression delivery question, we still need a transaction/grant/inventory-history source tied to the reward item and account. No reward controls should be clicked.

No code, tests, workflows, claims, queue, recovery, scheduling, report behavior, or runtime-state changed.

### Comment 13 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7380146099
## 3-Dec-2026 — Loyalty tier array expanded; configuration-only evidence

Owner supplied an expanded Preview view of the `loyalty` response's `tiers` array. Nine entries are visible:
- Iron — 10 points
- Bronze — 40 points
- Silver — 70 points
- Gold — 110 points
- Platinum — 180 points
- Diamond — 340 points
- Master — 540 points
- Grand Master — 820 points
- Challenger — 1,220 points

The visible tier objects expose `name` and `points` thresholds. No account-specific earned-points value, per-tier claim status, reward delivery receipt, or transaction record is visible in this response. Treat this endpoint as Loyalty tier-ladder configuration, not account-level reward completion or Progression inventory evidence.

### Scope decision
Keep Loyalty separate. This endpoint does not solve the Progression inventory completeness or delivery-provenance gap. Do not build an account-level completion evaluator from the tier definitions or infer delivery from the Loyalty `balance` field.

### Change boundary
No code, tests, workflows, claims, queue, recovery, scheduling, report behavior, or runtime-state changed. No workflow dispatched. Existing Progression completeness/delivery gates remain fail-closed.

### Comment 14 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7380180675
## 3-Dec-2026 — user-confirmed Progression claimed-state interpretation

User clarified the intended business semantics: when a reward record reports `available = false` and `claimed = true`, it is already claimed and must not be treated as pending, blocked, or unresolved.

### Evaluator interpretation
- `claimed=true` with `available=false`: classify as already claimed / resolved.
- `claimed=false` with `available=true`: claimable.
- `claimed=false` with `available=false`: not currently claimable; inspect other state before resolving.
- Missing or contradictory fields: unknown / fail closed.

### API mapping caveat
The screenshots supplied so far expose `is_claimed` and `claim_enabled`, not literal `claimed` and `available`. Before implementation, inspect the exact production adapter/evaluator mapping and confirm whether `claim_enabled=false` is semantically equivalent to `available=false`; do not silently assume the field-name mapping. The business rule that a true claimed flag means already claimed is now explicit. This resolves portal claim-state interpretation; it does not establish a separate downstream inventory receipt, which is not required to label the portal reward as claimed.

No code, tests, workflows, claims, queue, recovery, scheduling, report behavior, or runtime-state changed.

### Comment 15 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7380203641
## 3-Dec-2026 — clarify portal-native field names for Progression evaluator

Correction to the prior discussion: user used `available` / `claimed` as general language, not as literal API field names. Implementation and analysis must follow the portal's actual response schema.

Observed portal-native fields in `tiers_read` are `is_claimed` and `claim_enabled` (alongside `value`, `items`, and `items_read`). Therefore:
- Treat `is_claimed: true` as already claimed / resolved.
- Preserve `claim_enabled` as its own portal signal; do not rename it to `available` or assume equivalence.
- For `is_claimed: false`, use `claim_enabled` and any other actual portal fields to determine the state; missing/contradictory evidence remains unknown.

No separate inventory receipt is required to classify a portal reward as claimed when `is_claimed=true`. This is a portal claim-state classification, not a claim execution or inventory mutation.

No code, tests, workflows, claims, queue, recovery, scheduling, report behavior, or runtime-state changed.

### Comment 16 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7380285185
## 3-Dec-2026 — implementation audit: claimed-state classification already exists

Audited the exact live `prod` implementation and tests before changing anything.

- Live `prod` SHA: `499335179258fb0b13025bfd9f03a8a2aaa38271`.
- `master_claimer.py` blob: `3359586d96f6ea446f1eed69c9d3232146be693c`.
- `progression_inspection_diagnostics.py` blob: `b2d74a4b4db2c945ef7c91ac8283cb6cecedcd65`.
- `tests/test_progression_inspection_diagnostics.py` blob: `d6c1ccb18add440f515c28547c9bc98a0e4ef311`.

The existing read-only DOM capture already records the portal button's native `data-claimed` attribute as `data_claimed`. The diagnostic classifier treats `data_claimed == "true"` as `Delivered` (evidence source `button_data_claimed`), even when the button is disabled/unavailable. An existing regression test explicitly covers a disabled component-daily-reward button with `data_claimed=true` and `data_unavailable=true`, expecting `Delivered`.

Therefore the narrow business rule requested — a portal reward explicitly marked claimed is already claimed/resolved — is already implemented for the DOM marker and test-covered. No redundant code change is justified for that case.

Important boundary: the newly observed backend JSON field is named `is_claimed`; current production code does not yet capture/consume the `pgp` API response or map JSON `is_claimed` directly. The API integration needed to use all 25 `tiers_read` entries as an authoritative inventory source is a separate, larger read-only diagnostics change. Do not claim that API integration is complete merely because the equivalent DOM `data-claimed` marker is already supported. The existing diagnostic summary deliberately keeps `completeness_established=false` and `delivery_status_established=false`.

Live checks: `prod` remains `499335179258fb0b13025bfd9f03a8a2aaa38271`; `runtime-state` remains `5b169d268163fce660e6e837c90ea383485eec22`; open PR list is empty. Latest observed workflow run is recovery dispatcher #325, completed success on the current prod SHA. No files, tests, workflows, claims, queue, recovery, scheduling, report behavior, or runtime-state were changed; no workflow was dispatched.

### Comment 17 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7381070935
## 3-Dec-2026 — isolated Progression API evidence parser PR #105

Created draft PR #105: https://github.com/fr3ak2511/CS-Rewards-Bot/pull/105

- Branch: `feat/progression-api-readonly-evidence`
- Base: `prod` at `499335179258fb0b13025bfd9f03a8a2aaa38271`
- PR head: `ecbdb503cf51892e95d3ea6a085d1d8156532fdd`
- Files added: `progression_api_evidence.py`; `tests/test_progression_api_evidence.py`.
- The parser is standalone and pure. It does not import/call the browser driver, claim engine, inspection queue, recovery dispatcher, or runtime-state.
- It validates API `tiers_read` thresholds against an independently supplied UI threshold list before marking the program inventory complete.
- It maps only portal-native `is_claimed=true/false` to `claimed/not_claimed`; unknown/malformed values remain unknown.
- `claim_enabled` is preserved independently and is not interpreted as the inverse of `is_claimed`, nor as claim eligibility.
- Multiple reward items and both configured/resolved quantities are preserved.
- Synthetic fixture tests cover 25 thresholds, status independence, malformed fields, duplicate/unsorted thresholds, item identity mismatches, and input immutability.

### Validation

- PR regression workflow #1025 / ID `47123948615` completed successfully on exact head `ecbdb503cf51892e95d3ea6a085d1d8156532fdd`: https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/47123948615
- Complete Python repository test suite and Node scheduler/recovery decision tests both completed successfully.
- PR remains draft/open and unmerged. No merge authorization requested or assumed.

### Hard scope boundary

No changes to `master_claimer.py`, claim discovery/selection/click/confirmation, retry behavior, Progression queue, recovery dispatch, scheduling, reporting, or runtime-state. The parser is not wired into any production or diagnostic workflow yet. No claim-capable workflow was dispatched, no claims were made, and no runtime-state was changed.

### Remaining work

Review the standalone parser/tests. Any future API acquisition or diagnostic-only wiring must remain separate from the claim process and be separately reviewed before implementation.

### Comment 18 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7382742471
## 3-Dec-2026 — configured reward identity hardening; exact-head CI passed

PR #105 remains draft/open and unmerged: https://github.com/fr3ak2511/CS-Rewards-Bot/pull/105

- Branch: `feat/progression-api-readonly-evidence`
- Latest PR head: `ee8531afe4473bdcdb584c58557537081e761596`
- Base `prod`: `499335179258fb0b13025bfd9f03a8a2aaa38271`
- Changed files remain limited to `progression_api_evidence.py` and `tests/test_progression_api_evidence.py`.

### Change
- Resolved reward details are joined by configured `items[].item_id` to resolved `items_read[].id`, never by array position.
- Missing, duplicate, ambiguous, malformed, or unmatched identities fail closed without positional fallback.
- Duplicate configured IDs are now explicitly ambiguous; resolved metadata is not attached to either duplicate record.
- Added tests for reordered resolved arrays, missing/duplicate/unmatched resolved IDs, duplicate configured IDs, and malformed configured reward records.

### Validation
- Run #1029 / ID `47134866180` completed successfully on exact latest head `ee8531afe4473bdcdb584c58557537081e761596`.
- Complete repository Python test suite and Node scheduler/recovery decision tests passed.
- https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/47134866180

### Scope and remaining caveats
- Parser remains standalone; no production/diagnostic wiring.
- API inventory exhaustiveness remains unproven pending full independent UI threshold comparison and corroboration of response completeness.
- No claim path, claim workflow, queue, recovery, scheduling, reporting, or runtime-state changes. No claim-capable workflow dispatched.
- PR remains draft; no merge authorization.

### Comment 19 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7383432117
## 3-Dec-2026 — full Progression API response fixture reviewed

Reviewed the user's complete `Response.txt` JSON body (valid JSON; no repository file or code changes).

### Observed response structure
- Root keys: `id`, `name`, `description`, `title`, `content`, `balance`, `start_at`, `end_at`, `background_image_url`, `background_size`, `show_level_notch`, `pp_granting_items`, `tiers_read`, `main_item_id`, `cycle`, `next_reset_at`.
- `tiers_read` contains 25 records and 25 unique, ascending thresholds:
  `3, 6, 12, 15, 18, 56, 59, 62, 65, 123, 126, 129, 141, 147, 186, 189, 192, 195, 400, 600, 680, 750, 880, 950, 1000`.
- Every tier has boolean `is_claimed` and `claim_enabled`: 2 claimed, 23 not claimed; `claim_enabled=false` on all 25, including the two already-claimed tiers. Keep the fields independent.
- `items` and `items_read` are arrays on all 25 tiers; 33 configured and 33 resolved records total.
- Within every tier, configured `items[].item_id` exactly matches `items_read[].id` in both count and order. Six tiers contain multiple reward records (126, 141, 189, 195, 400, 950).
- Repeated item IDs across different tiers are present and expected in this fixture; identity matching must remain tier-scoped. No duplicate IDs within an individual tier were observed.
- Root also has one `pp_granting_items` record and `next_reset_at: null`.

### Envelope / completeness assessment
- No explicit pagination/continuation/total-count keys were found in the response object. `next_reset_at` is a reset-time field, not evidence of pagination.
- The parser already reads `tiers_read` and deliberately ignores unapproved extra root fields; the wider envelope is not itself a parser defect.
- The response tail reaches 1000, matching the user's stated final carousel threshold; the user also confirmed no other Network request contributes to inventory.
- This is strong corroboration for this captured program response, but it does not independently prove that the 25 API thresholds match the complete UI threshold list. The parser's independent UI-list comparison remains the completeness gate.

### Repository state / scope
- `prod`: `499335179258fb0b13025bfd9f03a8a2aaa38271`
- `runtime-state`: `5b169d268163fce660e6e837c90ea383485eec22`
- PR #105 remains draft/open/unmerged; head `ee8531afe4473bdcdb584c58557537081e761596`, base `prod` at `499335179258fb0b13025bfd9f03a8a2aaa38271`.
- 

### Comment 20 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7384084894
## 3-Dec-2026 — independent UI/API Progression threshold comparison passed

The user supplied 10 sequential screenshots of the December Progression Program carousel from the same session as the captured API response. Extracted all visible milestone labels left-to-right and deduplicated the overlapping cards.

- UI thresholds: `3, 6, 12, 15, 18, 56, 59, 62, 65, 123, 126, 129, 141, 147, 186, 189, 192, 195, 400, 600, 680, 750, 880, 950, 1000`
- UI count: 25
- API `tiers_read` count: 25
- Exact match: yes; no missing or additional thresholds.

This completes the independent UI-versus-API threshold comparison for the captured December session. Together with the full response review and the user's confirmation that no other Network request contributes to Progression inventory, the captured API inventory is corroborated as complete relative to the visible UI for this session. This does not prove universal server-side behavior across other sessions or conditions.

### Live repository state rechecked
- `prod`: `499335179258fb0b13025bfd9f03a8a2aaa38271`
- `runtime-state`: `5b169d268163fce660e6e837c90ea383485eec22` (latest commit remains an automated runtime-state update; no manual write made)
- PR #105 remains open, draft, unmerged; branch `feat/progression-api-readonly-evidence`
- PR head: `ee8531afe4473bdcdb584c58557537081e761596`
- PR base: `prod` at `499335179258fb0b13025bfd9f03a8a2aaa38271`
- GitHub reports mergeable; no submitted reviews.
- Exact-head PR CI #1029 / run ID `47134866180` completed successfully on the current head.

### Remaining
- Review the isolated parser/tests against the captured response and decide whether any additional parser-only hardening is justified.
- If review finds no issues, user may authorize marking PR #105 ready and merging. No merge is authorized or implied by this checkpoint.
- After any authorized merge, verify `prod` points to the merge SHA and post-merge CI passes on that exact SHA.

### Scope confirmation
No source files, tests, workflows, claim process, queue, recovery, scheduling, reporting, or runtime-state were changed in this milestone. No workflow was dispatched and no claim was executed. The parser remains standalone and disconnected from production.

### Comment 21 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7384163975
## 3-Dec-2026 — PR #105 final code review: one parser hardening issue found

Reverified the latest Project handoff, Issue #27 history, and live GitHub state before review.

### Live state
- `prod`: `499335179258fb0b13025bfd9f03a8a2aaa38271`
- `runtime-state`: `5b169d268163fce660e6e837c90ea383485eec22`
- PR #105 remains draft/open/unmerged.
- Head: `ee8531afe4473bdcdb584c58557537081e761596`
- Base: `prod` at `499335179258fb0b13025bfd9f03a8a2aaa38271`
- GitHub reports mergeable; no submitted reviews.
- Exact-head CI #1029 / run ID `47134866180` is successful on the current head.

### Review finding — opaque item IDs are normalized before identity matching

In `progression_api_evidence.py`, both configured `items[].item_id` and resolved `items_read[].id` are passed through `_safe_label()` before being used as identity keys. That helper collapses whitespace and truncates to 120 characters.

This is unsafe for opaque identifiers: two distinct IDs that differ only in whitespace or after character 120 can normalize to the same key and be falsely joined. Identity matching must preserve the exact identifier string (with a separate non-empty/type check); display-label normalization should remain limited to human-readable fields.

Recommended narrow fix:
- Add an identifier validator that rejects non-string/blank IDs but returns the original string unchanged.
- Use it for configured and resolved item IDs.
- Add regression tests proving IDs with meaningful whitespace differences and IDs sharing the first 120 characters do not collide or cross-match.
- Keep all other parser behavior and the two-file scope unchanged.

### Review disposition
PR #105 is not yet ready to mark ready/merge until this is addressed and exact-head CI passes again. No files, branches, workflows, claims, queues, recovery, scheduling, reports, or runtime-state were changed during this review. No workflow was dispatched. No merge is authorized.

The independent UI/API threshold match remains complete and recorded in checkpoint #7384084894.

### Comment 22 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7384674442
## 3-Dec-2026 — PR #105 opaque reward identifier fix implemented and CI passed

PR #105 remains draft/open/unmerged: https://github.com/fr3ak2511/CS-Rewards-Bot/pull/105

### Implementation
- Branch: `feat/progression-api-readonly-evidence`
- Final head: `928caed6a798b89f371339b7ce35c98d2a151066`
- Base `prod`: `499335179258fb0b13025bfd9f03a8a2aaa38271`
- Parser commit: `e1989fa2b79b5b00cddfecb25619761b659e9fa9` — `fix(progression): preserve opaque reward identifiers`
- Test commit: `928caed6a798b89f371339b7ce35c98d2a151066` — `test(progression): preserve opaque reward identifiers`
- Changed files remain exactly:
  - `progression_api_evidence.py`
  - `tests/test_progression_api_evidence.py`

Added `_opaque_identifier()`: accepts only non-empty strings and returns the original identifier unchanged. Both configured `items[].item_id` and resolved `items_read[].id` now use it. `_safe_label()` remains limited to human-readable labels.

Added regression tests for meaningful whitespace differences, IDs sharing the first 120 characters but differing afterward, and exact opaque ID matches (including meaningful internal whitespace).

### Validation
- Exact-head PR regression workflow #1031 / run ID `47149256075`: success on exact head `928caed6a798b89f371339b7ce35c98d2a151066`.
- Complete repository test suite and scheduler/immediate-recovery decision tests passed.
- https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/47149256075

### Live state after change
- PR #105 open, draft, unmerged; GitHub reports mergeable.
- PR head `928caed6a798b89f371339b7ce35c98d2a151066`; base `prod` `499335179258fb0b13025bfd9f03a8a2aaa38271`.
- `prod` remains `499335179258fb0b13025bfd9f03a8a2aaa38271`.
- `runtime-state` remains `5b169d268163fce660e6e837c90ea383485eec22`, last commit automated `[skip ci]`.

### Scope and disposition
Only the two parser/test files changed. No production integration, claim-process, claim execution, queue, recovery, scheduling, reporting, or runtime-state changes. No claim-capable workflow was dispatched and no claim was executed. PR remains draft; no merge or ready-for-review action was taken. Explicit user authorization is still required before marking ready or merging.

### Comment 23 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7384772497
## 3-Dec-2026 — PR #105 final diff review completed

### Live verification
- `prod`: `499335179258fb0b13025bfd9f03a8a2aaa38271` (latest repository commit search result; also PR base).
- `runtime-state`: `5b169d268163fce660e6e837c90ea383485eec22`; fetched `bot_meta.json` from the branch and confirmed the latest state includes the 3-Dec Promotional Check #2 update. No runtime-state write was made.
- PR #105 is open and unmerged. Branch `feat/progression-api-readonly-evidence` exists.
- Current PR head under review: `928caed6a798b89f371339b7ce35c98d2a151066`.
- PR base: `prod` at `499335179258fb0b13025bfd9f03a8a2aaa38271`.
- Comparison: 8 commits ahead, 0 behind; exactly two files, both added:
  - `progression_api_evidence.py` (284 lines)
  - `tests/test_progression_api_evidence.py` (337 lines)
- No submitted PR reviews and no inline review threads.

### Final diff review
Reviewed the parser and focused tests, including the opaque-identifier correction. Exact IDs are preserved without whitespace normalization or truncation; malformed/ambiguous joins fail closed. The parser remains standalone, read-only, and does not infer claimability from `is_claimed=false` or conflate `claim_enabled` with claim state. No additional correctness issue was identified in the reviewed diff.

### Validation
- PR regression workflow #1031 / run ID `47149256075`: completed successfully on exact head `928caed6a798b89f371339b7ce35c98d2a151066`.
- Commit comparison confirms the PR diff remains limited to the two parser/test files.
- No production or claim-capable workflow was dispatched.

### Disposition / approval gate
The code review is complete. PR #105 remains open and unmerged. This review does not authorize marking it ready or merging it. User approval is required before either action; merge authorization must be explicit and separate. The claim-process boundary remains unchanged.

### Comment 24 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7384811065
## 3-Dec-2026 — PR #105 marked ready for review (user-authorized)

- User explicitly approved marking PR #105 ready.
- GitHub transition succeeded: PR #105 is open, `draft=false`, `merged=false`, mergeable.
- Exact head remains `928caed6a798b89f371339b7ce35c98d2a151066`.
- Base remains `prod` at `499335179258fb0b13025bfd9f03a8a2aaa38271`.
- Changed files remain exactly `progression_api_evidence.py` and `tests/test_progression_api_evidence.py`.
- Rechecked exact-head workflow: #1031 / run ID `47149256075` completed successfully.
- Rechecked reviews and inline threads: none submitted; no review threads.
- No production/claim-capable workflow dispatched. No claim process, scheduling, reporting, or runtime-state changes.
- Merge remains unauthorized and is not performed. Awaiting review outcome; if review requests changes, address only within the parser/test scope and rerun exact-head CI.

### Comment 25 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7385543135
## 3-Dec-2026 — PR #105 squash-merged to prod (post-merge CI verification pending)

### Pre-merge gate
- User authorized proceeding conditionally if the final checks were clean.
- Fresh PR preflight: PR #105 open, ready (draft=false), unmerged, mergeable.
- Exact head: `928caed6a798b89f371339b7ce35c98d2a151066`.
- Exact base: `prod` at `499335179258fb0b13025bfd9f03a8a2aaa38271`.
- No submitted reviews and no inline review threads.
- Exact-head PR workflow #1031 / run ID `47149256075`: completed successfully.
- Diff remained exactly two added files: `progression_api_evidence.py` and `tests/test_progression_api_evidence.py`.
- Compare: 8 commits ahead, 0 behind.

### Merge
- PR #105 was squash-merged successfully.
- Merge commit: `7de28cc0b3b505d8bbfc97be7e8a8be3ee503a0a`.
- Verified PR #105 is closed and merged.
- Verified live `prod` points to the exact merge SHA above.

### Post-merge validation
- Post-merge workflow run is not yet visible for merge SHA `7de28cc0b3b505d8bbfc97be7e8a8be3ee503a0a`; no post-merge CI success is claimed.
- Workflow `.github/workflows/event-tests.yml` includes `tests/**` in its push path filter, so the changed test file should qualify for the prod push regression workflow. Continue checking for a run on the exact merge SHA and verify its conclusion before calling the milestone fully validated.
- PR-head CI #1031 remains a successful pre-merge validation, not a substitute for post-merge CI.

### Scope / safety
- Merged files only: `progression_api_evidence.py` and `tests/test_progression_api_evidence.py`.
- No production integration; no claim execution or claim-process changes; no queue, recovery, scheduling, reporting, or runtime-state changes.
- No production or claim-capable workflow was manually dispatched.
- Runtime-state remained at previously verified SHA `5b169d268163fce660e6e837c90ea383485eec22` at the time of preflight; no manual write was made.

### Remaining action
- Verify post-merge Production regression CI passes on exact prod SHA `7de28cc0b3b505d8bbfc97be7e8a8be3ee503a0a`.
- If it fails or no run appears, investigate the trigger/run state without dispatching any claim-capable workflow.

### Comment 26 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7385558501
## 3-Dec-2026 — PR #105 post-merge Production CI passed

This completes the PR #105 merge validation checkpoint.

- Production branch `prod` re-verified at exact merge SHA `7de28cc0b3b505d8bbfc97be7e8a8be3ee503a0a`.
- Post-merge `Reward regression tests` workflow #1032 / run ID `47155318395`: completed successfully on that exact merge SHA.
- Job `Reward regression tests` completed with conclusion `success`.
- Steps passed: dependency setup, complete repository Python unittest suite, and Node scheduler/immediate-recovery decision tests.
- Run URL: https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/47155318395
- PR #105 remains closed/merged; squash merge SHA unchanged.
- Runtime-state re-verified unchanged at `5b169d268163fce660e6e837c90ea383485eec22`; no manual runtime-state write.
- Scope remains exactly `progression_api_evidence.py` and `tests/test_progression_api_evidence.py`. No production integration, claim-process changes, claims, queue/recovery/scheduling/reporting changes, or claim-capable workflow dispatch.
- Disposition: PR #105 is merged and post-merge CI is green on exact prod HEAD.

### Comment 27 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7386038435
## 3-Dec-2026 — Copy Report verification and month-end evidence readiness

### Copy Report
- User tested the current v3.3.3 Rewards Summary in the browser; screenshot confirms the report renders and retains the expected `ATTENTION REQUIRED` state.
- Screenshot showed 143 confirmed claims, 37/37 accounts processed, and 12 Progression inspections pending because of popup/overlay blockers. These are report observations, not evidence that those 12 inspections are resolved.
- Historical ledger already records desktop rich-HTML Copy Report paste into Gmail as accepted; image copy remains a documented non-blocking limitation.
- No report code changed and no production workflow was dispatched.

### Diagnostic evidence preservation
- Downloaded and preserved GitHub Actions artifact #15274752804 from read-only run #46173981732.
- Backup: `cs-hub-progression-popup-diagnostic-46173981732.zip`
- SHA-256: `ab33e5343a8705508ac9a75cbdc66a5e2d5e2ae74571e3556923ded3d6774ea5`
- Artifact contents: one `progression_popup_diagnostic_summary.json` (8,183,319 bytes).
- Evidence: diagnostic version 5; 37 configured accounts and 37 authenticated Progression pages; 0 login failures; 0 diagnostic errors; 0 popup-guard blockers; 0 known promotional overlays detected/dismissed; 0 claim clicks; no claim-history, Progression-queue, or runtime-state writes.
- Visible card totals: 336 Delivered, 12 Locked, 503 Unknown, 0 Claimable. These are diagnostic hints only.
- `accounts_with_completed_rail_scan=0`, `inventory_consistency_across_accounts=false`, `completeness_established=false`, `delivery_status_established=false`, `live_popup_dismissal_established=false`. Do not present this artifact as a complete Progression inventory or month-end closeout.
- Original GitHub artifact #15274752804 expires 2026-12-12; external backup retained by user.

### Diagnostic workflow disposition
- Reviewed `.github/workflows/progression-diagnostic-once.yml` and `docs/progression-monthly-verification.md` on `prod`.
- Decision: retain the manually dispatched, read-only workflow. It is the documented evidence-capture path for future month-end verification; retiring it now would remove a useful tool before the December closeout.
- The workflow requires explicit `confirm_read_only=true`, checks `prod`, shares the `rewards-claimer` concurrency group, and does not permit claims or runtime-state writes.
- December clos

### Comment 28 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7399186777
## 4-Dec-2026 — Recovery dispatcher #328 transient GitHub API failure; bounded retry PR prepared

### Incident and diagnosis
- Primary run #3974 / ID `47233181771` completed successfully on `prod`: 37/37 accounts, 169 confirmed claims, zero actual failures, zero unconfirmed claims; email delivered.
- Immediate Recovery Dispatcher #328 / ID `47237566525` failed in `Verify the completed full-roster cycle and inspect retry candidates`.
- Exact failure: `GET /repos/fr3ak2511/CS-Rewards-Bot/actions/runs/47233181771/jobs?per_page=100` returned HTTP 502 `Server Error`; the action log showed `retries: 0`.
- The failure was a transient GitHub API/server response, not a claimer failure. The original attempt did not reach the dispatch step.

### Eligibility review and authorized rerun
- Re-read `runtime-state/bot_meta.json` (blob SHA `362f74a359bb3685b4d6133f47e63d9f2653f60a`) and the exact production recovery policy before rerunning.
- Saved Primary metadata matched source run `47233181771`; full roster was 37/37; failed full-claim retry IDs = 0.
- Exactly 8 current-reset Progression entries were eligible: all were source-matched to run `47233181771`, status `deferred`, had only the `Primary Run` slot consumed, and had not used `Immediate Progression Recovery`.
- User explicitly authorized rerunning #328. Only its failed job was rerun (job ID `144720468847`; new attempt job ID `144772507682`).
- Rerun succeeded and logged: `RECOVERY NEEDED: 8 current-reset deferred Progression account(s); include a queue-only inspection pass`.
- Decision outputs: failed-ID dispatch `false`; Progression queue-only `true`; count `8`.
- Exactly one `claim-recovery` repository dispatch was sent for source run `47233181771`.
- Receiver workflow run #3975 / ID `47252815985` started. Its lightweight preflight and run-mode gate passed; Master Claimer step is still in progress at this checkpoint. Final account outcomes and runtime-state persistence are pending; do not infer claims from dispatch or step start.

### API retry hardening PR
- PR #106: https://github.com/fr3ak2511/CS-Rewards-Bot/pull/106
- Branch: `fix/recovery-dispatcher-api-retries`
- Base: `prod` at `7de28cc0b3b505d8bbfc97be7e8a8be3ee503a0a`
- Exact head: `272a621fbedc077ad63c3d873a9b272b5ff9fd2b`
- Changed files only: `.github/workflows/recovery.yml`, `tests/test_recovery_policy.js`.
- Read-only API decision step now has 3 retr

### Comment 29 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7399253790
## 4-Dec-2026 — Immediate Progression Recovery #3975 completed; next queue slot is 12:05 IST

### Recovery result
- Receiver workflow #3975 / run ID `47252815985` completed successfully on `prod` SHA `7de28cc0b3b505d8bbfc97be7e8a8be3ee503a0a`.
- Runtime-state `bot_meta.json` now records `last_progression_recovery.timestamp=2026-12-04T08:09:43.154612` IST, `progression_queue_only=true`, 8 accounts processed, 7 confirmed Progression claims, 0 actual failures, 0 unconfirmed claims, and email sent.
- All 8 queue entries remain `deferred`: seven had a confirmed claim but the remaining scan was blocked by popup/overlay safety guards or incomplete carousel scanning; one had an empty scan that was not treated as proof of no reward. No entry is marked resolved.
- Accounts: SAGI2511 (...D1F3), Nick 11 11 (...9549), VENØMØùS (...1E03), ĞöKu (...3A12), B4BAE5FC4CACA8F7 (...A8F7), Mickypt 1 (...BD48), SAVAggEEEE (...7C4F), annu411 (...62E4).
- Current-reset attempted slots for these entries are `Primary Run` and `Immediate Progression Recovery`; `Promotional Check #1` remains unused.

### Next scheduled opportunity
- The external 12:05 IST run is slot `Promotional Check #1`.
- Production `master_claimer.py` explicitly reserves an unused promotional-check slot for pending Progression entries and passes the queued inspection into the promotional-only account path. Therefore, the 12:05 run is the next intended bounded Progression reinspection for these eight accounts, provided the external scheduler dispatches the slot and the workflow passes its freshness/preflight gates.
- This is not a full-roster failed-claim retry. It is a queued Progression reinspection alongside the promotional backup.
- If slot #1 does not run or cannot service the queue, slot #2 at 18:05 IST is the next configured promotional-check opportunity. Do not manually dispatch a second recovery pass.

### Safety and code status
- No manual runtime-state writes; the state update was committed by the established workflow protocol.
- PR #106 remains open and unmerged; no merge authorization.


### Comment 30 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7412633290
## 4-Dec-2026 — 12:05 / 18:05 checks reviewed; New Year 2027 Snowflake event identified

### Live GitHub state
- `prod` remains `7de28cc0b3b505d8bbfc97be7e8a8be3ee503a0a`; no production code change.
- `runtime-state` is now `0c8d5675212f2063f06c7ba393598cc89747d59d`, three automated commits ahead of the post-Primary baseline `3c29a931ab58fb5d99aafd220088bfa46e5bebd3`. Diff is limited to runtime data: `bot_meta.json`, `claim_history.json`, `grenade_balance_baselines.json`, `portal_claim_audit.json`. No manual runtime-state write.
- PR #106 remains open, ready for review, mergeable, not merged; head `272a621fbedc077ad63c3d873a9b272b5ff9fd2b`, base `prod` `7de28cc0b3b505d8bbfc97be7e8a8be3ee503a0a`. Exact-head PR run #1036 / ID `47252930297` passed; no reviews. No merge authorization.

### Promotional / Progression runs
- 12:05 IST Promotional Check #1: run #3976 / ID `47282474864`, success, 37 accounts, 0 claims, 0 failures, 0 unconfirmed; email sent. It serviced queued PP inspections: Nick 11 11 (...9549) and SAVAggEEEE (...7C4F) resolved after a complete captured-rail scan with no Claimable or Unknown cards. The remaining PP targets were not all resolved.
- 18:05 IST Promotional Check #2: run #3978 / ID `47335617735`, success, 37 accounts, 34 confirmed Store promotion claims, 3 already claimed, 0 failures, 0 unconfirmed; email sent. The observed offer was `Daily Snowflake` on all 37 accounts (34 claimed this run, 3 portal-claimed). The run summary reports 34 promotions and 0 event-reward claims.
- The 18:05 email HTML explicitly includes a `Promotional Offers` section: `Daily Snowflake`, seen on 37 accounts, `34 claimed · 3 already claimed`. It does not label this as the `New Year 2027` event, and the Copy Report's Event rewards field says `Not checked`.
- Scheduler runs #3977 and #3979 were no-op/skip runs; no additional claim execution was performed.

### Remaining Progression queue
- Six of the eight original deferred PP entries are now resolved by the existing captured-rail evidence rule (`no_claimable_in_captured_rail`). This is explicitly limited to the captured rail; it does not prove portal-wide inventory completeness.
- Two remain active and require manual attention:
  - SAGI2511 (...D1F3): four consecutive same overlay-blocked outcomes; queue remains deferred.
  - annu411 (...62E4): three consecutive empty scans; empty scan is not proof of no reward

### Comment 31 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7413401634
## 4-Dec-2026 — correction and evidence audit: Daily Snowflake claim vs New Year event currency

### Correction to previous checkpoint
- Withdraw the earlier inference that the Snowflake balance is spent on the New Year page's visible Luckyloon-priced items. Those items/prices are not evidence of Snowflake use.
- User's hypothesis is that the Store card and New Year page expose the same Daily Snowflake reward and share claim status. This is consistent with the run path and supplied screenshots, but the shared backend state has not yet been independently proven from a network/API response.

### Run #3978 / 18:05 IST — exact Store claim evidence
- Run #3978 / ID `47335617735`, job `145050209827`, succeeded on prod `7de28cc0b3b505d8bbfc97be7e8a8be3ee503a0a`.
- Artifact `15842347667` contains `run_artifacts/run_summary.json`, `run_artifacts/report.html`, and `debug_email.html`.
- 37/37 accounts processed. Summary's `promotions_observed_this_run`:
  - `Daily Snowflake`: observed on 37; 34 `claimed_this_run`; 3 `portal_claimed`.
  - `First Purchaser Pack`: observed on 7; 7 `unavailable`; zero claims.
- Each of the 34 Daily Snowflake account records shows card text `Daily Snowflake / 1/1 LEFT / Free`, button text `free`, `claimable_observed=1`, and status `claimed_this_run`. The log sequence is: claim clicked -> popup `Your rewards! / Daily Snowflake / Continue` -> popup guard dismissed -> `Promotion claim confirmed by portal: Daily Snowflake`.
- 3 accounts were already claimed in initial portal state (no click by this run):
  - RåsÜlGhüL (...F053), player ID `63989CEF5D15F053`
  - HareeshK (...F31B), player ID `A6DA56D3C46DF31B`
  - Gupta00001 (...F2DD), player ID `51001A5D6014F2DD`
  Runtime `portal_claim_audit.json` classifies these as `pre_existing_portal_claim`, actor `unknown_portal_actor`, source `promotion_initial_portal_state`.
- 34 confirmed by portal during run (display name / masked ID):
  - Freaksson (...E6D9)
  - FREAKv20 (...D7E6)
  - Umang1984 (...B91F)
  - SAGI2511 (...D1F3)
  - FREAK2511 (...7B36)
  - hgkme (...7B8F)
  - hgkme1 (...F01A)
  - ĦàmàśĞüřļ (...D02E)
  - Gvk9916 (...6061)
  - TõpĜüñ (...B2D8)
  - Nick 11 11 (...9549)
  - VENØMØùS (...1E03)
  - ĞöKu (...3A12)
  - retHèllGØD (...ED45)
  - DRSxSUJAN (...75C0)
  - Rètđ Kèñ (...C403)
  - LittleKane (...F932)
  - top silly (...2027)
  - LULLï (...0765)
  - SujanBckup (...E73F)
  - B4BAE5FC4CA

### Comment 32 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7416956659
## 4-Dec-2026 — PR #107 reporting-only implementation checkpoint

### Scope and user-confirmed reward model
The user clarified the complete reward ecosystem:
- Store → Daily Rewards-2: Gold Daily, Cash Daily, Luckyloon Daily (three standard Store daily rewards).
- Sidebar → Daily Rewards: separate 90-day login reward calendar.
- Store → Promotions Cards: dynamically discovered free promotions, including the observed Daily Snowflake.
- Progression Program: grenade-balance milestone rewards.
- Loyalty Program: LP/tier rewards.
- Temporary event page: Halloween / New Year 2027, with New Year Market linked through Store.

**Claim process must remain unchanged.** This checkpoint is report aggregation and one isolated read-only wallet observation only. No Market purchase/redemption automation. Paid Store/Battle Pass purchase bonuses awarding Snowflakes/RP/LP are excluded from free Temporary Rewards reporting; their impact is reflected only in the actual current wallet balance.

### PR #107 — current implementation
- PR: https://github.com/fr3ak2511/CS-Rewards-Bot/pull/107
- Branch: `feature/temporary-rewards-reporting`
- Base: `prod`
- Exact current head: `87f8849282ad57d9db289cc5ca69cbcbb0cfc483`
- Status: draft/open, mergeable, not merged.
- Changed files (8): `account_activity_report.py`, `master_claimer.py`, `portal_reporting_observer.py`, `docs/temporary-rewards-reporting.md`, `tests/test_account_activity_report.py`, `tests/test_master_claim_reporting.py`, `tests/test_portal_reporting_observer.py`, `tests/test_report_export.py`.

Reporting changes:
1. Dedicated Temporary Rewards summary groups by verified event/reward identity and supports portal-sourced event period and exact award quantity/unit.
2. Snowflake Balance groups exact portal-read values highest first; lists unreadable and not-checked accounts separately; never calculates or converts missing values to zero.
3. A separate read-only DOM observer uses the captured `shadow-balance` / `img[alt="Snowflake"]` component. It is called after existing reward processing. It performs one DOM read and does not navigate, click, refresh, dismiss popups, purchase, or claim.
4. Promotions summary now counts all free offer observations included by the Email V2 promotional section, while separating bot-confirmed this-run claims, already-claimed observations and unavailable offers. Paid/discounted offers remain exclud

### Comment 33 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7417350199
## 4-Dec-2026 — persistent Snowflake header selector verified from owner-supplied DOM

The owner clarified that the Snowflake count is visible beside/below the profile picture and persists regardless of the page. The supplied compact header HTML contains the adjacent pair:

`<img alt="Snowflake" class="size-6" ...><span class="pe-1.5 ...">1</span>`

This is distinct from the earlier Balance popup's `shadow-balance` wrapper. PR #107's read-only observer now:
- Finds the visible `img[alt="Snowflake"].size-6` immediately followed by a numeric `span.pe-1.5`.
- Restricts the candidate to the upper-right profile rail using viewport position and requires exactly one match, to avoid confusing New Year Market Snowflake prices with the wallet balance.
- Retains the uniquely identified `shadow-balance` popup read as a fallback.
- Returns unavailable rather than guessing when the match is absent/ambiguous.

Latest PR #107 head: `c09727c947e49638d302e64b566f4f51c7867491` (draft, unmerged).

Exact-head CI run #1068: https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/47375283303 — 560 Python tests + 34 Node tests passed; zero failures.

Remaining before merge: runtime-validate the compact-header selector on multiple authenticated accounts and viewport sizes; obtain Store → Promotions Cards response for Daily Snowflake's stable ID and exact awarded amount/unit; obtain authoritative New Year event ID and start/end metadata. No claim process, Market purchase or runtime-state was changed.

### Comment 34 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7417506434
## 4-Dec-2026 — scope simplification confirmed by owner

The owner has approved proceeding with the reporting changes without further Network/API response hunting. Exact per-claim Snowflake credit quantity is **not required** because the report reads the current Snowflake wallet directly from each account. Do not infer it from `1/1 LEFT`, claim counts, or purchase metadata.

Lean reporting scope:
- Reuse existing free Store Promotions observations and their verified reward titles/statuses.
- Add Temporary Rewards reporting for an event only when active temporary-event page context safely identifies it. Report event name and visible duration/countdown where available; otherwise show unavailable, never invent values.
- Read and group actual portal Snowflake balances using the owner-confirmed persistent profile-header image/number pair.
- Separate bot-confirmed claims, already-claimed observations, unavailable offers, unavailable wallet reads and not-checked accounts.
- Keep purchase-linked Snowflake/RP/LP bonuses and Market purchases/redemptions out of temporary reward automation/reporting; current wallet balance naturally includes credits from any source.

No more manual request-body hunting is required for this reporting slice. The 90-day `daily_rewards` endpoint has already been ruled out and the Battle Pass purchase-eligibility response is irrelevant to free temporary rewards.

PR #107 updated with this simplified scope and documentation. It remains draft/unmerged. Claim execution, retries, confirmations, Progression/Loyalty routines, recovery, scheduling, runtime-state and production workflows remain untouched.

### Comment 35 — fr3ak2511 — date unavailable
https://github.com/fr3ak2511/CS-Rewards-Bot/issues/27#issuecomment-7417941589
## 4-Dec-2026 — PR #107 merged; Temporary Rewards reporting implementation complete

### Merge / production state
- PR #107: https://github.com/fr3ak2511/CS-Rewards-Bot/pull/107
- Squash merge commit: `e050ea412412a4c338df2ef4a730305e852452fe`
- `prod` now points to `e050ea412412a4c338df2ef4a730305e852452fe`.
- `runtime-state` is unchanged at `0c8d5675212f2063f06c7ba393598cc89747d59d`.
- PR #107 is closed/merged. PR #106 remains open and untouched.

### Exact-head and post-merge validation
- Final pre-merge exact-head run #1088: https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/47379184078
- Post-merge production-branch regression run #1090: https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/47379431692
- Both passed: 566 Python tests + 34 Node scheduler/recovery tests, zero failures.
- Post-merge push triggered the Reward regression tests workflow only. No CS Hub Rewards Claimer run was dispatched; no claim-capable workflow was dispatched.

### What shipped (reporting-only)
1. Promotions aggregate now counts every free promotion observation represented in Email V2, separating confirmed this-run claims, already-claimed and unavailable counts. Paid/discounted offers stay excluded. Run #3978 fixture: 37 Daily Snowflake observations + 7 free unavailable offers = 44 free observations; 34 bot-confirmed, 3 already claimed, 7 unavailable.
2. Temporary Rewards is now populated from the existing filtered free Store Promotions observations; names and existing portal outcomes are reused. No new claim or discovery/click path was introduced.
3. A read-only temporary-page context observer finds a unique year-bearing visible link in the left navigation (e.g. New Year 2027) and shows the page label alongside free promotion reward details. If no unique candidate exists, the email says event context unavailable. The page label is contextual; it is not proof that every promotion was issued by that event.
4. Event countdown is shown only if it is visibly present in the same navigation item/container. No start/end date or duration is invented; otherwise event period is reported as not verified.
5. Snowflake Balance is read directly from the persistent profile header (owner-provided `img[alt="Snowflake"].size-6` + numeric `span.pe-1.5` pair) with upper-right location/uniqueness checks and the Balance popup DOM as a fallback. Values are grouped highest-first; unavaila
