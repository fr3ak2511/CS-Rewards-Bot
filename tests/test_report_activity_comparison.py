import unittest

from report_activity_comparison import (
    build_report_activity_baseline,
    build_report_activity_snapshot,
    compare_report_activity_snapshots,
    render_report_activity_comparison,
)


def row(suffix, **updates):
    value = {
        "player_id_last4": suffix,
        "display_name": "Player " + suffix,
        "daily": {"state": "claimed_by_bot_prior_cycle"},
        "store": {"item_states": [
            {"index": 1, "name": "Gold Daily", "state": "claimed_by_bot_prior_cycle"},
            {"index": 2, "name": "Cash Daily", "state": "claimed_by_bot_prior_cycle"},
            {"index": 3, "name": "Luckyloon Daily", "state": "claimed_by_bot_prior_cycle"},
        ]},
        "progression": {
            "state": "checked_no_reward",
            "pending_inspection": False,
            "attention_required": False,
            "grenades": {"available": True, "count": 24, "status": "pass", "freshness": "Fresh · captured in this run"},
        },
        "loyalty_profile": {
            "status": "observed", "cycle_identity_available": True,
            "cycle_key": "loyalty-program:2026-12-26",
            "lp_balance_status": "observed", "lp_balance": 10,
            "tiers": [{"tier_name": "Iron", "threshold": 10, "status": "locked"}],
        },
        "promotions": "Scanned · 1 offer observation(s)",
        "promotion_details": ["Daily Snowflake (already claimed)"],
        "temporary_reward_scan_completed": False,
        "temporary_rewards": [],
        "snowflake_balance": {"state": "observed", "count": 5, "source": "portal_dom_header"},
    }
    value.update(updates)
    return value


def snapshot(rows, *, timestamp="2026-12-08T18:21:21", reset_date="2026-12-08", run_id="100"):
    return build_report_activity_snapshot(
        rows, run_id=run_id, run_label="Evening Full Run #2",
        timestamp=timestamp, reset_date=reset_date, configured_player_count=len(rows),
    )


class ReportActivityComparisonTests(unittest.TestCase):
    def test_daily_store_cycle_rollover_is_not_reported_as_148_changes(self):
        previous = snapshot([row("0001")])
        current = snapshot(
            [row("0001", daily={"state": "claimed_by_bot"}, store={"item_states": [
                {"name": "Gold Daily", "state": "new_claim_confirmed"},
                {"name": "Cash Daily", "state": "new_claim_confirmed"},
                {"name": "Luckyloon Daily", "state": "new_claim_confirmed"},
            ]})],
            timestamp="2026-12-09T05:55:00", reset_date="2026-12-09", run_id="101",
        )
        result = compare_report_activity_snapshots(current, previous)
        self.assertEqual(result["status"], "available")
        self.assertTrue(result["daily_store_reset_changed"])
        self.assertEqual(result["reward_changes"], [])
        self.assertIn("reset rollover", result["note"])

    def test_promotion_status_change_is_reported_only_when_both_scans_completed(self):
        previous = snapshot([row("0001", promotion_details=["Daily Snowflake (unavailable)"])])
        current = snapshot([row("0001", promotion_details=["Daily Snowflake (claimed this run)"])],
                           timestamp="2026-12-08T19:00:00", run_id="102")
        result = compare_report_activity_snapshots(current, previous)
        changes = result["reward_changes"]
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["category"], "Promotions")
        self.assertEqual(changes[0]["previous"], "unavailable")
        self.assertEqual(changes[0]["current"], "bot_confirmed")

        not_scanned = snapshot([row("0001", promotions="Not checked", promotion_details=[])],
                               timestamp="2026-12-08T19:00:00", run_id="103")
        self.assertEqual(compare_report_activity_snapshots(not_scanned, previous)["reward_changes"], [])

    def test_genuine_loyalty_tier_change_is_reported_within_same_cycle(self):
        previous = snapshot([row("0001", loyalty_profile={
            "status": "observed", "cycle_identity_available": True,
            "cycle_key": "loyalty-program:2026-12-26",
            "lp_balance_status": "observed", "lp_balance": 9,
            "tiers": [{"tier_name": "Iron", "tier_key": "iron-10", "identity_unique": True, "threshold": 10, "status": "locked"}],
        })])
        current = snapshot([row("0001", loyalty_profile={
            "status": "observed", "cycle_identity_available": True,
            "cycle_key": "loyalty-program:2026-12-26",
            "lp_balance_status": "observed", "lp_balance": 14,
            "tiers": [{"tier_name": "Iron", "tier_key": "iron-10", "identity_unique": True, "threshold": 10, "status": "delivered"}],
        })], timestamp="2026-12-08T19:00:00", run_id="104")
        result = compare_report_activity_snapshots(current, previous)
        self.assertTrue(any(item["category"] == "Loyalty" and item["current"] == "manual_claimed"
                            for item in result["reward_changes"]))
        self.assertTrue(any(item["label"] == "Loyalty Points" and item["delta"] == 5
                            for item in result["balance_changes"]))

    def test_ambiguous_loyalty_tier_never_becomes_manual_from_lp_or_status_transition(self):
        for old_status, new_status, old_lp, new_lp in (
            ("locked", "delivered", 90, 110),
            ("claimable", "delivered", 110, 110),
        ):
            previous = snapshot([row("0001", loyalty_profile={
                "status": "observed", "cycle_identity_available": True,
                "cycle_key": "loyalty-program:2026-12-26",
                "lp_balance_status": "observed", "lp_balance": old_lp,
                "tiers": [{
                    "tier_name": "Silver", "tier_key": "silver-100",
                    "identity_unique": False, "threshold": 100, "status": old_status,
                }],
            })])
            current = snapshot([row("0001", loyalty_profile={
                "status": "observed", "cycle_identity_available": True,
                "cycle_key": "loyalty-program:2026-12-26",
                "lp_balance_status": "observed", "lp_balance": new_lp,
                "tiers": [{
                    "tier_name": "Silver", "tier_key": "silver-100",
                    "identity_unique": False, "threshold": 100, "status": new_status,
                }],
            })], timestamp="2026-12-08T19:00:00", run_id="104")
            changes = compare_report_activity_snapshots(current, previous)["reward_changes"]
            self.assertFalse(any(
                item["category"] == "Loyalty" and item["current"] == "manual_claimed"
                for item in changes
            ))

    def test_loyalty_cycle_change_is_not_compared(self):
        previous = snapshot([row("0001")])
        current = snapshot([row("0001", loyalty_profile={
            "status": "observed", "cycle_identity_available": True,
            "cycle_key": "loyalty-program:2027-01-26",
            "lp_balance_status": "observed", "lp_balance": 0,
            "tiers": [{"tier_name": "Iron", "threshold": 10, "status": "locked"}],
        })], timestamp="2026-12-08T19:00:00", run_id="105")
        result = compare_report_activity_snapshots(current, previous)
        self.assertFalse(any(item["category"] == "Loyalty" for item in result["reward_changes"]))
        self.assertFalse(any(item["label"] == "Loyalty Points" for item in result["balance_changes"]))

    def test_only_fresh_grenade_and_observed_wallet_readings_are_compared(self):
        previous = snapshot([row("0001")])
        current = snapshot([row("0001", progression={
            "state": "checked_no_reward", "pending_inspection": False,
            "grenades": {"available": True, "count": 29, "status": "pass", "freshness": "Fresh · captured in this run"},
        }, snowflake_balance={"state": "observed", "count": 8})],
            timestamp="2026-12-08T19:00:00", run_id="106")
        result = compare_report_activity_snapshots(current, previous)
        deltas = {item["label"]: item["delta"] for item in result["balance_changes"]}
        self.assertEqual(deltas["Grenades"], 5)
        self.assertEqual(deltas["Snowflakes"], 3)

        carried = snapshot([row("0001", progression={
            "state": "checked_no_reward", "pending_inspection": False,
            "grenades": {"available": True, "count": 99, "status": "pass", "freshness": "Carried forward"},
        }, snowflake_balance={"state": "unavailable", "count": None})],
            timestamp="2026-12-08T20:00:00", run_id="107")
        self.assertEqual(compare_report_activity_snapshots(carried, previous)["balance_changes"], [])

    def test_progression_pending_only_closes_after_observed_inspection(self):
        previous = snapshot([row("0001", progression={
            "state": "pending", "pending_inspection": True, "attention_required": True,
            "grenades": {"available": True, "count": 24, "status": "pass", "freshness": "Fresh"},
        })])
        skipped = snapshot([row("0001", progression={
            "state": "not_checked", "pending_inspection": False, "attention_required": False,
        })], timestamp="2026-12-08T19:00:00", run_id="108")
        self.assertEqual(compare_report_activity_snapshots(skipped, previous)["reward_changes"], [])

        inspected = snapshot([row("0001", progression={
            "state": "checked_no_reward", "pending_inspection": False, "attention_required": False,
            "grenades": {"available": True, "count": 24, "status": "pass", "freshness": "Fresh"},
        })], timestamp="2026-12-08T20:00:00", run_id="109")
        result = compare_report_activity_snapshots(inspected, previous)
        self.assertEqual(result["reward_changes"][0]["previous"], "pending")
        self.assertEqual(result["reward_changes"][0]["current"], "no longer outstanding")

    def test_snapshot_does_not_store_raw_player_ids_or_observation_timestamps(self):
        source = row("0ABC")
        source["player_id"] = "THIS-MUST-NOT-BE-STORED"
        source["snowflake_balance"]["observed_at"] = "2026-12-08T18:00:00"
        result = snapshot([source])
        encoded = repr(result)
        self.assertNotIn("THIS-MUST-NOT-BE-STORED", encoded)
        self.assertNotIn("observed_at", encoded)
        self.assertIn("0ABC", encoded)

    def test_roster_mismatch_fails_closed(self):
        previous = snapshot([row("0001")])
        current = snapshot([row("0002")], timestamp="2026-12-08T19:00:00", run_id="110")
        result = compare_report_activity_snapshots(current, previous)
        self.assertEqual(result["status"], "baseline_pending")
        self.assertNotIn("reward_changes", result)

    def test_persisted_baseline_does_not_retain_account_display_names(self):
        current = snapshot([row("0ABC")])
        persisted = build_report_activity_baseline(current)
        account = persisted["accounts"]["0ABC"]
        self.assertNotIn("account", account)
        self.assertNotIn("Player 0ABC", repr(persisted))
        self.assertEqual(set(account), {
            "rewards", "balances", "promotion_scan_completed",
            "event_scan_completed", "progression_observed", "loyalty_cycle_key",
        })

    def test_daily_store_unknown_or_missing_observations_are_not_resolutions(self):
        previous = snapshot([row("0001")])
        not_checked = snapshot([row(
            "0001",
            daily={"state": "not_checked"},
            store={"item_states": [
                {"index": 1, "name": "Gold Daily", "state": "not_checked"},
                {"index": 2, "name": "Cash Daily", "state": "not_checked"},
                {"index": 3, "name": "Luckyloon Daily", "state": "not_checked"},
            ]},
        )], timestamp="2026-12-08T19:00:00", run_id="111")
        unknown = snapshot([row(
            "0001",
            daily={"state": "unknown"},
            store={"item_states": [
                {"index": 1, "name": "Gold Daily", "state": "unknown"},
                {"index": 2, "name": "Cash Daily", "state": "unknown"},
                {"index": 3, "name": "Luckyloon Daily", "state": "unknown"},
            ]},
        )], timestamp="2026-12-08T20:00:00", run_id="112")
        for current in (not_checked, unknown):
            result = compare_report_activity_snapshots(current, previous)
            self.assertEqual(result["reward_changes"], [])

    def test_daily_store_observed_transitions_are_compared_by_stable_store_index(self):
        previous = snapshot([row(
            "0001",
            daily={"state": "available"},
            store={"item_states": [
                {"index": 1, "name": "Gold Daily", "state": "available"},
                {"index": 2, "name": "Cash Daily", "state": "claimed_by_bot_prior_cycle"},
                {"index": 3, "name": "Luckyloon Daily", "state": "claimed_by_bot_prior_cycle"},
            ]},
        )])
        current = snapshot([row(
            "0001",
            daily={"state": "claimed_by_bot"},
            store={"item_states": [
                {"index": 1, "name": "Gold Daily (renamed)", "state": "new_claim_confirmed"},
                {"index": 2, "name": "Cash Daily", "state": "claimed_by_bot_prior_cycle"},
                {"index": 3, "name": "Luckyloon Daily", "state": "claimed_by_bot_prior_cycle"},
            ]},
        )], timestamp="2026-12-08T19:00:00", run_id="113")
        changes = compare_report_activity_snapshots(current, previous)["reward_changes"]
        self.assertTrue(any(item["category"] == "Daily" for item in changes))
        store_change = next(item for item in changes if item["category"] == "Store")
        self.assertEqual(store_change["reward"], "Gold Daily (renamed)")
        self.assertEqual(store_change["previous"], "attention_needed")
        self.assertEqual(store_change["current"], "bot_confirmed")

    def test_event_rewards_match_on_stable_event_and_reward_ids(self):
        previous = snapshot([row(
            "0001",
            temporary_reward_scan_completed=True,
            temporary_rewards=[{
                "event_id": "event-2026", "reward_id": "reward-01",
                "event_name": "Winter Event", "reward_name": "Starter Pack",
                "status": "available",
            }],
        )])
        current = snapshot([row(
            "0001",
            temporary_reward_scan_completed=True,
            temporary_rewards=[{
                "event_id": "event-2026", "reward_id": "reward-01",
                "event_name": "Winter Campaign", "reward_name": "Welcome Pack",
                "status": "claimed_this_run",
            }],
        )], timestamp="2026-12-08T19:00:00", run_id="114")
        changes = compare_report_activity_snapshots(current, previous)["reward_changes"]
        event_change = next(item for item in changes if item["category"] == "Event Rewards")
        self.assertEqual(event_change["reward"], "Winter Campaign / Welcome Pack")
        self.assertEqual(event_change["previous"], "attention_needed")
        self.assertEqual(event_change["current"], "bot_confirmed")

    def test_backup_marks_only_newly_available_to_claimed_as_manual(self):
        previous = snapshot([row(
            "0001",
            daily={"state": "available"},
            promotion_details=["Daily Snowflake (claimable)"],
            loyalty_profile={
                "status": "observed", "cycle_identity_available": True,
                "cycle_key": "loyalty-program:2026-12-26",
                "lp_balance_status": "observed", "lp_balance": 9,
                "tiers": [{
                    "tier_key": "silver-100", "identity_unique": True,
                    "tier_name": "Silver", "threshold": 100, "status": "locked",
                }],
            },
        )])
        current = snapshot([row(
            "0001",
            daily={"state": "portal_claimed"},
            promotion_details=["Daily Snowflake (already claimed)"],
            loyalty_profile={
                "status": "observed", "cycle_identity_available": True,
                "cycle_key": "loyalty-program:2026-12-26",
                "lp_balance_status": "observed", "lp_balance": 110,
                "tiers": [{
                    "tier_key": "silver-100", "identity_unique": True,
                    "tier_name": "Silver", "threshold": 100, "status": "delivered",
                }],
            },
        )], timestamp="2026-12-08T19:00:00", run_id="120")
        changes = compare_report_activity_snapshots(current, previous)["reward_changes"]
        manual = [item for item in changes if item["current"] == "manual_claimed"]
        self.assertEqual({item["category"] for item in manual}, {"Daily", "Promotions", "Loyalty"})

    def test_backup_preserves_prior_bot_claim_and_does_not_reclassify_it_as_manual(self):
        previous = snapshot([row(
            "0001",
            loyalty_profile={
                "status": "observed", "cycle_identity_available": True,
                "cycle_key": "loyalty-program:2026-12-26",
                "lp_balance_status": "observed", "lp_balance": 110,
                "tiers": [{
                    "tier_key": "silver-100", "identity_unique": True,
                    "tier_name": "Silver", "threshold": 100, "status": "delivered",
                    "bot_confirmed": True,
                }],
            },
            temporary_reward_scan_completed=True,
            temporary_rewards=[{
                "event_id": "event-2026", "reward_id": "reward-01",
                "event_name": "Winter Event", "reward_name": "Reward",
                "status": "claimed_this_run", "cycle_key": "winter-2026",
            }],
        )])
        current = snapshot([row(
            "0001",
            loyalty_profile={
                "status": "observed", "cycle_identity_available": True,
                "cycle_key": "loyalty-program:2026-12-26",
                "lp_balance_status": "observed", "lp_balance": 110,
                "tiers": [{
                    "tier_key": "silver-100", "identity_unique": True,
                    "tier_name": "Silver", "threshold": 100, "status": "delivered",
                    "bot_confirmed": False,
                }],
            },
            temporary_reward_scan_completed=True,
            temporary_rewards=[{
                "event_id": "event-2026", "reward_id": "reward-01",
                "event_name": "Winter Event", "reward_name": "Reward",
                "status": "delivered", "cycle_key": "winter-2026",
            }],
        )], timestamp="2026-12-08T19:00:00", run_id="121")
        self.assertEqual(compare_report_activity_snapshots(current, previous)["reward_changes"], [])

    def test_renderer_groups_changes_and_escapes_account_values(self):
        comparison = {
            "status": "available",
            "baseline": {"run_label": "<Old Run>", "timestamp": "2026-12-08T18:00:00"},
            "accounts_compared": 37,
            "reward_changes": [{
                "account": "<script>alert(1)</script>", "suffix": "1234",
                "category": "Loyalty", "reward": "Iron",
                "previous": "locked", "current": "delivered",
            }],
            "balance_changes": [],
            "note": "Safe note",
        }
        html = render_report_activity_comparison(comparison)
        self.assertIn("&lt;Old Run&gt;", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("<script>", html)
        self.assertIn("Reward and balance changes", html)


    def test_renderer_labels_actor_unknown_portal_claims_clearly(self):
        comparison = {
            "status": "available",
            "baseline": {"run_label": "Primary Run", "timestamp": "2026-12-10T06:05:00"},
            "accounts_compared": 1,
            "reward_changes": [{
                "account": "Player",
                "suffix": "1234",
                "category": "Daily",
                "reward": "Daily Reward",
                "previous": "bot_confirmed",
                "current": "portal_claimed_actor_unknown",
            }, {
                "account": "Player",
                "suffix": "1234",
                "category": "Event Rewards",
                "reward": "New Year Reward",
                "previous": "available",
                "current": "portal_claimed",
            }],
            "balance_changes": [],
        }

        rendered = render_report_activity_comparison(comparison)

        self.assertIn("Already claimed before bot check · actor unknown", rendered)
        self.assertIn("Bot confirmed", rendered)
        self.assertIn("Player · …1234", rendered)


if __name__ == "__main__":
    unittest.main()
