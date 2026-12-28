import unittest

from progression_inspection_queue import (
    eligible_progression_inspection_ids,
    get_pending_progression_inspection,
    mark_progression_inspection_attempt,
    record_progression_inspection_result,
    release_progression_manual_attention_hold,
)


class ProgressionInspectionQueueTests(unittest.TestCase):
    def setUp(self):
        self.meta = {
            "claim_history": {
                "PLAYER0001": {"progression": {"last_claim": "2026-11-20", "status": "claimed"}}
            },
            "full_claim_coverage": {
                "PLAYER0001": {"reset_date": "2026-11-21", "status": "complete", "retry_required": False}
            },
        }

    def _deferred(self, **extra):
        return {
            "progression_deferred": True,
            "progression_unconfirmed": False,
            "progression_checked": False,
            "progression_claim_attempted": False,
            "progression_deferred_reason": (
                "popup/overlay safety guard blocked inspection; popup_context={\"private\":true}"
            ),
            **extra,
        }

    def test_deferred_inspection_is_separate_from_claim_history_and_coverage(self):
        history_before = self.meta["claim_history"]["PLAYER0001"]["progression"].copy()
        coverage_before = self.meta["full_claim_coverage"]["PLAYER0001"].copy()
        action = record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
            source_run_id="3894",
        )
        entry = get_pending_progression_inspection(self.meta, "PLAYER0001")
        self.assertEqual(action, "queued")
        self.assertEqual(entry["status"], "deferred")
        self.assertEqual(entry["first_source_run_id"], "3894")
        self.assertEqual(entry["attempted_slots"], ["Primary Run"])
        self.assertEqual(entry["total_attempts"], 1)
        self.assertIn("popup/overlay safety guard", entry["last_reason"])
        self.assertNotIn("popup_context", entry["last_reason"])
        self.assertEqual(self.meta["claim_history"]["PLAYER0001"]["progression"], history_before)
        self.assertEqual(self.meta["full_claim_coverage"]["PLAYER0001"], coverage_before)

    def test_read_or_unrelated_result_does_not_create_empty_queue(self):
        self.assertIsNone(get_pending_progression_inspection(self.meta, "PLAYER0001"))
        self.assertNotIn("progression_deferred_inspections", self.meta)
        action = record_progression_inspection_result(
            self.meta, "PLAYER0001",
            {"status": "Promotional Check Complete", "progression_checked": False},
            run_label="Promotional Check #1", now="2026-11-21T12:05:00+05:30",
        )
        self.assertIsNone(action)
        self.assertNotIn("progression_deferred_inspections", self.meta)

    def test_queue_result_is_a_copy(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        returned = get_pending_progression_inspection(self.meta, "PLAYER0001")
        returned["status"] = "resolved"
        self.assertEqual(
            get_pending_progression_inspection(self.meta, "PLAYER0001")["status"],
            "deferred",
        )

    def test_backup_slot_is_reserved_once_and_survives_other_slots(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        first = mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Promotional Check #1",
            reset_date="2026-11-21", now="2026-11-21T12:05:00+05:30",
        )
        self.assertIsNotNone(first)
        self.assertEqual(first["attempted_slots"], ["Primary Run", "Promotional Check #1"])
        self.assertIsNone(mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Promotional Check #1",
            reset_date="2026-11-21", now="2026-11-21T12:06:00+05:30",
        ))
        second = mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Promotional Check #2",
            reset_date="2026-11-21", now="2026-11-21T18:05:00+05:30",
        )
        self.assertIsNotNone(second)
        self.assertEqual(
            second["attempted_slots"],
            ["Primary Run", "Promotional Check #1", "Promotional Check #2"],
        )

    def test_afternoon_and_evening_full_runs_can_reserve_queue_inspection_slots(self):
        for slot, time_text in (
            ("Afternoon Full Run #1", "2026-11-21T12:05:00+05:30"),
            ("Evening Full Run #2", "2026-11-21T18:05:00+05:30"),
        ):
            with self.subTest(slot=slot):
                self.meta = {
                    "claim_history": {
                        "PLAYER0001": {"progression": {"last_claim": "2026-11-20", "status": "claimed"}}
                    }
                }
                record_progression_inspection_result(
                    self.meta, "PLAYER0001", self._deferred(),
                    run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
                    source_run_id="3894", reset_date="2026-11-21",
                )
                eligible = eligible_progression_inspection_ids(
                    self.meta, ["PLAYER0001"], reset_date="2026-11-21",
                    slot_label=slot, source_run_id="3894",
                )
                self.assertEqual(eligible, ["PLAYER0001"])
                reserved = mark_progression_inspection_attempt(
                    self.meta, "PLAYER0001", slot_label=slot,
                    reset_date="2026-11-21", now=time_text,
                )
                self.assertIsNotNone(reserved)
                self.assertEqual(reserved["attempted_slots"], ["Primary Run", slot])
                self.assertEqual(
                    eligible_progression_inspection_ids(
                        self.meta, ["PLAYER0001"], reset_date="2026-11-21",
                        slot_label=slot, source_run_id="3894",
                    ),
                    [],
                )

    def test_primary_and_manual_full_runs_can_reserve_a_distinct_queue_slot(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        primary = mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Primary Run",
            reset_date="2026-11-21", now="2026-11-21T06:00:00+05:30",
        )
        manual = mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Manual Run",
            reset_date="2026-11-21", now="2026-11-21T14:00:00+05:30",
        )
        duplicate_primary = mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Primary Run",
            reset_date="2026-11-21", now="2026-11-21T14:05:00+05:30",
        )
        self.assertIsNone(primary)  # The source Primary Run already spent this slot.
        self.assertIsNotNone(manual)
        self.assertIsNone(duplicate_primary)
        self.assertEqual(
            manual["attempted_slots"],
            ["Primary Run", "Manual Run"],
        )

    def test_manual_progression_slot_is_available_without_reusing_immediate_slot(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-22T05:52:00+05:30",
            source_run_id="3899", reset_date="2026-11-22",
        )
        mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Immediate Progression Recovery",
            reset_date="2026-11-22", now="2026-11-22T07:30:00+05:30",
        )
        eligible = eligible_progression_inspection_ids(
            self.meta, ["PLAYER0001"], reset_date="2026-11-22",
            slot_label="Manual Run", source_run_id="3899",
        )
        self.assertEqual(eligible, ["PLAYER0001"])
        mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Manual Run",
            reset_date="2026-11-22", now="2026-11-22T07:45:00+05:30",
        )
        self.assertEqual(
            eligible_progression_inspection_ids(
                self.meta, ["PLAYER0001"], reset_date="2026-11-22",
                slot_label="Manual Run", source_run_id="3899",
            ),
            [],
        )

    def test_attempt_cap_is_four_distinct_slots_per_reset(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        for slot in ("Promotional Check #1", "Promotional Check #2", "Promotional Check #3"):
            self.assertIsNotNone(mark_progression_inspection_attempt(
                self.meta, "PLAYER0001", slot_label=slot,
                reset_date="2026-11-21", now="2026-11-21T18:05:00+05:30",
            ))
        self.assertEqual(
            get_pending_progression_inspection(self.meta, "PLAYER0001")["attempted_slots"],
            ["Primary Run", "Promotional Check #1", "Promotional Check #2", "Promotional Check #3"],
        )
        self.assertIsNone(mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Promotional Check #4",
            reset_date="2026-11-21", now="2026-11-21T19:00:00+05:30",
        ))

    def test_repeated_identical_outcomes_increment_without_hard_hold(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
            source_run_id="3894", reset_date="2026-11-21",
        )
        entry = get_pending_progression_inspection(self.meta, "PLAYER0001")
        self.assertEqual(entry["last_outcome_category"], "overlay_blocked")
        self.assertEqual(entry["same_outcome_count"], 1)
        self.assertFalse(entry["manual_attention_required"])

        for slot, moment, expected in (
            ("Promotional Check #1", "2026-11-21T12:05:00+05:30", 2),
            ("Promotional Check #2", "2026-11-21T18:05:00+05:30", 3),
        ):
            mark_progression_inspection_attempt(
                self.meta, "PLAYER0001", slot_label=slot,
                reset_date="2026-11-21", now=moment,
            )
            record_progression_inspection_result(
                self.meta, "PLAYER0001",
                self._deferred(progression_reinspection_attempted=True),
                run_label=slot, now=moment,
                source_run_id=str(expected + 4000), reset_date="2026-11-21",
            )
            entry = get_pending_progression_inspection(self.meta, "PLAYER0001")
            self.assertEqual(entry["same_outcome_count"], expected)
        self.assertFalse(entry["manual_attention_required"])
        self.assertNotIn("manual_attention_since", entry)
        self.assertNotIn("manual_attention_reason", entry)
        self.assertEqual(entry["status"], "deferred")
        self.assertEqual(
            eligible_progression_inspection_ids(
                self.meta, ["PLAYER0001"], reset_date="2026-11-21",
                slot_label="Promotional Check #3", source_run_id="4003",
            ),
            ["PLAYER0001"],
        )

    def test_same_blocker_repeat_counter_survives_daily_slot_reset(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
            source_run_id="3894", reset_date="2026-11-21",
        )
        before = get_pending_progression_inspection(self.meta, "PLAYER0001")
        self.assertEqual(before["same_outcome_count"], 1)

        attempt = mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Primary Run",
            reset_date="2026-11-22", now="2026-11-22T05:40:00+05:30",
        )
        self.assertEqual(attempt["attempted_slots"], ["Primary Run"])
        record_progression_inspection_result(
            self.meta, "PLAYER0001",
            self._deferred(progression_reinspection_attempted=True),
            run_label="Primary Run", now="2026-11-22T05:52:00+05:30",
            source_run_id="3900", reset_date="2026-11-22",
        )
        after = get_pending_progression_inspection(self.meta, "PLAYER0001")
        self.assertEqual(after["same_outcome_count"], 2)
        self.assertFalse(after["manual_attention_required"])
        self.assertEqual(after["attempted_slots"], ["Primary Run"])

    def test_changed_outcome_resets_consecutive_repeat_counter(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Promotional Check #1",
            reset_date="2026-11-21", now="2026-11-21T12:05:00+05:30",
        )
        login_failure = {
            "status": "Login Failed",
            "progression_reinspection_attempted": True,
            "progression_checked": False,
            "progression_deferred": False,
            "progression_unconfirmed": False,
        }
        record_progression_inspection_result(
            self.meta, "PLAYER0001", login_failure,
            run_label="Promotional Check #1", now="2026-11-21T12:05:00+05:30",
            source_run_id="4001", reset_date="2026-11-21",
        )
        entry = get_pending_progression_inspection(self.meta, "PLAYER0001")
        self.assertEqual(entry["last_outcome_category"], "login_failed")
        self.assertEqual(entry["same_outcome_count"], 1)
        self.assertEqual(entry["last_reason"], "Login failed before the reserved Progression inspection; no PP page was inspected and no claim click was attempted.")
        self.assertFalse(entry["manual_attention_required"])

    def test_legacy_recoverable_hold_allows_retry_and_clears_after_fresh_result(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        entry = self.meta["progression_deferred_inspections"]["PLAYER0001"]
        entry["manual_attention_required"] = True
        entry["manual_attention_since"] = "2026-11-21T18:05:00+05:30"
        entry["manual_attention_reason"] = "owner review required after repeated overlay failures"

        mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Promotional Check #1",
            reset_date="2026-11-21", now="2026-11-21T18:05:00+05:30",
        )
        login_failure = {
            "status": "Login Failed",
            "progression_reinspection_attempted": True,
            "progression_checked": False,
            "progression_deferred": False,
            "progression_unconfirmed": False,
        }
        record_progression_inspection_result(
            self.meta, "PLAYER0001", login_failure,
            run_label="Promotional Check #1", now="2026-11-21T18:06:00+05:30",
            source_run_id="4001", reset_date="2026-11-21",
        )

        held = get_pending_progression_inspection(self.meta, "PLAYER0001")
        self.assertFalse(held["manual_attention_required"])
        self.assertNotIn("manual_attention_since", held)
        self.assertNotIn("manual_attention_reason", held)
        self.assertEqual(held["last_outcome_category"], "login_failed")
        self.assertEqual(held["same_outcome_count"], 1)
        self.assertEqual(held["attempt_reset_date"], "2026-11-21")
        self.assertIn("Primary Run", held["attempted_slots"])

    def test_legacy_recoverable_hold_does_not_block_next_reset_reservation(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
            source_run_id="3894", reset_date="2026-11-21",
        )
        entry = self.meta["progression_deferred_inspections"]["PLAYER0001"]
        entry["manual_attention_required"] = True
        entry["manual_attention_since"] = "2026-11-21T18:05:00+05:30"
        entry["manual_attention_reason"] = "owner review required"
        before_slots = list(entry["attempted_slots"])
        before_reset = entry["attempt_reset_date"]

        self.assertEqual(
            eligible_progression_inspection_ids(
                self.meta, ["PLAYER0001"], reset_date="2026-11-22",
                slot_label="Primary Run", source_run_id="3894",
            ),
            [],
        )
        attempt = mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Primary Run",
            reset_date="2026-11-22", now="2026-11-22T05:40:00+05:30",
        )
        self.assertIsNotNone(attempt)
        # The legacy flag is tolerated during the safe retry and cleared by
        # the fresh inspection result, not before the observation completes.
        self.assertTrue(attempt["manual_attention_required"])
        self.assertEqual(attempt["attempted_slots"], ["Primary Run"])
        self.assertEqual(attempt["attempt_reset_date"], "2026-11-22")
        self.assertEqual(before_slots, ["Primary Run"])
        self.assertEqual(before_reset, "2026-11-21")
        record_progression_inspection_result(
            self.meta, "PLAYER0001",
            self._deferred(progression_reinspection_attempted=True),
            run_label="Primary Run", now="2026-11-22T05:41:00+05:30",
            source_run_id="4002", reset_date="2026-11-22",
        )
        refreshed = get_pending_progression_inspection(self.meta, "PLAYER0001")
        self.assertFalse(refreshed["manual_attention_required"])
        self.assertNotIn("manual_attention_since", refreshed)

    def test_legacy_recoverable_hold_can_resolve_after_complete_inspection(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
            source_run_id="3894", reset_date="2026-11-21",
        )
        entry = self.meta["progression_deferred_inspections"]["PLAYER0001"]
        entry["manual_attention_required"] = True
        entry["manual_attention_since"] = "2026-11-21T18:05:00+05:30"
        entry["manual_attention_reason"] = "owner review required"

        action = record_progression_inspection_result(
            self.meta, "PLAYER0001",
            {
                "progression_checked": True,
                "progression_deferred": False,
                "progression_unconfirmed": False,
                "progression": 0,
                "progression_inspection_complete": True,
            },
            run_label="Promotional Check #2",
            now="2026-11-21T18:05:00+05:30",
            source_run_id="4002", reset_date="2026-11-21",
        )

        self.assertEqual(action, "resolved")
        self.assertIsNone(get_pending_progression_inspection(self.meta, "PLAYER0001"))
        archived = self.meta["progression_deferred_inspection_history"][-1]
        self.assertFalse(archived["manual_attention_required"])
        self.assertNotIn("manual_attention_since", archived)
        self.assertEqual(archived["resolution"], "inspection_completed")

    def test_audited_manual_hold_release_requires_owner_and_reason(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        entry = self.meta["progression_deferred_inspections"]["PLAYER0001"]
        entry["manual_attention_required"] = True
        entry["manual_attention_since"] = "2026-11-21T18:05:00+05:30"
        entry["manual_attention_reason"] = "owner review required after repeated overlay failures"

        with self.assertRaises(PermissionError):
            release_progression_manual_attention_hold(
                self.meta, "PLAYER0001", actor="someone-else",
                reason="Reviewed and approved", now="2026-11-22T09:00:00+05:30",
            )
        with self.assertRaises(ValueError):
            release_progression_manual_attention_hold(
                self.meta, "PLAYER0001", actor="fr3ak2511",
                reason="  ", now="2026-11-22T09:00:00+05:30",
            )

        audit = release_progression_manual_attention_hold(
            self.meta, "PLAYER0001", actor="fr3ak2511",
            reason="Reviewed portal evidence; explicitly authorising one new inspection",
            now="2026-11-22T09:00:00+05:30",
        )
        released = get_pending_progression_inspection(self.meta, "PLAYER0001")
        self.assertFalse(released["manual_attention_required"])
        self.assertNotIn("manual_attention_since", released)
        self.assertEqual(released["manual_attention_last_release"], audit)
        self.assertEqual(audit["released_by"], "fr3ak2511")
        self.assertEqual(audit["released_at"], "2026-11-22T09:00:00+05:30")
        self.assertEqual(
            self.meta["progression_manual_attention_release_history"][-1],
            audit,
        )
        self.assertEqual(audit["previous_hold_reason"], "owner review required after repeated overlay failures")
        eligible = eligible_progression_inspection_ids(
            self.meta, ["PLAYER0001"], reset_date="2026-11-21",
            slot_label="Promotional Check #1",
        )
        self.assertEqual(eligible, ["PLAYER0001"])
        self.assertIsNotNone(mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Promotional Check #1",
            reset_date="2026-11-21", now="2026-11-22T09:01:00+05:30",
        ))

    def test_audited_manual_hold_release_fails_closed_for_missing_or_unheld_entry(self):
        with self.assertRaises(ValueError):
            release_progression_manual_attention_hold(
                self.meta, "MISSING", actor="fr3ak2511",
                reason="Reviewed", now="2026-11-22T09:00:00+05:30",
            )
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        with self.assertRaises(ValueError):
            release_progression_manual_attention_hold(
                self.meta, "PLAYER0001", actor="fr3ak2511",
                reason="Reviewed", now="2026-11-22T09:00:00+05:30",
            )

    def test_claim_unconfirmed_is_immediately_manual_attention_without_repeat(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        record_progression_inspection_result(
            self.meta, "PLAYER0001",
            {
                "progression_unconfirmed": True,
                "progression_unconfirmed_card_signature": "Milestone 62 | x20",
                "progression_deferred_reason": "Same-card Delivered confirmation missing",
                "progression_reinspection_attempted": True,
            },
            run_label="Promotional Check #1",
            now="2026-11-21T12:05:00+05:30",
        )
        entry = get_pending_progression_inspection(self.meta, "PLAYER0001")
        self.assertEqual(entry["last_outcome_category"], "claim_unconfirmed")
        self.assertEqual(entry["same_outcome_count"], 1)
        self.assertTrue(entry["manual_attention_required"])
        self.assertTrue(entry["requires_exact_target"])

    def test_attempt_slots_reset_on_new_daily_cycle_but_preserve_target(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        entry = mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Promotional Check #1",
            reset_date="2026-11-21", now="2026-11-21T12:05:00+05:30",
        )
        entry["target_card_signature"] = "Grenade reward 3"
        entry["requires_exact_target"] = True
        self.meta["progression_deferred_inspections"]["PLAYER0001"] = entry
        next_cycle = mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Promotional Check #1",
            reset_date="2026-11-22", now="2026-11-22T12:05:00+05:30",
        )
        self.assertEqual(next_cycle["attempted_slots"], ["Promotional Check #1"])
        self.assertEqual(next_cycle["target_card_signature"], "Grenade reward 3")
        self.assertTrue(next_cycle["requires_exact_target"])

    def test_unconfirmed_click_keeps_exact_target_for_next_slot(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        action = record_progression_inspection_result(
            self.meta, "PLAYER0001",
            {
                "progression_unconfirmed": True,
                "progression_unconfirmed_card_signature": "Grenade reward 3",
                "progression_deferred": False,
            },
            run_label="Promotional Check #1", now="2026-11-21T12:05:00+05:30",
        )
        entry = get_pending_progression_inspection(self.meta, "PLAYER0001")
        self.assertEqual(action, "retained")
        self.assertEqual(entry["status"], "claim_unconfirmed")
        self.assertEqual(entry["target_card_signature"], "Grenade reward 3")
        self.assertTrue(entry["requires_exact_target"])

    def test_missing_exact_target_remains_exact_only_and_must_not_fall_back(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(
                progression_unconfirmed=True,
                progression_unconfirmed_card_signature=None,
            ),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        entry = get_pending_progression_inspection(self.meta, "PLAYER0001")
        self.assertTrue(entry["requires_exact_target"])
        self.assertIsNone(entry["target_card_signature"])

    def test_unconfirmed_click_without_signature_requires_exact_target_and_fails_closed(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        action = record_progression_inspection_result(
            self.meta, "PLAYER0001",
            {"progression_deferred": False, "progression_unconfirmed": True,
             "progression_unconfirmed_card_signature": None},
            run_label="Promotional Check #1", now="2026-11-21T12:05:00+05:30",
        )
        entry = get_pending_progression_inspection(self.meta, "PLAYER0001")
        self.assertEqual(action, "retained")
        self.assertTrue(entry["requires_exact_target"])
        self.assertTrue(entry["manual_attention_required"])
        self.assertIsNone(entry["target_card_signature"])
        attempt = mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Promotional Check #2",
            reset_date="2026-11-21", now="2026-11-21T18:05:00+05:30",
        )
        self.assertIsNone(attempt)
        self.assertTrue(
            get_pending_progression_inspection(
                self.meta, "PLAYER0001"
            )["manual_attention_required"]
        )

    def test_unconfirmed_without_new_signature_preserves_older_exact_signature(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        record_progression_inspection_result(
            self.meta, "PLAYER0001",
            {"progression_unconfirmed": True,
             "progression_unconfirmed_card_signature": "Earlier exact card"},
            run_label="Promotional Check #1", now="2026-11-21T12:05:00+05:30",
        )
        record_progression_inspection_result(
            self.meta, "PLAYER0001",
            {"progression_unconfirmed": True,
             "progression_unconfirmed_card_signature": None},
            run_label="Promotional Check #2", now="2026-11-21T18:05:00+05:30",
        )
        entry = get_pending_progression_inspection(self.meta, "PLAYER0001")
        self.assertTrue(entry["requires_exact_target"])
        self.assertEqual(entry["target_card_signature"], "Earlier exact card")

    def test_successful_reinspection_archives_and_removes_queue_item(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
            source_run_id="3894",
        )
        action = record_progression_inspection_result(
            self.meta, "PLAYER0001",
            {"progression_checked": True, "progression_deferred": False,
             "progression_unconfirmed": False, "progression": 0,
             "progression_inspection_complete": True},
            run_label="Promotional Check #2", now="2026-11-21T18:05:00+05:30",
            source_run_id="4002",
        )
        self.assertEqual(action, "resolved")
        self.assertIsNone(get_pending_progression_inspection(self.meta, "PLAYER0001"))
        archived = self.meta["progression_deferred_inspection_history"][-1]
        self.assertEqual(archived["resolution"], "inspection_completed")
        self.assertEqual(archived["resolution_run_id"], "4002")

    def test_evidence_qualified_empty_captured_rail_archives_with_scoped_resolution(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
            source_run_id="3894",
        )
        action = record_progression_inspection_result(
            self.meta, "PLAYER0001",
            {
                "progression_checked": True,
                "progression_deferred": False,
                "progression_unconfirmed": False,
                "progression": 0,
                "progression_inspection_complete": True,
                "progression_inspection_resolution": "no_claimable_in_captured_rail",
                "progression_inspection_resolution_note": (
                    "Captured rail reached start and end; no Claimable or Unknown cards."
                ),
            },
            run_label="Promotional Check #1",
            now="2026-11-21T12:05:00+05:30",
            source_run_id="4001",
        )
        self.assertEqual(action, "resolved")
        archived = self.meta["progression_deferred_inspection_history"][-1]
        self.assertEqual(archived["resolution"], "no_claimable_in_captured_rail")
        self.assertEqual(archived["player_id"], "PLAYER0001")
        self.assertEqual(archived["player_id_last4"], "0001")
        self.assertIn("no Claimable or Unknown", archived["resolution_note"])

    def test_zero_claim_reinspection_without_completion_evidence_remains_pending(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
            source_run_id="3894",
        )
        action = record_progression_inspection_result(
            self.meta, "PLAYER0001",
            {"progression_checked": True, "progression_deferred": False,
             "progression_unconfirmed": False, "progression": 0},
            run_label="Immediate Progression Recovery",
            now="2026-11-21T06:05:00+05:30",
            source_run_id="4002",
        )
        self.assertEqual(action, "retained")
        self.assertIsNotNone(get_pending_progression_inspection(self.meta, "PLAYER0001"))
        self.assertEqual(self.meta.get("progression_deferred_inspection_history", []), [])

    def test_login_or_processing_failure_does_not_resolve_pending_inspection(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        action = record_progression_inspection_result(
            self.meta, "PLAYER0001",
            {"status": "Login Failed", "progression_checked": True,
             "progression_deferred": False, "progression_unconfirmed": False},
            run_label="Promotional Check #2", now="2026-11-21T18:05:00+05:30",
        )
        self.assertIsNone(action)
        self.assertIsNotNone(get_pending_progression_inspection(self.meta, "PLAYER0001"))
        self.assertEqual(self.meta.get("progression_deferred_inspection_history", []), [])

    def test_successful_claim_during_reinspection_archives_as_confirmed(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
        )
        record_progression_inspection_result(
            self.meta, "PLAYER0001",
            {"progression_checked": True, "progression_deferred": False,
             "progression_unconfirmed": False, "progression": 1},
            run_label="Promotional Check #2", now="2026-11-21T18:05:00+05:30",
        )
        self.assertEqual(
            self.meta["progression_deferred_inspection_history"][-1]["resolution"],
            "claim_confirmed",
        )

    def test_unserviced_queue_entry_is_not_rewritten_as_a_new_defer(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
            source_run_id="3894",
        )
        before = get_pending_progression_inspection(self.meta, "PLAYER0001")
        action = record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Promotional Check #2", now="2026-11-21T18:05:00+05:30",
            source_run_id="4002",
        )
        after = get_pending_progression_inspection(self.meta, "PLAYER0001")
        self.assertEqual(action, "retained")
        self.assertEqual(after["first_source_run_id"], "3894")
        self.assertEqual(after["last_source_run_id"], "3894")
        self.assertEqual(after["attempted_slots"], ["Primary Run"])
        self.assertEqual(after["total_attempts"], 1)
        self.assertEqual(after["last_attempt_slot"], "Primary Run")
        self.assertEqual(after["status"], before["status"])

    def test_repeated_defer_keeps_original_source_and_attempt_history(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
            source_run_id="3894",
        )
        mark_progression_inspection_attempt(
            self.meta, "PLAYER0001", slot_label="Promotional Check #1",
            reset_date="2026-11-21", now="2026-11-21T12:05:00+05:30",
        )
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(progression_reinspection_attempted=True),
            run_label="Promotional Check #1", now="2026-11-21T12:10:00+05:30",
            source_run_id="4001",
        )
        entry = get_pending_progression_inspection(self.meta, "PLAYER0001")
        self.assertEqual(entry["first_source_run_id"], "3894")
        self.assertEqual(entry["attempted_slots"], ["Primary Run", "Promotional Check #1"])
        self.assertEqual(entry["last_source_run_id"], "4001")


    def test_immediate_progression_slot_is_selectable_after_primary_and_reserved_once(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
            source_run_id="3894",
        )
        eligible = eligible_progression_inspection_ids(
            self.meta, ["UNKNOWN", "PLAYER0001", "PLAYER0001"],
            reset_date="2026-11-21",
            slot_label="Immediate Progression Recovery",
            source_run_id="3894",
        )
        self.assertEqual(eligible, ["PLAYER0001"])
        self.assertEqual(
            eligible_progression_inspection_ids(
                self.meta, ["PLAYER0001"],
                reset_date="2026-11-21",
                slot_label="Immediate Progression Recovery",
                source_run_id="WRONG-RUN",
            ),
            [],
        )
        attempt = mark_progression_inspection_attempt(
            self.meta, "PLAYER0001",
            slot_label="Immediate Progression Recovery",
            reset_date="2026-11-21",
            now="2026-11-21T06:05:00+05:30",
        )
        self.assertIsNotNone(attempt)
        self.assertEqual(
            attempt["attempted_slots"],
            ["Primary Run", "Immediate Progression Recovery"],
        )
        self.assertEqual(
            eligible_progression_inspection_ids(
                self.meta, ["PLAYER0001"],
                reset_date="2026-11-21",
                slot_label="Immediate Progression Recovery",
                source_run_id="3894",
            ),
            [],
        )

    def test_immediate_progression_slot_keeps_existing_four_attempt_cap(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001", self._deferred(),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
            source_run_id="3894",
        )
        for slot in (
            "Immediate Progression Recovery",
            "Promotional Check #1",
            "Promotional Check #2",
        ):
            self.assertIsNotNone(mark_progression_inspection_attempt(
                self.meta, "PLAYER0001", slot_label=slot,
                reset_date="2026-11-21", now="2026-11-21T12:05:00+05:30",
            ))
        self.assertEqual(
            eligible_progression_inspection_ids(
                self.meta, ["PLAYER0001"],
                reset_date="2026-11-21",
                slot_label="Promotional Check #3",
                source_run_id="3894",
            ),
            [],
        )

    def test_immediate_queue_selector_rejects_stale_reset_and_missing_exact_identity(self):
        record_progression_inspection_result(
            self.meta, "PLAYER0001",
            self._deferred(
                progression_unconfirmed=True,
                progression_unconfirmed_card_signature=None,
            ),
            run_label="Primary Run", now="2026-11-21T05:52:00+05:30",
            source_run_id="3894",
        )
        self.assertEqual(
            eligible_progression_inspection_ids(
                self.meta, ["PLAYER0001"],
                reset_date="2026-11-21",
                slot_label="Immediate Progression Recovery",
                source_run_id="3894",
            ),
            [],
        )
        self.assertEqual(
            eligible_progression_inspection_ids(
                self.meta, ["PLAYER0001"],
                reset_date="2026-11-22",
                slot_label="Immediate Progression Recovery",
                source_run_id="3894",
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
