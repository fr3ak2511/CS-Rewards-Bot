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

**Deployment:** Supabase Edge Function `member-portal-api` version 20 is active. Vercel production deployment `dpl_5GzRc8LhWjEtXqsRySMWVKwGqBLn` is READY. The owner-only **SEND GITHUB NOTIFICATION TEST** action posts an idempotent comment on existing Issue #165 using the portal GitHub App installation token and verifies the bot actor.

**Owner-console usability update (13-Dec-2026):** The production owner-console control previously labelled **LOCK CONSOLE** is now labelled **LOG OUT**. The existing admin_logout handler is unchanged: it revokes the current owner session, clears the browser session token and returns to the portal login screen. On mobile, **LOG OUT** remains fixed at the bottom-right while the owner console is open, so it remains accessible while scrolling through approvals and roster controls. The change is front-end only; no Supabase schema, Edge Function, member access, reward submission or bot behavior changed. The UI was verified on the live production alias: homepage, app.js and styles.css returned HTTP 200; the WM artwork URL returned HTTP 200; the new label, mobile CSS and existing logout handler were confirmed.

**Branding asset dependency:** The current deployment loads the WM War Machine image from the previous immutable Vercel deployment host cs-hub-member-portal-7h80jnq6g.vercel.app. Keep that deployment available unless the image is first migrated into the current deployment or another durable asset location.

**Successful delivery evidence (13-Dec-2026):** the owner tapped the test action once. The supplied Android notification-shade screenshot confirms a GitHub Mobile notification stating **`@wm-clan-member-portal[bot] mentioned you`** on `fr3ak2511/CS-Rewards-Bot #165`. The notification preview contains the test marker `WMHUB-NOTIFICATION-TEST-20261213` and the portal notification-test text. A corresponding Gmail notification also appeared, but GitHub Mobile is the critical successful channel. This confirms the actual bot-authored direct-mention route from the portal GitHub App to the owner's GitHub Mobile notifications. The first test of the owner's personal account was not a valid test of this route and is superseded by this successful bot-authored test.

The GitHub-native notification mechanism is therefore **implemented and delivery-tested successfully**. Do not build Web Push merely to duplicate this working channel. The old **ENABLE ALERTS** browser control is not background push; it supports foreground polling only while the owner console is visible. No Web Push service worker/subscription or email provider is configured.

## ChatGPT hourly issue investigation and GitHub triage — write-enabled

The owner chose to remain on ChatGPT Go and accept hourly detection rather than move to an eligible plan for event-triggered automation.

The existing task was updated in place; no duplicate task was created:
- **Task:** WM Clan Issue Investigation & Triage
- **Automation ID:** `Automation_48a55a18aee48191825f0a2b0c4bee5b`
- **Cadence:** hourly (`RRULE:FREQ=HOURLY`), timezone `Asia/Kolkata`; schedule and enabled state were preserved.
- **Discovery:** finds new eligible open member-portal issues from the previous two hours and also checks older open portal issues that do not yet have an initial triage comment. Pull requests, documentation/maintenance items, unrelated issues and notification-test comments are excluded.
- **Deduplication:** checks prior run history and issue comments. The first investigation comment uses an issue-specific hidden marker (`WMHUB-AUTO-TRIAGE:ISSUE-N:V1`). It must not repost the same investigation unless new evidence materially changes the conclusion.
- **Private record lookup:** validates the exact opaque `WMHUB` reference against `reward_issue_reports` or `member_add_requests`, and verifies the GitHub issue number, URL and sync state in the separate Supabase project (`kkuucwcavbjiaupcvgpx`). It may inspect minimum necessary linked private evidence but must not expose member identity, Player ID, IGN, suffix, private UUIDs or evidence in any public GitHub content.
- **Investigation:** examines production source, regression tests, relevant scheduled workflow runs/jobs/logs/artifacts and private execution evidence. Mail 1/Gmail evidence is checked when available; missing evidence must be stated, never assumed.
- **GitHub writes now permitted:** the task may post evidence-backed investigation comments, add/remove existing repository labels and update an eligible issue's open/closed state. It must re-fetch each issue after writes and verify the comment, labels and state. Public comments include an owner mention only when owner action/input is needed.
- **Current existing labels only:** `bug` for confirmed bot defects (remain open for owner-approved fix); `question` + `help wanted` for inconclusive reports or owner input; `help wanted` for member requests awaiting owner review. Exact duplicates may receive `duplicate`; final verified resolutions may be closed as completed; definitively no-action findings may be closed as not planned. `invalid` is reserved for malformed/spam/out-of-scope tickets, and `wontfix` requires an explicit owner decision. Preserve unrelated labels and do not invent labels.
- **Authority boundary:** no code/PR/branch/merge/deployment, claim run/dispatch, bot schedule/retry/recovery change, runtime-state or claim-history mutation, Supabase write, member approval/rejection, or production roster change. Those still require owner approval and separate controlled processes.
- If a private record or required evidence is inaccessible, report that limitation, use question/owner-input classification, and leave the issue open. A successful workflow or dispatched click alone is never proof of claim completion.

**Existing automation validation:** its earlier recorded run processed Issue #165 under the previous read-only instructions and successfully retrieved the private Supabase record. The new write-enabled instructions are saved and the task remains enabled. The next scheduled check was shown as **13-Dec-2026 01:55:58 IST**. Detection remains hourly, not instant.

**Immediate GitHub write exercise (13-Dec-2026):** the updated instructions were executed in this conversation against Issues #167 and #168. This was not a completed scheduled automation run; background execution remains to be verified independently.
- [Issue #167](https://github.com/fr3ak2511/CS-Rewards-Bot/issues/167): one marked investigation comment posted; labels `question` and `help wanted` verified; issue remains OPEN. Finding: inconclusive; private record lacks execution evidence/owner notes, and no matching 12-Dec Mail 1 message was found in the connected Gmail search. Owner input is requested.
- [Issue #168](https://github.com/fr3ak2511/CS-Rewards-Bot/issues/168): one marked investigation comment posted; label `help wanted` verified; issue remains OPEN pending owner review. No approval or roster change was made.
- Both comments were authored through the connected GitHub `fr3ak2511` account (not the portal bot); their bodies identify the activity as ChatGPT automated triage and include `@fr3ak2511` for in-thread owner accountability. A self-mention is not treated as proof of a separate GitHub notification. No private member identifiers or evidence were posted.

## Genuine member submission validation — 13-Dec-2026

Both genuine member-facing submission paths have now passed the live end-to-end test. No synthetic or fake public tickets were created.

### Reward issue — PASS
- A genuine **Luckyloon Daily** report dated **12-Dec-2026** was submitted through the live member portal.
- Private Supabase reward_issue_reports row saved with status **pending**.
- GitHub sync status: **created**; the private row links to [Issue #167](https://github.com/fr3ak2511/CS-Rewards-Bot/issues/167).
- The public issue was created by wm-clan-member-portal[bot], includes the direct owner mention, and contains only the opaque portal reference, reward name and issue date. It excludes member identity, Player ID, suffix and execution evidence.
- The owner supplied an Android notification-shade screenshot showing the portal bot notification for Issue #167.
- One automated triage comment is now present on Issue #167, authored through the connected `fr3ak2511` GitHub account (not the portal bot). It applies `question` and `help wanted`; the issue remains OPEN. The private record has no attached execution evidence and no owner notes.

### New-member request — PASS
- A genuine new-member request was submitted through the live portal.
- Private Supabase member_add_requests row saved with status **pending**.
- GitHub sync status: **created**; the private row links to [Issue #168](https://github.com/fr3ak2511/CS-Rewards-Bot/issues/168).
- The public issue was created by wm-clan-member-portal[bot], includes the direct owner mention, and contains only the opaque portal reference and submitted date. Proposed Player ID, IGN, submitter identity and private details remain in Supabase.
- The same Android notification-shade screenshot shows a separate portal bot notification for Issue #168.
- One automated triage comment is now present on Issue #168, authored through the connected `fr3ak2511` GitHub account (not the portal bot). It applies `help wanted`; the issue remains OPEN.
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
- Production scheduled workflow run [#4028](https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/48981264131) was created at approximately 19:13 IST on 12-Dec-2026, but the Master Claimer step was skipped because a post-reset full-roster cycle had already run and no eligible first recovery remained. This run does not establish the claim state for the reporting member/reward.
- The production code documents individual live inspection of Gold, Cash and Luckyloon cards; a claim is counted only after the named card changes to Claimed/on-cooldown state. Regression tests cover the case where a card remains Free after attempted clicks and is marked unconfirmed/retryable.
- Owner investigation is still required. Correlate the 12-Dec Mail 1 report and the relevant run/account evidence before deciding whether this is a missed claim, an unconfirmed attempt, or another observation/timing issue. Do not create a code PR unless evidence establishes a bot defect.

### ChatGPT issue-triage status
- The task is now **write-enabled** for evidence-backed GitHub issue comments, existing-label updates and justified open/closed state changes. It remains prohibited from bot code/PR/deployment changes, claim execution, Supabase writes, member approval/rejection and roster changes.
- The earlier scheduled run for Issue #165 verified private Supabase retrieval under the previous read-only prompt.
- The new write-enabled prompt was exercised immediately in this conversation: [Issue #167](https://github.com/fr3ak2511/CS-Rewards-Bot/issues/167) now has a marked investigation comment plus `question` and `help wanted`, remains OPEN and awaits owner evidence; [Issue #168](https://github.com/fr3ak2511/CS-Rewards-Bot/issues/168) now has a marked investigation comment plus `help wanted`, remains OPEN and awaits owner review.
- The immediate writes were performed directly in this conversation from the saved task instructions. They are not yet proof that the scheduled background task itself can independently perform GitHub writes.
- The next scheduled check was shown as **13-Dec-2026 01:55:58 IST**. Verify that pass discovers/deduplicates correctly and has the required GitHub/Supabase access. Detection remains hourly, not instant.

## Member-view privacy and API hardening — 13-Dec-2026

### Production changes
- Latest Vercel production deployment: `dpl_5GzRc8LhWjEtXqsRySMWVKwGqBLn` — **READY**, alias https://cs-hub-member-portal.vercel.app.
- Supabase Edge Function `member-portal-api` version **22** is ACTIVE.
- The member-facing **My support history** and **Your roster requests** cards no longer display GitHub issue URLs/numbers, GitHub sync status, or owner-only notes. They now display the request/reward, submitted date, a member-safe status and a short explanation.
- Member API history responses now return only member-safe reward/request fields. They exclude `admin_notes`, `github_issue_number`, `github_issue_url` and `github_sync_status`.
- Member submission responses no longer return GitHub issue links/numbers/sync metadata. Member-facing confirmation says the request is saved and awaiting owner review; it does not expose the internal notification mechanism.
- Member daily-status response now includes only the report date and signed image URL. It no longer exposes storage object path, original filename or owner notes.
- Login response profile was minimised to the member's own display name and last-four suffix; member UUID is not returned.
- Owner-console reward and member-request queue retains the GitHub links, issue numbers, sync state/error and owner notes. This change did not remove owner functionality.
- Removed the remaining inline style attribute from the member request history heading to align with the deployed Content Security Policy. Existing security headers were retained.

### Backend reliability hardening
- The configured rate-limit pepper was verified to be present, at least 32 characters, and not the static fallback. The Edge Function no longer has a static fallback: missing/short configuration now fails closed instead of silently weakening rate-limit fingerprints.
- Preflight duplicate-group checks returned zero existing collisions.
- Added partial unique index `reward_issue_reports_one_active_member_reward_date` on member + normalized reward + issue date while status is pending/investigating. Concurrent duplicate inserts now return HTTP 409 with a safe member-facing message.
- Added partial unique index `member_add_requests_one_pending_per_requester` so concurrent requests cannot create multiple pending requests for the same submitter. Concurrent duplicates return HTTP 409 with a safe message.
- Existing pending-player uniqueness protections remain in place. Existing portal members, reports, requests and their GitHub issue references were not modified.

### Full review results
- All portal public tables have RLS enabled. No RLS policies exist, and direct table grants are limited to `service_role`; neither `anon` nor `authenticated` has direct table privileges. The Edge Function uses the service role only after validating the public API key and a hashed member/owner session. The nine Supabase “RLS enabled, no policy” findings are INFO-level in this service-role-only design; do not add broad public policies merely to silence the linter.
- The `daily-status` Storage bucket is private, limited to 2 MB, and restricted to JPEG/PNG/WebP. No public Storage policies exist; the Edge Function provides short-lived signed URLs after session validation.
- Security headers verified on the production page: CSP, HSTS, nosniff, no-referrer, frame denial and restrictive permissions policy.
- No inline style attributes remain in the live HTML/JavaScript under the current CSP.
- Supabase health advisor returned no findings. Security advisor returned the nine INFO-level RLS/no-policy notices described above. Performance advisor returned three INFO-level unused-index notices (`portal_sessions_member`, `portal_admin_sessions_admin_id_idx`, `daily_status_snapshots_created_by_idx`); these were not removed because usage data is still sparse and they may support future owner/session workflows.
- Rate-limit pepper configuration and login-attempt time indexes are present. The current database is small; no 30-day-old login-attempt rows were present at review time.
- Frontend JavaScript syntax passed. A render-level test injected fake GitHub URLs, issue numbers and owner notes into sample member objects and confirmed none appeared in member history HTML. A separate render-level check confirmed owner-console GitHub issue links remain available.
- Production homepage, `app.js`, `styles.css` and the WM artwork asset all returned HTTP 200. This is a source/render/HTTP verification, not a real browser login test as a clan member; owner/member live UI smoke testing remains recommended.

### Remaining product and operations gaps
1. **New-member roster PR generation is not implemented.** Issue #168 is only a tracking request. Owner approval still does not create a branch/PR or update the production roster. This remains the next major integration.
2. **Portal source is not currently Git-linked.** The Vercel deployment metadata does not show a Git source, and PR #166 is documentation-only; it does not contain the portal source code. The deployed source is retained in Vercel deployment files, but a dedicated standalone portal repository is recommended for durable version control, code review, rollback and reproducible deployments. Keep it separate from ACM and do not assume the bot repository owns the portal source.
3. **Member history is capped.** The API currently returns the latest 10 reward reports and latest 5 roster requests, without pagination/load-more. This is acceptable at current volume but should be improved before history grows.
4. **Member login remains last-four-only.** Unique roster matching, per-code/IP throttling and short-lived server-validated sessions are in place, but the last four characters are not a strong identity factor. Consider a second invite PIN or one-time verification if the portal expands beyond the trusted clan use case.
5. **Operational notifications:** GitHub Mobile notifications are verified for both genuine ticket types. Portal browser notifications remain foreground/owner-console polling; no Web Push service worker or portal email provider is configured. ChatGPT issue triage is hourly, not instant.
6. **Duplicate-submission concurrency is now covered** at database level for active reward duplicates and one pending member request per submitter. Future changes to status lifecycle must preserve the partial-index predicates or update them deliberately.

## 13-Dec-2026 hourly triage scheduler catch-up

- The saved hourly task's 01:55:58 IST occurrence did not appear in its recorded run history. The task remained enabled, but its recorded last run was still the earlier read-only pass and its next-run timestamp remained stale.
- The saved task was manually invoked through `run_now` in the current conversation. The inline catch-up pass listed all open WM Clan portal issues and applied marker-based deduplication.
- Issue #165 had only notification-test comments and no `WMHUB-AUTO-TRIAGE:ISSUE-165:V1` marker. The manual pass retrieved the exact private record, checked the production Store reward implementation/tests and workflow run #4028, then posted one evidence-backed investigation comment and applied existing `question` + `help wanted` labels. The issue remains OPEN and inconclusive pending owner evidence. No private identifiers were posted.
- Issues #167 and #168 already had their V1 investigation markers and correct labels. The manual pass did not post duplicate comments or change their labels/status.
- After the catch-up, the recurring VEVENT DTSTART was reset to the next hourly slot while preserving `FREQ=HOURLY`, timezone `Asia/Kolkata` and `condition_watch` mode.
- **Next scheduled occurrence: 13-Dec-2026 02:55:58 IST.**
- This catch-up is a verified manual inline execution; it is NOT a verified scheduled background run. The next scheduled occurrence must be inspected in Automation run history to prove that the scheduler executes independently.

## Owner approval → automatic roster PR → portal activation — 13-Dec-2026

### Owner decision is the only human gate
- The owner console's **APPROVE REQUEST** action records the owner's approval. It does not directly insert a portal member or add the ID to the bot roster.
- The existing hourly **WM Clan Issue Investigation & Triage** automation detects the approved private request on its next pass. Hourly polling is not instant; the next scheduled pass shown after this update is **13-Dec-2026 07:55:58 IST**.
- The owner console's **REJECT** action records status=rejected. The automation then posts a privacy-safe final issue comment and closes the tracking issue as not planned. No roster branch/PR, CSV edit or portal-member row is created.

### Automated approval workflow
1. Read only the exact approved request, matched to its opaque portal reference, GitHub issue number and URL.
2. Validate the requested Player ID against the existing roster and portal-member records. The production bot's CSV loader accepts a trimmed, non-empty Player ID string; it does not impose a 16-character hexadecimal-only format. The confirmed game ID format in request #168 is therefore not rejected on appearance alone.
3. Check that the full Player ID is not already in `players.csv`/portal_members and that its last-four suffix is unique for portal login. A suffix collision or other ambiguity blocks the process and requires owner attention; it never overwrites another member.
4. Create a dedicated branch from `prod`, change only `players.csv`, and add exactly one row for the approved ID with `has_loyalty=true`.
5. **Loyalty default:** every portal-approved new ID is added with `has_loyalty=true` by default. The current 37 production roster entries were checked and all currently have `true`. Existing rows/flags are not rewritten.
6. Create one PR targeting `prod`, tied to the portal request issue. Persist the PR number, URL, branch, head SHA and state privately in `member_add_requests`.
7. **Same-run CI handling:** immediately after creating the PR, ChatGPT checks the exact diff/base/head and required CI state in the same automation execution. If checks are pending, it polls every 30 seconds for up to 10 minutes in that same run. It does not wait another hour just to perform the first CI check.
8. If **Reward regression tests** and all required checks finish green during that same-run window, ChatGPT re-fetches the PR/diff/head and merges immediately using an allowed method with the expected head SHA, then continues roster verification and portal activation in the same run. If checks fail or the diff/head is unsafe, it does not merge. If checks are still genuinely pending after 10 minutes, it leaves the PR open for the next hourly pass to resume.
9. On a later pass for an already-open PR, ChatGPT checks immediately and merges/completes in that same pass as soon as all checks are green; it does not wait for another hourly cycle after success is already visible.
9. ChatGPT re-fetches `players.csv` from `prod` and verifies the exact row and Loyalty flag. Only after that does it create the matching `portal_members` record (status=approved, last-four suffix and submitted IGN), after rechecking full-ID and suffix uniqueness.
10. The member request is then marked triage-resolved, its tracking issue gets a final privacy-safe comment and is closed. Portal access is enabled only after the production roster and private portal-member record are both verified.

### Rejection and blocked cases
- A rejected request never creates or merges a PR and never inserts a portal member.
- If the last-four login suffix is already owned, the approved request remains blocked; no member is overwritten and no access is enabled.
- If PR creation/CI/diff/merge/roster verification fails, the request remains open and approved-but-pending. ChatGPT posts the blocker and does not enable access.
- A PR closed without merge never grants portal access.
- The owner does not need to approve a second time after the portal approval. That approval authorises only this single-row `players.csv` change and the resulting portal activation after verified merge. It does not authorise unrelated code, claim-logic, workflow or schedule changes.

### Database and UI support
- Added private `member_add_requests` fields: `roster_pr_number`, `roster_pr_url`, `roster_pr_branch`, `roster_pr_state`, `roster_pr_head_sha`, `roster_pr_created_at`, `roster_pr_merged_at`, with a constrained lifecycle state and unique PR-number index.
- Owner dashboard now receives the PR tracking fields and shows the roster PR link/state when created.
- Member dashboard remains privacy-minimised: it receives only the safe triage status, never PR URL/number or internal GitHub fields.
- The owner decision endpoint is idempotent/atomic: it only accepts a still-pending request, updates exactly one row, returns HTTP 409 for stale/double decisions, and marks a rejected PR lifecycle as closed/not applicable.
- Approved requests use triage status `approved_pending_roster`, then `roster_pr_open`, then `resolved` only after merge and portal activation. The owner decision field remains `approved`; ChatGPT does not alter it.
- Rejected requests use status/triage_status `rejected`; the automation closes the corresponding issue as `not_planned`.

### Current state of request #168
- Request #168 remains **pending owner decision**. No branch/PR, roster write or portal-member row has been created by this workflow yet.
- The proposed full Player ID was checked against the current CSV and portal_members table: no full-ID duplicate and no last-four suffix collision were found at review time. This is a preflight only; the automation must re-check at approval time.
- No approval or rejection was performed in this conversation.

### Production deployment
- Vercel production deployment **dpl_ATVgmVRbuGJVzHw29218NtHjB9LL** is READY at https://cs-hub-member-portal.vercel.app.
- Supabase Edge Function `member-portal-api` version **25 ACTIVE**.
- Live homepage and app.js returned HTTP 200; JavaScript syntax passed. Owner renderer contains the private roster PR link and approval guidance. Member renderer/API still exclude PR URL/number and private owner fields.
- The existing hourly automation was updated in place to create, monitor, validate and merge only the owner-approved one-row roster PR, then activate the member and close the ticket. It remains enabled, hourly, Asia/Kolkata. No second automation was created.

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
3. Verify the next scheduled write-enabled ChatGPT triage run independently detects/deduplicates Issues #167 and #168 and confirms its own GitHub comment/label write permissions; the immediate writes in this conversation are not a background-run proof.
4. Keep the older rejected Daily test ticket unpublished.
5. The genuine submission and owner-notification gate is passed; the clan-facing announcement draft can now be released by the owner.

## Checkpoint verification summary

| Area | State |
|---|---|
| Portal production deployment | **READY — dpl_5GzRc8LhWjEtXqsRySMWVKwGqBLn** |
| Supabase Edge Function | **v22 ACTIVE** |
| Member-view privacy hardening | **GitHub links, owner notes, sync metadata and storage metadata removed from member API/UI** |
| Duplicate-submission concurrency controls | **Two partial unique indexes deployed; safe 409 responses** |
| Production render/HTTP verification | **PASS; 200 responses, JS syntax, member privacy rendering and owner links** |
| WM War Machine branding | Deployed |
| Fixed reward dropdown and API validation | Deployed |
| Member vs owner API field separation | **Deployed; member payload excludes owner/GitHub metadata** |
| GitHub App connection | Verified |
| GitHub Issue creation | **Genuine reward Issue #167 and member request Issue #168 both created and linked** |
| Public issue privacy boundary | **Verified on genuine Issues #167 and #168** |
| Reward submission path | **End-to-end passed; Issue #167 remains pending investigation** |
| New-member submission path | **End-to-end passed; Issue #168 remains pending owner review** |
| Separate GitHub Mobile notifications | **Received for both #167 and #168** |
| Existing test ticket retention | Preserved |
| New-member roster PR automation | Not implemented |
| GitHub @mention owner-alert route | **End-to-end delivery verified; Android GitHub notification received** |
| ChatGPT WM Clan issue triage | **Active hourly write-enabled task; manual catch-up triaged #165 and deduplicated #167/#168; next scheduled background pass due 13-Dec-2026 02:55:58 IST and remains to be verified independently** |
| Reliable background Web Push | Not implemented; not currently required |
| Email notifications from portal | No portal email provider configured; Gmail notification observed via GitHub integration |



## Superseding checkpoint — latest verified state, 13-Dec-2026 IST

This section supersedes earlier pending-state notes in this handover where they conflict with the latest verified outcome below.

### Reward-report closure policy and current tickets
- Owner policy: after investigation, if a reward claim remains inconclusive because no authoritative account-level evidence establishes claimed, missed, or unconfirmed status, reject the report and close its GitHub issue. The closure message must explain that the claim outcome is **unverified** (not proof of a successful claim or a bot defect) and direct the member to contact the Clan Leader for further queries.
- This is now reflected in the saved **WM Clan Issue Investigation & Triage** automation. Confirmed defects or evidence-backed failed claims requiring corrective action remain open for owner action.
- Issues **#165 Gold Daily** and **#167 Luckyloon Daily** were updated in the private portal to `status='rejected'`, `triage_status='rejected'`, and their GitHub issues were closed as `not_planned`. Both received the same privacy-safe closure comment. No claim success or bot defect was inferred.

### Approved new-member request #168 — completed
- Owner approval for #168 authorized the single-row production roster change; no second approval was requested.
- PR **#169** was created against `prod`; required **Reward regression tests** completed successfully.
- The earlier raw GitHub diff gate falsely blocked the PR because the base `players.csv` had no final newline. GitHub represented the unchanged final row as a deletion/re-addition when the separator newline and new record were appended.
- The PR branch was verified to preserve the complete base file byte-for-byte as a prefix, followed only by the required newline separator and exactly one new CSV record. All previous records and flags stayed unchanged. The saved automation gate was updated to use this semantic + byte-prefix validation, while retaining exact-file, exact-header, unchanged-existing-rows, unique-ID, approved-value and successful-CI safeguards.
- PR **#169** merged successfully into `prod`. Production `players.csv` was re-fetched: 38 data rows, requested new row present exactly once.
- Exactly one corresponding private `portal_members` record was inserted and verified with `status='approved'`. The private request now has `roster_pr_state='merged'` and `triage_status='resolved'`.
- Issue **#168** received a completion comment and was closed as `completed`.
- This verifies the owner-approval → roster PR → CI → merge → production roster verification → portal activation lifecycle for the first real approved request. The same-run CI polling/automatic merge behavior within a single scheduled automation execution is still to be observed on a future request; the current merge was completed after a manual semantic-gate recovery in this conversation.

### Current verified state and remaining gates
- #165: closed `not_planned`; portal report rejected as unverified.
- #167: closed `not_planned`; portal report rejected as unverified.
- #168: closed `completed`; PR #169 merged; portal member active/approved.
- Hourly **WM Clan Issue Investigation & Triage** automation remains enabled. Its reward closure rule and semantic CSV diff gate have been updated.
- Member-add rejection lifecycle has not yet been independently exercised end-to-end.
- Notification limitation remains: GitHub Mobile notifications were verified for bot-created owner mentions; self-authored ChatGPT comments are not a reliable alert route. Portal browser alerts require the Owner Console to remain open. ChatGPT automation run summaries are available in Scheduled task history, but Android push delivery is not guaranteed.
- No bot claim logic, schedules, unrelated files, or ACM resources were changed in this checkpoint.
