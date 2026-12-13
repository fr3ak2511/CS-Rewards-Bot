import base64
import hashlib
import json
import os
import tempfile
import unittest
from email import message_from_bytes
from email.policy import default
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from report_export import build_copyable_report
from loyalty_rewards import claim_loyalty_rewards
from account_activity_report import (
    build_account_activity_records,
    summarize_account_activity,
    summarize_attention_classifications,
    report_visible_confirmed_claim_total,
)

from master_claimer import (
    _current_reset_date,
    _loyalty_program_report_payload,
    _full_claim_recovery_candidate,
    _result_needs_recovery,
    _issue_identity_label,
    _portal_claim_reset_day_count,
    build_preexisting_portal_claim_section,
    build_standard_attention_section,
    build_deferred_checks_section,
    record_preexisting_portal_claim,
    record_player_display_name,
    _clear_promotion_unconfirmed_attempt,
    _record_promotion_history,
    _player_claim_total,
    _promotion_detail_worthy,
    _attach_reportable_promotion_activity,
    _record_full_claim_coverage,
    _recovery_targets_from_result,
    build_outstanding_bot_followups,
    _mark_daily_recovery_slot_attempt,
    _preserve_queued_progression_state,
    _run_queued_progression_inspection,
    _progression_claim_snapshot,
    _reset_progression_diagnostic_rail_to_start,
    process_player_progression_only,
    _attach_progression_queue_observability,
    _summary_counts,
    _full_claim_efficiency,
    _full_claim_efficiency_reason,
    build_email,
    build_email_subject,
    build_run_reconciliation_email_section,
    determine_run_context,
    _is_legacy_promotional_backup_run,
    build_event_rewards_section,
    build_promotional_section,
    render_mobile_report_png,
    _build_report_email_message,
    send_email,
    get_ist_time,
    write_run_summary,
    _record_progression_inspection_snapshot,
    _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER,
    advance_mail1_reporting_state,
    build_mail1_manual_comparison_snapshot,
)


class ClaimCountAndEmailReportingTests(unittest.TestCase):

    def test_mail1_acknowledgement_advances_only_after_successful_primary_mail(self):
        previous = {"run_id": "old"}
        current = {
            "run_id": "new",
            "reset_date": "2026-12-13",
            "accounts": {
                "hash-a": {
                    "daily": {"state": "portal_claimed", "reset_date": "2026-12-13", "verbose": "x"},
                    "store": {"Gold Daily": {"state": "already_claimed", "reset_date": "2026-12-13", "noise": True}},
                    "promotions": {"items": {
                        "new-year": {
                            "status": "portal_claimed", "key": "snowflake-daily",
                            "reward_id": "snowflake-daily", "campaign_id": "new-year",
                            "cycle_key": "2026-12-13", "cycle_scope": "daily_reset",
                            "bot_confirmed": False, "verbose": "x",
                        },
                    }},
                    "events": {"programs": {
                        "new-year": {
                            "cycle_key": "2026-12-13", "balance": 4, "linkage_basis": "not-needed",
                            "tiers": {
                                "snowflake-daily": {
                                    "status": "available", "threshold": 1,
                                    "bot_confirmed": False, "attribution": "unknown", "noise": True,
                                },
                            },
                        },
                    }},
                    "loyalty": {"profile": {"tiers": [{"tier_key": "silver"}]}},
                },
            },
        }
        meta = {"mail1_reporting_state": previous}

        failed_primary = {
            "command_centre_sent": False,
            "report_run_classification": {"morning_primary": True},
            "reporting_state": current,
        }
        self.assertFalse(advance_mail1_reporting_state(meta, failed_primary))
        self.assertIs(meta["mail1_reporting_state"], previous)

        successful_backup = {
            "command_centre_sent": True,
            "report_run_classification": {"morning_primary": False},
            "reporting_state": current,
        }
        self.assertFalse(advance_mail1_reporting_state(meta, successful_backup))
        self.assertIs(meta["mail1_reporting_state"], previous)

        successful_primary = {
            "command_centre_sent": True,
            "report_run_classification": {"morning_primary": True},
            "reporting_state": current,
        }
        self.assertTrue(advance_mail1_reporting_state(meta, successful_primary))
        compact = meta["mail1_reporting_state"]
        self.assertEqual(compact["reset_date"], "2026-12-13")
        self.assertEqual(compact["snapshot_version"], 1)
        self.assertEqual(compact["accounts"]["hash-a"]["daily"], {
            "state": "portal_claimed", "reset_date": "2026-12-13",
        })
        self.assertEqual(compact["accounts"]["hash-a"]["store"]["Gold Daily"], {
            "state": "already_claimed", "reset_date": "2026-12-13",
        })
        self.assertEqual(compact["accounts"]["hash-a"]["promotions"]["items"]["new-year"], {
            "status": "portal_claimed", "key": "snowflake-daily",
            "reward_id": "snowflake-daily", "campaign_id": "new-year",
            "cycle_key": "2026-12-13", "cycle_scope": "daily_reset",
            "bot_confirmed": False,
        })
        event_program = compact["accounts"]["hash-a"]["events"]["programs"]["new-year"]
        self.assertEqual(event_program["cycle_key"], "2026-12-13")
        self.assertEqual(event_program["balance"], 4)
        self.assertEqual(event_program["tiers"]["snowflake-daily"], {
            "status": "available", "threshold": 1,
            "bot_confirmed": False, "attribution": "unknown",
        })
        self.assertNotIn("linkage_basis", event_program)
        self.assertNotIn("loyalty", compact["accounts"]["hash-a"])
        self.assertNotIn("noise", compact["accounts"]["hash-a"]["store"]["Gold Daily"])
        self.assertNotIn("run_id", compact)
        self.assertLess(len(json.dumps(compact)), len(json.dumps(current)))


    def test_loyalty_report_payload_preserves_unique_tier_identity_and_claim_evidence(self):
        raw = {
            "status": "checked",
            "claimed_count": 1,
            "confirmed_tiers_this_run": [{
                "cycle_key": "loyalty-program:2026-12-26",
                "tier_key": "silver-100",
                "tier_name": "Silver",
                "threshold": 100,
                "verification": "delivered",
            }],
            "snapshot": {
                "status": "observed",
                "program_title": "Loyalty Program",
                "cycle_key": "loyalty-program:2026-12-26",
                "current_level": "Silver",
                "ends_in_text": "Ends in 20d",
                "observed_at": "2026-12-13T06:00:00+05:30",
                "lp_balance": {
                    "status": "observed",
                    "value": 110,
                    "next_level_threshold": 180,
                },
                "tiers": [{
                    "tier_key": "silver-100",
                    "identity_unique": True,
                    "tier_name": "Silver",
                    "tier_name_known": True,
                    "threshold": 100,
                    "status": "delivered",
                }],
            },
        }

        payload = _loyalty_program_report_payload(raw)
        self.assertTrue(payload["snapshot"]["tiers"][0]["identity_unique"])
        self.assertEqual(payload["confirmed_tiers_this_run"][0]["tier_key"], "silver-100")

        records = build_account_activity_records([{
            "pid": "LOYALTYPAYLOAD0001",
            "display_name": "Loyalty Payload Player",
            "status": "Success",
            "processing_mode": "full_claim",
            "has_loyalty": True,
            "loyalty": 1,
            "loyalty_program": payload,
        }])
        profile = records[0]["loyalty_profile"]
        self.assertTrue(profile["tiers"][0]["identity_unique"])
        self.assertEqual(profile["confirmed_tiers_this_run"][0]["tier_key"], "silver-100")
        self.assertEqual(profile["confirmed_tiers_this_run"][0]["verification"], "delivered")

    def test_queued_progression_inspection_guard_refuses_a_held_entry(self):
        held_entry = {
            "status": "deferred",
            "manual_attention_required": True,
            "manual_attention_reason": "owner review required",
        }
        stats = {}
        driver = object()
        with patch("master_claimer.claim_progression_program_rewards") as claim:
            result = _run_queued_progression_inspection(
                driver, "PLAYER0001", stats, held_entry
            )

        claim.assert_not_called()
        self.assertTrue(result["progression_deferred"])
        self.assertFalse(result["progression_claim_attempted"])
        self.assertFalse(result["progression_reinspection_attempted"])
        self.assertIn("owner-authorized audited release", result["progression_deferred_reason"])

    def test_progression_only_execution_blocks_manual_hold_before_browser_start(self):
        held_entry = {
            "status": "deferred",
            "manual_attention_required": True,
            "manual_attention_since": "2026-11-21T18:05:00+05:30",
            "manual_attention_reason": "owner review required",
        }
        with patch("master_claimer.create_driver") as create_driver, \
             patch("master_claimer.init_player_history") as init_history:
            result = process_player_progression_only(
                "PLAYER0001", False, False, held_entry,
                "Immediate Progression Recovery",
            )

        create_driver.assert_not_called()
        init_history.assert_not_called()
        self.assertEqual(result["status"], "Partial")
        self.assertTrue(result["progression_deferred"])
        self.assertFalse(result["progression_claim_attempted"])
        self.assertFalse(result["progression_reinspection_attempted"])
        self.assertIn("owner-authorized audited release", result["progression_deferred_reason"])

    def test_full_claim_efficiency_is_na_when_no_claims_were_eligible(self):
        cooldown_only = [
            {
                "pid": "COOLDOWN0001",
                "processing_mode": "full_claim",
                "status": "All Skipped (Cooldown)",
                "skipped_all": True,
                "possible": 0,
                "daily": 0,
                "store": 0,
                "store_temp": 0,
                "loyalty": 0,
            }
        ]
        self.assertIsNone(_full_claim_efficiency(cooldown_only))
        self.assertEqual(
            _full_claim_efficiency_reason(cooldown_only),
            "no_eligible_claims",
        )

    def test_zero_denominator_with_unresolved_followup_is_na_not_zero_percent(self):
        unresolved = [
            {
                "pid": "UNRESOLVED0001",
                "processing_mode": "full_claim",
                "status": "Partial",
                "retry_required": True,
                "fail_reason": "Saved target remains unconfirmed",
                "possible": 0,
                "daily": 0,
                "store": 0,
                "store_temp": 0,
                "loyalty": 0,
            }
        ]
        self.assertIsNone(_full_claim_efficiency(unresolved))
        self.assertEqual(
            _full_claim_efficiency_reason(unresolved),
            "no_eligible_claims_unresolved",
        )

    def test_full_claim_efficiency_remains_a_percentage_when_denominator_exists(self):
        measured = [
            {
                "pid": "MEASURED0001",
                "processing_mode": "full_claim",
                "status": "Partial",
                "possible": 4,
                "daily": 2,
                "store": 0,
                "store_temp": 0,
                "loyalty": 0,
            }
        ]
        self.assertEqual(_full_claim_efficiency(measured), 50.0)
        self.assertEqual(_full_claim_efficiency_reason(measured), "measured")

    def test_afternoon_and_evening_full_run_subjects_and_legacy_routing_are_explicit(self):
        started = datetime(2026, 12, 6, 12, 5)
        self.assertEqual(build_email_subject("Afternoon Full Run #1", started, 37, 37),
                         "🎮 CS Hub | 06 Dec | Afternoon Full Run #1 | 37/37 Accounts")
        self.assertEqual(build_email_subject("Evening Full Run #2", started, 37, 37),
                         "🎮 CS Hub | 06 Dec | Evening Full Run #2 | 37/37 Accounts")
        self.assertTrue(_is_legacy_promotional_backup_run("Promotional Check #1"))
        self.assertFalse(_is_legacy_promotional_backup_run("Afternoon Full Run #1"))
        self.assertFalse(_is_legacy_promotional_backup_run("Evening Full Run #2"))
        self.assertFalse(_is_legacy_promotional_backup_run("Afternoon Full Run #2"))
        self.assertFalse(_is_legacy_promotional_backup_run("Promotional Check #1", recovery_only_failed=True))
        with patch.dict("os.environ", {
            "EXTERNAL_PROMOTIONAL_BACKUP": "true",
            "EXTERNAL_PROMOTIONAL_SLOT": "2",
        }):
            self.assertEqual(determine_run_context(), ("Evening Full Run #2", 2))


    def test_full_roster_backup_email_reconciliation_uses_backup_scope(self):
        player = {
            "pid": "BACKUPPLAYER0001",
            "status": "Success",
            "processing_mode": "full_claim",
            "daily": 0, "store": 0, "store_temp": 0,
            "progression": 0, "loyalty": 0, "event_rewards": [],
        }
        section = build_run_reconciliation_email_section(
            [player], "Evening Full Run #2", 1
        )
        self.assertIn("Full-roster backup run", section)
        self.assertNotIn("Partial / mixed run", section)
        self.assertNotIn("does not certify a full-roster reward cycle", section)

    def test_loyalty_tier_clicks_are_blocked_without_programme_cycle_identity(self):
        button = object()
        class Driver:
            def __init__(self):
                self.visited = []
            def get(self, url):
                self.visited.append(url)
            def execute_script(self, script, *args):
                return {
                    "valid_page": True,
                    "url": "https://hub.vertigogames.co/loyalty-program",
                    "title": "Loyalty Program", "program_title": "Loyalty Program",
                    "ends_in_text": "", "profile_lp_text": "Iron 0/10 LP",
                    "current_level": "Iron", "lp_current": 0, "lp_next": 10,
                    "tiers": [{
                        "tier_key": "tier-iron", "tier_name": "Iron", "threshold": 10,
                        "status": "claimable", "button": button, "button_label": "claim",
                        "button_ready": True, "card_text": "Iron 10 LP Claim",
                    }],
                }
        driver = Driver()
        clicks = []
        result = claim_loyalty_rewards(
            driver, log=lambda _m: None, bypass_cloudflare=lambda _d: None,
            dismiss_popups=lambda _d: (True, ""),
            click_native=lambda _d, target: clicks.append(target) or True,
            on_preexisting_delivered=lambda *_a: None,
            on_confirmed_delivery=lambda *_a: None,
            sleep=lambda _s: None,
            observed_at=lambda: "2026-12-06T12:05:00+05:30",
        )
        self.assertEqual(driver.visited, ["https://hub.vertigogames.co/loyalty-program"])
        self.assertEqual(result["status"], "inspection_incomplete")
        self.assertEqual(result["reason"], "loyalty_program_cycle_identity_unavailable")
        self.assertEqual(result["snapshot"]["lp_balance"]["value"], 0)
        self.assertEqual(result["snapshot"]["tiers"][0]["status"], "claimable")
        self.assertEqual(clicks, [])

    def test_mobile_report_renderer_uses_phone_viewport_and_full_page_capture(self):
        fake_png = b"\x89PNG\r\n\x1a\n" + b"test-image-payload"

        class FakeDriver:
            def __init__(self):
                self.cdp_calls = []
                self.visited = None
                self.quit_called = False
            def execute_cdp_cmd(self, method, params):
                self.cdp_calls.append((method, params))
                if method == "Page.captureScreenshot":
                    return {"data": base64.b64encode(fake_png).decode("ascii")}
                return {}
            def get(self, url):
                self.visited = url
            def execute_script(self, script, *args):
                if "return Math.max(document.documentElement.scrollHeight" in script:
                    return 2400
                if "scrollHeight" in script:
                    return {"width": 430, "height": 2400}
                return "complete"
            def quit(self):
                self.quit_called = True

        fake = FakeDriver()
        with tempfile.TemporaryDirectory() as folder:
            html_path = Path(folder) / "report.html"
            png_path = Path(folder) / "mobile_report.png"
            html_path.write_text("<html><body><h1>Rewards report</h1></body></html>", encoding="utf-8")
            result = render_mobile_report_png(
                str(html_path), str(png_path), driver_factory=lambda: fake
            )
            self.assertTrue(result)
            self.assertEqual(png_path.read_bytes(), fake_png)
            self.assertTrue(fake.visited.startswith("file://"))
            self.assertTrue(fake.quit_called)

        metrics = [params for method, params in fake.cdp_calls if method == "Emulation.setDeviceMetricsOverride"]
        self.assertEqual(metrics[0]["width"], 430)
        self.assertEqual(metrics[0]["height"], 900)
        self.assertEqual(metrics[0]["deviceScaleFactor"], 2)
        capture = next(params for method, params in fake.cdp_calls if method == "Page.captureScreenshot")
        self.assertTrue(capture["captureBeyondViewport"])
        self.assertEqual(capture["clip"]["width"], 430)
        self.assertEqual(capture["clip"]["height"], 2400)

    def test_mobile_report_png_is_a_downloadable_attachment_and_html_is_single_body(self):
        fake_png = b"\\x89PNG\\r\\n\\x1a\\ntiny-png-payload"
        with tempfile.TemporaryDirectory() as folder:
            png_path = Path(folder) / "mobile_report.png"
            png_path.write_bytes(fake_png)
            html_body = "<html><body><main>Original HTML report and Copy Email controls</main></body></html>"
            message = _build_report_email_message(html_body, str(png_path))
            parsed = message_from_bytes(message.as_bytes(), policy=default)

        html_parts = [
            part for part in parsed.walk() if part.get_content_type() == "text/html"
        ]
        image_parts = [
            part for part in parsed.walk() if part.get_content_type() == "image/png"
        ]
        self.assertEqual(len(html_parts), 1)
        self.assertEqual(html_parts[0].get_content(), html_body)
        self.assertNotIn("cid:", html_parts[0].get_content().casefold())
        self.assertEqual(len(image_parts), 1)
        self.assertEqual(image_parts[0].get_content_disposition(), "attachment")
        self.assertEqual(image_parts[0].get_filename(), "CS-Hub-Mobile-Report.png")
        self.assertIsNone(image_parts[0]["Content-ID"])
        self.assertEqual(image_parts[0].get_payload(decode=True), fake_png)

    def test_send_email_keeps_debug_html_original_and_attaches_png(self):
        html_body = "<html><body><main>One responsive HTML report</main></body></html>"
        fake_png = b"\\x89PNG\\r\\n\\x1a\\ntiny-png-payload"

        class FakeSMTP:
            def __init__(self):
                self.payload = None
            def __enter__(self):
                return self
            def __exit__(self, exc_type, exc, traceback):
                return False
            def login(self, username, password):
                return None
            def sendmail(self, sender, recipients, payload):
                self.payload = payload

        smtp = FakeSMTP()
        with tempfile.TemporaryDirectory() as folder:
            previous_cwd = os.getcwd()
            try:
                os.chdir(folder)
                def render_png(_html_path, output_path):
                    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                    Path(output_path).write_bytes(fake_png)
                    return True

                with (
                    patch("master_claimer.RUN_ARTIFACTS_DIR", str(Path(folder) / "run_artifacts")),
                    patch("master_claimer.render_mobile_report_png", side_effect=render_png),
                    patch("master_claimer.SMTP_SERVER", "smtp.example.test"),
                    patch("master_claimer.SMTP_PORT", 465),
                    patch("master_claimer.SMTP_USERNAME", "sender@example.test"),
                    patch("master_claimer.SMTP_PASSWORD", "not-a-real-password"),
                    patch("master_claimer.SMTP_FROM", "sender@example.test"),
                    patch("master_claimer.SMTP_TO", "recipient@example.test"),
                    patch("master_claimer.smtplib.SMTP_SSL", return_value=smtp),
                ):
                    self.assertTrue(send_email(html_body, "Test report"))

                debug_html = Path("debug_email.html").read_text(encoding="utf-8")
                stream_html = (Path("run_artifacts") / "email_1_command_centre.html").read_text(encoding="utf-8")
                self.assertEqual(debug_html, html_body)
                self.assertEqual(stream_html, html_body)
                self.assertNotIn("data:image/png;base64", debug_html)
                parsed = message_from_bytes(smtp.payload.encode("utf-8"), policy=default)
                html_parts = [
                    part for part in parsed.walk() if part.get_content_type() == "text/html"
                ]
                image_parts = [
                    part for part in parsed.walk() if part.get_content_type() == "image/png"
                ]
                self.assertEqual(len(html_parts), 1)
                self.assertEqual(html_parts[0].get_content(), html_body)
                self.assertEqual(len(image_parts), 1)
                self.assertEqual(image_parts[0].get_content_disposition(), "attachment")
                self.assertEqual(image_parts[0].get_filename(), "CS-Hub-Mobile-Report.png")
            finally:
                os.chdir(previous_cwd)

    def test_mobile_report_email_falls_back_to_html_when_png_is_unavailable(self):
        html_body = "<html><body><main>Original HTML report</main></body></html>"
        message = _build_report_email_message(html_body, None)
        parsed = message_from_bytes(message.as_bytes(), policy=default)
        image_parts = [
            part for part in parsed.walk() if part.get_content_type() == "image/png"
        ]
        html_parts = [
            part.get_content() for part in parsed.walk()
            if part.get_content_type() == "text/html"
        ]
        self.assertEqual(image_parts, [])
        self.assertEqual(len(html_parts), 1)
        self.assertIn("Original HTML report", html_parts[0])

    def test_read_only_progression_snapshot_is_sanitized_and_capped_in_run_memory(self):
        class Driver:
            _progression_diagnostic_player_id = "0123456789ABCDEF"

        _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.clear()
        driver = Driver()
        with patch("master_claimer.get_ist_time", return_value=datetime(2026, 11, 24, 6, 0)):
            _record_progression_inspection_snapshot(driver, {
                "inspection_diagnostics": {
                    "page_path": "/progression-program",
                    "ready_state": "complete",
                    "viewport": {"width": 1920, "height": 1080},
                    "body_text_length": 500,
                    "page_valid": True,
                    "visible_claimable_count": 1,
                    "visible_delivered_control_count": 2,
                    "candidate_container_count": 1,
                    "carousel_containers": [{
                        "index": 0,
                        "tag": "div",
                        "class_name": "reward-carousel",
                        "client_width": 900,
                        "scroll_width": 1800,
                        "scroll_left": 0,
                        "max_scroll_left": 900,
                        "at_start": True,
                        "at_end": False,
                        "captured_cards": [{
                            "text_snippet": "Milestone 62 x20 Claim",
                            "exact_status_text_hints": ["Claim"],
                            "milestone_number_hints": [62],
                        }],
                    }],
                }
            })
        rows = _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER["0123456789ABCDEF"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["completeness_verdict"], "not_established")
        self.assertEqual(rows[0]["delivery_verdict"], "not_established")
        self.assertEqual(rows[0]["carousel_containers"][0]["scroll_left"], 0)
        self.assertEqual(rows[0]["carousel_containers"][0]["captured_cards"][0]["text_snippet"], "Milestone 62 x20 Claim")
        self.assertNotIn("0123456789ABCDEF", str(rows))
        _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.clear()

    def test_diagnostic_rail_reset_requires_one_unique_reward_rail(self):
        class Driver:
            def __init__(self, result):
                self.result = result
                self.script = ""

            def execute_script(self, script):
                self.script = script
                return self.result

        unique = Driver({
            "reset": True,
            "reason": "unique_reward_rail_reset",
            "before_scroll_left": 2016,
            "after_scroll_left": 0,
            "max_scroll_left": 5860,
            "reward_card_count": 23,
        })
        self.assertTrue(_reset_progression_diagnostic_rail_to_start(unique))
        self.assertIn("candidates.length !== 1", unique.script)
        self.assertIn("rail.scrollLeft = 0", unique.script)

        ambiguous = Driver({
            "reset": False,
            "reason": "multiple_horizontal_reward_rails",
            "candidate_count": 2,
        })
        self.assertFalse(_reset_progression_diagnostic_rail_to_start(ambiguous))
        self.assertIn("candidates.length !== 1", ambiguous.script)

    def test_diagnostic_snapshot_attempts_left_edge_reset_only_once(self):
        player_id = "DIAGRESETPLAYER01"

        class Driver:
            def __init__(self):
                self._progression_diagnostic_player_id = player_id
                self._progression_diagnostic_rail_capture = True
                self._progression_diagnostic_rail_reset_attempted = False

            def execute_script(self, script, *args):
                return {"inspection_diagnostics": None}

        driver = Driver()
        _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.pop(player_id, None)
        try:
            with patch("master_claimer._reset_progression_diagnostic_rail_to_start") as reset:
                self.assertIsNotNone(_progression_claim_snapshot(driver))
                self.assertIsNotNone(_progression_claim_snapshot(driver))
                reset.assert_called_once_with(driver)
                self.assertTrue(driver._progression_diagnostic_rail_reset_attempted)
        finally:
            _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.pop(player_id, None)

    def test_first_deferred_reinspection_uses_existing_generic_scan_without_target_keyword(self):
        driver = type("ProgressionDriver", (), {})()

        def inspect(
            target_driver, player_id, *, max_claims_per_visit,
            require_unique_claimable_card, defer_if_more_claimable
        ):
            self.assertEqual(max_claims_per_visit, 1)
            self.assertTrue(require_unique_claimable_card)
            self.assertTrue(defer_if_more_claimable)
            target_driver._progression_unconfirmed = False
            target_driver._progression_unconfirmed_card_signature = None
            target_driver._progression_deferred = False
            target_driver._progression_deferred_reason = None
            target_driver._progression_claim_attempted = False
            target_driver._progression_checked = True
            return 0

        stats = {"progression": 0}
        with patch("master_claimer.claim_progression_program_rewards", side_effect=inspect) as claim:
            _run_queued_progression_inspection(
                driver, "PLAYER0001", stats,
                {"status": "deferred", "requires_exact_target": False, "target_card_signature": None},
            )
        claim.assert_called_once_with(
            driver, "PLAYER0001", max_claims_per_visit=1,
            require_unique_claimable_card=True, defer_if_more_claimable=True,
        )
        self.assertTrue(stats["progression_reinspection_attempted"])
        self.assertTrue(stats["progression_checked"])
        self.assertFalse(stats["progression_deferred"])

    @staticmethod
    def _complete_captured_rail_snapshots(*, include_end=True, unknown=False):
        cards = [
            {
                "tag": "div", "class_name": "reward-card", "test_id": "reward-3",
                "text_snippet": "Milestone 3 x20 Delivered",
                "exact_status_text_hints": ["Delivered"],
                "button_labels": ["Delivered"],
                "milestone_number_hints": [3],
                "rect": {"x": 0, "y": 0, "width": 200, "height": 180},
            },
            {
                "tag": "div", "class_name": "reward-card", "test_id": "reward-6",
                "text_snippet": "Milestone 6 x20" if unknown else "Milestone 6 x20 Locked",
                "exact_status_text_hints": [] if unknown else ["Locked"],
                "button_labels": [],
                "milestone_number_hints": [6],
                "rect": {"x": 220, "y": 0, "width": 200, "height": 180},
            },
        ]
        common = {
            "page_path": "/progression-program",
            "ready_state": "complete",
            "viewport": {"width": 1920, "height": 1080},
            "body_text_length": 1200,
            "page_valid": True,
            "diagnostic_version": 2,
            "carousel_containers": [{
                "index": 0, "tag": "div", "class_name": "reward-carousel",
                "overflow_x": "auto", "scroll_snap_type": "x mandatory",
                "is_semantic_carousel_root": True,
                "client_width": 900, "scroll_width": 1500,
                "max_scroll_left": 600, "direct_child_count": 2,
                "visible_child_count": 2, "captured_card_count": 2,
                "captured_cards": cards,
            }],
        }
        first = {
            **common,
            "observed_at_ist": "2026-11-26T12:05:10",
            "carousel_containers": [{
                **common["carousel_containers"][0],
                "scroll_left": 0, "at_start": True, "at_end": False,
            }],
        }
        last = {
            **common,
            "observed_at_ist": "2026-11-26T12:05:12",
            "carousel_containers": [{
                **common["carousel_containers"][0],
                "scroll_left": 600, "at_start": False,
                "at_end": include_end,
            }],
        }
        return [first, last]

    def test_queued_empty_scan_resolves_only_after_complete_stable_captured_rail(self):
        player_id = "QUEUEDPLAYER0001"
        _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.pop(player_id, None)
        driver = type("ProgressionDriver", (), {})()
        stats = {"progression": 0}

        def fake_claim(target_driver, pid, **kwargs):
            self.assertTrue(target_driver._progression_diagnostic_rail_capture)
            self.assertEqual(target_driver._progression_diagnostic_snapshot_limit, 24)
            target_driver._progression_diagnostic_player_id = pid
            _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER[pid] = (
                self._complete_captured_rail_snapshots()
            )
            target_driver._progression_deferred = True
            target_driver._progression_deferred_reason = (
                "Queued Progression inspection found no currently visible claimable reward; "
                "keeping the queue open for a later pass because an empty snapshot is not authoritative proof."
            )
            target_driver._progression_unconfirmed = False
            target_driver._progression_claim_attempted = False
            target_driver._progression_checked = False
            target_driver._progression_inspection_complete = False
            return 0

        try:
            with patch("master_claimer.claim_progression_program_rewards", side_effect=fake_claim) as claim:
                _run_queued_progression_inspection(
                    driver, player_id, stats,
                    {"status": "deferred", "requires_exact_target": False},
                )
            self.assertEqual(claim.call_count, 1)
            self.assertTrue(driver._progression_checked)
            self.assertTrue(driver._progression_inspection_complete)
            self.assertFalse(driver._progression_deferred)
            self.assertFalse(driver._progression_claim_attempted)
            self.assertFalse(hasattr(driver, "_progression_diagnostic_rail_capture"))
            self.assertFalse(hasattr(driver, "_progression_diagnostic_snapshot_limit"))
            self.assertEqual(stats["progression_inspection_resolution"], "no_claimable_in_captured_rail")
        finally:
            _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.pop(player_id, None)

    def test_queued_empty_scan_stays_deferred_when_rail_end_or_status_is_unknown(self):
        for suffix, snapshots in (
            ("NOEND", self._complete_captured_rail_snapshots(include_end=False)),
            ("UNKNOWN", self._complete_captured_rail_snapshots(unknown=True)),
        ):
            player_id = "QUEUEDPLAYER" + suffix
            _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.pop(player_id, None)
            driver = type("ProgressionDriver", (), {})()
            stats = {"progression": 0}

            def fake_claim(target_driver, pid, **kwargs):
                target_driver._progression_diagnostic_player_id = pid
                _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER[pid] = snapshots
                target_driver._progression_deferred = True
                target_driver._progression_deferred_reason = (
                    "Queued Progression inspection found no currently visible claimable reward; "
                    "keeping the queue open for a later pass because an empty snapshot is not authoritative proof."
                )
                target_driver._progression_unconfirmed = False
                target_driver._progression_claim_attempted = False
                target_driver._progression_checked = False
                target_driver._progression_inspection_complete = False
                return 0

            try:
                with patch("master_claimer.claim_progression_program_rewards", side_effect=fake_claim):
                    _run_queued_progression_inspection(
                        driver, player_id, stats,
                        {"status": "deferred", "requires_exact_target": False},
                    )
                self.assertFalse(driver._progression_checked)
                self.assertFalse(driver._progression_inspection_complete)
                self.assertTrue(driver._progression_deferred)
                self.assertNotIn("progression_inspection_resolution", stats)
            finally:
                _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.pop(player_id, None)

    def test_prior_unconfirmed_reinspection_passes_exact_target_signature(self):
        driver = type("ProgressionDriver", (), {})()

        def inspect(target_driver, player_id, *, target_card_signature, max_claims_per_visit):
            self.assertEqual(max_claims_per_visit, 1)
            self.assertEqual(player_id, "PLAYER0001")
            self.assertEqual(target_card_signature, "Grenade reward 3")
            target_driver._progression_unconfirmed = False
            target_driver._progression_unconfirmed_card_signature = None
            target_driver._progression_deferred = False
            target_driver._progression_deferred_reason = None
            target_driver._progression_claim_attempted = False
            target_driver._progression_checked = True
            return 1

        stats = {"progression": 0}
        with patch("master_claimer.claim_progression_program_rewards", side_effect=inspect) as claim:
            _run_queued_progression_inspection(
                driver, "PLAYER0001", stats,
                {"status": "claim_unconfirmed", "requires_exact_target": True,
                 "target_card_signature": "Grenade reward 3"},
            )
        claim.assert_called_once_with(
            driver, "PLAYER0001", target_card_signature="Grenade reward 3",
            max_claims_per_visit=1,
        )
        self.assertEqual(stats["progression"], 1)
        self.assertTrue(stats["progression_checked"])

    def test_preclick_exception_preserves_prior_exact_target_as_unconfirmed(self):
        driver = type("ProgressionDriver", (), {})()
        stats = {"progression": 0}
        with patch("master_claimer.claim_progression_program_rewards", side_effect=RuntimeError("inspection failed")):
            _run_queued_progression_inspection(
                driver, "PLAYER0001", stats,
                {"status": "claim_unconfirmed", "requires_exact_target": True,
                 "target_card_signature": "Grenade reward 3"},
            )
        self.assertTrue(stats["progression_deferred"])
        self.assertTrue(stats["progression_unconfirmed"])
        self.assertEqual(stats["progression_unconfirmed_card_signature"], "Grenade reward 3")
        self.assertFalse(stats["progression_claim_attempted"])
        self.assertFalse(stats["progression_checked"])

    def test_prior_unconfirmed_without_signature_fails_closed_without_claim_call(self):
        driver = type("ProgressionDriver", (), {})()
        stats = {"progression": 0}
        with patch("master_claimer.claim_progression_program_rewards") as claim:
            _run_queued_progression_inspection(
                driver, "PLAYER0001", stats,
                {"status": "claim_unconfirmed", "requires_exact_target": True,
                 "target_card_signature": None},
            )
        claim.assert_not_called()
        self.assertTrue(stats["progression_deferred"])
        self.assertTrue(stats["progression_unconfirmed"])
        self.assertFalse(stats["progression_checked"])
        self.assertFalse(stats["progression_claim_attempted"])


    def test_deferred_unconfirmed_progression_stays_out_of_broad_recovery_scope(self):
        deferred = {
            "processing_mode": "full_claim",
            "status": "Partial",
            "progression_deferred": True,
            "progression_unconfirmed": True,
            "progression_unconfirmed_card_signature": "Exact queued card",
        }
        self.assertFalse(_full_claim_recovery_candidate(deferred))
        self.assertTrue(_full_claim_recovery_candidate({
            **deferred, "daily_unconfirmed": True,
        }))

    def test_deferred_exact_progression_target_is_not_serialized_into_general_retry(self):
        targets = _recovery_targets_from_result({
            "status": "Partial",
            "daily_unconfirmed": True,
            "store_unconfirmed_indices": [2],
            "progression_deferred": True,
            "progression_unconfirmed": True,
            "progression_unconfirmed_card_signature": "Exact queued card",
            "event_rewards": [],
        })
        self.assertTrue(targets["daily_unconfirmed"])
        self.assertEqual(targets["store_unconfirmed_indices"], [2])
        self.assertFalse(targets["progression_unconfirmed"])
        self.assertIsNone(targets["progression_card_signature"])

    def test_queued_progression_click_unconfirmed_does_not_become_general_retry(self):
        result = {
            "processing_mode": "full_claim",
            "status": "Partial",
            "progression_deferred": False,
            "progression_reinspection_attempted": True,
            "progression_unconfirmed": True,
            "progression_unconfirmed_card_signature": "Exact queued card",
        }
        self.assertFalse(_full_claim_recovery_candidate(result))
        targets = _recovery_targets_from_result(result)
        self.assertFalse(targets["progression_unconfirmed"])
        self.assertIsNone(targets["progression_card_signature"])

    def test_daily_only_or_other_non_inspection_run_preserves_queue(self):
        meta = {
            "progression_deferred_inspections": {
                "PLAYER0001": {
                    "status": "claim_unconfirmed",
                    "requires_exact_target": True,
                    "target_card_signature": "Exact queued card",
                }
            }
        }
        daily_result = {
            "status": "Success",
            "progression_checked": True,
            "progression_deferred": False,
            "progression_unconfirmed": False,
        }
        preserved = _preserve_queued_progression_state(
            meta, "PLAYER0001", daily_result,
            "Daily-only recovery does not inspect Progression.",
        )
        self.assertFalse(preserved["progression_checked"])
        self.assertTrue(preserved["progression_deferred"])
        self.assertTrue(preserved["progression_unconfirmed"])
        self.assertEqual(
            preserved["progression_unconfirmed_card_signature"],
            "Exact queued card",
        )
        self.assertFalse(preserved["progression_claim_attempted"])
        self.assertIn("Daily-only", preserved["progression_deferred_reason"])

    def test_promotional_only_popup_does_not_qualify_for_full_claim_recovery(self):
        result = {
            "pid": "PROMO0001",
            "processing_mode": "promotional_only",
            "status": "Partial",
            "retry_required": True,
            "promotion_popup_blocked": True,
            "promotions_observed": [{"status": "popup_blocked"}],
            "event_rewards_retry_required": False,
        }
        self.assertFalse(_full_claim_recovery_candidate(result))

    def test_full_claim_with_only_promotion_detection_failure_is_not_full_claim_retry(self):
        result = {
            "pid": "FULLPROMO0001",
            "processing_mode": "full_claim",
            "status": "Partial",
            "retry_required": True,
            "promotion_detection_failed": True,
            "promotion_popup_blocked": True,
            "daily_unconfirmed": False,
            "store_unconfirmed_indices": [],
            "progression_unconfirmed": False,
            "event_rewards_retry_required": False,
            "event_rewards": [],
        }
        self.assertFalse(_full_claim_recovery_candidate(result))

    def test_full_claim_standard_daily_failure_remains_recoverable(self):
        result = {
            "pid": "FULLDAILY0001",
            "processing_mode": "full_claim",
            "status": "Partial",
            "daily_unconfirmed": True,
            "store_unconfirmed_indices": [],
            "progression_unconfirmed": False,
            "event_rewards_retry_required": False,
            "event_rewards": [],
        }
        self.assertTrue(_full_claim_recovery_candidate(result))

    def test_backup_reconciliation_standard_store_failure_remains_recoverable(self):
        result = {
            "pid": "BACKUPSTORE0001",
            "processing_mode": "backup_reconciliation",
            "status": "Partial",
            "daily_unconfirmed": False,
            "store_unconfirmed_indices": [1],
            "progression_unconfirmed": False,
            "event_rewards_retry_required": False,
            "event_rewards": [],
        }
        self.assertTrue(_full_claim_recovery_candidate(result))

    def test_event_reward_verification_failure_remains_recoverable(self):
        result = {
            "pid": "EVENT0001",
            "processing_mode": "full_claim",
            "status": "Partial",
            "event_rewards_retry_required": True,
            "event_rewards": [],
        }
        self.assertTrue(_full_claim_recovery_candidate(result))

    def test_promotional_only_result_does_not_overwrite_full_claim_coverage(self):
        meta = {
            "full_claim_coverage": {
                "PROMO0002": {
                    "reset_date": "2026-11-07",
                    "status": "complete",
                    "retry_required": False,
                    "standard_rewards_audited_reset": "2026-11-07",
                }
            }
        }
        original = dict(meta["full_claim_coverage"]["PROMO0002"])
        result = {
            "processing_mode": "promotional_only",
            "status": "Partial",
            "retry_required": True,
            "promotion_popup_blocked": True,
        }
        self.assertFalse(_record_full_claim_coverage(meta, "PROMO0002", result, "Promotional Check #1"))
        self.assertEqual(meta["full_claim_coverage"]["PROMO0002"], original)


    def test_daily_recovery_slot_marker_is_durable_and_at_most_once(self):
        reset_date = _current_reset_date()
        meta = {
            "full_claim_coverage": {
                "PENDINGDAILY001": {
                    "reset_date": reset_date,
                    "status": "pending",
                    "retry_required": True,
                }
            }
        }
        with patch("master_claimer.save_bot_meta") as save:
            self.assertTrue(_mark_daily_recovery_slot_attempt(
                meta, "PENDINGDAILY001", "Promotional Check #2"
            ))
            self.assertFalse(_mark_daily_recovery_slot_attempt(
                meta, "PENDINGDAILY001", "Promotional Check #2"
            ))
            self.assertTrue(_mark_daily_recovery_slot_attempt(
                meta, "PENDINGDAILY001", "Promotional Check #3"
            ))
        entry = meta["full_claim_coverage"]["PENDINGDAILY001"]
        self.assertEqual(
            entry["daily_recovery_slots_attempted"],
            ["Promotional Check #2", "Promotional Check #3"],
        )
        self.assertEqual(entry["daily_recovery_attempts"], 2)
        self.assertEqual(save.call_count, 2)

    def test_daily_recovery_slot_markers_survive_coverage_refresh(self):
        reset_date = _current_reset_date()
        meta = {
            "full_claim_coverage": {
                "PENDINGDAILY002": {
                    "reset_date": reset_date,
                    "status": "pending",
                    "retry_required": True,
                    "daily_recovery_slots_attempted": ["Promotional Check #2"],
                    "daily_recovery_attempts": 1,
                    "daily_recovery_last_slot": "Promotional Check #2",
                    "daily_recovery_last_attempt_at": "2026-11-13T13:35:10",
                }
            }
        }
        result = {
            "processing_mode": "full_claim",
            "status": "Partial",
            "daily_unconfirmed": True,
            "store_unconfirmed_indices": [],
            "progression_unconfirmed": False,
            "event_rewards_retry_required": False,
            "event_rewards": [],
        }
        self.assertTrue(_record_full_claim_coverage(
            meta, "PENDINGDAILY002", result, "Promotional Check #2"
        ))
        entry = meta["full_claim_coverage"]["PENDINGDAILY002"]
        self.assertEqual(entry["status"], "pending")
        self.assertEqual(entry["daily_recovery_slots_attempted"], ["Promotional Check #2"])
        self.assertEqual(entry["daily_recovery_attempts"], 1)
        self.assertEqual(entry["daily_recovery_last_slot"], "Promotional Check #2")


    def test_full_claim_promotion_failure_keeps_clean_standard_coverage(self):
        meta = {}
        result = {
            "processing_mode": "full_claim",
            "status": "Partial",
            "retry_required": True,
            "promotion_detection_failed": True,
            "daily_unconfirmed": False,
            "store_unconfirmed_indices": [],
            "standard_rewards_checked": True,
            "progression_unconfirmed": False,
            "event_rewards_retry_required": False,
            "event_rewards": [],
        }
        self.assertTrue(_record_full_claim_coverage(meta, "FULLPROMO0002", result, "Primary Run"))
        entry = meta["full_claim_coverage"]["FULLPROMO0002"]
        self.assertEqual(entry["status"], "complete")
        self.assertFalse(entry["retry_required"])
        self.assertEqual(entry["standard_rewards_audited_reset"], entry["reset_date"])

    @staticmethod
    def event_results():
        return [{
            "program_id": "pgp_eLiQHDMchen",
            "name": "Lost Soul Rewards",
            "slug": "halloween-2026",
            "points_label": "Lost Souls",
            "balance": 1100,
            "next_threshold": 1300,
            "tiers_total": 14,
            "tiers_delivered": 2,
            "claims_this_run": [
                {"threshold": 400, "reward": ["Reward A"], "status": "claimed_this_run"},
                {"threshold": 900, "reward": ["Reward B"], "status": "claimed_this_run"},
            ],
            "retry_required": False,
            "error": None,
        }]

    @classmethod
    def sample_player(cls):
        return {
            "pid": "TESTPLAYER0001",
            "display_name": "Halloween Test Player",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "progression_checked": True,
            "status": "Claims Made",
            "daily": 1,
            "store": 2,
            "store_temp": 1,
            "progression": 1,
            "loyalty": 0,
            "daily_skipped": False,
            "store_skipped": [False, False, False],
            "has_loyalty": False,
            "loyalty_skipped": False,
            "promotions_observed": [{
                "title": "Free Weekly Reward",
                "status": "claimed_this_run",
                "claim_count": 1,
                "button_text": "Free",
                "card_text": "Free Weekly Reward · Free",
            }],
            "promotion_detection_failed": False,
            "retry_required": False,
            "event_rewards": cls.event_results(),
        }

    def test_event_claims_are_counted_once_in_player_total(self):
        result = {
            "daily": 0, "store": 0, "store_temp": 0,
            "progression": 0, "loyalty": 0,
            "event_rewards": self.event_results(),
        }
        self.assertEqual(_player_claim_total(result), 2)

    def test_player_total_combines_all_reward_categories_once(self):
        result = {
            "daily": 1, "store": 2, "store_temp": 1,
            "progression": 3, "loyalty": 1,
            "event_rewards": self.event_results(),
        }
        self.assertEqual(_player_claim_total(result), 10)

    def test_paid_or_discounted_promotion_is_excluded_from_email(self):
        paid = {
            "status": "claimed_this_run",
            "button_text": "Claim",
            "card_text": "Premium bundle ₹499 · 30% off",
        }
        self.assertFalse(_promotion_detail_worthy(paid))
        section = build_promotional_section([{
            "pid": "TESTPLAYER0001",
            "display_name": "Test Player",
            "promotions_observed": [{
                **paid, "title": "Premium Bundle", "claim_count": 1,
            }],
        }])
        self.assertEqual(section, "")

    def test_free_claimed_promotion_appears_under_store_promotions(self):
        section = build_promotional_section([self.sample_player()])
        self.assertIn("Promotional Offers", section)
        self.assertIn("Free Weekly Reward", section)
        self.assertNotIn("Trick &amp; Treat", section)

    def test_event_rewards_are_separate_and_only_render_when_present(self):
        player = self.sample_player()
        section = build_event_rewards_section([player])
        self.assertIn("Active Event Rewards", section)
        self.assertIn("Lost Soul Rewards", section)
        self.assertIn("1,100 Lost Souls", section)
        self.assertIn("Next tier: 1,300", section)
        self.assertIn("2/14 delivered", section)
        self.assertIn("400 points", section)
        self.assertNotIn("Active Event Rewards", build_event_rewards_section([{"pid": "NONE", "event_rewards": []}]))

    def test_popup_blocked_promotion_is_not_reported_as_unconfirmed_claim(self):
        popup_blocked = {
            "pid": "POPUPBLOCK0001",
            "processing_mode": "promotional_only",
            "status": "Partial",
            "retry_required": True,
            "promotion_popup_blocked": True,
            "promotions_observed": [{
                "key": "store-popup-blocked",
                "title": "Store promotion popup",
                "status": "popup_blocked",
                "claim_count": 0,
            }],
            "event_rewards": [],
        }
        counts = _summary_counts([popup_blocked])
        self.assertEqual(counts["unconfirmed_claims"], 0)
        self.assertEqual(counts["partial_results"], 1)
        self.assertEqual(counts["actionable_promotion_results"], 1)
        self.assertEqual(counts["promotional_claims_made"], 0)

        # A click that actually failed remains an unconfirmed claim outcome.
        click_failed = {
            **popup_blocked,
            "promotions_observed": [{
                "key": "store-popup-blocked",
                "title": "Store promotion",
                "status": "click_failed",
                "claim_count": 0,
            }],
        }
        self.assertEqual(_summary_counts([click_failed])["unconfirmed_claims"], 1)

    def test_summary_counts_exclude_paid_promotion_from_promotional_claim_total(self):
        player = self.sample_player()
        # Simulate two confirmed Store promotion claims in run telemetry: one free
        # and reportable, one paid and intentionally hidden from the email.
        player["store_temp"] = 2
        player["promotions_observed"].append({
            "title": "Paid Pack", "status": "claimed_this_run", "claim_count": 1,
            "button_text": "Claim", "card_text": "Paid pack ₹250",
        })
        counts = _summary_counts([player])
        self.assertEqual(counts["promotional_claims_made"], 1)
        # Internal run telemetry still reflects the actual confirmed count.
        self.assertEqual(counts["claims_made"], 8)

        report = build_email(
            [player], "Manual Run", 1,
            get_ist_time() - timedelta(seconds=30), {},
        )
        # The core headline is Daily + standard Store only; other claims stay separate.
        self.assertIn("<span>🎁 Confirmed claims</span><strong>7</strong>", report)
        self.assertNotIn("Progression Program — Grenade progress", report)
        self.assertIn("1 confirmed", report)
        self.assertIn("Reward Summary", report)
        self.assertNotIn("Paid Pack", report)

    def test_free_bundle_is_not_mistaken_for_a_paid_offer(self):
        free_bundle = {
            "title": "Free Bonus Bundle", "status": "claimed_this_run",
            "claim_count": 1, "button_text": "Free",
            "card_text": "Free Bonus Bundle · Free",
        }
        self.assertTrue(_promotion_detail_worthy(free_bundle))
        section = build_promotional_section([{
            "pid": "TESTPLAYER0001", "display_name": "Test Player",
            "promotions_observed": [free_bundle],
        }])
        self.assertIn("Free Bonus Bundle", section)

    def test_currency_code_after_price_and_discount_language_are_filtered(self):
        self.assertFalse(_promotion_detail_worthy({
            "status": "available", "button_text": "Claim",
            "card_text": "Premium reward · 4.99 USD",
        }))
        self.assertFalse(_promotion_detail_worthy({
            "status": "available", "button_text": "Claim",
            "card_text": "Premium reward · Save 20% today",
        }))

    def test_email_includes_obvious_link_to_browser_copy_report(self):
        player = self.sample_player()
        with patch.dict("os.environ", {
            "GITHUB_RUN_ID": "12345",
            "GITHUB_REPOSITORY": "fr3ak2511/CS-Rewards-Bot",
        }):
            report = build_email(
                [player], "Primary Run", 1,
                get_ist_time() - timedelta(minutes=2), {},
            )
        self.assertIn("Open Morning Copyable Report", report)
        self.assertIn(
            "href='https://github.com/fr3ak2511/CS-Rewards-Bot/actions/runs/12345#artifacts'",
            report,
        )
        self.assertIn("Email apps block clipboard scripts.", report)
        self.assertIn("Copy Report is available only in Email 1 of the morning Primary Run", report)

    def test_email_surfaces_full_cycle_grenade_and_progression_status_separately(self):
        snapshot = {
            "reset_date": "2026-11-24",
            "configured": 36,
            "core_cycle": {
                "available": True, "complete": 36, "pending": 0,
                "source_run_label": "Primary Run",
                "source_timestamp": "2026-11-24T05:35:38+05:30",
            },
            "grenade": {
                "observed_today": 11, "passed_today": 11,
                "below_minimum_today": 0, "counter_regressed_today": 0,
                "other_status_today": 0, "not_checked_today": 25,
            },
            "progression": {
                "pending": 25, "no_visible_claimable_card": 24,
                "blocked_by_overlay": 1, "other_pending": 0,
                "most_common_slots_used": 3,
                "accounts_at_most_common_slots_used": 25,
                "max_slots_per_reset": 4,
                "latest_attempt_slot": "Promotional Check #1",
            },
        }
        with patch("master_claimer._cycle_health_snapshot_for_report", return_value=snapshot):
            report = build_email(
                [self.sample_player()], "Promotional Check #1", 1,
                get_ist_time() - timedelta(minutes=2),
                {"daily_cycle_email_summary": {
                    "reset_date": _current_reset_date(),
                    "configured_player_count": 36,
                }},
                configured_player_count=36,
            )
        self.assertIn("Full-cycle coverage", report)
        self.assertIn("36/36 accounts complete", report)
        self.assertNotIn("11 PASS today", report)
        self.assertNotIn("25 not checked today", report)
        self.assertNotIn("24 with no visible claimable card", report)
        self.assertNotIn("1 blocked by overlay", report)
        self.assertNotIn("empty scan is not treated as proof", report)

    def test_email_is_compact_and_does_not_surface_streak_or_schedule(self):
        player = self.sample_player()
        player["event_rewards"] = []
        html = build_email(
            [player], "Manual Run", 1,
            get_ist_time() - timedelta(minutes=2),
            {"streak": {"current": 99, "best": 100}},
        )
        self.assertIn("<h1>Rewards Run Report</h1>", html)
        self.assertIn("Completed", html)
        self.assertIn("Confirmed claims", html)
        self.assertIn("Accounts processed", html)
        self.assertIn("Need attention", html)
        self.assertIn("Daily", html)
        self.assertIn("Store", html)
        self.assertNotIn("Day Streak", html)
        self.assertNotIn("Best streak", html)
        self.assertNotIn("Scheduled Runs", html)
        self.assertNotIn("Slowest", html)
        self.assertNotIn("Avg", html)

    def test_evening_full_run_email_is_compact_and_within_the_body_size_budget(self):
        for run_label in ("Evening Full Run #2", "Afternoon Full Run #2"):
            players = []
            for index in range(37):
                player = self.sample_player()
                player["pid"] = f"EMAILBUDGET{index:04d}"
                player["display_name"] = f"Email Budget Player {index + 1}"
                players.append(player)

            html = build_email(
                players, run_label, 2,
                get_ist_time() - timedelta(minutes=2), {},
                configured_player_count=37,
            )
            self.assertIn("Backup Cycle Detail — Compact", html)
            self.assertIn("Progression Program and Grenade Balance", html)
            self.assertNotIn("Loyalty Program — LP progress", html)
            self.assertNotIn("Progression Program — Grenade progress", html)
            self.assertLess(len(html.encode("utf-8")), 100_000)

    def test_email_marks_unresolved_accounts_as_attention_required(self):
        player = self.sample_player()
        player["status"] = "Partial"
        player["retry_required"] = True
        player["fail_reason"] = "Portal confirmation pending"
        html = build_email(
            [player], "Manual Run", 1,
            get_ist_time() - timedelta(seconds=30),
            {},
        )
        self.assertIn("Attention Required", html)
        self.assertIn("Portal confirmation pending", html)
        self.assertIn(".v2-warn{color:#92400e;background-color:#fef3c7}", html)
        self.assertIn(".v2-exceptions{background-color:#fffbeb;border-color:#fcd34d}", html)



    def test_run_summary_writes_the_separate_copyable_html_artifact(self):
        started = get_ist_time() - timedelta(minutes=1)
        finished = get_ist_time()
        with tempfile.TemporaryDirectory() as folder:
            with patch("master_claimer.RUN_ARTIFACTS_DIR", folder):
                summary_path = write_run_summary(
                    [], "Primary Run", started, finished, True,
                    configured_player_count=0,
                )
            self.assertTrue(Path(summary_path).is_file())
            report_path = Path(folder) / "report.html"
            self.assertTrue(report_path.is_file())
            report = report_path.read_text(encoding="utf-8")
            self.assertIn("Copy Report", report)
            self.assertIn("navigator.clipboard.write", report)
            saved_summary = json.loads(Path(summary_path).read_text(encoding="utf-8"))
            self.assertEqual(saved_summary["totals"]["all_claims_this_run"], 0)
            self.assertEqual(saved_summary["reconciliation"]["status"], "matched")

    def test_hidden_paid_promotion_failure_does_not_trigger_email_attention(self):
        player = {
            "pid": "PAIDPROMO0001",
            "display_name": "Paid Promo Player",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "progression_checked": True,
            "status": "Partial",
            "retry_required": True,
            "fail_reason": "At least one observed promotional claim was not confirmed by the portal",
            "daily": 0, "store": 0, "progression": 0, "loyalty": 0,
            "has_loyalty": False,
            "promotions_observed": [{
                "title": "Premium Pack", "status": "claim_unconfirmed",
                "button_text": "Claim", "card_text": "Premium Pack · ₹499 · 30% off",
            }],
            "event_rewards": [],
        }
        report = build_email(
            [player], "Manual Run", 1,
            get_ist_time() - timedelta(seconds=30), {},
        )
        self.assertIn("Completed", report)
        self.assertIn("<span>⚠️ Need attention</span><strong>0</strong>", report)
        self.assertNotIn("Premium Pack", report)
        self.assertNotIn("At least one observed promotional claim", report)

    def test_free_unconfirmed_promotion_still_triggers_email_attention(self):
        player = {
            "pid": "FREEPROMO0001",
            "display_name": "Free Promo Player",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "progression_checked": True,
            "status": "Partial",
            "retry_required": True,
            "fail_reason": "At least one observed promotional claim was not confirmed by the portal",
            "daily": 0, "store": 0, "progression": 0, "loyalty": 0,
            "has_loyalty": False,
            "promotions_observed": [{
                "title": "Free Weekly Reward", "status": "claim_unconfirmed",
                "button_text": "Claim", "card_text": "Free Weekly Reward · Free",
            }],
            "event_rewards": [],
        }
        report = build_email(
            [player], "Manual Run", 1,
            get_ist_time() - timedelta(seconds=30), {},
        )
        self.assertIn("Attention Required", report)
        self.assertIn("<span>⚠️ Need attention</span><strong>1</strong>", report)
        self.assertIn("Free Weekly Reward", report)

    def test_promotional_only_run_marks_unchecked_reward_categories_as_not_checked(self):
        player = {
            "pid": "PROMOONLY0001", "display_name": "Promo Only Player",
            "processing_mode": "promotional_only", "status": "Promotional Check Complete",
            "daily": 0, "store": 0, "progression": 0, "loyalty": 0,
            "has_loyalty": False, "promotions_observed": [], "event_rewards": [],
        }
        report = build_email(
            [player], "Promo Backup", 1,
            get_ist_time() - timedelta(seconds=30), {},
        )
        self.assertNotIn("Core Daily Claims", report)
        self.assertIn("<span>🎁 Confirmed claims</span><strong>—</strong>", report)
        self.assertIn("Not checked in this run", report)
        self.assertNotIn("<span>Daily</span><strong>0</strong>", report)

        copy_report = build_copyable_report({
            "run_label": "Promo Backup",
            "accounts_processed": 1,
            "configured_player_count": 1,
            "player_results": [{
                "player_id_last4": "0001",
                "display_name": "Promo Only Player",
                "processing_mode": "promotional_only",
                "status": "Promotional Check Complete",
                "promotions_observed": [],
                "event_rewards": [],
            }],
            "totals": {"all_claims_this_run": 0},
            "reconciliation": {
                "status": "matched",
                "scope": "partial_or_mixed_run",
                "warnings": [],
                "claim_counts": {},
            },
        })
        self.assertIn('<span>Confirmed claims</span><strong>—</strong>', copy_report)
        self.assertIn("Not checked in this run", copy_report)

    def test_email_and_copy_report_share_visible_confirmed_claim_total(self):
        event_rewards = [{"claims_this_run": [{"threshold": 10}]}]
        promotions = [
            {
                "title": "Free Weekly Reward",
                "status": "claimed_this_run",
                "button_text": "Claim",
                "card_text": "Free Weekly Reward · Free",
            },
            {
                "title": "Premium Pack",
                "status": "claimed_this_run",
                "button_text": "Claim",
                "card_text": "Premium Pack · ₹499 · 30% off",
            },
        ]
        player = {
            "pid": "PLAYER00001234",
            "display_name": "Parity Player",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "progression_checked": True,
            "has_loyalty": True,
            "status": "Claims Made",
            "daily": 1,
            "store": 2,
            "store_temp": 5,
            "progression": 3,
            "loyalty": 4,
            "event_rewards": event_rewards,
            "promotions_observed": promotions,
        }

        email = build_email(
            [dict(player)], "Manual Run", 1,
            get_ist_time() - timedelta(seconds=30), {},
        )
        self.assertIn("<span>🎁 Confirmed claims</span><strong>12</strong>", email)

        copy_summary = {
            "version": "v3.3.3",
            "run_label": "Manual Run",
            "accounts_processed": 1,
            "configured_player_count": 1,
            "claims_made": 16,
            "promotional_claims_made": 1,
            "event_reward_claims_made": 1,
            "totals": {
                "daily_claimed_this_run": 1,
                "standard_store_claimed_this_run": 2,
                "promotional_claims_this_run": 5,
                "progression_claimed_this_run": 3,
                "loyalty_claimed_this_run": 4,
                "event_reward_claims_this_run": 1,
                "all_claims_this_run": 16,
            },
            "player_results": [{
                "player_id_last4": "1234",
                "display_name": "Parity Player",
                "status": "Claims Made",
                "processing_mode": "full_claim",
                "standard_rewards_checked": True,
                "has_loyalty": True,
                "daily_claimed_this_run": 1,
                "standard_store_claimed_this_run": 2,
                "progression_checked": True,
                "progression_claimed_this_run": 3,
                "loyalty_claimed_this_run": 4,
                "event_reward_claims_this_run": 1,
                "event_rewards": event_rewards,
                "promotions_observed": promotions,
            }],
        }
        copy_report = build_copyable_report(copy_summary)
        self.assertIn('<span>Confirmed claims</span><strong>12</strong>', copy_report)
        self.assertNotIn('<span>Confirmed claims</span><strong>16</strong>', copy_report)
        self.assertIn("3 confirmed", copy_report)
        self.assertIn("4 confirmed · 0 not enrolled · 1 checked", copy_report)

    def test_recovery_rollup_override_is_shared_by_email_and_copy_report(self):
        player = {
            "pid": "RECOVERY0001",
            "display_name": "Recovery Player",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "progression_checked": True,
            "has_loyalty": False,
            "status": "Success",
            "daily": 1,
            "store": 2,
            "progression": 3,
            "loyalty": 0,
            "event_rewards": [],
            "promotions_observed": [],
        }
        cycle = {
            "reset_date": _current_reset_date(),
            "configured_player_count": 1,
            "total_claims": 29,
        }
        email = build_email(
            [dict(player)], "Recovery Run", 1,
            get_ist_time() - timedelta(seconds=30),
            {"daily_cycle_email_summary": cycle},
            configured_player_count=1,
        )
        self.assertIn("<span>🎁 Confirmed claims</span><strong>29</strong>", email)

        copy_summary = {
            "run_label": "Recovery Run",
            "accounts_processed": 1,
            "configured_player_count": 1,
            "claims_made": 6,
            "report_recovery_rollup_total": 29,
            "totals": {"all_claims_this_run": 6},
            "player_results": [{
                "player_id_last4": "0001",
                "display_name": "Recovery Player",
                "status": "Success",
                "processing_mode": "full_claim",
                "standard_rewards_checked": True,
                "has_loyalty": False,
                "daily_claimed_this_run": 1,
                "standard_store_claimed_this_run": 2,
                "progression_checked": True,
                "progression_claimed_this_run": 3,
                "loyalty_claimed_this_run": 0,
                "event_reward_claims_this_run": 0,
                "event_rewards": [],
                "promotions_observed": [],
            }],
        }
        copy_report = build_copyable_report(copy_summary)
        self.assertIn('<span>Confirmed claims</span><strong>29</strong>', copy_report)

    def test_mixed_run_category_totals_only_include_checked_accounts(self):
        full = {
            "pid": "FULL0001", "display_name": "Full Player",
            "processing_mode": "full_claim", "standard_rewards_checked": True,
            "progression_checked": True, "has_loyalty": True,
            "status": "Claims Made", "daily": 1, "store": 2,
            "progression": 3, "loyalty": 4, "event_rewards": [],
        }
        backup_not_reopened = {
            "pid": "BACKUP0001", "display_name": "Backup Player",
            "processing_mode": "backup_reconciliation", "standard_rewards_checked": True,
            "progression_checked": False, "has_loyalty": False,
            "status": "Backup Reconciliation Complete", "daily": 5, "store": 6,
            "progression": 99, "loyalty": 99, "event_rewards": [],
        }
        backup_reopened = {
            "pid": "BACKUP0002", "display_name": "Reopened Backup Player",
            "processing_mode": "backup_reconciliation", "standard_rewards_checked": True,
            "progression_checked": True, "has_loyalty": False,
            "status": "Claims Made", "daily": 7, "store": 8,
            "progression": 9, "loyalty": 99, "event_rewards": [],
        }
        promo_only = {
            "pid": "PROMO0001", "display_name": "Promo Player",
            "processing_mode": "promotional_only", "status": "Promotional Check Complete",
            "daily": 50, "store": 50, "progression": 50, "loyalty": 50,
            "has_loyalty": False, "event_rewards": [],
        }
        report = build_email(
            [full, backup_not_reopened, backup_reopened, promo_only],
            "Mixed Run", 1, get_ist_time() - timedelta(seconds=30), {},
        )
        self.assertIn("<span>🎁 Confirmed claims</span><strong>45</strong>", report)
        self.assertIn("<strong style='display:block;font-size:12px;color:#172b4d'>Daily Reward</strong>", report)
        self.assertIn("13 bot-confirmed", report)
        self.assertIn("<strong style='display:block;font-size:12px;color:#172b4d'>Gold Daily</strong>", report)
        self.assertIn("<strong style='display:block;font-size:12px;color:#172b4d'>Cash Daily</strong>", report)
        self.assertIn("<strong style='display:block;font-size:12px;color:#172b4d'>Luckyloon Daily</strong>", report)
        self.assertIn("3 unknown", report)
        self.assertNotIn("16 bot-confirmed", report)
        self.assertIn("12 confirmed", report)
        self.assertIn("Loyalty", report)
        self.assertNotIn("<span>Progression Rewards</span>", report)


    def test_deferred_progression_is_not_counted_as_checked_or_attention(self):
        checked = [
            {
                "pid": f"CHECKED{i:04d}",
                "display_name": f"Checked Player {i}",
                "processing_mode": "full_claim",
                "status": "Success",
                "standard_rewards_checked": True,
                "progression_checked": True,
                "progression_unconfirmed": False,
                "progression_deferred": False,
                "daily": 1, "store": 3, "progression": 0, "loyalty": 0,
                "has_loyalty": False, "promotions_observed": [], "event_rewards": [],
            }
            for i in range(34)
        ]
        deferred_reason = (
            "popup/overlay safety guard blocked inspection "
            "(unknown_fullscreen_overlay_blocks_page; dialogs=0; overlays=1; "
            "top_dialog='PRIVATE-POPUP-CONTEXT'; popup_context={\"url\":\"https://internal.invalid\"})"
        )
        deferred = {
            "pid": "5429611A24A8F01A",
            "display_name": "hgkme1",
            "processing_mode": "full_claim",
            "status": "Success",
            "standard_rewards_checked": True,
            "progression_checked": False,
            "progression_unconfirmed": False,
            "progression_deferred": True,
            "progression_deferred_reason": deferred_reason,
            "progression_claim_attempted": False,
            "daily": 1, "store": 3, "progression": 0, "loyalty": 0,
            "has_loyalty": False, "promotions_observed": [], "event_rewards": [],
        }
        report = build_email(
            checked + [deferred], "Primary Run", 1,
            get_ist_time() - timedelta(minutes=2), {}, configured_player_count=35,
        )
        self.assertNotIn("<span>Progression Rewards</span>", report)
        # This fixture has no Grenade balance observation, so the balance section must be omitted.
        self.assertNotIn("Progression Program — Grenade progress", report)
        self.assertIn("1 pending", report)
        self.assertIn("Blocked by an on-screen popup or overlay", report)
        self.assertIn("<span>⚠️ Need attention</span><strong>0</strong>", report)
        self.assertIn("<span>🔄 Pending Reinspection</span><strong>1</strong>", report)
        self.assertNotIn("Attention Required", report)
        self.assertNotIn("unknown_fullscreen_overlay_blocks_page", report)
        self.assertIn("hgkme1", report)
        self.assertNotIn("PRIVATE-POPUP-CONTEXT", report)
        self.assertNotIn("popup_context", report)
        self.assertNotIn("unconfirmed standard reward", report.lower())
        self.assertNotIn("<span>Progression Rewards</span>", report)

    @patch("master_claimer.PROGRESSION_QUEUE_ONLY", True)
    def test_queue_only_partial_retry_does_not_raise_attention_but_unconfirmed_claim_does(self):
        player = self.sample_player()
        reason = (
            "Queued Progression inspection found no currently visible claimable reward; "
            "keeping the queue open for a later pass because an empty snapshot is not authoritative proof."
        )
        player.update({
            "processing_mode": "progression_queue_only",
            "status": "Partial",
            "retry_required": True,
            "fail_reason": reason,
            "progression_deferred": True,
            "progression_deferred_reason": reason,
            "progression_checked": False,
            "progression_unconfirmed": False,
            "progression_claim_attempted": False,
            "daily": 0, "store": 0, "progression": 0,
            "standard_rewards_checked": False,
            "daily_unconfirmed": False,
            "store_unconfirmed_indices": [],
            "grenade_balance": None,
            "promotions_observed": [],
            "event_rewards": [],
        })
        report = build_email(
            [player], "Immediate Progression Recovery", 1,
            get_ist_time() - timedelta(minutes=2), {}, configured_player_count=36,
        )
        self.assertIn("<span>⚠️ Need attention</span><strong>0</strong>", report)
        self.assertNotIn("Progression Program — Grenade progress", report)
        self.assertIn("No claimable reward card was visible", report)
        self.assertIn("Completed", report)

        player["progression_unconfirmed"] = True
        report = build_email(
            [player], "Immediate Progression Recovery", 1,
            get_ist_time() - timedelta(minutes=2), {}, configured_player_count=36,
        )
        self.assertIn("<span>⚠️ Need attention</span><strong>1</strong>", report)
        self.assertIn("Attention Required", report)

    @patch("master_claimer.PROGRESSION_QUEUE_ONLY", True)
    def test_unexpected_progression_inspection_exception_remains_attention(self):
        player = self.sample_player()
        reason = "Progression-only recovery raised RuntimeError; inspection remains queued."
        player.update({
            "processing_mode": "progression_queue_only",
            "status": "Partial",
            "retry_required": True,
            "fail_reason": reason,
            "progression_deferred": True,
            "progression_deferred_reason": reason,
            "progression_checked": False,
            "progression_unconfirmed": False,
            "progression_claim_attempted": False,
            "daily": 0, "store": 0, "progression": 0,
            "standard_rewards_checked": False,
            "daily_unconfirmed": False,
            "store_unconfirmed_indices": [],
            "grenade_balance": None,
            "promotions_observed": [],
            "event_rewards": [],
        })
        report = build_email(
            [player], "Immediate Progression Recovery", 1,
            get_ist_time() - timedelta(minutes=2), {}, configured_player_count=36,
        )
        self.assertIn("<span>⚠️ Need attention</span><strong>1</strong>", report)
        self.assertIn("Attention Required", report)
        self.assertIn("RuntimeError", report)

    def test_deferred_progression_email_includes_read_only_grenade_carry_forward(self):
        player = self.sample_player()
        deferred_reason = (
            "Queued Progression inspection found no currently visible claimable reward; "
            "keeping the queue open for a later pass."
        )
        player.update({
            "processing_mode": "progression_queue_only",
            "status": "Partial",
            "retry_required": True,
            "fail_reason": deferred_reason,
            "progression_deferred": True,
            "progression_deferred_reason": deferred_reason,
            "progression_checked": False,
            "progression_unconfirmed": False,
            "progression_claim_attempted": False,
            "daily": 0, "store": 0, "progression": 0,
            "standard_rewards_checked": False,
            "daily_unconfirmed": False,
            "store_unconfirmed_indices": [],
            "grenade_balance": None,
            "promotions_observed": [],
            "event_rewards": [],
        })
        saved_state = {
            "schema_version": 1,
            "cycles": {
                "2026-11": {
                    "players": {
                        "TESTPLAYER0001": {
                            "baseline_status": "active",
                            "baseline_count": 0,
                            "baseline_date": "2026-11-01",
                            "tracking_start_date": "2026-11-01",
                            "baseline_source": "roster_present_before_cycle_start",
                            "last_observed_count": 66,
                            "last_observed_date": "2026-11-22",
                            "last_observed_at_ist": "2026-11-22T05:36:58+05:30",
                            "last_observed_expected_minimum": 66,
                            "last_observed_status": "pass",
                            "last_observed_next_milestone": 123,
                            "last_observed_remaining_to_next_milestone": 57,
                        }
                    }
                }
            },
        }
        fixed_now = datetime(2026, 11, 23, 12, 30)
        with patch("master_claimer.load_grenade_balance_state", return_value=saved_state), \
             patch("master_claimer.get_ist_time", return_value=fixed_now):
            report = build_email(
                [player], "Promotional Check #1", 1,
                fixed_now - timedelta(minutes=2), {}, configured_player_count=36,
            )
        self.assertIn("<span>⚠️ Need attention</span><strong>0</strong>", report)
        self.assertIn("Progression Program — Grenade progress", report)
        self.assertIn("1 account(s) checked · 0 readings captured in this run · 1 carried forward from an earlier reading", report)
        self.assertNotIn("66 / 66", report)
        self.assertNotIn("57 to go", report)
        self.assertNotIn("last observed 2026-11-22", report)
        self.assertIn("Completed", report)

        saved_state["cycles"]["2026-11"]["players"]["TESTPLAYER0001"].update({
            "last_observed_count": 60,
            "last_observed_expected_minimum": 66,
            "last_observed_status": "below_minimum",
        })
        with patch("master_claimer.load_grenade_balance_state", return_value=saved_state), \
             patch("master_claimer.get_ist_time", return_value=fixed_now):
            deficit_report = build_email(
                [player], "Promotional Check #1", 1,
                fixed_now - timedelta(minutes=2), {}, configured_player_count=36,
            )
        self.assertIn("<span>⚠️ Need attention</span><strong>1</strong>", deficit_report)
        self.assertIn("Below expected daily minimum", deficit_report)
        self.assertIn("Attention Required", deficit_report)

        # Legacy observations without a saved status must not be presented as a pass.
        legacy_entry = saved_state["cycles"]["2026-11"]["players"]["TESTPLAYER0001"]
        legacy_entry.update({"last_observed_count": 66})
        legacy_entry.pop("last_observed_status", None)
        with patch("master_claimer.load_grenade_balance_state", return_value=saved_state), \
             patch("master_claimer.get_ist_time", return_value=fixed_now):
            legacy_report = build_email(
                [player], "Promotional Check #1", 1,
                fixed_now - timedelta(minutes=2), {}, configured_player_count=36,
            )
        self.assertIn("1 could not be validated", legacy_report)
        self.assertNotIn("Status not retained", legacy_report)

    def test_queue_reinspection_is_counted_and_grouped_in_compact_email(self):
        reason = (
            "Queued Progression inspection found no currently visible claimable reward; "
            "keeping the queue open for a later pass because an empty snapshot is not authoritative proof."
        )
        players = []
        for index in range(3):
            players.append({
                "pid": f"QUEUEPLAYER{index:04d}",
                "display_name": f"Queued Player {index}",
                "processing_mode": "progression_queue_only",
                "status": "Partial",
                "retry_required": True,
                "fail_reason": reason,
                "progression_deferred": True,
                "progression_deferred_reason": reason,
                "progression_reinspection_attempted": True,
                "progression_checked": False,
                "progression_unconfirmed": False,
                "progression_claim_attempted": False,
                "daily": 0, "store": 0, "progression": 0, "loyalty": 0,
                "standard_rewards_checked": False,
                "daily_unconfirmed": False,
                "store_unconfirmed_indices": [],
                "grenade_balance": None,
                "promotions_observed": [],
                "event_rewards": [],
            })
        report = build_email(
            players, "Promotional Check #2", 1,
            get_ist_time() - timedelta(minutes=2), {}, configured_player_count=36,
        )
        self.assertIn("Pending Reinspection</span><strong>3</strong>", report)
        self.assertIn("3 reinspection attempt(s) this run", report)
        self.assertIn("3 account(s)", report)
        self.assertIn("3 Progression inspection(s) remain queued", report)
        self.assertNotIn("<span>Progression Checks</span>", report)
        self.assertIn("3 Progression inspection(s) remain queued", report)
        self.assertIn("No claimable reward card was visible", report)
        self.assertEqual(report.count("No claimable reward card was visible"), 1)
        self.assertIn("Queued Player 0 · …0000", report)
        self.assertIn("Queued Player 1 · …0001", report)
        self.assertIn("Queued Player 2 · …0002", report)
        self.assertNotIn("QUEUEPLAYER0000", report)
        self.assertEqual(report.count("class='account-activity-card'"), 0)
        self.assertIn("<span>⚠️ Need attention</span><strong>0</strong>", report)
        self.assertIn("Completed", report)

    def test_identical_saved_grenade_readings_are_grouped(self):
        reason = (
            "Queued Progression inspection found no currently visible claimable reward; "
            "keeping the queue open for a later pass."
        )
        player1 = self.sample_player()
        player1.update({
            "pid": "GROUPPLAYER0001", "display_name": "Group Player One",
            "processing_mode": "progression_queue_only", "status": "Partial",
            "retry_required": True, "fail_reason": reason,
            "progression_deferred": True, "progression_deferred_reason": reason,
            "progression_reinspection_attempted": True,
            "progression_checked": False, "progression_unconfirmed": False,
            "progression_claim_attempted": False,
            "daily": 0, "store": 0, "progression": 0, "loyalty": 0,
            "standard_rewards_checked": False, "has_loyalty": False,
            "grenade_balance": None, "promotions_observed": [], "event_rewards": [],
        })
        player2 = dict(player1)
        player2.update({"pid": "GROUPPLAYER0002", "display_name": "Group Player Two"})
        saved_player = {
            "baseline_status": "active", "baseline_count": 0,
            "baseline_date": "2026-11-01", "tracking_start_date": "2026-11-01",
            "baseline_source": "roster_present_before_cycle_start",
            "last_observed_count": 66, "last_observed_date": "2026-11-22",
            "last_observed_at_ist": "2026-11-22T05:36:58+05:30",
            "last_observed_expected_minimum": 66, "last_observed_status": "pass",
            "last_observed_next_milestone": 123,
            "last_observed_remaining_to_next_milestone": 57,
        }
        saved_state = {
            "schema_version": 1,
            "cycles": {"2026-11": {"players": {
                "GROUPPLAYER0001": dict(saved_player),
                "GROUPPLAYER0002": dict(saved_player),
            }}},
        }
        fixed_now = datetime(2026, 11, 23, 12, 30)
        with patch("master_claimer.load_grenade_balance_state", return_value=saved_state), \
             patch("master_claimer.get_ist_time", return_value=fixed_now):
            report = build_email(
                [player1, player2], "Promotional Check #1", 1,
                fixed_now - timedelta(minutes=2), {}, configured_player_count=36,
            )
        self.assertIn("2 account(s) checked", report)
        self.assertIn("0 readings captured in this run", report)
        self.assertIn("2 carried forward from an earlier reading", report)
        self.assertNotIn("66 / 66", report)
        self.assertIn("Group Player One · …0001", report)
        self.assertIn("Group Player Two · …0002", report)
        self.assertNotIn("account-activity-card", report)
        self.assertNotIn("GROUPPLAYER0001", report)
        self.assertNotIn("GROUPPLAYER0002", report)


    def test_generic_popup_blocker_remains_reportable(self):
        generic = {
            "key": "store-popup-blocked",
            "title": "Store promotion popup",
            "status": "popup_blocked",
            "claim_count": 0,
        }
        self.assertTrue(_promotion_detail_worthy(generic))
        section = build_promotional_section([{
            "pid": "TESTPLAYER0001",
            "display_name": "Test Player",
            "promotions_observed": [generic],
        }])
        self.assertIn("Promotional Offers", section)
        self.assertIn("Store promotion popup", section)

    def test_free_identified_popup_blocked_offer_remains_reportable(self):
        free = {
            "key": "free-weekly-reward",
            "title": "Free Weekly Reward",
            "status": "popup_blocked",
            "claim_count": 0,
            "button_text": "Claim",
            "card_text": "Free Weekly Reward · Free",
        }
        self.assertTrue(_promotion_detail_worthy(free))
        section = build_promotional_section([{
            "pid": "TESTPLAYER0001",
            "display_name": "Test Player",
            "promotions_observed": [free],
        }])
        self.assertIn("Free Weekly Reward", section)

    def test_paid_popup_blocked_offer_is_excluded_from_store_promotions(self):
        paid = {
            "key": "premium-pack",
            "title": "Premium Pack",
            "status": "popup_blocked",
            "claim_count": 0,
            "button_text": "Claim",
            "card_text": "Premium Pack · ₹499 · 30% off",
        }
        self.assertFalse(_promotion_detail_worthy(paid))
        section = build_promotional_section([{
            "pid": "TESTPLAYER0001",
            "display_name": "Test Player",
            "promotions_observed": [paid],
        }])
        self.assertEqual(section, "")

    def test_paid_popup_blocked_offer_does_not_create_email_attention_warning(self):
        paid = {
            "key": "premium-pack",
            "title": "Premium Pack",
            "status": "popup_blocked",
            "claim_count": 0,
            "button_text": "Claim",
            "card_text": "Premium Pack · ₹499 · 30% off",
        }
        player = {
            "pid": "PAIDPROMO0001",
            "display_name": "Paid Promo Player",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "progression_checked": True,
            "status": "Partial",
            "retry_required": True,
            "fail_reason": "At least one observed promotional claim was not confirmed by the portal",
            "daily": 0,
            "store": 0,
            "progression": 0,
            "loyalty": 0,
            "has_loyalty": False,
            "promotions_observed": [paid],
            "event_rewards": [],
        }
        report = build_email(
            [player], "Manual Run", 1,
            get_ist_time() - timedelta(seconds=30), {},
        )
        self.assertIn("Completed", report)
        self.assertIn("<span>⚠️ Need attention</span><strong>0</strong>", report)
        self.assertNotIn("Premium Pack", report)
        self.assertNotIn("At least one observed promotional claim", report)

    def test_free_popup_blocked_offer_still_creates_email_attention(self):
        free = {
            "key": "free-weekly-reward",
            "title": "Free Weekly Reward",
            "status": "popup_blocked",
            "claim_count": 0,
            "button_text": "Claim",
            "card_text": "Free Weekly Reward · Free",
        }
        player = {
            "pid": "FREEPROMO0001",
            "display_name": "Free Promo Player",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "progression_checked": True,
            "status": "Partial",
            "retry_required": True,
            "fail_reason": "At least one observed promotional claim was not confirmed by the portal",
            "daily": 0,
            "store": 0,
            "progression": 0,
            "loyalty": 0,
            "has_loyalty": False,
            "promotions_observed": [free],
            "event_rewards": [],
        }
        report = build_email(
            [player], "Manual Run", 1,
            get_ist_time() - timedelta(seconds=30), {},
        )
        self.assertIn("Attention Required", report)
        self.assertIn("<span>⚠️ Need attention</span><strong>1</strong>", report)
        self.assertIn("Free Weekly Reward", report)

    def test_identified_popup_blocked_offer_without_card_text_is_not_assumed_free(self):
        incomplete = {
            "key": "unknown-specific-offer",
            "title": "Unknown Offer",
            "status": "popup_blocked",
            "button_text": "Claim",
        }
        self.assertFalse(_promotion_detail_worthy(incomplete))


    def test_email_shows_processed_accounts_against_configured_roster_and_uses_game_store_name(self):
        player = self.sample_player()
        player["promotions_observed"] = []
        player["event_rewards"] = []
        report = build_email(
            [player], "Manual Run", 1,
            get_ist_time() - timedelta(seconds=30), {},
            configured_player_count=35,
        )
        self.assertIn("<span>👥 Accounts processed</span><strong>1 / 35</strong>", report)
        self.assertIn(">Gold Daily</strong>", report)
        self.assertIn(">Cash Daily</strong>", report)
        self.assertIn(">Luckyloon Daily</strong>", report)

    def test_email_includes_compact_grenade_balance_result_and_flags_shortfall(self):
        player = self.sample_player()
        player["promotions_observed"] = []
        player["event_rewards"] = []
        player["grenade_balance"] = {
            "status": "below_minimum",
            "current_count": 27,
            "expected_minimum": 30,
            "deficit": 3,
            "next_milestone": 56,
            "remaining_to_next_milestone": 29,
        }
        report = build_email(
            [player], "Primary Run", 1,
            get_ist_time() - timedelta(seconds=30), {},
            configured_player_count=35,
        )
        self.assertIn("Progression Program — Grenade progress", report)
        self.assertIn("27", report)
        self.assertIn("30", report)
        self.assertIn("56", report)
        self.assertIn("Below expected daily minimum", report)
        self.assertIn("Need attention", report)
        self.assertIn("<strong>1</strong>", report)

    def test_email_reports_surplus_and_next_milestone_without_attention(self):
        player = self.sample_player()
        player["promotions_observed"] = []
        player["event_rewards"] = []
        player["grenade_balance"] = {
            "status": "pass", "current_count": 34, "expected_minimum": 24,
            "surplus": 10, "next_milestone": 56,
            "remaining_to_next_milestone": 22,
        }
        report = build_email(
            [player], "Primary Run", 1,
            get_ist_time() - timedelta(seconds=30), {},
            configured_player_count=1,
        )
        self.assertIn("Above expected daily minimum", report)
        self.assertIn("34", report)
        self.assertNotIn("34 / 24", report)
        self.assertNotIn("Tracking Incomplete", report)

    def test_pending_baseline_is_informational_not_attention(self):
        player = self.sample_player()
        player["promotions_observed"] = []
        player["event_rewards"] = []
        player["grenade_balance"] = {
            "status": "pending_baseline", "current_count": 34,
            "expected_minimum": None, "next_milestone": 56,
        }
        report = build_email(
            [player], "Primary Run", 1,
            get_ist_time() - timedelta(seconds=30), {},
            configured_player_count=1,
        )
        self.assertIn("Pending baseline", report)
        self.assertIn("Pending baseline", report)
        self.assertIn("Need attention</span><strong>0</strong>", report)

    def test_grenade_balance_email_uses_singular_account_count(self):
        player = self.sample_player()
        player["promotions_observed"] = []
        player["event_rewards"] = []
        player["grenade_balance"] = {
            "status": "pass",
            "current_count": 30,
            "expected_minimum": 30,
            "next_milestone": 56,
        }
        report = build_email(
            [player], "Recovery Run", 1,
            get_ist_time() - timedelta(seconds=30), {},
            configured_player_count=35,
        )
        self.assertIn("1 account(s) checked · 1 readings captured in this run · 0 carried forward from an earlier reading", report)

    def test_recovery_email_shows_combined_cycle_totals_and_completion(self):
        player = {
            "pid": "RECOVERY0001",
            "display_name": "Recovered Player",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "progression_checked": True,
            "status": "Claims Made",
            "daily": 0,
            "store": 3,
            "progression": 0,
            "loyalty": 0,
            "has_loyalty": False,
            "promotions_observed": [],
            "event_rewards": [],
            "grenade_balance": {
                "status": "pass",
                "current_count": 30,
                "expected_minimum": 30,
                "next_milestone": 56,
            },
        }
        meta = {
            "daily_cycle_email_summary": {
                "reset_date": _current_reset_date(),
                "configured_player_count": 3,
                "accounts_complete": 3,
                "accounts_pending": 0,
                "claim_totals": {
                    "daily": 3, "store": 9, "promotions": 0,
                    "progression": 0, "loyalty": 0, "events": 0,
                },
                "total_claims": 12,
                "primary_claim_totals": {
                    "daily": 3, "store": 6, "promotions": 0,
                    "progression": 0, "loyalty": 0, "events": 0,
                },
                "recovery_claim_totals": {
                    "daily": 0, "store": 3, "promotions": 0,
                    "progression": 0, "loyalty": 0, "events": 0,
                },
                "recovery_claims_added": 3,
                "recovery_runs_count": 1,
                "recovery_accounts_count": 1,
                "pending_player_last4": [],
                "cycle_complete": True,
            }
        }
        report = build_email(
            [player], "Recovery Run", 1,
            get_ist_time() - timedelta(seconds=30), meta,
            configured_player_count=3,
        )
        self.assertIn("<span>🎁 Confirmed claims</span><strong>12</strong>", report)
        self.assertIn("<span>👥 Accounts complete</span><strong>3 / 3</strong>", report)
        self.assertIn("Today&#x27;s Reward Cycle", report)
        self.assertIn("Follow-up after primary: 1 recovery run · 1 account(s) · 3 claims; 3 additional claims after primary.", report)
        self.assertIn(">Gold Daily</strong>", report)
        self.assertIn(">Cash Daily</strong>", report)
        self.assertIn(">Luckyloon Daily</strong>", report)
        self.assertNotIn(">Store</strong>", report)
        self.assertNotIn("<strong>3</strong><small>3 accounts checked</small>", report)



    def test_recovery_email_ignores_cycle_summary_from_previous_reset(self):
        player = self.sample_player()
        player["promotions_observed"] = []
        player["event_rewards"] = []
        previous_reset = (
            datetime.strptime(_current_reset_date(), "%Y-%m-%d") - timedelta(days=1)
        ).strftime("%Y-%m-%d")
        stale_meta = {
            "daily_cycle_email_summary": {
                "reset_date": previous_reset,
                "configured_player_count": 3,
                "accounts_complete": 3,
                "accounts_pending": 0,
                "claim_totals": {
                    "daily": 3, "store": 9, "promotions": 0,
                    "progression": 0, "loyalty": 0, "events": 0,
                },
                "total_claims": 12,
                "recovery_claims_added": 3,
                "recovery_accounts_count": 1,
                "pending_player_last4": [],
                "cycle_complete": True,
            }
        }
        report = build_email(
            [player], "Recovery Run", 1,
            get_ist_time() - timedelta(seconds=30), stale_meta,
            configured_player_count=3,
        )
        self.assertNotIn("Today&#x27;s Reward Cycle", report)
        self.assertNotIn("12 total confirmed claims", report)

    def test_recovery_email_does_not_double_count_pending_account_in_current_results(self):
        player = self.sample_player()
        player["pid"] = "RECOVERY0001"
        player["status"] = "Partial"
        player["daily_unconfirmed"] = True
        player["promotions_observed"] = []
        player["event_rewards"] = []
        meta = {
            "daily_cycle_email_summary": {
                "reset_date": _current_reset_date(),
                "configured_player_count": 3,
                "accounts_complete": 2,
                "accounts_pending": 1,
                "claim_totals": {
                    "daily": 3, "store": 8, "promotions": 0,
                    "progression": 0, "loyalty": 0, "events": 0,
                },
                "total_claims": 11,
                "recovery_claims_added": 2,
                "recovery_accounts_count": 1,
                "pending_player_last4": ["0001"],
                "cycle_complete": False,
            }
        }
        report = build_email(
            [player], "Recovery Run", 1,
            get_ist_time() - timedelta(seconds=30), meta,
            configured_player_count=3,
        )
        self.assertIn("<span>⚠️ Need attention</span><strong>1</strong>", report)
        self.assertIn("2 / 3 accounts complete", report)

    def test_email_dashboard_distinguishes_processing_scope_and_unchecked_categories(self):
        players = [
            {
                "pid": f"PROMOONLY{i:04d}", "display_name": f"Promo Player {i}",
                "processing_mode": "promotional_only", "status": "Promotional Check Complete",
                "daily": 0, "store": 0, "progression": 0, "loyalty": 0,
                "has_loyalty": False, "promotion_scan_completed": True,
                "promotions_observed": [], "event_rewards": [],
            }
            for i in range(35)
        ]
        report = build_email(
            players, "Promotional Check #2", 2,
            get_ist_time() - timedelta(minutes=20), {},
            configured_player_count=35,
        )
        self.assertIn("<span>👥 Accounts processed</span><strong>35 / 35</strong>", report)
        self.assertIn("<span>🎁 Confirmed claims</span><strong>—</strong>", report)
        self.assertIn("<span>🔄 Pending Reinspection</span><strong>0</strong>", report)
        self.assertIn("<span>⚠️ Need attention</span><strong>0</strong>", report)
        self.assertNotIn("Full Claim Path", report)
        self.assertIn("Promotional-only", report)
        self.assertIn("<strong class='v2-mode-count'>35</strong>", report)
        self.assertIn("Not performed for this promotional-only run", report)
        self.assertIn("Run Reconciliation", report)
        self.assertIn("Matched", report)
        self.assertIn("Partial / mixed run", report)
        self.assertIn("Not checked in this run", report)
        self.assertIn("Completed", report)
        self.assertNotIn("Healthy", report)
        self.assertNotIn("Next Run", report)

    def test_grenade_balance_summary_is_separate_from_heading_on_desktop(self):
        player = self.sample_player()
        player["grenade_balance"] = {
            "status": "below_minimum",
            "current_count": 27,
            "expected_minimum": 30,
            "deficit": 3,
        }
        report = build_email(
            [player], "Primary Run", 1,
            get_ist_time() - timedelta(seconds=30), {},
            configured_player_count=35,
        )
        self.assertIn("Progression Program — Grenade progress", report)
        self.assertIn("Progression Program — Grenade progress", report)
        self.assertIn("27", report)
        self.assertIn("30", report)
        self.assertIn("Below expected daily minimum", report)
        self.assertNotIn("account-activity-card", report)
        self.assertNotIn("class='v2-section-head v2-grenade-head'", report)

    def test_promotional_offer_summary_groups_free_unavailable_offers(self):
        players = [
            {
                "pid": "PROMO0001", "display_name": "Promo Player",
                "promotion_scan_completed": True,
                "promotions_observed": [{
                    "title": "First Purchaser Pack", "status": "unavailable",
                    "button_text": "free", "card_text": "First Purchaser Pack x1 Free",
                }],
            },
            {
                "pid": "PROMO0002", "display_name": "Second Player",
                "promotion_scan_completed": True,
                "promotions_observed": [{
                    "title": "First Purchaser Pack", "status": "unavailable",
                    "button_text": "free", "card_text": "First Purchaser Pack x1 Free",
                }],
            },
        ]
        section = build_promotional_section(players)
        self.assertNotIn("First Purchaser Pack", section)
        self.assertNotIn("Seen on 2 accounts", section)
        self.assertNotIn("2 account scans · 1 offer type", section)
        self.assertNotIn("2 unavailable", section)
        self.assertNotIn("PROMO0001", section)
        self.assertNotIn("PROMO0002", section)

    def test_promotional_offer_type_summary_pluralizes_multiple_types(self):
        players = [
            {
                "pid": "PROMO0001", "promotion_scan_completed": True,
                "promotions_observed": [{
                    "title": "Free Pack A", "status": "unavailable",
                    "button_text": "free", "card_text": "Free Pack A Free",
                }],
            },
            {
                "pid": "PROMO0002", "promotion_scan_completed": True,
                "promotions_observed": [{
                    "title": "Free Pack B", "status": "unavailable",
                    "button_text": "free", "card_text": "Free Pack B Free",
                }],
            },
        ]
        section = build_promotional_section(players)
        self.assertIn("2 account scans · 2 offer types", section)

    def test_promo_summary_does_not_surface_paid_unavailable_offer(self):
        section = build_promotional_section([{
            "pid": "PAID0001", "promotion_scan_completed": True,
            "promotions_observed": [{
                "title": "Premium Pack", "status": "unavailable",
                "button_text": "unavailable", "card_text": "Premium Pack ₹499",
            }],
        }])
        self.assertNotIn("Premium Pack", section)
        self.assertIn("No reportable free promotional offers", section)


    def test_run_level_reconciliation_warning_marks_execution_attention(self):
        player = self.sample_player()
        player["promotions_observed"] = []
        player["event_rewards"] = []
        reconciliation = {
            "status": "attention_required",
            "scope": "partial_or_mixed_run",
            "configured_player_count": 1,
            "accounts_processed": 1,
            "checks": {"processing_modes_match_processed_accounts": False},
            "warnings": ["processing_modes_match_processed_accounts"],
        }
        with patch("master_claimer.build_run_reconciliation", return_value=reconciliation):
            report = build_email(
                [player], "Manual Run", 1,
                get_ist_time() - timedelta(seconds=30), {},
                configured_player_count=1,
            )
        self.assertIn("<span class='v2-health v2-warn'>Attention Required</span>", report)
        self.assertIn("Run Reconciliation", report)
        self.assertIn("processing modes match processed accounts", report)
        self.assertIn("<span>⚠️ Need attention</span><strong>0</strong>", report)

    def test_full_roster_backup_email_includes_separate_progression_rail_evidence(self):
        player = self.sample_player()
        player["promotions_observed"] = []
        player["event_rewards"] = []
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
            "accounts": [],
        }
        with patch(
            "master_claimer.build_progression_inspection_diagnostic_summary",
            return_value=diagnostic,
        ):
            report = build_email(
                [player], "Evening Full Run #2", 2,
                get_ist_time() - timedelta(seconds=30), {},
                configured_player_count=37,
            )
        self.assertIn("Progression inspection evidence", report)
        self.assertIn("Diagnostic snapshots: 37/37 accounts · 217 snapshots", report)
        self.assertIn("Captured reward-rail scans completed: 0/37 accounts", report)
        self.assertIn("Unknown 37", report)
        self.assertIn("Portal inventory completeness: Not established", report)
        self.assertIn("Delivery-status completeness: Not established", report)

    def test_confirmed_promotional_claims_are_aggregated_not_repeated_per_account(self):
        players = []
        for index in range(3):
            players.append({
                "pid": f"CLAIMEDPROMO{index:04d}",
                "display_name": f"Promo Player {index}",
                "promotion_scan_completed": True,
                "promotions_observed": [{
                    "title": "Free Weekly Reward", "status": "claimed_this_run",
                    "claim_count": 1, "button_text": "free",
                    "card_text": "Free Weekly Reward · Free",
                }],
            })
        section = build_promotional_section(players)
        self.assertIn("Seen on 3 accounts", section)
        self.assertIn("3 claimed", section)
        self.assertNotIn("Promo Player 0", section)
        self.assertNotIn("Promo Player 1", section)
        self.assertNotIn("Promo Player 2", section)

    def test_clean_dashboard_omits_redundant_attention_section(self):
        players = [
            {
                "pid": f"CLEAN{i:04d}", "display_name": f"Clean Player {i}",
                "processing_mode": "promotional_only", "status": "Promotional Check Complete",
                "daily": 0, "store": 0, "progression": 0, "loyalty": 0,
                "has_loyalty": False, "promotion_scan_completed": True,
                "promotions_observed": [], "event_rewards": [],
            }
            for i in range(2)
        ]
        report = build_email(
            players, "Promotional Check #2", 2,
            get_ist_time() - timedelta(minutes=3), {},
            configured_player_count=2,
        )
        self.assertIn("<span>⚠️ Need attention</span><strong>0</strong>", report)
        self.assertNotIn("Attention &amp; Exceptions", report)

    def test_recovery_rollup_kpi_reports_actual_recovery_accounts(self):
        players = [self.sample_player()]
        meta = {
            "daily_cycle_email_summary": {
                "reset_date": "2026-11-11",
                "configured_player_count": 1,
                "accounts_complete": 1,
                "accounts_pending": 0,
                "total_claims": 7,
                "recovery_accounts_count": 1,
                "recovery_claims_added": 2,
                "pending_player_last4": [],
                "claim_totals": {
                    "daily": 1, "store": 2, "progression": 1,
                    "loyalty": 0, "promotions": 1, "events": 2,
                },
            }
        }
        with patch("master_claimer._current_reset_date", return_value="2026-11-11"):
            report = build_email(
                players, "Recovery Run", 2,
                get_ist_time() - timedelta(minutes=1), meta,
                configured_player_count=1,
            )
        self.assertIn("<span>🔄 Pending Reinspection</span><strong>0</strong>", report)
        self.assertIn("1 recovery account(s) · 2 recovery claim(s); 0 backup account(s) · 0 backup claim(s); 2 additional claims after primary", report)
        self.assertNotIn("<span>🔄 Recovery accounts</span>", report)

    def test_email_uses_gmail_safe_table_layout_and_color_coded_cards(self):
        player = self.sample_player()
        report = build_email(
            [player], "Primary Run", 1,
            get_ist_time() - timedelta(seconds=30), {},
            configured_player_count=1,
        )
        self.assertIn("class='v2-kpi-table'", report)
        self.assertIn("class='reward-category'", report)
        self.assertNotIn("class='v2-category-table'", report)
        self.assertIn("v2-kpi-accounts", report)
        self.assertIn("v2-kpi-claims", report)
        self.assertIn("v2-kpi-recovery", report)
        self.assertIn("v2-kpi-attention", report)
        self.assertIn("reward-categories", report)
        self.assertIn("Store", report)
        self.assertIn("@media screen and (max-width:640px)", report)
        self.assertNotIn("display:grid", report)
        self.assertNotIn("display:flex", report)
        self.assertNotIn("grid-template-columns", report)
        self.assertNotIn("justify-content", report)

    def test_recovery_email_labels_subset_scope_and_cycle_totals_correctly(self):
        player = self.sample_player()
        player["immediate_recovery"] = {
            "attempted": True,
            "status": "resolved",
            "categories": ["Daily Reward"],
            "resolved_categories": ["Daily Reward"],
            "unresolved_categories": [],
            "recovered_claims": 1,
        }
        meta = {
            "daily_cycle_email_summary": {
                "reset_date": "2026-11-12",
                "configured_player_count": 35,
                "accounts_complete": 35,
                "accounts_pending": 0,
                "total_claims": 140,
                "recovery_accounts_count": 1,
                "recovery_claims_added": 1,
                "pending_player_last4": [],
                "claim_totals": {
                    "daily": 35, "store": 105, "progression": 0,
                    "loyalty": 0, "promotions": 0, "events": 0,
                },
            }
        }
        with patch("master_claimer._current_reset_date", return_value="2026-11-12"):
            report = build_email(
                [player], "Recovery Run", 2,
                get_ist_time() - timedelta(minutes=1), meta,
                configured_player_count=35,
            )
        self.assertIn("Targeted Recovery", report)
        self.assertIn("Replayed exact saved target(s): Daily Reward", report)
        self.assertIn("Reward Summary", report)
        self.assertIn("Recovery Run Consistency", report)
        self.assertIn("1 targeted account(s) represented", report)
        self.assertNotIn("Full Claim Path", report)
        self.assertNotIn("Reward Claims (This Run)", report)
        self.assertIn("Post-run Recovery", report)
        self.assertIn("35 / 35 accounts complete", report)
        self.assertIn("140 total confirmed claims", report)


    def test_preexisting_portal_claim_audit_records_full_id_and_ign_once_per_reset(self):
        player_id = "1234567890123456"
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "portal_claim_audit.json"
            history_path = Path(temp_dir) / "claim_history.json"
            driver = type("AuditDriver", (), {})()
            driver._portal_claim_audit_enabled = True
            driver._portal_claim_display_name = "FREAKv20"
            driver._portal_claim_run_label = "Primary Run"
            driver._preexisting_portal_claims = []
            history_path.write_text("{}", encoding="utf-8")

            with patch("master_claimer.PORTAL_CLAIM_AUDIT_FILE", str(audit_path)), \
                 patch("master_claimer.HISTORY_FILE", str(history_path)), \
                 patch("master_claimer.get_ist_time", return_value=datetime(2026, 11, 12, 5, 42, 0)), \
                 patch("master_claimer.get_last_daily_reset", return_value=datetime(2026, 11, 12, 5, 30, 0)):
                first = record_preexisting_portal_claim(
                    driver, player_id, "daily", "daily", "Daily Reward",
                    "daily_initial_portal_state",
                )
                second = record_preexisting_portal_claim(
                    driver, player_id, "daily", "daily", "Daily Reward",
                    "daily_initial_portal_state",
                )
                audit = json.loads(audit_path.read_text(encoding="utf-8"))
                self.assertIsNotNone(first)
                self.assertIsNone(second)
                self.assertEqual(len(audit["observations"]), 1)
                saved = next(iter(audit["observations"].values()))
                self.assertEqual(saved["player_id"], player_id)
                self.assertEqual(saved["display_name"], "FREAKv20")
                self.assertEqual(saved["classification"], "pre_existing_portal_claim")
                self.assertEqual(saved["actor"], "player")
                self.assertEqual(
                    saved["attribution_basis"],
                    "no_matching_bot_claim_or_attempt_in_category_ledger",
                )
                self.assertEqual(saved["observation_count"], 2)
                self.assertEqual(len(driver._preexisting_portal_claims), 1)

    def test_preexisting_portal_claim_is_not_recorded_after_same_reset_bot_attempt(self):
        player_id = "1234567890123456"
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "portal_claim_audit.json"
            history_path = Path(temp_dir) / "claim_history.json"
            history_path.write_text(json.dumps({
                player_id: {
                    "daily": {
                        "status": "unconfirmed",
                        "last_attempt_at": "2026-11-12T05:38:00",
                        "last_claim": None,
                    }
                }
            }), encoding="utf-8")
            driver = type("AuditDriver", (), {
                "_portal_claim_audit_enabled": True,
                "_portal_claim_display_name": "FREAKv20",
                "_portal_claim_run_label": "Backup Run #1",
                "_preexisting_portal_claims": [],
            })()
            with patch("master_claimer.PORTAL_CLAIM_AUDIT_FILE", str(audit_path)), \
                 patch("master_claimer.HISTORY_FILE", str(history_path)), \
                 patch("master_claimer.get_ist_time", return_value=datetime(2026, 11, 12, 6, 0, 0)), \
                 patch("master_claimer.get_last_daily_reset", return_value=datetime(2026, 11, 12, 5, 30, 0)):
                event = record_preexisting_portal_claim(
                    driver, player_id, "daily", "daily", "Daily Reward",
                    "daily_initial_portal_state",
                )
                self.assertIsNone(event)
                self.assertFalse(audit_path.exists())

    def test_preexisting_loyalty_tier_is_not_player_attributed_when_bot_confirmed_it(self):
        player_id = "1234567890123456"
        cycle_key = "loyalty-program:2026-12-26"
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "portal_claim_audit.json"
            history_path = Path(temp_dir) / "claim_history.json"
            history_path.write_text(json.dumps({
                player_id: {
                    "loyalty": {
                        "last_claim": "2026-12-06T05:40:00",
                        "confirmed_tiers": [{
                            "cycle_key": cycle_key,
                            "tier_key": "_r_5_",
                            "verification": "delivered",
                        }],
                    }
                }
            }), encoding="utf-8")
            driver = type("AuditDriver", (), {
                "_portal_claim_audit_enabled": True,
                "_portal_claim_display_name": "FREAKv20",
                "_portal_claim_run_label": "Primary Run",
                "_preexisting_portal_claims": [],
            })()

            with patch("master_claimer.PORTAL_CLAIM_AUDIT_FILE", str(audit_path)), \
                 patch("master_claimer.HISTORY_FILE", str(history_path)), \
                 patch("master_claimer.get_ist_time", return_value=datetime(2026, 12, 6, 18, 0, 0)), \
                 patch("master_claimer.get_last_daily_reset", return_value=datetime(2026, 12, 6, 5, 30, 0)):
                event = record_preexisting_portal_claim(
                    driver, player_id, "loyalty", "_r_5_", "Silver (70 LP)",
                    "loyalty_initial_portal_state",
                    cycle_scope="loyalty_program", cycle_key=cycle_key,
                )
                self.assertIsNone(event)
                self.assertFalse(audit_path.exists())

    def test_recent_unconfirmed_loyalty_attempt_remains_unresolved_not_player_attributed(self):
        player_id = "1234567890123456"
        cycle_key = "loyalty-program:2026-12-26"
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "portal_claim_audit.json"
            history_path = Path(temp_dir) / "claim_history.json"
            history_path.write_text(json.dumps({
                player_id: {
                    "loyalty": {
                        "status": "unconfirmed",
                        "last_claim": None,
                        "last_unconfirmed_at": "2026-12-06T17:30:00",
                        "confirmed_tiers": [],
                    }
                }
            }), encoding="utf-8")
            driver = type("AuditDriver", (), {
                "_portal_claim_audit_enabled": True,
                "_portal_claim_display_name": "FREAKv20",
                "_portal_claim_run_label": "Evening Full Run #2",
                "_preexisting_portal_claims": [],
            })()

            with patch("master_claimer.PORTAL_CLAIM_AUDIT_FILE", str(audit_path)), \
                 patch("master_claimer.HISTORY_FILE", str(history_path)), \
                 patch("master_claimer.get_ist_time", return_value=datetime(2026, 12, 6, 18, 0, 0)), \
                 patch("master_claimer.get_last_daily_reset", return_value=datetime(2026, 12, 6, 5, 30, 0)):
                event = record_preexisting_portal_claim(
                    driver, player_id, "loyalty", "_r_5_", "Silver (70 LP)",
                    "loyalty_initial_portal_state",
                    cycle_scope="loyalty_program", cycle_key=cycle_key,
                )
                self.assertIsNone(event)
                self.assertFalse(audit_path.exists())


    def test_malformed_claim_history_entry_fails_closed_for_player_attribution(self):
        player_id = "1234567890123456"
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "portal_claim_audit.json"
            history_path = Path(temp_dir) / "claim_history.json"
            history_path.write_text(json.dumps({
                player_id: {
                    "loyalty": {
                        "status": "checked",
                        "confirmed_tiers": "not-a-list",
                    }
                }
            }), encoding="utf-8")
            driver = type("AuditDriver", (), {
                "_portal_claim_audit_enabled": True,
                "_portal_claim_display_name": "FREAKv20",
                "_portal_claim_run_label": "Primary Run",
                "_preexisting_portal_claims": [],
            })()
            with patch("master_claimer.PORTAL_CLAIM_AUDIT_FILE", str(audit_path)), \
                 patch("master_claimer.HISTORY_FILE", str(history_path)), \
                 patch("master_claimer.get_ist_time", return_value=datetime(2026, 12, 6, 18, 0, 0)), \
                 patch("master_claimer.get_last_daily_reset", return_value=datetime(2026, 12, 6, 5, 30, 0)):
                event = record_preexisting_portal_claim(
                    driver, player_id, "loyalty", "_r_5_", "Silver (70 LP)",
                    "loyalty_initial_portal_state",
                    cycle_scope="loyalty_program", cycle_key="loyalty-program:2026-12-26",
                )
                self.assertIsNone(event)
                self.assertFalse(audit_path.exists())

    def test_malformed_claim_timestamp_fails_closed_for_player_attribution(self):
        player_id = "1234567890123456"
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "portal_claim_audit.json"
            history_path = Path(temp_dir) / "claim_history.json"
            history_path.write_text(json.dumps({
                player_id: {
                    "daily": {
                        "status": "portal_claimed",
                        "last_claim": "not-a-timestamp",
                    }
                }
            }), encoding="utf-8")
            driver = type("AuditDriver", (), {
                "_portal_claim_audit_enabled": True,
                "_portal_claim_display_name": "FREAKv20",
                "_portal_claim_run_label": "Primary Run",
                "_preexisting_portal_claims": [],
            })()
            with patch("master_claimer.PORTAL_CLAIM_AUDIT_FILE", str(audit_path)), \
                 patch("master_claimer.HISTORY_FILE", str(history_path)), \
                 patch("master_claimer.get_ist_time", return_value=datetime(2026, 12, 6, 18, 0, 0)), \
                 patch("master_claimer.get_last_daily_reset", return_value=datetime(2026, 12, 6, 5, 30, 0)):
                event = record_preexisting_portal_claim(
                    driver, player_id, "daily", "daily", "Daily Reward",
                    "daily_initial_portal_state",
                )
                self.assertIsNone(event)
                self.assertFalse(audit_path.exists())


    def test_missing_claim_history_fails_closed_for_player_attribution(self):
        player_id = "1234567890123456"
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "portal_claim_audit.json"
            history_path = Path(temp_dir) / "claim_history.json"
            driver = type("AuditDriver", (), {
                "_portal_claim_audit_enabled": True,
                "_portal_claim_display_name": "FREAKv20",
                "_portal_claim_run_label": "Primary Run",
                "_preexisting_portal_claims": [],
            })()
            with patch("master_claimer.PORTAL_CLAIM_AUDIT_FILE", str(audit_path)), \
                 patch("master_claimer.HISTORY_FILE", str(history_path)), \
                 patch("master_claimer.get_ist_time", return_value=datetime(2026, 12, 6, 18, 0, 0)), \
                 patch("master_claimer.get_last_daily_reset", return_value=datetime(2026, 12, 6, 5, 30, 0)):
                event = record_preexisting_portal_claim(
                    driver, player_id, "loyalty", "_r_5_", "Silver (70 LP)",
                    "loyalty_initial_portal_state",
                    cycle_scope="loyalty_program", cycle_key="loyalty-program:2026-12-26",
                )
                self.assertIsNone(event)
                self.assertFalse(audit_path.exists())

    def test_legacy_actor_unknown_audit_row_upgrades_after_clean_bot_history_check(self):
        player_id = "1234567890123456"
        cycle_key = "loyalty-program:2026-12-26"
        raw_key = "|".join((player_id, "loyalty", "_r_5_", cycle_key))
        incident_id = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "portal_claim_audit.json"
            history_path = Path(temp_dir) / "claim_history.json"
            history_path.write_text("{}", encoding="utf-8")
            audit_path.write_text(json.dumps({
                "schema_version": 1,
                "observations": {
                    incident_id: {
                        "incident_id": incident_id,
                        "player_id": player_id,
                        "display_name": "FREAKv20",
                        "reward_category": "loyalty",
                        "reward_key": "_r_5_",
                        "reward_name": "Silver (70 LP)",
                        "classification": "pre_existing_portal_claim",
                        "actor": "unknown_portal_actor",
                        "cycle_scope": "loyalty_program",
                        "cycle_key": cycle_key,
                        "reset_date": "2026-12-06",
                        "first_observed_at_ist": "2026-12-06T18:00:00",
                        "last_observed_at_ist": "2026-12-06T18:00:00",
                        "observation_count": 1,
                        "run_label": "Evening Full Run #2",
                        "run_ids": ["47650103350"],
                    }
                },
            }), encoding="utf-8")
            driver = type("AuditDriver", (), {
                "_portal_claim_audit_enabled": True,
                "_portal_claim_display_name": "FREAKv20",
                "_portal_claim_run_label": "Next Full Run",
                "_preexisting_portal_claims": [],
            })()

            with patch("master_claimer.PORTAL_CLAIM_AUDIT_FILE", str(audit_path)), \
                 patch("master_claimer.HISTORY_FILE", str(history_path)), \
                 patch("master_claimer.get_ist_time", return_value=datetime(2026, 12, 8, 6, 0, 0)), \
                 patch("master_claimer.get_last_daily_reset", return_value=datetime(2026, 12, 8, 5, 30, 0)):
                event = record_preexisting_portal_claim(
                    driver, player_id, "loyalty", "_r_5_", "Silver (70 LP)",
                    "loyalty_initial_portal_state",
                    cycle_scope="loyalty_program", cycle_key=cycle_key,
                )

            saved = json.loads(audit_path.read_text(encoding="utf-8"))["observations"][incident_id]
            self.assertIsNone(event)
            self.assertEqual(saved["actor"], "player")
            self.assertEqual(
                saved["attribution_basis"],
                "no_matching_bot_claim_or_attempt_in_category_ledger",
            )
            self.assertEqual(saved["observation_count"], 2)
            self.assertEqual(driver._preexisting_portal_claims[0]["actor"], "player")


    def test_preexisting_portal_claim_repeat_count_uses_distinct_reset_days(self):
        player_id = "1234567890123456"
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "portal_claim_audit.json"
            history_path = Path(temp_dir) / "claim_history.json"
            driver = type("AuditDriver", (), {
                "_portal_claim_audit_enabled": True,
                "_portal_claim_display_name": "FREAKv20",
                "_portal_claim_run_label": "Primary Run",
                "_preexisting_portal_claims": [],
            })()
            history_path.write_text("{}", encoding="utf-8")
            with patch("master_claimer.PORTAL_CLAIM_AUDIT_FILE", str(audit_path)), \
                 patch("master_claimer.HISTORY_FILE", str(history_path)):
                for day in (12, 13):
                    current = datetime(2026, 11, day, 5, 42, 0)
                    reset = datetime(2026, 11, day, 5, 30, 0)
                    with patch("master_claimer.get_ist_time", return_value=current), \
                         patch("master_claimer.get_last_daily_reset", return_value=reset):
                        event = record_preexisting_portal_claim(
                            driver, player_id, "daily", "daily", "Daily Reward",
                            "daily_initial_portal_state",
                        )
                        self.assertIsNotNone(event)
                audit = json.loads(audit_path.read_text(encoding="utf-8"))
                self.assertEqual(_portal_claim_reset_day_count(player_id, audit), 2)

    def test_preexisting_portal_email_section_shows_full_id_ign_and_recurrence(self):
        player_id = "1234567890123456"
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "portal_claim_audit.json"
            history_path = Path(temp_dir) / "claim_history.json"
            driver = type("AuditDriver", (), {
                "_portal_claim_audit_enabled": True,
                "_portal_claim_display_name": "FREAKv20",
                "_portal_claim_run_label": "Primary Run",
                "_preexisting_portal_claims": [],
            })()
            history_path.write_text("{}", encoding="utf-8")
            events = []
            with patch("master_claimer.PORTAL_CLAIM_AUDIT_FILE", str(audit_path)), \
                 patch("master_claimer.HISTORY_FILE", str(history_path)):
                for day in (12, 13):
                    with patch("master_claimer.get_ist_time", return_value=datetime(2026, 11, day, 5, 42, 0)), \
                         patch("master_claimer.get_last_daily_reset", return_value=datetime(2026, 11, day, 5, 30, 0)):
                        event = record_preexisting_portal_claim(
                            driver, player_id, "daily", "daily", "Daily Reward",
                            "daily_initial_portal_state",
                        )
                        events.append(event)
            result = {
                "pid": player_id,
                "display_name": "FREAKv20",
                "preexisting_portal_claims": [events[-1]],
            }
            with patch("master_claimer.PORTAL_CLAIM_AUDIT_FILE", str(audit_path)):
                section = build_preexisting_portal_claim_section([result])
            self.assertIn("FREAKv20", section)
            self.assertIn("FREAKv20", section)
            self.assertIn("…3456", section)
            self.assertNotIn(player_id, section)
            self.assertIn("Observed on 2 separate reset days", section)
            self.assertIn("Player-claimed before bot check", section)
            self.assertIn("two-actor process", section)
            self.assertIn("portal itself does not expose the claimant", section)

    def test_preexisting_daily_audit_reports_zero_findings_with_complete_coverage(self):
        results = [
            {
                "pid": "DAILYPLAYER0001",
                "processing_mode": "full_claim",
                "standard_rewards_checked": True,
                "daily_unconfirmed": False,
                "preexisting_portal_claims": [],
            },
            {
                "pid": "DAILYPLAYER0002",
                "processing_mode": "full_claim",
                "standard_rewards_checked": True,
                "daily_unconfirmed": False,
                "preexisting_portal_claims": [],
            },
        ]
        section = build_preexisting_portal_claim_section(results)
        self.assertIn("Daily Pre-existing Claim Audit", section)
        self.assertIn("No prior Daily claims observed", section)
        self.assertIn("No pre-existing Daily claims were observed before bot interaction", section)
        self.assertIn("2/2 accounts with a conclusive Daily check", section)
        self.assertIn("v2-state-success", section)

    def test_preexisting_daily_audit_marks_unchecked_and_unconfirmed_accounts_unknown(self):
        results = [
            {
                "pid": "DAILYPLAYER0001",
                "processing_mode": "full_claim",
                "standard_rewards_checked": True,
                "daily_unconfirmed": False,
                "preexisting_portal_claims": [],
            },
            {
                "pid": "DAILYPLAYER0002",
                "processing_mode": "full_claim",
                "standard_rewards_checked": True,
                "daily_unconfirmed": True,
                "preexisting_portal_claims": [],
            },
            {
                "pid": "DAILYPLAYER0003",
                "processing_mode": "full_claim",
                "standard_rewards_checked": False,
                "daily_unconfirmed": False,
                "status": "Login Failed",
                "preexisting_portal_claims": [],
            },
        ]
        section = build_preexisting_portal_claim_section(results)
        self.assertIn("Partial coverage", section)
        self.assertIn("1/3 accounts with a conclusive Daily check", section)
        self.assertIn("2 account(s) did not complete a conclusive Daily check", section)
        self.assertIn("their Daily state is unknown", section)

    def test_preexisting_daily_audit_is_omitted_for_progression_only_runs(self):
        result = {
            "pid": "DAILYPLAYER0001",
            "processing_mode": "progression_queue_only",
            "standard_rewards_checked": False,
            "daily_unconfirmed": False,
            "preexisting_portal_claims": [],
        }
        self.assertEqual(build_preexisting_portal_claim_section([result]), "")

    def test_issue_rows_include_full_player_id_and_captured_ign(self):
        result = {
            "pid": "1234567890123456",
            "display_name": "FREAKv20",
            "daily_unconfirmed": True,
            "store_unconfirmed_indices": [],
            "progression_unconfirmed": False,
        }
        row = build_standard_attention_section([result])
        label = _issue_identity_label(result)
        self.assertEqual(label, "FREAKv20 · Player ID 1234567890123456")
        self.assertIn("FREAKv20", row)
        self.assertIn("1234567890123456", row)
        self.assertNotIn("…3456", row)


    def test_email_counts_confirmed_claim_when_progression_inspection_remains_deferred(self):
        result = {
            "pid": "F251D3D226496061",
            "display_name": "Gvk9916",
            "processing_mode": "full_claim",
            "status": "Success",
            "retry_required": False,
            "progression": 1,
            "progression_checked": False,
            "progression_deferred": True,
            "progression_claim_attempted": True,
            "progression_unconfirmed": False,
            "progression_deferred_reason": "additional claimable cards remain",
            "daily": 0, "store": 0, "loyalty": 0,
            "has_loyalty": False, "promotions_observed": [], "event_rewards": [],
        }
        report = build_email(
            [result], "Promotional Check #2", 2,
            get_ist_time() - timedelta(minutes=1), {}, configured_player_count=35,
        )
        self.assertNotIn("<span>Progression Rewards</span>", report)
        # This fixture has no Grenade balance observation, so the balance section must be omitted.
        self.assertNotIn("Progression Program — Grenade progress", report)
        self.assertIn("1 confirmed", report)
        self.assertIn("1 account remain open", report)

    def test_popup_blocked_progression_inspection_is_deferred_not_a_failed_claim(self):
        result = {
            "pid": "5429611A24A8F01A",
            "display_name": "hgkme1",
            "processing_mode": "full_claim",
            "status": "Success",
            "retry_required": False,
            "progression_unconfirmed": False,
            "progression_deferred": True,
            "progression_deferred_reason": "popup/overlay safety guard blocked inspection",
            "progression_claim_attempted": False,
        }
        self.assertFalse(_result_needs_recovery(result))
        self.assertFalse(_full_claim_recovery_candidate(result))
        self.assertEqual(build_standard_attention_section([result]), "")
        deferred = build_deferred_checks_section([result])
        self.assertIn("Progression Program — Grenade progress", deferred)
        self.assertIn("hgkme1", deferred)
        self.assertIn("No claim button was clicked in this run", deferred)
        self.assertNotIn("Attention Required", deferred)


    def test_email_deferred_checks_explain_partial_progression_confirmation(self):
        result = {
            "pid": "F251D3D226496061",
            "display_name": "Gvk9916",
            "progression": 1,
            "progression_deferred": True,
            "progression_claim_attempted": True,
            "progression_unconfirmed": False,
            "progression_deferred_reason": (
                "One Progression reward was portal-confirmed, but additional claimable cards remain"
            ),
        }
        section = build_deferred_checks_section([result])
        self.assertIn("1 reward confirmed · inspection still pending", section)
        self.assertIn("1 account remains open", section)
        self.assertNotIn("No claim button was clicked", section)

    def test_deferred_recheck_keeps_a_real_prior_progression_failure_visible(self):
        result = {
            "pid": "5429611A24A8F01A",
            "display_name": "hgkme1",
            "progression_unconfirmed": True,
            "progression_deferred": True,
            "progression_claim_attempted": False,
        }
        attention = build_standard_attention_section([result])
        deferred = build_deferred_checks_section([result])
        self.assertIn("previously attempted Progression claim remains unconfirmed", attention)
        self.assertIn("No claim button was clicked in this run", deferred)

    def test_unconfirmed_promotion_click_is_not_reclassified_as_preexisting_claimed(self):
        player_id = "1234567890123456"
        campaign = {"key": "campaign:weekly-free", "title": "Weekly Free Reward"}
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "portal_claim_audit.json"
            history_path = Path(temp_dir) / "claim_history.json"
            history_path.write_text(json.dumps({
                player_id: {
                    "promotions": {
                        campaign["key"]: {
                            "title": campaign["title"],
                            "status": "claim_unconfirmed",
                            "last_seen_at": "2026-11-12T05:40:00",
                        }
                    }
                }
            }), encoding="utf-8")
            driver = type("AuditDriver", (), {
                "_portal_claim_audit_enabled": True,
                "_portal_claim_display_name": "FREAKv20",
                "_portal_claim_run_label": "Backup Run #1",
                "_preexisting_portal_claims": [],
            })()
            with patch("master_claimer.PORTAL_CLAIM_AUDIT_FILE", str(audit_path)), \
                 patch("master_claimer.HISTORY_FILE", str(history_path)), \
                 patch("master_claimer.get_ist_time", return_value=datetime(2026, 11, 12, 6, 0, 0)), \
                 patch("master_claimer.get_last_daily_reset", return_value=datetime(2026, 11, 12, 5, 30, 0)):
                _record_promotion_history(player_id, campaign, "portal_claimed")
                event = record_preexisting_portal_claim(
                    driver, player_id, "promotion", campaign["key"], campaign["title"],
                    "promotion_initial_portal_state",
                )
                self.assertIsNone(event)
                self.assertFalse(audit_path.exists())
                saved = json.loads(history_path.read_text(encoding="utf-8"))[player_id]["promotions"][campaign["key"]]
                self.assertEqual(saved["last_unconfirmed_attempt_at"], "2026-11-12T05:40:00")

    def test_live_available_promotion_clears_old_ambiguous_attempt_before_manual_review(self):
        player_id = "1234567890123456"
        campaign = {"key": "campaign:weekly-free", "title": "Weekly Free Reward"}
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "portal_claim_audit.json"
            history_path = Path(temp_dir) / "claim_history.json"
            history_path.write_text(json.dumps({
                player_id: {
                    "promotions": {
                        campaign["key"]: {
                            "title": campaign["title"],
                            "status": "claim_unconfirmed",
                            "last_seen_at": "2026-11-12T05:40:00",
                        }
                    }
                }
            }), encoding="utf-8")
            driver = type("AuditDriver", (), {
                "_portal_claim_audit_enabled": True,
                "_portal_claim_display_name": "FREAKv20",
                "_portal_claim_run_label": "Primary Run",
                "_preexisting_portal_claims": [],
            })()
            with patch("master_claimer.PORTAL_CLAIM_AUDIT_FILE", str(audit_path)), \
                 patch("master_claimer.HISTORY_FILE", str(history_path)), \
                 patch("master_claimer.get_ist_time", return_value=datetime(2026, 11, 13, 5, 42, 0)), \
                 patch("master_claimer.get_last_daily_reset", return_value=datetime(2026, 11, 13, 5, 30, 0)):
                cleared = _clear_promotion_unconfirmed_attempt(player_id, campaign)
                event = record_preexisting_portal_claim(
                    driver, player_id, "promotion", campaign["key"], campaign["title"],
                    "promotion_initial_portal_state",
                )
            self.assertTrue(cleared)
            self.assertIsNotNone(event)
            self.assertEqual(event["reset_date"], "2026-11-13")


    def test_player_display_name_history_tracks_renames_without_changing_player_id(self):
        player_id = "1234567890123456"
        meta = {"player_display_names": {player_id: "FREAKv20"}}
        first = record_player_display_name(
            meta, player_id, "FREAKv2.0",
            observed_at=datetime(2026, 11, 13, 5, 36, 12),
        )
        self.assertTrue(first["changed"])
        self.assertEqual(first["previous_name"], "FREAKv20")
        self.assertEqual(meta["player_display_names"][player_id], "FREAKv2.0")
        names = meta["player_display_name_history"][player_id]["names"]
        self.assertEqual([item["name"] for item in names], ["FREAKv20", "FREAKv2.0"])
        legacy = names[0]
        self.assertIsNone(legacy["first_seen_at_ist"])
        self.assertIsNone(legacy["last_seen_at_ist"])
        current = names[1]
        self.assertEqual(current["first_seen_at_ist"], "2026-11-13T05:36:12")
        self.assertEqual(current["last_seen_at_ist"], "2026-11-13T05:36:12")

    def test_player_display_name_history_updates_last_seen_without_duplicate_alias(self):
        player_id = "1234567890123456"
        meta = {}
        first = record_player_display_name(
            meta, player_id, "FREAKv20",
            observed_at=datetime(2026, 11, 12, 5, 36, 12),
        )
        second = record_player_display_name(
            meta, player_id, "FREAKv20",
            observed_at=datetime(2026, 11, 13, 5, 36, 12),
        )
        names = meta["player_display_name_history"][player_id]["names"]
        self.assertFalse(first["changed"])
        self.assertFalse(second["changed"])
        self.assertEqual(len(names), 1)
        self.assertEqual(names[0]["observation_count"], 2)
        self.assertEqual(names[0]["first_seen_at_ist"], "2026-11-12T05:36:12")
        self.assertEqual(names[0]["last_seen_at_ist"], "2026-11-13T05:36:12")

    def test_player_display_name_history_reuses_alias_when_name_changes_back(self):
        player_id = "1234567890123456"
        meta = {}
        record_player_display_name(meta, player_id, "FREAKv20", datetime(2026, 11, 12, 5, 36))
        record_player_display_name(meta, player_id, "FREAKv2.0", datetime(2026, 11, 13, 5, 36))
        result = record_player_display_name(meta, player_id, "FREAKv20", datetime(2026, 11, 14, 5, 36))
        history = meta["player_display_name_history"][player_id]
        self.assertTrue(result["changed"])
        self.assertEqual(result["previous_name"], "FREAKv2.0")
        self.assertEqual(history["current_name"], "FREAKv20")
        self.assertEqual([item["name"] for item in history["names"]], ["FREAKv20", "FREAKv2.0"])
        self.assertEqual(history["names"][0]["observation_count"], 2)

    def test_portal_claim_audit_preserves_name_at_first_observation_after_rename(self):
        player_id = "1234567890123456"
        with tempfile.TemporaryDirectory() as temp_dir:
            audit_path = Path(temp_dir) / "portal_claim_audit.json"
            history_path = Path(temp_dir) / "claim_history.json"
            history_path.write_text("{}", encoding="utf-8")
            driver = type("AuditDriver", (), {})()
            driver._portal_claim_audit_enabled = True
            driver._portal_claim_display_name = "FREAKv20"
            driver._portal_claim_run_label = "Primary Run"
            driver._preexisting_portal_claims = []
            with patch("master_claimer.PORTAL_CLAIM_AUDIT_FILE", str(audit_path)), \
                 patch("master_claimer.HISTORY_FILE", str(history_path)), \
                 patch("master_claimer.get_ist_time", return_value=datetime(2026, 11, 12, 5, 42, 0)), \
                 patch("master_claimer.get_last_daily_reset", return_value=datetime(2026, 11, 12, 5, 30, 0)):
                first = record_preexisting_portal_claim(
                    driver, player_id, "daily", "daily", "Daily Reward",
                    "daily_initial_portal_state",
                )
                driver._portal_claim_display_name = "FREAKv2.0"
                second = record_preexisting_portal_claim(
                    driver, player_id, "daily", "daily", "Daily Reward",
                    "daily_initial_portal_state",
                )
                second_run_driver = type("AuditDriver", (), {})()
                second_run_driver._portal_claim_audit_enabled = True
                second_run_driver._portal_claim_display_name = "FREAKv2.0"
                second_run_driver._portal_claim_run_label = "Afternoon Full Run #1"
                second_run_driver._preexisting_portal_claims = []
                third = record_preexisting_portal_claim(
                    second_run_driver, player_id, "daily", "daily", "Daily Reward",
                    "daily_initial_portal_state",
                )
                audit = json.loads(audit_path.read_text(encoding="utf-8"))
                saved = next(iter(audit["observations"].values()))
            self.assertIsNotNone(first)
            self.assertIsNone(second)
            self.assertIsNone(third)
            self.assertEqual(len(driver._preexisting_portal_claims), 1)
            self.assertEqual(len(second_run_driver._preexisting_portal_claims), 1)
            self.assertEqual(second_run_driver._preexisting_portal_claims[0]["first_observed_run_label"], "Primary Run")
            self.assertEqual(second_run_driver._preexisting_portal_claims[0]["last_observed_run_label"], "Afternoon Full Run #1")
            self.assertEqual(saved["display_name"], "FREAKv20")
            self.assertEqual(saved["display_name_at_first_observation"], "FREAKv20")
            self.assertEqual(saved["last_observed_display_name"], "FREAKv2.0")
            self.assertEqual(saved["observation_count"], 3)


    def test_progression_queue_only_processor_never_touches_other_reward_categories(self):
        driver = type("ProgressionDriver", (), {
            "quit": lambda self: None,
            "current_url": "https://hub.vertigogames.co/progression-program",
        })()
        entry = {
            "status": "deferred",
            "requires_exact_target": False,
            "target_card_signature": None,
        }

        def inspect(target_driver, player_id, stats, queue_entry):
            self.assertIs(target_driver, driver)
            self.assertEqual(player_id, "PLAYER0001")
            self.assertEqual(queue_entry, entry)
            stats.update({
                "progression": 1,
                "progression_checked": True,
                "progression_unconfirmed": False,
                "progression_unconfirmed_card_signature": None,
                "progression_deferred": False,
                "progression_deferred_reason": None,
                "progression_claim_attempted": True,
            })

        with patch("master_claimer.init_player_history") as init_history, \
             patch("master_claimer.create_driver", return_value=driver), \
             patch("master_claimer.login_to_hub", return_value=True) as login, \
             patch("master_claimer.capture_display_name", return_value="Test IGN"), \
             patch("master_claimer._run_queued_progression_inspection", side_effect=inspect) as inspect_queue, \
             patch("master_claimer.claim_daily_rewards") as daily, \
             patch("master_claimer.claim_store_rewards") as store, \
             patch("master_claimer.run_event_reward_checks") as events, \
             patch("master_claimer._record_grenade_balance_for_player") as grenade:
            result = process_player_progression_only(
                "PLAYER0001", False, False, entry, "Immediate Progression Recovery"
            )

        init_history.assert_called_once_with("PLAYER0001")
        login.assert_called_once_with(driver, "PLAYER0001")
        inspect_queue.assert_called_once_with(
            driver, "PLAYER0001", inspect_queue.call_args.args[2], entry
        )
        daily.assert_not_called()
        store.assert_not_called()
        events.assert_not_called()
        grenade.assert_called_once()
        self.assertIs(result["grenade_balance"], grenade.return_value)
        self.assertEqual(result["processing_mode"], "progression_queue_only")
        self.assertEqual(result["progression"], 1)
        self.assertEqual(result["status"], "Claims Made")
        self.assertTrue(result["progression_checked"])
        self.assertTrue(result["progression_claim_attempted"])
        self.assertEqual(result["daily"], 0)
        self.assertEqual(result["store"], 0)
        self.assertEqual(result["loyalty"], 0)
        self.assertEqual(result["event_rewards"], [])
        self.assertTrue(result["daily_skipped"])
        self.assertEqual(result["store_skipped"], [True, True, True])

    def test_progression_queue_only_captures_balance_when_pp_inspection_is_deferred(self):
        driver = type("ProgressionDriver", (), {
            "quit": lambda self: None,
            "current_url": "https://hub.vertigogames.co/progression-program",
        })()
        entry = {
            "status": "deferred",
            "requires_exact_target": False,
            "target_card_signature": None,
        }
        observed = {
            "status": "pass",
            "cycle_id": "2026-11",
            "current_count": 72,
            "expected_minimum": 72,
            "next_milestone": 123,
        }

        def inspect(_driver, _player_id, stats, _queue_entry):
            stats.update({
                "progression": 0,
                "progression_checked": False,
                "progression_deferred": True,
                "progression_deferred_reason": "popup/overlay safety guard blocked inspection",
                "progression_unconfirmed": False,
                "progression_claim_attempted": False,
            })

        with patch("master_claimer.init_player_history"), \
             patch("master_claimer.create_driver", return_value=driver), \
             patch("master_claimer.login_to_hub", return_value=True), \
             patch("master_claimer.capture_display_name", return_value="Test IGN"), \
             patch("master_claimer._run_queued_progression_inspection", side_effect=inspect), \
             patch("master_claimer._record_grenade_balance_for_player", return_value=observed) as grenade:
            result = process_player_progression_only(
                "PLAYER0001", False, False, entry, "Immediate Progression Recovery"
            )

        grenade.assert_called_once()
        self.assertIs(result["grenade_balance"], observed)
        self.assertFalse(result["progression_checked"])
        self.assertTrue(result["progression_deferred"])
        self.assertEqual(result["status"], "Partial")

    def test_grenade_capture_helper_skips_sessions_that_never_reached_progression(self):
        from master_claimer import _record_grenade_balance_if_available

        driver = type("StoreDriver", (), {
            "current_url": "https://hub.vertigogames.co/store",
        })()
        stats = {"progression_checked": False}
        with patch("master_claimer._record_grenade_balance_for_player") as capture:
            result = _record_grenade_balance_if_available(
                driver, "PLAYER0001", is_new_account=False, stats=stats
            )
        capture.assert_not_called()
        self.assertIsNone(result)
        self.assertNotIn("grenade_balance", stats)

    def test_progression_queue_only_login_failure_leaves_the_queue_deferred_without_claiming(self):
        driver = type("ProgressionDriver", (), {"quit": lambda self: None})()
        with patch("master_claimer.init_player_history"), \
             patch("master_claimer.create_driver", return_value=driver), \
             patch("master_claimer.login_to_hub", return_value=False), \
             patch("master_claimer._run_queued_progression_inspection") as inspect_queue:
            result = process_player_progression_only(
                "PLAYER0001", False, False,
                {
                    "status": "claim_unconfirmed",
                    "requires_exact_target": True,
                    "target_card_signature": "Milestone 62 | x20",
                },
                "Immediate Progression Recovery",
            )
        inspect_queue.assert_not_called()
        self.assertEqual(result["status"], "Login Failed")
        self.assertTrue(result["progression_deferred"])
        self.assertTrue(result["progression_unconfirmed"])
        self.assertEqual(
            result["progression_unconfirmed_card_signature"],
            "Milestone 62 | x20",
        )
        self.assertFalse(result["progression_claim_attempted"])
        self.assertEqual(result["progression"], 0)



    def test_progression_queue_only_exception_after_click_keeps_exact_target_unconfirmed(self):
        driver = type("ProgressionDriver", (), {"quit": lambda self: None})()
        target = "Milestone 62 | x20"

        def fail_after_click(target_driver, _player_id, _stats, _entry):
            target_driver._progression_claim_attempted = True
            target_driver._progression_unconfirmed = True
            target_driver._progression_unconfirmed_card_signature = target
            raise RuntimeError("portal verification interrupted")

        with patch("master_claimer.init_player_history"), \
             patch("master_claimer.create_driver", return_value=driver), \
             patch("master_claimer.login_to_hub", return_value=True), \
             patch("master_claimer.capture_display_name", return_value="Test IGN"), \
             patch("master_claimer._run_queued_progression_inspection", side_effect=fail_after_click):
            result = process_player_progression_only(
                "PLAYER0001", False, False,
                {
                    "status": "deferred",
                    "requires_exact_target": False,
                    "target_card_signature": None,
                },
                "Immediate Progression Recovery",
            )

        self.assertTrue(result["progression_claim_attempted"])
        self.assertTrue(result["progression_unconfirmed"])
        self.assertFalse(result["progression_deferred"])
        self.assertEqual(result["progression_unconfirmed_card_signature"], target)
        self.assertEqual(result["status"], "Partial")



    def test_primary_core_claim_headline_is_daily_plus_three_standard_store_claims(self):
        players = []
        for index in range(36):
            player = self.sample_player()
            player.update({
                "pid": f"COREPLAYER{index:04d}",
                "display_name": f"Core Player {index}",
                "daily": 1,
                "store": 3,
                "store_claimed_indices": [1, 2, 3],
                "store_unconfirmed_indices": [],
                "store_portal_status": ["claimed", "claimed", "claimed"],
                "progression": 1 if index == 0 else 0,
                "loyalty": 0,
                "has_loyalty": False,
                "promotions_observed": [],
                "event_rewards": [],
                "progression_deferred": False,
                "progression_checked": True,
            })
            players.append(player)
        report = build_email(
            players, "Primary Run", 1,
            get_ist_time() - timedelta(minutes=2), {},
            configured_player_count=36,
        )
        self.assertIn("<span>🎁 Confirmed claims</span><strong>145</strong>", report)
        self.assertIn(">Daily Reward</strong>", report)
        self.assertIn("36 bot-confirmed", report)
        self.assertIn(">Gold Daily</strong>", report)
        self.assertIn(">Cash Daily</strong>", report)
        self.assertIn(">Luckyloon Daily</strong>", report)
        self.assertNotIn("108 bot-confirmed", report)
        self.assertNotIn("Progression Program — Grenade progress", report)
        self.assertIn("1 confirmed", report)
        self.assertNotIn("<span>🎁 Confirmed claims</span><strong>144</strong>", report)

    @patch("master_claimer.PROGRESSION_QUEUE_ONLY", True)
    def test_progression_only_email_shows_fresh_grenade_observations_without_carry_forward(self):
        player = self.sample_player()
        player.update({
            "processing_mode": "progression_queue_only",
            "status": "Partial",
            "daily": 0, "store": 0, "progression": 0, "loyalty": 0,
            "standard_rewards_checked": False,
            "progression_checked": False,
            "progression_deferred": True,
            "progression_reinspection_attempted": True,
            "progression_deferred_reason": "popup/overlay safety guard blocked inspection",
            "promotions_observed": [],
            "event_rewards": [],
            "grenade_balance": {
                "status": "pass",
                "current_count": 72,
                "expected_minimum": 72,
                "next_milestone": 123,
                "remaining_to_next_milestone": 51,
                "surplus": 0,
                "deficit": 0,
            },
        })
        report = build_email(
            [player], "Immediate Progression Recovery", 1,
            get_ist_time() - timedelta(minutes=2), {},
            configured_player_count=36,
        )
        self.assertIn("Progression Program — Grenade progress", report)
        self.assertEqual(report.count("Progression Program — Grenade progress"), 1)
        self.assertIn("1 account(s) checked · 1 readings captured in this run · 0 carried forward from an earlier reading", report)
        self.assertNotIn("Grenade Balance History", report)
        self.assertNotIn("Core Daily Claims", report)
        self.assertNotIn("Full Claim Path", report)

    @patch("master_claimer.PROGRESSION_QUEUE_ONLY", True)
    def test_progression_only_email_has_its_own_scope_and_omits_core_and_grenade_sections(self):
        player = self.sample_player()
        player.update({
            "processing_mode": "progression_queue_only",
            "status": "Partial",
            "daily": 0, "store": 0, "progression": 0, "loyalty": 0,
            "standard_rewards_checked": False,
            "progression_checked": False,
            "progression_deferred": True,
            "progression_reinspection_attempted": True,
            "progression_deferred_reason": (
                "Queued Progression inspection found no currently visible claimable reward."
            ),
            "promotions_observed": [],
            "event_rewards": [],
            "grenade_balance": None,
        })
        report = build_email(
            [player], "Immediate Progression Recovery", 1,
            get_ist_time() - timedelta(minutes=2), {},
            configured_player_count=36,
        )
        self.assertIn("<strong class='v2-mode-title'>Progression-only</strong>", report)
        self.assertIn("<strong class='v2-mode-count'>1</strong>", report)
        self.assertIn("<span>🎁 Confirmed claims</span><strong>—</strong>", report)
        self.assertIn("Not checked in this run", report)
        self.assertNotIn("Core Daily Claims", report)
        self.assertNotIn("Full Claim Path", report)
        self.assertNotIn("Progression Program — Grenade progress", report)
        self.assertNotIn("Grenade Balance History", report)
        self.assertIn("1 reinspection attempt(s) this run", report)
        self.assertIn("Pending Reinspection — safe follow-up", report)
        self.assertIn("No claimable reward card was visible", report)


    def test_progression_email_groups_accounts_by_milestone_balance_and_claim_status(self):
        players = [
            {
                "pid": "PLAYER0001", "display_name": "Claimed Player",
                "processing_mode": "full_claim", "progression": 1,
                "progression_checked": True, "progression_deferred": False,
                "grenade_balance": {
                    "status": "pass", "current_count": 18, "expected_minimum": 18,
                    "next_milestone": 56, "remaining_to_next_milestone": 38,
                },
            },
            {
                "pid": "PLAYER0002", "display_name": "Pending Player A",
                "processing_mode": "full_claim", "progression": 0,
                "progression_checked": False, "progression_deferred": True,
                "progression_deferred_reason": "No currently visible claimable reward card.",
                "grenade_balance": {
                    "status": "pass", "current_count": 75, "expected_minimum": 75,
                    "next_milestone": 123, "remaining_to_next_milestone": 48,
                },
            },
            {
                "pid": "PLAYER0003", "display_name": "Pending Player B",
                "processing_mode": "full_claim", "progression": 0,
                "progression_checked": False, "progression_deferred": True,
                "progression_deferred_reason": "No currently visible claimable reward card.",
                "grenade_balance": {
                    "status": "pass", "current_count": 75, "expected_minimum": 75,
                    "next_milestone": 123, "remaining_to_next_milestone": 48,
                },
            },
            {
                "pid": "PLAYER0004", "display_name": "Checked Player",
                "processing_mode": "full_claim", "progression": 0,
                "progression_checked": True, "progression_deferred": False,
                "grenade_balance": {
                    "status": "pass", "current_count": 75, "expected_minimum": 75,
                    "next_milestone": 123, "remaining_to_next_milestone": 48,
                },
            },
        ]
        report = build_deferred_checks_section(players)
        self.assertIn("Next milestone 56", report)
        self.assertIn("Next milestone 123", report)
        self.assertIn("18 / 18", report)
        self.assertIn("75 / 75", report)
        self.assertIn("Claimed Player (…0001)", report)
        self.assertIn("Pending Player A (…0002)", report)
        self.assertIn("Pending Player B (…0003)", report)
        self.assertIn("Checked Player (…0004)", report)
        self.assertIn("Pending · No claimable reward card visible · 2", report)
        self.assertIn("Outcome recorded · no reward confirmed · 1", report)
        self.assertIn("4 accounts with Grenade progress data", report)
        self.assertIn("1 Progression reward confirmed in this run; 2 accounts remain open", report)

    def test_progression_queue_observability_attaches_latest_reason_and_escalation(self):
        results = [{"pid": "PLAYER0001", "progression_deferred": True}]
        meta = {"progression_deferred_inspections": {"PLAYER0001": {
            "status": "deferred", "last_outcome_category": "empty_scan",
            "same_outcome_count": 4, "manual_attention_required": True,
            "attempted_slots": ["Primary Run", "Immediate Progression Recovery", "Promotional Check #1"],
        }}}
        _attach_progression_queue_observability(results, meta)
        self.assertEqual(results[0]["progression_last_outcome_category"], "empty_scan")
        self.assertEqual(results[0]["progression_same_outcome_count"], 4)
        self.assertTrue(results[0]["progression_manual_attention_required"])
        self.assertEqual(results[0]["progression_inspection_slots_used"], 3)
        section = build_deferred_checks_section([{
            **results[0], "display_name": "Player One", "status": "Partial",
            "progression_deferred_reason": "No currently visible claimable reward card.",
            "progression": 0,
            "grenade_balance": {"current_count": 75, "expected_minimum": 75, "next_milestone": 123, "status": "pass"},
        }])
        self.assertIn("empty scan", section)
        self.assertIn("same outcome 4x", section)
        self.assertIn("manual attention", section)
        self.assertIn("3/4 slots used", section)

    def test_copy_report_reconciliation_discloses_partial_scope(self):
        report = build_copyable_report({
            "run_label": "Promotional Check #2",
            "accounts_processed": 37,
            "configured_player_count": 37,
            "player_results": [{
                "player_id_last4": "0001",
                "display_name": "Promo Player",
                "processing_mode": "promotional_only",
                "status": "Promotional Check Complete",
                "promotions_observed": [],
                "event_rewards": [],
            }],
            "reconciliation": {
                "status": "matched",
                "scope": "partial_or_mixed_run",
                "warnings": [],
                "checks": {
                    "primary_processed_full_configured_roster": None,
                    "processing_modes_match_processed_accounts": True,
                },
                "claim_counts": {
                    "per_account_sum": 0,
                    "category_sum": 0,
                    "recorded_claim_counter": 0,
                },
            },
        })
        self.assertIn("Scope:", report)
        self.assertIn("Partial / mixed run", report)
        self.assertIn(
            "full-roster coverage was not evaluated for this run",
            report,
        )
        self.assertNotIn(
            "All available arithmetic and roster-scope checks matched",
            report,
        )

    def test_copy_report_progression_attention_note_uses_actual_pending_reason(self):
        report = build_copyable_report({
            "run_label": "Manual Run",
            "accounts_processed": 1,
            "configured_player_count": 1,
            "player_results": [{
                "pid": "OVERLAYPLAYER0001",
                "player_id_last4": "0001",
                "display_name": "Overlay Player",
                "processing_mode": "full_claim",
                "status": "Partial",
                "standard_rewards_checked": True,
                "progression_checked": False,
                "progression_deferred": True,
                "progression_unconfirmed": False,
                "progression_last_outcome_category": "overlay_blocked",
                "progression_deferred_reason": "popup/overlay safety guard blocked Progression inspection",
                "progression_inspection_slots_used": 4,
                "daily": 0,
                "daily_portal_status": "portal_claimed",
                "preexisting_portal_claims": [],
                "store": 0,
                "store_portal_status": ["claimed", "claimed", "claimed"],
                "progression": 0,
                "loyalty": 0,
                "has_loyalty": True,
                "event_rewards": [],
            }],
        })
        self.assertIn('<div class="kpi"><span>Pending Reinspection</span><strong>1</strong>', report)
        self.assertIn("1 safe inspection(s) pending: 1 blocked by popup/overlay", report)
        self.assertNotIn("empty scans are summarized", report)



    def test_promotion_summary_retains_already_claimed_and_free_unavailable_offers(self):
        results = [{
            "pid": "PROMOCOUNT0001",
            "promotion_scan_completed": True,
            "promotions_observed": [
                {
                    "key": "daily-snowflake",
                    "title": "Daily Snowflake",
                    "status": "claimed_this_run",
                    "card_text": "Daily Snowflake 1/1 LEFT Free",
                    "button_text": "free",
                },
                {
                    "key": "daily-snowflake",
                    "title": "Daily Snowflake",
                    "status": "portal_claimed",
                    "card_text": "Daily Snowflake 1/1 LEFT Free",
                    "button_text": "claimed",
                },
                {
                    "key": "first-purchaser",
                    "title": "First Purchaser Pack",
                    "status": "unavailable",
                    "card_text": "First Purchaser Pack Free",
                    "button_text": "unavailable",
                },
                {
                    "key": "paid-battle-pass",
                    "title": "Battle Pass",
                    "status": "portal_claimed",
                    "card_text": "Battle Pass ₹1,939.99",
                    "button_text": "claimed",
                },
            ],
        }]

        _attach_reportable_promotion_activity(results)
        result = results[0]

        self.assertEqual(len(result["reportable_promotions"]), 1)
        self.assertEqual(len(result["promotion_summary_observations"]), 2)
        self.assertEqual(
            {item["status"] for item in result["promotion_summary_observations"]},
            {"claimed_this_run", "portal_claimed"},
        )
        self.assertNotIn(
            "first-purchaser",
            {item["key"] for item in result["promotion_summary_observations"]},
        )
        self.assertNotIn(
            "paid-battle-pass",
            {item["key"] for item in result["promotion_summary_observations"]},
        )


    def test_run_3978_shape_counts_37_daily_snowflake_and_7_unavailable_offers(self):
        results = []
        for index in range(37):
            daily_status = "claimed_this_run" if index < 34 else "portal_claimed"
            observations = [{
                "key": "daily-snowflake",
                "title": "Daily Snowflake",
                "status": daily_status,
                "claim_count": 1 if daily_status == "claimed_this_run" else 0,
                "card_text": "Daily Snowflake 1/1 LEFT Free",
                "button_text": "free" if daily_status == "claimed_this_run" else "claimed",
            }]
            if index < 7:
                observations.append({
                    "key": "first-purchaser-pack",
                    "title": "First Purchaser Pack",
                    "status": "unavailable",
                    "claim_count": 0,
                    "card_text": "First Purchaser Pack Free",
                    "button_text": "unavailable",
                })
            results.append({
                "pid": f"PROMO{index:04d}ACCOUNT",
                "display_name": f"Player {index + 1}",
                "processing_mode": "promotional_only",
                "status": "Promotional Check Complete",
                "promotion_scan_completed": True,
                "promotions_observed": observations,
            })

        _attach_reportable_promotion_activity(results)
        records = build_account_activity_records(results)
        categories = {row["label"]: row for row in summarize_account_activity(records)}
        promotions = categories["Promotions"]

        self.assertIn("37 account(s) scanned", promotions["value"])
        self.assertIn("37 offer observation(s)", promotions["value"])
        self.assertIn("34 confirmed claim(s)", promotions["value"])
        self.assertIn("3 already claimed", promotions["value"])
        self.assertNotIn("7 unavailable", promotions["value"])


    def test_email_lists_daily_event_reward_once_and_keeps_evergreen_offer_out_of_temporary_rewards(self):
        player = {
            "pid": "TEMPORARYEVENT0001",
            "display_name": "Event Player",
            "processing_mode": "promotional_only",
            "status": "Promotional Check Complete",
            "standard_rewards_checked": False,
            "promotion_scan_completed": True,
            "promotion_scan_completed_at_ist": "2026-12-05T07:00:00+05:30",
            "promotions_observed": [
                {
                    "key": "daily-snowflake",
                    "title": "Daily Snowflake",
                    "status": "claimed_this_run",
                    "claim_count": 1,
                    "card_text": "Daily Snowflake 1/1 LEFT Free",
                    "button_text": "Claim",
                },
                {
                    "key": "first-purchaser-pack",
                    "title": "First Purchaser Pack",
                    "status": "unavailable",
                    "claim_count": 0,
                    "card_text": "First Purchaser Pack Free",
                    "button_text": "unavailable",
                },
            ],
            "temporary_event_context": {
                "status": "observed",
                "source": "portal_dom_navigation",
                "observed_at": "2026-12-05T07:00:00+05:30",
                "event_name": "Winter Festival 2026",
                "event_id": "winter-festival-2026",
                "event_path": "/winter-festival-2026",
                "time_remaining": "12d 4h",
            },
            "event_rewards": [],
        }

        report = build_email(
            [player], "Promotional Check #2", 1,
            get_ist_time() - timedelta(seconds=30), {},
            configured_player_count=1,
        )

        self.assertEqual(report.count("Daily Snowflake"), 1)
        self.assertEqual(report.count("First Purchaser Pack"), 0)
        self.assertIn("Temporary Rewards", report)
        self.assertIn("Campaign: Winter Festival 2026", report)
        self.assertNotIn("Active Temporary Event", report)
        self.assertIn("reward linkage not established", report)
        self.assertNotIn("Winter Festival 2026 — Daily Snowflake", report)
        self.assertNotIn("First Purchaser Pack:", report)
        self.assertIn("Promotional Offers", report)
        self.assertIn("Daily Snowflake", report)
        self.assertNotIn("Winter Festival 2026 — Daily Snowflake", report)


    def test_primary_email_renders_wallet_as_first_class_section_and_never_mislabels_zero(self):
        player = {
            "pid": "EMAILWALLET0001",
            "display_name": "Wallet Email",
            "status": "Success",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "daily": 1,
            "daily_portal_status": "claimed",
            "store": 3,
            "standard_store_claimed_this_run": 3,
            "standard_store_claimed_indices": [1, 2, 3],
            "standard_store_portal_status": ["claimed", "claimed", "claimed"],
            "progression_checked": True,
            "has_loyalty": False,
            "snowflake_balance": {
                "status": "observed",
                "value": 1250,
                "source": "portal_dom_header",
                "observed_at": "2026-12-06T07:05:00+05:30",
            },
            "event_rewards": [],
        }
        report = build_email(
            [player], "Primary Run", 1,
            get_ist_time() - timedelta(minutes=2), {},
            configured_player_count=1,
        )
        self.assertIn("Snowflake Wallet Balance", report)
        self.assertIn("1 account(s) read · 1 wallet balance group(s) · 0 unavailable · 0 not checked", report)
        self.assertIn("1,250 Snowflakes", report)
        self.assertIn("current balance, not the number of Daily Snowflake claims", report)
        self.assertNotIn("<span>Snowflake Balance</span>", report)

    @patch("master_claimer.PROGRESSION_QUEUE_ONLY", True)
    def test_progression_only_email_has_no_out_of_scope_not_checked_noise_or_duplicate_balance_summary(self):
        player = {
            "pid": "PPEMAIL0001",
            "display_name": "PP Email",
            "status": "Partial",
            "processing_mode": "progression_queue_only",
            "standard_rewards_checked": False,
            "progression": 1,
            "progression_claimed_this_run": 1,
            "progression_checked": False,
            "progression_deferred": True,
            "progression_claim_attempted": True,
            "progression_reinspection_attempted": True,
            "progression_last_outcome_category": "empty_scan",
            "progression_deferred_reason": "No currently visible claimable reward.",
            "grenade_balance": {
                "status": "pass",
                "current_count": 18,
                "expected_minimum": 15,
                "next_milestone": 56,
                "remaining_to_next_milestone": 38,
                "surplus": 3,
            },
            "event_rewards": [],
        }
        report = build_email(
            [player], "Immediate Progression Recovery", 1,
            get_ist_time() - timedelta(minutes=2), {},
            configured_player_count=37,
        )
        self.assertIn("Progression Program — Grenade progress", report)
        self.assertIn("Progression-only inspection", report)
        self.assertEqual(report.count("Progression Program — Grenade progress"), 1)
        for label in ("<span>Daily</span>", "<span>Store</span>", "<span>Loyalty Rewards</span>",
                      "<span>Temporary Rewards</span>", "<span>Event rewards</span>",
                      "<span>Snowflake Balance</span>"):
            self.assertNotIn(label, report)
        self.assertNotIn("Snowflake Wallet Balance", report)

    def test_email_and_copy_report_share_exclusive_attention_and_pending_kpis(self):
        players = [
            {
                "pid": "DAILYUNKNOWN0001",
                "display_name": "Unknown Daily Actor",
                "status": "Success",
                "processing_mode": "full_claim",
                "standard_rewards_checked": True,
                "daily": 0,
                "daily_portal_status": "portal_claimed",
                "daily_unconfirmed": False,
                "preexisting_portal_claims": [],
                "store": 3,
                "standard_store_claimed_this_run": 3,
                "standard_store_claimed_indices": [1, 2, 3],
                "standard_store_portal_status": ["claimed", "claimed", "claimed"],
                "progression_checked": True,
                "has_loyalty": False,
                "event_rewards": [],
            },
            {
                "pid": "SAFEOVERLAY0002",
                "display_name": "Safe Overlay",
                "status": "Partial",
                "processing_mode": "progression_queue_only",
                "standard_rewards_checked": False,
                "daily_portal_status": "not_checked",
                "store_portal_status": ["not_checked", "not_checked", "not_checked"],
                "progression_deferred": True,
                "progression_checked": False,
                "progression_reinspection_attempted": True,
                "progression_last_outcome_category": "overlay_blocked",
                "progression_last_reason": "popup/overlay safety guard blocked inspection",
                "progression_inspection_slots_used": 1,
                "progression_inspection_attempts": 1,
                "progression_manual_attention_required": False,
                "event_rewards": [],
            },
            {
                "pid": "MANUALREVIEW0003",
                "display_name": "Manual Review",
                "status": "Partial",
                "processing_mode": "progression_queue_only",
                "standard_rewards_checked": False,
                "daily_portal_status": "not_checked",
                "store_portal_status": ["not_checked", "not_checked", "not_checked"],
                "progression_deferred": True,
                "progression_checked": False,
                "progression_reinspection_attempted": True,
                "progression_last_outcome_category": "empty_scan",
                "progression_deferred_reason": "No currently visible claimable reward.",
                "progression_inspection_slots_used": 4,
                "progression_inspection_attempts": 4,
                "progression_same_outcome_count": 4,
                "progression_manual_attention_required": True,
                "event_rewards": [],
            },
        ]

        records = build_account_activity_records(players)
        counts = summarize_attention_classifications(records)
        self.assertEqual(counts["action_required"], 1)
        self.assertEqual(counts["pending_reinspection"], 1)
        self.assertEqual(counts["informational"], 1)
        self.assertEqual(counts["total"], 3)

        email = build_email(
            players, "Primary Run", 1, get_ist_time() - timedelta(minutes=2), {},
            configured_player_count=3,
        )
        summary = {
            "run_label": "Primary Run",
            "started_at_ist": "2026-12-05T05:35:00+05:30",
            "finished_at_ist": "2026-12-05T06:00:00+05:30",
            "accounts_processed": 3,
            "configured_player_count": 3,
            "player_results": players,
            "account_activity": records,
            "claims_made": 3,
            "actual_failures": 0,
            "unconfirmed_claims": 0,
            "reconciliation": {
                "status": "attention_required",
                "scope": "partial_or_mixed_run",
                "warnings": ["intentional parity-test reconciliation warning"],
            },
        }
        copy_report = build_copyable_report(summary)

        self.assertIn("<span>⚠️ Need attention</span><strong>1</strong>", email)
        self.assertIn("<span>🔄 Pending Reinspection</span><strong>1</strong>", email)
        self.assertIn('<div class="kpi"><span>Need attention</span><strong>1</strong>', copy_report)
        self.assertIn('<div class="kpi"><span>Pending Reinspection</span><strong>1</strong>', copy_report)
        # Run-level reconciliation warnings affect health, not the account count.
        self.assertIn(">ATTENTION REQUIRED</span>", copy_report)

    def test_email_attention_includes_open_followup_and_recovery_rollup_pending_accounts(self):
        player = {
            "pid": "REPORTPLAYER0001",
            "display_name": "Report Player",
            "status": "Success",
            "processing_mode": "full_claim",
            "standard_rewards_checked": True,
            "daily": 1,
            "daily_portal_status": "claimed",
            "daily_unconfirmed": False,
            "store": 3,
            "standard_store_claimed_this_run": 3,
            "standard_store_claimed_indices": [1, 2, 3],
            "standard_store_portal_status": ["claimed", "claimed", "claimed"],
            "progression_checked": True,
            "has_loyalty": False,
            "event_rewards": [],
        }
        cycle = {
            "reset_date": "2026-12-06",
            "configured_player_count": 3,
            "total_claims": 4,
            "pending_player_last4": ["0003"],
        }
        meta = {"daily_cycle_email_summary": cycle}
        followups = {
            "open_items": [{
                "player_key": "FOLLOWUPPLAYER0002",
                "key": "offer-a",
                "title": "Daily Snowflake",
                "status": "still_blocked",
                "reason": "Popup safety blocked this promotion.",
                "attempts": 2,
                "player_label": "Player …0002",
            }],
            "updated_items": [{
                "player_key": "RESOLVEDPLAYER0004",
                "key": "offer-b",
                "title": "Weekly Bonus",
                "status": "resolved",
                "reason": "The portal confirmed the promotion as claimed.",
                "attempts": 1,
                "player_label": "Player …0004",
            }],
        }

        with patch("master_claimer._current_reset_date", return_value="2026-12-06"):
            email = build_email(
                [player], "Recovery Run", 1, get_ist_time() - timedelta(minutes=2),
                meta, followup_summary=followups, configured_player_count=3,
            )
            with tempfile.TemporaryDirectory() as folder:
                with patch("master_claimer.RUN_ARTIFACTS_DIR", folder):
                    summary_path = write_run_summary(
                        [player], "Recovery Run", get_ist_time() - timedelta(minutes=3),
                        get_ist_time(), True, configured_player_count=3,
                        promotional_followups=followups, daily_cycle_summary=cycle,
                    )
                saved = json.loads(Path(summary_path).read_text(encoding="utf-8"))
                self.assertEqual(saved["report_attention_count"], 2)
                self.assertEqual(saved["promotional_followups"]["open_items"][0]["player_id_last4"], "0002")
                self.assertEqual(saved["promotional_followups"]["updated_items"][0]["player_id_last4"], "0004")
                report = (Path(folder) / "run_summary.json").read_text(encoding="utf-8")
                self.assertTrue((Path(folder) / "report.html").exists())

        attention_index = email.index("⚠️ Need attention")
        self.assertIn("<strong>2</strong>", email[attention_index:attention_index + 100])
        self.assertIn('"report_attention_count": 2', report)
        self.assertIn('"player_id_last4": "0002"', report)
        self.assertIn("Weekly Bonus", report)
        self.assertIn('"player_id_last4": "0004"', report)
        self.assertIn('"status": "resolved"', report)


    def test_progression_report_scope_comes_from_run_level_flag_not_account_metadata(self):
        player = {
            "pid": "PPSCOPE0001",
            "display_name": "PP Scope",
            "status": "Partial",
            "processing_mode": "full_claim",
            "standard_rewards_checked": False,
            "progression": 1,
            "progression_deferred": True,
            "progression_checked": False,
            "progression_claim_attempted": True,
            "progression_reinspection_attempted": True,
            "progression_last_outcome_category": "empty_scan",
            "progression_deferred_reason": "No currently visible claimable reward.",
            "progression_inspection_slots_used": 1,
            "event_rewards": [],
        }
        with patch("master_claimer.PROGRESSION_QUEUE_ONLY", True):
            email = build_email(
                [player], "Immediate Progression Recovery", 1,
                get_ist_time() - timedelta(minutes=2), {},
                configured_player_count=37,
            )
        copy_report = build_copyable_report({
            "run_label": "Immediate Progression Recovery",
            "progression_queue_only": True,
            "accounts_processed": 1,
            "configured_player_count": 37,
            "player_results": [player],
            "actual_failures": 0,
            "unconfirmed_claims": 0,
            "reconciliation": {"status": "matched", "scope": "partial_or_mixed_run", "warnings": []},
        })
        self.assertIn("Progression-only inspection", email)
        self.assertNotIn("<span>Daily</span>", email)
        self.assertIn("Progression-only inspection", copy_report)
        self.assertNotIn("<strong>Daily</strong>", copy_report)
        self.assertNotIn("Snowflake Wallet Balance", copy_report)

        queue_metadata_only = {**player, "processing_mode": "progression_queue_only"}
        with patch("master_claimer.PROGRESSION_QUEUE_ONLY", False):
            not_pp_run_email = build_email(
                [queue_metadata_only], "Immediate Progression Recovery", 1,
                get_ist_time() - timedelta(minutes=2), {},
                configured_player_count=37,
            )
        self.assertNotIn("Progression-only inspection", not_pp_run_email)
        self.assertIn(">Daily Reward</strong>", not_pp_run_email)

    @patch("master_claimer.PROGRESSION_QUEUE_ONLY", True)
    def test_progression_only_recovery_displays_confirmed_progression_claims(self):
        player = {
            "pid": "PPRECOVERY0005",
            "display_name": "Recovery Player",
            "status": "Partial",
            # Deliberately mismatched account metadata: the run-level flag is authoritative.
            "processing_mode": "full_claim",
            "standard_rewards_checked": False,
            "daily_portal_status": "not_checked",
            "store_portal_status": ["not_checked", "not_checked", "not_checked"],
            "progression": 5,
            "progression_deferred": True,
            "progression_checked": False,
            "progression_claim_attempted": True,
            "progression_reinspection_attempted": True,
            "progression_last_outcome_category": "empty_scan",
            "progression_deferred_reason": "No currently visible claimable reward.",
            "progression_inspection_slots_used": 1,
            "progression_manual_attention_required": False,
            "event_rewards": [],
        }
        email = build_email(
            [player], "Immediate Progression Recovery", 1,
            get_ist_time() - timedelta(minutes=2), {},
            configured_player_count=37,
        )
        copy_report = build_copyable_report({
            "run_label": "Immediate Progression Recovery",
            "progression_queue_only": True,
            "started_at_ist": "2026-12-05T06:13:00+05:30",
            "finished_at_ist": "2026-12-05T06:15:00+05:30",
            "accounts_processed": 1,
            "configured_player_count": 37,
            "player_results": [player],
            "claims_made": 5,
            "actual_failures": 0,
            "unconfirmed_claims": 0,
            "reconciliation": {"status": "matched", "scope": "partial_or_mixed_run", "warnings": []},
        })

        self.assertEqual(report_visible_confirmed_claim_total([player]), 5)
        self.assertIn("<span>🎁 Confirmed claims</span><strong>5</strong>", email)
        self.assertIn('<div class="kpi"><span>Confirmed claims</span><strong>5</strong>', copy_report)
        self.assertIn("Progression-only inspection", email)
        self.assertIn("Progression-only inspection", copy_report)
        self.assertNotIn("<span>Daily</span>", email)
        self.assertNotIn("<strong>Daily</strong>", copy_report)



    def test_afternoon_backup_email_shows_cumulative_cycle_claim_total(self):
        player = self.sample_player()
        player["event_rewards"] = []
        cycle = {
            "reset_date": _current_reset_date(),
            "configured_player_count": 1,
            "accounts_complete": 1,
            "accounts_pending": 0,
            "claim_totals": {
                "daily": 1, "store": 3, "promotions": 1,
                "progression": 1, "loyalty": 0, "events": 0,
            },
            "total_claims": 6,
            "primary_claim_totals": {
                "daily": 1, "store": 3, "promotions": 0,
                "progression": 0, "loyalty": 0, "events": 0,
            },
            "recovery_claim_totals": {
                "daily": 0, "store": 0, "promotions": 0,
                "progression": 1, "loyalty": 0, "events": 0,
            },
            "backup_claim_totals": {
                "daily": 0, "store": 0, "promotions": 1,
                "progression": 0, "loyalty": 0, "events": 0,
            },
            "recovery_claims_added": 1,
            "backup_claims_added": 1,
            "recovery_runs_count": 1,
            "backup_runs_count": 1,
            "recovery_accounts_count": 1,
            "backup_accounts_count": 1,
            "pending_player_last4": [],
            "recovered_player_last4": [],
            "backup_player_last4": [],
            "cycle_complete": True,
        }
        with patch("master_claimer._cycle_health_snapshot_for_report", return_value=None):
            report = build_email(
                [player], "Evening Full Run #2", 2,
                get_ist_time() - timedelta(seconds=30),
                {"daily_cycle_email_summary": cycle},
                configured_player_count=1,
            )

        self.assertIn("<span>🎁 Confirmed claims</span><strong>6</strong>", report)
        self.assertIn("<span>👥 Accounts complete</span><strong>1 / 1</strong>", report)
        self.assertIn("Today&#x27;s Reward Cycle", report)
        self.assertIn("additional claims after primary", report)



    def test_copy_report_uses_cycle_total_for_afternoon_backup_with_empty_player_detail(self):
        report = build_copyable_report({
            "run_label": "Evening Full Run #2",
            "accounts_processed": 0,
            "configured_player_count": 37,
            "report_cycle_rollup_total": 184,
            "totals": {"all_claims_this_run": 0},
            "player_results": [],
            "account_activity": [],
        })

        self.assertIn('<span>Confirmed claims</span><strong>184</strong>', report)
        self.assertIn("Cumulative portal-confirmed claims in today&#x27;s reset cycle", report)


    def test_backup_followups_include_only_current_reset_pending_exact_bot_targets(self):
        current_result = {
            "pid": "BOTRETRYPLAYER0001", "display_name": "Retry Player", "status": "Partial",
            "processing_mode": "full_claim", "daily_unconfirmed": True,
            "store_unconfirmed_indices": [2], "progression_unconfirmed": True,
            "progression_deferred": False, "progression_reinspection_attempted": False,
            "progression_unconfirmed_card_signature": "milestone:bronze-100",
            "event_rewards_retry_required": True,
            "event_rewards": [{"program_id": "event-program-7", "retry_required": True, "retry_thresholds": [100, 200]}],
            "preexisting_portal_claims": [{"reward_category": "daily", "reward_name": "Player claimed history", "actor": "player"}],
        }
        meta = {
            "player_display_names": {"BOTRETRYPLAYER0001": "Retry Player"},
            "full_claim_coverage": {
                "BOTRETRYPLAYER0001": {"reset_date": "2026-12-08", "status": "pending", "retry_required": True},
                "RESOLVEDPLAYER0002": {"reset_date": "2026-12-08", "status": "complete", "retry_required": False},
                "OLDRESETPLAYER0003": {"reset_date": "2026-12-07", "status": "pending", "retry_required": True},
                "CLEAREDPLAYER0004": {"reset_date": "2026-12-08", "status": "pending", "retry_required": False},
            },
            "last_full_run": {
                "run_label": "Primary Run",
                "retry_player_ids": ["BOTRETRYPLAYER0001", "RESOLVEDPLAYER0002", "OLDRESETPLAYER0003", "CLEAREDPLAYER0004"],
                "retry_targets_by_player": {
                    "BOTRETRYPLAYER0001": {"daily_unconfirmed": True, "store_unconfirmed_indices": [1, 2]},
                    "RESOLVEDPLAYER0002": {"daily_unconfirmed": True},
                    "OLDRESETPLAYER0003": {"daily_unconfirmed": True},
                    "CLEAREDPLAYER0004": {"daily_unconfirmed": True},
                },
            },
        }
        entries = build_outstanding_bot_followups(
            [current_result], meta, reset_date="2026-12-08", run_label="Afternoon Full Run #1"
        )
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["display_name"], "Retry Player")
        self.assertEqual(entries[0]["player_id_last4"], "0001")
        self.assertIn("Daily Reward", entries[0]["targets"])
        self.assertIn("Cash (Daily)", entries[0]["targets"])
        self.assertIn("Progression Program — saved exact card target", entries[0]["targets"])
        self.assertIn("Event Reward · event-program-7 · tier threshold(s) 100, 200", entries[0]["targets"])
        self.assertNotIn("Gold (Daily)", entries[0]["targets"])
        self.assertNotIn("Player claimed history", " ".join(entries[0]["targets"]))
        self.assertIn("availability not revalidated", entries[0]["status"])

    def test_report_only_observation_gaps_do_not_create_or_mutate_retry_targets(self):
        meta = {"full_claim_coverage": {}}
        before = json.loads(json.dumps(meta))
        audit = {
            "attention_items": [{
                "display_name": "FREAK2511",
                "player_id_last4": "7B36",
                "targets": ["Daily Snowflake · not observed"],
                "reason": "Claim state and eligibility are unknown. Report-only; no claim retry is scheduled.",
                "status": "report_only_observation_gap",
                "report_only": True,
            }]
        }
        entries = build_outstanding_bot_followups(
            [], meta, reset_date="2026-12-12", run_label="Primary Run",
            report_observation_audit=audit,
        )
        self.assertEqual(len(entries), 1)
        self.assertTrue(entries[0]["report_only"])
        self.assertEqual(entries[0]["status"], "Report-only · no claim retry scheduled")
        self.assertIn("Daily Snowflake · not observed", entries[0]["targets"])
        self.assertEqual(meta, before)
        self.assertEqual(meta["full_claim_coverage"], {})

    def test_backup_followups_use_saved_full_run_target_when_last_run_was_promotional_only(self):
        meta = {
            "full_claim_coverage": {"BOTRETRYPLAYER0005": {"reset_date": "2026-12-08", "status": "pending", "retry_required": True}},
            "last_run": {"run_label": "Promotional Check #1", "retry_player_ids": [], "retry_targets_by_player": {}},
            "last_full_run": {
                "run_label": "Primary Run", "retry_player_ids": ["BOTRETRYPLAYER0005"],
                "retry_targets_by_player": {"BOTRETRYPLAYER0005": {"daily_unconfirmed": True}},
            },
        }
        entries = build_outstanding_bot_followups([], meta, reset_date="2026-12-08", run_label="Evening Full Run #2")
        self.assertEqual(entries[0]["targets"], ["Daily Reward"])
        self.assertEqual(entries[0]["source_run_label"], "Primary Run")

    def test_deferred_progression_and_player_claimed_history_do_not_create_bot_retry_targets(self):
        deferred = {
            "pid": "DEFERREDPLAYER0006", "display_name": "Deferred Player", "status": "Partial",
            "processing_mode": "full_claim", "progression_unconfirmed": True,
            "progression_deferred": True, "progression_reinspection_attempted": True,
            "preexisting_portal_claims": [{"reward_category": "progression", "reward_name": "Player claimed tier", "actor": "player"}],
        }
        meta = {
            "full_claim_coverage": {"DEFERREDPLAYER0006": {"reset_date": "2026-12-08", "status": "complete", "retry_required": False}},
        }
        entries = build_outstanding_bot_followups([deferred], meta, reset_date="2026-12-08", run_label="Afternoon Full Run #1")
        self.assertEqual(entries, [])

    def test_change_only_full_roster_email_keeps_preexisting_and_actor_unknown_claim_lists(self):
        player_id = "CHANGETESTPLAYER0001"
        player = {
            "pid": player_id,
            "display_name": "Change Test Player",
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
            "progression": 0,
            "loyalty": 0,
            "has_loyalty": False,
            "promotions_observed": [],
            "event_rewards": [],
            "preexisting_portal_claims": [{
                "player_id": player_id,
                "display_name": "Change Test Player",
                "reward_category": "progression",
                "reward_name": "Historical Milestone",
                "actor": "player",
            }],
        }
        with patch("master_claimer.load_claim_history", return_value={}), \
             patch("master_claimer.get_last_daily_reset", return_value=datetime(2026, 12, 9, 5, 30)), \
             patch("master_claimer.load_portal_claim_audit", return_value={}), \
             patch("master_claimer._portal_claim_reset_day_count", return_value=1):
            report = build_email(
                [player],
                "Primary Run",
                1,
                get_ist_time() - timedelta(minutes=2),
                {"run_comparison": {"status": "baseline_pending"}},
                configured_player_count=1,
            )

        self.assertIn("Already Claimed Before Bot Check", report)
        self.assertIn("Player-attributed under two-actor model × 1", report)
        self.assertIn("Unresolved portal-claimed rewards · 2 observation(s)", report)
        self.assertIn("Change Test Player · …0001", report)
        self.assertIn("Daily Reward · Actor unknown", report)
        self.assertIn("Cash Daily · Actor unknown", report)
        self.assertNotIn(player_id, report)


    def test_compact_preexisting_claim_email_groups_by_account_and_omits_reward_timestamps(self):
        result = {
            "pid": "HISTORICALPLAYER0007", "display_name": "Historical Player",
            "processing_mode": "full_claim", "standard_rewards_checked": True, "daily_unconfirmed": False,
            "preexisting_portal_claims": [{
                "player_id": "HISTORICALPLAYER0007", "display_name": "Historical Player",
                "reward_category": "store", "reward_name": "Legacy Tier Reward XYZ", "actor": "player",
                "first_observed_at_ist": "2026-12-08T05:45:00+05:30",
                "last_observed_at_ist": "2026-12-08T12:05:00+05:30",
            }],
        }
        with patch("master_claimer.load_portal_claim_audit", return_value={}), \
             patch("master_claimer._portal_claim_reset_day_count", return_value=1):
            report = build_preexisting_portal_claim_section([result], compact=True)
        self.assertIn("Historical Player · …0007", report)
        self.assertIn("Store × 1", report)
        self.assertIn("Player-attributed under two-actor model × 1", report)
        self.assertIn("not outstanding bot retry targets", report)
        self.assertNotIn("Legacy Tier Reward XYZ", report)
        self.assertNotIn("05:45:00", report)
        self.assertNotIn("12:05:00", report)

    def test_afternoon_backup_email_uses_compact_loyalty_progression_wallet_and_history_sections(self):
        player = {
            "pid": "BACKUPREPORTPLAYER0008", "display_name": "Backup Report Player",
            "status": "Success", "processing_mode": "full_claim", "standard_rewards_checked": True,
            "daily": 0, "store": 0, "progression": 0, "loyalty": 0,
            "daily_portal_status": "claimed", "daily_unconfirmed": False,
            "store_portal_status": ["claimed", "claimed", "claimed"], "store_unconfirmed_indices": [],
            "has_loyalty": True,
            "loyalty_program": {
                "status": "checked", "claimed_count": 0,
                "snapshot": {
                    "status": "observed", "program_title": "Loyalty Program",
                    "observed_at": "2026-12-08T12:00:00+05:30", "ends_in_text": "Ends in 20d",
                    "cycle_key": "loyalty-program:2026-12-28", "current_level": "Bronze",
                    "lp_balance": {"status": "observed", "value": 24, "next_level_threshold": 40},
                    "tiers": [
                        {"tier_name": "Bronze", "threshold": 40, "status": "delivered"},
                        {"tier_name": "Silver", "threshold": 70, "status": "locked"},
                    ],
                },
            },
            "grenade_balance": {"status": "pass", "current_count": 78, "expected_minimum": 78,
                                "next_milestone": 123, "remaining_to_next_milestone": 45},
            "snowflake_balance": {
                "source": "portal_wallet_header", "status": "observed", "value": 5,
                "observed_at": "2026-12-08T12:00:00+05:30",
            },
            "preexisting_portal_claims": [{
                "player_id": "BACKUPREPORTPLAYER0008", "display_name": "Backup Report Player",
                "reward_category": "store", "reward_name": "Legacy Tier Reward XYZ", "actor": "player",
                "first_observed_at_ist": "2026-12-08T05:45:00+05:30",
                "last_observed_at_ist": "2026-12-08T12:05:00+05:30",
            }],
            "promotions_observed": [], "event_rewards": [],
        }
        followups = [{
            "display_name": "Backup Report Player", "player_id_last4": "0008",
            "targets": ["Cash (Daily)"], "source_run_label": "Primary Run",
            "status": "Saved target · portal availability not revalidated",
        }]
        with patch("master_claimer.load_claim_history", return_value={}), \
             patch("master_claimer.get_last_daily_reset", return_value="2026-12-08T05:30:00"), \
             patch("master_claimer.load_portal_claim_audit", return_value={}), \
             patch("master_claimer._portal_claim_reset_day_count", return_value=1):
            report = build_email(
                [player], "Afternoon Full Run #1", 1, get_ist_time() - timedelta(minutes=5), {},
                configured_player_count=1, outstanding_bot_followups=followups,
            )
        self.assertIn("Backup Cycle Detail — Compact", report)
        self.assertIn("LP distribution: 24 LP (1)", report)
        self.assertIn("Visible tier totals only: Delivered 1 · Locked 1", report)
        self.assertIn("Progression Program and Grenade Balance", report)
        self.assertIn("Wallet coverage: 1/1 read · 0 unavailable · 0 not checked", report)
        self.assertIn("Outstanding Bot Follow-ups", report)
        self.assertIn("Cash (Daily)", report)
        self.assertIn("Already Claimed Before Bot Check", report)
        self.assertNotIn("Loyalty Program — LP progress", report)
        self.assertNotIn("Visible tier-card states only", report)
        self.assertNotIn("Snowflake Wallet Balance</div>", report)
        self.assertNotIn("Legacy Tier Reward XYZ", report)
        self.assertNotIn("05:45:00", report)
        self.assertNotIn("12:05:00", report)

    def test_player_claimed_history_without_pending_bot_coverage_is_not_carried_forward(self):
        result = {
            "pid": "PLAYERCLAIMEDONLY0009", "display_name": "Player Claimed Only",
            "status": "Success", "processing_mode": "full_claim",
            "preexisting_portal_claims": [{
                "reward_category": "store", "reward_name": "Historical tier",
                "actor": "player",
            }],
        }
        entries = build_outstanding_bot_followups(
            [result], {"full_claim_coverage": {}},
            reset_date="2026-12-08", run_label="Evening Full Run #2",
        )
        self.assertEqual(entries, [])

    def test_backup_followup_does_not_reuse_stale_target_after_new_reward_inspection(self):
        inspected_failure = {
            "pid": "PROGRESSIONUNKNOWN0011", "display_name": "Progression Unknown",
            "status": "Partial", "processing_mode": "full_claim",
            "progression_unconfirmed": True, "progression_deferred": False,
            "progression_reinspection_attempted": False,
        }
        meta = {
            "full_claim_coverage": {
                "PROGRESSIONUNKNOWN0011": {
                    "reset_date": "2026-12-08", "status": "pending", "retry_required": True,
                },
            },
            "last_full_run": {
                "run_label": "Primary Run",
                "retry_player_ids": ["PROGRESSIONUNKNOWN0011"],
                "retry_targets_by_player": {
                    "PROGRESSIONUNKNOWN0011": {"daily_unconfirmed": True},
                },
            },
        }
        entries = build_outstanding_bot_followups(
            [inspected_failure], meta, reset_date="2026-12-08",
            run_label="Afternoon Full Run #1",
        )
        self.assertEqual(len(entries), 1)
        self.assertNotIn("Daily Reward", entries[0]["targets"])
        self.assertIn(
            "Progression Program — pending marker; card signature unavailable",
            entries[0]["targets"],
        )
        self.assertIn("Account-level follow-up", entries[0]["status"])

    def test_backup_followup_login_failure_preserves_prior_exact_reward_target(self):
        failed_login = {
            "pid": "LOGINFAILEDPLAYER0010", "display_name": "Login Failed Player",
            "status": "Login Failed", "processing_mode": "full_claim",
        }
        meta = {
            "full_claim_coverage": {
                "LOGINFAILEDPLAYER0010": {"reset_date": "2026-12-08", "status": "pending", "retry_required": True},
            },
            "last_run": {
                "run_label": "Primary Run", "retry_player_ids": ["LOGINFAILEDPLAYER0010"],
                "retry_targets_by_player": {"LOGINFAILEDPLAYER0010": {"daily_unconfirmed": True}},
            },
        }
        entries = build_outstanding_bot_followups(
            [failed_login], meta, reset_date="2026-12-08", run_label="Afternoon Full Run #1",
        )
        self.assertEqual(entries[0]["targets"], ["Daily Reward", "Account login verification"])
        self.assertEqual(entries[0]["source_run_label"], "Primary Run")
        self.assertIn("portal availability not revalidated", entries[0]["status"])



if __name__ == "__main__":
    unittest.main()
