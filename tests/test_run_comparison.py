import unittest

from run_comparison import (
    build_full_roster_run_comparison,
    render_full_roster_run_comparison,
)


def run_record(**updates):
    record = {
        "timestamp": "2026-12-08T18:21:21.405352",
        "run_label": "Evening Full Run #2",
        "daily_only_recovery": False,
        "progression_queue_only": False,
        "configured_player_count": 37,
        "accounts_processed": 37,
        "full_claim_accounts": 37,
        "promotional_only_accounts": 0,
        "backup_reconciliation_accounts": 0,
        "claims_made": 140,
        "duration_seconds": 900,
        "avg_time_per_player": 24.3,
        "efficiency": 98.5,
        "actual_failures": 1,
        "unconfirmed_claims": 2,
        "retry_player_count": 3,
        "standard_rewards_on_cooldown": 180,
        "per_type": {
            "daily": 30,
            "store_daily": 100,
            "promotions": 2,
            "progression": 5,
            "loyalty": 1,
            "event_rewards": 2,
        },
    }
    record.update(updates)
    return record


class FullRosterRunComparisonTests(unittest.TestCase):
    def test_comparable_full_roster_runs_produce_signed_deltas(self):
        previous = run_record(
            timestamp="2026-12-08T05:40:00",
            run_label="Primary Run",
            claims_made=120,
            duration_seconds=1000,
            avg_time_per_player=27.0,
            efficiency=95.0,
            actual_failures=2,
            retry_player_count=4,
            per_type={
                "daily": 28, "store_daily": 90, "promotions": 1,
                "progression": 4, "loyalty": 0, "event_rewards": 1,
            },
        )
        result = build_full_roster_run_comparison(run_record(), previous)
        self.assertEqual(result["status"], "available")
        metrics = {item["label"]: item for item in result["metrics"]}
        self.assertEqual(metrics["Confirmed claims"]["delta"], 20)
        self.assertEqual(metrics["Run duration"]["delta"], -100)
        self.assertEqual(metrics["Full-claim efficiency"]["delta"], 3.5)
        self.assertEqual(metrics["Daily claims"]["delta"], 2)
        self.assertIn("roster fingerprint", result["note"])

    def test_first_eligible_full_roster_run_establishes_baseline(self):
        result = build_full_roster_run_comparison(run_record(), None)
        self.assertEqual(result["status"], "baseline_pending")
        self.assertIn("establish the reference", result["note"])

    def test_different_configured_roster_size_does_not_compare(self):
        previous = run_record(
            timestamp="2026-12-08T05:40:00",
            configured_player_count=36,
            accounts_processed=36,
            full_claim_accounts=36,
        )
        result = build_full_roster_run_comparison(run_record(), previous)
        self.assertEqual(result["status"], "baseline_pending")
        self.assertIn("different configured account count", result["note"])
        self.assertNotIn("metrics", result)

    def test_identical_historical_roster_fingerprints_are_verified(self):
        previous = run_record(
            timestamp="2026-12-08T05:40:00",
            roster_fingerprint="same-sha256-roster",
        )
        current = run_record(roster_fingerprint="same-sha256-roster")
        result = build_full_roster_run_comparison(current, previous)
        self.assertEqual(result["status"], "available")
        self.assertTrue(result["roster_fingerprint_verified"])
        self.assertIn("same account identities", result["note"])

    def test_mismatched_historical_roster_fingerprint_requires_new_baseline(self):
        previous = run_record(
            timestamp="2026-12-08T05:40:00",
            roster_fingerprint="old-roster",
        )
        current = run_record(roster_fingerprint="new-roster")
        result = build_full_roster_run_comparison(current, previous)
        self.assertEqual(result["status"], "baseline_pending")
        self.assertIn("account identities differ", result["note"])
        self.assertNotIn("metrics", result)

    def test_one_sided_historical_roster_fingerprint_fails_closed(self):
        previous = run_record(timestamp="2026-12-08T05:40:00")
        current = run_record(roster_fingerprint="new-roster")
        result = build_full_roster_run_comparison(current, previous)
        self.assertEqual(result["status"], "baseline_pending")
        self.assertIn("Only one checkpoint", result["note"])

    def test_partial_or_mixed_previous_run_is_rejected(self):
        for changes in (
            {"accounts_processed": 36},
            {"full_claim_accounts": 36},
            {"promotional_only_accounts": 1},
            {"backup_reconciliation_accounts": 1},
            {"daily_only_recovery": True},
            {"progression_queue_only": True},
        ):
            with self.subTest(changes=changes):
                previous = run_record(timestamp="2026-12-08T05:40:00", **changes)
                result = build_full_roster_run_comparison(run_record(), previous)
                self.assertEqual(result["status"], "baseline_pending")
                self.assertNotIn("metrics", result)

    def test_recovery_or_subset_current_run_never_compares(self):
        result = build_full_roster_run_comparison(
            run_record(), run_record(timestamp="2026-12-08T05:40:00"),
            allow_current=False,
        )
        self.assertEqual(result["status"], "not_applicable")

    def test_partial_current_run_never_compares(self):
        result = build_full_roster_run_comparison(
            run_record(accounts_processed=36), run_record(timestamp="2026-12-08T05:40:00")
        )
        self.assertEqual(result["status"], "not_applicable")

    def test_baseline_must_be_older_than_current_run(self):
        result = build_full_roster_run_comparison(
            run_record(), run_record(timestamp="2026-12-08T18:21:21.405352")
        )
        self.assertEqual(result["status"], "baseline_pending")
        self.assertIn("not older", result["note"])

    def test_renderer_escapes_run_labels_and_renders_comparison(self):
        comparison = {
            "status": "available",
            "baseline": {
                "run_label": "<Primary Run>",
                "timestamp": "2026-12-08T05:40:00",
                "accounts_processed": 37,
                "configured_player_count": 37,
            },
            "metrics": [{
                "label": "Confirmed claims", "previous": 120,
                "current": 140, "delta": 20, "format": "count",
            }],
            "note": "Coverage note",
        }
        rendered = render_full_roster_run_comparison(comparison)
        self.assertIn("Full-roster run comparison", rendered)
        self.assertIn("&lt;Primary Run&gt;", rendered)
        self.assertNotIn("<Primary Run>", rendered)
        self.assertIn("+20", rendered)
        self.assertNotIn("player_id", rendered)

    def test_renderer_omits_ineligible_runs_and_shows_baseline_message(self):
        self.assertEqual(
            render_full_roster_run_comparison({"status": "not_applicable"}),
            "",
        )
        rendered = render_full_roster_run_comparison({
            "status": "baseline_pending",
            "note": "New baseline established for next time.",
        })
        self.assertIn("New baseline established", rendered)


if __name__ == "__main__":
    unittest.main()
