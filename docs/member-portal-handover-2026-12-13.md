# WM Clan Member Portal — handover / checkpoint
**Checkpoint:** 13-Dec-2026 (IST)  
**Portal:** https://cs-hub-member-portal.vercel.app  
**Purpose:** Internal, non-commercial member self-service for WM Clan.  
**Branding:** Uses the owner-supplied WM War Machine artwork. Portal credit: “Created for WM Clan Members by FREAK2511”.

## Current state

The member portal is live on a separate Vercel project and separate Supabase project. It does not reuse the ACM SaaS project. The current Vercel production deployment was confirmed READY. The Supabase Edge Function `member-portal-api` is deployed at version 16. Supabase security, performance and health checks returned no outstanding issues at the time of this checkpoint.

The portal contains a private member area and private owner console. Members can report a reward issue, request a new member, and view the current published daily-status screenshot. Owner functions include ticket review, member-request review, roster access controls, daily screenshot publishing and owner passphrase rotation.

## Member access and request rules

- Member login uses the last four characters of the Player ID to match the approved roster. Exactly one approved match is required. IGN is not required for login.
- The approved roster currently contains 37 members; the existing production roster remains the source of truth.
- Reward issue reports collect only a reward selection and issue date. Member identity is attached server-side from the authenticated session. Do not add screenshot or arbitrary attachment uploads to reward reports; investigation uses private server-side evidence.
- The reward dropdown is fixed and backend-validated. Current allowed values:
  - Daily Reward
  - Gold Daily
  - Cash Daily
  - Luckyloon Daily
  - Progression Program
  - Loyalty Program
  - Daily Snowflake
- Arbitrary reward names are rejected by the API/database constraint. Add new event rewards only after confirming their canonical in-game/reporting name.
- New-member requests collect the proposed Player ID and IGN for private owner review. Approval does not yet automatically create and merge a production roster PR; the roster change remains a separate controlled step.
- Four-character suffix matching is a convenience identity gate, not strong authentication. Keep failed-login throttling, ambiguity rejection and per-member submission limits enabled.

## GitHub App integration — verified

A dedicated GitHub App named **WM Clan Member Portal** was created and installed under the `fr3ak2511` account with access restricted to the one selected repository and the Issues permission set to Read and write. Metadata remains read-only. Its App ID and downloaded PEM private key are stored as Supabase Function Secrets under:
- `GITHUB_APP_ID`
- `GITHUB_APP_PRIVATE_KEY`

Secret values and private-key contents must never be copied into this repository, issue comments, browser code, or handover documents.

The owner-console **VERIFY GITHUB LINK** action returned a successful connection confirmation for the intended repository, Issues write permission, and one selected repository. The earlier `Not Found` fault was caused by the backend using the ChatGPT GitHub connector's installation ID instead of discovering the installation belonging to this custom app. The backend was corrected to discover the custom app's installation for the owner account.

### Verified end-to-end issue creation

A member-submitted **Gold Daily** report dated 12-Dec-2026 successfully created and linked:
- [GitHub Issue #165](https://github.com/fr3ak2511/CS-Rewards-Bot/issues/165)
- Portal reference: `WMHUB-67FE9619-5E00-4699-85FF-2561666867F2`
- GitHub issue title: `[WM Clan member report] Gold Daily — 2026-12-12 — 67FE9619`

The issue was created by the dedicated GitHub App bot. It contains only the opaque portal reference, reward name and issue date. It excludes member name, Player ID, login suffix, screenshots, session information and private execution evidence. The issue text explicitly says a member report is not proof of a failed claim; the owner must investigate using private evidence.

At checkpoint, the portal database had two reward tickets:
- **Gold Daily:** pending owner investigation; GitHub sync status `created`; linked to Issue #165.
- **Daily:** the earlier test ticket; portal status `rejected`; GitHub sync status `not_synced`. It was intentionally not published.

A member-submitted report must not create a code PR automatically. Create a code-fix PR only after investigation confirms a bot defect and a code change is justified. The owner retains PR review/approval authority.

## GitHub-native owner notifications — implemented; delivery test pending

The owner prefers GitHub Mobile notifications rather than a separate Web Push or paid email service. Android notifications are enabled; the owner is comfortable with notifications arriving silently in the Android notification shade.

The portal now adds a direct `@fr3ak2511` mention to newly created GitHub issues:
- New reward reports create a minimal public issue with the owner mention.
- New member-add requests also create a minimal public issue with the owner mention.
- Member-add issues contain only an opaque portal reference and date. Proposed Player ID, IGN, submitter identity, and private request details remain in the private Supabase portal.
- Reward issue text likewise excludes member identity, Player ID, login suffix, screenshots, session data, and private execution evidence.
- Both paths persist GitHub issue number/URL and sync status; a failed member-request sync can be retried from the private owner dashboard. Member request submitters and the owner dashboard can see the created GitHub issue link/status.

**Why mention rather than assign:** the GitHub App remains restricted to Metadata read and Issues write. GitHub's issue-assignee API states that assignees can be silently ignored unless the API caller has push access. Do not broaden repository permissions merely to force assignment. A direct `@fr3ak2511` mention creates a GitHub `mention` notification and subscribes the owner to the conversation. See [GitHub notification defaults](https://docs.github.com/en/subscriptions-and-notifications/concepts/about-notifications) and [issue assignee API requirements](https://docs.github.com/en/rest/issues/assignees).

**Deployment/checkpoint:** Supabase Edge Function `member-portal-api` version 20 is active. Vercel production deployment `dpl_FfC8KRcauauzB5dnrWCcrEdn2E2m` is READY and the production alias resolves. The owner/member UI displays GitHub links/status; owner retry is available for failed member-add notification sync. A new owner-only **SEND GITHUB NOTIFICATION TEST** action is deployed; it posts a single idempotent comment on existing Issue #165 using the portal GitHub App installation token and confirms the comment author is `wm-clan-member-portal[bot]`. It does not create another issue or alter portal tickets.

**Why the first test did not count:** the attempted test comment was posted using the owner's personal GitHub connection as `fr3ak2511`. This did not test the portal bot as the actor, so its missing notification is not evidence that the bot-authored mention route fails.

**Delivery validation remains pending:** the owner must open the portal, refresh, open Owner Console and tap **SEND GITHUB NOTIFICATION TEST** once. Then verify the comment on Issue #165 is bot-authored and check GitHub Mobile → Notifications plus the Android notification shade. A silent notification counts as success. If the bot-authored mention exists but no notification arrives, inspect Direct Mentions push preferences, repository read access and the issue's subscription state before considering Web Push. The next genuine reward submission and new-member request must also be observed end-to-end after this bot-authored test passes.

The old **ENABLE ALERTS** browser control is not background push; it only supports foreground polling notifications while the owner console is visible. No Web Push service worker/subscription or email provider is configured. These are intentionally not being built unless GitHub-native notifications fail a real delivery test.

## Operating boundaries

- Keep this portal independent of ACM resources.
- Do not expose the bot repository path, bot internals, credentials, GitHub private key, complete roster or other members' records in the portal UI.
- Do not place Player IDs or private execution evidence in public GitHub issues. Issue #165 is the privacy template.
- Keep member reports and owner notes private in Supabase; the public GitHub issue is only a minimal pointer for issue tracking.
- Do not auto-publish the earlier rejected `Daily` test ticket.
- No claim-capable bot workflow, reward claim logic, scheduling, runtime-state, claim history, or bot source code was changed as part of this portal integration checkpoint.
- The bot repository's proposed change is documentation-only.

## Next actions

1. Complete the bot-authored GitHub mention notification test from Owner Console. Then validate one genuine reward report and one genuine member-add request end-to-end. Build Web Push only if this GitHub-native route fails; keep email marked unavailable until configured.
2. Add the GitHub Issue link/status and safe retry handling to the member/owner portal; retain failed portal tickets for retry rather than losing them.
3. Design the new-member approval → roster PR workflow as a separate gated integration. No production roster change until owner approval and a reviewed/merged PR.
4. Investigate Gold Daily Issue #165 privately. Do not infer a missed claim from the member report alone.
5. Leave the rejected Daily test ticket unpublished.

## Checkpoint verification summary

| Area | State |
|---|---|
| Portal production deployment | READY |
| WM War Machine branding | Deployed |
| Fixed reward dropdown and API validation | Deployed |
| GitHub App connection | Verified |
| GitHub Issue creation | Verified with Issue #165 |
| Public issue privacy boundary | Verified on Issue #165 |
| Existing test ticket retention | Preserved |
| New-member roster PR automation | Not implemented |
| GitHub @mention owner-alert route | Implemented; bot-authored notification test pending |
| Reliable background Web Push | Not implemented / not currently required |
| Email notifications | Not configured |
