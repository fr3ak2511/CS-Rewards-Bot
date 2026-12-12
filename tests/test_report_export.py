import re
import shutil
import subprocess
import unittest

from account_activity_report import (
    build_account_activity_records,
    render_account_activity_section,
    summarize_account_activity,
    build_backup_compact_summary,
)
from report_export import build_copyable_report


class CopyableReportTests(unittest.TestCase):
    def setUp(self):
        self.summary = {
            "version": "v3.3.3",
            "run_label": "Primary Run",
            "started_at_ist": "2026-11-08T05:35:30",
            "finished_at_ist": "2026-11-08T06:41:02",
            "configured_player_count": 2,
            "accounts_processed": 2,
            "claims_made": 8,
            "actual_failures": 0,
            "unconfirmed_claims": 0,
            "retry_candidate_count": 0,
            "full_claim_efficiency": 100,
            "email_sent": True,
            "reconciliation": {
                "status": "matched",
                "warnings": [],
                "grenade_balance_validation": {
                    "status": "matched",
                    "accounts_observed": 2,
                    "accounts_passed": 2,
                    "accounts_below_minimum": 0,
                    "accounts_pending_baseline": 0,
                    "accounts_not_validated": 0,
                },
            },
            "totals": {
                "daily_claimed_this_run": 1,
                "standard_store_claimed_this_run": 3,
                "promotional_claims_this_run": 0,
                "event_reward_claims_this_run": 0,
                "progression_claimed_this_run": 0,
                "loyalty_claimed_this_run": 0,
                "all_claims_this_run": 4,
            },
            "player_results": [
                {
                    "player_id_last4": "AB12",
                    "display_name": "<Player One>",
                    "status": "Success",
                    "processing_mode": "full_claim",
                    "standard_rewards_checked": True,
                    "has_loyalty": False,
                    "daily_claimed_this_run": 1,
                    "daily_portal_status": "claimed",
                    "daily_unconfirmed": False,
                    "standard_store_claimed_this_run": 3,
                    "standard_store_claimed_indices": [1, 2, 3],
                    "standard_store_portal_status": ["claimed", "claimed", "claimed"],
                    "progression_checked": True,
                    "progression_claimed_this_run": 0,
                    "loyalty_claimed_this_run": 0,
                    "event_reward_claims_this_run": 0,
                    "retry_required": False,
                    "grenade_balance": {
                        "status": "pass", "current_count": 34,
                        "expected_minimum": 24, "next_milestone": 56,
                        "remaining_to_next_milestone": 22,
                    },
                    "promotion_scan_completed": True,
                    "promotions_observed": [],
                    "event_rewards": [],
                },
                {
                    "player_id_last4": "CD34",
                    "display_name": None,
                    "status": "Partial",
                    "processing_mode": "full_claim",
                    "standard_rewards_checked": True,
                    "daily_claimed_this_run": 0,
                    "daily_portal_status": "unknown",
                    "daily_unconfirmed": True,
                    "standard_store_claimed_this_run": 0,
                    "standard_store_unconfirmed_indices": [2],
                    "standard_store_portal_status": ["claimed", "available", "claimed"],
                    "progression_checked": False,
                    "progression_deferred": True,
                    "progression_deferred_reason": "No currently visible claimable reward.",
                    "progression_inspection_slots_used": 2,
                    "progression_claimed_this_run": 0,
                    "loyalty_claimed_this_run": 0,
                    "event_reward_claims_this_run": 0,
                    "retry_required": True,
                    "fail_reason": "Daily and Store confirmation pending",
                    "event_rewards": [],
                },
            ],
        }

    def test_report_is_self_contained_mobile_first_and_copy_enabled(self):
        report = build_copyable_report(self.summary)
        for expected in (
            "Copy Report",
            "viewport",
            "@media(max-width:620px)",
            "navigator.clipboard.write",
            "'image/png'",
            "renderReportPng",
            "ClipboardItem",
            "document.execCommand('copy')",
            "text/html",
            "text/plain",
            "ATTENTION REQUIRED",
            "Reward Summary",
        ):
            self.assertIn(expected, report)

    def test_zero_eligible_claim_efficiency_is_rendered_as_na(self):
        summary = dict(self.summary)
        summary["full_claim_efficiency"] = None
        summary["full_claim_efficiency_reason"] = "no_eligible_claims"
        report = build_copyable_report(summary)
        self.assertIn("N/A — no eligible claims", report)
        self.assertNotIn("Full-claim efficiency: 100%", report)

    def test_verification_only_accounts_get_a_separate_copy_report_classification(self):
        summary = dict(self.summary)
        summary["accounts_processed"] = 1
        summary["configured_player_count"] = 1
        summary["player_results"] = [{
            "pid": "LOYALTYNOCTA0002",
            "display_name": "No Loyalty CTA",
            "status": "Success",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "daily_claimed_this_run": 0,
            "daily_portal_status": "portal_claimed",
            "daily_unconfirmed": False,
            "standard_store_claimed_this_run": 0,
            "standard_store_portal_status": ["claimed", "claimed", "claimed"],
            "progression_checked": True,
            "progression_claimed_this_run": 0,
            "has_loyalty": True,
            "loyalty_claimed_this_run": 0,
            "loyalty_program": {"snapshot": {
                "status": "observed",
                "program_title": "Loyalty Program",
                "ends_in_text": "Ends in 20d 4h",
                "observed_at": "2026-12-06T18:15:00+05:30",
                "cycle_key": "loyalty-program:2026-12-26",
                "current_level": "",
                "lp_balance": {"status": "unavailable", "value": None, "next_level_threshold": None},
                "tiers": [
                    {"tier_name": "Grand Master", "threshold": 820, "status": "no_visible_action"},
                    {"tier_name": "Challenger", "threshold": 1000, "status": "unknown"},
                ],
            }},
            "event_rewards": [],
        }]
        summary.pop("account_activity", None)
        report = build_copyable_report(summary)
        self.assertIn("VERIFICATION INCOMPLETE", report)
        self.assertIn("Verification Incomplete · 1 account(s)", report)
        self.assertIn("2 non-terminal Loyalty tier state(s)", report)
        self.assertIn("not proof of Claimed or Locked", report)
        self.assertNotIn("ATTENTION REQUIRED</span>", report)

    def test_report_escapes_untrusted_display_names_and_reasons(self):
        report = build_copyable_report(self.summary)
        self.assertNotIn("&lt;Player One&gt;", report)
        self.assertNotIn("<Player One>", report)
        self.assertIn("Portal confirmation missing", report)
        self.assertIn("Player …CD34", report)

    def test_report_uses_masked_suffix_not_full_player_identifier(self):
        report = build_copyable_report(self.summary)
        self.assertIn("Player …CD34", report)
        self.assertNotIn("player_id", report)
        self.assertNotIn("AB12CD34", report)

    def test_healthy_summary_has_zero_attention_and_no_false_warning(self):
        healthy = dict(self.summary)
        healthy["player_results"] = [dict(self.summary["player_results"][0])]
        report = build_copyable_report(healthy)
        self.assertIn(">HEALTHY</span>", report)
        self.assertIn("<strong>0</strong>", report)
        self.assertIn("Need attention", report)

    def test_report_includes_grouped_progression_balance_vs_next_milestone(self):
        report = build_copyable_report(self.summary)
        self.assertIn("Reward Summary", report)
        self.assertIn("Progression Program — Grenade progress", report)
        self.assertIn("34", report)
        self.assertIn("56", report)
        self.assertIn("22 more", report)
        self.assertIn("Progression status / accounts", report)
        self.assertNotIn("PP status and accounts", report)

    def test_copy_report_uses_email_attention_count_and_renders_masked_promotion_followups(self):
        summary = dict(self.summary)
        summary["report_attention_count"] = 2
        summary["promotional_followups"] = {
            "open_count": 1,
            "resolved_this_run_count": 1,
            "not_retryable_this_run_count": 0,
            "open_items": [{
                "player_id_last4": "9A7F",
                "title": "Daily Snowflake",
                "status": "still_blocked",
                "reason": "Popup safety blocked this promotion.",
                "attempts": 3,
            }],
            "updated_items": [{
                "player_id_last4": "2B4C",
                "title": "Weekly Bonus",
                "status": "resolved",
                "reason": "The portal confirmed the promotion as claimed.",
                "attempts": 2,
            }],
        }
        report = build_copyable_report(summary)

        self.assertIn('<div class="kpi"><span>Need attention</span><strong>2</strong>', report)
        self.assertIn("Promotion Follow-ups", report)
        self.assertIn("Player …9A7F", report)
        self.assertIn("Still blocked by popup safety", report)
        self.assertIn("Player …2B4C", report)
        self.assertIn("Resolved", report)
        self.assertNotIn("player_key", report)


    def test_empty_activity_preserves_persisted_followup_attention_count(self):
        summary = dict(self.summary)
        summary["player_results"] = []
        summary["account_activity"] = []
        summary["accounts_processed"] = 0
        summary["report_attention_count"] = 2
        summary["partial_results"] = 0
        summary["actual_failures"] = 0
        summary["unconfirmed_claims"] = 0

        report = build_copyable_report(summary)

        self.assertIn('<div class="kpi"><span>Need attention</span><strong>2</strong>', report)
        self.assertIn(">ATTENTION REQUIRED</span>", report)


    def test_pending_grenade_baseline_remains_visible_as_account_attention(self):
        pending = dict(self.summary)
        pending["reconciliation"] = {
            "status": "partial",
            "warnings": ["grenade_balance_validation_incomplete"],
            "grenade_balance_validation": {
                "status": "partial",
                "accounts_observed": 2,
                "accounts_passed": 1,
                "accounts_pending_baseline": 1,
                "accounts_below_minimum": 0,
                "accounts_not_validated": 0,
            },
        }
        pending["player_results"] = [
            dict(self.summary["player_results"][0]),
            {
                "player_id_last4": "CD34",
                "display_name": "Player Two",
                "status": "Success",
                "processing_mode": "full_claim",
                "standard_rewards_checked": True,
                "progression_checked": True,
                "daily_claimed_this_run": 1,
                "daily_portal_status": "claimed",
                "standard_store_claimed_this_run": 3,
                "standard_store_portal_status": ["claimed", "claimed", "claimed"],
                "grenade_balance": {
                    "status": "pending_baseline", "current_count": 20,
                    "expected_minimum": None, "next_milestone": 56,
                },
                "event_rewards": [],
            },
        ]
        report = build_copyable_report(pending)
        self.assertIn("ATTENTION REQUIRED", report)
        self.assertIn("Pending baseline", report)
        self.assertIn("Player Two · …CD34", report)

    def test_report_shows_full_cycle_health_separately_from_run_attention(self):
        summary = dict(self.summary)
        summary["cycle_health_overview"] = {
            "reset_date": "2026-11-24",
            "configured": 36,
            "core_cycle": {
                "available": True, "complete": 36, "pending": 0,
                "source_run_label": "Primary Run",
                "source_timestamp": "2026-11-24T05:35:38+05:30",
            },
            "grenade": {
                "observed_today": 11, "passed_today": 11,
                "below_minimum_today": 0, "counter_regressed_today": 0,
                "other_status_today": 0, "not_checked_today": 25,
            },
            "progression": {
                "pending": 25, "no_visible_claimable_card": 24,
                "blocked_by_overlay": 1, "other_pending": 0,
                "most_common_slots_used": 3,
                "accounts_at_most_common_slots_used": 25,
                "max_slots_per_reset": 4,
                "latest_attempt_slot": "Promotional Check #1",
            },
        }
        report = build_copyable_report(summary)
        self.assertIn("Full-cycle coverage", report)
        self.assertIn("36/36 accounts complete", report)
        self.assertIn("Need attention", report)
        self.assertIn("class='cycle-health-table'", report)
        self.assertIn(".cycle-health-table{min-width:0 !important", report)

    def test_generated_inline_copy_script_passes_node_syntax_check(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "Node.js must be available for generated report syntax checks.")
        report = build_copyable_report(self.summary)
        scripts = re.findall(r"<script>(.*?)</script>", report, flags=re.DOTALL)
        self.assertEqual(len(scripts), 1, "Expected exactly one inline report script.")
        result = subprocess.run(
            [node, "--check", "-"],
            input=scripts[0],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, msg=f"Generated report JavaScript is invalid:\n{result.stderr}")

    def test_deferred_progression_is_counted_and_overlay_is_explained_safely(self):
        deferred = dict(self.summary["player_results"][0])
        deferred.update({
            "progression_deferred": True,
            "progression_deferred_reason": (
                "popup/overlay safety guard blocked inspection "
                "(unknown_fullscreen_overlay_blocks_page; overlays=1; "
                "popup_context={\"url\":\"https://internal.invalid\"})"
            ),
            "progression_last_outcome_category": "overlay_blocked",
            "progression_unconfirmed": False,
            "progression_claim_attempted": False,
            "progression_inspection_slots_used": 4,
            "progression_inspection_attempts": 4,
            "progression_manual_attention_required": True,
        })
        summary = dict(self.summary)
        summary["player_results"] = [deferred]
        report = build_copyable_report(summary)
        self.assertIn(">ATTENTION REQUIRED</span>", report)
        self.assertIn('<div class="kpi"><span>Need attention</span><strong>1</strong>', report)
        self.assertIn("Blocked by an on-screen popup or overlay", report)
        self.assertIn("all 4/4 safe inspection slots", report)
        self.assertIn("manual attention", report)
        self.assertNotIn("unknown_fullscreen_overlay_blocks_page", report)
        self.assertNotIn("internal.invalid", report)
        self.assertNotIn("popup_context", report)
        self.assertIn("Unconfirmed claims: <strong>0</strong>", report)

    def test_empty_scan_is_pending_not_no_rewards_and_uses_safe_next_action(self):
        deferred = dict(self.summary["player_results"][0])
        deferred.update({
            "progression_deferred": True,
            "progression_deferred_reason": (
                "Queued Progression inspection found no currently visible claimable reward; "
                "keeping the queue open for a later safe pass."
            ),
            "progression_last_outcome_category": "empty_scan",
            "progression_same_outcome_count": 4,
            "progression_inspection_slots_used": 4,
            "progression_inspection_attempts": 4,
        })
        summary = dict(self.summary)
        summary["player_results"] = [deferred]
        report = build_copyable_report(summary)
        self.assertIn(">HEALTHY</span>", report)
        self.assertIn("Progression Program — Grenade progress", report)
        self.assertIn("Below next milestone · no claim action yet", report)
        self.assertIn("22 more", report)
        self.assertNotIn("Pending Reinspection — safe follow-up", report)
        self.assertNotIn("Pending Player", report)

    def test_generic_claim_exception_remains_visible_with_deferred_progression(self):
        deferred = dict(self.summary["player_results"][0])
        reason = "Progression-only recovery raised RuntimeError; inspection remains queued."
        deferred.update({
            "status": "Partial",
            "retry_required": True,
            "progression_deferred": True,
            "progression_unconfirmed": False,
            "progression_deferred_reason": reason,
            "fail_reason": reason,
        })
        summary = dict(self.summary)
        summary["player_results"] = [deferred]
        report = build_copyable_report(summary)
        self.assertIn(">ATTENTION REQUIRED</span>", report)
        self.assertIn("Inspection exception · RuntimeError", report)

    def test_unconfirmed_progression_claim_remains_attention_and_exact_target_is_preserved(self):
        deferred = dict(self.summary["player_results"][0])
        deferred.update({
            "progression_deferred": True,
            "progression_unconfirmed": True,
            "progression_deferred_reason": "Prior Progression claim remains unconfirmed.",
            "progression_unconfirmed_card_signature": "Grenade reward 3",
        })
        summary = dict(self.summary)
        summary["player_results"] = [deferred]
        report = build_copyable_report(summary)
        self.assertIn(">ATTENTION REQUIRED</span>", report)
        self.assertIn("Claim confirmation unresolved", report)
        self.assertIn("same card to show Delivered", report)

    def test_carry_forward_balance_is_explicitly_stale_and_keeps_date_minimum_context(self):
        deferred = dict(self.summary["player_results"][0])
        deferred.update({
            "progression_deferred": True,
            "progression_last_outcome_category": "empty_scan",
            "progression_deferred_reason": "No currently visible claimable reward.",
            "progression_unconfirmed": False,
            "grenade_balance": None,
            "grenade_balance_carry_forward": {
                "source": "saved_portal_observation",
                "status_at_observation": "pass",
                "last_observed_count": 66,
                "last_observed_date": "2026-11-22",
                "expected_minimum_at_observation": 66,
                "expected_minimum_as_of": 69,
                "next_milestone_at_observation": 123,
                "remaining_to_milestone_at_observation": 57,
                "as_of_reset_date": "2026-11-23",
            },
        })
        summary = dict(self.summary)
        summary["player_results"] = [deferred]
        report = build_copyable_report(summary)
        self.assertIn(">HEALTHY</span>", report)
        self.assertIn("1 account(s) checked", report)
        self.assertIn("0 readings captured in this run", report)
        self.assertIn("1 carried forward from an earlier reading", report)
        self.assertNotIn("66 / 66 at observation", report)

    def test_legacy_carried_balance_does_not_infer_a_pass(self):
        deferred = dict(self.summary["player_results"][0])
        deferred.update({
            "progression_deferred": True,
            "progression_last_outcome_category": "empty_scan",
            "progression_deferred_reason": "No currently visible claimable reward.",
            "progression_unconfirmed": False,
            "grenade_balance": None,
            "grenade_balance_carry_forward": {
                "status_at_observation": "status_not_retained",
                "last_observed_count": 66,
                "last_observed_date": "2026-11-22",
                "expected_minimum_at_observation": 66,
                "expected_minimum_as_of": 69,
                "next_milestone_at_observation": None,
                "remaining_to_milestone_at_observation": None,
                "as_of_reset_date": "2026-11-23",
            },
        })
        summary = dict(self.summary)
        summary["player_results"] = [deferred]
        report = build_copyable_report(summary)
        self.assertIn("1 could not be validated", report)
        self.assertNotIn("Status not retained", report)
        self.assertIn(">HEALTHY</span>", report)

    def test_partially_confirmed_progression_keeps_inspection_pending(self):
        deferred = dict(self.summary["player_results"][0])
        deferred.update({
            "progression": 1,
            "progression_deferred": True,
            "progression_claim_attempted": True,
            "progression_deferred_reason": (
                "One Progression reward was portal-confirmed, but additional claimable cards remain"
            ),
            "progression_unconfirmed": False,
        })
        summary = dict(self.summary)
        summary["player_results"] = [deferred]
        report = build_copyable_report(summary)
        self.assertIn("1 confirmed · 1 pending", report)
        self.assertIn("Another eligible safe inspection can check for remaining reward cards", report)

    def test_saved_grenade_deficit_remains_attention_when_inspection_is_deferred(self):
        deferred = dict(self.summary["player_results"][0])
        deferred.update({
            "progression_deferred": True,
            "progression_last_outcome_category": "empty_scan",
            "progression_deferred_reason": "No currently visible claimable reward.",
            "progression_unconfirmed": False,
            "grenade_balance": None,
            "grenade_balance_carry_forward": {
                "status_at_observation": "below_minimum",
                "last_observed_count": 60,
                "last_observed_date": "2026-11-22",
                "expected_minimum_at_observation": 66,
                "expected_minimum_as_of": 69,
                "as_of_reset_date": "2026-11-23",
            },
        })
        summary = dict(self.summary)
        summary["player_results"] = [deferred]
        report = build_copyable_report(summary)
        self.assertIn(">ATTENTION REQUIRED</span>", report)
        self.assertIn("Below expected daily minimum", report)
        self.assertIn("60", report)

    def test_unknown_daily_portal_claim_provenance_is_not_credited_to_the_bot(self):
        players = [
            {
                "player_id_last4": "B91F", "display_name": "Umang1984",
                "status": "Success", "processing_mode": "full_claim",
                "standard_rewards_checked": True, "daily_claimed_this_run": 0,
                "daily_portal_status": "portal_claimed", "daily_unconfirmed": False,
                "preexisting_portal_claims": [],
            },
            {
                "player_id_last4": "62E4", "display_name": "annu411",
                "status": "Success", "processing_mode": "full_claim",
                "standard_rewards_checked": True, "daily_claimed_this_run": 0,
                "daily_portal_status": "portal_claimed", "daily_unconfirmed": False,
                "preexisting_portal_claims": [],
            },
        ]
        summary = dict(self.summary)
        summary["player_results"] = players
        summary["accounts_processed"] = 2
        report = build_copyable_report(summary)
        self.assertIn("Umang1984 · …B91F", report)
        self.assertIn("annu411 · …62E4", report)
        self.assertIn("Unresolved portal-claimed rewards · 2 observation(s)", report)
        self.assertIn("no matching current-cycle bot confirmation was found", report)
        self.assertIn("Umang1984 · …B91F", report)
        self.assertIn("annu411 · …62E4", report)
        self.assertIn("actor unknown", report.lower())
        self.assertNotIn("Claimed by bot", report)

    def test_audited_preexisting_daily_state_is_not_attributed_to_bot(self):
        player = {
            "player_id_last4": "62E4", "display_name": "annu411",
            "status": "Success", "processing_mode": "full_claim",
            "standard_rewards_checked": True, "daily_claimed_this_run": 0,
            "daily_portal_status": "portal_claimed", "daily_unconfirmed": False,
            "preexisting_portal_claims": [{
                "reward_category": "daily", "reward_key": "daily",
                "actor": "unknown_portal_actor",
            }],
        }
        record = build_account_activity_records([player])[0]
        self.assertEqual(record["daily"]["state"], "portal_claimed")
        self.assertIn("before bot interaction", record["daily"]["detail"])
        self.assertNotIn("Claimed by bot", record["daily"]["label"])

    def test_popup_blocked_before_click_is_not_reported_as_failed_claim(self):
        player = {
            "pid": "Gvk9916ABC6061", "display_name": "Gvk9916",
            "status": "Partial", "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "daily_claimed_this_run": 1, "daily_portal_status": "claimed",
            "daily_unconfirmed": False,
            "standard_store_claimed_this_run": 3,
            "standard_store_claimed_indices": [1, 2, 3],
            "standard_store_portal_status": ["claimed", "claimed", "claimed"],
            "promotion_scan_completed": True, "promotion_popup_blocked": True,
            "promotions_observed": [{
                "title": "Store promotion",
                "status": "popup_blocked",
            }],
            "promotion_detection_failed": False,
            "progression_checked": True,
            "event_rewards": [],
        }
        record = build_account_activity_records([player])[0]
        self.assertEqual(record["daily"]["state"], "claimed_by_bot")
        self.assertEqual(record["store"]["count"], 3)
        self.assertIn("before any claim click", record["promotions"])
        self.assertIn("no claim was attempted", record["promotions"])
        self.assertTrue(record["attention_required"])
        self.assertNotIn("Daily retry", record["next_action"])

    def test_promotional_only_categories_show_not_checked_not_zero(self):
        player = {
            "pid": "PROMO0001", "display_name": "Promo Player",
            "status": "Promotional Check Complete", "processing_mode": "promotional_only",
            "standard_rewards_checked": False, "daily_portal_status": "not_checked",
            "daily_claimed_this_run": 0, "standard_store_claimed_this_run": 0,
            "progression_checked": False, "progression_deferred": False,
            "promotion_scan_completed": True, "promotions_observed": [],
            "event_rewards": [],
        }
        records = build_account_activity_records([player])
        categories = {row["label"]: row["value"] for row in summarize_account_activity(records)}
        self.assertEqual(categories["Daily Reward"], "Not checked")
        self.assertEqual(categories["Gold Daily"], "Not checked")
        self.assertEqual(categories["Cash Daily"], "Not checked")
        self.assertEqual(categories["Luckyloon Daily"], "Not checked")
        self.assertEqual(categories["Progression Program"], "Not checked")
        self.assertIn("scanned", categories["Promotions"])
        report = build_copyable_report({
            **self.summary,
            "player_results": [player],
            "accounts_processed": 1,
            "configured_player_count": 36,
            "totals": {"all_claims_this_run": 0},
        })
        self.assertIn(">Daily Reward</strong><span", report)
        self.assertIn(">Gold Daily</strong><span", report)
        self.assertIn(">Cash Daily</strong><span", report)
        self.assertIn(">Luckyloon Daily</strong><span", report)
        self.assertNotIn(">Daily Reward</strong><span>0</span>", report)

    def test_identical_accounts_are_grouped_and_ids_remain_masked(self):
        players = [
            {
                "pid": "SENSITIVEPLAYER0001", "display_name": "Player One",
                "status": "Promotional Check Complete", "processing_mode": "promotional_only",
                "progression_checked": False,
            },
            {
                "pid": "SENSITIVEPLAYER0002", "display_name": "Player Two",
                "status": "Promotional Check Complete", "processing_mode": "promotional_only",
                "progression_checked": False,
            },
        ]
        records = build_account_activity_records(players)
        report = render_account_activity_section(records)
        self.assertIn("Reward Summary", report)
        self.assertNotIn("account-activity-card", report)
        self.assertNotIn("Player One", report)
        self.assertNotIn("Player Two", report)
        self.assertNotIn("SENSITIVEPLAYER0001", report)
        self.assertNotIn("SENSITIVEPLAYER0002", report)

    def test_copy_report_uses_the_same_grouped_account_renderer(self):
        players = [
            dict(self.summary["player_results"][0], player_id_last4="AB12", display_name="Player One"),
            dict(self.summary["player_results"][0], player_id_last4="CD34", display_name="Player Two"),
        ]
        summary = {**self.summary, "player_results": players, "accounts_processed": 2}
        report = build_copyable_report(summary)
        self.assertIn("Reward Summary", report)
        self.assertNotIn("account-activity-card", report)

    def test_progression_milestone_dashboard_is_rendered_in_copy_report(self):
        players = [
            {
                "player_id_last4": "0001", "display_name": "Claimed Player",
                "status": "Success", "processing_mode": "full_claim",
                "standard_rewards_checked": True, "daily_claimed_this_run": 1,
                "daily_portal_status": "claimed", "standard_store_claimed_this_run": 3,
                "standard_store_portal_status": ["claimed", "claimed", "claimed"],
                "progression_claimed_this_run": 1, "progression_checked": True,
                "grenade_balance": {
                    "status": "pass", "current_count": 18, "expected_minimum": 18,
                    "next_milestone": 56, "remaining_to_next_milestone": 38,
                },
                "event_rewards": [],
            },
            {
                "player_id_last4": "0002", "display_name": "Pending Player",
                "status": "Promotional Check Complete", "processing_mode": "promotional_only",
                "progression_deferred": True, "progression_checked": False,
                "progression_last_outcome_category": "empty_scan",
                "progression_inspection_slots_used": 4,
            },
        ]
        report = build_copyable_report({**self.summary, "player_results": players})
        self.assertIn("Reward Summary", report)
        self.assertNotIn("account-activity-card", report)
        self.assertIn("Progression Program — Grenade progress", report)
        self.assertIn("Claimed Player · …0001", report)
        self.assertIn("Next milestone", report)
        self.assertIn("38 more", report)
        self.assertNotIn("grouped by milestone", report)
        self.assertNotIn("PP status and accounts", report)


    def test_copy_report_includes_full_run_scope_and_loyalty_cycle(self):
        player = {
            "pid": "COPYLOYALTY0001", "display_name": "Loyalty Copy Player",
            "status": "Success", "processing_mode": "full_claim",
            "standard_rewards_checked": True, "has_loyalty": True,
            "daily": 1, "daily_portal_status": "claimed",
            "store": 3, "store_portal_status": ["claimed", "claimed", "claimed"],
            "progression": 0, "progression_checked": True, "loyalty": 0,
            "loyalty_program": {"snapshot": {
                "status": "observed", "program_title": "Loyalty Program",
                "ends_in_text": "Ends in 20d 10h",
                "observed_at": "2026-12-06T12:15:00+05:30",
                "cycle_key": "loyalty-program:2026-12-26", "current_level": "Diamond",
                "lp_balance": {"status": "observed", "value": 362, "next_level_threshold": 540},
                "tiers": [{"tier_name": "Silver", "threshold": 70, "status": "delivered"}],
            }},
            "grenade_balance": {"status": "pass", "current_count": 18, "expected_minimum": 18,
                                "next_milestone": 56, "remaining_to_next_milestone": 38},
            "event_rewards": [],
        }
        report = build_copyable_report({
            **self.summary, "run_label": "Afternoon Full Run #1",
            "accounts_processed": 1, "configured_player_count": 1,
            "player_results": [player],
            "account_activity": build_account_activity_records([player]),
        })
        for expected in (
            "Afternoon Full Run #1", "Full-roster cycle", "Daily Reward",
            "Gold Daily / Cash Daily / Luckyloon Daily", "Paid offers",
            "Loyalty Program — LP progress", "362 LP · Diamond · next 540 LP",
            "Ends in 20d 10h", "2026-12-06T12:15:00+05:30",
            "Expected daily minimum",
        ):
            self.assertIn(expected, report)
        self.assertNotIn(">Date minimum<", report)

    def test_evening_and_legacy_slot_two_copy_reports_include_full_run_scope(self):
        for run_label in ("Evening Full Run #2", "Afternoon Full Run #2"):
            report = build_copyable_report({
                **self.summary, "run_label": run_label,
                "accounts_processed": 1, "configured_player_count": 1,
            })
            self.assertIn(run_label, report)
            self.assertIn("Full-roster cycle", report)
            self.assertIn("Gold Daily / Cash Daily / Luckyloon Daily", report)

    def test_copy_report_recognizes_verified_full_roster_backup_scope(self):
        summary = {
            **self.summary,
            "run_label": "Evening Full Run #2",
            "configured_player_count": 1,
            "accounts_processed": 1,
            "player_results": [{
                "pid": "BACKUPPLAYER0001",
                "display_name": "Backup Player",
                "processing_mode": "full_claim",
                "status": "Success",
                "event_rewards": [],
            }],
            "reconciliation": {
                "status": "matched",
                "scope": "full_roster_backup",
                "warnings": [],
                "checks": {"backup_processed_full_configured_roster": True},
                "claim_counts": {
                    "per_account_sum": 0, "category_sum": 0,
                    "recorded_claim_counter": 0,
                },
            },
        }
        report = build_copyable_report(summary)
        self.assertIn("Scope:", report)
        self.assertIn("Full-roster backup", report)
        self.assertIn("All available arithmetic and full-roster scope checks matched.", report)
        self.assertNotIn("full-roster coverage was not evaluated", report)

    def test_copy_report_exposes_progression_diagnostic_evidence_and_masked_account_rows(self):
        diagnostic = {
            "configured_accounts": 2,
            "accounts_with_diagnostics": 1,
            "snapshot_count": 3,
            "accounts_with_completed_rail_scan": 0,
            "inventory_consistency_across_accounts": False,
            "card_status_totals": {
                "Delivered": 0, "Claimable": 0, "Locked": 0, "Unknown": 1,
            },
            "completeness_established": False,
            "delivery_status_established": False,
            "note": "A captured rail scan does not prove portal-wide completeness.",
            "accounts": [{
                "player_id_last4": "1234",
                "snapshot_count": 3,
                "normalized_progression_rail": {
                    "captured_rail_scan_completed": False,
                    "card_status_totals": {
                        "Delivered": 0, "Claimable": 0, "Locked": 0, "Unknown": 1,
                    },
                },
            }],
        }
        report = build_copyable_report({
            **self.summary,
            "progression_inspection_diagnostics": diagnostic,
        })
        self.assertIn("Progression inspection evidence", report)
        self.assertIn("Diagnostic snapshots: 1/2 accounts · 3 snapshots", report)
        self.assertIn("Captured reward-rail scans completed: 0/2 accounts", report)
        self.assertIn("Unknown 1", report)
        self.assertIn("Portal inventory completeness: Not established", report)
        self.assertIn("Delivery-status completeness: Not established", report)
        self.assertIn("…1234", report)
        self.assertNotIn("123456789012", report)

    def test_invalid_summary_type_is_rejected(self):
        with self.assertRaises(TypeError):
            build_copyable_report([])


    def test_copy_report_includes_temporary_reward_and_grouped_snowflake_details(self):
        players = [
            {
                "pid": "COPYPLAYER0001",
                "display_name": "Copy Player A",
                "status": "Success",
                "processing_mode": "full_claim",
                "standard_rewards_checked": True,
                "promotion_scan_completed": True,
                "temporary_reward_scan_completed": True,
                "temporary_rewards": [{
                    "event_id": "new-year-2027",
                    "event_name": "New Year 2027",
                    "reward_id": "daily-snowflake",
                    "reward_name": "Daily Snowflake",
                    "status": "claimed_this_run",
                    "event_period": "04-Dec-2026 to 05-Jan-2027",
                    "source": "portal_dom",
                    "observed_at": "2026-12-04T20:00:00+05:30",
                }],
                "snowflake_balance": {
                    "status": "observed",
                    "value": 25,
                    "source": "portal_dom_header",
                    "observed_at": "2026-12-04T20:01:00+05:30",
                },
            },
            {
                "pid": "COPYPLAYER0002",
                "display_name": "Copy Player B",
                "status": "Success",
                "processing_mode": "full_claim",
                "standard_rewards_checked": True,
                "promotion_scan_completed": True,
                "temporary_reward_scan_completed": True,
                "temporary_rewards": [{
                    "event_id": "new-year-2027",
                    "event_name": "New Year 2027",
                    "reward_id": "daily-snowflake",
                    "reward_name": "Daily Snowflake",
                    "status": "portal_claimed",
                    "event_period": "04-Dec-2026 to 05-Jan-2027",
                    "source": "portal_dom",
                    "observed_at": "2026-12-04T20:00:00+05:30",
                }],
                "snowflake_balance": {
                    "status": "observed",
                    "value": 25,
                    "source": "portal_dom_header",
                    "observed_at": "2026-12-04T20:01:00+05:30",
                },
            },
        ]
        activity = build_account_activity_records(players)
        report = build_copyable_report({**self.summary, "account_activity": activity})

        self.assertIn("Temporary Rewards", report)
        self.assertIn("New Year 2027 — Daily Snowflake", report)
        self.assertIn("04-Dec-2026 to 05-Jan-2027", report)
        self.assertIn("Snowflake Wallet Balance", report)
        self.assertIn("25 Snowflakes", report)
        self.assertIn("2 account(s) read · 1 wallet balance group(s) · 0 unavailable · 0 not checked", report)
        self.assertIn("Copy Player A", report)
        self.assertIn("Copy Player B", report)


    def test_copy_report_displays_wallet_counts_as_first_class_read_only_data(self):
        players = [{
            "pid": "COPYWALLET0001",
            "display_name": "Copy Wallet",
            "status": "Success",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "daily": 1,
            "daily_portal_status": "claimed",
            "standard_store_claimed_this_run": 3,
            "standard_store_claimed_indices": [1, 2, 3],
            "standard_store_portal_status": ["claimed", "claimed", "claimed"],
            "progression_checked": True,
            "snowflake_balance": {
                "status": "observed", "value": 2500,
                "source": "portal_dom_header",
                "observed_at": "2026-12-06T07:10:00+05:30",
            },
            "event_rewards": [],
        }]
        activity = build_account_activity_records(players)
        report = build_copyable_report({
            **self.summary,
            "player_results": players,
            "account_activity": activity,
            "accounts_processed": 1,
        })
        self.assertIn("Snowflake Wallet Balance", report)
        self.assertIn("2,500 Snowflakes", report)
        self.assertIn("current balance, not the number of Daily Snowflake claims", report)
        self.assertNotIn("Snowflake Balance</span>", report)

    def test_copy_report_lists_preexisting_claims_by_member_and_reward_with_masked_id(self):
        report = build_copyable_report({
            **self.summary,
            "accounts_processed": 1,
            "configured_player_count": 1,
            "preexisting_portal_claims": [{
                "player_id_last4": "62E4",
                "display_name": "annu411",
                "reward_category": "loyalty",
                "reward_name": "Silver — 70 LP",
                "first_observed_at_ist": "2026-12-06T05:50:00+05:30",
                "last_observed_at_ist": "2026-12-06T12:05:00+05:30",
                "observation_count": 2,
                "first_observed_run_label": "Primary Run",
                "last_observed_run_label": "Afternoon Full Run #1",
                "last_observed_run_id": "789012",
                "run_ids": ["123456", "789012"],
                "actor": "player",
                "attribution_basis": "no_matching_bot_claim_or_attempt_in_category_ledger",
            }],
        })
        self.assertIn("Already Claimed Before Bot Check", report)
        self.assertIn("annu411", report)
        self.assertIn("…62E4", report)
        self.assertIn("Silver — 70 LP", report)
        self.assertIn("Player-claimed", report)
        self.assertIn("Attribution", report)
        self.assertIn("two-actor process", report)
        self.assertIn("First observed / run", report)
        self.assertIn("Latest observed / run", report)
        self.assertIn("Afternoon Full Run #1", report)
        self.assertIn("12:05 PM IST", report)
        self.assertNotIn("12345678901262E4", report)

    def test_copy_report_keeps_legacy_actor_unknown_as_unresolved(self):
        report = build_copyable_report({
            **self.summary,
            "accounts_processed": 1,
            "configured_player_count": 1,
            "preexisting_portal_claims": [{
                "player_id_last4": "62E4",
                "display_name": "annu411",
                "reward_category": "loyalty",
                "reward_name": "Silver — 70 LP",
                "actor": "unknown_portal_actor",
                "first_observed_at_ist": "2026-12-06T05:50:00+05:30",
                "last_observed_at_ist": "2026-12-06T05:50:00+05:30",
            }],
        })
        self.assertIn("Attribution unresolved", report)
        self.assertNotIn("Player-claimed</td>", report)


    def test_copy_report_nests_campaign_context_inside_temporary_rewards(self):
        player = {
            "pid": "COPYTEMPORARY0001",
            "display_name": "Campaign Player",
            "status": "Success",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "promotion_scan_completed": True,
            "promotion_scan_completed_at_ist": "2026-12-08T05:45:00+05:30",
            "promotions_observed": [{
                "key": "daily-snowflake",
                "title": "Daily Snowflake",
                "status": "claimed_this_run",
                "claim_count": 1,
                "card_text": "Daily Snowflake 1/1 LEFT Free",
                "button_text": "Claim",
            }],
            "promotion_summary_observations": [{
                "key": "daily-snowflake",
                "title": "Daily Snowflake",
                "status": "claimed_this_run",
            }],
            "temporary_event_context": {
                "status": "observed",
                "source": "portal_dom_navigation",
                "observed_at": "2026-12-08T05:45:00+05:30",
                "event_name": "New Year 2027",
                "event_id": "new-year-2027",
                "event_path": "/new-year-2027",
                "time_remaining": "24d 3h",
            },
            "event_rewards": [],
        }
        report = build_copyable_report({
            **self.summary,
            "accounts_processed": 1,
            "configured_player_count": 1,
            "player_results": [player],
        })

        self.assertIn("Temporary Rewards", report)
        self.assertIn("Campaign: New Year 2027", report)
        self.assertIn("owner-confirmed shared claim link", report)
        self.assertNotIn("reward linkage not established", report)
        self.assertNotIn("Active Temporary Event", report)
        self.assertEqual(report.count("Daily Snowflake"), 1)


    def test_copy_report_shares_backup_followups_and_compact_totals_while_retaining_full_history(self):
        activity = [{
            "account": "Backup Player · …0008", "display_name": "Backup Player", "player_id_last4": "0008",
            "daily": {"state": "retry_queued", "label": "Retry queued", "detail": "Daily confirmation missing"},
            "store": {"state": "checked", "count": 0, "item_states": []},
            "progression": {"state": "checked_no_reward", "label": "Checked", "detail": "No reward"},
            "loyalty": "0 confirmed",
            "loyalty_profile": {
                "status": "observed", "lp_balance_status": "observed", "lp_balance": 24,
                "current_level": "Bronze", "next_level_threshold": 40,
                "tiers": [{"tier_name": "Bronze", "threshold": 40, "status": "delivered"}],
            },
            "snowflake_balance": {"state": "observed", "count": 5},
            "promotions": "Not checked", "events": "Not checked",
        }]
        compact = build_backup_compact_summary([{
            "account": "Backup Player · …0008",
            "loyalty_profile": {
                "status": "observed", "lp_balance_status": "observed", "lp_balance": 24,
                "tiers": [{"tier_name": "Bronze", "threshold": 40, "status": "delivered"}],
            },
            "progression": {
                "state": "checked_no_reward", "count": 0,
                "grenades": {"available": True, "count": 78, "status": "pass", "freshness": "Fresh"},
            },
            "snowflake_balance": {"state": "observed", "count": 5},
        }])
        followups = [{
            "display_name": "Backup Player", "player_id_last4": "0008",
            "targets": ["Daily Reward"], "source_run_label": "Primary Run",
            "status": "Saved target · portal availability not revalidated",
        }]
        report = build_copyable_report({
            **self.summary, "run_label": "Afternoon Full Run #1",
            "accounts_processed": 1, "configured_player_count": 1,
            "account_activity": activity,
            "player_results": [{
                "player_id_last4": "0008", "display_name": "Backup Player",
                "status": "Partial", "processing_mode": "full_claim",
                "standard_rewards_checked": True, "daily_unconfirmed": True,
                "daily_portal_status": "unknown", "store_portal_status": ["claimed"] * 3,
            }],
            "backup_compact_summary": compact, "outstanding_bot_followups": followups,
            "preexisting_portal_claims": [{
                "player_id_last4": "0008", "display_name": "Backup Player",
                "reward_category": "store", "reward_name": "Legacy Tier Reward XYZ",
                "actor": "player", "first_observed_at_ist": "2026-12-08T05:45:00+05:30",
                "last_observed_at_ist": "2026-12-08T12:05:00+05:30",
            }],
        })
        self.assertIn("Backup Cycle Detail — Compact", report)
        self.assertIn("Outstanding Bot Follow-ups", report)
        self.assertIn("Daily Reward", report)
        self.assertIn("Legacy Tier Reward XYZ", report)
        self.assertIn("05:45", report)
        self.assertIn("Backup Player · …0008", report)



    def test_copy_report_renders_full_roster_run_comparison(self):
        comparison = {
            "status": "available",
            "baseline": {
                "run_label": "Primary Run",
                "timestamp": "2026-12-08T05:40:00",
                "accounts_processed": 37,
                "configured_player_count": 37,
            },
            "metrics": [{
                "label": "Confirmed claims", "previous": 120,
                "current": 140, "delta": 20, "format": "count",
            }],
            "note": "Same configured account count and full_claim coverage.",
        }
        report = build_copyable_report({
            **self.summary,
            "run_comparison": comparison,
        })
        self.assertIn("Full-roster run comparison", report)
        self.assertIn("Primary Run", report)
        self.assertIn("+20", report)
        self.assertIn("Same configured account count", report)


if __name__ == "__main__":
    unittest.main()
