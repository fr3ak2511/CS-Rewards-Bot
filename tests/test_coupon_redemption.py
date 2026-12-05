import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from coupon_redemption import (
    NO_RESUBMIT_STATUSES,
    _REWARD_SUCCESS_DIALOG_MARKER,
    _REWARD_SUCCESS_DIALOG_CAPTURE_JS,
    _get_coupon_record,
    _record_account,
    classify_portal_response,
    account_key,
    load_configured_player_ids,
    masked_identifier,
    normalize_coupon_code,
    redeem_coupon_for_player,
    select_player_ids,
    select_full_roster_order,
    _response_text,
    _wait_for_click_target,
    _wait_for_response,
    _observe_post_dismissal_response,
    POST_DISMISSAL_RESPONSE_SECONDS,
    write_run_outputs,
    run_sequential_redemptions,
)


class CouponRedemptionPureFunctionTests(unittest.TestCase):
    def test_coupon_code_normalization_and_validation(self):
        self.assertEqual(normalize_coupon_code(" nextmission2027 "), "NEXTMISSION2027")
        for value in ("", "ABC", "CODE WITH SPACE", "CODE/123", "X" * 65):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_coupon_code(value)

    def test_account_key_matches_existing_claim_history_player_id_convention(self):
        self.assertEqual(account_key("Player123"), "PLAYER123")
        self.assertEqual(account_key(" player123 "), account_key("PLAYER123"))
        self.assertNotEqual(account_key("Player123"), account_key("Player124"))

    def test_masked_identifier_never_returns_full_id(self):
        self.assertEqual(masked_identifier("856EB1365FA9D02E"), "••••D02E")
        self.assertNotIn("856EB1365FA9D02E", masked_identifier("856EB1365FA9D02E"))

    def test_portal_success_requires_specific_positive_confirmation(self):
        self.assertEqual(
            classify_portal_response("Coupon redeemed successfully! Your reward has been added."),
            "REDEEMED",
        )
        self.assertEqual(
            classify_portal_response("Congratulations, you have received your reward."),
            "REDEEMED",
        )

    def test_already_redeemed_is_not_reported_as_new_success(self):
        for message in (
            "This coupon has already been redeemed.",
            "Coupon was already used",
        ):
            with self.subTest(message=message):
                self.assertEqual(classify_portal_response(message), "ALREADY_REDEEMED")

    def test_expired_or_invalid_codes_are_rejected_only_with_explicit_text(self):
        self.assertEqual(classify_portal_response("Invalid coupon code"), "REJECTED")
        self.assertEqual(classify_portal_response("This code is expired"), "REJECTED")

    def test_ambiguous_response_never_becomes_success_or_zero(self):
        for text in ("", "Redeem", "Please try again", "Something went wrong"):
            with self.subTest(text=text):
                self.assertEqual(classify_portal_response(text), "VERIFY_REQUIRED")

    def test_raw_your_rewards_continue_text_is_not_enough_to_confirm_redemption(self):
        self.assertEqual(classify_portal_response("Your rewards! Continue"), "VERIFY_REQUIRED")
        self.assertEqual(
            classify_portal_response("Your rewards! Continue Exclusive Discount Activated! Purchase or Lose it!"),
            "VERIFY_REQUIRED",
        )

    def test_validated_reward_dialog_marker_is_an_explicit_success_signal(self):
        response = f"Your rewards! Continue [{_REWARD_SUCCESS_DIALOG_MARKER}]"
        self.assertEqual(classify_portal_response(response), "REDEEMED")

    def test_reward_dialog_dom_signature_is_scoped_and_requires_unique_continue_and_close(self):
        self.assertIn("pathname !== '/redeem-coupon'", _REWARD_SUCCESS_DIALOG_CAPTURE_JS)
        self.assertIn("lines[0] === 'your rewards!'", _REWARD_SUCCESS_DIALOG_CAPTURE_JS)
        self.assertIn("continueControls.length !== 1", _REWARD_SUCCESS_DIALOG_CAPTURE_JS)
        self.assertIn("nonCloseControls.length !== 1", _REWARD_SUCCESS_DIALOG_CAPTURE_JS)
        self.assertIn("closeControls.length < 1", _REWARD_SUCCESS_DIALOG_CAPTURE_JS)
        self.assertIn("inTopRight", _REWARD_SUCCESS_DIALOG_CAPTURE_JS)
        self.assertIn("exclusive discount activated", _REWARD_SUCCESS_DIALOG_CAPTURE_JS)

    def test_uncertain_and_final_states_are_non_retryable(self):
        expected = {"IN_PROGRESS", "VERIFY_REQUIRED", "REDEEMED", "ALREADY_REDEEMED", "REJECTED"}
        self.assertTrue(expected.issubset(NO_RESUBMIT_STATUSES))
        self.assertNotIn("NOT_ATTEMPTED", NO_RESUBMIT_STATUSES)

    def test_waits_for_explicit_portal_outcome_after_generic_page_text(self):
        before = {"body": "Redeem Your Rewards", "messages": ""}
        snapshots = [
            {"body": "Your rewards! Continue", "messages": "Your rewards! Continue"},
            {
                "body": "Your rewards! Continue Coupon was already used",
                "messages": "Your rewards! Continue\nCoupon was already used",
            },
        ]
        with patch("coupon_redemption._read_portal_snapshot", side_effect=snapshots) as reader:
            with patch("coupon_redemption.time.monotonic", side_effect=[0, 0, 1]):
                with patch("coupon_redemption.time.sleep", return_value=None):
                    response = _wait_for_response(object(), before, seconds=12)
        self.assertIn("Coupon was already used", response)
        self.assertEqual(classify_portal_response(response), "ALREADY_REDEEMED")
        self.assertEqual(reader.call_count, 2)

    def test_stale_preexisting_alert_is_not_mistaken_for_this_submission(self):
        before = {"body": "Redeem Your Rewards", "messages": "Earlier success notice"}
        after = {"body": "Redeem Your Rewards", "messages": "Earlier success notice"}
        self.assertEqual(_response_text(before, after), "")

        changed = {"body": "Redeem Your Rewards", "messages": "Earlier success notice\nCoupon redeemed successfully"}
        self.assertEqual(_response_text(before, changed), "Coupon redeemed successfully")

    def test_body_text_reflow_does_not_reintroduce_a_stale_explicit_preclick_notice(self):
        before = {
            "body": "Redeem Your Rewards\nCoupon was already used",
            "messages": "Coupon was already used",
        }
        after = {
            "body": "Your rewards! Continue\nCoupon was already used",
            "messages": "Coupon was already used",
        }
        self.assertEqual(_response_text(before, after), "")

    def test_body_text_reflow_can_still_capture_a_fresh_explicit_result(self):
        before = {"body": "Redeem Your Rewards", "messages": ""}
        after = {
            "body": "Your rewards! Continue\nCoupon was already used",
            "messages": "",
        }
        response = _response_text(before, after)
        self.assertIn("Coupon was already used", response)
        self.assertEqual(classify_portal_response(response), "ALREADY_REDEEMED")

    def test_new_validated_reward_dialog_is_detected_as_redemption(self):
        before = {
            "body": "Redeem Your Rewards",
            "messages": "",
            "reward_success_dialogs": [],
        }
        after = {
            "body": "Your rewards!\nContinue",
            "messages": "",
            "reward_success_dialogs": [_REWARD_SUCCESS_DIALOG_MARKER],
        }
        response = _response_text(before, after)
        self.assertIn(_REWARD_SUCCESS_DIALOG_MARKER, response)
        self.assertEqual(classify_portal_response(response), "REDEEMED")

    def test_preexisting_reward_dialog_signature_is_not_attributed_to_new_click(self):
        before = {
            "body": "Your rewards!\nContinue",
            "messages": "",
            "reward_success_dialogs": [_REWARD_SUCCESS_DIALOG_MARKER],
        }
        after = {
            "body": "Your rewards!\nContinue",
            "messages": "",
            "reward_success_dialogs": [_REWARD_SUCCESS_DIALOG_MARKER],
        }
        response = _response_text(before, after)
        self.assertEqual(response, "")
        self.assertEqual(classify_portal_response(response), "VERIFY_REQUIRED")

    def test_unvalidated_reward_text_does_not_override_explicit_duplicate_response(self):
        before = {"body": "Redeem Your Rewards", "messages": "", "reward_success_dialogs": []}
        after = {
            "body": "Your rewards!\nContinue",
            "messages": "Coupon was already used",
            "reward_success_dialogs": [],
        }
        response = _response_text(before, after)
        self.assertEqual(response, "Coupon was already used")
        self.assertEqual(classify_portal_response(response), "ALREADY_REDEEMED")

    def test_explicit_duplicate_message_precedes_new_reward_success_dialog(self):
        before = {
            "body": "Redeem Your Rewards",
            "messages": "",
            "reward_success_dialogs": [],
        }
        after = {
            "body": "Your rewards!\\nContinue",
            "messages": "Coupon was already used",
            "reward_success_dialogs": [_REWARD_SUCCESS_DIALOG_MARKER],
        }
        response = _response_text(before, after)
        self.assertEqual(response, "Coupon was already used")
        self.assertEqual(classify_portal_response(response), "ALREADY_REDEEMED")

    def test_explicit_rejection_message_precedes_new_reward_success_dialog(self):
        before = {
            "body": "Redeem Your Rewards",
            "messages": "",
            "reward_success_dialogs": [],
        }
        after = {
            "body": "Your rewards!\\nContinue",
            "messages": "Invalid coupon code",
            "reward_success_dialogs": [_REWARD_SUCCESS_DIALOG_MARKER],
        }
        response = _response_text(before, after)
        self.assertEqual(response, "Invalid coupon code")
        self.assertEqual(classify_portal_response(response), "REJECTED")

    def test_post_dismissal_observation_promotes_only_explicit_portal_outcomes(self):
        driver = object()
        before = {"body": "Redeem Your Rewards", "messages": "Old notice"}
        cases = (
            ("Coupon was already used", "ALREADY_REDEEMED"),
            ("Coupon redeemed successfully! Your reward has been added.", "REDEEMED"),
            ("Invalid coupon code", "REJECTED"),
            ("Your rewards! Continue\nExclusive Discount Activated! Store Bonus", "VERIFY_REQUIRED"),
        )
        for portal_text, expected_status in cases:
            with self.subTest(portal_text=portal_text):
                with patch("coupon_redemption._wait_for_response", return_value=portal_text) as waiter:
                    status, observed_response = _observe_post_dismissal_response(
                        driver, before, "VERIFY_REQUIRED", ""
                    )
                self.assertEqual(status, expected_status)
                if expected_status == "VERIFY_REQUIRED":
                    self.assertEqual(observed_response, "")
                else:
                    self.assertEqual(observed_response, portal_text)
                waiter.assert_called_once_with(
                    driver, before, seconds=POST_DISMISSAL_RESPONSE_SECONDS
                )

    def test_post_dismissal_observation_skips_explicit_or_guard_blocked_results(self):
        driver = object()
        before = {"body": "Redeem Your Rewards", "messages": ""}
        cases = (
            ("ALREADY_REDEEMED", ""),
            ("REDEEMED", ""),
            ("REJECTED", ""),
            ("VERIFY_REQUIRED", "post_result:RuntimeError:unknown_overlay"),
        )
        for current_status, guard_error in cases:
            with self.subTest(current_status=current_status, guard_error=guard_error):
                with patch("coupon_redemption._wait_for_response") as waiter:
                    status, response = _observe_post_dismissal_response(
                        driver, before, current_status, guard_error
                    )
                self.assertEqual(status, current_status)
                self.assertEqual(response, "")
                waiter.assert_not_called()

    def test_single_account_must_be_in_configured_roster(self):
        ids = ["AAAA1111", "BBBB2222"]
        self.assertEqual(select_player_ids("single_account", "BBBB2222", ids), ["BBBB2222"])
        with self.assertRaises(ValueError):
            select_player_ids("single_account", "CCCC3333", ids)
        with self.assertRaises(ValueError):
            select_player_ids("single_account", "", ids)

    def test_full_roster_cannot_be_combined_with_individual_id(self):
        ids = ["AAAA1111", "BBBB2222"]
        self.assertEqual(select_player_ids("full_roster", "", ids), ids)
        with self.assertRaises(ValueError):
            select_player_ids("full_roster", "AAAA1111", ids)

    def test_roster_validation_requires_unique_player_ids(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "players.csv"
            path.write_text("player_id,has_loyalty\nAAAA1111,true\nBBBB2222,false\n", encoding="utf-8")
            self.assertEqual(load_configured_player_ids(path), ["AAAA1111", "BBBB2222"])
            path.write_text("player_id,has_loyalty\nAAAA1111,true\nAAAA1111,false\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_configured_player_ids(path)

    def test_workflow_is_manual_confirmed_production_only_and_serialized(self):
        workflow = Path(".github/workflows/coupon-redemption.yml").read_text(encoding="utf-8")
        coupon_script = Path("coupon_redemption.py").read_text(encoding="utf-8")
        self.assertIn("from master_claimer import create_driver, login_to_hub, close_popup", coupon_script)
        self.assertIn("popup_guard_func=close_popup", coupon_script)
        self.assertIn("workflow_dispatch:", workflow)
        self.assertNotIn("\n  schedule:", workflow)
        self.assertIn("group: rewards-claimer", workflow)
        self.assertIn('GITHUB_REF" != "refs/heads/prod"', workflow)
        self.assertIn("confirm_execution", workflow)
        self.assertNotIn("COUPON_LEDGER_HMAC_KEY", workflow)
        self.assertIn("ref: runtime-state", workflow)
        self.assertIn("coupon_evidence/", workflow)


class FakeElement:
    def __init__(self, driver, events):
        self.driver = driver
        self.events = events
        self.value = ""
        self.click_count = 0

    def is_displayed(self):
        return True

    def is_enabled(self):
        return True

    def clear(self):
        self.value = ""

    def send_keys(self, value):
        self.value += value

    def get_attribute(self, name):
        return self.value if name == "value" else None

    def click(self):
        self.click_count += 1
        self.events.append("redeem_click")
        self.driver.clicked = True


class FakeDriver:
    def __init__(self, response="Coupon redeemed successfully! Your reward has been added."):
        self.events = []
        self.input = FakeElement(self, self.events)
        self.button = FakeElement(self, self.events)
        self.clicked = False
        self.response = response
        self.click_preflight = {"ready": True}
        self.final_click_preflight = {
            "ready": True,
            "before": {"body": "Redeem Your Rewards", "messages": []},
        }
        self.last_final_preflight_element = None
        self.last_final_preflight_script = ""
        self.quit_called = False

    def get(self, url):
        self.url = url
        self.visited_urls = getattr(self, "visited_urls", []) + [url]

    def find_elements(self, by, xpath):
        return [self.input] if "//input" in xpath else [self.button]

    def execute_script(self, script, *args):
        if "COUPON_FINAL_CLICK_PREFLIGHT_V1" in script:
            self.events.append("final_click_preflight")
            self.last_final_preflight_script = script
            self.last_final_preflight_element = args[0]
            return self.final_click_preflight
        if "COUPON_PORTAL_SNAPSHOT_V2" in script:
            body = self.response if self.clicked else "Redeem Your Rewards"
            return {"body": body, "messages": [], "reward_success_dialogs": []}
        if "elementFromPoint" in script:
            return self.click_preflight
        body = self.response if self.clicked else "Redeem Your Rewards"
        return {"body": body, "messages": []}

    def save_screenshot(self, path):
        # Existing lifecycle tests opt out; screenshot-specific tests use ScreenshotDriver.
        return False

    def quit(self):
        self.quit_called = True


class ScreenshotDriver(FakeDriver):
    def save_screenshot(self, path):
        Path(path).write_bytes(b"test-png-evidence")
        return True


class RewardSuccessDialogDriver(FakeDriver):
    def execute_script(self, script, *args):
        if "COUPON_FINAL_CLICK_PREFLIGHT_V1" in script:
            self.events.append("final_click_preflight")
            self.last_final_preflight_script = script
            self.last_final_preflight_element = args[0]
            return {
                "ready": True,
                "before": {
                    "body": "Redeem Your Rewards",
                    "messages": [],
                    "reward_success_dialogs": [],
                },
            }
        if "COUPON_PORTAL_SNAPSHOT_V2" in script:
            return {
                "body": "Your rewards!\\nContinue" if self.clicked else "Redeem Your Rewards",
                "messages": [],
                "reward_success_dialogs": (
                    [_REWARD_SUCCESS_DIALOG_MARKER] if self.clicked else []
                ),
            }
        return super().execute_script(script, *args)


class CouponRedemptionLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.ledger = {"schema_version": 1, "coupons": {}}
        self.player_id = "856EB1365FA9D02E"
        self.code = "NEXTMISSION2027"

    def test_click_preflight_identifies_an_overlay_without_clicking_through_it(self):
        driver = FakeDriver()
        driver.click_preflight = {
            "ready": False,
            "reason": "click_point_obscured",
            "blocker": {"tag": "div", "class_name": "modal-backdrop", "text": "Loading"},
        }
        state = _wait_for_click_target(driver, driver.button, seconds=0)
        self.assertEqual(state["reason"], "click_point_obscured")
        self.assertEqual(state["blocker"]["class_name"], "modal-backdrop")

    def test_obstructed_button_is_not_clicked_and_is_recorded_as_not_attempted(self):
        driver = FakeDriver()
        driver.click_preflight = {
            "ready": False,
            "reason": "click_point_obscured",
            "blocker": {"tag": "div", "class_name": "modal-backdrop", "text": "Loading"},
        }
        persisted_statuses = []

        def persist(ledger, state_dir):
            persisted_statuses.append(
                _get_coupon_record(ledger, normalize_coupon_code(self.code))["accounts"][account_key(self.player_id)]["status"]
            )

        result = redeem_coupon_for_player(
            self.player_id, self.code, self.ledger, ".",
            driver_factory=lambda: driver,
            login_func=lambda _driver, _pid: True,
            popup_guard_func=lambda _driver: None,
            persist_func=persist,
        )

        self.assertEqual(result["status"], "NOT_ATTEMPTED")
        self.assertIn("modal-backdrop", result["detail"])
        self.assertEqual(driver.button.click_count, 0)
        self.assertEqual(persisted_statuses, ["NOT_ATTEMPTED"])
        self.assertEqual(
            self.ledger["coupons"]["NEXTMISSION2027"]["accounts"][self.player_id]["status"],
            "NOT_ATTEMPTED",
        )
        self.assertTrue(driver.quit_called)

    def test_captures_portal_screenshot_before_post_result_popup_guard(self):
        driver = ScreenshotDriver(response="Coupon redeemed successfully! Your reward has been added.")
        guard_calls = []

        def login(existing_driver, player_id):
            existing_driver.get("https://hub.vertigogames.co/daily-rewards")
            return True

        def popup_guard(existing_driver):
            guard_calls.append(existing_driver.url)
            if len(guard_calls) == 3:
                # Post-result guard must run only after the modal/result screenshot is saved.
                self.assertTrue((Path(temp_dir) / "coupon_evidence" / "account_A9D02E.png").is_file())

        with tempfile.TemporaryDirectory() as temp_dir:
            evidence_dir = Path(temp_dir) / "coupon_evidence"
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=login,
                popup_guard_func=popup_guard,
                persist_func=lambda *_args: None,
                evidence_dir=evidence_dir,
            )
            self.assertEqual(result["status"], "REDEEMED")
            self.assertEqual(len(guard_calls), 3)
            self.assertEqual(result["popup_guard_results"]["post_result"], "passed")
            screenshot = Path(result["evidence_screenshot"])
            self.assertTrue(screenshot.is_file())
            self.assertEqual(screenshot.name, "account_A9D02E.png")
            account = _get_coupon_record(
                self.ledger, normalize_coupon_code(self.code)
            )["accounts"][account_key(self.player_id)]
            self.assertEqual(account["evidence_screenshot"], result["evidence_screenshot"])

            summary_path = Path(temp_dir) / "summary.md"
            report_path = Path(temp_dir) / "coupon_redemption_report.json"
            with patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(summary_path)}):
                write_run_outputs([result], self.code, report_path, ledger=self.ledger)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(
                report["accounts"][0]["evidence_screenshot"],
                result["evidence_screenshot"],
            )
            self.assertEqual(
                report["ledger_accounts"][0]["evidence_screenshot"],
                result["evidence_screenshot"],
            )
            summary = summary_path.read_text(encoding="utf-8")
            self.assertIn("## Evidence Screenshots", summary)
            self.assertIn(result["evidence_screenshot"], summary)

    def test_reuses_one_authenticated_driver_and_runs_shared_popup_guard_at_each_route(self):
        driver = FakeDriver()
        login_drivers = []
        guarded_urls = []

        def existing_login(existing_driver, player_id):
            login_drivers.append(existing_driver)
            existing_driver.get("https://hub.vertigogames.co/daily-rewards")
            return True

        def popup_guard(existing_driver):
            guarded_urls.append(getattr(existing_driver, "url", ""))

        with patch("coupon_redemption.time.sleep", return_value=None):
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=existing_login,
                popup_guard_func=popup_guard,
                persist_func=lambda *_args: None,
            )

        self.assertEqual(result["status"], "REDEEMED")
        self.assertEqual(len(login_drivers), 1)
        self.assertIs(login_drivers[0], driver)
        self.assertEqual(
            driver.visited_urls,
            ["https://hub.vertigogames.co/daily-rewards", "https://hub.vertigogames.co/redeem-coupon"],
        )
        self.assertEqual(
            guarded_urls,
            [
                "https://hub.vertigogames.co/daily-rewards",
                "https://hub.vertigogames.co/redeem-coupon",
                "https://hub.vertigogames.co/redeem-coupon",
            ],
        )
        self.assertEqual(driver.button.click_count, 1)
        self.assertEqual(
            result["popup_guard_results"],
            {
                "after_login": "passed",
                "coupon_page_before_form": "passed",
                "post_result": "passed",
            },
        )

    def test_popup_guard_failure_after_login_stops_before_coupon_navigation_and_click(self):
        driver = ScreenshotDriver()
        guard_calls = []

        def login(existing_driver, player_id):
            existing_driver.get("https://hub.vertigogames.co/daily-rewards")
            return True

        def popup_guard(existing_driver):
            guard_calls.append(existing_driver.url)
            raise RuntimeError("unknown_fullscreen_overlay_blocks_page")

        with tempfile.TemporaryDirectory() as temp_dir:
            evidence_dir = Path(temp_dir) / "coupon_evidence"
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=login,
                popup_guard_func=popup_guard,
                persist_func=lambda *_args: None,
                evidence_dir=evidence_dir,
            )
            self.assertEqual(result["status"], "NOT_ATTEMPTED")
            self.assertEqual(driver.button.click_count, 0)
            self.assertEqual(
                driver.visited_urls,
                ["https://hub.vertigogames.co/daily-rewards"],
            )
            self.assertEqual(guard_calls, ["https://hub.vertigogames.co/daily-rewards"])
            self.assertIn("unknown_fullscreen_overlay_blocks_page", result["detail"])
            self.assertTrue(Path(result["evidence_screenshot"]).is_file())
            account = _get_coupon_record(
                self.ledger, normalize_coupon_code(self.code)
            )["accounts"][account_key(self.player_id)]
            self.assertEqual(account["status"], "NOT_ATTEMPTED")
            self.assertEqual(
                account["popup_guard_results"]["after_login"],
                "blocked:after_login:RuntimeError:unknown_fullscreen_overlay_blocks_page",
            )

    def test_popup_guard_failure_on_coupon_route_stops_before_redeem_click(self):
        driver = FakeDriver()
        guard_calls = []

        def login(existing_driver, player_id):
            existing_driver.get("https://hub.vertigogames.co/daily-rewards")
            return True

        def popup_guard(existing_driver):
            guard_calls.append(existing_driver.url)
            if existing_driver.url.endswith("/redeem-coupon"):
                raise RuntimeError("reward_page_popup_blocked:ambiguous_dialog")

        result = redeem_coupon_for_player(
            self.player_id, self.code, self.ledger, ".",
            driver_factory=lambda: driver,
            login_func=login,
            popup_guard_func=popup_guard,
            persist_func=lambda *_args: None,
        )
        self.assertEqual(result["status"], "NOT_ATTEMPTED")
        self.assertEqual(driver.button.click_count, 0)
        self.assertEqual(
            guard_calls,
            [
                "https://hub.vertigogames.co/daily-rewards",
                "https://hub.vertigogames.co/redeem-coupon",
            ],
        )
        self.assertEqual(
            self.ledger["coupons"]["NEXTMISSION2027"]["accounts"][self.player_id]["popup_guard_results"][
                "coupon_page_before_form"
            ],
            "blocked:coupon_page_before_form:RuntimeError:reward_page_popup_blocked:ambiguous_dialog",
        )

        driver = FakeDriver()
        login_drivers = []

        def existing_login(existing_driver, player_id):
            login_drivers.append(existing_driver)
            existing_driver.get("https://hub.vertigogames.co/daily-rewards")
            return True

        with patch("coupon_redemption.time.sleep", return_value=None):
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=existing_login,
                popup_guard_func=lambda _driver: None,
                persist_func=lambda *_args: None,
            )

        self.assertEqual(result["status"], "REDEEMED")
        self.assertEqual(len(login_drivers), 1)
        self.assertIs(login_drivers[0], driver)
        self.assertEqual(
            driver.visited_urls,
            ["https://hub.vertigogames.co/daily-rewards", "https://hub.vertigogames.co/redeem-coupon"],
        )
        self.assertEqual(driver.button.click_count, 1)

    def test_fresh_validated_reward_success_dialog_confirms_one_redeem_click(self):
        driver = RewardSuccessDialogDriver()
        with patch("coupon_redemption.time.sleep", return_value=None):
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=lambda _driver, _pid: True,
                popup_guard_func=lambda _driver: None,
                persist_func=lambda *_args: None,
            )
        self.assertEqual(result["status"], "REDEEMED")
        self.assertIn(_REWARD_SUCCESS_DIALOG_MARKER, result["detail"])
        self.assertEqual(driver.button.click_count, 1)
        account = self.ledger["coupons"]["NEXTMISSION2027"]["accounts"][self.player_id]
        self.assertEqual(account["status"], "REDEEMED")
        self.assertIn(_REWARD_SUCCESS_DIALOG_MARKER, account["response_excerpt"])

    def test_persists_in_progress_before_one_redeem_click_then_saves_confirmed_outcome(self):
        driver = FakeDriver()
        events = driver.events
        persisted_statuses = []

        def persist(ledger, state_dir):
            record = _get_coupon_record(ledger, normalize_coupon_code(self.code))
            status = record["accounts"][account_key(self.player_id)]["status"]
            persisted_statuses.append(status)
            events.append(f"persist:{status}")

        with patch("coupon_redemption.time.sleep", return_value=None):
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=lambda _driver, _pid: True,
                popup_guard_func=lambda _driver: None,
                persist_func=persist,
            )

        self.assertEqual(result["status"], "REDEEMED")
        self.assertEqual(driver.button.click_count, 1)
        self.assertEqual(persisted_statuses, ["IN_PROGRESS", "REDEEMED"])
        self.assertLess(events.index("persist:IN_PROGRESS"), events.index("redeem_click"))
        self.assertTrue(driver.quit_called)

    def test_late_popup_guard_reinspection_clears_modal_then_revalidates_before_one_click(self):
        driver = FakeDriver()
        persisted_statuses = []
        guard_calls = []

        def persist(ledger, state_dir):
            status = _get_coupon_record(
                ledger, normalize_coupon_code(self.code)
            )["accounts"][account_key(self.player_id)]["status"]
            persisted_statuses.append(status)
            driver.events.append(f"persist:{status}")
            if status == "IN_PROGRESS":
                driver.final_click_preflight = {
                    "ready": False,
                    "reason": "click_point_obscured",
                    "blocker": {
                        "tag": "div",
                        "class_name": "scrollbar-hide",
                        "text": "Store Bonus +5",
                    },
                }

        def popup_guard(existing_driver):
            guard_calls.append(getattr(existing_driver, "url", "before_navigation"))
            driver.events.append(f"popup_guard:{len(guard_calls)}")
            if len(guard_calls) == 3:
                # Simulate the shared guard safely dismissing a validated late
                # promotional modal; the subsequent final gate must still pass.
                driver.final_click_preflight = {
                    "ready": True,
                    "before": {
                        "body": "Redeem Your Rewards",
                        "messages": [],
                        "reward_success_dialogs": [],
                    },
                }

        with patch("coupon_redemption.time.sleep", return_value=None):
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=lambda _driver, _pid: True,
                popup_guard_func=popup_guard,
                persist_func=persist,
            )

        self.assertEqual(result["status"], "REDEEMED")
        self.assertEqual(driver.button.click_count, 1)
        self.assertEqual(guard_calls, ["before_navigation", "https://hub.vertigogames.co/redeem-coupon", "https://hub.vertigogames.co/redeem-coupon", "https://hub.vertigogames.co/redeem-coupon"])
        self.assertEqual(persisted_statuses, ["IN_PROGRESS", "REDEEMED"])
        self.assertEqual(driver.events.count("final_click_preflight"), 2)
        first_gate = driver.events.index("final_click_preflight")
        late_guard = driver.events.index("popup_guard:3")
        second_gate = len(driver.events) - 1 - driver.events[::-1].index("final_click_preflight")
        redeem_click = driver.events.index("redeem_click")
        self.assertLess(first_gate, late_guard)
        self.assertLess(late_guard, second_gate)
        self.assertLess(second_gate, redeem_click)
        account = self.ledger["coupons"]["NEXTMISSION2027"]["accounts"][self.player_id]
        self.assertEqual(account["status"], "REDEEMED")
        self.assertEqual(account["popup_guard_results"]["final_click_reinspection"], "passed")

    def test_late_popup_reinspection_still_blocks_when_carousel_remains_at_click_point(self):
        driver = FakeDriver()
        persisted_statuses = []
        guard_calls = []

        def persist(ledger, state_dir):
            status = _get_coupon_record(
                ledger, normalize_coupon_code(self.code)
            )["accounts"][account_key(self.player_id)]["status"]
            persisted_statuses.append(status)
            if status == "IN_PROGRESS":
                driver.final_click_preflight = {
                    "ready": False,
                    "reason": "click_point_obscured",
                    "blocker": {
                        "tag": "div",
                        "class_name": "scrollbar-hide",
                        "text": "Store Bonus +5",
                    },
                }

        def popup_guard(_driver):
            guard_calls.append("called")
            # Returning safely is not enough by itself: the fresh hit-test
            # remains authoritative and must still refuse the Redeem click.

        with patch("coupon_redemption.time.sleep", return_value=None):
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=lambda _driver, _pid: True,
                popup_guard_func=popup_guard,
                persist_func=persist,
            )

        self.assertEqual(result["status"], "NOT_ATTEMPTED")
        self.assertEqual(driver.button.click_count, 0)
        self.assertEqual(guard_calls, ["called", "called", "called"])
        self.assertEqual(driver.events.count("final_click_preflight"), 2)
        self.assertEqual(persisted_statuses, ["IN_PROGRESS", "NOT_ATTEMPTED"])
        account = self.ledger["coupons"]["NEXTMISSION2027"]["accounts"][self.player_id]
        self.assertEqual(account["status"], "NOT_ATTEMPTED")
        self.assertEqual(account["popup_guard_results"]["final_click_reinspection"], "passed")
        self.assertIn("final_preflight_failed", account["reason"])

    def test_failed_late_popup_guard_prevents_second_final_preflight(self):
        driver = FakeDriver()
        guard_calls = []

        def persist(ledger, state_dir):
            status = _get_coupon_record(
                ledger, normalize_coupon_code(self.code)
            )["accounts"][account_key(self.player_id)]["status"]
            if status == "IN_PROGRESS":
                driver.final_click_preflight = {
                    "ready": False,
                    "reason": "click_point_obscured",
                    "blocker": {"tag": "div", "class_name": "scrollbar-hide",
                                "text": "Store Bonus +5"},
                }

        def popup_guard(_driver):
            guard_calls.append("called")
            if len(guard_calls) == 3:
                raise RuntimeError("late_promo_dialog_not_safely_dismissed")

        with patch("coupon_redemption.time.sleep", return_value=None):
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=lambda _driver, _pid: True,
                popup_guard_func=popup_guard,
                persist_func=persist,
            )

        self.assertEqual(result["status"], "NOT_ATTEMPTED")
        self.assertEqual(driver.button.click_count, 0)
        self.assertEqual(guard_calls, ["called", "called", "called"])
        self.assertEqual(driver.events.count("final_click_preflight"), 1)
        account = self.ledger["coupons"]["NEXTMISSION2027"]["accounts"][self.player_id]
        self.assertEqual(account["status"], "NOT_ATTEMPTED")
        self.assertIn("blocked:final_click_reinspection", account["popup_guard_results"]["final_click_reinspection"])
        self.assertIn("late_popup_guard_blocked", account["reason"])

    def test_final_preflight_reacquires_replaced_button_after_write_ahead(self):
        driver = FakeDriver()
        original_button = driver.button
        replacement_button = FakeElement(driver, driver.events)

        def persist(ledger, state_dir):
            status = _get_coupon_record(
                ledger, normalize_coupon_code(self.code)
            )["accounts"][account_key(self.player_id)]["status"]
            if status == "IN_PROGRESS":
                driver.button = replacement_button

        with patch("coupon_redemption.time.sleep", return_value=None):
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=lambda _driver, _pid: True,
                popup_guard_func=lambda _driver: None,
                persist_func=persist,
            )
        self.assertEqual(result["status"], "REDEEMED")
        self.assertIs(driver.last_final_preflight_element, replacement_button)
        self.assertEqual(original_button.click_count, 0)
        self.assertEqual(replacement_button.click_count, 1)

    def test_changed_coupon_input_after_write_ahead_aborts_before_click(self):
        driver = FakeDriver()
        persisted_statuses = []

        def persist(ledger, state_dir):
            status = _get_coupon_record(
                ledger, normalize_coupon_code(self.code)
            )["accounts"][account_key(self.player_id)]["status"]
            persisted_statuses.append(status)
            if status == "IN_PROGRESS":
                driver.input.value = "CHANGED"

        with patch("coupon_redemption.time.sleep", return_value=None):
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=lambda _driver, _pid: True,
                popup_guard_func=lambda _driver: None,
                persist_func=persist,
            )
        self.assertEqual(result["status"], "NOT_ATTEMPTED")
        self.assertEqual(driver.button.click_count, 0)
        self.assertEqual(persisted_statuses, ["IN_PROGRESS", "NOT_ATTEMPTED"])
        account = self.ledger["coupons"]["NEXTMISSION2027"]["accounts"][self.player_id]
        self.assertEqual(account["status"], "NOT_ATTEMPTED")
        self.assertIn("coupon_input_changed_before_click", account["reason"])

    def test_failed_in_progress_persistence_never_clicks_or_becomes_verify_required(self):
        driver = FakeDriver()
        persisted_statuses = []
        failed_write = False

        def persist(ledger, state_dir):
            nonlocal failed_write
            status = _get_coupon_record(
                ledger, normalize_coupon_code(self.code)
            )["accounts"][account_key(self.player_id)]["status"]
            persisted_statuses.append(status)
            if status == "IN_PROGRESS" and not failed_write:
                failed_write = True
                raise OSError("runtime-state push failed before click")

        with patch("coupon_redemption.time.sleep", return_value=None):
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=lambda _driver, _pid: True,
                popup_guard_func=lambda _driver: None,
                persist_func=persist,
            )
        self.assertEqual(result["status"], "NOT_ATTEMPTED")
        self.assertEqual(driver.button.click_count, 0)
        self.assertEqual(persisted_statuses, ["IN_PROGRESS", "NOT_ATTEMPTED"])
        account = self.ledger["coupons"]["NEXTMISSION2027"]["accounts"][self.player_id]
        self.assertEqual(account["status"], "NOT_ATTEMPTED")
        self.assertIn("before_in_progress_confirmed", account["reason"])

    def test_failed_not_attempted_rollback_leaves_durable_in_progress_and_never_clicks(self):
        driver = FakeDriver()
        durable_status = None
        persist_calls = []

        def persist(ledger, state_dir):
            nonlocal durable_status
            status = _get_coupon_record(
                ledger, normalize_coupon_code(self.code)
            )["accounts"][account_key(self.player_id)]["status"]
            persist_calls.append(status)
            if status == "IN_PROGRESS":
                durable_status = "IN_PROGRESS"
                driver.final_click_preflight = {
                    "ready": False, "reason": "click_point_obscured",
                    "blocker": {"tag": "div", "class_name": "promo-modal"},
                }
                return
            if status == "NOT_ATTEMPTED":
                raise OSError("runtime-state rollback push failed")

        with patch("coupon_redemption.time.sleep", return_value=None):
            with self.assertRaises(OSError):
                redeem_coupon_for_player(
                    self.player_id, self.code, self.ledger, ".",
                    driver_factory=lambda: driver,
                    login_func=lambda _driver, _pid: True,
                    popup_guard_func=lambda _driver: None,
                    persist_func=persist,
                )
        self.assertEqual(driver.button.click_count, 0)
        self.assertEqual(durable_status, "IN_PROGRESS")
        self.assertGreaterEqual(persist_calls.count("NOT_ATTEMPTED"), 1)
        self.assertEqual(persist_calls[0], "IN_PROGRESS")

    def test_click_exception_screenshot_precedes_wait_and_exception_detail_is_preserved(self):
        driver = FakeDriver(response="Your rewards! Continue")

        class InterceptedButton(FakeElement):
            def click(self):
                self.click_count += 1
                self.events.append("redeem_click")
                self.driver.clicked = True
                raise RuntimeError(
                    "ElementClickInterceptedException: Other element would receive the click: <div class='promo-modal'>"
                )

        driver.button = InterceptedButton(driver, driver.events)

        def capture(*_args, **_kwargs):
            driver.events.append("capture_exception_screenshot")
            return "coupon_evidence/intercept.png", ""

        def wait_response(_driver, _before, seconds=12.0):
            driver.events.append(f"wait_response:{seconds}")
            return "Your rewards! Continue"

        with patch("coupon_redemption._capture_evidence_screenshot", side_effect=capture):
            with patch("coupon_redemption._wait_for_response", side_effect=wait_response):
                result = redeem_coupon_for_player(
                    self.player_id, self.code, self.ledger, ".",
                    driver_factory=lambda: driver,
                    login_func=lambda _driver, _pid: True,
                    popup_guard_func=lambda _driver: None,
                    persist_func=lambda *_args: None,
                )
        self.assertEqual(result["status"], "VERIFY_REQUIRED")
        self.assertEqual(driver.button.click_count, 1)
        self.assertLess(driver.events.index("capture_exception_screenshot"),
                        driver.events.index("wait_response:2.0"))
        account = self.ledger["coupons"]["NEXTMISSION2027"]["accounts"][self.player_id]
        self.assertIn("promo-modal", account["reason"])
        self.assertIn("ElementClickInterceptedException", result["detail"])

    def test_click_exception_still_classifies_fresh_already_used_portal_banner(self):
        driver = FakeDriver(response="Coupon was already used")

        class InterceptedButton(FakeElement):
            def click(self):
                self.click_count += 1
                self.driver.clicked = True
                raise RuntimeError("ElementClickInterceptedException")

        driver.button = InterceptedButton(driver, driver.events)
        with patch("coupon_redemption.time.sleep", return_value=None):
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=lambda _driver, _pid: True,
                popup_guard_func=lambda _driver: None,
                persist_func=lambda *_args: None,
            )
        self.assertEqual(result["status"], "ALREADY_REDEEMED")
        account = _get_coupon_record(self.ledger, normalize_coupon_code(self.code))["accounts"][account_key(self.player_id)]
        self.assertEqual(account["status"], "ALREADY_REDEEMED")
        self.assertEqual(account["response_excerpt"], "Coupon was already used")
        self.assertEqual(driver.button.click_count, 1)

    def test_normal_click_promotes_explicit_result_observed_after_successful_popup_guard(self):
        driver = FakeDriver(response="Your rewards! Continue")
        wait_calls = []
        guard_calls = []
        persisted = []

        def wait_for_response(_driver, baseline, seconds=12.0):
            wait_calls.append((baseline, seconds))
            if len(wait_calls) == 1:
                return "Your rewards! Continue"
            self.assertEqual(len(guard_calls), 3, "second observation must follow post-result guard")
            return "Coupon was already used"

        def popup_guard(_driver):
            guard_calls.append("guard_passed")

        def persist(ledger, state_dir):
            account = _get_coupon_record(ledger, normalize_coupon_code(self.code))["accounts"][account_key(self.player_id)]
            persisted.append(account["status"])

        with patch("coupon_redemption._wait_for_response", side_effect=wait_for_response):
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=lambda _driver, _pid: True,
                popup_guard_func=popup_guard,
                persist_func=persist,
            )

        self.assertEqual(result["status"], "ALREADY_REDEEMED")
        self.assertEqual(driver.button.click_count, 1)
        self.assertEqual([seconds for _baseline, seconds in wait_calls], [12.0, POST_DISMISSAL_RESPONSE_SECONDS])
        self.assertIs(wait_calls[0][0], wait_calls[1][0], "both observations must reuse the original pre-click baseline")
        self.assertEqual(guard_calls, ["guard_passed"] * 3)
        self.assertEqual(persisted, ["IN_PROGRESS", "ALREADY_REDEEMED"])
        account = _get_coupon_record(self.ledger, normalize_coupon_code(self.code))["accounts"][account_key(self.player_id)]
        self.assertEqual(account["reason"], "explicit_portal_confirmation_after_post_dismissal")
        self.assertEqual(account["response_excerpt"], "Coupon was already used")

    def test_click_exception_path_promotes_explicit_result_only_after_successful_popup_guard(self):
        driver = FakeDriver(response="Your rewards! Continue")

        class InterceptedButton(FakeElement):
            def click(self):
                self.click_count += 1
                self.driver.clicked = True
                raise RuntimeError("ElementClickInterceptedException")

        driver.button = InterceptedButton(driver, driver.events)
        wait_calls = []
        guard_calls = []

        def wait_for_response(_driver, baseline, seconds=12.0):
            wait_calls.append((baseline, seconds))
            if len(wait_calls) == 1:
                return "Your rewards! Continue"
            self.assertEqual(len(guard_calls), 3, "second observation must follow post-result guard")
            return "Invalid coupon code"

        def popup_guard(_driver):
            guard_calls.append("guard_passed")

        with patch("coupon_redemption._wait_for_response", side_effect=wait_for_response):
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=lambda _driver, _pid: True,
                popup_guard_func=popup_guard,
                persist_func=lambda *_args: None,
            )

        self.assertEqual(result["status"], "REJECTED")
        self.assertEqual(driver.button.click_count, 1)
        self.assertEqual([seconds for _baseline, seconds in wait_calls], [2.0, POST_DISMISSAL_RESPONSE_SECONDS])
        self.assertIs(wait_calls[0][0], wait_calls[1][0])
        self.assertEqual(len(guard_calls), 3)
        account = _get_coupon_record(self.ledger, normalize_coupon_code(self.code))["accounts"][account_key(self.player_id)]
        self.assertEqual(account["status"], "REJECTED")
        self.assertIn("post_dismissal_after_click_exception", account["reason"])
        self.assertEqual(account["response_excerpt"], "Invalid coupon code")

    def test_failed_post_result_popup_guard_prevents_second_observation_and_keeps_uncertain_state(self):
        driver = FakeDriver(response="Your rewards! Continue")
        wait_calls = []
        guard_count = 0

        def wait_for_response(_driver, baseline, seconds=12.0):
            wait_calls.append(seconds)
            return "Your rewards! Continue"

        def popup_guard(_driver):
            nonlocal guard_count
            guard_count += 1
            if guard_count == 3:
                raise RuntimeError("unknown_fullscreen_overlay")

        with patch("coupon_redemption._wait_for_response", side_effect=wait_for_response):
            result = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=lambda _driver, _pid: True,
                popup_guard_func=popup_guard,
                persist_func=lambda *_args: None,
            )

        self.assertEqual(result["status"], "VERIFY_REQUIRED")
        self.assertEqual(driver.button.click_count, 1)
        self.assertEqual(wait_calls, [12.0])
        self.assertEqual(guard_count, 3)
        account = _get_coupon_record(self.ledger, normalize_coupon_code(self.code))["accounts"][account_key(self.player_id)]
        self.assertEqual(account["status"], "VERIFY_REQUIRED")
        self.assertEqual(account["popup_guard_results"]["post_result"], "blocked:post_result:RuntimeError:unknown_fullscreen_overlay")

    def test_ambiguous_portal_result_is_persisted_and_never_automatically_retried(self):
        driver = FakeDriver(response="Something went wrong. Please try again.")
        persisted_statuses = []

        def persist(ledger, state_dir):
            persisted_statuses.append(
                _get_coupon_record(ledger, normalize_coupon_code(self.code))["accounts"][account_key(self.player_id)]["status"]
            )

        with patch("coupon_redemption.time.sleep", return_value=None):
            first = redeem_coupon_for_player(
                self.player_id, self.code, self.ledger, ".",
                driver_factory=lambda: driver,
                login_func=lambda _driver, _pid: True,
                popup_guard_func=lambda _driver: None,
                persist_func=persist,
            )
        self.assertEqual(first["status"], "VERIFY_REQUIRED")
        self.assertEqual(driver.button.click_count, 1)

        second = redeem_coupon_for_player(
            self.player_id, self.code, self.ledger, ".",
            driver_factory=lambda: self.fail("driver must not start for an uncertain previous submission"),
            login_func=lambda _driver, _pid: True,
            popup_guard_func=lambda _driver: None,
            persist_func=persist,
        )
        self.assertEqual(second["status"], "SKIPPED_VERIFY_REQUIRED")
        self.assertEqual(driver.button.click_count, 1)
        self.assertEqual(persisted_statuses, ["IN_PROGRESS", "VERIFY_REQUIRED"])

    def test_login_failure_is_not_attempted_and_does_not_consume_the_coupon(self):
        driver = FakeDriver()
        persisted = []

        def persist(ledger, state_dir):
            persisted.append(
                _get_coupon_record(ledger, normalize_coupon_code(self.code))["accounts"][account_key(self.player_id)]["status"]
            )

        result = redeem_coupon_for_player(
            self.player_id, self.code, self.ledger, ".",
            driver_factory=lambda: driver,
            login_func=lambda _driver, _pid: False,
            popup_guard_func=lambda _driver: None,
            persist_func=persist,
        )
        self.assertEqual(result["status"], "NOT_ATTEMPTED")
        self.assertEqual(driver.button.click_count, 0)
        self.assertEqual(persisted, ["NOT_ATTEMPTED"])

    def test_report_separates_already_redeemed_from_new_redemptions(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            summary_path = Path(temp_dir) / "summary.md"
            report_path = Path(temp_dir) / "coupon_redemption_report.json"
            with patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(summary_path)}):
                write_run_outputs(
                    [
                        {"player": "••••AAAA", "status": "ALREADY_REDEEMED", "detail": "Coupon was already used"},
                        {"player": "••••BBBB", "status": "REDEEMED", "detail": "Coupon redeemed successfully"},
                    ],
                    self.code,
                    report_path,
                )
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(len(report["already_redeemed_accounts"]), 1)
            self.assertEqual(report["already_redeemed_accounts"][0]["player"], "••••AAAA")
            self.assertEqual(len(report["newly_redeemed_accounts"]), 1)
            self.assertEqual(report["newly_redeemed_accounts"][0]["player"], "••••BBBB")
            self.assertEqual(len(report["not_confirmed_accounts"]), 0)
            summary = summary_path.read_text(encoding="utf-8")
            self.assertIn("## Already Redeemed (includes prior runs)", summary)
            self.assertIn("••••AAAA", summary)
            self.assertIn("## Newly Redeemed", summary)
            self.assertIn("••••BBBB", summary)

    def test_report_includes_prior_ledger_confirmed_already_redeemed_accounts(self):
        _record_account(
            self.ledger,
            normalize_coupon_code(self.code),
            self.code,
            "856EB1365FA9D02E",
            "ALREADY_REDEEMED",
            reason="manual_portal_confirmation",
            response_text="Coupon was already used",
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            summary_path = Path(temp_dir) / "summary.md"
            report_path = Path(temp_dir) / "coupon_redemption_report.json"
            with patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(summary_path)}):
                write_run_outputs(
                    [{"player": "••••7B36", "status": "VERIFY_REQUIRED", "detail": "Your rewards! Continue"}],
                    self.code,
                    report_path,
                    ledger=self.ledger,
                )
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(len(report["already_redeemed_accounts"]), 1)
            self.assertEqual(report["already_redeemed_accounts"][0]["player"], "••••D02E")
            self.assertEqual(report["already_redeemed_accounts"][0]["status"], "ALREADY_REDEEMED")
            self.assertEqual(len(report["not_confirmed_accounts"]), 1)
            summary = summary_path.read_text(encoding="utf-8")
            self.assertIn("••••D02E", summary)
            self.assertIn("••••7B36", summary)
            self.assertIn("## Already Redeemed (includes prior runs)", summary)

    def test_ledger_uses_existing_player_id_and_coupon_code_convention(self):
        _record_account(
            self.ledger, normalize_coupon_code(self.code), self.code,
            self.player_id, "REDEEMED",
            response_text=f"Coupon {self.code} redeemed successfully for {self.player_id}!",
        )
        coupon = _get_coupon_record(self.ledger, normalize_coupon_code(self.code))
        account = coupon["accounts"][account_key(self.player_id)]
        self.assertEqual(account["status"], "REDEEMED")
        self.assertIn(self.code, self.ledger["coupons"])
        self.assertIn(self.player_id, coupon["accounts"])
        self.assertNotIn(self.code, account.get("response_excerpt", ""))
        self.assertNotIn(self.player_id, account.get("response_excerpt", ""))



class CouponBatchFailFastTests(unittest.TestCase):
    def test_full_roster_continues_only_after_explicit_success_or_duplicate(self):
        allowed = {
            "ALREADY_REDEEMED", "REDEEMED",
            "SKIPPED_ALREADY_REDEEMED", "SKIPPED_REDEEMED",
        }
        for status in allowed:
            with self.subTest(status=status):
                requested = ["PLAYER0001", "PLAYER0002"]
                calls = []

                def process(index, player_id):
                    calls.append(player_id)
                    return {"player": masked_identifier(player_id), "status": status, "detail": ""}

                results, control = run_sequential_redemptions(
                    requested, process, scope="full_roster"
                )
                self.assertEqual(calls, requested)
                self.assertEqual(len(results), 2)
                self.assertEqual(control["state"], "completed")
                self.assertEqual(control["remaining_count"], 0)

    def test_full_roster_halts_on_uncertain_rejected_or_unattempted_result(self):
        stop_statuses = (
            "VERIFY_REQUIRED", "REJECTED", "NOT_ATTEMPTED",
            "IN_PROGRESS", "SKIPPED_VERIFY_REQUIRED",
            "SKIPPED_IN_PROGRESS", "SKIPPED_REJECTED", "UNKNOWN",
        )
        for status in stop_statuses:
            with self.subTest(status=status):
                requested = ["PLAYER0001", "PLAYER0002", "PLAYER0003"]
                calls = []

                def process(index, player_id):
                    calls.append(player_id)
                    return {"player": masked_identifier(player_id), "status": status, "detail": ""}

                results, control = run_sequential_redemptions(
                    requested, process, scope="full_roster"
                )
                self.assertEqual(calls, ["PLAYER0001"])
                self.assertEqual(len(results), 1)
                self.assertEqual(control["state"], "halted_early")
                self.assertEqual(control["stop_after_account"], "••••0001")
                self.assertEqual(control["stop_status"], status)
                self.assertEqual(control["remaining_count"], 2)
                self.assertEqual(
                    control["remaining_accounts_not_started"],
                    ["••••0002", "••••0003"],
                )

    def test_full_roster_defers_only_known_blocked_account_to_the_end(self):
        requested = ["PLAYER0001", "8FC80EF0CC5B9D39", "PLAYER0002", "PLAYER0003"]
        ordered = select_full_roster_order(requested, scope="full_roster")
        self.assertEqual(
            ordered,
            ["PLAYER0001", "PLAYER0002", "PLAYER0003", "8FC80EF0CC5B9D39"],
        )

    def test_full_roster_deferred_order_preserves_all_other_relative_positions(self):
        requested = ["A0000001", "B0000002", "8FC80EF0CC5B9D39", "C0000003", "D0000004"]
        ordered = select_full_roster_order(requested, scope="full_roster")
        self.assertEqual(
            ordered,
            ["A0000001", "B0000002", "C0000003", "D0000004", "8FC80EF0CC5B9D39"],
        )
        self.assertEqual(len(ordered), len(requested))
        self.assertEqual(set(ordered), set(requested))

    def test_single_account_order_is_not_modified_by_deferred_account_rule(self):
        requested = ["8FC80EF0CC5B9D39"]
        self.assertEqual(
            select_full_roster_order(requested, scope="single_account"),
            requested,
        )

    def test_full_roster_reports_remaining_accounts_without_exposing_full_ids(self):
        requested = ["PLAYER0001", "PLAYER0002", "PLAYER0003"]
        results, control = run_sequential_redemptions(
            requested,
            lambda _index, player_id: {
                "player": masked_identifier(player_id),
                "status": "VERIFY_REQUIRED",
                "detail": "ambiguous portal response",
            },
            scope="full_roster",
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            summary_path = Path(temp_dir) / "summary.md"
            report_path = Path(temp_dir) / "coupon_redemption_report.json"
            with patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(summary_path)}):
                write_run_outputs(
                    results, "NEXTMISSION2027", report_path,
                    batch_control=control,
                )
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["batch_control"], control)
            summary = summary_path.read_text(encoding="utf-8")
            self.assertIn("## Batch Control", summary)
            self.assertIn("halted_early", summary)
            self.assertIn("Remaining accounts not started: 2", summary)
            self.assertIn("••••0002, ••••0003", summary)
            self.assertNotIn("PLAYER0002", summary)
            self.assertNotIn("PLAYER0003", summary)

    def test_single_account_scope_is_not_changed_by_full_roster_fail_fast_policy(self):
        requested = ["PLAYER0001"]
        calls = []

        def process(index, player_id):
            calls.append(player_id)
            return {"player": masked_identifier(player_id), "status": "VERIFY_REQUIRED", "detail": ""}

        results, control = run_sequential_redemptions(
            requested, process, scope="single_account"
        )
        self.assertEqual(calls, requested)
        self.assertEqual(results[0]["status"], "VERIFY_REQUIRED")
        self.assertEqual(control["state"], "completed")
        self.assertEqual(control["remaining_count"], 0)


if __name__ == "__main__":
    unittest.main()
