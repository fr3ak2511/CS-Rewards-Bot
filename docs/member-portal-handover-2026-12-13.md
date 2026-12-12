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

## Notifications — NOT COMPLETE

The owner reports that no notifications have been received.

The current deployed **ENABLE ALERTS** control is only a browser Notification API permission request. The current page code:
- polls the owner dashboard every 30 seconds only while the owner console is visible and the page is not hidden;
- sends a browser notification only when the pending queue count increases after an initial queue baseline has been loaded; and
- requires browser notification permission to have been granted.

There is **no Web Push service worker/subscription flow**, no background push delivery, and no email provider configured. Consequently, this implementation is not a dependable notification system when the tab is backgrounded, suspended, or closed. A notification may also not be emitted for requests that already existed when the owner console first loaded.

Do not describe notifications as complete. Next implementation should be a genuine Web Push flow (service worker, owner-device subscription, server-side VAPID credentials and secure push delivery), designed to avoid a paid notification vendor. Test on the owner's Android browser with the portal installed/open as required by that browser. Email notification remains unavailable until a provider and credentials are explicitly configured.

## Operating boundaries

- Keep this portal independent of ACM resources.
- Do not expose the bot repository path, bot internals, credentials, GitHub private key, complete roster or other members' records in the portal UI.
- Do not place Player IDs or private execution evidence in public GitHub issues. Issue #165 is the privacy template.
- Keep member reports and owner notes private in Supabase; the public GitHub issue is only a minimal pointer for issue tracking.
- Do not auto-publish the earlier rejected `Daily` test ticket.
- No claim-capable bot workflow, reward claim logic, scheduling, runtime-state, claim history, or bot source code was changed as part of this portal integration checkpoint.
- The bot repository's proposed change is documentation-only.

## Next actions

1. Implement real Web Push notifications and test delivery on the owner's phone, including a new reward report and a new-member request. Keep email marked unavailable until configured.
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
| Reliable background notifications | Not implemented |
| Email notifications | Not configured |
