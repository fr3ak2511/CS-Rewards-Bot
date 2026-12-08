import unittest
from copy import deepcopy

from run_change_report import (
    build_reward_change_report,
    build_reward_state_snapshot,
    decode_reward_state_snapshot,
    encode_reward_state_snapshot,
    render_reward_change_report,
    roster_fingerprint,
)


def full_run(timestamp="2026-12-08T18:21:21.405352", label="Evening Full Run #2"):
    return {
        "timestamp": timestamp,
        "run_label": label,
        "daily_only_recovery": False,
        "progression_queue_only": False,
        "configured_player_count": 1,
        "accounts_processed": 1,
        "full_claim_accounts": 1,
        "promotional_only_accounts": 0,
        "backup_reconciliation_accounts": 0,
    }


def sample_rows(*, daily="claimed_by_bot_prior_cycle", store="claimed_by_bot_prior_cycle",
                loyalty="locked", progression="Unknown", grenade=24, lp=0, snowflakes=5,
                attention=False, manual=False, next_action="No follow-up", promotion=None):
    player = {
        "pid": "AABBCCDDEEFF0011",
        "display_name": "Test Player",
        "player_id_last4": "0011",
        "daily_claimed_this_run": 0,
        "daily": 0,
        "store_claimed_indices": [],
        "standard_store_claimed_indices": [],
        "promotions_observed": [],
        "loyalty_program": {"snapshot": {"cycle_key": "loyalty-program:2026-12-26"}},
        "grenade_balance": {"cycle_id": "2026-12", "current_count": grenade, "status": "pass"},
        "progression_claimed_this_run": 0,
        "event_rewards": [],
        "processing_mode": "full_claim",
    }
    if promotion:
        player["promotions_observed"] = [promotion]
    activity = {
        "display_name": "Test Player",
        "player_id_last4": "0011",
        "daily": {"state": daily, "label": daily.replace("_", " ")},
        "store": {"item_states": [{"index": 1, "name": "Gold Daily", "state": store, "portal_state": store}]},
        "loyalty_profile": {
            "status": "observed", "lp_balance_status": "observed", "lp_balance": lp,
            "tiers": [{"tier_name": "Iron", "threshold": 10, "status": loyalty}],
        },
        "progression": {"manual_attention_required": manual},
        "temporary_rewards": [],
        "snowflake_balance": {"state": "observed", "count": snowflakes},
        "attention_required": attention,
        "pending_reinspection": False,
        "attention_classification": "Action Required" if attention else "No Action",
        "next_action": next_action,
    }
    diagnostics = {
        "accounts": [{
            "player_id_last4": "0011",
            "normalized_progression_rail": {
                "captured_rail_scan_completed": False,
                "inventory_completeness_established": False,
                "milestone_cards": [{
                    "threshold": 400,
                    "classification": progression,
                    "card_signature": "400|reward-card-signature",
                    "reason": "insufficient explicit card evidence",
                }],
            },
        }],
        "accounts_with_completed_rail_scan": 0,
        "completeness_established": False,
    }
    return [player], [activity], diagnostics


def snapshot(**kwargs):
    players, activities, diagnostics = sample_rows(**kwargs)
    return build_reward_state_snapshot(
        players, activities, diagnostics,
        reset_date="2026-12-08", run_label="Evening Full Run #2",
        timestamp="2026-12-08T18:21:21.405352",
        preexisting_portal_claims=[],
    )


class RewardChangeReportTests(unittest.TestCase):
    def test_compressed_snapshot_round_trips_and_rejects_malformed_input(self):
        value = snapshot()
        encoded = encode_reward_state_snapshot(value)
        self.assertLess(len(encoded), 5000)
        self.assertEqual(decode_reward_state_snapshot(encoded), value)
        self.assertIsNone(decode_reward_state_snapshot("not-base64"))

    def test_roster_fingerprint_is_order_independent_and_uses_full_ids(self):
        self.assertEqual(roster_fingerprint(["A", "B"]), roster_fingerprint(["b", "a"]))
        self.assertNotEqual(roster_fingerprint(["A", "B"]), roster_fingerprint(["A", "C"]))
        self.assertNotEqual(roster_fingerprint(["AABBCCDDEEFF0011"]), roster_fingerprint(["ZZZZCCDDEEFF0011"]))

    def test_identical_snapshot_does_not_repeat_unchanged_reward_rows(self):
        prior = snapshot()
        current = snapshot()
        report = build_reward_change_report(full_run("2026-12-08T20:00:00"), current,
                                            {**full_run(), "reward_state_snapshot": prior})
        self.assertEqual(report["status"], "available")
        self.assertEqual(report["changes"], [])
        self.assertEqual(report["balance_changes"], [])
        self.assertEqual(report["new_attention"], [])
        self.assertEqual(report["resolved_attention"], [])

    def test_current_run_bot_confirmation_is_explicit(self):
        prior = snapshot(daily="available_not_claimed")
        players, activities, diagnostics = sample_rows(daily="claimed_by_bot", store="claimed_by_bot_prior_cycle")
        players[0]["daily"] = 1
        players[0]["daily_claimed_this_run"] = 1
        current = build_reward_state_snapshot(players, activities, diagnostics,
            reset_date="2026-12-08", run_label="Evening Full Run #2",
            timestamp="2026-12-08T20:00:00", preexisting_portal_claims=[])
        report = build_reward_change_report(full_run("2026-12-08T20:00:00"), current,
                                            {**full_run(), "reward_state_snapshot": prior})
        matched = [x for x in report["changes"] if x["category"] == "Daily"]
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0]["kind"], "confirmed_this_run")

    def test_portal_delivered_does_not_get_false_bot_attribution(self):
        prior = snapshot(loyalty="claimable", progression="Claimable")
        current = snapshot(loyalty="delivered", progression="Delivered")
        report = build_reward_change_report(full_run("2026-12-08T20:00:00"), current,
                                            {**full_run(), "reward_state_snapshot": prior})
        loyalty = [x for x in report["changes"] if x["category"] == "Loyalty"]
        progression = [x for x in report["changes"] if x["category"] == "Progression"]
        self.assertEqual(loyalty[0]["kind"], "portal_claimed_actor_unverified")
        self.assertEqual(progression[0]["kind"], "portal_claimed_actor_unverified")
        self.assertFalse(loyalty[0].get("confirmed_this_run", False))
        self.assertFalse(progression[0].get("confirmed_this_run", False))

    def test_unknown_or_incomplete_progression_never_resolves_claimable(self):
        prior = snapshot(progression="Claimable")
        current = snapshot(progression="Unknown")
        report = build_reward_change_report(full_run("2026-12-08T20:00:00"), current,
                                            {**full_run(), "reward_state_snapshot": prior})
        self.assertEqual(report["changes"], [])
        self.assertEqual(len(report["evidence_gaps"]), 1)
        rendered = render_reward_change_report(report)
        self.assertIn("not verified this run", rendered)
        self.assertIn("inventory/delivery completeness is not established", rendered)

    def test_raw_run_claim_fields_mark_daily_and_store_as_current_run_confirmed(self):
        players, activities, diagnostics = sample_rows(daily="claimed_by_bot", store="new_claim_confirmed")
        players[0]["daily"] = 1
        players[0]["store_claimed_indices"] = [1]
        current = build_reward_state_snapshot(players, activities, diagnostics,
            reset_date="2026-12-08", run_label="Evening Full Run #2",
            timestamp="2026-12-08T20:00:00", preexisting_portal_claims=[])
        rewards = current["accounts"][next(iter(current["accounts"]))]["rewards"]
        self.assertTrue(rewards["daily:2026-12-08"]["confirmed_this_run"])
        self.assertTrue(rewards["store:2026-12-08:1"]["confirmed_this_run"])

    def test_prior_reward_missing_from_snapshot_is_evidence_gap_not_resolution(self):
        prior = snapshot(daily="available_not_claimed")
        current = snapshot()
        account = next(iter(current["accounts"].values()))
        account["rewards"].pop("daily:2026-12-08")
        report = build_reward_change_report(full_run("2026-12-08T20:00:00"), current,
                                            {**full_run(), "reward_state_snapshot": prior})
        self.assertFalse(any(item.get("kind") == "resolved" for item in report["changes"]))
        self.assertTrue(any(item.get("category") == "Daily" for item in report["evidence_gaps"]))

    def test_daily_rollover_does_not_compare_daily_store_across_reset(self):
        prior = snapshot(daily="available_not_claimed", store="available")
        players, activities, diagnostics = sample_rows(daily="claimed_by_bot", store="new_claim_confirmed")
        players[0]["daily"] = 1
        players[0]["daily_claimed_this_run"] = 1
        players[0]["store_claimed_indices"] = [1]
        players[0]["standard_store_claimed_indices"] = [1]
        current = build_reward_state_snapshot(players, activities, diagnostics,
            reset_date="2026-12-09", run_label="Primary Run",
            timestamp="2026-12-09T05:50:00", preexisting_portal_claims=[])
        report = build_reward_change_report(full_run("2026-12-09T05:50:00", "Primary Run"), current,
                                            {**full_run(), "reward_state_snapshot": prior})
        self.assertTrue(report["daily_cycle_rolled"])
        self.assertIn("reset rolled", report["cycle_rollover_note"])
        self.assertFalse(any(x["category"] in {"Daily", "Store"} for x in report["changes"]))

    def test_balance_and_attention_changes_are_reported(self):
        prior = snapshot(grenade=24, lp=0, snowflakes=5, attention=False)
        current = snapshot(grenade=27, lp=10, snowflakes=9, attention=True,
                           manual=True, next_action="Review manual hold")
        report = build_reward_change_report(full_run("2026-12-08T20:00:00"), current,
                                            {**full_run(), "reward_state_snapshot": prior})
        self.assertEqual(len(report["balance_changes"]), 3)
        self.assertEqual(len(report["new_attention"]), 1)
        self.assertEqual(len(report["active_issues"]), 1)
        rendered = render_reward_change_report(report)
        self.assertIn("Test Player · …0011", rendered)
        self.assertIn("MANUAL HOLD", rendered)

    def test_new_unattributed_portal_claim_is_labeled_unverified(self):
        prior = snapshot()
        players, activities, diagnostics = sample_rows()
        portal = [{"player_id_last4": "0011", "display_name": "Test Player",
                   "reward_category": "Daily", "reward_name": "Daily Reward",
                   "cycle_key": "2026-12-08", "actor": "player"}]
        current = build_reward_state_snapshot(players, activities, diagnostics,
            reset_date="2026-12-08", run_label="Evening Full Run #2",
            timestamp="2026-12-08T20:00:00", preexisting_portal_claims=portal)
        report = build_reward_change_report(full_run("2026-12-08T20:00:00"), current,
                                            {**full_run(), "reward_state_snapshot": prior})
        rendered = render_reward_change_report(report)
        self.assertIn("actor unverified", rendered)

    def test_roster_mismatch_fails_closed_to_new_baseline(self):
        prior = snapshot()
        current = deepcopy(prior)
        current["roster_fingerprint"] = "different"
        report = build_reward_change_report(full_run("2026-12-08T20:00:00"), current,
                                            {**full_run(), "reward_state_snapshot": prior})
        self.assertEqual(report["status"], "baseline_pending")
        self.assertIn("identities changed", report["note"])

    def test_ambiguous_suffix_or_missing_player_id_rejects_snapshot(self):
        players, activities, diagnostics = sample_rows()
        with self.assertRaisesRegex(ValueError, "account activity"):
            build_reward_state_snapshot(players, [], diagnostics,
                reset_date="2026-12-08", run_label="Evening Full Run #2",
                timestamp="2026-12-08T18:21:21")
        players[0]["player_id_last4"] = "0022"
        with self.assertRaisesRegex(ValueError, "suffix does not match"):
            build_reward_state_snapshot(players, activities, diagnostics,
                reset_date="2026-12-08", run_label="Evening Full Run #2",
                timestamp="2026-12-08T18:21:21")
        players[0]["player_id_last4"] = "0011"
        players[0]["pid"] = ""
        with self.assertRaisesRegex(ValueError, "missing or duplicate"):
            build_reward_state_snapshot(players, activities, diagnostics,
                reset_date="2026-12-08", run_label="Evening Full Run #2",
                timestamp="2026-12-08T18:21:21")

    def test_renderer_escapes_untrusted_display_values(self):
        prior = snapshot()
        players, activities, diagnostics = sample_rows(daily="available_not_claimed")
        players[0]["display_name"] = "<script>alert(1)</script>"
        activities[0]["display_name"] = "<script>alert(1)</script>"
        current = build_reward_state_snapshot(players, activities, diagnostics,
            reset_date="2026-12-08", run_label="Evening Full Run #2",
            timestamp="2026-12-08T20:00:00", preexisting_portal_claims=[])
        report = build_reward_change_report(full_run("2026-12-08T20:00:00"), current,
                                            {**full_run(), "reward_state_snapshot": prior})
        rendered = render_reward_change_report(report)
        self.assertNotIn("<script>", rendered)


if __name__ == "__main__":
    unittest.main()
