import unittest

from account_activity_report import (
    build_account_activity_records,
    render_account_activity_section,
    summarize_account_activity,
)


class AccountActivityReportTests(unittest.TestCase):
    def test_promotional_only_run_marks_daily_store_and_uninspected_progression_not_checked(self):
        records = build_account_activity_records([{
            "pid": "PLAYER0001",
            "display_name": "Promo Player",
            "status": "Promotional Check Complete",
            "processing_mode": "promotional_only",
            "daily_portal_status": "not_checked",
            "standard_rewards_checked": False,
            "promotion_scan_completed": True,
            "promotions_observed": [],
            "progression_checked": False,
        }])

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["daily"]["state"], "not_checked")
        self.assertEqual(records[0]["store"]["state"], "not_checked")
        self.assertEqual(records[0]["progression"]["state"], "not_checked")
        categories = {row["label"]: row["value"] for row in summarize_account_activity(records)}
        self.assertEqual(categories["Daily"], "Not checked")
        self.assertEqual(categories["Store"], "Not checked")
        self.assertEqual(categories["Progression Program"], "Not checked")
        self.assertIn("scanned", categories["Promotions"])

    def test_portal_claimed_daily_without_audit_is_not_credited_to_bot(self):
        records = build_account_activity_records([{
            "pid": "PLAYERB91F",
            "display_name": "Umang1984",
            "status": "Success",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "daily": 0,
            "daily_portal_status": "portal_claimed",
            "daily_unconfirmed": False,
            "preexisting_portal_claims": [],
        }])
        daily = records[0]["daily"]
        self.assertEqual(daily["state"], "portal_claimed")
        self.assertEqual(daily["label"], "Portal says claimed")
        self.assertIn("Actor is unknown", daily["detail"])
        self.assertNotIn("Claimed by bot", daily["label"])
        self.assertTrue(records[0]["attention_required"])
        self.assertIn("unknown provenance", records[0]["next_action"].lower())

    def test_audited_preexisting_portal_claim_is_still_not_a_bot_claim(self):
        records = build_account_activity_records([{
            "pid": "PLAYER62E4",
            "display_name": "annu411",
            "status": "Success",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "daily": 0,
            "daily_portal_status": "portal_claimed",
            "daily_unconfirmed": False,
            "preexisting_portal_claims": [{
                "reward_category": "daily",
                "reward_key": "daily",
                "reward_name": "Daily Reward",
                "actor": "unknown_portal_actor",
            }],
        }])
        self.assertEqual(records[0]["daily"]["state"], "portal_claimed")
        self.assertIn("before bot interaction", records[0]["daily"]["detail"])
        self.assertFalse(records[0]["daily"]["attention_required"])

    def test_bot_confirmed_daily_and_unconfirmed_daily_are_distinguished(self):
        records = build_account_activity_records([
            {
                "pid": "PLAYER0001", "display_name": "Claimed",
                "status": "Success", "processing_mode": "full_claim",
                "standard_rewards_checked": True, "daily": 1,
                "daily_portal_status": "claimed",
            },
            {
                "pid": "PLAYER0002", "display_name": "Pending",
                "status": "Partial", "processing_mode": "full_claim",
                "standard_rewards_checked": True, "daily": 0,
                "daily_portal_status": "unknown", "daily_unconfirmed": True,
                "retry_required": True,
            },
        ])
        self.assertEqual(records[0]["daily"]["state"], "claimed_by_bot")
        self.assertEqual(records[1]["daily"]["state"], "retry_queued")
        self.assertIn("retry candidate", records[1]["daily"]["detail"])

    def test_progression_overlay_and_empty_scan_remain_individual_pending_accounts(self):
        records = build_account_activity_records([
            {
                "pid": "OVERLAY0001", "display_name": "Freaksson",
                "status": "Promotional Check Complete", "processing_mode": "promotional_only",
                "progression_deferred": True, "progression_checked": False,
                "progression_reinspection_attempted": True,
                "progression_last_outcome_category": "overlay_blocked",
                "progression_last_reason": (
                    "popup/overlay safety guard blocked carousel recheck; "
                    "popup_context={\"private\":\"not for report\"}"
                ),
                "progression_same_outcome_count": 4,
                "progression_inspection_attempts": 4,
                "progression_inspection_slots_used": 4,
                "progression_manual_attention_required": True,
                "grenade_balance": None,
                "grenade_balance_carry_forward": {
                    "last_observed_count": 78,
                    "last_observed_date": "2026-11-26",
                    "expected_minimum_at_observation": 78,
                    "expected_minimum_as_of": 78,
                    "next_milestone_at_observation": 123,
                    "remaining_to_milestone_at_observation": 45,
                    "status_at_observation": "pass",
                },
            },
            {
                "pid": "EMPTYSCAN0002", "display_name": "AnwrHatela",
                "status": "Promotional Check Complete", "processing_mode": "promotional_only",
                "progression_deferred": True, "progression_checked": False,
                "progression_reinspection_attempted": True,
                "progression_last_outcome_category": "empty_scan",
                "progression_last_reason": "Queued Progression inspection found no currently visible claimable reward.",
                "progression_inspection_slots_used": 4,
                "progression_manual_attention_required": True,
            },
        ])
        self.assertEqual(len(records), 2)
        first = records[0]["progression"]
        self.assertEqual(first["state"], "blocked")
        self.assertTrue(first["pending_inspection"])
        self.assertIn("4/4 safe slots used", first["detail"])
        self.assertIn("78 Grenades", first["grenades"]["detail"])
        self.assertIn("Carried forward", first["grenades"]["detail"])
        self.assertIn("2026-11-26", first["grenades"]["detail"])
        self.assertIn("123", first["grenades"]["detail"])
        self.assertIn("45 to go", first["grenades"]["detail"])
        self.assertIn("all 4/4 safe inspection slots", first["next_action"])
        self.assertNotIn("popup_context", first["detail"])
        self.assertIn("Manual attention required", first["next_action"])

        second = records[1]["progression"]
        self.assertEqual(second["state"], "pending")
        self.assertIn("empty scan", second["label"].lower())
        self.assertTrue(second["pending_inspection"])
        self.assertIn("empty scan is not proof", second["next_action"].lower())

    def test_render_shows_one_masked_account_entry_per_player_and_next_action(self):
        records = build_account_activity_records([
            {
                "pid": "SENSITIVEPLAYER0001", "display_name": "Player One",
                "status": "Promotional Check Complete", "processing_mode": "promotional_only",
                "progression_deferred": True, "progression_checked": False,
                "progression_last_outcome_category": "empty_scan",
                "progression_inspection_slots_used": 4,
            },
            {
                "pid": "SENSITIVEPLAYER0002", "display_name": "Player Two",
                "status": "Promotional Check Complete", "processing_mode": "promotional_only",
            },
        ])
        report = render_account_activity_section(records)
        self.assertIn("Reward Summary", report)
        self.assertIn("Progression reinspection queue: 1 account(s) pending", report)
        self.assertNotIn("Player One", report)
        self.assertNotIn("Player Two", report)
        self.assertNotIn("SENSITIVEPLAYER0001", report)
        self.assertNotIn("SENSITIVEPLAYER0002", report)


    def test_identical_activity_groups_accounts_and_preserves_per_account_details(self):
        players = [
            {
                "pid": "FULLIDENTIFIERPLAYER0001", "display_name": "Player One",
                "status": "Partial", "processing_mode": "progression_queue_only",
                "standard_rewards_checked": False, "daily_portal_status": "not_checked",
                "store_portal_status": ["not_checked", "not_checked", "not_checked"],
                "progression_deferred": True, "progression_checked": False,
                "progression_reinspection_attempted": True,
                "progression_last_outcome_category": "empty_scan",
                "progression_last_reason": "Queued Progression inspection found no currently visible claimable reward.",
                "progression_same_outcome_count": 1,
                "progression_inspection_attempts": 2,
                "progression_inspection_slots_used": 2,
                "progression_manual_attention_required": False,
                "grenade_balance": {
                    "status": "pass", "current_count": 81, "expected_minimum": 81,
                    "next_milestone": 123, "remaining_to_next_milestone": 42,
                },
            },
            {
                "pid": "FULLIDENTIFIERPLAYER0002", "display_name": "Player Two",
                "status": "Partial", "processing_mode": "progression_queue_only",
                "standard_rewards_checked": False, "daily_portal_status": "not_checked",
                "store_portal_status": ["not_checked", "not_checked", "not_checked"],
                "progression_deferred": True, "progression_checked": False,
                "progression_reinspection_attempted": True,
                "progression_last_outcome_category": "empty_scan",
                "progression_last_reason": "Queued Progression inspection found no currently visible claimable reward.",
                "progression_same_outcome_count": 4,
                "progression_inspection_attempts": 6,
                "progression_inspection_slots_used": 2,
                "progression_manual_attention_required": False,
                "grenade_balance": {
                    "status": "pass", "current_count": 24, "expected_minimum": 24,
                    "next_milestone": 56, "remaining_to_next_milestone": 32,
                },
            },
        ]
        records = build_account_activity_records(players)
        report = render_account_activity_section(records)

        self.assertIn("Reward Summary", report)
        self.assertIn("Progression reinspection queue: 2 account(s) pending", report)
        self.assertNotIn("Player One", report)
        self.assertNotIn("Player Two", report)
        self.assertNotIn("FULLIDENTIFIERPLAYER0001", report)
        self.assertNotIn("FULLIDENTIFIERPLAYER0002", report)

    def test_different_manual_attention_action_keeps_accounts_in_separate_groups(self):
        common = {
            "status": "Partial", "processing_mode": "progression_queue_only",
            "standard_rewards_checked": False, "daily_portal_status": "not_checked",
            "store_portal_status": ["not_checked", "not_checked", "not_checked"],
            "progression_deferred": True, "progression_checked": False,
            "progression_reinspection_attempted": True,
            "progression_last_outcome_category": "empty_scan",
            "progression_last_reason": "Queued Progression inspection found no currently visible claimable reward.",
            "progression_inspection_slots_used": 2,
        }
        records = build_account_activity_records([
            {**common, "pid": "PLAYER0001", "display_name": "Needs Review",
             "progression_same_outcome_count": 5, "progression_manual_attention_required": True},
            {**common, "pid": "PLAYER0002", "display_name": "Still Eligible",
             "progression_same_outcome_count": 1, "progression_manual_attention_required": False},
        ])
        report = render_account_activity_section(records)

        self.assertIn("Needs Review · …0001", report)
        self.assertNotIn("Still Eligible · …0002", report)
        self.assertIn("Manual attention required", report)

    def test_partial_store_confirmations_keep_unconfirmed_item_and_retry_visible(self):
        record = build_account_activity_records([{
            "pid": "STOREPARTIAL0001",
            "display_name": "Partial Store Player",
            "status": "Partial",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "daily": 1,
            "daily_portal_status": "claimed",
            "store": 2,
            "store_claimed_indices": [1, 2],
            "store_unconfirmed_indices": [3],
            "store_portal_status": ["claimed", "claimed", "available"],
            "progression_checked": True,
            "event_rewards": [],
        }])[0]

        store = record["store"]
        self.assertEqual(store["state"], "retry_queued")
        self.assertEqual(store["count"], 2)
        self.assertIn("2 confirmed · retry queued", store["label"])
        self.assertIn("confirmed item(s) #1, #2", store["detail"])
        self.assertIn("Unconfirmed Store item(s): #3", store["detail"])
        self.assertIn("do not retry confirmed items", store["next_action"])
        self.assertTrue(record["attention_required"])

    def test_empty_scan_below_next_milestone_is_not_actionable_attention(self):
        record = build_account_activity_records([{
            "pid": "MILESTONE0001",
            "display_name": "Milestone Player",
            "status": "Partial",
            "processing_mode": "progression_queue_only",
            "standard_rewards_checked": False,
            "progression_deferred": True,
            "progression_checked": False,
            "progression_reinspection_attempted": True,
            "progression_last_outcome_category": "empty_scan",
            "progression_last_reason": "Queued Progression inspection found no currently visible claimable reward.",
            "progression_same_outcome_count": 3,
            "progression_inspection_attempts": 4,
            "progression_inspection_slots_used": 4,
            "progression_manual_attention_required": True,
            "grenade_balance": {
                "status": "pass",
                "current_count": 137,
                "expected_minimum": 100,
                "next_milestone": 141,
                "remaining_to_next_milestone": 4,
            },
        }])[0]

        pp = record["progression"]
        self.assertEqual(pp["state"], "pending")
        self.assertTrue(pp["pending_inspection"])
        self.assertFalse(pp["attention_required"])
        self.assertTrue(pp["manual_attention_required"])
        self.assertIn("No claimable reward", pp["label"])
        self.assertIn("4 more Grenades required", pp["detail"])
        self.assertIn("No claim action is available", pp["next_action"])
        self.assertFalse(record["attention_required"])
        self.assertEqual(record["account_status"], "Pending inspection")

        summary = {row["label"]: row["value"] for row in summarize_account_activity([record])}
        self.assertIn("1 pending", summary["Progression Program"])


    def test_empty_scan_requires_fresh_validated_balance_for_milestone_wait(self):
        common = {
            "status": "Partial",
            "processing_mode": "progression_queue_only",
            "standard_rewards_checked": False,
            "progression_deferred": True,
            "progression_checked": False,
            "progression_reinspection_attempted": True,
            "progression_last_outcome_category": "empty_scan",
            "progression_last_reason": "Queued Progression inspection found no currently visible claimable reward.",
            "progression_manual_attention_required": True,
        }
        records = build_account_activity_records([
            {
                **common,
                "pid": "CARRIED0001",
                "grenade_balance_carry_forward": {
                    "last_observed_count": 137,
                    "last_observed_date": "2026-11-26",
                    "expected_minimum_at_observation": 100,
                    "next_milestone_at_observation": 141,
                    "remaining_to_milestone_at_observation": 4,
                    "status_at_observation": "pass",
                },
            },
            {
                **common,
                "pid": "INVALID0002",
                "grenade_balance": {
                    "status": "below_minimum",
                    "current_count": 137,
                    "expected_minimum": 141,
                    "next_milestone": 141,
                    "remaining_to_next_milestone": 4,
                },
            },
        ])

        for record in records:
            pp = record["progression"]
            self.assertEqual(pp["state"], "pending")
            self.assertTrue(pp["pending_inspection"])
            self.assertTrue(pp["attention_required"])
            self.assertTrue(record["attention_required"])
            self.assertNotIn("No claimable reward", pp["label"])
            self.assertIn("Manual attention required", pp["next_action"])


    def test_promotional_only_loyalty_is_not_checked_even_when_config_flag_is_false(self):
        record = build_account_activity_records([{
            "pid": "PROMOLOYA0001",
            "display_name": "Promo Loyalty",
            "status": "Promotional Check Complete",
            "processing_mode": "promotional_only",
            "has_loyalty": False,
            "loyalty": 0,
            "standard_rewards_checked": False,
            "promotion_scan_completed": True,
        }])[0]
        self.assertEqual(record["loyalty"], "Not checked")

    def test_store_item_portal_states_are_preserved_and_named_in_shared_render(self):
        record = build_account_activity_records([{
            "pid": "STOREMIXED0001",
            "display_name": "Store Mixed",
            "status": "Success",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "store": 2,
            "store_claimed_indices": [1, 3],
            "store_unconfirmed_indices": [],
            "store_portal_status": ["claimed", "portal_claimed", "claimed"],
            "progression_checked": True,
        }])[0]
        items = record["store"]["item_states"]
        self.assertEqual(
            [(item["name"], item["state"]) for item in items],
            [
                ("Gold Daily", "new_claim_confirmed"),
                ("Cash Daily", "already_claimed"),
                ("Luckyloon Daily", "new_claim_confirmed"),
            ],
        )
        report = render_account_activity_section([record])
        self.assertIn("Gold Daily: new claim confirmed", report)
        self.assertIn("Cash Daily: already claimed", report)
        self.assertIn("Luckyloon Daily: new claim confirmed", report)


if __name__ == "__main__":
    unittest.main()
