import copy
import unittest

from loyalty_monthly_verification import (
    LOYALTY_TIERS,
    build_loyalty_monthly_verification_report,
)

PLAYER_A = "0000000000000001"
PLAYER_B = "0000000000000002"
REPORT_DATE = "2026-11-30"
OBSERVED_AT = "2026-11-30T07:30:00+05:30"


def _tiers(status="locked"):
    return [
        {
            "tier_key": f"_r_{index}_",
            "tier_name": name,
            "tier_name_known": True,
            "threshold": (index + 1) * 10,
            "identity_unique": True,
            "status": status,
        }
        for index, name in enumerate(LOYALTY_TIERS)
    ]


def _snapshot(status="locked", observed_at=OBSERVED_AT):
    return {
        "status": "observed",
        "observed_at": observed_at,
        "cycle_key": "loyalty-program:2026-12-20",
        "tiers": _tiers(status),
    }


def _record(status="locked"):
    return {
        "scan": {
            "status": "complete",
            "at_start_observed": True,
            "at_end_observed": True,
            "stable_across_passes": True,
            "traversal_steps": 8,
            "expected_tier_count": 9,
            "captured_tier_count": 9,
        },
        "snapshots": [
            _snapshot(status, OBSERVED_AT),
            _snapshot(status, "2026-11-30T07:31:00+05:30"),
        ],
        "claim_attempts": [],
    }


def _inputs():
    return {PLAYER_A: _record(), PLAYER_B: _record()}


class LoyaltyMonthlyVerificationTests(unittest.TestCase):
    def build(self, observations=None, roster=None, report_date=REPORT_DATE):
        return build_loyalty_monthly_verification_report(
            observations if observations is not None else _inputs(),
            roster_player_ids=roster if roster is not None else [PLAYER_A, PLAYER_B],
            report_date=report_date,
        )

    def test_complete_nine_tier_inventory_for_full_roster_passes_read_only(self):
        report = self.build()
        self.assertEqual(report["status"], "COMPLETE", report["global_errors"])
        self.assertEqual(report["configured_account_count"], 2)
        self.assertEqual(report["accounts_inspected"], 2)
        self.assertEqual(report["totals"]["locked"], 18)
        self.assertEqual(report["claim_actions_dispatched"], 0)
        self.assertTrue(report["read_only"])
        self.assertEqual(report["accounts"][0]["tier_count"], 9)

    def test_four_visible_tiers_cannot_pass_as_complete_inventory(self):
        observations = _inputs()
        for record in observations.values():
            for snapshot in record["snapshots"]:
                snapshot["tiers"] = snapshot["tiers"][:4]
        report = self.build(observations)
        self.assertEqual(report["status"], "ATTENTION_REQUIRED")
        self.assertTrue(any("loyalty_tier_missing:" in error
                            for error in report["accounts"][0]["validation_errors"]))

    def test_duplicate_snapshot_timestamp_does_not_prove_independent_passes(self):
        observations = _inputs()
        observations[PLAYER_A]["snapshots"][1]["observed_at"] = OBSERVED_AT
        report = self.build(observations)
        self.assertEqual(report["status"], "ATTENTION_REQUIRED")
        self.assertIn("loyalty_snapshots_not_independent",
                      report["accounts"][0]["validation_errors"])

    def test_scan_must_prove_both_edges_and_stability(self):
        observations = _inputs()
        observations[PLAYER_A]["scan"]["at_end_observed"] = False
        observations[PLAYER_B]["scan"]["stable_across_passes"] = False
        report = self.build(observations)
        self.assertEqual(report["status"], "ATTENTION_REQUIRED")
        self.assertIn("loyalty_scan_gate_failed:at_end_observed",
                      report["accounts"][0]["validation_errors"])
        self.assertIn("loyalty_scan_gate_failed:stable_across_passes",
                      report["accounts"][1]["validation_errors"])

    def test_claimable_or_unknown_tiers_block_completion(self):
        observations = _inputs()
        observations[PLAYER_A] = _record("claimable")
        observations[PLAYER_B] = _record("unknown")
        report = self.build(observations)
        self.assertEqual(report["status"], "ATTENTION_REQUIRED")
        self.assertEqual(report["totals"]["claimable"], 9)
        self.assertEqual(report["totals"]["unknown"], 9)

    def test_attempt_requires_same_tier_portal_confirmation(self):
        observations = _inputs()
        record = observations[PLAYER_A]
        record["claim_attempts"] = [{
            "tier_name": "Iron",
            "tier_key": "_r_0_",
            "pre_claim_status": "claimable",
            "claim_action_unique": True,
            "claim_action_enabled": True,
            "attempted_at": OBSERVED_AT,
            "confirmation_source": "portal_same_tier_status",
            "status": "portal_confirmed_delivered",
            "same_tier_delivered_verified": True,
        }]
        # A delivered state for a different tier must not confirm Iron.
        record["snapshots"] = [_snapshot(status="locked", observed_at=OBSERVED_AT), _snapshot(status="locked", observed_at="2026-11-30T07:31:00+05:30")]
        record["snapshots"][1]["tiers"][0]["status"] = "locked"
        record["snapshots"][0]["tiers"][0]["status"] = "locked"
        report = self.build(observations)
        self.assertEqual(report["status"], "ATTENTION_REQUIRED")
        self.assertIn("loyalty_claim_not_confirmed_on_same_tier:Iron",
                      report["accounts"][0]["validation_errors"])

    def test_stale_observation_missing_account_and_cycle_change_block(self):
        observations = _inputs()
        observations[PLAYER_A]["snapshots"][0]["observed_at"] = "2026-11-29T07:30:00+05:30"
        observations[PLAYER_B]["snapshots"][1]["cycle_key"] = "loyalty-program:2026-11-20"
        report = self.build(observations, roster=[PLAYER_A, PLAYER_B, "0000000000000003"])
        self.assertEqual(report["status"], "ATTENTION_REQUIRED")
        self.assertIn("loyalty_snapshot_not_fresh_for_closeout_date",
                      report["accounts"][0]["validation_errors"])
        self.assertIn("loyalty_cycle_identity_not_stable",
                      report["accounts"][1]["validation_errors"])
        self.assertIn("loyalty_observation_roster_mismatch", report["global_errors"])

    def test_inputs_are_not_mutated_and_non_month_end_is_rejected(self):
        observations = _inputs()
        before = copy.deepcopy(observations)
        self.build(observations)
        self.assertEqual(observations, before)
        report = self.build(report_date="2026-11-29")
        self.assertEqual(report["status"], "NOT_MONTH_END")
        self.assertEqual(report["accounts"], [])


    def test_same_tier_delivered_confirmation_is_accepted(self):
        observations = _inputs()
        record = observations[PLAYER_A]
        for snapshot in record["snapshots"]:
            snapshot["tiers"][0]["status"] = "delivered"
        record["claim_attempts"] = [{
            "tier_name": "Iron",
            "tier_key": "_r_0_",
            "pre_claim_status": "claimable",
            "claim_action_unique": True,
            "claim_action_enabled": True,
            "attempted_at": OBSERVED_AT,
            "confirmation_source": "portal_same_tier_status",
            "status": "portal_confirmed_delivered",
            "same_tier_delivered_verified": True,
        }]
        report = self.build(observations)
        self.assertEqual(report["accounts"][0]["account_status"], "INSPECTED",
                         report["accounts"][0]["validation_errors"])
        self.assertEqual(report["status"], "COMPLETE", report["global_errors"])

    def test_claim_attempt_requires_preclaim_eligibility_and_confirmation_evidence(self):
        observations = _inputs()
        record = observations[PLAYER_A]
        for snapshot in record["snapshots"]:
            snapshot["tiers"][0]["status"] = "delivered"
        record["claim_attempts"] = [{
            "tier_name": "Iron",
            "tier_key": "_r_0_",
            "status": "portal_confirmed_delivered",
            "same_tier_delivered_verified": True,
        }]
        report = self.build(observations)
        self.assertEqual(report["status"], "ATTENTION_REQUIRED")
        self.assertIn("loyalty_claim_not_confirmed_on_same_tier:Iron",
                      report["accounts"][0]["validation_errors"])

    def test_duplicate_claim_attempts_for_same_tier_are_rejected(self):
        observations = _inputs()
        record = observations[PLAYER_A]
        for snapshot in record["snapshots"]:
            snapshot["tiers"][0]["status"] = "delivered"
        attempt = {
            "tier_name": "Iron",
            "tier_key": "_r_0_",
            "pre_claim_status": "claimable",
            "claim_action_unique": True,
            "claim_action_enabled": True,
            "attempted_at": OBSERVED_AT,
            "confirmation_source": "portal_same_tier_status",
            "status": "portal_confirmed_delivered",
            "same_tier_delivered_verified": True,
        }
        record["claim_attempts"] = [attempt, dict(attempt)]
        report = self.build(observations)
        self.assertEqual(report["status"], "ATTENTION_REQUIRED")
        self.assertIn(
            "loyalty_duplicate_or_missing_claim_attempt_tier_key:Iron",
            report["accounts"][0]["validation_errors"],
        )

    def test_no_visible_action_is_not_assumed_delivered(self):
        observations = _inputs()
        observations[PLAYER_A] = _record("no_visible_action")
        report = self.build(observations)
        self.assertEqual(report["status"], "ATTENTION_REQUIRED")
        self.assertIn("loyalty_tier_not_closed:Iron:no_visible_action",
                      report["accounts"][0]["validation_errors"])

    def test_mixed_delivered_and_locked_resolves_to_claimed_and_locked(self):
        observations = _inputs()
        for record in observations.values():
            for snapshot in record["snapshots"]:
                snapshot["tiers"][0]["status"] = "delivered"
        report = self.build(observations)
        self.assertEqual(report["status"], "COMPLETE", report["global_errors"])
        self.assertEqual(report["totals"]["claimed"], 2)
        self.assertEqual(report["totals"]["locked"], 16)
        self.assertNotIn("delivered", report["totals"])
        self.assertEqual(report["accounts"][0]["tiers"][0]["status"], "claimed")
        self.assertEqual(report["accounts"][0]["tiers"][0]["source_status"], "delivered")

    def test_cooldown_is_locked_only_with_explicit_verified_evidence(self):
        observations = _inputs()
        for record in observations.values():
            for snapshot in record["snapshots"]:
                for tier in snapshot["tiers"]:
                    tier["status"] = "cooldown"
                    tier["lock_evidence"] = {
                        "verified": True,
                        "reason": "cooldown_active",
                        "evidence_source": "portal_countdown",
                        "locked_until": "2026-12-31T23:59:59+05:30",
                    }
        report = self.build(observations)
        self.assertEqual(report["status"], "COMPLETE", report["global_errors"])
        self.assertEqual(report["totals"]["locked"], 18)
        self.assertTrue(all(
            tier["status"] == "locked" and tier["lock_reason"] == "cooldown"
            and tier["lock_evidence"]["evidence_source"] == "portal_countdown"
            for tier in report["accounts"][0]["tiers"]
        ))

    def test_expired_cooldown_timestamp_does_not_prove_locked_state(self):
        observations = _inputs()
        observations[PLAYER_A] = _record("cooldown")
        for snapshot in observations[PLAYER_A]["snapshots"]:
            for tier in snapshot["tiers"]:
                tier["lock_evidence"] = {
                    "verified": True,
                    "reason": "cooldown_active",
                    "evidence_source": "portal_countdown",
                    "locked_until": "2026-11-30T07:00:00+05:30",
                }
        report = self.build(observations)
        self.assertEqual(report["status"], "ATTENTION_REQUIRED")
        self.assertIn("loyalty_cooldown_lock_evidence_missing:Iron",
                      report["accounts"][0]["validation_errors"])

        # A malformed timestamp must not be rescued by a free-form condition.
        for snapshot in observations[PLAYER_A]["snapshots"]:
            for tier in snapshot["tiers"]:
                tier["lock_evidence"] = {
                    "verified": True,
                    "reason": "cooldown_active",
                    "evidence_source": "portal_countdown",
                    "locked_until": "not-a-timestamp",
                    "unlock_condition": "sometime later",
                }
        malformed = self.build(observations)
        self.assertEqual(malformed["status"], "ATTENTION_REQUIRED")
        self.assertIn("loyalty_cooldown_lock_evidence_missing:Iron",
                      malformed["accounts"][0]["validation_errors"])

    def test_cooldown_without_reliable_lock_evidence_blocks_completion(self):
        observations = _inputs()
        observations[PLAYER_A] = _record("cooldown")
        report = self.build(observations)
        self.assertEqual(report["status"], "ATTENTION_REQUIRED")
        errors = report["accounts"][0]["validation_errors"]
        self.assertIn("loyalty_cooldown_lock_evidence_missing:Iron", errors)
        self.assertIn("loyalty_tier_not_closed:Iron:cooldown", errors)


if __name__ == "__main__":
    unittest.main()
