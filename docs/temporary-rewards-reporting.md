# Temporary Rewards and Snowflake reporting — report-only scope

## Purpose

Add a dedicated **Temporary Rewards** category and a grouped **Snowflake Balance** summary to the existing email and Copy Report. The shared account-activity renderer keeps both outputs aligned.

The existing reward workflows remain authoritative. This work observes portal state for reporting; it does not change reward discovery, eligibility, claim selection, clicks, retries, confirmations, purchases, recovery, scheduling, or runtime-state.

## Reward ecosystem boundaries

Keep the following programmes separate in reporting:

1. **Store — Daily Rewards-2:** the three established daily Store rewards (Gold Daily, Cash Daily, Luckyloon Daily).
2. **Daily Rewards page:** the separate 90-day login reward track and its extra reward.
3. **Store — Promotions Cards:** dynamically discovered free promotional cards, such as Daily Snowflake.
4. **Progression Program:** grenade-balance milestone rewards.
5. **Loyalty Program:** purchase-linked Loyalty Points and Loyalty reward tiers.
6. **Temporary Events:** time-limited programmes/pages such as Halloween and New Year 2027.

A Store promotion may be the claim surface for a temporary event reward. It should be classified as Temporary Rewards only when a verified event/reward identity links it to that event. A year-bearing sidebar link is a separate page-context observation, not proof that every Store card belongs to that event. A title heuristic such as "Daily ..." is not sufficient. Until the portal supplies an explicit event ID/name plus reward ID/name (and portal source/timestamp), retain the existing Promotions classification rather than guessing.

## Reporting input contract

### Temporary reward observations

The report layer accepts portal-sourced observations under each account result's `temporary_rewards` list:

- `event_id`, `event_name`
- `reward_id`, `reward_name`
- `status`: `claimed_this_run`, `portal_claimed`, `already_claimed`, `available`, `claimable`, `unavailable`, or an explicit pending/unknown outcome
- `event_period` or portal-sourced `event_start_at` / `event_end_at`
- Optional exact `reward_quantity` / `quantity` / `amount` and `reward_unit` / `currency_name` when already present in the existing safe observation; this is informational, not a prerequisite for reporting.
- Optional `time_remaining`
- Required evidence fields: `source` beginning with `portal_` and `observed_at`

Observations without a portal source and timestamp are rejected. Event names, quantities and dates must not be inferred from the reward title, the `1/1 LEFT` availability label, screenshots of unrelated items, claim counts or purchase bonus metadata.

The Store Promotions scan is not a Temporary Event inventory scan. Its `promotion_summary_observations` remain under Promotions unless each reward has an explicit event ID/name and reward ID/name. A completed Store promotion scan must not set `temporary_reward_scan_completed`. When no verified Temporary Event reward observations or explicit event scan exist, **Temporary Rewards** is **Not checked**, not zero events/rewards. Campaign context is nested inside the **Temporary Rewards** category and does not change that inventory status.

### Snowflake balance

A separate read-only observer reads the account's visible Snowflake balance from the authenticated portal header. The owner supplied two DOM observations:

- The persistent profile header displays the Snowflake count on every page.
- Its copied snippet shows an `img[alt="Snowflake"].size-6` immediately followed by a sibling `span` with class `pe-1.5` containing the numeric balance.
- The Balance popup separately showed a `shadow-balance` container with two direct child spans; that remains a fallback only.

The observer first looks for exactly one visible image/number sibling pair in the upper-right profile rail. This position guard is intended to avoid mistaking Snowflake-priced New Year Market items for the wallet balance. If the header pair is absent or ambiguous, it may use the uniquely identified Balance popup container. It requires a non-negative integer and records source `portal_dom_header` plus an observation timestamp.

Missing, ambiguous, malformed or failed reads become **unavailable**; a login failure or an unattempted read remains **Not checked**. Neither case is converted to zero.

### Temporary event context and existing promotion results

The current Store free-promotion scanner remains the only source of free promotional reward names and outcomes. The report reuses its already-filtered `promotion_summary_observations`; it does not add another reward scan or change claim behaviour.

A separate read-only page-context observer looks for exactly one visible, year-bearing link in the left navigation rail. It uses the link's displayed label and route as a page-context observation (for example, a dynamic sidebar label such as `New Year 2027`). It does not navigate or click. If no unique year-bearing link exists, the report labels the event context unavailable. If a countdown is present in the same navigation item/container, it is shown as time remaining; otherwise duration is marked not verified.

The report nests this page context inside **Temporary Rewards** as campaign metadata (for example, **Campaign: New Year 2027**), with the explicit qualifier **reward linkage not established**. The campaign name is not a second category and does not attribute Store promotions to that campaign. A promotion is shown as a Temporary Reward only when the reward observation itself contains explicit event and reward identity. In particular, the name `Daily Snowflake` is not enough to attach it to New Year 2027. Until that exact relationship is supplied by the portal, Daily Snowflake remains under Promotions. This avoids double-counting and false event attribution.

No balance is inferred from Daily Snowflake claims, Store purchase bonuses, Battle Pass eligibility, or any arithmetic against past balances.

### Purchase-linked bonuses are excluded

Store purchase offers may grant Snowflakes, RP, LP or other currencies. These paid/discounted purchase-linked offers are not temporary free rewards and are not included in the Temporary Rewards discovery/claim summary. They can naturally affect the live wallet count, which is why the report reads the current balance directly.

New Year Market purchases and redemptions remain a manual decision for each clan member. The bot must never select, purchase or redeem a Market item.

## Grouping and presentation

- Temporary rewards are grouped by stable event identity and reward identity.
- The summary shows event name, reward name, claim-state counts, verified event period, and exact per-claim quantity/unit when supplied by the portal.
- Claims made by the bot this run are distinct from rewards already claimed when the account was first observed.
- Snowflake balances are grouped by exact portal-read value, highest first. Each group lists the account display name and masked Player ID suffix.
- Unavailable and not-checked accounts are listed separately.
- The latest portal observation timestamp is shown.

## Promotions observation-count correction

The Promotions summary must count every free offer observation that the Email V2 promotional section actually includes, including:

- `claimed_this_run`
- `portal_claimed` (already claimed on the initial portal read)
- `unavailable`, when the captured card proves it is a free offer
- actionable/pending free offers and a generic popup-blocked observation

Paid/discounted offers remain excluded. The summary separates total free-offer observations, claims confirmed by the bot during this run, already-claimed observations and unavailable observations. It must not count only the newly claimed subset as all observations.

## Integration and validation status

Implemented on the feature branch:

- Shared Email / Copy Report summary fields for Temporary Rewards.
- Exact award quantity/unit display support when authoritative portal fields are supplied.
- Snowflake balance grouping and unavailable/not-checked separation, rendered as a first-class **Snowflake Wallet Balance** section in both Email and Copy Report. It explicitly distinguishes direct wallet reads from Daily Snowflake claim activity.
- Active campaign metadata nested under Temporary Rewards, without inferring a relationship to Store promotion cards.
- Read-only Snowflake header observer, called after existing reward processing in the full-claim, promotional-only and backup-reconciliation paths.
- Complete free-promotion observation counts, separate from bot-confirmed claims.
- Regression tests for report aggregation and the read-only observer.

Still awaiting authenticated portal evidence before event-specific population:

- The Store **Promotions Cards** response/DOM for Daily Snowflake and its actual award quantity/underlying reward identity.
- The New Year 2027 event metadata response/DOM for authoritative start/end dates and its stable event identity.
- Confirmation that the Store Daily Snowflake claim surface and the New Year page display are the same underlying reward/claim record.

The standard `daily_rewards` endpoint inspected previously is the separate 90-day login reward calendar; it contained Cash, LuckyLoon and game items, not Snowflake. It is not the source for Daily Snowflake.

Until the authenticated fixture establishes the missing event metadata and quantity, the event-specific category must show **Not checked** rather than fabricating a name association, quantity or event period. The read-only balance observer may still populate Snowflake Balance independently.

## Explicit exclusions and release gate

This work does **not** alter:

- Store reward discovery or claim method.
- Reward selection, click targets, claim retries or portal confirmation.
- Daily, Progression or Loyalty execution.
- Event claim execution or the configured Halloween tier adapter.
- Recovery queues/policy, scheduling, concurrency, runtime-state, claim history or production workflow dispatch.
- New Year Market purchases/redemptions.

The new wallet observer uses a single read-only DOM query after the existing reward work. It does not navigate, click, refresh, dismiss a popup or mutate page state. Observer failures are isolated from the claim result.

Do not merge or deploy until:
1. The Promotions Cards and New Year event fixtures are reviewed.
2. Reward identity, amount/unit and event dates are supported by those fixtures.
3. The observer is tested against multiple authenticated account layouts and a full-roster output fixture.
4. Exact-head regression tests and a final no-claim-flow-change review pass.

Market spending remains entirely manual for clan members.
