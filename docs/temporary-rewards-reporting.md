# Temporary Rewards and Snowflake reporting — report-only scope

## Purpose

Add a dedicated **Temporary Rewards** category and a grouped **Snowflake Balance** summary to the existing email and Copy Report. The canonical account-activity renderer is shared by both outputs, so the same event/reward names, event period, account counts and balance groups appear consistently.

## Reporting input contract

The report layer accepts temporary event reward observations in each account result under `temporary_rewards`:

- `event_id`, `event_name`
- `reward_id`, `reward_name`
- `status`: `claimed_this_run`, `portal_claimed`, `available`, `unavailable`, or an explicit pending/unknown outcome
- `event_period` or portal-sourced `event_start_at` / `event_end_at`
- Optional `time_remaining`
- Required evidence fields: `source` beginning with `portal_` and `observed_at`

An event/reward observation without a portal source and observation timestamp is omitted from the Temporary Rewards summary. The report never invents an event name or event period.

Snowflake balance input is accepted under `snowflake_balance`:

```json
{
  "status": "observed",
  "value": 25,
  "source": "portal_dom_header",
  "observed_at": "2026-12-04T20:01:00+05:30"
}
```

The value must be a non-negative integer, the source must begin with `portal_`, and an observation timestamp is mandatory. Calculated/derived values are rejected. Missing readings are labelled **Not checked**; unreadable or invalid readings are labelled **unavailable** and are never converted to zero.

## Grouping and presentation

- Temporary rewards are grouped by stable event identity and reward identity. The report shows the event name, reward name, claim-state counts and event period. It distinguishes claims made during this run from rewards already claimed before the run.
- Snowflake balances are grouped by exact portal-read count, highest balance first. Each group lists the account display name and masked Player ID suffix. Unavailable and not-checked accounts are listed separately.
- The latest portal observation timestamp is shown. No balance is inferred from the number of Daily Snowflake claims or purchase activity.
- The existing Promotions observation total is parsed using the numeric count preceding the phrase, including the word `reportable`; it no longer silently reports zero for strings such as `1 reportable offer observation(s)`.

## Explicit exclusions

This work does **not** alter Store reward discovery, reward selection, claim clicks, retries, portal claim confirmation, Progression/Loyalty execution, recovery queues, scheduling, runtime-state, or production workflow dispatch.

It does not automate or recommend New Year Market purchases. Clan members choose and redeem Market items themselves.

## Integration status / evidence gate

This change supplies the report model and rendering contract. The current production source does not yet populate `temporary_rewards` or `snowflake_balance`. A separate read-only portal adapter must be implemented only after the authenticated New Year/Store DOM or Fetch/XHR evidence establishes the stable balance counter, event identity and authoritative event-period source. Until that adapter is verified and connected, the email correctly shows the new categories as **Not checked**; it must not fabricate data from screenshots, Store card prices or claim counts.

Production enablement requires tests for the authenticated page fixture and confirmation that the new observer does not interact with any claim or purchase controls.
