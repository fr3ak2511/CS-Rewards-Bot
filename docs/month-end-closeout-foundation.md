# Month-end Progression + Loyalty closeout — implementation foundation

**Checkpoint:** 10-Dec-2026  
**Base:** current `prod`  
**Scope:** engineering design and acceptance contract only. This change does not alter production claim execution.

## Objective

At the final calendar-day closeout, establish for every configured account that:

1. the complete currently available Progression reward chain was inspected;
2. every Loyalty tier was inspected;
3. only rewards explicitly observed as claimable were eligible for a claim attempt;
4. every attempted claim was confirmed by the portal on the same reward/card/tier;
5. no currently claimable reward remains; and
6. all evidence is fresh on the closeout date.

A `COMPLETE` outcome means the above evidence exists for the full authoritative roster. Any missing, partial, stale, ambiguous, blocked, failed, or unconfirmed evidence means `ATTENTION_REQUIRED`. Locked and unreached rewards are not failures and must not be clicked.

## Existing production components

| Component | Existing capability | Limitation for closeout |
|---|---|---|
| `progression_monthly_verification.py` | Read-only full-roster reconciliation of v5 Progression diagnostic artifacts, card statuses, same-day snapshots and Grenade balance | Requires source flags `completeness_established=true` and `delivery_status_established=true`; current diagnostic explicitly sets both false. Correctly refuses COMPLETE. |
| `.github/workflows/progression-diagnostic-once.yml` | Manual, read-only diagnostic; shared `rewards-claimer` concurrency; emits diagnostic and monthly-verification JSON artifacts | It does not claim rewards and cannot establish the missing portal-wide completeness flags. |
| `progression_claim_safety.py` | Guarded Progression claim orchestration; one card at a time; portal state transition required; no retry of unconfirmed click | Not a month-end full-roster closeout coordinator. |
| `loyalty_rewards.py` | Reads visible Loyalty tier cards; identifies known tier names; only a unique enabled card-bound action can be clicked; same-tier Delivered transition is used for confirmation | Current capture evidence is a visible-card snapshot. The existing tests explicitly document a zero-purchase case where only four initial carousel cards are visible. There is no demonstrated all-nine-tier, start-to-end, stable inventory proof in the monthly workflow. |
| `tests/test_loyalty_rewards.py` | Parser, identity, ambiguity, disabled-action and claim-confirmation tests | Does not establish full carousel traversal and complete nine-tier coverage for every roster account. |

## Required engineering sequence

### Phase A — read-only inventory evidence

**Progression**
- Preserve the current v5 diagnostic's fail-closed semantics.
- Do not set completeness flags from a completed horizontal scroll alone.
- Establish a defensible inventory source (validated portal/API evidence or a separately verified complete UI inventory contract).
- Keep exact card identity, threshold, status, evidence sources and observation timestamps.
- A missing or conflicting card status remains Unknown.

**Loyalty**
- Add a dedicated read-only full-tier scanner; do not infer unseen tiers from the profile LP fraction.
- Observe carousel start and end, traverse every horizontal position, and retain stable tier identity across the scan.
- Reconcile the observed set against the nine known tier identities: Iron, Bronze, Silver, Gold, Platinum, Diamond, Master, Challenger and Grand Master.
- Require unique tier identity and threshold; duplicate, missing, unknown or conflicting tiers block completeness.
- Record each tier's status: Delivered, Claimable, Locked, Cooldown, No Visible Action or Unknown.
- A visible card with no action is not automatically Delivered or Locked.
- Require a stable second pass (or equivalent source-backed inventory consistency evidence) before marking the tier inventory complete.

### Phase B — controlled claim-and-confirm

- Run only after Phase A inventory is complete for the account.
- Claim only an explicit, unique, enabled Claim/Free control bound to the exact tier/card.
- Re-read the same card/tier after the click.
- Record a claim as confirmed only when that same identity transitions to explicit Delivered.
- A click, disappearance, toast without identity, timeout, or changed page is not confirmation.
- Never retry an unconfirmed click automatically. Mark it ATTENTION_REQUIRED for review.
- Rescan the account after confirmed claims and require zero remaining Claimable cards/tiers.
- Locked, cooldown, unreached and genuinely unavailable rewards are not claim failures.

### Phase C — unified full-roster closeout report

One account row must contain independent Progression and Loyalty outcomes, not a combined ambiguous status. Include:
- full roster coverage denominator and processed count;
- masked Player ID and captured display name;
- source artifact/run IDs and closeout-date timestamps;
- Progression card inventory and status totals;
- Loyalty tier inventory and status totals;
- each attempted claim and its same-card/portal confirmation evidence;
- remaining claimable, unknown, blocked, stale and incomplete items;
- Grenade balance as supporting evidence only (never as proof of reward delivery).

Overall status:
- `COMPLETE`: every configured account has complete fresh PP and Loyalty inventories; every attempted claim is portal-confirmed on the same reward; zero claimable items remain; no unresolved evidence gaps.
- `ATTENTION_REQUIRED`: any account is missing, partial, stale, blocked, ambiguous, contains Unknown, retains Claimable rewards, or has an unconfirmed attempt.

The report must never turn missing evidence into zero, treat a click as a claim, or treat a locked/unreached milestone as a failed reward.

## Test matrix required before enabling any claim path

1. Full roster (37 accounts) with complete PP + all nine Loyalty tiers and no claimable rewards.
2. One missing account, duplicate Player ID suffix, duplicate tier identity or missing tier.
3. Progression rail not starting at zero, not reaching end, hitting scan cap, unstable signatures or conflicting statuses.
4. Loyalty carousel not at start/end, scan cap, unstable order, duplicate threshold, unknown tier or missing tier.
5. Claimable PP and Loyalty rewards; verify only the exact eligible target is selected.
6. Same-card Delivered confirmation succeeds; wrong-card Delivered does not.
7. Click timeout, lost session, ambiguous toast, stale DOM and portal confirmation missing.
8. Locked, unreached, cooldown and no-visible-action states do not trigger claims.
9. Partial roster, stale date, wrong monthly cycle, timezone boundary and non-month-end date.
10. Repeated evaluation is deterministic and does not mutate source artifacts, claim history, queues or runtime state.
11. Email/report failure does not falsely advance closeout completion or reporting cursors.
12. Full regression suite and CI on the exact proposed merge commit.

## Deployment and operational safety

- Keep this feature separate from normal morning/afternoon/evening claim runs.
- Use a dedicated month-end workflow with the same `rewards-claimer` concurrency group; queue rather than cancel an active claim owner.
- First deploy and exercise read-only inventory collection. Do not enable claims until the complete inventory evidence is reviewed and the controlled claim path has its own passing tests.
- Do not dispatch a claim-capable workflow to test formatting or diagnostics.
- Do not modify live `claim_history.json`, `bot_meta.json`, Progression queues, or runtime-state during development tests.
- Final closeout evidence must be freshly observed on the actual last calendar day of the month. Earlier December tests are engineering validation, not December completion evidence.

## Current conclusion

The existing Progression monthly verifier is a useful read-only foundation, not a completed closeout. Loyalty currently lacks demonstrated full-tier inventory coverage in the monthly workflow. The next implementation increment must therefore establish complete read-only PP and Loyalty inventory evidence before connecting the existing safe claim helpers. Do not merge a change that merely relaxes the current completeness gates.

## Increment implemented in this branch

A pure, read-only `loyalty_monthly_verification.py` evaluator and focused unit tests have been added on this feature branch. The evaluator accepts a future full-carousel diagnostic artifact and refuses completion unless every configured account has two fresh, stable snapshots covering all nine known tiers, with start/end traversal evidence and consistent cycle identity. Claim attempts require same-tier portal Delivered evidence. Claimable, Unknown, No Visible Action, missing, stale or inconsistent evidence remains attention-required.

**Important:** this is the evidence validator, not the Selenium carousel collector and not a claim runner. The current `capture_loyalty_snapshot` still captures visible cards only; no workflow is wired to manufacture the new complete-scan metadata yet. The evaluator is not integrated into production reporting or claim execution. Its unit tests must pass in PR CI before this increment can be considered validated.
