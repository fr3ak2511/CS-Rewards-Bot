import copy
import unittest

from reporting_observation_audit import (
    build_reporting_observation_audit,
    sanitize_reporting_observation_audit,
)


def _player(number, *, promotion=False, promotion_campaign_id="daily-snowflake-campaign", unresolved_loyalty=False, scan_diag=None, complete_loyalty_scan=False, processing_mode="full_claim"):
    pid = f"{number:016X}"
    tiers = []
    tier_specs = (
        ("Iron", 10), ("Bronze", 40), ("Silver", 70), ("Gold", 110),
        ("Platinum", 180), ("Diamond", 340), ("Master", 540),
        ("Grand Master", 820), ("Challenger", 1220),
    )
    for index, (name, threshold) in enumerate(tier_specs):
        status = "no_visible_action" if unresolved_loyalty and index in (7, 8) else (
            "delivered" if index == 0 else "locked"
        )
        tiers.append({
            "tier_key": f"tier-{index}",
            "tier_name": name,
            "threshold": threshold,
            "status": status,
        })
    result = {
        "pid": pid,
        "display_name": f"Player{number}",
        "processing_mode": processing_mode,
        "has_loyalty": True,
        "promotion_scan_completed": True,
        "promotions_observed": [],
        "loyalty_program": {
            "status": "checked",
            "snapshot": {"status": "observed", "tiers": tiers},
        },
    }
    if promotion:
        result["promotions_observed"] = [{
            "key": "daily-snowflake",
            "title": "Daily Snowflake",
            "campaign_id": promotion_campaign_id,
            "status": "claimed_this_run",
            "claim_count": 1,
        }]
    if scan_diag is not None:
        result["promotion_scan_diagnostics"] = scan_diag
    if complete_loyalty_scan:
        result["loyalty_program"]["inventory_scan"] = {
            "status": "complete",
            "at_start_observed": True,
            "at_end_observed": True,
            "stable_across_passes": True,
            "traversal_steps": 8,
            "expected_tier_count": 9,
            "captured_tier_count": 9,
        }
    return result


class ReportingObservationAuditTests(unittest.TestCase):
    def test_missing_member_of_broad_promotion_cohort_is_not_observed_not_missed(self):
        rows = [
            _player(
                i,
                promotion=(i < 37),
                unresolved_loyalty=(i <= 35),
                scan_diag=(
                    {"visible_action_nodes": 42, "recognized_action_nodes": 0,
                     "daily_snowflake_title_leaves": 0}
                    if i == 37 else None
                ),
            )
            for i in range(1, 38)
        ]
        before = copy.deepcopy(rows)
        diagnostic = {
            "accounts_with_completed_rail_scan": 0,
            "completeness_established": False,
            "delivery_status_established": False,
        }
        cycle = {"progression": {"pending": 11, "blocked_by_overlay": 10}}
        audit = build_reporting_observation_audit(
            rows,
            configured_player_count=37,
            configured_player_ids=[f"{i:016X}" for i in range(1, 38)],
            progression_diagnostic_summary=diagnostic,
            cycle_health_overview=cycle,
        )
        self.assertEqual(rows, before)
        self.assertEqual(audit["status"], "ATTENTION_REQUIRED")
        self.assertEqual(len(audit["promotion_observation_gaps"]), 1)
        gap = audit["promotion_observation_gaps"][0]
        self.assertEqual(gap["player_id"], f"{37:016X}")
        self.assertEqual(gap["status"], "not_observed")
        self.assertTrue(gap["scanner_inconclusive"])
        self.assertIn("claim state and eligibility are unknown", gap["reason"])
        self.assertNotIn("missed", gap["reason"].casefold())
        self.assertEqual(gap["promotion_summary_observation"]["key"], "daily-snowflake")
        self.assertEqual(audit["loyalty"]["unresolved_tier_count"], 70)
        self.assertEqual(audit["loyalty"]["unresolved_account_count"], 35)
        self.assertEqual(audit["loyalty"]["profiles_without_complete_nine_tier_inventory"], 37)
        self.assertTrue(any(
            item["category"] == "loyalty_inventory_completeness"
            for item in audit["warnings"]
        ))
        self.assertEqual(audit["progression"]["completed_rail_scans"], 0)
        self.assertEqual(audit["progression"]["pending_reinspections"], 11)
        self.assertEqual(audit["claim_actions_dispatched_by_audit"], 0)
        self.assertFalse(audit["claim_history_modified_by_audit"])
        self.assertFalse(audit["recovery_policy_modified_by_audit"])

    def test_small_promotion_sample_does_not_define_a_roster_wide_expectation(self):
        rows = [_player(i, promotion=(i <= 8), complete_loyalty_scan=True) for i in range(1, 38)]
        audit = build_reporting_observation_audit(
            rows,
            configured_player_count=37,
            configured_player_ids=[f"{i:016X}" for i in range(1, 38)],
            progression_diagnostic_summary={
                "configured_accounts": 37,
                "accounts_with_diagnostics": 37,
                "inventory_consistency_across_accounts": True,
                "accounts_with_completed_rail_scan": 37,
                "completeness_established": True,
                "delivery_status_established": True,
            },
            cycle_health_overview={"progression": {"pending": 0}},
        )
        self.assertEqual(audit["promotion_observation_gaps"], [])
        self.assertEqual(audit["status"], "NO_REPORTING_GAPS")

    def test_partial_or_subset_run_does_not_infer_missing_promotions(self):
        rows = [_player(i, promotion=(i < 4)) for i in range(1, 5)]
        audit = build_reporting_observation_audit(
            rows,
            configured_player_count=37,
            configured_player_ids=[f"{i:016X}" for i in range(1, 38)],
            progression_diagnostic_summary={
                "accounts_with_completed_rail_scan": 4,
                "completeness_established": False,
                "delivery_status_established": False,
            },
            cycle_health_overview={"progression": {"pending": 11}},
        )
        self.assertFalse(audit["scope"]["full_roster_scope_established"])
        self.assertEqual(audit["status"], "NOT_FULL_ROSTER_SCOPE")
        self.assertEqual(audit["promotion_observation_gaps"], [])

    def test_promo_only_run_does_not_create_false_missing_loyalty_warning(self):
        rows = [_player(1, processing_mode="promotional_only")]
        audit = build_reporting_observation_audit(
            rows,
            configured_player_count=37,
            configured_player_ids=[f"{i:016X}" for i in range(1, 38)],
            progression_diagnostic_summary={},
            cycle_health_overview={},
        )
        self.assertEqual(audit["loyalty"]["profiles_expected"], 0)
        self.assertEqual(audit["loyalty"]["profiles_not_observed"], 0)
        self.assertFalse(any(
            item["category"].startswith("loyalty_")
            for item in audit["warnings"]
        ))

    def test_wrong_tier_to_threshold_mapping_does_not_prove_nine_tier_inventory(self):
        row = _player(1, complete_loyalty_scan=True)
        row["loyalty_program"]["snapshot"]["tiers"][0]["threshold"] = 40
        audit = build_reporting_observation_audit(
            [row],
            configured_player_count=1,
            configured_player_ids=[f"{i:016X}" for i in range(1, 2)],
            progression_diagnostic_summary={
                "configured_accounts": 1,
                "accounts_with_diagnostics": 1,
                "inventory_consistency_across_accounts": True,
                "accounts_with_completed_rail_scan": 1,
                "completeness_established": True,
                "delivery_status_established": True,
            },
            cycle_health_overview={"progression": {"pending": 0}},
        )
        self.assertEqual(
            audit["loyalty"]["profiles_without_complete_nine_tier_inventory"], 1
        )
        self.assertTrue(any(
            item["category"] == "loyalty_inventory_completeness"
            for item in audit["warnings"]
        ))

    def test_locked_and_delivered_loyalty_states_are_not_flagged(self):
        rows = [_player(i, complete_loyalty_scan=True) for i in range(1, 38)]
        audit = build_reporting_observation_audit(
            rows,
            configured_player_count=37,
            configured_player_ids=[f"{i:016X}" for i in range(1, 38)],
            progression_diagnostic_summary={
                "configured_accounts": 37,
                "accounts_with_diagnostics": 37,
                "inventory_consistency_across_accounts": True,
                "accounts_with_completed_rail_scan": 37,
                "completeness_established": True,
                "delivery_status_established": True,
            },
            cycle_health_overview={"progression": {"pending": 0}},
        )
        self.assertEqual(audit["loyalty"]["unresolved_tier_count"], 0)
        self.assertEqual(audit["loyalty"]["unresolved_account_count"], 0)
        self.assertEqual(audit["status"], "NO_REPORTING_GAPS")

    def test_missing_enrolled_loyalty_page_is_reported_as_not_observed(self):
        rows = [_player(1), _player(2)]
        rows[1].pop("loyalty_program")
        audit = build_reporting_observation_audit(
            rows,
            configured_player_count=2,
            configured_player_ids=[f"{i:016X}" for i in range(1, 3)],
            progression_diagnostic_summary={
                "configured_accounts": 2,
                "accounts_with_diagnostics": 2,
                "inventory_consistency_across_accounts": True,
                "accounts_with_completed_rail_scan": 2,
                "completeness_established": True,
                "delivery_status_established": True,
            },
            cycle_health_overview={"progression": {"pending": 0}},
        )
        self.assertEqual(audit["loyalty"]["profiles_expected"], 2)
        self.assertEqual(audit["loyalty"]["profiles_observed"], 1)
        self.assertEqual(audit["loyalty"]["profiles_not_observed"], 1)
        self.assertTrue(any(
            item["category"] == "loyalty_profile_observation"
            for item in audit["warnings"]
        ))
        self.assertTrue(any(
            "1 enrolled account(s) not observed" in " ".join(item["targets"])
            for item in audit["attention_items"]
        ))

    def test_no_visible_action_and_cooldown_are_not_normalized_to_locked(self):
        row = _player(1)
        row["loyalty_program"]["snapshot"]["tiers"][0]["status"] = "cooldown"
        row["loyalty_program"]["snapshot"]["tiers"][1]["status"] = "unknown"
        audit = build_reporting_observation_audit(
            [row],
            configured_player_count=1,
            configured_player_ids=[f"{i:016X}" for i in range(1, 2)],
            progression_diagnostic_summary={
                "configured_accounts": 1,
                "accounts_with_diagnostics": 1,
                "inventory_consistency_across_accounts": True,
                "accounts_with_completed_rail_scan": 1,
                "completeness_established": True,
                "delivery_status_established": True,
            },
            cycle_health_overview={"progression": {"pending": 0}},
        )
        self.assertEqual(audit["loyalty"]["unresolved_tier_count"], 2)
        states = {
            item["status"] for item in audit["loyalty"]["unresolved_accounts"][f"{1:016X}"]["unresolved_tiers"]
        }
        self.assertEqual(states, {"cooldown", "unknown"})

    def test_persisted_audit_redacts_full_player_ids(self):
        rows = [_player(i, unresolved_loyalty=(i == 1)) for i in range(1, 38)]
        audit = build_reporting_observation_audit(
            rows,
            configured_player_count=37,
            configured_player_ids=[f"{i:016X}" for i in range(1, 38)],
            progression_diagnostic_summary={
                "configured_accounts": 37,
                "accounts_with_diagnostics": 37,
                "inventory_consistency_across_accounts": True,
                "accounts_with_completed_rail_scan": 37,
                "completeness_established": True,
                "delivery_status_established": True,
            },
            cycle_health_overview={"progression": {"pending": 0}},
        )
        persisted = sanitize_reporting_observation_audit(audit)
        serialized = str(persisted)
        self.assertNotIn(f"{1:016X}", serialized)
        self.assertIn("…0001", serialized)
        self.assertEqual(
            persisted["loyalty"]["unresolved_account_count"], 1
        )

    def test_equal_count_with_wrong_player_membership_is_not_full_roster(self):
        rows = [_player(1), _player(3)]
        audit = build_reporting_observation_audit(
            rows,
            configured_player_count=2,
            configured_player_ids=[f"{i:016X}" for i in range(1, 3)],
            progression_diagnostic_summary={
                "accounts_with_completed_rail_scan": 2,
                "completeness_established": True,
                "delivery_status_established": True,
            },
            cycle_health_overview={"progression": {"pending": 0}},
        )
        self.assertFalse(audit["scope"]["full_roster_scope_established"])
        self.assertFalse(audit["scope"]["configured_roster_matches_results"])
        self.assertEqual(audit["scope"]["missing_configured_accounts"], 1)
        self.assertEqual(audit["scope"]["unexpected_processed_accounts"], 1)
        self.assertEqual(audit["promotion_observation_gaps"], [])

    def test_duplicate_player_results_do_not_establish_full_roster(self):
        rows = [_player(1), _player(1)]
        audit = build_reporting_observation_audit(
            rows,
            configured_player_count=2,
            configured_player_ids=[f"{i:016X}" for i in range(1, 3)],
            progression_diagnostic_summary={
                "accounts_with_completed_rail_scan": 2,
                "completeness_established": True,
                "delivery_status_established": True,
            },
            cycle_health_overview={"progression": {"pending": 0}},
        )
        self.assertFalse(audit["scope"]["full_roster_scope_established"])
        self.assertEqual(audit["scope"]["duplicate_processed_accounts"], 1)
        self.assertEqual(audit["scope"]["missing_configured_accounts"], 1)
        self.assertEqual(audit["promotion_observation_gaps"], [])

    def test_same_title_different_campaigns_are_reconciled_as_separate_cohorts(self):
        rows = [_player(i) for i in range(1, 38)]
        for number, row in enumerate(rows, start=1):
            observations = []
            if number <= 36:
                observations.append({
                    "key": f"campaign-a-{number}",
                    "title": "Daily Bonus",
                    "campaign_id": "campaign-a",
                    "status": "claimed_this_run",
                })
            if number >= 2:
                observations.append({
                    "key": f"campaign-b-{number}",
                    "title": "Daily Bonus",
                    "campaign_id": "campaign-b",
                    "status": "claimed_this_run",
                })
            row["promotions_observed"] = observations

        audit = build_reporting_observation_audit(
            rows,
            configured_player_count=37,
            configured_player_ids=[f"{i:016X}" for i in range(1, 38)],
        )
        gaps = audit["promotion_observation_gaps"]
        self.assertEqual(len(gaps), 2)
        self.assertEqual(
            {(item["player_id"], item["promotion_summary_observation"]["campaign_id"]) for item in gaps},
            {(f"{37:016X}", "campaign-a"), (f"{1:016X}", "campaign-b")},
        )

    def test_stable_href_identity_supports_cohort_reconciliation(self):
        rows = [_player(i) for i in range(1, 38)]
        for row in rows[:36]:
            row["promotions_observed"] = [{
                "key": "legacy-title-derived-key",
                "title": "Daily Snowflake",
                "observation_identity_source": "href",
                "observation_identity_key": "href_9f6e2a",
                "status": "claimed_this_run",
            }]
        audit = build_reporting_observation_audit(
            rows,
            configured_player_count=37,
            configured_player_ids=[f"{i:016X}" for i in range(1, 38)],
        )
        self.assertEqual(len(audit["promotion_observation_gaps"]), 1)
        self.assertEqual(audit["promotion_observation_gaps"][0]["player_id"], f"{37:016X}")
        self.assertEqual(audit["promotion_identity_uncertain"], [])

    def test_title_only_promotions_are_not_grouped_and_are_flagged_uncertain(self):
        rows = [_player(i) for i in range(1, 38)]
        for row in rows[:36]:
            row["promotions_observed"] = [{
                "key": "title-only-key",
                "title": "Daily Bonus",
                "status": "claimed_this_run",
            }]
        audit = build_reporting_observation_audit(
            rows,
            configured_player_count=37,
            configured_player_ids=[f"{i:016X}" for i in range(1, 38)],
        )
        self.assertEqual(audit["promotion_observation_gaps"], [])
        self.assertEqual(len(audit["promotion_identity_uncertain"]), 36)
        self.assertTrue(any(
            item["category"] == "temporary_reward_identity_uncertain"
            for item in audit["warnings"]
        ))


if __name__ == "__main__":
    unittest.main()
