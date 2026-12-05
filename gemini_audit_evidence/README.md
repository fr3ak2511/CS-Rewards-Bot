# Gemini audit evidence branch

Branch: `audit/gemini-dec05-complete-evidence`
Base: `prod`
Base commit: e050ea412412a4c338df2ef4a730305e852452fe

These files are added on a dedicated evidence-only branch. `prod` and `runtime-state` are not modified.

## Required blocker 1 — complete master_claimer.py tail
Production file blob SHA: b9a45e3792eb4d33516b2773c2ff04af2f885c7a
Production file size: 501740 UTF-8 bytes; 10143 lines.
Tail begins at line 7528, at the exact top-level definition `def build_email(`.
The entire tail through EOF is split into 2 line-boundary parts, each approximately 80 KiB or smaller.
- `gemini_audit_evidence/master_claimer_build_email_to_eof_part_01.txt` (81885 bytes; original lines 7528-9092)
- `gemini_audit_evidence/master_claimer_build_email_to_eof_part_02.txt` (56557 bytes; original lines 9093-10142)

## Required blocker 2 — current runtime-state bot_meta.json
Blob SHA: a3d4f44cb3ddff835cecc5fd7d3fd82bfe5fab04
Captured from branch `runtime-state` on 2026-12-05. It is the live file, not the stale prod copy.
- Contains the active `progression_deferred_inspections` queue and the current run summaries.
- Treat account IDs as private project data; do not redistribute outside this audit.

## High-value extras
- `issue_27_key_decisions.md`: key durable project rules and selected issue-comment history; historical checkpoints may be stale, so use timestamps.
- `pr107_exact_diff.patch`: exact merged PR #107 diff.
- Separate workflow artifact files and debug emails are provided in the ZIP evidence pack; see the accompanying README.

Audit restriction: read-only. No changes or workflow dispatches are authorized by this evidence branch.
## Direct file links

- [`README.md`](https://github.com/fr3ak2511/CS-Rewards-Bot/blob/audit/gemini-dec05-complete-evidence/gemini_audit_evidence/README.md)
- [`master_claimer_build_email_to_eof_part_01.txt`](https://github.com/fr3ak2511/CS-Rewards-Bot/blob/audit/gemini-dec05-complete-evidence/gemini_audit_evidence/master_claimer_build_email_to_eof_part_01.txt)
- [`master_claimer_build_email_to_eof_part_02.txt`](https://github.com/fr3ak2511/CS-Rewards-Bot/blob/audit/gemini-dec05-complete-evidence/gemini_audit_evidence/master_claimer_build_email_to_eof_part_02.txt)
- [`runtime_state_bot_meta_2026-12-05.json`](https://github.com/fr3ak2511/CS-Rewards-Bot/blob/audit/gemini-dec05-complete-evidence/gemini_audit_evidence/runtime_state_bot_meta_2026-12-05.json)
- [`issue_27_key_decisions_brief.md`](https://github.com/fr3ak2511/CS-Rewards-Bot/blob/audit/gemini-dec05-complete-evidence/gemini_audit_evidence/issue_27_key_decisions_brief.md)
- [`issue_27_key_decisions.md`](https://github.com/fr3ak2511/CS-Rewards-Bot/blob/audit/gemini-dec05-complete-evidence/gemini_audit_evidence/issue_27_key_decisions.md)
- [`pr107_exact_diff.patch`](https://github.com/fr3ak2511/CS-Rewards-Bot/blob/audit/gemini-dec05-complete-evidence/gemini_audit_evidence/pr107_exact_diff.patch)
- [`dec05_run_artifact_facts.md`](https://github.com/fr3ak2511/CS-Rewards-Bot/blob/audit/gemini-dec05-complete-evidence/gemini_audit_evidence/dec05_run_artifact_facts.md)

Final verification (05-Dec): the `bot_meta.json` blob remains byte-for-byte identical to the current live `runtime-state` file. The runtime-state branch commit advanced separately, but this file blob did not change.
