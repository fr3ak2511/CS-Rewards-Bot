import unittest

from account_activity_report import (
    build_account_activity_records,
    render_account_activity_section,
    render_unresolved_portal_claims_email_section,
    render_snowflake_balance_section,
    summarize_account_activity,
    summarize_attention_classifications,
    summarize_report_attention_count,
    build_backup_compact_summary,
    render_backup_compact_summary,
    render_progression_inspection_diagnostic_summary,
    render_outstanding_bot_followups,
)


class AccountActivityReportTests(unittest.TestCase):

    def test_missing_progression_checked_flag_does_not_infer_a_completed_check(self):
        records = build_account_activity_records([
            {
                "pid": "NOFLAG0001", "status": "Success",
                "processing_mode": "full_claim", "progression": 0,
            },
            {
                "pid": "CONFIRMED0002", "status": "Success",
                "processing_mode": "full_claim", "progression": 1,
            },
            {
                "pid": "EXPLICIT0003", "status": "Success",
                "processing_mode": "full_claim", "progression": 0,
                "progression_checked": True,
            },
        ])
        self.assertEqual(records[0]["progression"]["state"], "not_checked")
        self.assertEqual(records[0]["progression"]["count"], 0)
        self.assertEqual(records[1]["progression"]["state"], "confirmed")
        self.assertEqual(records[1]["progression"]["count"], 1)
        self.assertEqual(records[2]["progression"]["state"], "checked_no_reward")
        self.assertIn("Outcome recorded", records[2]["progression"]["label"])

    def test_progression_diagnostic_renderer_separates_page_snapshots_from_rail_scans(self):
        diagnostic = {
            "configured_accounts": 37,
            "accounts_with_diagnostics": 37,
            "snapshot_count": 217,
            "accounts_with_completed_rail_scan": 0,
            "inventory_consistency_across_accounts": False,
            "card_status_totals": {
                "Delivered": 0, "Claimable": 0, "Locked": 0, "Unknown": 37,
            },
            "completeness_established": False,
            "delivery_status_established": False,
            "note": "A captured rail scan does not prove portal-wide completeness.",
            "accounts": [{
                "player_id_last4": "0001",
                "snapshot_count": 6,
                "normalized_progression_rail": {
                    "captured_rail_scan_completed": False,
                    "card_status_totals": {
                        "Delivered": 0, "Claimable": 0, "Locked": 0, "Unknown": 1,
                    },
                },
            }],
        }
        report = render_progression_inspection_diagnostic_summary(
            diagnostic, include_account_rows=True
        )
        self.assertIn("Diagnostic snapshots: 37/37 accounts · 217 snapshots", report)
        self.assertIn("Captured reward-rail scans completed: 0/37 accounts", report)
        self.assertIn("Unknown 37", report)
        self.assertIn("Portal inventory completeness: Not established", report)
        self.assertIn("Delivery-status completeness: Not established", report)
        self.assertIn("…0001", report)
        self.assertNotIn("portal-wide completeness was established", report)

    def test_backup_compact_progression_summary_uses_recorded_state_language(self):
        compact = build_backup_compact_summary([{
            "account": "Player · …0001",
            "progression": {"state": "checked_no_reward", "count": 0, "outcome": ""},
        }])
        rendered = render_backup_compact_summary(compact)
        self.assertIn("1/1 accounts with a Progression state recorded", rendered)
        self.assertIn("0 account-level state unknown", rendered)
        self.assertNotIn("accounts checked", rendered)

    def test_zero_purchase_profile_reports_iron_zero_locked_tiers_and_cycle(self):
        # Only the four initial carousel cards are directly visible in
        # the supplied zero-purchase screenshot; later positions are not assumed.
        tier_specs = (("Iron", 10), ("Bronze", 40), ("Silver", 70), ("Gold", 110))
        players = [
            {
                "pid": "LOYALTYZERO0001", "display_name": "Zero LP Player",
                "status": "Success", "processing_mode": "full_claim", "has_loyalty": True,
                "loyalty_program": {"status": "checked", "claimed_count": 0, "snapshot": {
                    "status": "observed", "program_title": "Loyalty Program",
                    "ends_in_text": "Ends in 20d 2h",
                    "observed_at": "2026-12-06T20:46:00+05:30",
                    "cycle_key": "loyalty-program:2026-12-26", "current_level": "Iron",
                    "lp_balance": {"status": "observed", "value": 0, "next_level_threshold": 10},
                    "tiers": [
                        {"tier_name": name, "threshold": threshold, "status": "locked"}
                        for name, threshold in tier_specs
                    ],
                }},
            },
            {"pid": "LOYALTYUNCK0002", "display_name": "Promo Only Player",
             "status": "Success", "processing_mode": "promotional_only", "has_loyalty": True},
        ]
        records = build_account_activity_records(players)
        self.assertEqual(records[0]["loyalty_profile"]["lp_balance_status"], "observed")
        self.assertEqual(records[0]["loyalty_profile"]["lp_balance"], 0)
        self.assertEqual(records[0]["loyalty_profile"]["current_level"], "Iron")
        self.assertFalse(records[0]["loyalty_attention"])
        self.assertEqual(records[1]["loyalty_profile"]["status"], "not_checked")
        profile = {x["label"]: x for x in summarize_account_activity(records)}["Loyalty Program — LP progress"]
        self.assertIn("1 profile(s) observed", profile["value"])
        self.assertIn("1 not checked", profile["value"])
        self.assertIn("0 LP · Iron · next 10 LP", profile["detail"])
        self.assertIn("Ends in 20d 2h", profile["detail"])
        self.assertIn("2026-12-06T20:46:00+05:30", profile["detail"])
        self.assertIn("Iron (10 LP): Locked", profile["detail"])
        self.assertIn("Gold (110 LP): Locked", profile["detail"])
        self.assertNotIn("Iron (10 LP): Delivered", profile["detail"])
        self.assertNotIn("Bronze (40 LP): Claimable", profile["detail"])

    def test_purchasing_profile_reports_diamond_balance_and_delivered_tiers(self):
        tiers = [
            {"tier_name": "Iron", "threshold": 10, "status": "delivered"},
            {"tier_name": "Bronze", "threshold": 40, "status": "delivered"},
            {"tier_name": "Silver", "threshold": 70, "status": "delivered"},
            {"tier_name": "Gold", "threshold": 110, "status": "delivered"},
            {"tier_name": "Platinum", "threshold": 180, "status": "delivered"},
            {"tier_name": "Diamond", "threshold": 340, "status": "delivered"},
            {"tier_name": "Master", "threshold": 540, "status": "locked"},
            {"tier_name": "Grand Master", "threshold": 820, "status": "locked"},
            {"tier_name": "Challenger", "threshold": 1220, "status": "locked"},
        ]
        records = build_account_activity_records([{
            "pid": "LOYALTYPURCH0001", "display_name": "Purchasing Player",
            "status": "Success", "processing_mode": "full_claim", "has_loyalty": True,
            "loyalty": 0, "loyalty_program": {
                "status": "checked", "claimed_count": 0,
                "snapshot": {
                    "status": "observed", "program_title": "Loyalty Program",
                    "ends_in_text": "Ends in 20d 2h",
                    "observed_at": "2026-12-06T20:46:30+05:30",
                    "cycle_key": "loyalty-program:2026-12-26", "current_level": "Diamond",
                    "lp_balance": {"status": "observed", "value": 418, "next_level_threshold": 540},
                    "tiers": tiers,
                },
            },
        }])
        self.assertEqual(records[0]["loyalty_profile"]["lp_balance"], 418)
        self.assertEqual(records[0]["loyalty_profile"]["current_level"], "Diamond")
        self.assertEqual(records[0]["loyalty_profile"]["next_level_threshold"], 540)
        self.assertFalse(records[0]["loyalty_attention"])
        profile = {x["label"]: x for x in summarize_account_activity(records)}["Loyalty Program — LP progress"]
        self.assertIn("418 LP · Diamond · next 540 LP", profile["detail"])
        self.assertIn("Diamond (340 LP): Delivered", profile["detail"])
        self.assertIn("Master (540 LP): Locked", profile["detail"])
        self.assertIn("Grand Master (820 LP): Locked", profile["detail"])
        self.assertIn("Challenger (1,220 LP): Locked", profile["detail"])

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
        self.assertEqual(categories["Daily Reward"], "Not checked")
        self.assertEqual(categories["Gold Daily"], "Not checked")
        self.assertEqual(categories["Cash Daily"], "Not checked")
        self.assertEqual(categories["Luckyloon Daily"], "Not checked")
        self.assertEqual(categories["Progression Program"], "Not checked")
        self.assertIn("scanned", categories["Promotions"])

    def test_change_only_email_portal_claim_section_lists_daily_and_store_with_actor_unknown(self):
        records = build_account_activity_records([{
            "pid": "PLAYERB91F",
            "display_name": "Umang1984",
            "status": "Success",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "daily": 0,
            "daily_portal_status": "portal_claimed",
            "daily_unconfirmed": False,
            "store": 0,
            "store_portal_status": ["claimed", "portal_claimed", "claimed"],
            "store_claimed_indices": [1, 3],
            "store_unconfirmed_indices": [],
        }])

        report = render_unresolved_portal_claims_email_section(records)

        self.assertIn("Unresolved portal-claimed rewards · 2 observation(s)", report)
        self.assertIn("Umang1984 · …B91F", report)
        self.assertIn("Daily Reward · Actor unknown", report)
        self.assertIn("Cash Daily · Actor unknown", report)
        self.assertIn("no matching current-cycle bot confirmation", report)
        self.assertNotIn("PLAYERB91F", report)
        self.assertNotIn("Claimed by bot", report)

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
            "store_portal_status": ["claimed", "claimed", "claimed"],
        }])
        daily = records[0]["daily"]
        self.assertEqual(daily["state"], "portal_claimed")
        self.assertEqual(daily["label"], "Portal says claimed")
        self.assertIn("Actor is unknown", daily["detail"])
        self.assertNotIn("Claimed by bot", daily["label"])
        self.assertFalse(daily["attention_required"])
        self.assertFalse(records[0]["attention_required"])
        self.assertEqual(records[0]["attention_classification"], "Informational")
        self.assertTrue(records[0]["informational"])
        self.assertNotIn("Claimed by bot", daily["label"])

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
        self.assertIn("Pending Reinspection — safe follow-up", report)
        self.assertIn("1 account(s)", report)
        self.assertIn("Player One · …0001", report)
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
        self.assertIn("Progression Program — Grenade progress", report)
        # Both empty scans are below their next reward thresholds, so they are
        # informational milestone waits rather than claim failures.
        self.assertNotIn("Pending Reinspection — safe follow-up", report)
        self.assertIn("42 more", report)
        self.assertIn("32 more", report)
        self.assertIn("Player One · …0001", report)
        self.assertIn("Player Two · …0002", report)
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
        self.assertIn("Pending Reinspection — safe follow-up", report)
        self.assertIn("Still Eligible · …0002", report)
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

    def test_durable_manual_attention_overrides_below_milestone_wait(self):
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
        self.assertFalse(pp["milestone_wait"])
        self.assertTrue(pp["attention_required"])
        self.assertTrue(pp["manual_attention_required"])
        self.assertNotIn("No claimable reward", pp["label"])
        self.assertIn("manual attention required", pp["detail"])
        self.assertIn("Manual attention required", pp["next_action"])
        self.assertTrue(record["attention_required"])
        self.assertEqual(record["attention_classification"], "Action Required")
        self.assertEqual(record["account_status"], "Needs attention")

        summary = {row["label"]: row["value"] for row in summarize_account_activity([record])}
        self.assertIn("1 action required", summary["Progression Program"])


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
        self.assertIn(">Gold Daily</strong>", report)
        self.assertIn(">Cash Daily</strong>", report)
        self.assertIn(">Luckyloon Daily</strong>", report)
        self.assertIn("bot-confirmed", report)
        self.assertIn("already claimed before bot check", report)



    def test_each_standard_store_reward_has_its_own_aggregate(self):
        players = [
            {
                "pid": "STOREPLAYER0001", "display_name": "First Store Player",
                "status": "Success", "processing_mode": "full_claim",
                "standard_rewards_checked": True, "store_claimed_indices": [1],
                "store_unconfirmed_indices": [],
                "store_portal_status": ["claimed", "claimable", "claimed"],
            },
            {
                "pid": "STOREPLAYER0002", "display_name": "Second Store Player",
                "status": "Success", "processing_mode": "full_claim",
                "standard_rewards_checked": True, "store_claimed_indices": [],
                "store_unconfirmed_indices": [],
                "store_portal_status": ["claimed", "claimed", "claimed"],
            },
            {
                "pid": "STOREPLAYER0003", "display_name": "Promo Only Player",
                "status": "Success", "processing_mode": "promotional_only",
                "standard_rewards_checked": False,
                "store_portal_status": ["not_checked", "not_checked", "not_checked"],
            },
        ]
        records = build_account_activity_records(players)
        categories = {item["label"]: item for item in summarize_account_activity(records)}
        self.assertIn("1 bot-confirmed", categories["Gold Daily"]["value"])
        self.assertIn("1 already claimed before bot check · actor unknown", categories["Gold Daily"]["value"])
        self.assertIn("1 available · not confirmed", categories["Cash Daily"]["value"])
        self.assertIn("1 already claimed before bot check · actor unknown", categories["Cash Daily"]["value"])
        self.assertIn("2 already claimed before bot check · actor unknown", categories["Luckyloon Daily"]["value"])
        for name in ("Gold Daily", "Cash Daily", "Luckyloon Daily"):
            self.assertIn("1 not checked", categories[name]["value"])
        self.assertNotIn("Store", categories)

    def test_promotion_observation_count_parses_reportable_label_correctly(self):
        promo = {
            "key": "daily-snowflake",
            "title": "Daily Snowflake",
            "status": "claimed_this_run",
            "claim_count": 1,
            "card_text": "Daily Snowflake 1/1 LEFT Free",
            "button_text": "free",
        }
        records = build_account_activity_records([{
            "pid": "SNOWPLAYER0001",
            "display_name": "Snow Player",
            "status": "Promotional / Event Claims Made",
            "processing_mode": "promotional_only",
            "promotion_scan_completed": True,
            "promotions_observed": [promo],
            "reportable_promotions": [promo],
        }])
        categories = {row["label"]: row for row in summarize_account_activity(records)}

        self.assertIn("1 offer observation(s)", categories["Promotions"]["value"])
        self.assertIn("1 confirmed claim(s)", categories["Promotions"]["value"])
        self.assertEqual(records[0]["promotion_observation_count"], 1)
        self.assertEqual(records[0]["promotion_claim_count"], 1)

        # Older canonical activity rows may contain only the display string.
        legacy = summarize_account_activity([{
            "promotions": "Scanned · 1 reportable offer observation(s) · 1 confirmed claim(s)"
        }])
        legacy_promo = next(row for row in legacy if row["label"] == "Promotions")
        self.assertIn("1 offer observation(s)", legacy_promo["value"])
        self.assertIn("1 confirmed claim(s)", legacy_promo["value"])

    def test_temporary_rewards_are_grouped_by_event_and_reward_with_portal_period(self):
        common = {
            "temporary_reward_scan_completed": True,
            "temporary_rewards": [{
                "event_id": "new-year-2027",
                "event_name": "New Year 2027",
                "reward_id": "daily-snowflake",
                "reward_name": "Daily Snowflake",
                "event_period": "04-Dec-2026 to 05-Jan-2027",
                "reward_quantity": 3,
                "reward_unit": "Snowflakes",
                "source": "portal_dom",
                "observed_at": "2026-12-04T20:00:00+05:30",
            }],
        }
        players = [
            {
                **common,
                "pid": "TEMPPLAYER0001",
                "display_name": "Player One",
                "status": "Promotional / Event Claims Made",
                "processing_mode": "promotional_only",
                "temporary_rewards": [{
                    **common["temporary_rewards"][0],
                    "status": "claimed_this_run",
                }],
            },
            {
                **common,
                "pid": "TEMPPLAYER0002",
                "display_name": "Player Two",
                "status": "Promotional Check Complete",
                "processing_mode": "promotional_only",
                "temporary_rewards": [{
                    **common["temporary_rewards"][0],
                    "status": "portal_claimed",
                }],
            },
        ]
        records = build_account_activity_records(players)
        categories = {row["label"]: row for row in summarize_account_activity(records)}
        temporary = categories["Temporary Rewards"]

        self.assertIn("1 verified event(s)", temporary["value"])
        self.assertIn("1 temporary reward(s)", temporary["value"])
        self.assertIn("1 confirmed claim(s)", temporary["value"])
        self.assertIn("2 account(s) scanned", temporary["value"])
        self.assertIn("New Year 2027 — Daily Snowflake", temporary["detail"])
        self.assertIn("1 claimed this run", temporary["detail"])
        self.assertIn("1 already claimed", temporary["detail"])
        self.assertIn("04-Dec-2026 to 05-Jan-2027", temporary["detail"])
        self.assertIn("Award per claim: 3 Snowflakes", temporary["detail"])

        rendered = render_account_activity_section(records)
        self.assertIn("Temporary Rewards", rendered)
        self.assertIn("Daily Snowflake", rendered)

    def test_snowflake_balances_group_direct_portal_reads_and_separate_unreadable_values(self):
        players = [
            {
                "pid": "BALANCE0001", "display_name": "Player A",
                "status": "Success", "processing_mode": "full_claim",
                "snowflake_balance": {
                    "status": "observed", "value": 100,
                    "source": "portal_dom_header",
                    "observed_at": "2026-12-04T20:00:00+05:30",
                },
            },
            {
                "pid": "BALANCE0002", "display_name": "Player B",
                "status": "Success", "processing_mode": "full_claim",
                "snowflake_balance": {
                    "status": "observed", "value": "100",
                    "source": "portal_api_response",
                    "observed_at": "2026-12-04T20:01:00+05:30",
                },
            },
            {
                "pid": "BALANCE0003", "display_name": "Player C",
                "status": "Success", "processing_mode": "full_claim",
                "snowflake_balance": {
                    "status": "read", "value": 25,
                    "source": "portal_dom_header",
                    "observed_at": "2026-12-04T20:02:00+05:30",
                },
            },
            {
                "pid": "BALANCE0004", "display_name": "Derived Player",
                "status": "Success", "processing_mode": "full_claim",
                "snowflake_balance": {
                    "status": "observed", "value": 999,
                    "source": "derived_from_claim_count",
                    "observed_at": "2026-12-04T20:03:00+05:30",
                },
            },
            {
                "pid": "BALANCE0005", "display_name": "Unreadable Player",
                "status": "Success", "processing_mode": "full_claim",
                "snowflake_balance": {
                    "status": "unavailable",
                    "source": "portal_dom_header",
                    "observed_at": "2026-12-04T20:04:00+05:30",
                },
            },
            {
                "pid": "BALANCE0006", "display_name": "Not Checked Player",
                "status": "Success", "processing_mode": "full_claim",
            },
        ]
        records = build_account_activity_records(players)
        categories = {row["label"]: row for row in summarize_account_activity(records)}
        balance = categories["Snowflake Balance"]

        self.assertIn("3 account(s) read", balance["value"])
        self.assertIn("2 balance group(s)", balance["value"])
        self.assertIn("2 unavailable", balance["value"])
        self.assertIn("1 not checked", balance["value"])
        self.assertIn("100 Snowflakes — 2 account(s): Player A · …0001, Player B · …0002", balance["detail"])
        self.assertIn("25 Snowflakes — 1 account(s): Player C · …0003", balance["detail"])
        self.assertIn("Derived Player · …0004", balance["detail"])
        self.assertIn("not treated as zero", balance["detail"])
        self.assertIn("Latest portal observation:", balance["detail"])

        rendered = render_account_activity_section(records)
        self.assertIn("Snowflake Balance", rendered)
        self.assertIn("100 Snowflakes", rendered)
        self.assertIn("Player A", rendered)

    def test_snowflake_balance_without_portal_source_or_timestamp_is_not_counted_as_read(self):
        record = build_account_activity_records([{
            "pid": "UNVERIFIED0001",
            "display_name": "Unverified Player",
            "status": "Success",
            "processing_mode": "full_claim",
            "snowflake_balance": {
                "status": "observed",
                "value": 25,
                "source": "portal_dom_header",
            },
        }])[0]

        self.assertEqual(record["snowflake_balance"]["state"], "unavailable")
        categories = {row["label"]: row for row in summarize_account_activity([record])}
        self.assertIn("0 account(s) read", categories["Snowflake Balance"]["value"])
        self.assertIn("1 unavailable", categories["Snowflake Balance"]["value"])


    def test_promotion_summary_counts_free_offers_in_every_observed_state(self):
        player = {
            "pid": "PROMOCOUNT0001",
            "display_name": "Promo Count Player",
            "status": "Promotional / Event Claims Made",
            "processing_mode": "promotional_only",
            "promotion_scan_completed": True,
            "reportable_promotions": [{
                "title": "Daily Snowflake",
                "status": "claimed_this_run",
            }],
            "promotion_summary_observations": [
                {"title": "Daily Snowflake", "status": "claimed_this_run"},
                {"title": "Daily Snowflake", "status": "portal_claimed"},
                {"title": "First Purchaser Pack", "status": "unavailable"},
            ],
        }
        records = build_account_activity_records([player])
        categories = {row["label"]: row for row in summarize_account_activity(records)}
        promotion = categories["Promotions"]

        self.assertIn("2 offer observation(s)", promotion["value"])
        self.assertIn("1 confirmed claim(s)", promotion["value"])
        self.assertIn("1 already claimed", promotion["value"])
        self.assertNotIn("unavailable", promotion["value"])
        self.assertEqual(records[0]["promotion_observation_count"], 2)
        self.assertEqual(records[0]["promotion_claim_count"], 1)
        self.assertEqual(records[0]["promotion_already_claimed_count"], 1)
        self.assertEqual(records[0]["promotion_unavailable_count"], 0)
        self.assertNotIn("First Purchaser Pack", str(records[0]))


    def test_owner_confirmed_daily_snowflake_is_linked_to_new_year_event_once(self):
        observed_at = "2026-12-04T21:45:00+05:30"
        context = {
            "status": "observed",
            "event_name": "New Year 2027",
            "event_id": "new-year-2027",
            "event_path": "/new-year-2027",
            "time_remaining": "32d 5h",
            "source": "portal_dom_navigation",
            "observed_at": observed_at,
        }
        players = [
            {
                "pid": "TEMPPLAYER0001",
                "display_name": "Player One",
                "status": "Promotional / Event Claims Made",
                "processing_mode": "promotional_only",
                "promotion_scan_completed": True,
                "promotion_scan_completed_at_ist": observed_at,
                "temporary_event_context": context,
                "promotion_summary_observations": [{
                    "key": "daily-snowflake", "title": "Daily Snowflake",
                    "status": "claimed_this_run",
                }],
            },
            {
                "pid": "TEMPPLAYER0002",
                "display_name": "Player Two",
                "status": "Promotional Check Complete",
                "processing_mode": "promotional_only",
                "promotion_scan_completed": True,
                "promotion_scan_completed_at_ist": observed_at,
                "temporary_event_context": context,
                "promotion_summary_observations": [{
                    "key": "daily-snowflake", "title": "Daily Snowflake",
                    "status": "portal_claimed",
                }],
            },
        ]
        records = build_account_activity_records(players)
        categories = {row["label"]: row for row in summarize_account_activity(records)}
        temporary = categories["Temporary Rewards"]
        promotion = categories["Promotions"]

        self.assertIn("1 verified event(s)", temporary["value"])
        self.assertIn("1 temporary reward(s)", temporary["value"])
        self.assertIn("1 confirmed claim(s)", temporary["value"])
        self.assertIn("Campaign: New Year 2027", temporary["value"])
        self.assertIn("navigation timer: 32d 5h", temporary["detail"])
        self.assertIn("Approximate end (hour-level, countdown-derived): 2027-01-06T02:45+05:30", temporary["detail"])
        self.assertIn("owner-confirmed shared claim link", temporary["detail"])
        self.assertTrue(promotion["value"].startswith("2 account(s) scanned · 0 offer observation(s)"))
        self.assertTrue(all(len(row["temporary_rewards"]) == 1 for row in records))
        for row in records:
            reward = row["temporary_rewards"][0]
            self.assertEqual(reward["event_id"], "new-year-2027")
            self.assertEqual(reward["reward_id"], "daily-snowflake")
            self.assertEqual(reward["reward_quantity"], 1)
            self.assertEqual(reward["reward_unit"], "Snowflakes")
            self.assertEqual(reward["event_start_at"], "2026-12-04")
            self.assertEqual(reward["event_end_estimate_at"], "2027-01-06T02:45+05:30")
            self.assertEqual(reward["linkage_basis"], "owner_confirmed_shared_claim_state_on_store_and_event_page")
            self.assertNotIn("Daily Snowflake", row["promotions"])

        rendered = render_account_activity_section(records)
        self.assertIn("Temporary Rewards", rendered)
        self.assertIn("Daily Snowflake", rendered)
        self.assertNotIn("reward linkage not established", temporary["detail"])


    def test_new_year_event_cycle_identity_is_dynamic_not_fixed_to_2027(self):
        record = build_account_activity_records([{
            "pid": "NEWYEAR2028PLAYER",
            "display_name": "Future Player",
            "status": "Promotional Check Complete",
            "processing_mode": "promotional_only",
            "promotion_scan_completed": True,
            "promotion_scan_completed_at_ist": "2027-12-05T09:00:00+05:30",
            "temporary_event_context": {
                "status": "observed",
                "event_name": "New Year 2028",
                "event_id": "new-year-2028",
                "event_path": "/new-year-2028",
                "time_remaining": "20d 4h",
                "source": "portal_dom_navigation",
                "observed_at": "2027-12-05T09:00:00+05:30",
            },
            "promotion_summary_observations": [{
                "key": "daily-snowflake",
                "title": "Daily Snowflake",
                "status": "portal_claimed",
            }],
        }])[0]

        self.assertEqual(record["temporary_rewards"], [])
        self.assertIn("Daily Snowflake", record["promotions"])
        temporary = next(
            row for row in summarize_account_activity([record])
            if row["label"] == "Temporary Rewards"
        )
        self.assertIn("Campaign: New Year 2028", temporary["value"])
        self.assertIn("reward linkage not established", temporary["detail"])


    def test_other_free_store_promotions_are_not_attached_to_new_year_by_page_context(self):
        record = build_account_activity_records([{
            "pid": "GENERICPROMO0001",
            "display_name": "Generic Player",
            "status": "Promotional Check Complete",
            "processing_mode": "promotional_only",
            "promotion_scan_completed": True,
            "promotion_scan_completed_at_ist": "2026-12-04T21:46:00+05:30",
            "temporary_event_context": {
                "status": "observed",
                "event_name": "New Year 2027",
                "event_id": "new-year-2027",
                "event_path": "/new-year-2027",
                "time_remaining": "32d 5h",
                "source": "portal_dom_navigation",
                "observed_at": "2026-12-04T21:46:00+05:30",
            },
            "promotion_summary_observations": [{
                "key": "free-bundle",
                "title": "Free Holiday Bundle",
                "status": "claimed_this_run",
            }],
        }])[0]

        self.assertEqual(record["temporary_rewards"], [])
        self.assertIn("Free Holiday Bundle", record["promotions"])
        temporary = next(
            row for row in summarize_account_activity([record])
            if row["label"] == "Temporary Rewards"
        )
        self.assertIn("reward linkage not established", temporary["detail"])


    def test_free_promotion_is_reported_without_inventing_an_event_name_when_context_is_ambiguous(self):
        record = build_account_activity_records([{
            "pid": "TEMPUNKNOWN0001",
            "display_name": "Player Unknown",
            "status": "Promotional Check Complete",
            "processing_mode": "promotional_only",
            "promotion_scan_completed": True,
            "promotion_scan_completed_at_ist": "2026-12-04T21:46:00+05:30",
            "temporary_event_context": {
                "status": "unavailable",
                "source": "portal_dom_navigation",
                "observed_at": "2026-12-04T21:46:00+05:30",
                "reason": "temporary_event_navigation_ambiguous",
            },
            "promotion_summary_observations": [{
                "key": "daily-snowflake",
                "title": "Daily Snowflake",
                "status": "claimed_this_run",
            }],
        }])[0]
        temporary = next(
            row for row in summarize_account_activity([record])
            if row["label"] == "Temporary Rewards"
        )
        promotions = next(
            row for row in summarize_account_activity([record])
            if row["label"] == "Promotions"
        )

        self.assertEqual(record["temporary_rewards"], [])
        self.assertEqual(temporary["value"], "Not checked")
        self.assertIn("Campaign context unavailable", temporary["detail"])
        self.assertIn("Daily Snowflake", record["promotions"])
        self.assertIn("1 confirmed claim(s)", promotions["value"])


    def test_resolved_recovery_is_informational_and_visible_in_reward_summary(self):
        records = build_account_activity_records([{
            "pid": "RECOVEREDPLAYER0001",
            "display_name": "Recovered Player",
            "status": "Success",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "daily": 1,
            "daily_portal_status": "claimed",
            "store": 3,
            "store_portal_status": ["claimed", "claimed", "claimed"],
            "immediate_recovery": {
                "attempted": True,
                "status": "resolved",
                "categories": ["Daily Reward"],
                "resolved_categories": ["Daily Reward"],
                "unresolved_categories": [],
                "recovered_claims": 1,
            },
        }])

        self.assertFalse(records[0]["attention_required"])
        self.assertEqual(records[0]["attention_classification"], "Informational")
        self.assertEqual(records[0]["recovery_status"], "resolved")

        recovery_card = next(
            item for item in summarize_account_activity(records)
            if item["label"] == "Recovery Results"
        )
        self.assertIn("1 completed", recovery_card["value"])
        self.assertIn("Post-run Recovery: Resolved", recovery_card["detail"])

        report = render_account_activity_section(records)
        self.assertIn("Recovery Results", report)
        self.assertIn("Post-run Recovery: Resolved", report)

    def test_manual_empty_scan_escalation_is_not_swallowed_by_pending_queue_note(self):
        records = build_account_activity_records([{
            "pid": "MANUALESCALATION0001",
            "display_name": "Needs Review",
            "status": "Partial",
            "processing_mode": "progression_queue_only",
            "standard_rewards_checked": False,
            "daily_portal_status": "not_checked",
            "store_portal_status": ["not_checked", "not_checked", "not_checked"],
            "progression_deferred": True,
            "progression_checked": False,
            "progression_reinspection_attempted": True,
            "progression_last_outcome_category": "empty_scan",
            "progression_deferred_reason": (
                "Queued Progression inspection found no currently visible claimable reward."
            ),
            "progression_inspection_slots_used": 2,
            "progression_same_outcome_count": 5,
            "progression_manual_attention_required": True,
        }])

        self.assertTrue(records[0]["attention_required"])
        self.assertEqual(records[0]["attention_classification"], "Action Required")
        report = render_account_activity_section(records)
        self.assertIn("Needs Review · …0001", report)
        self.assertIn("Manual attention required", report)
        self.assertNotIn(
            "Progression reinspection queue: 1 account(s) pending after a valid empty scan",
            report,
        )


    def test_sanitized_overlay_reason_remains_actionable_and_safe(self):
        records = build_account_activity_records([{
            "pid": "OVERLAYPLAYER0001",
            "display_name": "Overlay Player",
            "status": "Partial",
            "processing_mode": "progression_queue_only",
            "standard_rewards_checked": False,
            "daily_portal_status": "not_checked",
            "store_portal_status": ["not_checked", "not_checked", "not_checked"],
            "progression_deferred": True,
            "progression_checked": False,
            "progression_reinspection_attempted": True,
            "progression_last_outcome_category": "",
            "progression_deferred_reason": (
                "popup/overlay safety guard blocked inspection "
                "(unknown_fullscreen_overlay_blocks_page; dialogs=0; overlays=1; "
                "popup_context={\"url\":\"https://internal.invalid\"})"
            ),
            "progression_inspection_slots_used": 1,
        }])

        progression = records[0]["progression"]
        self.assertEqual(progression["state"], "blocked")
        self.assertFalse(progression["attention_required"])
        self.assertIn("Blocked by an on-screen popup or overlay", progression["detail"])
        self.assertIn("Do not click through", progression["next_action"])
        self.assertFalse(records[0]["attention_required"])
        self.assertEqual(records[0]["attention_classification"], "Pending Reinspection")
        self.assertTrue(records[0]["pending_reinspection"])

        report = render_account_activity_section(records)
        self.assertIn("Blocked by an on-screen popup or overlay", report)
        self.assertNotIn("popup_context", report)
        self.assertNotIn("internal.invalid", report)


    def test_fresh_milestone_wait_is_not_promoted_by_generic_retry_flags_without_manual_hold(self):
        record = build_account_activity_records([{
            "pid": "MILESTONERETRY0001",
            "display_name": "Milestone Wait",
            "status": "Partial",
            "processing_mode": "progression_queue_only",
            "standard_rewards_checked": False,
            "retry_required": True,
            "fail_reason": "Progression inspection remains queued after an empty scan.",
            "progression_deferred": True,
            "progression_checked": False,
            "progression_reinspection_attempted": True,
            "progression_last_outcome_category": "empty_scan",
            "progression_deferred_reason": "No currently visible claimable reward.",
            "progression_manual_attention_required": False,
            "grenade_balance": {
                "status": "pass",
                "current_count": 137,
                "expected_minimum": 100,
                "next_milestone": 141,
                "remaining_to_next_milestone": 4,
            },
        }])[0]

        self.assertTrue(record["milestone_wait"])
        self.assertFalse(record["attention_required"])
        self.assertEqual(record["attention_classification"], "Informational")
        self.assertTrue(record["informational"])

    def test_genuine_login_failure_overrides_an_otherwise_valid_milestone_wait(self):
        record = build_account_activity_records([{
            "pid": "LOGINMILESTONE0001",
            "display_name": "Login Failure",
            "status": "Login Failed",
            "processing_mode": "progression_queue_only",
            "standard_rewards_checked": False,
            "progression_deferred": True,
            "progression_checked": False,
            "progression_last_outcome_category": "empty_scan",
            "progression_deferred_reason": "No currently visible claimable reward.",
            "grenade_balance": {
                "status": "pass",
                "current_count": 137,
                "expected_minimum": 100,
                "next_milestone": 141,
                "remaining_to_next_milestone": 4,
            },
        }])[0]

        self.assertTrue(record["milestone_wait"])
        self.assertTrue(record["attention_required"])
        self.assertEqual(record["attention_classification"], "Action Required")

    def test_attention_classifications_are_mutually_exclusive(self):
        rows = [
            {"attention_classification": "Action Required", "attention_required": True,
             "pending_inspection": True},
            {"attention_classification": "Verification Incomplete", "attention_required": False},
            {"attention_classification": "Pending Reinspection", "attention_required": False,
             "pending_inspection": True},
            {"attention_classification": "Informational", "attention_required": False},
            {"attention_classification": "No Action", "attention_required": False},
        ]
        self.assertEqual(
            summarize_attention_classifications(rows),
            {
                "action_required": 1,
                "verification_incomplete": 1,
                "pending_reinspection": 1,
                "informational": 1,
                "no_action": 1,
                "total": 5,
            },
        )


    def test_report_attention_count_includes_open_followups_and_cycle_pending_without_double_counting(self):
        players = [
            {"pid": "ACTIONPLAYER0001", "display_name": "Action Player"},
            {"pid": "FOLLOWUPPLAYER0002", "display_name": "Follow-up Player"},
        ]
        records = [
            {"account": "Action Player · …0001", "attention_required": True},
            {"account": "Follow-up Player · …0002", "attention_required": False},
        ]
        count = summarize_report_attention_count(
            players,
            records,
            promotional_followup_items=[
                {"player_key": "FOLLOWUPPLAYER0002", "key": "offer-a"},
                {"player_key": "FOLLOWUPPLAYER0002", "key": "offer-b"},
            ],
            pending_player_last4=["0001", "0003"],
        )

        self.assertEqual(count, 3)

    def test_report_attention_count_handles_suffix_collisions_conservatively(self):
        players = [
            {"pid": "PLAYER_A_1234"},
            {"pid": "PLAYER_B_1234"},
        ]
        records = [
            {"account": "Player A · …1234", "attention_required": False},
            {"account": "Player B · …1234", "attention_required": False},
        ]
        count = summarize_report_attention_count(
            players,
            records,
            promotional_followup_items=[{"player_key": "FOLLOWUP_1234"}],
        )
        self.assertEqual(count, 1)


    def test_incomplete_and_other_pending_outcomes_wait_for_queue_escalation(self):
        base = {
            "status": "Partial",
            "processing_mode": "progression_queue_only",
            "standard_rewards_checked": False,
            "progression_deferred": True,
            "progression_checked": False,
            "progression_reinspection_attempted": True,
            "progression_manual_attention_required": False,
        }
        for outcome, reason in (
            ("incomplete_scan", "The Progression inspection was incomplete."),
            ("other_pending", "The Progression inspection remains pending."),
        ):
            with self.subTest(outcome=outcome):
                record = build_account_activity_records([{
                    **base,
                    "pid": f"PENDING{outcome.upper()}0001",
                    "progression_last_outcome_category": outcome,
                    "progression_deferred_reason": reason,
                }])[0]
                self.assertFalse(record["attention_required"])
                self.assertEqual(record["attention_classification"], "Pending Reinspection")
                self.assertTrue(record["pending_reinspection"])

    def test_safe_progression_pending_takes_precedence_over_informational_daily_provenance(self):
        record = build_account_activity_records([{
            "pid": "CROSSCATEGORY0001",
            "display_name": "Overlay and Daily Info",
            "status": "Success",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "daily": 0,
            "daily_portal_status": "portal_claimed",
            "daily_unconfirmed": False,
            "preexisting_portal_claims": [],
            "store": 0,
            "store_portal_status": ["claimed", "claimed", "claimed"],
            "progression_deferred": True,
            "progression_checked": False,
            "progression_reinspection_attempted": True,
            "progression_last_outcome_category": "overlay_blocked",
            "progression_deferred_reason": "popup/overlay safety guard blocked inspection",
            "progression_manual_attention_required": False,
            "event_rewards": [],
        }])[0]

        self.assertFalse(record["attention_required"])
        self.assertEqual(record["attention_classification"], "Pending Reinspection")
        self.assertTrue(record["pending_reinspection"])
        self.assertFalse(record["informational"])
        self.assertEqual(record["daily"]["state"], "portal_claimed")


    def test_snowflake_wallet_balance_section_groups_direct_reads_and_keeps_unavailable_distinct(self):
        records = build_account_activity_records([
            {
                "pid": "WALLETPLAYER0001", "display_name": "Wallet A",
                "processing_mode": "full_claim", "status": "Success",
                "standard_rewards_checked": True, "promotion_scan_completed": True,
                "snowflake_balance": {
                    "status": "observed", "value": 1250,
                    "source": "portal_dom_header",
                    "observed_at": "2026-12-06T07:00:00+05:30",
                },
            },
            {
                "pid": "WALLETPLAYER0002", "display_name": "Wallet B",
                "processing_mode": "full_claim", "status": "Success",
                "standard_rewards_checked": True, "promotion_scan_completed": True,
                "snowflake_balance": {
                    "status": "observed", "value": 0,
                    "source": "portal_dom_header",
                    "observed_at": "2026-12-06T07:01:00+05:30",
                },
            },
            {
                "pid": "WALLETPLAYER0003", "display_name": "Wallet C",
                "processing_mode": "full_claim", "status": "Success",
                "standard_rewards_checked": True, "promotion_scan_completed": True,
                "snowflake_balance": {
                    "status": "unavailable", "value": None,
                    "source": "portal_dom_header", "reason": "dom_read_failed",
                },
            },
            {
                "pid": "WALLETPLAYER0004", "display_name": "Wallet D",
                "processing_mode": "full_claim", "status": "Success",
                "standard_rewards_checked": True, "promotion_scan_completed": True,
            },
        ])
        section = render_snowflake_balance_section(records)
        self.assertIn("Snowflake Wallet Balance", section)
        self.assertIn("2 account(s) read · 2 wallet balance group(s) · 1 unavailable · 1 not checked", section)
        self.assertIn("1,250 Snowflakes", section)
        self.assertIn("0 Snowflakes", section)
        self.assertIn("Wallet A · …0001", section)
        self.assertIn("Wallet B · …0002", section)
        self.assertIn("Wallet C · …0003", section)
        self.assertIn("Wallet D · …0004", section)
        self.assertIn("not treated as zero", section)
        self.assertIn("2026-12-06T07:01:00+05:30", section)

    def test_progression_only_activity_hides_unrelated_not_checked_categories(self):
        players = [{
            "pid": "PPONLYPLAYER0001",
            "display_name": "PP Only",
            "status": "Partial",
            "processing_mode": "progression_queue_only",
            "standard_rewards_checked": False,
            "progression_deferred": True,
            "progression_checked": False,
            "progression_reinspection_attempted": True,
            "progression_last_outcome_category": "overlay_blocked",
            "progression_last_reason": "popup/overlay safety guard blocked inspection",
            "progression_manual_attention_required": True,
            "event_rewards": [],
        }]
        records = build_account_activity_records(players)
        rendered = render_account_activity_section(
            records,
            include_progression_balance_summary=False,
            progression_only_scope=True,
        )
        self.assertIn("Progression-only inspection", rendered)
        self.assertIn("Progression Program", rendered)
        for label in ("Daily</strong>", "Store</strong>", "Loyalty</strong>",
                      "Promotions</strong>", "Event rewards</strong>",
                      "Temporary Rewards</strong>", "Snowflake Balance</strong>"):
            self.assertNotIn(label, rendered)
        self.assertNotIn("progression-balance-summary", rendered)

    def test_progression_milestone_dashboard_groups_matching_grenade_balances(self):
        players = [
            {
                "pid": "GROUPPLAYER0001", "display_name": "Player One",
                "status": "Success", "processing_mode": "full_claim",
                "progression": 1, "progression_checked": True,
                "grenade_balance": {
                    "status": "pass", "current_count": 18, "expected_minimum": 18,
                    "next_milestone": 56, "remaining_to_next_milestone": 38,
                },
            },
            {
                "pid": "GROUPPLAYER0002", "display_name": "Player Two",
                "status": "Success", "processing_mode": "full_claim",
                "progression": 1, "progression_checked": True,
                "grenade_balance": {
                    "status": "pass", "current_count": 18, "expected_minimum": 18,
                    "next_milestone": 56, "remaining_to_next_milestone": 38,
                },
            },
        ]
        rendered = render_account_activity_section(build_account_activity_records(players))
        self.assertIn("Progression Program — Grenade progress", rendered)
        self.assertIn("38 more", rendered)
        self.assertIn("1 confirmed · 2 account(s)", rendered)
        self.assertIn("Player One", rendered)
        self.assertIn("Player Two", rendered)
        self.assertIn("not proof that a claimable card is currently visible", rendered)

    def test_daily_snowflake_title_does_not_establish_non_new_year_event_linkage(self):
        player = {
            "pid": "EVENTLINKPLAYER0001",
            "display_name": "Event Link",
            "processing_mode": "full_claim",
            "status": "Success",
            "standard_rewards_checked": True,
            "promotion_scan_completed": True,
            "promotion_scan_completed_at_ist": "2026-12-06T07:00:00+05:30",
            "promotion_summary_observations": [{
                "key": "daily-snowflake",
                "title": "Daily Snowflake",
                "status": "claimed_this_run",
                "card_text": "Daily Snowflake 1/1 LEFT Free",
                "button_text": "Claim",
            }],
            "temporary_event_context": {
                "status": "observed",
                "source": "portal_dom_navigation",
                "observed_at": "2026-12-06T07:00:00+05:30",
                "event_name": "Halloween 2026",
                "event_id": "halloween-2026",
                "time_remaining": "30d 5h",
            },
            "event_rewards": [],
        }
        record = build_account_activity_records([player])[0]
        self.assertEqual(record["temporary_rewards"], [])
        self.assertEqual(record["temporary_reward_scan_completed"], False)
        categories = {
            item["label"]: item for item in summarize_account_activity([record])
        }
        self.assertIn("Promotions", categories)
        self.assertNotIn("Active Temporary Event", categories)
        self.assertIn("reward linkage not established", categories["Temporary Rewards"]["detail"])
        self.assertIn("Campaign: Halloween 2026", categories["Temporary Rewards"]["value"])
        self.assertIn("reward inventory not checked", categories["Temporary Rewards"]["value"])
        self.assertIn("Daily Snowflake", record["promotions"])

    def test_explicit_temporary_event_reward_identity_is_still_reported(self):
        player = {
            "pid": "VERIFIEDEVENT0001",
            "display_name": "Verified Event",
            "processing_mode": "full_claim",
            "status": "Success",
            "standard_rewards_checked": True,
            "promotion_scan_completed": True,
            "promotion_scan_completed_at_ist": "2026-12-06T07:00:00+05:30",
            "promotion_summary_observations": [{
                "key": "daily-snowflake",
                "title": "Daily Snowflake",
                "status": "claimed_this_run",
                "card_text": "Daily Snowflake 1/1 LEFT Free",
                "button_text": "Claim",
                "event_id": "new-year-2027",
                "event_name": "New Year 2027",
                "event_period": "04-Dec-2026 to 05-Jan-2027",
                "is_event_reward": True,
            }],
            "temporary_event_context": {
                "status": "observed",
                "source": "portal_dom_navigation",
                "observed_at": "2026-12-06T07:00:00+05:30",
                "event_name": "New Year 2027",
                "event_id": "new-year-2027",
                "event_path": "/new-year-2027",
                "time_remaining": "30d 5h",
            },
            "event_rewards": [],
        }
        record = build_account_activity_records([player])[0]
        self.assertEqual(len(record["temporary_rewards"]), 1)
        self.assertEqual(record["temporary_rewards"][0]["event_id"], "new-year-2027")
        self.assertEqual(record["temporary_rewards"][0]["reward_id"], "daily-snowflake")
        categories = {
            item["label"]: item for item in summarize_account_activity([record])
        }
        self.assertIn("Campaign: New Year 2027", categories["Temporary Rewards"]["value"])
        self.assertIn(
            "owner-confirmed shared claim link",
            categories["Temporary Rewards"]["detail"],
        )
        self.assertNotIn(
            "reward linkage not established",
            categories["Temporary Rewards"]["detail"],
        )

    def test_loyalty_inspection_incomplete_is_not_reported_as_a_claim_attempt(self):
        records = build_account_activity_records([{
            "pid": "LOYALTYREAD0001",
            "display_name": "Loyalty Read Gap",
            "status": "Partial",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "daily": 0,
            "daily_portal_status": "claimed",
            "store": 0,
            "store_portal_status": ["cooldown", "cooldown", "cooldown"],
            "progression_checked": True,
            "has_loyalty": True,
            "loyalty": 0,
            "loyalty_unconfirmed": False,
            "loyalty_inspection_incomplete": True,
            "loyalty_program": {
                "status": "inspection_incomplete",
                "claimed_count": 0,
                "unconfirmed_tiers": [],
            },
            "fail_reason": (
                "Loyalty Program inspection incomplete; "
                "unclassified tier cards were not clicked"
            ),
            "retry_required": False,
            "event_rewards": [],
        }])

        row = records[0]
        self.assertTrue(row["attention_required"])
        self.assertTrue(row["loyalty_attention"])
        self.assertEqual(row["attention_classification"], "Action Required")
        self.assertIn("unclassified tier cards were not clicked", row["loyalty"])
        self.assertNotIn("Claim attempted", row["loyalty"])
        self.assertIn("unclassified cards were left untouched", row["next_action"])
        self.assertNotIn("Run exception:", row["next_action"])

    def test_loyalty_no_visible_action_state_has_plain_language_label(self):
        records = build_account_activity_records([{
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
                ],
            }},
            "event_rewards": [],
        }])
        profile = {x["label"]: x for x in summarize_account_activity(records)}[
            "Loyalty Program — LP progress"
        ]
        self.assertIn("Grand Master (820 LP): No visible action", profile["detail"])
        self.assertTrue(records[0]["loyalty_attention"])
        self.assertTrue(records[0]["loyalty_verification_incomplete"])
        self.assertTrue(records[0]["verification_incomplete_only"])
        self.assertFalse(records[0]["attention_required"])
        self.assertEqual(records[0]["attention_classification"], "Verification Incomplete")
        self.assertIn("not evidence of Locked or Delivered", records[0]["next_action"])

        # Email rendering suppresses these known verification-only warnings.
        email_html = render_account_activity_section(
            records, exclude_categories={"Loyalty Program — LP progress"}
        )
        self.assertNotIn("Verification Incomplete", email_html)
        self.assertNotIn("no visible action", email_html.casefold())

        # On-demand Copy Report retains a separate, neutral coverage section.
        copy_report_html = render_account_activity_section(
            records, include_verification_incomplete=True
        )
        self.assertIn("Verification Incomplete · 1 account(s)", copy_report_html)
        self.assertIn("not proof of Claimed or Locked", copy_report_html)



    def test_verification_gap_does_not_hide_an_independent_partial_run_failure(self):
        row = build_account_activity_records([{
            "pid": "LOYALTYANDERROR0001",
            "display_name": "Loyalty and Run Error",
            "status": "Partial",
            "processing_mode": "full_claim",
            "standard_rewards_checked": False,
            "retry_required": True,
            "fail_reason": "An unrelated run-level failure",
            "has_loyalty": True,
            "loyalty_program": {"snapshot": {
                "status": "observed",
                "program_title": "Loyalty Program",
                "ends_in_text": "Ends in 20d 4h",
                "observed_at": "2026-12-06T18:15:00+05:30",
                "cycle_key": "loyalty-program:2026-12-26",
                "lp_balance": {"status": "unavailable", "value": None},
                "tiers": [
                    {"tier_name": "Grand Master", "threshold": 820, "status": "no_visible_action"},
                ],
            }},
            "event_rewards": [],
        }])[0]

        self.assertTrue(row["loyalty_verification_incomplete"])
        self.assertFalse(row["verification_incomplete_only"])
        self.assertTrue(row["attention_required"])
        self.assertEqual(row["attention_classification"], "Action Required")
        rendered = render_account_activity_section(
            [row], include_verification_incomplete=True
        )
        self.assertIn("Run / recovery", rendered)
        self.assertIn("Run outcome needs review", rendered)
        self.assertIn("Verification Incomplete · 1 account(s)", rendered)

    def test_run_level_promotion_observation_gap_requires_attention_without_claim_inference(self):
        records = build_account_activity_records([{
            "pid": "FREAK2511PLAYER7B36",
            "display_name": "FREAK2511",
            "status": "Success",
            "processing_mode": "full_claim",
            "promotion_scan_completed": True,
            "promotions_observed": [],
            "report_observation_gaps": [{
                "category": "temporary_reward_observation",
                "title": "Daily Snowflake",
                "status": "not_observed",
                "reason": "Reward was not observed; claim state and eligibility are unknown.",
                "report_only": True,
            }],
            "event_rewards": [],
        }])
        row = records[0]
        self.assertTrue(row["promotion_observation_gap"])
        self.assertTrue(row["attention_required"])
        self.assertEqual(row["promotion_observation_count"], 0)
        self.assertEqual(row["promotion_claim_count"], 0)
        self.assertEqual(row["promotion_already_claimed_count"], 0)
        self.assertIn("Review promotional scan evidence", row["next_action"])
        self.assertNotIn("manual", row["next_action"].casefold())
        self.assertNotIn("missed", row["next_action"].casefold())


    def test_same_cycle_bot_claims_are_carried_forward_into_backup_reporting(self):
        players = [{
            "pid": "PLAYER0001",
            "display_name": "Cycle Player",
            "status": "Success",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "daily_claimed_this_run": 0,
            "daily_portal_status": "claimed",
            "daily_unconfirmed": False,
            "standard_store_claimed_this_run": 0,
            "standard_store_claimed_indices": [],
            "standard_store_unconfirmed_indices": [],
            "standard_store_portal_status": ["claimed", "claimed", "claimed"],
        }]
        claim_history = {
            "PLAYER0001": {
                "daily": {"last_claim": "2026-12-07T05:40:00", "status": "portal_claimed"},
                "store": {
                    "reward_1": {"last_claim": "2026-12-07T05:41:00", "status": "portal_claimed"},
                    "reward_2": {"last_claim": "2026-12-07T05:42:00", "status": "portal_claimed"},
                    "reward_3": {"last_claim": "2026-12-07T05:43:00", "status": "portal_claimed"},
                },
            }
        }
        records = build_account_activity_records(
            players,
            claim_history=claim_history,
            reset_at="2026-12-07T05:30:00",
        )

        self.assertEqual(records[0]["daily"]["state"], "claimed_by_bot_prior_cycle")
        self.assertEqual(records[0]["daily"]["count"], 0)
        items = records[0]["store"]["item_states"]
        self.assertEqual([item["state"] for item in items], ["claimed_by_bot_prior_cycle"] * 3)
        self.assertEqual(records[0]["store"]["count"], 0)

        categories = {item["label"]: item["value"] for item in summarize_account_activity(records)}
        self.assertIn("bot-confirmed earlier this cycle", categories["Daily Reward"])
        self.assertIn("bot-confirmed earlier this cycle", categories["Gold Daily"])
        self.assertNotIn("actor unknown", " ".join(categories.values()).casefold())

    def test_prior_cycle_or_superseded_claim_history_does_not_get_bot_attribution(self):
        players = [{
            "pid": "PLAYER0002",
            "status": "Success",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "daily_portal_status": "claimed",
            "daily_unconfirmed": False,
            "standard_store_portal_status": ["claimed", "claimed", "claimed"],
            "standard_store_unconfirmed_indices": [],
        }]
        claim_history = {
            "PLAYER0002": {
                "daily": {"last_claim": "2026-12-07T05:29:59", "status": "portal_claimed"},
                "store": {
                    "reward_1": {"last_claim": None, "last_attempt_at": "2026-12-07T18:10:20", "status": "portal_claimed"},
                    "reward_2": {"last_claim": "2026-12-06T06:00:00", "status": "portal_claimed"},
                    "reward_3": {"last_claim": "2026-12-07T05:43:00", "status": "portal_claimed"},
                },
            }
        }
        records = build_account_activity_records(
            players,
            claim_history=claim_history,
            reset_at="2026-12-07T05:30:00",
        )

        self.assertEqual(records[0]["daily"]["state"], "portal_claimed")
        self.assertEqual(
            [item["state"] for item in records[0]["store"]["item_states"]],
            ["already_claimed", "already_claimed", "claimed_by_bot_prior_cycle"],
        )

    def test_current_run_unconfirmed_claim_overrides_prior_cycle_bot_evidence(self):
        players = [{
            "pid": "PLAYER0003",
            "status": "Partial",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "daily_portal_status": "claimed",
            "daily_unconfirmed": True,
            "standard_store_portal_status": ["claimed", "claimed", "claimed"],
            "standard_store_unconfirmed_indices": [2],
        }]
        claim_history = {
            "PLAYER0003": {
                "daily": {"last_claim": "2026-12-07T05:40:00", "status": "unconfirmed", "last_attempt_at": "2026-12-07T18:10:00"},
                "store": {
                    "reward_1": {"last_claim": "2026-12-07T05:41:00", "status": "portal_claimed"},
                    "reward_2": {"last_claim": None, "status": "unconfirmed", "last_attempt_at": "2026-12-07T18:10:00"},
                    "reward_3": {"last_claim": "2026-12-07T05:43:00", "status": "portal_claimed"},
                },
            }
        }
        records = build_account_activity_records(
            players,
            claim_history=claim_history,
            reset_at="2026-12-07T05:30:00",
        )

        self.assertEqual(records[0]["daily"]["state"], "retry_queued")
        self.assertEqual(
            [item["state"] for item in records[0]["store"]["item_states"]],
            ["claimed_by_bot_prior_cycle", "claim_unconfirmed", "claimed_by_bot_prior_cycle"],
        )


    def test_backup_compact_summary_uses_denominators_and_only_lists_nonzero_lp_and_balance_exceptions(self):
        records = [
            {"account": "Common Zero · …0001",
             "loyalty_profile": {"status": "observed", "lp_balance_status": "observed", "lp_balance": 0,
                                 "tiers": [{"status": "delivered"}, {"status": "locked"}]},
             "progression": {"state": "checked_no_reward", "count": 0, "outcome": "",
                             "grenades": {"available": True, "count": 78, "status": "pass", "freshness": "Fresh"}},
             "snowflake_balance": {"state": "observed", "count": 5}},
            {"account": "Nonzero LP · …0002",
             "loyalty_profile": {"status": "observed", "lp_balance_status": "observed", "lp_balance": 24,
                                 "tiers": [{"status": "delivered"}, {"status": "no_visible_action"}]},
             "progression": {"state": "checked_no_reward", "count": 0, "outcome": "",
                             "grenades": {"available": True, "count": 78, "status": "pass", "freshness": "Fresh"}},
             "snowflake_balance": {"state": "observed", "count": 5}},
            {"account": "Balance Exception · …0003",
             "loyalty_profile": {"status": "not_checked"},
             "progression": {"state": "blocked", "count": 0, "outcome": "overlay_blocked", "blocked_outcome": True,
                             "grenades": {"available": True, "count": 9, "status": "below_minimum", "freshness": "Fresh"}},
             "snowflake_balance": {"state": "observed", "count": 9}},
        ]
        summary = build_backup_compact_summary(records)
        self.assertEqual(summary["account_count"], 3)
        self.assertEqual(summary["loyalty"]["profile_statuses"]["observed"], 2)
        self.assertEqual(summary["loyalty"]["lp_distribution"], [{"balance": 0, "count": 1}, {"balance": 24, "count": 1}])
        self.assertEqual(summary["loyalty"]["nonzero_lp_accounts"], [{"account": "Nonzero LP · …0002", "balance": 24}])
        self.assertEqual(summary["progression"]["blocker_accounts"], 1)
        self.assertEqual(summary["progression"]["grenade_observed_accounts"], 3)
        self.assertEqual(summary["wallet"]["observed_accounts"], 3)
        self.assertEqual(summary["wallet"]["dominant"], {"balance": 5, "count": 2})
        rendered = render_backup_compact_summary(summary)
        self.assertIn("Profile coverage: 2/3 observed", rendered)
        self.assertIn("Nonzero LP · …0002 — 24 LP", rendered)
        self.assertIn("5 Snowflakes — 2/3 observed account(s)", rendered)
        self.assertIn("Balance Exception · …0003", rendered)
        self.assertNotIn("Common Zero · …0001", rendered)
        self.assertIn("all other 1 observed account(s) are listed individually below", rendered)

    def test_outstanding_bot_followup_renderer_masks_ids_and_disclaims_live_availability(self):
        rendered = render_outstanding_bot_followups([{
            "display_name": "<Player One>", "player_id_last4": "ABCD",
            "targets": ["Daily Reward", "Cash (Daily)"], "source_run_label": "Primary Run",
            "status": "Saved target · portal availability not revalidated",
        }])
        self.assertIn("&lt;Player One&gt; · …ABCD", rendered)
        self.assertIn("Daily Reward · Cash (Daily)", rendered)
        self.assertIn("availability has not been revalidated", rendered)
        self.assertNotIn("FULLPLAYERIDENTIFIER", rendered)
        self.assertIn("Player-claimed historical observations are excluded", rendered)

    def test_outstanding_bot_followup_renderer_can_show_empty_state(self):
        rendered = render_outstanding_bot_followups([], show_empty=True)
        self.assertIn("No current-reset bot retry targets remain outstanding", rendered)



if __name__ == "__main__":
    unittest.main()
