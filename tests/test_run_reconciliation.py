import unittest

from run_reconciliation import build_run_reconciliation


class RunReconciliationTests(unittest.TestCase):
    def _clean_row(self):
        return {
            "daily": 1,
            "store": 3,
            "store_temp": 1,
            "progression": 1,
            "loyalty": 0,
            "event_rewards": [{"claims_this_run": [{"threshold": 400}, {"threshold": 900}]}],
            "processing_mode": "full_claim",
            "pid": "PLAYER0001",
            "grenade_balance": {
                "status": "pass",
                "current_count": 34,
                "expected_minimum": 24,
                "next_milestone": 56,
                "surplus": 10,
                "deficit": 0,
            },
        }

    def _totals(self):
        return {
            "daily_claimed_this_run": 1,
            "standard_store_claimed_this_run": 3,
            "promotional_claims_this_run": 1,
            "event_reward_claims_this_run": 2,
            "progression_claimed_this_run": 1,
            "loyalty_claimed_this_run": 0,
            "all_claims_this_run": 8,
        }

    def _counters(self):
        return {
            "claims_made": 8,
            "full_claim_accounts": 1,
            "promotional_only_accounts": 0,
            "backup_reconciliation_accounts": 0,
        }

    def test_clean_primary_run_reconciles_all_account_and_category_counts(self):
        result = build_run_reconciliation(
            [self._clean_row()],
            run_label="Primary Run",
            configured_player_count=1,
            totals=self._totals(),
            counters=self._counters(),
        )
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["claim_counts"]["per_account_sum"], 8)
        self.assertTrue(result["checks"]["primary_processed_full_configured_roster"])
        self.assertIsNone(result["progression_validation"]["expected_count"])

    def test_grenade_balance_below_minimum_is_an_attention_warning(self):
        row = self._clean_row()
        row["grenade_balance"] = {
            "status": "below_minimum",
            "current_count": 22,
            "expected_minimum": 24,
            "deficit": 2,
        }
        result = build_run_reconciliation(
            [row], run_label="Primary Run", configured_player_count=1,
            totals=self._totals(), counters=self._counters(),
        )
        self.assertEqual(result["status"], "attention_required")
        self.assertIn("grenade_balance_minimum_not_met", result["warnings"])
        self.assertEqual(result["grenade_balance_validation"]["accounts_below_minimum"], 1)
        self.assertEqual(
            result["grenade_balance_validation"]["attention_accounts"][0]["player_id_last4"],
            "0001",
        )

    def test_pending_grenade_baseline_is_reported_as_partial_not_pass(self):
        row = self._clean_row()
        row["grenade_balance"] = {"status": "pending_baseline", "current_count": 34}
        result = build_run_reconciliation(
            [row], run_label="Primary Run", configured_player_count=1,
            totals=self._totals(), counters=self._counters(),
        )
        self.assertEqual(result["grenade_balance_validation"]["status"], "partial")
        self.assertNotIn("grenade_balance_validation_incomplete", result["warnings"])
        self.assertEqual(result["status"], "matched")

    def test_claim_count_mismatch_is_reported_without_mutating_inputs(self):
        row = self._clean_row()
        totals = self._totals()
        counters = self._counters()
        totals["standard_store_claimed_this_run"] = 2
        result = build_run_reconciliation(
            [row], run_label="Primary Run", configured_player_count=1,
            totals=totals, counters=counters,
        )
        self.assertEqual(result["status"], "attention_required")
        self.assertIn("per_account_claims_match_category_totals", result["warnings"])
        self.assertEqual(row["store"], 3)

    def test_partial_or_mixed_run_is_not_mistaken_for_a_full_roster_failure(self):
        result = build_run_reconciliation(
            [self._clean_row()],
            run_label="Promotional Check #1",
            configured_player_count=35,
            totals=self._totals(),
            counters=self._counters(),
        )
        self.assertEqual(result["status"], "matched")
        self.assertIsNone(result["checks"]["primary_processed_full_configured_roster"])

    def test_primary_run_flags_missing_configured_accounts(self):
        counters = dict(self._counters())
        counters["full_claim_accounts"] = 0
        counters["promotional_only_accounts"] = 1
        totals = dict(self._totals())
        result = build_run_reconciliation(
            [self._clean_row()],
            run_label="Primary Run",
            configured_player_count=2,
            totals=totals,
            counters=counters,
        )
        self.assertEqual(result["status"], "attention_required")
        self.assertFalse(result["checks"]["primary_processed_full_configured_roster"])

    def test_mode_count_mismatch_is_reported(self):
        counters = dict(self._counters())
        counters["full_claim_accounts"] = 0
        result = build_run_reconciliation(
            [self._clean_row()],
            run_label="Manual Run",
            configured_player_count=1,
            totals=self._totals(),
            counters=counters,
        )
        self.assertIn("processing_modes_match_processed_accounts", result["warnings"])

    def test_progression_queue_only_accounts_are_counted_as_a_processing_mode(self):
        row = {
            "processing_mode": "progression_queue_only",
            "daily": 0, "store": 0, "store_temp": 0,
            "progression": 0, "loyalty": 0, "event_rewards": [],
        }
        totals = {
            "daily_claimed_this_run": 0,
            "standard_store_claimed_this_run": 0,
            "promotional_claims_this_run": 0,
            "event_reward_claims_this_run": 0,
            "progression_claimed_this_run": 0,
            "loyalty_claimed_this_run": 0,
            "all_claims_this_run": 0,
        }
        counters = {
            "claims_made": 0,
            "full_claim_accounts": 0,
            "promotional_only_accounts": 0,
            "backup_reconciliation_accounts": 0,
        }
        result = build_run_reconciliation(
            [row], run_label="Immediate Progression Recovery",
            configured_player_count=36, totals=totals, counters=counters,
        )
        self.assertEqual(result["status"], "matched")
        self.assertTrue(result["checks"]["processing_modes_match_processed_accounts"])
        self.assertEqual(result["processing_mode_counts"]["progression_queue_only"], 1)
        self.assertEqual(result["processing_mode_counts"]["sum"], 1)

    def test_claim_counter_mismatch_is_reported(self):
        counters = dict(self._counters())
        counters["claims_made"] = 7
        result = build_run_reconciliation(
            [self._clean_row()],
            run_label="Manual Run",
            configured_player_count=1,
            totals=self._totals(),
            counters=counters,
        )
        self.assertIn("category_totals_match_claim_counter", result["warnings"])

    def _zero_claim_totals(self):
        return {
            "daily_claimed_this_run": 0,
            "standard_store_claimed_this_run": 0,
            "promotional_claims_this_run": 0,
            "event_reward_claims_this_run": 0,
            "progression_claimed_this_run": 0,
            "loyalty_claimed_this_run": 0,
            "all_claims_this_run": 0,
        }

    def _full_claim_counters(self, count):
        return {
            "claims_made": 0,
            "full_claim_accounts": count,
            "promotional_only_accounts": 0,
            "backup_reconciliation_accounts": 0,
        }

    def test_full_roster_backup_labels_receive_a_distinct_verified_scope(self):
        rows = [
            {
                "pid": f"PLAYER{index:04d}",
                "processing_mode": "full_claim",
                "daily": 0, "store": 0, "store_temp": 0,
                "progression": 0, "loyalty": 0, "event_rewards": [],
            }
            for index in range(2)
        ]
        for label in (
            "Afternoon Full Run #1",
            "Evening Full Run #2",
            "Afternoon Full Run #2",
        ):
            with self.subTest(run_label=label):
                result = build_run_reconciliation(
                    rows, run_label=label, configured_player_count=2,
                    totals=self._zero_claim_totals(),
                    counters=self._full_claim_counters(2),
                )
                self.assertEqual(result["status"], "matched")
                self.assertEqual(result["scope"], "full_roster_backup")
                self.assertTrue(result["checks"]["backup_processed_full_configured_roster"])
                self.assertIsNone(result["checks"]["primary_processed_full_configured_roster"])

    def test_incomplete_or_mixed_backup_does_not_receive_full_roster_scope(self):
        rows = [
            {
                "pid": "PLAYER0001", "processing_mode": "full_claim",
                "daily": 0, "store": 0, "store_temp": 0,
                "progression": 0, "loyalty": 0, "event_rewards": [],
            },
            {
                "pid": "PLAYER0002", "processing_mode": "promotional_only",
                "daily": 0, "store": 0, "store_temp": 0,
                "progression": 0, "loyalty": 0, "event_rewards": [],
            },
        ]
        counters = {
            "claims_made": 0, "full_claim_accounts": 1,
            "promotional_only_accounts": 1, "backup_reconciliation_accounts": 0,
        }
        result = build_run_reconciliation(
            rows, run_label="Evening Full Run #2", configured_player_count=2,
            totals=self._zero_claim_totals(), counters=counters,
        )
        self.assertEqual(result["status"], "attention_required")
        self.assertEqual(result["scope"], "partial_or_mixed_run")
        self.assertFalse(result["checks"]["backup_processed_full_configured_roster"])
        self.assertIn("backup_processed_full_configured_roster", result["warnings"])


if __name__ == "__main__":
    unittest.main()
