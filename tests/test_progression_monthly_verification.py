import copy
import unittest

from progression_monthly_verification import build_progression_monthly_verification_report

PLAYER_A = "0000000000000001"
PLAYER_B = "0000000000000002"
REPORT_DATE = "2026-11-30"
GENERATED_AT = "2026-11-30T07:30:00+05:30"


def _card(threshold, status, suffix):
    return {
        "threshold": threshold,
        "classification": status,
        "card_signature": f"{threshold}|reward-card-{suffix}-{threshold}",
        "evidence_sources": ["explicit_status_text"],
        "observations": 2,
    }


def _account(suffix, statuses=("Delivered", "Locked")):
    cards = [_card(index * 3, status, suffix) for index, status in enumerate(statuses, start=1)]
    counts = {status: sum(card["classification"] == status for card in cards)
              for status in ("Delivered", "Claimable", "Locked", "Unknown")}
    return {
        "player_id_last4": suffix,
        "snapshot_count": 2,
        "snapshots": [{"observed_at_ist": GENERATED_AT}, {"observed_at_ist": GENERATED_AT}],
        "normalized_progression_rail": {
            "captured_rail_scan_completed": True,
            "selected_rail": {"at_end_observed": True},
            "rail_snapshots_normalized": 2,
            "rail_snapshots_expected": 2,
            "inventory_stable_across_snapshots": True,
            "milestone_identity_valid_across_snapshots": True,
            "card_signatures_stable_across_snapshots": True,
            "observed_milestone_thresholds": [card["threshold"] for card in cards],
            "milestone_cards": cards,
            "card_status_totals": counts,
            "inventory_completeness_established": False,
        },
    }


def _diagnostic(statuses_a=("Delivered", "Locked"), statuses_b=("Delivered", "Locked")):
    return {
        "diagnostic_version": 5,
        "read_only": True,
        "run_mode": "PROGRESSION_DIAGNOSTIC_ONLY",
        "run_scope": "all_configured_accounts",
        "configured_accounts": 2,
        "accounts_with_diagnostics": 2,
        "accounts_with_completed_rail_scan": 2,
        "configured_player_count": 2,
        "authenticated_progression_pages_observed": 2,
        "accounts_with_login_failure": 0,
        "accounts_with_diagnostic_error": 0,
        "inventory_consistency_across_accounts": True,
        "generated_at_ist": GENERATED_AT,
        "completeness_established": False,
        "delivery_status_established": False,
        "claim_actions_permitted": False,
        "claim_clicks_dispatched": 0,
        "claim_history_modified": False,
        "progression_queue_modified": False,
        "runtime_state_loaded": False,
        "runtime_state_persisted": False,
        "accounts": [_account("0001", statuses_a), _account("0002", statuses_b)],
        "account_results": [
            {"player_id_last4": "0001", "login_status": "authenticated",
             "page_status": "authenticated_progression_page_observed",
             "snapshot_count": 2, "scroll_steps": 1,
             "scroll_stop_reason": "no_further_horizontal_movement_observed"},
            {"player_id_last4": "0002", "login_status": "authenticated",
             "page_status": "authenticated_progression_page_observed",
             "snapshot_count": 2, "scroll_steps": 1,
             "scroll_stop_reason": "no_further_horizontal_movement_observed"},
        ],
    }


def _balances():
    return {
        PLAYER_A: {"current_count": 72, "cycle_id": "2026-11",
                   "observed_at_ist": GENERATED_AT, "valid_page": True},
        PLAYER_B: {"current_count": 48, "cycle_id": "2026-11",
                   "observed_at_ist": GENERATED_AT, "valid_page": True},
    }


class ProgressionMonthlyVerificationTests(unittest.TestCase):
    def build(self, diagnostic=None, balances=None, names=None, roster=None, report_date=REPORT_DATE):
        return build_progression_monthly_verification_report(
            diagnostic if diagnostic is not None else _diagnostic(),
            roster_player_ids=roster if roster is not None else [PLAYER_A, PLAYER_B],
            balance_records=balances if balances is not None else _balances(),
            display_names=names if names is not None else {PLAYER_A: "Player A", PLAYER_B: "Player B"},
            report_date=report_date,
        )

    def test_observed_rail_is_reported_without_claiming_portal_completeness(self):
        report = self.build()
        self.assertEqual(report["status"], "ATTENTION_REQUIRED")
        self.assertEqual(report["accounts_inspected"], 2, [row["validation_errors"] for row in report["accounts"]])
        self.assertEqual(report["totals"]["Delivered"], 2)
        self.assertEqual(report["totals"]["Locked"], 2)
        self.assertEqual(report["totals"]["Claimable"], 0)
        self.assertEqual(report["totals"]["Unknown"], 0)
        self.assertEqual(report["totals"]["fresh_balance_accounts"], 2)
        self.assertFalse(report["portal_inventory_completeness_established"])
        self.assertFalse(report["delivery_status_completeness_established"])
        self.assertIn("portal_inventory_completeness_not_established_by_source", report["global_errors"])
        self.assertEqual(report["accounts"][0]["player_name"], "Player A")
        self.assertEqual(report["accounts"][0]["player_id_masked"], "…0001")
        self.assertEqual(report["claim_actions_dispatched"], 0)

    def test_locked_cards_are_not_actionable_or_account_attention(self):
        report = self.build()
        self.assertEqual([row["account_status"] for row in report["accounts"]], ["INSPECTED", "INSPECTED"], [row["validation_errors"] for row in report["accounts"]])
        self.assertEqual(report["totals"]["accounts_attention_required"], 0)
        first = report["accounts"][0]
        self.assertEqual(first["final_status_totals"], {
            "Claimed": 1, "Locked": 1, "Claimable": 0, "Unknown": 0,
        })
        self.assertEqual(first["claimed_cards"][0]["source_status"], "Delivered")
        self.assertEqual(first["claimed_cards"][0]["final_status"], "Claimed")
        self.assertEqual(first["locked_cards"][0]["final_status"], "Locked")

    def test_claimable_card_is_actionable_and_never_clicked(self):
        report = self.build(diagnostic=_diagnostic(("Delivered", "Claimable")))
        row = report["accounts"][0]
        self.assertEqual(report["status"], "ATTENTION_REQUIRED")
        self.assertEqual(row["account_status"], "ATTENTION_REQUIRED")
        self.assertEqual(len(row["claimable_cards"]), 1)
        self.assertTrue(row["claimable_cards"][0]["actionable"])
        self.assertEqual(report["claim_actions_dispatched"], 0)

    def test_unknown_card_requires_attention(self):
        report = self.build(diagnostic=_diagnostic(("Delivered", "Unknown")))
        self.assertEqual(report["accounts"][0]["account_status"], "ATTENTION_REQUIRED")
        self.assertEqual(report["totals"]["Unknown"], 1)

    def test_stale_or_wrong_cycle_balance_blocks_account(self):
        balances = _balances()
        balances[PLAYER_A]["observed_at_ist"] = "2026-11-29T07:30:00+05:30"
        balances[PLAYER_B]["cycle_id"] = "2026-10"
        report = self.build(balances=balances)
        self.assertEqual(report["totals"]["fresh_balance_accounts"], 0)
        self.assertIn("balance_not_observed_on_closeout_date", report["accounts"][0]["validation_errors"])
        self.assertIn("balance_cycle_mismatch", report["accounts"][1]["validation_errors"])
        self.assertEqual(report["accounts"][0]["rail_scan_status"], "COMPLETE", report["accounts"][0]["validation_errors"])

    def test_missing_name_or_incomplete_scroll_is_not_inspected(self):
        diagnostic = _diagnostic()
        diagnostic["account_results"][0]["scroll_stop_reason"] = "diagnostic_scroll_safety_cap_reached"
        report = self.build(diagnostic=diagnostic, names={PLAYER_B: "Player B"})
        row = report["accounts"][0]
        self.assertEqual(row["player_name"], "Name unavailable")
        self.assertEqual(row["rail_scan_status"], "INCOMPLETE")
        self.assertIn("diagnostic_did_not_observe_horizontal_scroll_end", row["validation_errors"])
        self.assertIn("display_name_missing", row["validation_errors"])

    def test_read_only_flag_mismatch_blocks_global_completion(self):
        diagnostic = _diagnostic()
        diagnostic["runtime_state_persisted"] = True
        report = self.build(diagnostic=diagnostic)
        self.assertIn("read_only_flag_mismatch:runtime_state_persisted", report["global_errors"])

    def test_inputs_are_not_mutated(self):
        diagnostic = _diagnostic()
        balances = _balances()
        names = {PLAYER_A: "Player A", PLAYER_B: "Player B"}
        before = copy.deepcopy((diagnostic, balances, names))
        self.build(diagnostic=diagnostic, balances=balances, names=names)
        self.assertEqual((diagnostic, balances, names), before)

    def test_naive_diagnostic_timestamps_are_interpreted_as_ist(self):
        diagnostic = _diagnostic()
        diagnostic["generated_at_ist"] = "2026-11-30T07:30:00"
        for account in diagnostic["accounts"]:
            for snapshot in account["snapshots"]:
                snapshot["observed_at_ist"] = "2026-11-30T07:30:00"
        report = self.build(diagnostic=diagnostic)
        self.assertNotIn("diagnostic_not_generated_on_closeout_date", report["global_errors"])
        self.assertFalse(any("snapshot_not_observed_on_closeout_date" in e for row in report["accounts"] for e in row["validation_errors"]))

    def test_non_month_end_is_rejected(self):
        report = self.build(report_date="2026-11-29")
        self.assertEqual(report["status"], "NOT_MONTH_END")
        self.assertEqual(report["accounts"], [])

    def test_duplicate_roster_suffix_is_rejected(self):
        report = self.build(roster=[PLAYER_A, "FFFFFFFFFFFF0001"])
        self.assertIn("roster_contains_ambiguous_player_id_suffix", report["global_errors"])


if __name__ == "__main__":
    unittest.main()
