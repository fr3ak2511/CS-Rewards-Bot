import hashlib
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from report_activity_comparison import render_report_activity_comparison
from unittest.mock import patch

from reporting_email_streams import (
    _account_key,
    _backup_activity_delta,
    _grenade_health_html,
    _pp_loyalty_snapshot,
    _render_pp_cell,
    _temporary_reward_changes,
    _temporary_snapshot,
    dispatch_reporting_emails,
    is_morning_primary_run,
    is_reportable_run,
    merge_reporting_state,
    prepare_reporting_streams,
    render_command_centre_email,
    render_pp_loyalty_email,
    render_recovery_outcomes_email,
    render_temporary_rewards_email,
)


def account_key(pid):
    return _account_key(pid)


def emit_ci_email_previews(sent):
    """Expose synthetic rendered HTML in CI logs for release acceptance review."""
    if os.getenv("GITHUB_ACTIONS", "").casefold() != "true":
        return
    for body, subject, metadata in sent:
        artifact = metadata.get("artifact_name", "email")
        print(
            f"\nCS_REPORT_PREVIEW_BEGIN {artifact}\n"
            f"SUBJECT: {subject}\n{body}\n"
            f"CS_REPORT_PREVIEW_END {artifact}\n"
        )


def roster(*ids):
    return [{"player_id": pid, "has_loyalty": True} for pid in ids]


def activity(
    *,
    daily_state="claimed_by_bot",
    store_state="new_claim_confirmed",
    pp_state="checked_no_reward",
    lp_balance=100,
    pp_observed="2026-12-09T06:00:00",
    lp_observed="2026-12-09T06:00:00",
    lp_ends_in_text="4 days",
    promo=None,
):
    return {
        "display_name": "Player",
        "account_status": "Success",
        "attention_classification": "No Action",
        "daily": {
            "state": daily_state,
            "label": daily_state,
            "detail": "Daily detail",
        },
        "store": {
            "item_states": [{
                "index": 1,
                "name": "Gold Daily",
                "state": store_state,
                "portal_state": "claimed",
            }]
        },
        "progression": {
            "state": pp_state,
            "label": pp_state,
            "detail": "Progression detail",
            "inspection_attempts": 1,
            "slots_used": 1,
            "same_outcome_count": 1,
            "manual_attention_required": False,
            "grenades": {
                "available": True,
                "count": 157,
                "minimum": 27,
                "milestone": 186,
                "remaining": 29,
                "status": "pass",
                "freshness": "Fresh · captured in this run",
                "observed_date": pp_observed[:10],
            },
        },
        "loyalty": "Checked · no claim confirmed",
        "loyalty_profile": {
            "status": "observed",
            "lp_balance_status": "observed",
            "lp_balance": lp_balance,
            "current_level": "Platinum",
            "next_level_threshold": 340,
            "program_title": "Loyalty Program",
            "ends_in_text": lp_ends_in_text,
            "observed_at": lp_observed,
            "tiers": [{"tier_name": "Platinum", "threshold": 240, "status": "delivered"}],
        },
        "promotions": "Scanned",
        "promotion_details": [],
        "promotion_observation_count": 0,
        "temporary_rewards": [],
        "temporary_reward_scan_completed": False,
        "temporary_event_context": {},
        "snowflake_balance": {"state": "observed", "count": 6, "observed_at": lp_observed},
    }


def raw_result(pid, *, promo=None, events=None, mode="full_claim", standard_checked=True):
    return {
        "pid": pid,
        "display_name": f"Name-{pid}",
        "processing_mode": mode,
        "status": "Success",
        "standard_rewards_checked": standard_checked,
        "promotion_scan_completed": promo is not None,
        "promotion_summary_observations": [promo] if promo else [],
        "event_rewards": events or [],
    }


def merge(
    *,
    ids=("A1234", "B5678"),
    results=None,
    activity_records=None,
    previous=None,
    reset_date="2026-12-09",
    run_id="100",
    run_label="Primary Run",
    audit=None,
):
    results = results or [raw_result(pid) for pid in ids]
    activity_records = activity_records or [activity() for _ in results]
    return merge_reporting_state(
        roster=roster(*ids),
        results=results,
        activity_records=activity_records,
        previous_state=previous,
        reset_date=reset_date,
        observed_at=f"{reset_date}T06:05:00",
        run_id=run_id,
        run_label=run_label,
        portal_claim_audit=audit,
    )


class ReportingEmailStreamsTests(unittest.TestCase):
    def test_only_named_run_types_send_and_generic_manual_is_suppressed(self):
        self.assertTrue(is_reportable_run("Primary Run", results=[{}]))
        self.assertFalse(is_reportable_run("Immediate Progression Recovery", results=[{}]))
        self.assertTrue(is_reportable_run("Immediate Progression Recovery", recovery_mode=True, results=[{}]))
        self.assertFalse(is_reportable_run("Manual Run", manual_progression_recovery=True, results=[{}]))
        self.assertTrue(is_reportable_run("Manual Run", manual_progression_recovery=True, recovery_mode=True, results=[{}]))
        self.assertTrue(is_reportable_run("Manual Run", manual_reporting_opt_in=True, results=[{}]))
        self.assertFalse(is_reportable_run("Manual Run", results=[{}]))
        self.assertFalse(is_reportable_run("Unknown Scheduled Run", results=[{}]))
        self.assertFalse(is_reportable_run("Promotional Check #1", results=[{}]))
        self.assertFalse(is_reportable_run("Backup Run #1", results=[{}]))
        self.assertFalse(is_reportable_run("Afternoon Full Run #2", results=[{}]))
        self.assertFalse(is_reportable_run("Primary Run", results=[]))
        self.assertFalse(is_reportable_run("Primary Run", results=[{}], diagnostic_only=True))
        self.assertFalse(is_reportable_run("Primary Run", results=[{}], claim_test_only=True))

    def test_morning_primary_only_controls_mobile_attachment(self):
        self.assertTrue(is_morning_primary_run("Primary Run"))
        self.assertFalse(is_morning_primary_run("Recovery Run"))
        self.assertFalse(is_morning_primary_run("Afternoon Full Run #1"))
        self.assertFalse(is_morning_primary_run("Primary Run", recovery_mode=True))

    def test_subset_recovery_preserves_all_roster_accounts_and_prior_observation(self):
        first = merge()
        original_b_daily_at = first["accounts"][account_key("B5678")]["daily"]["observed_at"]
        original_b_pp = first["accounts"][account_key("B5678")]["progression"]["state"]
        original_b_lp = first["accounts"][account_key("B5678")]["loyalty"]["profile"]["lp_balance"]

        subset = merge(
            previous=first,
            results=[raw_result("A1234", mode="progression_queue_only", standard_checked=False)],
            activity_records=[activity(daily_state="not_checked", store_state="not_checked", lp_balance=100)],
            run_id="101",
            run_label="Immediate Progression Recovery",
        )
        self.assertEqual(set(subset["configured_account_keys"]), {account_key("A1234"), account_key("B5678")})
        self.assertEqual(subset["accounts"][account_key("B5678")]["daily"]["observed_at"], original_b_daily_at)
        self.assertEqual(subset["accounts"][account_key("B5678")]["progression"]["state"], original_b_pp)
        self.assertEqual(subset["accounts"][account_key("B5678")]["loyalty"]["profile"]["lp_balance"], original_b_lp)
        self.assertEqual(subset["accounts"][account_key("A1234")]["daily"]["state"], "claimed_by_bot")

    def test_daily_reset_does_not_erase_progression_or_loyalty_but_marks_daily_prior_cycle(self):
        first = merge()
        second = merge(
            previous=first,
            ids=("A1234", "B5678"),
            results=[raw_result("A1234")],
            activity_records=[activity()],
            reset_date="2026-12-10",
            run_id="200",
            run_label="Primary Run",
        )
        b = second["accounts"][account_key("B5678")]
        self.assertEqual(b["progression"]["state"], "checked_no_reward")
        self.assertEqual(b["loyalty"]["profile"]["lp_balance"], 100)
        self.assertEqual(b["daily"]["reset_date"], "2026-12-09")
        html = render_command_centre_email(
            reporting_state=second,
            run_label="Primary Run",
            run_id="200",
            started_at="2026-12-10T05:35:00",
            finished_at="2026-12-10T06:05:00",
            counts={"claims_made": 1, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[],
            morning_primary=True,
        )
        self.assertNotIn("Last-known Grenades / accounts", html)
        self.assertNotIn("Last-known Grenades", html)

    def test_temporary_rewards_never_falls_back_to_unfiltered_promotion_results(self):
        paid = {
            "key": "paid-offer-1",
            "title": "Save 50% when you purchase",
            "status": "available",
            "button_text": "Buy now",
            "source": "portal_dom_store_promotion",
        }
        result = raw_result("A1234", promo=paid)
        result.pop("promotion_summary_observations", None)
        state = merge(
            ids=("A1234",),
            results=[result],
            activity_records=[activity()],
        )
        self.assertEqual(
            state["accounts"][account_key("A1234")]["promotions"]["items"],
            {},
        )

    def test_progression_inspection_does_not_refresh_an_unavailable_old_grenade_balance(self):
        first_activity = activity(pp_observed="2026-12-09T06:00:00")
        first_activity["progression"]["grenades"]["observed_at"] = "2026-12-09T06:00:00"
        first = merge(
            ids=("A1234",),
            results=[raw_result("A1234")],
            activity_records=[first_activity],
            run_id="100",
        )
        old_grenade_stamp = first["accounts"][account_key("A1234")]["progression"]["grenades"]["observed_at"]
        second_activity = activity(pp_observed="2026-12-09T07:00:00")
        second_activity["progression"]["grenades"] = {
            "available": False,
            "count": None,
            "reason": "balance_read_unavailable",
        }
        second = merge(
            ids=("A1234",),
            previous=first,
            results=[raw_result("A1234", mode="progression_queue_only", standard_checked=False)],
            activity_records=[second_activity],
            run_id="101",
            run_label="Immediate Progression Recovery",
        )
        pp = second["accounts"][account_key("A1234")]["progression"]
        self.assertEqual(pp["observed_run_id"], "101")
        self.assertEqual(pp["grenades"]["observed_at"], old_grenade_stamp)
        self.assertEqual(pp["grenades"]["observed_run_id"], "100")
        mail2_cell = _render_pp_cell(
            _pp_loyalty_snapshot(second)["accounts"][account_key("A1234")]["progression"],
            "101",
        )
        mail1_health = _grenade_health_html(second, "101")
        self.assertIn("🟡 STALE", mail2_cell)
        self.assertIn("historical only", mail2_cell)
        self.assertIn("Fresh readings 0/1", mail1_health)
        self.assertIn("🟡 1 not verified", mail1_health)
        self.assertNotIn("🟢 1 on track", mail1_health)
        self.assertNotIn("🔴 1 below minimum", mail1_health)

    def test_carried_forward_grenade_with_observed_date_is_not_refreshed(self):
        first = merge(
            ids=("A1234",), results=[raw_result("A1234")],
            activity_records=[activity()], run_id="100",
        )
        old = first["accounts"][account_key("A1234")]["progression"]["grenades"]
        old_stamp = old["observed_at"]
        second_activity = activity()
        second_activity["progression"]["state"] = "not_checked"
        second_activity["progression"]["grenades"] = {
            "available": True,
            "count": 999,
            "freshness": "Carried forward",
            "observed_date": "2026-12-10",
        }
        second = merge(
            ids=("A1234",), previous=first,
            results=[raw_result("A1234", mode="progression_queue_only", standard_checked=False)],
            activity_records=[second_activity], run_id="101",
        )
        current = second["accounts"][account_key("A1234")]["progression"]["grenades"]
        self.assertEqual(current["count"], old["count"])
        self.assertEqual(current["observed_at"], old_stamp)
        self.assertEqual(current["observed_run_id"], "100")

    def test_event_program_tiers_are_preserved_as_portal_reward_rows(self):
        event = {
            "program_id": "winter-event-2027",
            "name": "Winter Event",
            "status": "checked",
            "end_at": int(datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp()),
            "balance": 50,
            "next_threshold": 100,
            "tiers": [
                {"threshold": 100, "reward": ["Winter Chest"], "status": "available"},
                {"threshold": 200, "reward": ["Snowflake Bundle"], "status": "delivered"},
            ],
            "claims_this_run": [],
        }
        state = merge(
            ids=("A1234",),
            results=[raw_result("A1234", events=[event])],
            activity_records=[activity()],
        )
        tiers = state["accounts"][account_key("A1234")]["events"]["programs"]["winter-event-2027"]["tiers"]
        self.assertEqual(tiers["100"]["source"], "portal_event_rewards")
        self.assertEqual(tiers["100"]["observed_at"], "2026-12-09T06:05:00")
        prepared = prepare_reporting_streams(
            reporting_state=state,
            run_label="Primary Run",
            run_id="100",
            observed_at="2026-12-09T06:05:00",
        )
        message = next(
            item for item in prepared["messages"]
            if item.get("stream") == "temporary_rewards"
        )
        self.assertEqual(message["campaign_id"], "all-campaigns")
        self.assertIn("Winter Chest", message["html"])
        self.assertIn("Snowflake Bundle", message["html"])
        self.assertIn("Actor unknown", message["html"])

    def test_reporting_state_and_command_email_preserve_promotion_and_event_scan_freshness(self):
        event = {
            "program_id": "event-1",
            "name": "Winter Event",
            "status": "checked",
            "end_at": int(datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp()),
            "balance": 10,
            "tiers": [],
        }
        promo = {
            "key": "free-promo-1",
            "title": "Free Snowflake",
            "status": "available",
            "source": "portal_dom_store_promotion",
            "button_text": "Free",
        }
        state = merge(
            ids=("A1234",),
            results=[{
                **raw_result("A1234", promo=promo, events=[event]),
                "promotion_scan_completed": True,
            }],
            activity_records=[activity()],
        )
        body = render_command_centre_email(
            reporting_state=state,
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[],
            morning_primary=True,
        )
        self.assertIn("Rewards Run Report", body)
        self.assertNotIn("Store scan:", body)
        self.assertNotIn("Configured event scan:", body)
        carried = merge(
            ids=("A1234", "B5678"),
            previous=state,
            results=[raw_result("B5678")],
            activity_records=[activity()],
            run_id="101",
        )
        body = render_command_centre_email(
            reporting_state=carried,
            run_label="Immediate Progression Recovery",
            run_id="101",
            started_at="2026-12-09T07:00:00",
            finished_at="2026-12-09T07:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[],
            morning_primary=False,
        )
        self.assertIn("Rewards Run Report", body)
        self.assertNotIn("Store scan:", body)
        self.assertNotIn("Configured event scan:", body)

    def test_command_centre_marks_carried_forward_promotion_items_when_scan_is_newer(self):
        promo = {
            "key": "promo-stable-1",
            "title": "Daily Snowflake",
            "status": "available",
            "source": "portal_dom_store_promotion",
            "button_text": "Free",
        }
        initial = merge(
            ids=("A1234",),
            results=[raw_result("A1234", promo=promo)],
            activity_records=[activity()],
        )
        later_result = {
            **raw_result("A1234"),
            "promotion_scan_completed": True,
            "promotion_summary_observations": [],
        }
        carried = merge(
            ids=("A1234",),
            previous=initial,
            results=[later_result],
            activity_records=[activity()],
            run_id="101",
            run_label="Afternoon Full Run #1",
        )
        body = render_command_centre_email(
            reporting_state=carried,
            run_label="Afternoon Full Run #1",
            run_id="101",
            started_at="2026-12-09T06:10:00",
            finished_at="2026-12-09T06:15:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[],
            morning_primary=False,
        )
        self.assertIn("Rewards Run Report", body)
        self.assertNotIn("carried-forward item(s)", body)
        self.assertNotIn("latest carried observation", body)

    def test_email_one_is_a_dashboard_with_all_reconciled_reward_totals(self):
        state = merge(
            ids=("A1234",),
            results=[raw_result("A1234")],
            activity_records=[activity()],
        )
        body = render_command_centre_email(
            reporting_state=state,
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            counts={
                "claims_made": 21,
                "actual_failures": 0,
                "unconfirmed_claims": 0,
                "category_counts": {
                    "daily": 1, "store": 3, "progression": 4,
                    "loyalty": 5, "temporary": 8,
                },
            },
            outstanding_bot_followups=[],
            morning_primary=True,
        )
        for expected in (
            "🎮 Accounts Processed", "🎁 Daily", "🧰 Store", "💣 PP",
            "⭐ Loyalty", "👾 Temporary Events", "ARCADE REWARDS CENTER",
            "🏆 Rewards Run Report", "<strong>1/1</strong>", "<strong>1/3</strong>",
            "<strong>4</strong>", "<strong>5</strong>", "<strong>8</strong>",
        ):
            self.assertIn(expected, body)
        self.assertNotIn("<th>Gold Daily</th>", body)
        self.assertNotIn("All configured accounts ·", body)
        self.assertNotIn("Snowflake Wallet", body)
        self.assertIn("Started 09-12-2026 05:35:00 AM IST", body)
        self.assertIn("Completed 09-12-2026 06:05:00 AM IST", body)
        self.assertNotIn("2026-12-09T05:35:00", body)
        # Empty Mail 1 panels should use compact one-line statuses, not padded empty table rows.
        self.assertIn("<p class='empty-line'>No unresolved reward issues or retries. GG! 🏆</p>", body)
        self.assertIn("<p class='empty-line'>No evidence-backed newly eligible rewards were observed as Claimed without matching bot confirmation.</p>", body)
        self.assertNotIn("<td colspan='2' class='empty'>No unresolved reward issues or retries.", body)
        self.assertNotIn("<td colspan='4' class='empty'>No newly available rewards were manually Claimed since the previous run.", body)

    def test_mail1_groups_accounts_with_identical_bot_claim_reward_sets(self):
        first = activity(daily_state="claimed_by_bot", store_state="already_claimed")
        first["display_name"] = "Alpha"
        first["player_id_last4"] = "1234"
        first["daily"]["count"] = 1
        second = activity(daily_state="claimed_by_bot", store_state="already_claimed")
        second["display_name"] = "Bravo"
        second["player_id_last4"] = "5678"
        second["daily"]["count"] = 1
        state = merge(
            ids=("A1234", "B5678"),
            results=[raw_result("A1234"), raw_result("B5678")],
            activity_records=[first, second],
            run_id="100",
        )
        body = render_command_centre_email(
            reporting_state=state,
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            counts={"claims_made": 2, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[],
            morning_primary=True,
            activity_records=[first, second],
        )
        bot_panel = body.split('<h2 class="manual-head">🤖 Bot Claimed · ', 1)[1].split("</section>", 1)[0]
        self.assertEqual(bot_panel.count("<tr>"), 2)  # header + one identical-result group
        self.assertIn("Alpha", bot_panel)
        self.assertIn("…1234", bot_panel)
        self.assertIn("Bravo", bot_panel)
        self.assertIn("…5678", bot_panel)
        self.assertEqual(bot_panel.count("Daily Reward"), 1)

    def test_mail1_keeps_bot_claimed_issues_and_manual_lists_separate(self):
        previous_bot_activity = activity(daily_state="claimed_by_bot", store_state="available")
        previous_bot_activity["display_name"] = "Alice"
        previous_bot_activity["player_id_last4"] = "1234"
        previous_bot_activity["store"] = {
            "item_states": [
                {"index": 1, "name": "Gold Daily", "state": "available", "portal_state": "available"},
            ],
            "claimed_indices": [],
        }
        previous_issue_activity = activity(daily_state="available_not_claimed", store_state="available")
        previous_issue_activity["display_name"] = "Bob"
        previous_issue_activity["player_id_last4"] = "5678"
        previous = merge(
            ids=("A1234", "B5678"),
            results=[
                {**raw_result("A1234"), "display_name": "Alice"},
                {**raw_result("B5678"), "display_name": "Bob"},
            ],
            activity_records=[previous_bot_activity, previous_issue_activity],
            run_id="99",
            run_label="Primary Run",
        )

        bot_activity = activity(daily_state="claimed_by_bot", store_state="new_claim_confirmed")
        bot_activity["display_name"] = "Alice"
        bot_activity["player_id_last4"] = "1234"
        bot_activity["daily"]["count"] = 1
        bot_activity["store"] = {
            "item_states": [
                {"index": 1, "name": "Gold Daily", "state": "already_claimed", "portal_state": "claimed"},
                {"index": 2, "name": "Cash Daily", "state": "new_claim_confirmed", "portal_state": "claimed"},
            ],
            "claimed_indices": [2],
        }
        bot_activity["progression"]["count"] = 1
        bot_activity["progression"]["confirmed_cards"] = [{
            "cycle_key": "progression-cycle-1",
            "card_signature": "milestone-100-signature",
            "card_text": "Milestone 100\nReward: 100 Grenades",
        }]
        bot_activity["loyalty_claimed_this_run_count"] = 1
        bot_activity["loyalty_profile"]["confirmed_tiers_this_run"] = [{
            "cycle_key": "loyalty-cycle-1",
            "tier_key": "silver-100",
            "tier_name": "Silver",
            "threshold": 100,
            "verification": "delivered",
        }]
        bot_activity["reportable_promotion_observations"] = [{
            "key": "free-offer-1",
            "title": "Free Bonus Pack",
            "status": "claimed_this_run",
        }]
        linked_event_reward = {
            "event_id": "winter-event",
            "event_name": "Winter Event",
            "reward_id": "winter-chest",
            "reward_name": "Winter Chest",
            "status": "claimed_this_run",
        }
        bot_activity["temporary_rewards"] = [linked_event_reward]
        bot_activity["confirmed_event_rewards"] = [linked_event_reward]

        issue_activity = activity(daily_state="available_not_claimed", store_state="available")
        issue_activity["display_name"] = "Bob"
        issue_activity["player_id_last4"] = "5678"
        current_results = [
            {**raw_result("A1234"), "display_name": "Alice"},
            {**raw_result("B5678"), "display_name": "Bob"},
        ]
        current_state = merge(
            ids=("A1234", "B5678"),
            results=current_results,
            activity_records=[bot_activity, issue_activity],
            previous=previous,
            run_id="100",
            run_label="Primary Run",
        )
        body = render_command_centre_email(
            reporting_state=current_state,
            previous_reporting_state=previous,
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            counts={"claims_made": 6, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[{
                "display_name": "Retry Player",
                "player_id_last4": "9999",
                "targets": ["Daily Reward"],
                "reason": "Saved target remains unconfirmed",
            }],
            morning_primary=True,
            activity_records=[bot_activity, issue_activity],
        )

        self.assertIn("🤖 Bot Claimed · 6", body)
        self.assertIn("Daily Reward", body)
        self.assertIn("Cash Daily", body)
        self.assertIn("PP · Milestone 100", body)
        self.assertIn("Loyalty · Silver (100 LP)", body)
        self.assertIn("Temporary · Free Bonus Pack", body)
        self.assertIn("Winter Event · Winter Chest", body)
        self.assertIn("🚨 Issues / Retries ·", body)
        self.assertIn("Bob", body)
        self.assertIn("Saved target remains unconfirmed", body)
        self.assertIn("🕹️ Manual Claims · 1", body)
        bot_panel = body.split('<h2 class="manual-head">🤖 Bot Claimed · ', 1)[1].split("</section>", 1)[0]
        issues_panel = body.split('<h2 class="attention-head">🚨 Issues / Retries · ', 1)[1].split("</section>", 1)[0]
        manual_panel = body.split('<h2 class="manual-head">🕹️ Manual Claims · ', 1)[1].split("</section>", 1)[0]
        self.assertIn("no matching bot confirmation exists", manual_panel)
        self.assertNotIn("Gold Daily", bot_panel)
        self.assertIn("Cash Daily", bot_panel)
        self.assertIn("Saved target remains unconfirmed", issues_panel)
        self.assertIn("Gold Daily", manual_panel)
        emit_ci_email_previews([(
            body,
            "🎮 CS Hub | Test | Mail 1 Bot Claimed + Issues / Retries + Manual",
            {"artifact_name": "email_1_bot_claimed_issues_manual_acceptance"},
        )])

    def test_mail1_omits_aggregate_PP_and_Loyalty_claims_without_stable_identity(self):
        row = activity(daily_state="claimed_by_bot")
        row["display_name"] = "Unverified Player"
        row["player_id_last4"] = "2222"
        row["daily"]["count"] = 1
        row["progression"]["count"] = 2
        row["progression"]["confirmed_cards"] = [{
            "cycle_key": "progression-cycle-1",
            "card_signature": "",
            "card_text": "Milestone identity unavailable",
        }]
        row["loyalty_claimed_this_run_count"] = 1
        row["loyalty_profile"]["confirmed_tiers_this_run"] = [{
            "cycle_key": "loyalty-cycle-1",
            "tier_key": "",
            "tier_name": "Silver",
            "threshold": 100,
            "verification": "delivered",
        }]
        state = merge(
            ids=("A2222",),
            results=[{**raw_result("A2222"), "display_name": "Unverified Player"}],
            activity_records=[row],
            run_id="101",
            run_label="Primary Run",
        )
        body = render_command_centre_email(
            reporting_state=state,
            run_label="Primary Run",
            run_id="101",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            counts={"claims_made": 1, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[],
            morning_primary=True,
            activity_records=[row],
        )
        bot_panel = body.split('<h2 class="manual-head">🤖 Bot Claimed · ', 1)[1].split("</section>", 1)[0]
        issues_panel = body.split('<h2 class="attention-head">🚨 Issues / Retries · ', 1)[1].split("</section>", 1)[0]
        self.assertIn("🤖 Bot Claimed · 1", body)
        self.assertIn("Daily Reward", bot_panel)
        self.assertNotIn("PP ·", bot_panel)
        self.assertNotIn("Loyalty ·", bot_panel)
        self.assertIn("Progression", issues_panel)
        self.assertIn("stable card signature", issues_panel)
        self.assertIn("Loyalty", issues_panel)
        self.assertIn("stable tier identity", issues_panel)

    def test_claims_clear_badge_discloses_report_only_verification_gaps(self):
        state = merge(ids=("A1234",), results=[raw_result("A1234")], activity_records=[activity()])
        body = render_command_centre_email(
            reporting_state=state,
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[{
                "display_name": "Hidden Coverage Diagnostic",
                "player_id_last4": "1234",
                "targets": ["Loyalty nine-tier inventory"],
                "reason": "Nine-tier inventory not established",
                "report_only": True,
            }],
            morning_primary=True,
        )
        self.assertIn("🏆 CLAIMS CLEAR", body)
        self.assertIn("🔎 VERIFICATION OPEN", body)
        self.assertNotIn("RUN CLEARED", body)
        self.assertNotIn("Hidden Coverage Diagnostic", body)
        self.assertNotIn("Loyalty nine-tier inventory", body)
        emit_ci_email_previews([(
            body,
            "Mail 1 claim execution clear / verification open",
            {"artifact_name": "email_1_verification_status_acceptance"},
        )])


    def test_claims_clear_without_report_only_gap_hides_verification_badge(self):
        state = merge(ids=("A1234",), results=[raw_result("A1234")], activity_records=[activity()])
        body = render_command_centre_email(
            reporting_state=state,
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[],
            morning_primary=True,
        )
        self.assertIn("🏆 CLAIMS CLEAR", body)
        self.assertNotIn("🔎 VERIFICATION OPEN", body)
        self.assertNotIn("RUN CLEARED", body)


    def test_command_centre_excludes_report_only_gaps_but_keeps_real_retry_targets(self):
        state = merge(ids=("A1234",), results=[raw_result("A1234")], activity_records=[activity()])
        report_only = {
            "display_name": "Coverage Diagnostic",
            "player_id_last4": "1234",
            "targets": ["Loyalty nine-tier inventory"],
            "reason": "Complete inventory not established",
            "report_only": True,
        }
        operational = {
            "display_name": "Retry Player",
            "player_id_last4": "5678",
            "targets": ["Daily Reward"],
            "reason": "Saved target remains unconfirmed",
        }
        body = render_command_centre_email(
            reporting_state=state,
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[report_only, operational],
            morning_primary=True,
        )
        self.assertNotIn("Coverage Diagnostic", body)
        self.assertNotIn("Complete inventory not established", body)
        self.assertIn("Retry Player", body)
        self.assertIn("Saved target remains unconfirmed", body)
        self.assertIn("Issues / Retries · 1", body)

    def test_current_daily_store_manual_rows_require_prior_available_and_are_not_repeated(self):
        previous = merge(
            ids=("A1234", "B5678"),
            activity_records=[
                activity(daily_state="available_not_claimed", store_state="available"),
                activity(daily_state="claimed_by_bot", store_state="new_claim_confirmed"),
            ],
            reset_date="2026-12-09",
            run_id="99",
            run_label="Primary Run",
        )
        initial = merge(
            ids=("A1234", "B5678"),
            previous=previous,
            activity_records=[
                activity(daily_state="portal_claimed", store_state="already_claimed"),
                activity(daily_state="claimed_by_bot", store_state="new_claim_confirmed"),
            ],
            reset_date="2026-12-09",
            run_id="100",
            run_label="Primary Run",
        )
        body = render_command_centre_email(
            reporting_state=initial,
            previous_reporting_state=previous,
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            counts={"claims_made": 1, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[],
            morning_primary=True,
        )
        self.assertIn("🕹️ Manual Claims · 2", body)
        self.assertIn("…1234", body)
        self.assertIn("Daily Reward", body)
        self.assertIn("Gold Daily", body)
        self.assertIn("Available in the same reset cycle", body)
        self.assertNotIn("…5678", body)

        # A later subset run must not relist a carried-forward old observation.
        later = merge(
            ids=("A1234", "B5678"),
            previous=initial,
            results=[raw_result("B5678")],
            activity_records=[activity()],
            run_id="101",
            run_label="Recovery Run",
        )
        later_body = render_command_centre_email(
            reporting_state=later,
            run_label="Recovery Run",
            run_id="101",
            started_at="2026-12-09T07:00:00",
            finished_at="2026-12-09T07:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[],
            morning_primary=False,
        )
        self.assertIn("🕹️ Manual Claims · 0", later_body)
        manual_claims_section = later_body.split("🕹️ Manual Claims", 1)[1]
        self.assertNotIn("…1234", manual_claims_section)


    def test_same_daily_claim_is_not_relisted_as_manual_on_every_run(self):
        first = merge(
            ids=("A1234",),
            activity_records=[activity(daily_state="portal_claimed", store_state="already_claimed")],
            reset_date="2026-12-09", run_id="100",
        )
        second = merge(
            ids=("A1234",), previous=first,
            activity_records=[activity(daily_state="portal_claimed", store_state="already_claimed")],
            reset_date="2026-12-09", run_id="101",
        )
        body = render_command_centre_email(
            reporting_state=second, previous_reporting_state=first,
            run_label="Afternoon Full Run", run_id="101",
            started_at="2026-12-09T12:00:00", finished_at="2026-12-09T12:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[], morning_primary=False,
        )
        self.assertIn("🕹️ Manual Claims · 0", body)
        self.assertNotIn("Daily Reward", body)
        self.assertNotIn("Gold Daily", body)

    def test_first_observation_of_already_claimed_daily_rewards_is_not_assumed_manual(self):
        state = merge(
            ids=("A1234",),
            activity_records=[activity(daily_state="portal_claimed", store_state="already_claimed")],
            reset_date="2026-12-09", run_id="100",
        )
        body = render_command_centre_email(
            reporting_state=state, previous_reporting_state={},
            run_label="Primary Run", run_id="100",
            started_at="2026-12-09T05:35:00", finished_at="2026-12-09T06:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[], morning_primary=True,
        )
        self.assertIn("🕹️ Manual Claims · 0", body)
        self.assertNotIn("Name-A1234</td>", body)

    def test_daily_reset_allows_new_manual_claim_even_after_previous_cycle_bot_claim(self):
        previous = merge(
            ids=("A1234",),
            activity_records=[activity(daily_state="claimed_by_bot", store_state="new_claim_confirmed")],
            reset_date="2026-12-08", run_id="100",
        )
        current = merge(
            ids=("A1234",), previous=previous,
            activity_records=[activity(daily_state="portal_claimed", store_state="already_claimed")],
            reset_date="2026-12-09", run_id="101",
        )
        body = render_command_centre_email(
            reporting_state=current, previous_reporting_state=previous,
            run_label="Primary Run", run_id="101",
            started_at="2026-12-09T05:35:00", finished_at="2026-12-09T06:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[], morning_primary=True,
        )
        self.assertIn("🕹️ Manual Claims · 0", body)
        manual_panel = body.split('<h2 class="manual-head">🕹️ Manual Claims · ', 1)[1].split("</section>", 1)[0]
        self.assertNotIn("Daily Reward", manual_panel)
        self.assertNotIn("Gold Daily", manual_panel)

    def test_first_observed_daily_snowflake_portal_claim_is_not_assumed_manual(self):
        row = activity()
        row["temporary_rewards"] = [{
            "event_id": "new-year-2027", "event_name": "New Year 2027",
            "reward_id": "daily-snowflake", "reward_name": "Daily Snowflake",
            "status": "portal_claimed", "source": "portal_dom_store_promotion_owner_confirmed",
            "observed_at": "2026-12-13T05:50:00+05:30", "time_remaining": "24d 2h",
            "reward_quantity": 1, "reward_unit": "Snowflakes",
            "linkage_basis": "owner_confirmed_shared_claim_state_on_store_and_event_page",
        }]
        state = merge(
            ids=("A1234",), results=[raw_result("A1234")], activity_records=[row],
            reset_date="2026-12-13", run_id="100",
        )
        body = render_command_centre_email(
            reporting_state=state, previous_reporting_state={},
            run_label="Primary Run", run_id="100",
            started_at="2026-12-13T05:35:00", finished_at="2026-12-13T06:04:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[], morning_primary=True,
        )
        self.assertIn("🕹️ Manual Claims · 0", body)
        self.assertIn("<strong>1/1</strong>", body)

    def test_available_daily_and_store_rewards_are_attention_not_manual(self):
        state = merge(
            ids=("A1234",),
            activity_records=[activity(daily_state="available_not_claimed", store_state="available")],
            reset_date="2026-12-09", run_id="100",
        )
        body = render_command_centre_email(
            reporting_state=state, previous_reporting_state={},
            run_label="Primary Run", run_id="100",
            started_at="2026-12-09T05:35:00", finished_at="2026-12-09T06:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[], morning_primary=True,
        )
        self.assertIn("🚨 Issues / Retries · 2", body)
        self.assertIn("Daily Reward · still Available", body)
        self.assertIn("Gold Daily · still Available", body)
        self.assertIn("🕹️ Manual Claims · 0", body)

    def test_mail1_temporary_reward_coverage_flags_missing_and_unavailable_without_claim_inference(self):
        def linked_reward(status):
            row = activity()
            row["temporary_rewards"] = [{
                "event_id": "new-year-2027",
                "event_name": "New Year 2027",
                "reward_id": "daily-snowflake",
                "reward_name": "Daily Snowflake",
                "status": status,
                "source": "portal_dom_store_promotion_owner_confirmed",
                "observed_at": "2026-12-13T05:50:00+05:30",
                "time_remaining": "24d 2h",
                "reward_quantity": 1,
                "reward_unit": "Snowflakes",
                "linkage_basis": "owner_confirmed_shared_claim_state_on_store_and_event_page",
            }]
            row["temporary_event_context"] = {
                "status": "observed",
                "source": "portal_dom_navigation",
                "event_id": "new-year-2027",
                "event_name": "New Year 2027",
                "observed_at": "2026-12-13T05:50:00+05:30",
                "time_remaining": "24d 2h",
            }
            return row

        ids = ("BOT1234", "MAN5678", "MISS9999")
        state = merge(
            ids=ids,
            results=[raw_result(pid) for pid in ids],
            activity_records=[
                linked_reward("claimed_this_run"),
                linked_reward("unavailable"),
                activity(),
            ],
            reset_date="2026-12-13",
            run_id="4029",
            run_label="Primary Run",
        )
        body = render_command_centre_email(
            reporting_state=state,
            run_label="Primary Run",
            run_id="4029",
            started_at="2026-12-13T05:35:00",
            finished_at="2026-12-13T06:04:00",
            counts={
                "claims_made": 1, "actual_failures": 0, "unconfirmed_claims": 0,
                "category_counts": {"temporary": 1},
            },
            outstanding_bot_followups=[],
            morning_primary=True,
        )
        self.assertIn("👾 Temporary Events", body)
        self.assertIn("<strong>1/3</strong>", body)
        self.assertIn("🚨 Issues / Retries · 2", body)
        self.assertIn("Name-…9999", body)
        self.assertIn("New Year 2027 · Daily Snowflake", body)
        self.assertIn("no current-run portal reward observation", body)
        self.assertIn("portal status &#x27;unavailable&#x27; does not establish a claim", body)
        self.assertIn("🕹️ Manual Claims · 0", body)
        self.assertNotIn("Name-BOT1234</td>", body)




    def test_mail1_primary_roster_shows_exact_35_of_38_temporary_coverage(self):
        ids = tuple(f"PLAYER{i:04d}" for i in range(1, 39))

        def current_snowflake():
            row = activity()
            row["temporary_rewards"] = [{
                "event_id": "new-year-2027",
                "event_name": "New Year 2027",
                "reward_id": "daily-snowflake",
                "reward_name": "Daily Snowflake",
                "status": "claimed_this_run",
                "source": "portal_dom_store_promotion_owner_confirmed",
                "observed_at": "2026-12-13T05:50:00+05:30",
                "time_remaining": "24d 2h",
                "reward_quantity": 1,
                "reward_unit": "Snowflakes",
                "linkage_basis": "owner_confirmed_shared_claim_state_on_store_and_event_page",
            }]
            row["temporary_event_context"] = {
                "status": "observed",
                "source": "portal_dom_navigation",
                "event_id": "new-year-2027",
                "event_name": "New Year 2027",
                "observed_at": "2026-12-13T05:50:00+05:30",
                "time_remaining": "24d 2h",
            }
            return row

        results = [raw_result(pid) for pid in ids]
        activities = [current_snowflake() for _ in range(35)] + [activity(), activity(), activity()]
        state = merge(
            ids=ids,
            results=results,
            activity_records=activities,
            reset_date="2026-12-13",
            run_id="4029",
            run_label="Primary Run",
        )
        body = render_command_centre_email(
            reporting_state=state,
            run_label="Primary Run",
            run_id="4029",
            started_at="2026-12-13T05:35:00",
            finished_at="2026-12-13T06:04:00",
            counts={
                "claims_made": 35,
                "actual_failures": 0,
                "unconfirmed_claims": 0,
                "category_counts": {"temporary": 35},
            },
            outstanding_bot_followups=[],
            morning_primary=True,
        )

        self.assertIn("👾 Temporary Events", body)
        self.assertIn("<strong>35/38</strong>", body)
        self.assertIn("🚨 Issues / Retries · 3", body)
        self.assertIn("…0036", body)
        self.assertIn("…0037", body)
        self.assertIn("…0038", body)
        self.assertIn("no current-run portal reward observation", body)
        self.assertIn("🕹️ Manual Claims · 0", body)
        self.assertNotIn("Portal already Claimed / unavailable", body)
        emit_ci_email_previews([(
            body,
            "🎮 CS Hub | Test | Primary Mail 1 exact 35/38 Temporary Rewards coverage",
            {"artifact_name": "email_1_35_of_38_temporary_reward_coverage"},
        )])


    def test_promotion_manual_claim_requires_same_cycle_or_explicit_daily_reset(self):
        def render_transition(previous_promotion, current_promotion):
            previous = merge(
                ids=("A1234",),
                results=[raw_result("A1234", promo=previous_promotion)],
                activity_records=[activity()],
                reset_date="2026-12-13",
                run_id="99",
                run_label="Primary Run",
            )
            current = merge(
                ids=("A1234",),
                results=[raw_result("A1234", promo=current_promotion)],
                activity_records=[activity()],
                previous=previous,
                reset_date="2026-12-13",
                run_id="100",
                run_label="Primary Run",
            )
            return render_command_centre_email(
                reporting_state=current,
                previous_reporting_state=previous,
                run_label="Primary Run",
                run_id="100",
                started_at="2026-12-13T06:00:00",
                finished_at="2026-12-13T06:05:00",
                counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
                outstanding_bot_followups=[],
                morning_primary=True,
                activity_records=[activity()],
            )

        def promotion(status, cycle_key, *, cycle_scope="campaign"):
            return {
                "key": "free-offer-1",
                "title": "Free Bonus Pack",
                "status": status,
                "cycle_key": cycle_key,
                "cycle_scope": cycle_scope,
                "source": "portal_store_promotion",
            }

        same_cycle_manual = render_transition(
            promotion("available", "campaign-2026"),
            promotion("portal_claimed", "campaign-2026"),
        )
        self.assertIn("🕹️ Manual Claims · 1", same_cycle_manual)
        self.assertIn("Free Bonus Pack", same_cycle_manual)
        self.assertIn("newly eligible", same_cycle_manual)

        prior_bot_claim = render_transition(
            promotion("claimed_this_run", "campaign-2026"),
            promotion("portal_claimed", "campaign-2026"),
        )
        self.assertIn("🕹️ Manual Claims · 0", prior_bot_claim)
        self.assertNotIn("Free Bonus Pack</td>", prior_bot_claim)

        unrelated_cycle_rollover = render_transition(
            promotion("available", "campaign-2026"),
            promotion("portal_claimed", "campaign-2027"),
        )
        self.assertIn("🕹️ Manual Claims · 0", unrelated_cycle_rollover)

        explicit_daily_reset = render_transition(
            promotion("available", "2026-12-12", cycle_scope="daily_reset"),
            promotion("portal_claimed", "2026-12-13", cycle_scope="daily_reset"),
        )
        self.assertIn("🕹️ Manual Claims · 0", explicit_daily_reset)
        self.assertNotIn("Free Bonus Pack", explicit_daily_reset)


    def test_temporary_unavailable_is_not_manual_and_delivered_requires_new_eligibility(self):
        events = [{
            "program_id": "winter-event",
            "name": "Winter Event",
            "status": "checked",
            "cycle_key": "winter-2026",
            "tiers": [
                {"threshold": 100, "reward": ["Winter Chest"], "status": "unavailable"},
                {"threshold": 200, "reward": ["Winter Coins"], "status": "delivered"},
            ],
        }]
        first = merge(
            ids=("A1234", "B5678"),
            results=[raw_result("A1234", events=events), raw_result("B5678")],
            activity_records=[activity(), activity()],
            run_id="100",
            run_label="Primary Run",
        )
        current_body = render_command_centre_email(
            reporting_state=first,
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[],
            morning_primary=True,
        )
        self.assertIn("🕹️ Manual Claims · 0", current_body)
        self.assertNotIn("Winter Event · Winter Chest", current_body)
        self.assertNotIn("Winter Event · Winter Coins", current_body)

        previous = merge(
            ids=("A1234",), results=[raw_result("A1234", events=[{
                "program_id": "winter-event", "name": "Winter Event",
                "status": "checked", "cycle_key": "winter-2026",
                "tiers": [{"threshold": 200, "reward": ["Winter Coins"], "status": "claimable"}],
            }])], activity_records=[activity()], run_id="101",
        )
        current = merge(
            ids=("A1234",), previous=previous,
            results=[raw_result("A1234", events=[{
                "program_id": "winter-event", "name": "Winter Event",
                "status": "checked", "cycle_key": "winter-2026",
                "tiers": [{"threshold": 200, "reward": ["Winter Coins"], "status": "delivered"}],
            }])], activity_records=[activity()], run_id="102",
        )
        current_body = render_command_centre_email(
            reporting_state=current, previous_reporting_state=previous,
            run_label="Primary Run", run_id="102",
            started_at="2026-12-09T06:05:00", finished_at="2026-12-09T06:10:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[], morning_primary=True,
        )
        self.assertIn("🕹️ Manual Claims · 1", current_body)
        self.assertIn("Winter Event · Winter Coins", current_body)

        later = merge(
            ids=("A1234",), previous=current, results=[raw_result("A1234")],
            activity_records=[activity()], run_id="103", run_label="Recovery Run",
        )
        later_body = render_command_centre_email(
            reporting_state=later, previous_reporting_state=current,
            run_label="Recovery Run", run_id="103",
            started_at="2026-12-09T07:00:00", finished_at="2026-12-09T07:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[], morning_primary=False,
        )
        self.assertIn("🕹️ Manual Claims · 0", later_body)
        self.assertNotIn("Winter Event · Winter Coins", later_body)

    def test_mail1_does_not_count_carried_forward_temporary_reward_as_current_coverage(self):
        first_activity = activity()
        first_activity["temporary_rewards"] = [{
            "event_id": "new-year-2027",
            "event_name": "New Year 2027",
            "reward_id": "daily-snowflake",
            "reward_name": "Daily Snowflake",
            "status": "unavailable",
            "source": "portal_dom_store_promotion_owner_confirmed",
            "observed_at": "2026-12-13T05:50:00+05:30",
            "time_remaining": "24d 2h",
            "reward_quantity": 1,
            "reward_unit": "Snowflakes",
            "linkage_basis": "owner_confirmed_shared_claim_state_on_store_and_event_page",
        }]
        first = merge(
            ids=("A1234", "B5678"),
            results=[raw_result("A1234"), raw_result("B5678")],
            activity_records=[first_activity, activity()],
            run_id="100",
            reset_date="2026-12-13",
        )
        later = merge(
            ids=("A1234", "B5678"),
            previous=first,
            results=[raw_result("B5678")],
            activity_records=[activity()],
            run_id="101",
            run_label="Recovery Run",
            reset_date="2026-12-13",
        )
        body = render_command_centre_email(
            reporting_state=later,
            run_label="Recovery Run",
            run_id="101",
            started_at="2026-12-13T07:00:00",
            finished_at="2026-12-13T07:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[],
            morning_primary=False,
        )
        self.assertIn("🕹️ Manual Claims · 0", body)
        self.assertNotIn("A1234", body)
        self.assertNotIn("Daily Snowflake", body)



    def test_manual_full_roster_opt_in_suppresses_partial_manual_scope(self):
        called = []
        result = dispatch_reporting_emails(
            run_label="Manual Run",
            run_id="999",
            started_at="2026-12-09T15:00:00",
            finished_at="2026-12-09T15:05:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234", "B5678"),
            activity_records=[activity()],
            previous_reporting_state=None,
            portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={},
            manual_reporting_opt_in=True,
            send_email=lambda *args, **kwargs: called.append(True),
        )
        self.assertFalse(result["reporting_allowed"])
        self.assertEqual(called, [])

    def test_same_actions_run_does_not_duplicate_already_delivered_command_centre(self):
        def all_delivered(*args, **kwargs):
            return True
        first = dispatch_reporting_emails(
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"),
            activity_records=[activity()],
            previous_reporting_state=None,
            portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-09"}},
            send_email=all_delivered,
        )
        second_calls = []
        second = dispatch_reporting_emails(
            run_label="Primary Run",
            run_id="100",
            run_attempt="2",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"),
            activity_records=[activity()],
            previous_reporting_state=first["reporting_state"],
            portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-09"}},
            send_email=lambda *args, **kwargs: second_calls.append(kwargs),
        )
        self.assertTrue(second["command_centre_sent"])
        self.assertEqual(second["report_event_id"], first["report_event_id"])
        self.assertEqual(second_calls, [])

    def test_unchecked_reward_fields_are_not_overwritten_by_recovery(self):
        first = merge()
        before = first["accounts"][account_key("A1234")]["store"]["Gold Daily"]["state"]
        second = merge(
            previous=first,
            results=[raw_result("A1234", mode="progression_queue_only", standard_checked=False)],
            activity_records=[activity(daily_state="not_checked", store_state="not_checked")],
            run_id="101",
            run_label="Immediate Progression Recovery",
        )
        self.assertEqual(second["accounts"][account_key("A1234")]["store"]["Gold Daily"]["state"], before)

    def test_progression_and_loyalty_snapshots_ignore_observation_timestamp_only(self):
        first = merge(run_id="100")
        # Model a previously successful Email 2; the initial cursor is created
        # only after that stream was actually delivered.
        first["stream_cursors"] = {
            "progression_loyalty": {
                "baseline": _pp_loyalty_snapshot(first),
                "last_successful_run_id": "100",
            }
        }
        second = merge(
            previous=first,
            results=[raw_result("A1234"), raw_result("B5678")],
            activity_records=[
                activity(pp_observed="2026-12-09T07:05:00", lp_observed="2026-12-09T07:05:00"),
                activity(pp_observed="2026-12-09T07:05:00", lp_observed="2026-12-09T07:05:00"),
            ],
            run_id="101",
        )
        a = _pp_loyalty_snapshot(first)
        b = _pp_loyalty_snapshot(second)
        prepared = prepare_reporting_streams(
            reporting_state=second,
            run_label="Afternoon Full Run #1",
            run_id="101",
            observed_at="2026-12-09T12:20:00",
        )
        pp = [x for x in prepared["messages"] if x["stream"] == "progression_loyalty"]
        self.assertEqual(pp, [])

    def test_shared_loyalty_countdown_only_does_not_create_email_two_delta(self):
        first = merge(ids=("A1234", "B5678"))
        first["stream_cursors"] = {
            "progression_loyalty": {
                "baseline": _pp_loyalty_snapshot(first),
                "last_successful_run_id": "100",
            }
        }
        second = merge(
            ids=("A1234", "B5678"),
            previous=first,
            results=[raw_result("A1234"), raw_result("B5678")],
            activity_records=[
                activity(lp_ends_in_text="3 days"),
                activity(lp_ends_in_text="3 days"),
            ],
            run_id="101",
        )
        previous_snapshot = _pp_loyalty_snapshot(first)
        current_snapshot = _pp_loyalty_snapshot(second)
        for key in (account_key("A1234"), account_key("B5678")):
            self.assertEqual(previous_snapshot["accounts"][key]["loyalty"]["ends_in_text"], "4 days")
            self.assertEqual(current_snapshot["accounts"][key]["loyalty"]["ends_in_text"], "3 days")

        prepared = prepare_reporting_streams(
            reporting_state=second,
            run_label="Afternoon Full Run #1",
            run_id="101",
            observed_at="2026-12-09T12:20:00",
        )
        pp = [item for item in prepared["messages"] if item["stream"] == "progression_loyalty"]
        self.assertEqual(pp, [])

    def test_loyalty_tier_status_change_still_creates_email_two_delta(self):
        first = merge(ids=("A1234",))
        first["stream_cursors"] = {
            "progression_loyalty": {
                "baseline": _pp_loyalty_snapshot(first),
                "last_successful_run_id": "100",
            }
        }
        second = merge(
            ids=("A1234",),
            previous=first,
            results=[raw_result("A1234")],
            activity_records=[activity()],
            run_id="101",
        )
        second["accounts"][account_key("A1234")]["loyalty"]["profile"]["tiers"][0]["status"] = "locked"
        prepared = prepare_reporting_streams(
            reporting_state=second,
            run_label="Recovery Run",
            run_id="101",
            observed_at="2026-12-09T06:15:00",
        )
        message = next(item for item in prepared["messages"] if item["stream"] == "progression_loyalty")
        self.assertEqual(message["change_count"], 1)

    def test_pp_loyalty_only_renders_the_column_that_changed(self):
        first = merge(ids=("A1234",))
        first["stream_cursors"] = {
            "progression_loyalty": {"baseline": _pp_loyalty_snapshot(first)}
        }
        second = merge(
            ids=("A1234",),
            previous=first,
            results=[raw_result("A1234")],
            activity_records=[activity(lp_balance=125)],
            run_id="101",
        )
        prepared = prepare_reporting_streams(
            reporting_state=second,
            run_label="Recovery Run",
            run_id="101",
            observed_at="2026-12-09T06:15:00",
        )
        message = next(x for x in prepared["messages"] if x["stream"] == "progression_loyalty")
        self.assertIn("No Progression change since the previous Email 2.", message["html"])
        self.assertIn("125", message["html"])
        self.assertIn("125 LP", message["html"])


    def test_mail2_groups_accounts_only_when_complete_pp_and_loyalty_cells_match(self):
        common_progression = {
            "state": "checked_no_reward",
            "grenades": {
                "available": True,
                "count": 111,
                "minimum": 81,
                "milestone": 123,
                "remaining": 12,
            },
        }
        common_loyalty = {
            "status": "observed",
            "label": "Checked · no reward confirmed",
            "lp_balance": 0,
        }
        changes = [
            {
                "display_name": "Alpha", "player_id_last4": "1234",
                "current": {"progression": common_progression, "loyalty": common_loyalty},
                "progression_changed": True, "loyalty_changed": True,
            },
            {
                "display_name": "Bravo", "player_id_last4": "5678",
                "current": {"progression": dict(common_progression), "loyalty": dict(common_loyalty)},
                "progression_changed": True, "loyalty_changed": True,
            },
            {
                "display_name": "Charlie", "player_id_last4": "9012",
                "current": {
                    "progression": {
                        **common_progression,
                        "grenades": {**common_progression["grenades"], "count": 81, "remaining": 42},
                    },
                    "loyalty": common_loyalty,
                },
                "progression_changed": True, "loyalty_changed": True,
            },
        ]
        html = render_pp_loyalty_email(
            current={"accounts": {}},
            changes=changes,
            initial=True,
            run_label="Primary Run",
            finished_at="2026-12-09T06:05:00",
            run_id="100",
        )
        self.assertEqual(html.count("<tr>"), 3)  # header + two exact status groups
        self.assertIn("Alpha", html)
        self.assertIn("Bravo", html)
        self.assertIn("Charlie", html)
        self.assertIn("111 Grenades", html)
        self.assertIn("81 Grenades", html)
        self.assertIn("3 account(s) in 2 identical-status group(s)", html)
        emit_ci_email_previews([(
            html,
            "🎮 CS Hub | Test | Mail 2 identical-status groups",
            {"artifact_name": "email_2_identical_status_group_acceptance"},
        )])

    def test_pp_and_loyalty_email_keeps_existing_three_column_table(self):
        state = merge()
        prepared = prepare_reporting_streams(
            reporting_state=state,
            run_label="Primary Run",
            run_id="100",
            observed_at="2026-12-09T06:05:00",
        )
        message = next(x for x in prepared["messages"] if x["stream"] == "progression_loyalty")
        body = message["html"]
        self.assertIn("<th>Account</th>", body)
        self.assertIn("<th>PROGRESSION · Grenades & milestones</th>", body)
        self.assertIn("<th>LOYALTY · LP</th>", body)
        self.assertEqual(body.count("<table>"), 1)
        self.assertIn("Programme countdown: Ends in 4 days", body)
        self.assertEqual(body.count("Programme countdown: Ends in 4 days"), 1)

    def test_pp_loyalty_email_hides_diagnostic_inspection_and_tier_ladder_details(self):
        state = merge(ids=("A1234",), results=[raw_result("A1234")], activity_records=[activity()])
        prepared = prepare_reporting_streams(
            reporting_state=state,
            run_label="Primary Run",
            run_id="100",
            observed_at="2026-12-09T06:05:00",
        )
        message = next(x for x in prepared["messages"] if x["stream"] == "progression_loyalty")
        html = message["html"]

        self.assertIn("157 Grenades", html)
        self.assertIn("daily minimum 27", html)
        self.assertIn("Next milestone 186", html)
        self.assertIn("29 remaining", html)
        self.assertIn("Checked · no claim confirmed", html)
        self.assertIn("100 LP", html)
        self.assertNotIn("inspection attempts", html.casefold())
        self.assertNotIn("safe slots used", html.casefold())
        self.assertNotIn("same outcome", html.casefold())
        self.assertNotIn("Inspection observed", html)
        self.assertNotIn("Progression detail", html)
        self.assertNotIn("Current tier:", html)
        self.assertNotIn("Next tier threshold:", html)
        self.assertNotIn("LP to next tier", html)
        self.assertNotIn("Platinum · delivered · threshold", html)
        self.assertNotIn("Last balance/tier observation", html)
        self.assertNotIn("Latest Loyalty check", html)
        self.assertNotIn("2026-12-09T06:00:00", html)
        self.assertIn("Programme countdown: Ends in 4 days", html)
        self.assertEqual(html.count("Programme countdown: Ends in 4 days"), 1)

    def test_owner_confirmed_daily_snowflake_moves_from_promotion_to_event_snapshot_once(self):
        promo = {
            "key": "daily-snowflake",
            "title": "Daily Snowflake",
            "status": "claimed_this_run",
            "button_text": "Free",
            "source": "portal_dom_store_promotion",
        }
        linked_reward = {
            "event_id": "new-year-2027",
            "event_name": "New Year 2027",
            "reward_id": "daily-snowflake",
            "reward_name": "Daily Snowflake",
            "status": "claimed_this_run",
            "source": "portal_dom_store_promotion_owner_confirmed",
            "observed_at": "2026-12-11T14:52:00+05:30",
            "event_start_at": "2026-12-04",
            "event_period": "Start date inferred from owner-confirmed day 8: 04-Dec-2026",
            "time_remaining": "25d 11h",
            "event_end_estimate_at": "2027-01-06T01:52+05:30",
            "event_end_estimate_precision": "hour",
            "reward_quantity": 1,
            "reward_unit": "Snowflakes",
            "linkage_basis": "owner_confirmed_shared_claim_state_on_store_and_event_page",
            "source_promotion_identity": "promotion:daily-snowflake",
        }
        observed_activity = activity()
        observed_activity.update({
            "temporary_rewards": [linked_reward],
            "temporary_reward_scan_completed": False,
        })
        state = merge(
            ids=("A1234",),
            results=[raw_result("A1234", promo=promo)],
            activity_records=[observed_activity],
            reset_date="2026-12-11",
            run_id="20261211",
        )

        account = state["accounts"][account_key("A1234")]
        self.assertTrue(
            account["promotions"]["items"]["promotion:daily-snowflake"]["linked_to_event"]
        )
        snapshot = _temporary_snapshot(
            state, datetime(2026, 12, 11, 9, 22, tzinfo=timezone.utc).timestamp()
        )
        campaigns = list(snapshot["campaigns"].values())
        self.assertEqual(len(campaigns), 1)
        self.assertEqual(campaigns[0]["title"], "New Year 2027")
        event_items = [
            item
            for account_row in campaigns[0]["accounts"].values()
            for item in account_row["items"].values()
        ]
        self.assertEqual(len(event_items), 1)  # one reward row carries event context
        reward = next(item for item in event_items if item["title"] == "Daily Snowflake")
        self.assertEqual(reward["quantity"], 1)
        self.assertEqual(reward["unit"], "Snowflakes")
        self.assertEqual(reward["time_remaining"], "25d 11h")
        self.assertEqual(reward["event_start_at"], "2026-12-04")
        self.assertEqual(reward["status"], "claimed_this_run")
        self.assertNotIn("promotion:daily-snowflake", snapshot["campaigns"])

        prepared = prepare_reporting_streams(
            reporting_state=state,
            run_label="Primary Run",
            run_id="20261211",
            observed_at="2026-12-11T14:52:00+05:30",
        )
        message = next(item for item in prepared["messages"] if item["stream"] == "temporary_rewards")
        self.assertIn("New Year 2027", message["html"])
        self.assertIn("Daily Snowflake", message["html"])
        self.assertIn("1 Snowflakes", message["html"])
        self.assertIn("Period: Start: 04-Dec-2026", message["html"])
        self.assertIn("Approx. end: 06-Jan-2027", message["html"])
        self.assertNotIn("Start date inferred from owner-confirmed day 8", message["html"])
        self.assertNotIn("01:52 AM IST", message["html"])
        self.assertIn("Portal countdown: 25d 11h", message["html"])
        self.assertIn("active", message["html"].casefold())


    def test_hour_rounded_zero_countdown_is_not_treated_as_confirmed_event_end(self):
        linked_reward = {
            "event_id": "new-year-2027",
            "event_name": "New Year 2027",
            "reward_id": "daily-snowflake",
            "reward_name": "Daily Snowflake",
            "status": "portal_claimed",
            "source": "portal_dom_store_promotion_owner_confirmed",
            "observed_at": "2027-01-06T01:40:00+05:30",
            "time_remaining": "0d 0h",
            "reward_quantity": 1,
            "reward_unit": "Snowflakes",
            "linkage_basis": "owner_confirmed_shared_claim_state_on_store_and_event_page",
        }
        observed_activity = activity()
        observed_activity.update({"temporary_rewards": [linked_reward]})
        state = merge(
            ids=("A1234",),
            results=[raw_result("A1234")],
            activity_records=[observed_activity],
            reset_date="2027-01-06",
        )
        snapshot = _temporary_snapshot(
            state, datetime(2027, 1, 6, 1, 40, tzinfo=timezone(timedelta(hours=5, minutes=30))).timestamp()
        )
        campaign = next(iter(snapshot["campaigns"].values()))
        rows = [
            item
            for account_row in campaign["accounts"].values()
            for item in account_row["items"].values()
        ]
        event_reward = next(item for item in rows if item["kind"] == "Temporary Event Reward")
        self.assertEqual(event_reward["lifecycle_status"], "ending_soon")
        self.assertNotEqual(event_reward["lifecycle_status"], "ended")


    def test_countdown_tick_does_not_create_a_temporary_reward_change_email(self):
        observed_activity = activity()
        observed_activity.update({
            "temporary_rewards": [{
                "event_id": "new-year-2027",
                "event_name": "New Year 2027",
                "reward_id": "daily-snowflake",
                "reward_name": "Daily Snowflake",
                "status": "portal_claimed",
                "source": "portal_dom_store_promotion_owner_confirmed",
                "observed_at": "2026-12-11T14:52:00+05:30",
                "time_remaining": "25d 11h",
                "event_end_estimate_at": "2027-01-06T01:52+05:30",
                "event_end_estimate_precision": "hour",
                "reward_quantity": 1,
                "reward_unit": "Snowflakes",
                "linkage_basis": "owner_confirmed_shared_claim_state_on_store_and_event_page",
            }]
        })
        first = merge(
            ids=("A1234",), results=[raw_result("A1234")],
            activity_records=[observed_activity], reset_date="2026-12-11",
        )
        first_snapshot = _temporary_snapshot(
            first, datetime(2026, 12, 11, 9, 22, tzinfo=timezone.utc).timestamp()
        )
        later_activity = activity()
        later_activity.update({
            "temporary_rewards": [{
                **observed_activity["temporary_rewards"][0],
                "observed_at": "2026-12-11T15:52:00+05:30",
                "time_remaining": "25d 10h",
                "event_end_estimate_at": "2027-01-06T00:52+05:30",
            }]
        })
        second = merge(
            ids=("A1234",), previous=first, results=[raw_result("A1234")],
            activity_records=[later_activity], reset_date="2026-12-11", run_id="101",
        )
        second_snapshot = _temporary_snapshot(
            second, datetime(2026, 12, 11, 10, 22, tzinfo=timezone.utc).timestamp()
        )
        self.assertEqual(_temporary_reward_changes(first_snapshot, second_snapshot), [])


    def test_temporary_reward_changes_are_per_reward_and_ignore_observation_time(self):
        promo = {
            "key": "promo-1",
            "title": "Daily Snowflake",
            "status": "portal_claimed",
            "button_text": "Free",
        }
        initial = merge(
            ids=("A1234",),
            results=[raw_result("A1234", promo=promo)],
            activity_records=[activity()],
        )
        first_snapshot = _temporary_snapshot(initial, datetime(2026, 12, 9, 6, tzinfo=timezone.utc).timestamp())
        changes = _temporary_reward_changes({}, first_snapshot)
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["current"]["title"], "Daily Snowflake")
        second = merge(
            ids=("A1234",),
            previous=initial,
            results=[raw_result("A1234", promo={**promo, "status": "portal_claimed"})],
            activity_records=[activity()],
            run_id="101",
        )
        second_snapshot = _temporary_snapshot(second, datetime(2026, 12, 9, 7, tzinfo=timezone.utc).timestamp())
        self.assertEqual(_temporary_reward_changes(first_snapshot, second_snapshot), [])

    def test_same_cycle_temporary_bot_claim_does_not_reappear_as_manual_or_mail3_change(self):
        def snowflake(status, date):
            row = activity()
            row["temporary_rewards"] = [{
                "event_id": "new-year-2027",
                "event_name": "New Year 2027",
                "reward_id": "daily-snowflake",
                "reward_name": "Daily Snowflake",
                "status": status,
                "source": "portal_dom_store_promotion_owner_confirmed",
                "observed_at": f"{date}T05:50:00+05:30",
                "time_remaining": "24d 2h",
                "reward_quantity": 1,
                "reward_unit": "Snowflakes",
                "linkage_basis": "owner_confirmed_shared_claim_state_on_store_and_event_page",
            }]
            return row

        first = merge(
            ids=("A1234",), results=[raw_result("A1234")],
            activity_records=[snowflake("claimed_this_run", "2026-12-13")],
            reset_date="2026-12-13", run_id="100",
        )
        second = merge(
            ids=("A1234",), previous=first, results=[raw_result("A1234")],
            activity_records=[snowflake("portal_claimed", "2026-12-13")],
            reset_date="2026-12-13", run_id="101",
        )
        first_snapshot = _temporary_snapshot(first, datetime(2026, 12, 13, 1, tzinfo=timezone.utc).timestamp())
        second_snapshot = _temporary_snapshot(second, datetime(2026, 12, 13, 2, tzinfo=timezone.utc).timestamp())
        self.assertEqual(_temporary_reward_changes(first_snapshot, second_snapshot), [])
        program = second["accounts"][account_key("A1234")]["events"]["programs"]["new-year-2027"]
        self.assertTrue(program["tiers"]["daily-snowflake"]["bot_confirmed"])

    def test_daily_shared_temporary_reward_reset_makes_new_claim_manually_reportable(self):
        def snowflake(status, date):
            row = activity()
            row["temporary_rewards"] = [{
                "event_id": "new-year-2027", "event_name": "New Year 2027",
                "reward_id": "daily-snowflake", "reward_name": "Daily Snowflake",
                "status": status, "source": "portal_dom_store_promotion_owner_confirmed",
                "observed_at": f"{date}T05:50:00+05:30", "time_remaining": "24d 2h",
                "reward_quantity": 1, "reward_unit": "Snowflakes",
                "linkage_basis": "owner_confirmed_shared_claim_state_on_store_and_event_page",
            }]
            return row

        first = merge(
            ids=("A1234",), results=[raw_result("A1234")],
            activity_records=[snowflake("claimed_this_run", "2026-12-12")],
            reset_date="2026-12-12", run_id="100",
        )
        second = merge(
            ids=("A1234",), previous=first, results=[raw_result("A1234")],
            activity_records=[snowflake("portal_claimed", "2026-12-13")],
            reset_date="2026-12-13", run_id="101",
        )
        old_snapshot = _temporary_snapshot(first, datetime(2026, 12, 12, 1, tzinfo=timezone.utc).timestamp())
        new_snapshot = _temporary_snapshot(second, datetime(2026, 12, 13, 1, tzinfo=timezone.utc).timestamp())
        changes = _temporary_reward_changes(old_snapshot, new_snapshot)
        self.assertEqual(len(changes), 1)
        self.assertNotEqual(changes[0]["current"]["reporting_outcome"], "manual_claimed_newly_eligible")

    def test_loyalty_manual_claim_requires_exact_newly_eligible_tier(self):
        def loyalty_activity(status, lp):
            row = activity(lp_balance=lp)
            row["loyalty_profile"] = {
                "status": "observed", "lp_balance_status": "observed",
                "lp_balance": lp, "cycle_key": "loyalty-2026-12",
                "cycle_identity_available": True,
                "tiers": [{
                    "tier_key": "silver-100", "identity_unique": True,
                    "tier_name": "Silver", "threshold": 100, "status": status,
                }],
            }
            return row

        previous = merge(
            ids=("A1234",), results=[raw_result("A1234")],
            activity_records=[loyalty_activity("locked", 90)], run_id="100",
        )
        current = merge(
            ids=("A1234",), previous=previous, results=[raw_result("A1234")],
            activity_records=[loyalty_activity("delivered", 110)], run_id="101",
        )
        body = render_command_centre_email(
            reporting_state=current, previous_reporting_state=previous,
            run_label="Primary Run", run_id="101",
            started_at="2026-12-09T06:05:00", finished_at="2026-12-09T06:10:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[], morning_primary=True,
        )
        self.assertIn("🕹️ Manual Claims · 1", body)
        self.assertIn("Loyalty · Silver (100 LP)", body)

    def test_loyalty_claimable_tier_is_attention_not_manual(self):
        row = activity()
        row["loyalty_profile"] = {
            "status": "observed", "lp_balance_status": "observed",
            "lp_balance": 120, "cycle_key": "loyalty-2026-12",
            "cycle_identity_available": True,
            "tiers": [{
                "tier_key": "silver-100", "identity_unique": True,
                "tier_name": "Silver", "threshold": 100, "status": "claimable",
            }],
        }
        state = merge(
            ids=("A1234",), results=[raw_result("A1234")],
            activity_records=[row], run_id="100",
        )
        body = render_command_centre_email(
            reporting_state=state, previous_reporting_state={},
            run_label="Primary Run", run_id="100",
            started_at="2026-12-09T06:05:00", finished_at="2026-12-09T06:10:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[], morning_primary=True,
        )
        self.assertIn("🚨 Issues / Retries · 1", body)
        self.assertIn("Loyalty · Silver (100 LP)", body)
        self.assertIn("🕹️ Manual Claims · 0", body)

    def test_temporary_rewards_are_consolidated_into_one_email_across_campaigns(self):
        events = [
            {
                "program_id": "event-one", "name": "Winter Event", "status": "checked",
                "end_at": int(datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp()),
                "balance": 10, "tiers": [{"threshold": 100, "reward": ["Winter Chest"], "status": "available"}],
            },
            {
                "program_id": "event-two", "name": "New Year Event", "status": "checked",
                "end_at": int(datetime(2027, 1, 2, tzinfo=timezone.utc).timestamp()),
                "balance": 20, "tiers": [{"threshold": 200, "reward": ["New Year Pack"], "status": "available"}],
            },
        ]
        state = merge(
            ids=("A1234",),
            results=[raw_result("A1234", events=events)],
            activity_records=[activity()],
        )
        prepared = prepare_reporting_streams(
            reporting_state=state,
            run_label="Primary Run",
            run_id="100",
            observed_at="2026-12-09T06:05:00",
        )
        temporary = [item for item in prepared["messages"] if item["stream"] == "temporary_rewards"]
        self.assertEqual(len(temporary), 1)
        self.assertEqual(temporary[0]["campaign_count"], 2)
        self.assertIn("Winter Event", temporary[0]["html"])
        self.assertIn("New Year Event", temporary[0]["html"])
        self.assertIn("Winter Chest", temporary[0]["html"])
        self.assertIn("New Year Pack", temporary[0]["html"])

    def test_temporary_reward_email_shows_campaign_timing_once_not_per_account(self):
        shared_expiry = "2027-01-01T00:00:00+00:00"
        html = render_temporary_rewards_email(
            changes=[
                {
                    "campaign_id": "event:winter",
                    "campaign_title": "Winter Event",
                    "campaign_kind": "Configured Event Reward",
                    "identity": "reward:chest",
                    "display_name": "Player A",
                    "player_id_last4": "1234",
                    "current": {
                        "title": "Winter Chest",
                        "status": "available",
                        "end_at": shared_expiry,
                        "time_remaining": "5d 3h",
                        "observed_at": "2026-12-12T09:00:00+05:30",
                    },
                },
                {
                    "campaign_id": "event:winter",
                    "campaign_title": "Winter Event",
                    "campaign_kind": "Configured Event Reward",
                    "identity": "reward:coins",
                    "display_name": "Player B",
                    "player_id_last4": "5678",
                    "current": {
                        "title": "Winter Coins",
                        "status": "claimed_this_run",
                        "end_at": shared_expiry,
                        "time_remaining": "5d 2h",
                        "observed_at": "2026-12-12T09:05:00+05:30",
                    },
                },
                {
                    "campaign_id": "event:new-year",
                    "campaign_title": "New Year 2027",
                    "campaign_kind": "Verified Temporary Event",
                    "identity": "reward:snowflake",
                    "display_name": "Player C",
                    "player_id_last4": "9012",
                    "current": {
                        "title": "Daily Snowflake",
                        "status": "portal_claimed",
                        "end_at": "2027-01-05T00:00:00+00:00",
                        "time_remaining": "24d 4h",
                        "observed_at": "2026-12-12T09:04:00+05:30",
                    },
                },
            ],
            initial=False,
            run_label="Afternoon Full Run #1",
            finished_at="2026-12-12T09:10:00+05:30",
            campaign_title="All Temporary Rewards",
            campaign_kind="Consolidated campaigns and events",
            run_id="102",
        )
        self.assertEqual(html.count("Ends: 01-Jan-2027"), 1)
        self.assertEqual(html.count("Portal countdown: 5d 2h"), 1)
        self.assertNotIn("Portal countdown: 5d 3h", html)
        self.assertEqual(html.count("Ends: 05-Jan-2027"), 1)
        self.assertEqual(html.count("Portal countdown: 24d 4h"), 1)
        self.assertNotIn("2027-01-01T00:00:00+00:00", html)
        self.assertNotIn("2027-01-05T00:00:00+00:00", html)
        self.assertNotIn("Expiry / countdown", html)
        self.assertNotIn("No verified expiry supplied", html)
        self.assertIn("Player A", html)
        self.assertIn("Player B", html)
        self.assertIn("Player C", html)
        self.assertIn("Winter Chest", html)
        self.assertIn("Winter Coins", html)
        self.assertIn("Daily Snowflake", html)
        emit_ci_email_previews([(
            html,
            "🎮 CS Hub | Test | Temporary Rewards timing layout",
            {"artifact_name": "email_3_temporary_rewards_timing_fixture"},
        )])

    def test_temporary_reward_email_displays_run_date_without_account_timestamp(self):
        html = render_temporary_rewards_email(
            changes=[{
                "identity": "reward-1",
                "display_name": "Player A",
                "player_id_last4": "1234",
                "current": {
                    "title": "Winter Chest",
                    "status": "available",
                    "observed_at": "2026-12-09T06:05:00",
                    "observed_run_id": "100",
                    "observed_run_label": "Primary Run",
                },
            }],
            initial=False,
            run_label="Afternoon Full Run #1",
            finished_at="2026-12-09T06:15:00",
            campaign_title="Winter Rewards",
            campaign_kind="Configured Event Reward",
            run_id="101",
        )
        self.assertIn("09-Dec-2026", html)
        self.assertNotIn("Observation:", html)
        self.assertNotIn("2026-12-09T06:05:00", html)

    def test_temporary_rewards_email_is_one_pivoted_table_with_one_row_per_account(self):
        shared_expiry = "2027-01-01T00:00:00+00:00"
        changes = [
            {
                "campaign_id": "winter-event",
                "campaign_title": "Winter Event",
                "campaign_kind": "Configured Event Reward",
                "identity": "winter-chest",
                "account_key": "account-a",
                "display_name": "Player A",
                "player_id_last4": "1234",
                "current": {
                    "title": "Winter Chest",
                    "status": "available",
                    "end_at": shared_expiry,
                    "time_remaining": "5d 3h",
                    "observed_at": "2026-12-12T09:00:00+05:30",
                },
            },
            {
                "campaign_id": "winter-event",
                "campaign_title": "Winter Event",
                "campaign_kind": "Configured Event Reward",
                "identity": "winter-coins",
                "account_key": "account-a",
                "display_name": "Player A",
                "player_id_last4": "1234",
                "current": {
                    "title": "Winter Coins",
                    "status": "claimed_this_run",
                    "end_at": shared_expiry,
                    "time_remaining": "5d 2h",
                    "observed_at": "2026-12-12T09:05:00+05:30",
                    "quantity": 25,
                    "unit": "Coins",
                },
            },
            {
                "campaign_id": "winter-event",
                "campaign_title": "Winter Event",
                "campaign_kind": "Configured Event Reward",
                "identity": "winter-chest",
                "account_key": "account-b",
                "display_name": "Player B",
                # Deliberate masked-suffix collision: stable account_key must keep separate rows.
                "player_id_last4": "1234",
                "current": {
                    "title": "Winter Chest",
                    "status": "portal_claimed",
                    "end_at": shared_expiry,
                    "time_remaining": "5d 2h",
                    "observed_at": "2026-12-12T09:06:00+05:30",
                    "attribution": "Actor unknown",
                },
            },
            {
                "campaign_id": "new-year-2027",
                "campaign_title": "New Year 2027",
                "campaign_kind": "Verified Temporary Event",
                "identity": "daily-snowflake",
                "account_key": "account-a",
                "display_name": "Player A",
                "player_id_last4": "1234",
                "current": {
                    "title": "Daily Snowflake",
                    "status": "claimed_this_run",
                    "lifecycle_status": "verification_unavailable",
                    "event_start_at": "2026-12-04",
                    "end_at": "2027-01-05T00:00:00+00:00",
                    "time_remaining": "24d 4h",
                    "observed_at": "2026-12-12T09:04:00+05:30",
                    "quantity": 1,
                    "unit": "Snowflakes",
                },
            },
        ]
        for item in [row for row in changes if row["account_key"] == "account-a"]:
            changes.append({
                **item,
                "account_key": "account-c",
                "display_name": "Player C",
                "player_id_last4": "5678",
                "current": {
                    **item["current"],
                },
            })
        html = render_temporary_rewards_email(
            changes=changes,
            initial=False,
            run_label="Primary Run",
            finished_at="2026-12-12T09:10:00+05:30",
            campaign_title="All Temporary Rewards",
            campaign_kind="Consolidated campaigns and events",
            run_id="102",
        )

        self.assertEqual(html.count("<table>"), 1)
        self.assertEqual(html.count("<tr>"), 3)  # header + two exact full-row status groups
        self.assertEqual(html.count("Player A"), 1)
        self.assertEqual(html.count("Player C"), 1)
        self.assertEqual(html.count("ID: …1234"), 2)
        self.assertEqual(html.count("ID: …5678"), 1)
        self.assertEqual(html.count("Player B"), 1)
        self.assertIn("3 account(s) · 2 identical-status group(s)", html)
        self.assertIn("New Year 2027", html)
        self.assertIn("Daily Snowflake", html)
        self.assertIn("Winter Event", html)
        self.assertIn("Winter Chest", html)
        self.assertIn("Winter Coins", html)
        self.assertIn("Bot-confirmed this run", html)
        self.assertIn("No current-run bot confirmation", html)
        self.assertIn("Actor unknown", html)
        self.assertIn("25 Coins", html)
        self.assertIn("1 Snowflakes", html)
        self.assertEqual(html.count("Period: Start: 04-Dec-2026"), 1)
        self.assertEqual(html.count("Ends: 01-Jan-2027"), 1)
        self.assertEqual(html.count("Portal countdown: 5d 2h"), 1)
        self.assertNotIn("Portal countdown: 5d 3h", html)
        self.assertEqual(html.count("Ends: 05-Jan-2027"), 1)
        self.assertEqual(html.count("Portal countdown: 24d 4h"), 1)
        self.assertNotIn("Event status: Verification Unavailable", html)
        self.assertNotIn("Observation:", html)
        self.assertNotIn("2026-12-12T09:04:00", html)
        self.assertIn("overflow-x:auto", html)
        self.assertNotIn("thead{display:none}", html)
        emit_ci_email_previews([(
            html,
            "🎮 CS Hub | Test | Temporary Rewards pivoted table",
            {"artifact_name": "email_3_temporary_rewards_pivot_fixture"},
        )])

    def test_expired_event_produces_one_final_transition(self):
        now = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
        future = int((now + timedelta(hours=1)).timestamp())
        event = {
            "program_id": "event-1",
            "name": "Winter Event",
            "status": "checked",
            "end_at": future,
            "balance": 50,
            "tiers": [{"threshold": 100, "reward": ["Chest"], "status": "available"}],
        }
        state = merge(
            ids=("A1234",),
            results=[raw_result("A1234", events=[event])],
            activity_records=[activity()],
        )
        before = _temporary_snapshot(state, now.timestamp())
        after = _temporary_snapshot(state, (now + timedelta(hours=2)).timestamp())
        changes = _temporary_reward_changes(before, after)
        self.assertTrue(any(
            item["current"].get("status") == "expired"
            for item in changes
        ))
        self.assertTrue(any(
            item["current"].get("status") == "expired_or_unavailable_after_event_end"
            for item in changes
        ))
        closed_baseline = after
        self.assertEqual(_temporary_reward_changes(closed_baseline, after), [])

    def test_mail1_excludes_historical_progression_and_loyalty_claim_records(self):
        result = raw_result("A1234")
        result["preexisting_portal_claims"] = [
            {
                "player_id": "A1234",
                "reward_category": "loyalty",
                "reward_name": "Silver (70 LP)",
                "actor": "manual_direct",
                "attribution_basis": "explicit_direct_player_evidence",
                "cycle_scope": "loyalty_program",
                "cycle_key": "loyalty-program:2026-12-26",
                "reset_date": "2026-12-09",
                "last_observed_run_id": "100",
            },
            {
                "player_id": "A1234",
                "reward_category": "progression",
                "reward_name": "Progression milestone",
                "actor": "player",
                "attribution_basis": "two_actor_model_inference",
                "cycle_scope": "calendar_month",
                "cycle_key": "2026-12",
                "reset_date": "2026-12-09",
                "last_observed_run_id": "100",
            },
        ]
        state = merge(
            ids=("A1234",),
            results=[result],
            activity_records=[activity()],
            audit=None,
        )
        body = render_command_centre_email(
            reporting_state=state,
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[],
            morning_primary=True,
        )
        self.assertIn("🕹️ Manual Claims · 0", body)
        self.assertNotIn("Silver (70 LP)", body)
        self.assertNotIn("Progression milestone", body)
        self.assertNotIn("Manual claim · direct portal evidence", body)


    def test_current_run_player_attribution_is_not_lost_to_global_unknown_audit(self):
        audit = {
            "observations": {
                "incident-1": {
                    "player_id": "A1234",
                    "reward_category": "store",
                    "reward_key": "reward_1",
                    "reward_name": "Gold Daily",
                    "actor": "unknown_portal_actor",
                    "reset_date": "2026-12-09",
                }
            }
        }
        result = raw_result("A1234")
        result["preexisting_portal_claims"] = [{
            "player_id": "A1234",
            "reward_category": "store",
            "reward_key": "reward_1",
            "reward_name": "Gold Daily",
            "actor": "player",
            "attribution_basis": "two_actor_model_inference",
            "first_observed_at_ist": "2026-12-09T05:35:00",
            "last_observed_at_ist": "2026-12-09T05:35:00",
            "observation_count": 1,
            "reset_date": "2026-12-09",
        }]
        state = merge(
            ids=("A1234",),
            results=[result],
            activity_records=[activity()],
            audit=audit,
        )
        claims = state["accounts"][account_key("A1234")]["preexisting_claims"]
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0]["actor"], "player")
        self.assertEqual(claims[0]["attribution_basis"], "two_actor_model_inference")

    def test_email1_excludes_pending_inspection_details_and_snowflake_wallet(self):
        player_activity = activity(pp_state="pending")
        player_activity["progression"]["pending_inspection"] = True
        player_activity["progression"]["label"] = "Pending · blocked by overlay"
        player_activity["progression"]["detail"] = "Overlay blocked safe inspection"
        state = merge(
            ids=("A1234",),
            activity_records=[player_activity],
            results=[raw_result("A1234")],
        )
        body = render_command_centre_email(
            reporting_state=state,
            run_label="Recovery Run",
            run_id="101",
            started_at="2026-12-09T06:00:00",
            finished_at="2026-12-09T06:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[],
            morning_primary=False,
        )
        self.assertNotIn("Pending Progression inspections", body)
        self.assertNotIn("Overlay blocked safe inspection", body)
        self.assertNotIn("Snowflake Wallet", body)
        self.assertNotIn("6 Snowflakes", body)

    def test_pending_retries_show_full_player_id_and_exact_reward(self):
        state = merge()
        body = render_command_centre_email(
            reporting_state=state,
            run_label="Recovery Run",
            run_id="101",
            started_at="2026-12-09T06:00:00",
            finished_at="2026-12-09T06:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 1},
            outstanding_bot_followups=[{
                "player_id": "A1234",
                "player_id_last4": "1234",
                "display_name": "Player A",
                "targets": ["Gold Daily"],
                "status": "Saved target",
                "source_run_label": "Primary Run",
            }],
            morning_primary=False,
        )
        self.assertIn("…1234", body)
        self.assertNotIn("A1234", body)
        self.assertIn("Gold Daily", body)
        self.assertIn("Issues / Retries", body)
        self.assertNotIn("Pending bot retries", body)

    def test_copy_report_cta_is_only_rendered_for_morning_primary(self):
        state = merge(ids=("A1234",))
        with patch.dict("os.environ", {"GITHUB_REPOSITORY": "fr3ak2511/CS-Rewards-Bot"}):
            morning = render_command_centre_email(
                reporting_state=state, run_label="Primary Run", run_id="100",
                started_at="2026-12-09T05:35:00", finished_at="2026-12-09T06:05:00",
                counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
                outstanding_bot_followups=[], morning_primary=True,
            )
            recovery = render_command_centre_email(
                reporting_state=state, run_label="Recovery Run", run_id="101",
                started_at="2026-12-09T06:00:00", finished_at="2026-12-09T06:05:00",
                counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
                outstanding_bot_followups=[], morning_primary=False,
            )
        self.assertNotIn("full Copy Report", morning)
        self.assertNotIn("full Copy Report", recovery)

    def test_stream_baselines_advance_only_after_successful_delivery(self):
        state = merge(ids=("A1234",))
        sent = []

        def fake_send(body, subject, **kwargs):
            sent.append((subject, kwargs))
            # Command Centre succeeds; first PP email deliberately fails.
            return kwargs["artifact_name"] == "email_1_command_centre"

        result = dispatch_reporting_emails(
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"),
            activity_records=[activity()],
            previous_reporting_state=None,
            portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-09"}},
            send_email=fake_send,
        )
        self.assertTrue(result["command_centre_sent"])
        self.assertIn("progression_loyalty", result["failed_streams"])
        self.assertNotIn("progression_loyalty", result["reporting_state"].get("stream_cursors", {}))
        self.assertTrue(sent[0][1]["attach_mobile_image"])
        self.assertEqual(result["processed_count"], 1)

    def test_mail1_shared_snowflake_manual_uses_immediate_observation(self):
        previous = merge(
            ids=("A1234",),
            reset_date="2026-12-10",
            run_id="99",
        )
        current = merge(
            ids=("A1234",),
            reset_date="2026-12-10",
            run_id="100",
        )
        key = account_key("A1234")
        previous["accounts"][key]["events"] = {"programs": {
            "new-year-2027": {
                "cycle_key": "new-year-2027-daily",
                "balance": 3,
                "tiers": {
                    "daily-snowflake": {
                        "status": "available",
                        "threshold": 1,
                    },
                },
            },
        }}
        current["accounts"][key]["events"] = {"programs": {
            "new-year-2027": {
                "program_id": "new-year-2027",
                "name": "New Year 2027",
                "cycle_key": "new-year-2027-daily",
                "linkage_basis": "owner_confirmed_shared_claim_state_on_store_and_event_page",
                "observed_run_id": "100",
                "tiers": {
                    "daily-snowflake": {
                        "reward_id": "daily-snowflake",
                        "source": "portal_dom_store_promotion_owner_confirmed",
                        "status": "portal_claimed",
                        "observed_run_id": "100",
                        "reward": ["Daily Snowflake"],
                    },
                },
            },
        }}
        body = render_command_centre_email(
            reporting_state=current,
            previous_reporting_state=previous,
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-10T05:35:00",
            finished_at="2026-12-10T06:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[],
            morning_primary=True,
            activity_records=[],
        )
        self.assertIn("👾 Temporary Events</span><strong>1/1", body)
        self.assertIn("🕹️ Manual Claims · 1", body)
        self.assertIn("New Year 2027 · Daily Snowflake", body)


    def test_mail1_pending_manual_rows_dedupe_by_cycle_not_display_label(self):
        state = merge(
            ids=("A1234",),
            activity_records=[activity()],
            run_id="100",
        )
        account = state["accounts"][account_key("A1234")]
        suffix = account["player_id_last4"]
        name = account["display_name"]
        pending = [
            {
                "dedupe_key": hashlib.sha256(b"daily-cycle-1").hexdigest(),
                "dedupe_identity": "daily:account-hash:2026-12-09",
                "display_name": name,
                "player_id_last4": suffix,
                "reward": "Gold Daily",
                "evidence": "Portal shows Claimed in daily reset 09-Dec.",
            },
            {
                "dedupe_key": hashlib.sha256(b"daily-cycle-1-duplicate").hexdigest(),
                "dedupe_identity": "daily:account-hash:2026-12-09",
                "display_name": name,
                "player_id_last4": suffix,
                "reward": "Gold Daily",
                "evidence": "Duplicate observation from the same cycle.",
            },
            {
                "dedupe_key": hashlib.sha256(b"daily-cycle-2").hexdigest(),
                "dedupe_identity": "daily:account-hash:2026-12-10",
                "display_name": name,
                "player_id_last4": suffix,
                "reward": "Gold Daily",
                "evidence": "Portal shows Claimed in daily reset 10-Dec.",
            },
        ]
        records = []
        body = render_command_centre_email(
            reporting_state=state,
            previous_reporting_state=state,
            pending_manual_claims=pending,
            manual_claim_records=records,
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-10T05:35:00",
            finished_at="2026-12-10T06:05:00",
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            outstanding_bot_followups=[],
            morning_primary=True,
            activity_records=[],
        )
        self.assertIn("🕹️ Manual Claims · 2", body)
        # Stable cycle identity suppresses a duplicate observation but keeps
        # a later reset's claim distinct even when the display label is equal.
        self.assertEqual([item["dedupe_identity"] for item in records], [
            "daily:account-hash:2026-12-09",
            "daily:account-hash:2026-12-10",
        ])
        self.assertEqual(
            [item["dedupe_key"] for item in records],
            [
                hashlib.sha256("daily:account-hash:2026-12-09".encode()).hexdigest(),
                hashlib.sha256("daily:account-hash:2026-12-10".encode()).hexdigest(),
            ],
        )


    def test_mail1_manual_claims_survive_failed_primary_delivery_and_backup_state_advance(self):
        def loyalty_activity(daily_state, store_state, tier_status, lp):
            row = activity(
                daily_state=daily_state,
                store_state=store_state,
                lp_balance=lp,
            )
            row["loyalty_profile"].update({
                "cycle_key": "loyalty-2026-12",
                "cycle_identity_available": True,
                "tiers": [{
                    "tier_key": "silver-100",
                    "identity_unique": True,
                    "tier_name": "Silver",
                    "threshold": 100,
                    "status": tier_status,
                }],
            })
            return row

        baseline = merge(
            ids=("A1234",),
            activity_records=[loyalty_activity(
                "available_not_claimed", "available", "locked", 90,
            )],
            run_id="99",
        )
        portal_claimed = [loyalty_activity(
            "portal_claimed", "already_claimed", "delivered", 110,
        )]

        failed_mail = []
        def fail_primary_mail1(body, subject, **kwargs):
            failed_mail.append((body, subject, kwargs))
            return kwargs.get("artifact_name") != "email_1_command_centre"

        first = dispatch_reporting_emails(
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"),
            activity_records=portal_claimed,
            previous_reporting_state=baseline,
            portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-09"}},
            send_email=fail_primary_mail1,
        )
        self.assertFalse(first["command_centre_sent"])
        failed_body = next(
            item[0] for item in failed_mail
            if item[2].get("artifact_name") == "email_1_command_centre"
        )
        self.assertIn("🕹️ Manual Claims · 3", failed_body)
        self.assertIn("Loyalty · Silver (100 LP)", failed_body)
        self.assertEqual(len(first["pending_manual_claims"]), 3)
        # Secondary streams acknowledge independently; Mail 1's failed send
        # does not roll their cursors back or mark the command-centre cursor.
        failed_cursors = first["reporting_state"].get("stream_cursors", {})
        self.assertNotIn("command_centre", failed_cursors)
        self.assertIn("progression_loyalty", failed_cursors)
        self.assertIn("temporary_rewards_all", failed_cursors)

        backup = dispatch_reporting_emails(
            run_label="Afternoon Full Run #1",
            run_id="101",
            started_at="2026-12-09T12:05:00",
            finished_at="2026-12-09T12:20:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"),
            activity_records=portal_claimed,
            previous_reporting_state=first["reporting_state"],
            pending_manual_claims=first["pending_manual_claims"],
            portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-09"}},
            send_email=lambda body, subject, **kwargs: True,
        )
        self.assertFalse(backup["report_run_classification"]["morning_primary"])
        self.assertEqual(backup["pending_manual_claims"], first["pending_manual_claims"])
        self.assertEqual(len(backup["pending_manual_claims"]), 3)
        self.assertIn("Loyalty · Silver (100 LP)", [x["reward"] for x in backup["pending_manual_claims"]])

        retry_mail = []
        def capture_retry(body, subject, **kwargs):
            retry_mail.append((body, subject, kwargs))
            return True

        retry = dispatch_reporting_emails(
            run_label="Primary Run",
            run_id="102",
            started_at="2026-12-10T05:35:00",
            finished_at="2026-12-10T06:05:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"),
            activity_records=portal_claimed,
            previous_reporting_state=backup["reporting_state"],
            pending_manual_claims=first["pending_manual_claims"],
            portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-09"}},
            send_email=capture_retry,
        )
        self.assertTrue(retry["command_centre_sent"])
        self.assertEqual(len(retry["pending_manual_claims"]), 3)
        retry_body = next(
            item[0] for item in retry_mail
            if item[2].get("artifact_name") == "email_1_command_centre"
        )
        self.assertIn("🕹️ Manual Claims · 3", retry_body)
        self.assertIn("Loyalty · Silver (100 LP)", retry_body)

        # Once the primary Mail 1 succeeds, the caller clears the outbox;
        # the next run must not repeat the already acknowledged rows.
        next_mail = []
        dispatch_reporting_emails(
            run_label="Primary Run",
            run_id="103",
            started_at="2026-12-11T05:35:00",
            finished_at="2026-12-11T06:05:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"),
            activity_records=portal_claimed,
            previous_reporting_state=retry["reporting_state"],
            pending_manual_claims=[],
            portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-09"}},
            send_email=lambda body, subject, **kwargs: (
                next_mail.append((body, subject, kwargs)) or True
            ),
        )
        next_body = next(
            item[0] for item in next_mail
            if item[2].get("artifact_name") == "email_1_command_centre"
        )
        self.assertIn("🕹️ Manual Claims · 0", next_body)
        self.assertNotIn("Gold Daily", next_body)


    def test_failed_secondary_email_retries_until_delivery_then_stops_repeating(self):
        first = dispatch_reporting_emails(
            run_label="Primary Run",
            run_id="100",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"),
            activity_records=[activity()],
            previous_reporting_state=None,
            portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-09"}},
            send_email=lambda body, subject, **kwargs: kwargs["artifact_name"] == "email_1_command_centre",
        )
        self.assertIn("progression_loyalty", first["failed_streams"])
        self.assertNotIn("progression_loyalty", first["reporting_state"]["stream_cursors"])

        sent = []
        def recover_send(body, subject, **kwargs):
            sent.append(kwargs["artifact_name"])
            return True

        second = dispatch_reporting_emails(
            run_label="Afternoon Full Run #1",
            run_id="101",
            started_at="2026-12-09T12:05:00",
            finished_at="2026-12-09T12:20:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"),
            activity_records=[activity()],
            previous_reporting_state=first["reporting_state"],
            portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-09"}},
            send_email=recover_send,
        )
        self.assertEqual(sent, ["email_backup_continuation"])
        self.assertIn(
            "progression_loyalty",
            second["reporting_state"]["stream_cursors"],
        )
        next_prepared = prepare_reporting_streams(
            reporting_state=second["reporting_state"],
            run_label="Evening Full Run #2",
            run_id="102",
            observed_at="2026-12-09T18:20:00",
        )
        self.assertFalse(any(x["stream"] == "progression_loyalty" for x in next_prepared["messages"]))

    def test_primary_has_three_mail_chains_and_dashboard_is_executive_only(self):
        promos = [
            {
                "key": "promo-a", "campaign_id": "campaign-a", "title": "Free Snowflake A",
                "status": "claimed_this_run", "source": "portal_dom_store_promotion",
                "button_text": "Claim", "card_text": "Free Snowflake A",
            },
            {
                "key": "promo-b", "campaign_id": "campaign-b", "title": "Free Snowflake B",
                "status": "available", "source": "portal_dom_store_promotion",
                "button_text": "Free", "card_text": "Free Snowflake B",
            },
        ]
        result = {
            **raw_result("A1234"),
            "promotion_scan_completed": True,
            "promotion_summary_observations": promos,
            "promotions_observed": promos,
        }
        sent = []
        def capture(body, subject, **kwargs):
            sent.append((body, subject, kwargs))
            return True

        output = dispatch_reporting_emails(
            run_label="Primary Run",
            run_id="200",
            started_at="2026-12-10T05:35:00",
            finished_at="2026-12-10T06:05:00",
            results=[result],
            counts={
                "claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0,
                "promotional_claims_made": 1,
            },
            roster=roster("A1234"),
            activity_records=[activity(daily_state="portal_claimed", store_state="already_claimed", lp_observed="2026-12-10T06:05:00")],
            previous_reporting_state=None,
            portal_claim_audit={
                "observations": {
                    "prior-pp-claim": {
                        "player_id": "A1234",
                        "reward_category": "Progression",
                        "reward_name": "Milestone 100",
                        "reward_key": "milestone-100",
                        "actor": "player",
                        "attribution_basis": "two_actor_model",
                        "cycle_scope": "progression",
                        "cycle_key": "progression-cycle-1",
                        "reset_date": "2026-12-10",
                    }
                }
            },
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-10"}},
            send_email=capture,
        )
        artifacts = [item[2]["artifact_name"] for item in sent]
        self.assertEqual(
            artifacts,
            ["email_1_command_centre", "email_progression_loyalty", "email_3_temporary_rewards"],
        )
        self.assertEqual([item[2]["attach_mobile_image"] for item in sent], [True, False, False])
        self.assertIn("🎮 CS Hub | 10 Dec | Primary Full Run | 1/1 Accounts", sent[0][1])
        self.assertIn("Rewards Run Report", sent[0][0])
        self.assertIn("🎮 Accounts Processed", sent[0][0])
        self.assertNotIn("All configured accounts", sent[0][0])
        self.assertNotIn("Pending bot retries", sent[0][0])
        self.assertIn("Free Snowflake A", sent[2][0])
        self.assertIn("Free Snowflake B", sent[2][0])
        self.assertIn("🕹️ Manual Claims", sent[0][0])
        self.assertNotIn("Portal says claimed · actor unknown", sent[0][0])
        self.assertNotIn("Milestone 100", sent[0][0])
        self.assertNotIn("Player-attributed (inferred)", sent[0][0])
        self.assertNotIn("Snowflake Wallet", sent[0][0])
        self.assertIn("👾 Temporary Events", sent[0][0])
        self.assertTrue(output["command_centre_sent"])
        emit_ci_email_previews(sent)

    def test_dashboard_daily_store_are_confirmed_reset_cycle_coverage_fractions(self):
        reset_date = "2026-12-11"
        state = {
            "configured_account_keys": ["a", "b", "c"],
            "reset_date": reset_date,
            "accounts": {
                "a": {"last_run_id": "900", "display_name": "Player A", "player_id_last4": "A001",
                      "daily": {"state": "claimed_by_bot", "reset_date": reset_date},
                      "store": {
                          "Gold Daily": {"state": "new_claim_confirmed", "reset_date": reset_date},
                          "Cash Daily": {"state": "already_claimed", "reset_date": reset_date},
                          "Luckyloon Daily": {"state": "available", "reset_date": reset_date}}},
                "b": {"last_run_id": "900", "display_name": "Player B", "player_id_last4": "B002",
                      "daily": {"state": "portal_claimed", "reset_date": reset_date},
                      "store": {
                          "Gold Daily": {"state": "claimed_by_bot_prior_cycle", "reset_date": reset_date},
                          "Cash Daily": {"state": "new_claim_confirmed", "reset_date": reset_date},
                          "Luckyloon Daily": {"state": "claim_unconfirmed", "reset_date": reset_date}}},
                "c": {"last_run_id": "900", "display_name": "Player C", "player_id_last4": "C003",
                      "daily": {"state": "claimed_by_bot", "reset_date": "2026-12-10"},
                      "store": {
                          "Gold Daily": {"state": "new_claim_confirmed", "reset_date": "2026-12-10"},
                          "Cash Daily": {"state": "already_claimed", "reset_date": "2026-12-10"},
                          "Luckyloon Daily": {"state": "already_claimed", "reset_date": "2026-12-10"}}},
            },
        }
        body = render_command_centre_email(
            reporting_state=state, run_label="Primary Run", run_id="900",
            started_at="2026-12-11T05:35:00", finished_at="2026-12-11T06:05:00",
            counts={"category_counts": {"daily": 99, "store": 999}},
            outstanding_bot_followups=[], morning_primary=True,
        )
        self.assertIn("🎁 Daily", body)
        self.assertIn("<strong>2/3</strong>", body)
        self.assertIn("🧰 Store", body)
        self.assertIn("<strong>4/9</strong>", body)
        self.assertIn("A reset rollover or first observation of Claimed is not enough.", body)

    def test_recovery_email_includes_resolved_unresolved_and_deferred_targets(self):
        primary = dispatch_reporting_emails(
            run_label="Primary Run", run_id="600",
            started_at="2026-12-11T05:35:00", finished_at="2026-12-11T06:05:00",
            results=[raw_result("PLAYER1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("PLAYER1234"), activity_records=[activity()],
            previous_reporting_state=None, portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-11"}},
            send_email=lambda *args, **kwargs: True,
        )
        recovery_result = {
            **raw_result("PLAYER1234"),
            "immediate_recovery": {
                "attempted": True, "status": "unresolved",
                "categories": ["Daily Reward", "Store Cash Daily"],
                "resolved_categories": ["Daily Reward"],
                "unresolved_categories": ["Store Cash Daily"],
                "deferred_checks": ["Progression eligibility after Store recovery"],
                "recovered_claims": 1, "reason": "Store Cash Daily remains unconfirmed.",
            },
        }
        sent = []
        result = dispatch_reporting_emails(
            run_label="Recovery Run", run_id="601",
            started_at="2026-12-11T06:06:00", finished_at="2026-12-11T06:10:00",
            results=[recovery_result],
            counts={"claims_made": 1, "actual_failures": 0, "unconfirmed_claims": 1},
            roster=roster("PLAYER1234"), activity_records=[activity(lp_balance=125)],
            previous_reporting_state=primary["reporting_state"], portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-11"}},
            recovery_mode=True,
            send_email=lambda body, subject, **kwargs: sent.append((body, subject, kwargs)) or True,
        )
        self.assertTrue(result["command_centre_sent"])
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][2]["artifact_name"], "email_backup_continuation")
        body = sent[0][0]
        self.assertIn("Immediate Recovery Outcomes", body)
        self.assertIn("Daily Reward", body)
        self.assertIn("Store Cash Daily", body)
        self.assertIn("<strong>Still pending</strong>", body)
        self.assertNotIn("Confirmed / resolved:", body)
        self.assertNotIn("Still unresolved:", body)
        self.assertNotIn("Deferred:", body)
        self.assertNotIn("Store Cash Daily remains unconfirmed.", body)
        self.assertIn("1 new claim(s) portal-confirmed", body)
        self.assertIn("Progression + Loyalty Intelligence", body)
        self.assertIn("125", body)
        self.assertNotIn("inspection attempts", body.casefold())
        self.assertNotIn("same outcome", body.casefold())
        self.assertNotIn("Inspection observed", body)
        self.assertNotIn("Current tier:", body)
        self.assertNotIn("Next tier threshold:", body)
        self.assertIn("…1234", body)
        self.assertNotIn("PLAYER1234", body)
        self.assertNotIn("No reportable changes", body)

    def test_backup_sends_one_continuation_email_not_separate_detail_streams(self):
        first = dispatch_reporting_emails(
            run_label="Primary Run", run_id="300",
            started_at="2026-12-10T05:35:00", finished_at="2026-12-10T06:05:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"), activity_records=[activity(lp_observed="2026-12-10T06:05:00")],
            previous_reporting_state=None, portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-10"}},
            send_email=lambda *args, **kwargs: True,
        )
        sent = []
        second = dispatch_reporting_emails(
            run_label="Afternoon Full Run #1", run_id="301",
            started_at="2026-12-10T12:05:00", finished_at="2026-12-10T12:20:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"), activity_records=[activity(lp_balance=125, lp_observed="2026-12-10T12:20:00")],
            previous_reporting_state=first["reporting_state"], portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-10"}},
            report_activity_comparison_html=render_report_activity_comparison({
                "status": "available",
                "baseline": {"run_label": "Primary Run", "timestamp": "2026-12-10T06:05:00"},
                "accounts_compared": 1,
                "reward_changes": [{
                    "account": "Name",
                    "suffix": "1234",
                    "category": "Daily",
                    "reward": "Daily Reward",
                    "previous": "not_checked",
                    "current": "portal_claimed_actor_unknown",
                }],
                "balance_changes": [],
            }),
            send_email=lambda body, subject, **kwargs: sent.append((body, subject, kwargs)) or True,
        )
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][2]["artifact_name"], "email_backup_continuation")
        self.assertFalse(sent[0][2]["attach_mobile_image"])
        self.assertIn("Already claimed before bot check · actor unknown", sent[0][0])
        self.assertIn("Name · …1234", sent[0][0])
        self.assertTrue(second["command_centre_sent"])
        emit_ci_email_previews(sent)
        self.assertEqual(
            second["reporting_state"]["stream_cursors"]["command_centre"]["last_successful_run_id"],
            "301",
        )

    def test_no_change_backup_sends_one_short_confirmation(self):
        primary_sent = []
        first = dispatch_reporting_emails(
            run_label="Primary Run", run_id="350",
            started_at="2026-12-10T05:35:00", finished_at="2026-12-10T06:05:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"), activity_records=[activity()],
            previous_reporting_state=None, portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-10"}},
            send_email=lambda body, subject, **kwargs: primary_sent.append(kwargs["artifact_name"]) or True,
        )
        self.assertEqual(
            primary_sent,
            ["email_1_command_centre", "email_progression_loyalty", "email_3_temporary_rewards"],
        )
        sent = []
        second = dispatch_reporting_emails(
            run_label="Evening Full Run #2", run_id="351",
            started_at="2026-12-10T18:05:00", finished_at="2026-12-10T18:20:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"), activity_records=[activity()],
            previous_reporting_state=first["reporting_state"], portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-10"}},
            send_email=lambda body, subject, **kwargs: sent.append((body, subject, kwargs)) or True,
        )
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][2]["artifact_name"], "email_backup_continuation")
        self.assertIn("No reportable changes", sent[0][0])
        self.assertNotIn("Daily Reward", sent[0][0])
        self.assertTrue(second["command_centre_sent"])
        emit_ci_email_previews(sent)

        rerun_sent = []
        rerun = dispatch_reporting_emails(
            run_label="Evening Full Run #2", run_id="351",
            started_at="2026-12-10T18:05:00", finished_at="2026-12-10T18:20:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"), activity_records=[activity()],
            previous_reporting_state=second["reporting_state"], portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-10"}},
            send_email=lambda body, subject, **kwargs: rerun_sent.append((body, subject, kwargs)) or True,
        )
        self.assertTrue(rerun["command_centre_sent"])
        self.assertEqual(rerun_sent, [])

    def test_failed_backup_does_not_advance_reporting_baselines(self):
        first = dispatch_reporting_emails(
            run_label="Primary Run", run_id="400",
            started_at="2026-12-10T05:35:00", finished_at="2026-12-10T06:05:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"), activity_records=[activity()],
            previous_reporting_state=None, portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-10"}},
            send_email=lambda *args, **kwargs: True,
        )
        before = first["reporting_state"]["stream_cursors"]["command_centre"]["last_successful_run_id"]
        failed = dispatch_reporting_emails(
            run_label="Afternoon Full Run #1", run_id="401",
            started_at="2026-12-10T12:05:00", finished_at="2026-12-10T12:20:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"), activity_records=[activity(lp_balance=140)],
            previous_reporting_state=first["reporting_state"], portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={"daily_cycle_email_summary": {"reset_date": "2026-12-10"}},
            send_email=lambda *args, **kwargs: False,
        )
        self.assertFalse(failed["command_centre_sent"])
        self.assertEqual(
            failed["reporting_state"]["stream_cursors"]["command_centre"]["last_successful_run_id"],
            before,
        )

    def test_unknown_run_never_sends_any_email(self):
        called = []
        result = dispatch_reporting_emails(
            run_label="Unknown Scheduled Run",
            run_id="100",
            started_at="2026-12-09T05:35:00",
            finished_at="2026-12-09T06:05:00",
            results=[raw_result("A1234")],
            counts={"claims_made": 0, "actual_failures": 0, "unconfirmed_claims": 0},
            roster=roster("A1234"),
            activity_records=[activity()],
            previous_reporting_state=None,
            portal_claim_audit=None,
            outstanding_bot_followups=[],
            meta={},
            send_email=lambda *args, **kwargs: called.append(True),
        )
        self.assertFalse(result["reporting_allowed"])
        self.assertEqual(called, [])


    def test_grenade_health_summary_separates_fresh_red_stale_and_missing(self):
        state = {
            "configured_account_keys": ["a", "b", "c", "d"],
            "accounts": {
                "a": {
                    "display_name": "Green Player", "player_id_last4": "1001",
                    "progression": {"grenades": {
                        "available": True, "count": 75, "minimum": 72,
                        "status": "pass", "freshness": "Fresh · captured in this run",
                        "observed_run_id": "900",
                    }},
                },
                "b": {
                    "display_name": "Red Player", "player_id_last4": "1002",
                    "progression": {"grenades": {
                        "available": True, "count": 66, "minimum": 72,
                        "status": "below_minimum", "freshness": "Fresh · captured in this run",
                        "observed_run_id": "900",
                    }},
                },
                "c": {
                    "display_name": "Stale Player-…1003", "player_id_last4": "1003",
                    "progression": {"grenades": {
                        "available": True, "count": 166, "minimum": 150,
                        "status": "pass", "freshness": "Carried forward",
                        "observed_run_id": "899",
                        "observed_date": "2026-12-10",
                    }},
                },
                "d": {
                    "display_name": "Missing Player", "player_id_last4": "1004",
                    "progression": {"grenades": {
                        "available": False, "count": None, "status": "not_captured",
                        "freshness": "Not captured",
                    }},
                },
            },
        }
        body = _grenade_health_html(state, "900")
        self.assertIn("Fresh readings 2/4", body)
        self.assertIn("🟢 1 on track", body)
        self.assertIn("🔴 1 below minimum", body)
        self.assertIn("🟡 2 not verified", body)
        self.assertNotIn("Green Player · …1001", body)  # Green accounts stay in the summary only.
        self.assertIn("Red Player · …1002", body)
        self.assertIn("Stale Player-…1003", body)
        self.assertNotIn("Stale Player-…1003 · …1003", body)
        self.assertIn("last observed 2026-12-10", body)
        self.assertIn("Missing Player · …1004", body)
        self.assertIn("not a claim trigger", body)

    def test_pp_cell_uses_independent_balance_status_and_marks_carry_forward_stale(self):
        fresh_green = _render_pp_cell({
            "state": "checked_no_reward",
            "grenades": {
                "available": True, "count": 75, "minimum": 72,
                "status": "pass", "freshness": "Fresh · captured in this run",
                "observed_run_id": "900",
                "milestone": 186, "remaining": 111,
            },
        }, "900")
        fresh_red = _render_pp_cell({
            "state": "checked_no_reward",
            "grenades": {
                "available": True, "count": 66, "minimum": 72,
                "status": "below_minimum", "freshness": "Fresh · captured in this run",
                "observed_run_id": "900",
            },
        }, "900")
        stale = _render_pp_cell({
            "state": "checked_no_reward",
            "grenades": {
                "available": True, "count": 166, "minimum": 150,
                "status": "pass", "freshness": "Carried forward",
                "observed_run_id": "899",
                "observed_date": "2026-12-10",
                "milestone": 186, "remaining": 20,
            },
        }, "900")
        missing = _render_pp_cell({
            "state": "not_checked",
            "grenades": {"available": False, "count": None, "status": "not_captured"},
        }, "900")
        self.assertIn("🟢 ON TRACK", fresh_green)
        self.assertIn("75 Grenades · daily minimum 72", fresh_green)
        self.assertIn("🔴 BELOW MINIMUM", fresh_red)
        self.assertIn("short 6", fresh_red)
        self.assertIn("🟡 STALE", stale)
        self.assertIn("historical only", stale)
        self.assertIn("last observed 2026-12-10", stale)
        self.assertIn("Next milestone at last check 186 · 20 remaining", stale)
        self.assertIn("🟡 NOT VERIFIED", missing)

    def test_first_purchaser_pack_is_excluded_from_event_reward_snapshots(self):
        state = {
            "accounts": {
                _account_key("PLAYER1234"): {
                    "player_id_last4": "1234",
                    "display_name": "Player",
                    "events": {
                        "programs": {
                            "winter-event": {
                                "program_id": "winter-event",
                                "name": "Winter Festival",
                                "status": "active",
                                "tiers": {
                                    "1": {
                                        "threshold": 1,
                                        "reward": ["First Purchaser Pack"],
                                        "status": "available",
                                        "source": "portal_event_rewards",
                                        "observed_at": "2026-12-10T06:00:00",
                                    },
                                    "2": {
                                        "threshold": 2,
                                        "reward": ["Daily Snowflake"],
                                        "status": "available",
                                        "source": "portal_event_rewards",
                                        "observed_at": "2026-12-10T06:00:00",
                                    },
                                },
                            }
                        }
                    },
                }
            }
        }

        snapshot = _temporary_snapshot(state, now_epoch=0)

        self.assertNotIn("First Purchaser Pack", str(snapshot))
        self.assertIn("Daily Snowflake", str(snapshot))



class BackupDedupTests(unittest.TestCase):
    def test_backup_comparison_keeps_daily_store_and_balances_but_defers_owned_categories(self):
        source = """<table>
        <tr><th>Reward</th><th>State</th><th>Accounts</th></tr>
        <tr><td><strong>Daily</strong><br>Daily Reward</td><td>Available</td><td>Player A</td></tr>
        <tr><td><strong>Store</strong><br>Gold Daily</td><td>Claimed</td><td>Player B</td></tr>
        <tr><td><strong>Progression</strong><br>Progression inspection</td><td>Pending</td><td>Player C</td></tr>
        <tr><td><strong>Loyalty</strong><br>Grand Master</td><td>Locked</td><td>Player D</td></tr>
        <tr><td><strong>Promotions</strong><br>Daily Snowflake</td><td>Claimed</td><td>Player E</td></tr>
        <tr><td><strong>Event Rewards</strong><br>Winter Tier</td><td>Available</td><td>Player F</td></tr>
        </table>
        <table><tr><td><strong>Snowflakes</strong></td><td>5 → 8 (+3)</td><td>Player G</td></tr></table>"""
        rendered = _backup_activity_delta(source, dedicated_pp=True, dedicated_temporary=True)
        self.assertIn("Daily Reward", rendered)
        self.assertIn("Gold Daily", rendered)
        self.assertIn("Snowflakes", rendered)
        for duplicate in ("Progression inspection", "Grand Master", "Daily Snowflake", "Winter Tier"):
            self.assertNotIn(duplicate, rendered)

    def test_backup_comparison_retains_pp_and_temporary_when_dedicated_stream_missing(self):
        source = "<tr><td><strong>Loyalty</strong><br>Tier</td></tr><tr><td><strong>Event Rewards</strong><br>Tier</td></tr>"
        rendered = _backup_activity_delta(source, dedicated_pp=False, dedicated_temporary=False)
        self.assertIn("Loyalty", rendered)
        self.assertIn("Event Rewards", rendered)


if __name__ == "__main__":
    unittest.main()
