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

A Store promotion may be the claim surface for a temporary event reward. The owner has now explicitly confirmed that the **Daily Snowflake** free card on Store and the matching card on the New Year event page share one underlying claim state: claiming from either surface updates the other. The reporting layer therefore links this exact reward to the matching New Year event cycle when both the authenticated New Year page context and a completed Store promotion scan are present. This is an owner-confirmed cross-surface relationship, not a provider-issued backend event/reward ID. The canonical report keys are the observed cycle route (for example, `new-year-2027`) and `daily-snowflake`. Other Store cards remain unlinked unless separately evidenced.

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

The Store Promotions scan is not a complete Temporary Event inventory scan. Its `promotion_summary_observations` remain under Promotions except for the narrowly owner-confirmed Daily Snowflake ↔ New Year shared claim relationship described below. A completed Store promotion scan must not set `temporary_reward_scan_completed`; it does not prove that all event rewards have been inventoried. When no verified Temporary Event reward observations or complete event inventory exist, **Temporary Rewards** is **Not checked / Verification unavailable**, not zero events/rewards. The system must never report **No active events** from a missing, incomplete or ambiguous scan.

### Snowflake balance

A separate read-only observer reads the account's visible Snowflake balance from the authenticated portal header. The owner supplied two DOM observations:

- The persistent profile header displays the Snowflake count on every page.
- Its copied snippet shows an `img[alt="Snowflake"].size-6` immediately followed by a sibling `span` with class `pe-1.5` containing the numeric balance.
- The Balance popup separately showed a `shadow-balance` container with two direct child spans; that remains a fallback only.

The observer first looks for exactly one visible image/number sibling pair in the upper-right profile rail. This position guard is intended to avoid mistaking Snowflake-priced New Year Market items for the wallet balance. If the header pair is absent or ambiguous, it may use the uniquely identified Balance popup container. It requires a non-negative integer and records source `portal_dom_header` plus an observation timestamp.

Missing, ambiguous, malformed or failed reads become **unavailable**; a login failure or an unattempted read remains **Not checked**. Neither case is converted to zero.

### Temporary event context and existing promotion results

The current Store free-promotion scanner remains the only source of free promotional reward names and outcomes. The report reuses its already-filtered `promotion_summary_observations`; it does not add another reward scan or change claim behaviour.

A separate read-only page-context observer looks for exactly one visible, year-bearing link in the left navigation rail. It uses the displayed label and route as the cycle identity (for example, `New Year 2027` + `/new-year-2027`). The cycle key is route-based, so a future `/new-year-2028` is a distinct event instance; the current year/name is not hardcoded as the only possible cycle. It does not navigate or click. If no unique year-bearing link exists, the report labels the event context unavailable.

**Owner-confirmed New Year / Daily Snowflake relationship**
- The New Year 2027 event began on **04-Dec-2026**. This date follows the owner's confirmation that **11-Dec-2026 was event day 8** (inclusive day count).
- Each Daily Snowflake daily grant awards **1 Snowflake**. The card's `1/1 LEFT` text is the available claim slot, not the reward quantity.
- The exact **Daily Snowflake** free Store promotion is the same claim record as the Daily Snowflake card on the New Year event page. The current generic Store promotion claim path is retained; no separate event-page click/claim flow is added.
- The screenshots show **25d 11h** remaining. The per-account portal countdown is reported as observed; an estimated end timestamp may be derived from its observation timestamp, but it is labelled **approximate / countdown-derived** because the timer is displayed only to hour precision.
- This relationship is deliberately narrow. A generic Free Store promotion is not attached to New Year merely because the event page is present. The event route/year must match the displayed New Year cycle and the promotion title must be exactly Daily Snowflake.
- Future event cycles are keyed separately. Detecting a future route such as `new-year-2028` does **not** carry forward the 2027 Daily Snowflake association. The 2027 cross-surface rule is explicitly scoped to `new-year-2027`; a future cycle needs fresh evidence/owner confirmation before the promotion is linked. No future start/end date is assumed until observed or supplied.

Daily Snowflake is represented once under **Temporary Rewards**, not duplicated as a Store Promotion and event reward. The live Snowflake wallet balance is a separate direct portal read. Do not derive it from daily grant count, purchase history or past balance. A player's balance may exceed the day-count baseline because purchases can add Snowflakes; balances must remain account-specific and directly observed.

The New Year Market contains Snowflake-priced products and paid purchase offers. Those are discretionary purchases, not free reward claims. The bot must not click, purchase or redeem them. Purchase bonuses such as additional Snowflakes/RP/LP are not counted as daily event rewards.

### Purchase-linked bonuses are excluded

Store purchase offers may grant Snowflakes, RP, LP or other currencies. These paid/discounted purchase-linked offers are not temporary free rewards and are not included in the Temporary Rewards discovery/claim summary. They can naturally affect the live wallet count, which is why the report reads the current balance directly.

New Year Market purchases and redemptions remain a manual decision for each clan member. The bot must never select, purchase or redeem a Market item.

## Grouping and presentation

- Temporary rewards are grouped by stable event identity and reward identity.
- **Email 3 uses one pivoted account table:** one row per account and one column per stable campaign/reward identity. The account name and masked Player ID suffix appear once per row.
- Each reward cell retains the portal state, bot-claim status, attribution, exact verified quantity/unit, and event tier/balance/threshold details when supplied by the portal.
- Campaign and reward names appear in the column headings. A separate **Campaign timing** section shows the event period/expiry and the freshest portal countdown once per campaign; it does not repeat timing in account cells. Reward-specific expiries remain clearly distinguished in that campaign block.
- On mobile, the pivot table remains a table with horizontal scrolling and a fixed account column; it does not become one stacked card per reward.
- The email shows the run/observation date once in the header. Full per-account observation timestamps and freshness diagnostics remain in the reporting snapshot/audit, not in email cells. The `Verification Unavailable` lifecycle diagnostic is not displayed as a reward state.
- Claims made by the bot this run are distinct from rewards already claimed when the account was first observed.
- Snowflake balances are grouped by exact portal-read value, highest first, in Copy Report/detail reporting; keep the wallet block out of the Mail 1 executive dashboard. Each group lists the account display name and masked Player ID suffix.
- Unavailable and not-checked accounts are listed separately.
- Daily Snowflake reward quantity is 1 Snowflake per confirmed daily grant. Wallet balances are not compared arithmetically to event day count because market spending and purchase bonuses can change the balance.

## Promotions observation-count correction

The Promotions summary must count every free offer observation that the Email V2 promotional section actually includes, including:

- `claimed_this_run`
- `portal_claimed` (already claimed on the initial portal read)
- `unavailable`, when the captured card proves it is a free offer
- actionable/pending free offers and a generic popup-blocked observation

Paid/discounted offers remain excluded. The summary separates total free-offer observations, claims confirmed by the bot during this run, already-claimed observations and unavailable observations. It must not count only the newly claimed subset as all observations.

## Integration and validation status

### Production baseline before this branch
- The read-only Snowflake header observer, existing Store free-promotion scanner and the separate temporary-event reporting model are present on production.
- The Store promotion scanner already discovers the Daily Snowflake card by its visible title and uses the existing safe Free/Claim → portal Claimed confirmation path. No claim-engine change is needed for this event.
- The event claimant remains configuration-driven (Halloween 2026 configuration); the current New Year work does not create a new claim adapter or discover/claim Market products.

### Current implementation branch
- Branch: `feat/new-year-daily-snowflake-reporting-20261211`, based on production SHA `f31fd95254bf2ebcade50e8a641f9698c781ecb3`.
- The exact Daily Snowflake promotion is reclassified into its matching New Year event only when the New Year route/name and completed promotion scan both agree.
- The daily grant is recorded as 1 Snowflake, with day-8-derived start date **04-Dec-2026**, per-account portal countdown, and a clearly labelled approximate end estimate.
- The linked promotion is removed from the Promotions snapshot when represented under the event, preventing duplicate rows/claims.
- Future New Year cycle keys remain route/year specific (for example, `new-year-2028` is not merged with `new-year-2027`).
- Missing or ambiguous event context is persisted as **Verification unavailable**; it is not reported as an ended event or proof that no events are active.
- Tests have been added for the owner-confirmed link, dynamic year/cycle identity, non-linking of unrelated promotions, single-count snapshot behaviour and countdown display. Exact-head CI is still pending.
- No claim engine, clicks, retries, purchase, scheduling or runtime-state changes are included.

### Evidence limits
- The user-provided screenshots establish the visible New Year Market products, the Daily Snowflake Claimed state, and the per-card `25d 11h` timer. The owner's explicit explanation establishes that the Store and event-page Daily Snowflake cards share one claim state and that a daily grant awards 1 Snowflake.
- No provider-issued event catalogue ID or reward API ID has been established. The report uses explicit canonical route/reward keys and records the owner-confirmed basis; it does not pretend those are provider identifiers.
- The Market product cards are Snowflake-priced/purchase offers and remain manual; the bot does not buy them.
- The current page observer is not a complete authenticated event catalogue. It cannot prove **No active events**. When the page inventory is not complete or the navigation context is unavailable/ambiguous, report **Event status could not be verified**.

The standard `daily_rewards` endpoint inspected previously is the separate 90-day login reward calendar; it contained Cash, LuckyLoon and game items, not Snowflake. It is not the source for Daily Snowflake. The wallet balance remains a direct read from the authenticated profile header.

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
