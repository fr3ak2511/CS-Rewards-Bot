# Generic temporary event reward discovery

## Current verified state

The reusable event claimant is already separate from the permanent grenade-based Progression Program. It accepts multiple active entries from `event_rewards_config.json`, enforces start/end windows, reads the balance and tier ladder, checks the exact tier/button before clicking, and counts a claim only after the portal shows the tier as Delivered.

The current event integration is **configuration-driven, not auto-discovered**. The configuration must supply the programme name, slug, programme ID, points label, start/end timestamps, cycle and optional expected tier count. The current page adapter also uses the verified Halloween card selector (`div.relative.rounded-lp-card`). `event_closeout.py` is a one-time Halloween closeout and is not a generic event lifecycle manager.

The public `https://hub.vertigogames.co/events` page is a news/announcement listing. It is not evidence of an authenticated account reward-programme directory or of a programme discovery API.

## New Year 2027 reporting is not event-programme auto-discovery

The New Year event page route is `/new-year-2027`; the owner confirmed the same Daily Snowflake free reward/claim state appears on both that page and the Store Promotions surface. The current reporting work uses the observed year-specific route as the cycle key and `daily-snowflake` as a canonical reporting reward key. The owner states that each daily grant awards 1 Snowflake, with the event starting 04-Dec-2026 and a per-account countdown visible on the portal. The countdown is reported directly and any calculated end timestamp is explicitly approximate because the visible timer has hour-level precision.

The claim path remains the existing generic Store promotion flow. It already discovers the Daily Snowflake card and confirms the card's Claimed state after a claim click. The New Year Market tiles are Snowflake-priced purchases, not free claims; they remain manual and the bot must not buy/redeem them. Wallet balance remains a separate direct portal read; it is not derived from the daily reward count or purchase history.

This does **not** enable a general New Year event-programme claimant, multi-event catalogue discovery, or a claim path for Market products. A future route such as `/new-year-2028` gets its own event cycle key, but the Daily Snowflake cross-surface mapping is confirmed for `/new-year-2027` only. A future cycle needs fresh evidence before that reward linkage is enabled; dates and reward relationships are not carried forward by assumption.

## Why automatic discovery is not enabled yet

A New Year 2027 authenticated page context and screenshots are now available, and the owner confirmed that the Store's Daily Snowflake free card shares claim state with the matching New Year event-page card. This supports a narrow **reporting-only** association for that exact reward. It does not establish an authoritative authenticated event-catalog response, stable multi-event directory contract, provider-issued programme/reward IDs, or a complete inventory of event reward tiers. Guessing an undocumented API or treating every event page/Market item as a claimable programme could direct the bot to an unrelated purchase or reward control. That is not acceptable for code that clicks reward buttons across the roster.

The Halloween 2026 event expired on 5 November 2026. It cannot serve as a live end-to-end fixture for a future programme.

## Target design

1. **Discover, do not infer.** Read the portal's canonical authenticated event-programme registry or explicit event cards. A candidate must expose a stable programme ID, route/slug, name, start/end times, point label, and cycle/season identifier. Do not manufacture missing fields from a title.
2. **Normalize into a common descriptor.** Convert verified source data into the existing event-programme schema. Support multiple simultaneously active programmes and deduplicate by stable programme ID plus cycle.
3. **Use a UI adapter per verified layout.** Reuse the current tier-card adapter only when its card structure and threshold markers match. Unknown page layouts are discovery-only: log a diagnostic and do not click.
4. **Preserve claim safeguards.** Require a readable balance, unique thresholds, sufficient balance, an exact visible/enabled Claim control in its own tier card, safe popup state, and a Delivered confirmation. Any ambiguity fails closed.
5. **Keep programme history independent.** Store confirmed claims by account, programme ID, cycle and threshold. Expiry closes the active view but never deletes historical claim ledgers.
6. **Make discovery observable.** Record candidate source, parsed metadata, unsupported-layout reason, duplicate/ambiguous IDs, and discovery timestamp in the run artifact. Do not place credentials, cookies or full account identifiers in the artifact.

## Required evidence to implement the generic portal adapter

For a future event-programme claimant, the remaining requirement is an authenticated, authoritative event inventory (API response or stable DOM listing) with provider-issued programme ID, route/slug, name, start/end timestamps, point/currency label and cycle identifier. A tiered reward page additionally needs the exact tier IDs/thresholds and reward/button state. The capture must omit request headers, cookies, tokens and private account details.

Do not ask the owner to repeat evidence already supplied for New Year 2027. That evidence supports the exact Daily Snowflake reporting association above, but it does not provide a full programme catalogue or a verified adapter for purchasing/redeeming Market items.

The real fixture is needed to identify the canonical source and verify whether an existing tier-card adapter can be reused. After an adapter is implemented, the offline suite must cover: complete empty inventory versus incomplete scan; one and multiple active programmes; future and expired programmes; duplicate IDs; missing or malformed metadata; unknown page layout; duplicate thresholds; balance/threshold inconsistency; popup obstruction; click ambiguity; Delivered confirmation; expiry; and idempotent per-cycle history.

## Release rule

Do not enable automatic event discovery in production until the discovered programme metadata and its page adapter pass the offline tests and a monitored live validation on a real temporary event. Until then, the existing configured event engine remains fail-closed and does not guess new event routes.
