# WM Clan Member Portal — handover / checkpoint
**Checkpoint:** 13-Dec-2026 (IST)  
**Portal:** https://cs-hub-member-portal.vercel.app  
**Purpose:** Internal, non-commercial member self-service for WM Clan.  
**Branding:** Uses the owner-supplied WM War Machine artwork. Portal credit: “Created for WM Clan Members by FREAK2511”.

## Current state

The member portal is live on a separate Vercel project and separate Supabase project. It does not reuse the ACM SaaS project. The current Vercel production deployment was confirmed READY. Supabase Edge Function `member-portal-api` version 20 is active. Supabase security, performance and health checks returned no outstanding issues at the time of the earlier checkpoint.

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

## GitHub-native owner notifications — end-to-end delivery verified

The owner prefers GitHub Mobile notifications rather than a separate Web Push or paid email service. Android notifications are enabled; silent notifications in the Android notification shade are acceptable.

The portal adds a direct `@fr3ak2511` mention to newly created GitHub issues:
- New reward reports create a minimal public issue with the owner mention.
- New member-add requests also create a minimal public issue with the owner mention.
- Member-add issues contain only an opaque portal reference and date. Proposed Player ID, IGN, submitter identity, and private request details remain in the private Supabase portal.
- Reward issue text likewise excludes member identity, Player ID, login suffix, screenshots, session data, and private execution evidence.
- Both paths persist GitHub issue number/URL and sync status; a failed member-request sync can be retried from the private owner dashboard.

**Why mention rather than assign:** the GitHub App remains restricted to Metadata read and Issues write. GitHub's issue-assignee API states that assignees can be silently ignored unless the API caller has push access. Do not broaden repository permissions merely to force assignment. A direct `@fr3ak2511` mention generates a GitHub mention notification. See [GitHub notification defaults](https://docs.github.com/en/subscriptions-and-notifications/concepts/about-notifications) and [issue assignee API requirements](https://docs.github.com/en/rest/issues/assignees).

**Deployment:** Supabase Edge Function `member-portal-api` version 20 is active. Vercel production deployment `dpl_AryckHntQ1YUy16Y5FRJyioehd6T` is READY. The owner-only **SEND GITHUB NOTIFICATION TEST** action posts an idempotent comment on existing Issue #165 using the portal GitHub App installation token and verifies the bot actor.

**Owner-console usability update (13-Dec-2026):** The production owner-console control previously labelled **LOCK CONSOLE** is now labelled **LOG OUT**. The existing admin_logout handler is unchanged: it revokes the current owner session, clears the browser session token and returns to the portal login screen. On mobile, **LOG OUT** remains fixed at the bottom-right while the owner console is open, so it remains accessible while scrolling through approvals and roster controls. The change is front-end only; no Supabase schema, Edge Function, member access, reward submission or bot behavior changed. The UI was verified on the live production alias: homepage, app.js and styles.css returned HTTP 200; the WM artwork URL returned HTTP 200; the new label, mobile CSS and existing logout handler were confirmed.

**Branding asset dependency:** The current deployment loads the WM War Machine image from the previous immutable Vercel deployment host cs-hub-member-portal-7h80jnq6g.vercel.app. Keep that deployment available unless the image is first migrated into the current deployment or another durable asset location.

**Successful delivery evidence (13-Dec-2026):** the owner tapped the test action once. The supplied Android notification-shade screenshot confirms a GitHub Mobile notification stating **`@wm-clan-member-portal[bot] mentioned you`** on `fr3ak2511/CS-Rewards-Bot #165`. The notification preview contains the test marker `WMHUB-NOTIFICATION-TEST-20261213` and the portal notification-test text. A corresponding Gmail notification also appeared, but GitHub Mobile is the critical successful channel. This confirms the actual bot-authored direct-mention route from the portal GitHub App to the owner's GitHub Mobile notifications. The first test of the owner's personal account was not a valid test of this route and is superseded by this successful bot-authored test.

The GitHub-native notification mechanism is therefore **implemented and delivery-tested successfully**. Do not build Web Push merely to duplicate this working channel. The old **ENABLE ALERTS** browser control is not background push; it supports foreground polling only while the owner console is visible. No Web Push service worker/subscription or email provider is configured.

## ChatGPT hourly issue triage — active on Go plan; first run not yet verified

The owner chose to remain on ChatGPT Go and accept hourly detection rather than move to an eligible plan for event-triggered Gmail automation.

An active ChatGPT scheduled task named **WM Clan Issue Triage** is configured:
- Automation ID: `Automation_48a55a18aee48191825f0a2b0c4bee5b`
- Cadence: hourly (`RRULE:FREQ=HOURLY`), timezone `Asia/Kolkata`.
- It looks for newly created open issues in `fr3ak2511/CS-Rewards-Bot` from the previous two hours that are WM Clan member-portal reward reports or member-add requests.
- It excludes pull requests, existing issues, documentation/maintenance issues, and the notification-test comment.
- It compares issue numbers with prior task runs and is instructed to process each eligible issue only once. If prior-run history cannot establish whether an issue was handled, it must report uncertainty rather than duplicate the investigation.
- For each new eligible issue, it fetches the issue and comments, then attempts to retrieve the corresponding private portal record through the separate Supabase project (`kkuucwcavbjiaupcvgpx`) using its opaque `WMHUB` reference, only if the required connected tools and permissions are available.
- It investigates relevant repository code, tests, workflow runs and available private evidence, then prepares a private triage report containing the issue link, report type, checks performed, evidence, likely cause or unresolved questions, recommended next action, and whether owner input is required.
- The task is read-only. It must not modify code, create branches or PRs, alter roster data, post public comments, merge, deploy or take other external action.
- If private Supabase data is inaccessible, it must say so explicitly and must not infer member identity or private details from the public issue.
- It should not send an unnecessary update when there are no new eligible issues.

**Status at this checkpoint:** the automation is enabled and its schedule is active. Its next check was shown as 13-Dec-2026 at 00:55:58 IST. No completed run was recorded when checked. Therefore the task configuration is confirmed, but successful hourly detection and private-record retrieval have not yet been validated by an actual run. Detection is not instant; a new issue may wait until the next hourly check. Do not describe the ChatGPT investigation path as fully proven until its first eligible issue is actually processed and the output is reviewed.

The task's GitHub connector access and Supabase private-record access are separate from the portal's GitHub App integration. A working GitHub notification does not by itself prove ChatGPT can read the private Supabase record.

## Genuine member submission validation — 13-Dec-2026

Both genuine member-facing submission paths have now passed the live end-to-end test. No synthetic or fake public tickets were created.

### Reward issue — PASS
- A genuine **Luckyloon Daily** report dated **12-Dec-2026** was submitted through the live member portal.
- Private Supabase reward_issue_reports row saved with status **pending**.
- GitHub sync status: **created**; the private row links to [Issue #167](https://github.com/fr3ak2511/CS-Rewards-Bot/issues/167).
- The public issue was created by wm-clan-member-portal[bot], includes the direct owner mention, and contains only the opaque portal reference, reward name and issue date. It excludes member identity, Player ID, suffix and execution evidence.
- The owner supplied an Android notification-shade screenshot showing the portal bot notification for Issue #167.
- The issue currently has no comments. The private record has no attached execution evidence and no owner notes.

### New-member request — PASS
- A genuine new-member request was submitted through the live portal.
- Private Supabase member_add_requests row saved with status **pending**.
- GitHub sync status: **created**; the private row links to [Issue #168](https://github.com/fr3ak2511/CS-Rewards-Bot/issues/168).
- The public issue was created by wm-clan-member-portal[bot], includes the direct owner mention, and contains only the opaque portal reference and submitted date. Proposed Player ID, IGN, submitter identity and private details remain in Supabase.
- The same Android notification-shade screenshot shows a separate portal bot notification for Issue #168.
- The issue currently has no comments.
- No approval was performed and no production roster change was made. Owner review and the separate controlled roster-change PR process remain required.

### Combined test result
The following chain is now validated for both request types:
1. Member submits through the live portal.
2. The corresponding private Supabase record is created.
3. GitHub issue is created by the portal GitHub App.
4. Private record stores the matching GitHub issue number, URL and created sync state.
5. The public issue contains the expected owner mention and does not expose private member data.
6. The owner receives a separate GitHub Mobile notification.

The portal submission/notification gate that previously blocked the clan announcement is satisfied. The announcement draft may now be released at the owner's discretion. Do not promise that a submitted reward report proves a bot defect or that a member request automatically changes the production roster.

### Reward investigation remains open — Issue #167
- The member report is not proof that Luckyloon Daily failed to claim.
- Its private record currently has no execution evidence (log_evidence is null) and no owner investigation notes.
- Production scheduled workflow run [#4028](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48981264131) completed at approximately 01:13 IST on 13-Dec-2026, but the Master Claimer step was skipped because a post-reset full-roster cycle had already run and no eligible first recovery remained. This run does not establish the claim state for the reporting member/reward.
- The production code documents individual live inspection of Gold, Cash and Luckyloon cards; a claim is counted only after the named card changes to Claimed/on-cooldown state. Regression tests cover the case where a card remains Free after attempted clicks and is marked unconfirmed/retryable.
- Owner investigation is still required. Correlate the 12-Dec Mail 1 report and the relevant run/account evidence before deciding whether this is a missed claim, an unconfirmed attempt, or another observation/timing issue. Do not create a code PR unless evidence establishes a bot defect.

### ChatGPT issue-triage status
- The hourly WM Clan Issue Triage task is active.
- Its first recorded run completed and successfully retrieved the private Supabase record for Issue #165 (Gold Daily); it correctly treated the report as unconfirmed and did not make external changes.
- In this conversation, a separate immediate read-only review was performed for Issues #167 and #168: issue details/comments, exact private-record links and sync states were checked. This was not recorded as a scheduled automation run.
- Next scheduled check was shown as 13-Dec-2026 01:55:58 IST. Its next scheduled pass should independently discover/deduplicate the two newer issues. Detection remains hourly, not instant.

## Operating boundaries

- Keep this portal independent of ACM resources.
- Do not expose the bot repository path, bot internals, credentials, GitHub private key, complete roster or other members' records in the portal UI.
- Do not place Player IDs or private execution evidence in public GitHub issues. Issue #165 is the privacy template.
- Keep member reports and owner notes private in Supabase; the public GitHub issue is only a minimal pointer for issue tracking.
- Do not auto-publish the earlier rejected `Daily` test ticket.
- No claim-capable bot workflow, reward claim logic, scheduling, runtime-state, claim history, or bot source code was changed as part of this portal integration checkpoint.
- The bot repository's proposed change is documentation-only.

## Next actions

1. Investigate Luckyloon Daily Issue #167 privately using the 12-Dec Mail 1 screenshot and matching account/run evidence. Do not infer a missed claim from the member report alone.
2. Review pending member request Issue #168 in the private owner console. Approval does not modify production roster; any approved addition must follow a separate reviewed/merged roster PR.
3. Verify the next scheduled hourly ChatGPT triage run discovers Issues #167 and #168 exactly once; the first recorded run already confirmed private Supabase retrieval on Issue #165.
4. Keep the older rejected Daily test ticket unpublished.
5. The genuine submission and owner-notification gate is passed; the clan-facing announcement draft can now be released by the owner.

## Checkpoint verification summary

| Area | State |
|---|---|
| Portal production deployment | READY |
| WM War Machine branding | Deployed |
| Fixed reward dropdown and API validation | Deployed |
| GitHub App connection | Verified |
| GitHub Issue creation | **Genuine reward Issue #167 and member request Issue #168 both created and linked** |
| Public issue privacy boundary | **Verified on genuine Issues #167 and #168** |
| Reward submission path | **End-to-end passed; Issue #167 remains pending investigation** |
| New-member submission path | **End-to-end passed; Issue #168 remains pending owner review** |
| Separate GitHub Mobile notifications | **Received for both #167 and #168** |
| Existing test ticket retention | Preserved |
| New-member roster PR automation | Not implemented |
| GitHub @mention owner-alert route | **End-to-end delivery verified; Android GitHub notification received** |
| ChatGPT WM Clan issue triage | **Active hourly task on Go; first recorded run (#165) retrieved private Supabase data; #167/#168 manual review completed, next scheduled pass pending** |
| Reliable background Web Push | Not implemented; not currently required |
| Email notifications from portal | No portal email provider configured; Gmail notification observed via GitHub integration |
