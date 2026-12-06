import unittest
from collections import deque
from unittest.mock import patch

from loyalty_rewards import (
    _LOYALTY_TIER_NAMES,
    _LOYALTY_SNAPSHOT_SCRIPT,
    _classify_loyalty_tier_item,
    _parse_loyalty_profile_text,
    _parse_loyalty_tier_text,
    capture_loyalty_snapshot,
    claim_loyalty_rewards,
)
from master_claimer import _loyalty_result_attention_flags, claim_loyalty_program


class FakeDriver:
    def __init__(self, snapshots):
        self.snapshots = deque(snapshots)
        self.current_url = "https://hub.vertigogames.co/loyalty-program"

    def get(self, url):
        self.current_url = url

    def execute_script(self, script, *args):
        if "scrollIntoView" in script:
            return None
        if len(self.snapshots) > 1:
            return self.snapshots.popleft()
        return self.snapshots[0] if self.snapshots else None


def snapshot(tiers, profile_text=""):
    return {
        "valid_page": True,
        "url": "https://hub.vertigogames.co/loyalty-program",
        "title": "Loyalty Program",
        "program_title": "Loyalty Program",
        "ends_in_text": "Ends in 20d 4h",
        "profile_lp_text": profile_text,
        "tiers": tiers,
    }


def card(key, text, action_count=0, button=None, ready=False, **extra):
    return {
        "tier_key": key,
        "raw_tier_text": text,
        "card_text": text,
        "action_count": action_count,
        "button": button,
        "button_ready": ready,
        **extra,
    }


class LoyaltyParserTests(unittest.TestCase):
    def test_all_nine_known_tier_names_are_recognized_without_inventing_unknown_names(self):
        for name in _LOYALTY_TIER_NAMES:
            parsed_name, _threshold, _state, known = _parse_loyalty_tier_text(name)
            self.assertEqual(parsed_name, name)
            self.assertTrue(known)
        parsed_name, threshold, _state, known = _parse_loyalty_tier_text("Mystery 820")
        self.assertEqual(parsed_name, "")
        self.assertIsNone(threshold)
        self.assertFalse(known)

    def test_concatenated_live_labels_recover_threshold_and_delivered_state(self):
        cases = (
            ("Grand Master820", "Grand Master", 820, "unknown"),
            ("Challenger1,220", "Challenger", 1220, "unknown"),
            ("Iron10Delivered", "Iron", 10, "delivered"),
            ("Bronze40Delivered", "Bronze", 40, "delivered"),
        )
        for text, expected_name, expected_threshold, expected_status in cases:
            with self.subTest(text=text):
                name, threshold, status, known = _parse_loyalty_tier_text(text)
                self.assertEqual(name, expected_name)
                self.assertEqual(threshold, expected_threshold)
                self.assertEqual(status, expected_status)
                self.assertTrue(known)

    def test_profile_fraction_requires_lp_anchor_or_known_level(self):
        self.assertEqual(
            _parse_loyalty_profile_text("Grand Master820 / 1,220"),
            ("Grand Master", 820, 1220),
        )
        self.assertEqual(_parse_loyalty_profile_text("LP 0 / 10"), ("", 0, 10))
        self.assertEqual(_parse_loyalty_profile_text("820 / 1,220"), ("", None, None))
        self.assertEqual(_parse_loyalty_profile_text(""), ("", None, None))

    def test_profile_fraction_parses_live_zero_purchase_and_purchasing_account_text(self):
        cases = (
            ("Iron LP 0 / 10", ("Iron", 0, 10)),
            ("Diamond LP 418 / 540", ("Diamond", 418, 540)),
            ("Diamond · 362/540 LP", ("Diamond", 362, 540)),
            ("Diamond\nLP 418 / 540", ("Diamond", 418, 540)),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(_parse_loyalty_profile_text(text), expected)

    def test_known_card_without_cta_is_no_visible_action_not_locked_or_claimable(self):
        normalized = _classify_loyalty_tier_item(card("_r_a_", "Grand Master820"))
        self.assertEqual(normalized["tier_name"], "Grand Master")
        self.assertEqual(normalized["threshold"], 820)
        self.assertEqual(normalized["status"], "no_visible_action")
        self.assertIsNone(normalized["button"])
        self.assertFalse(normalized["button_ready"])

        # The live DOM exposes both a heading and concatenated card text. Repeating
        # the tier name in the heading must not hide the suffix threshold.
        headed = _classify_loyalty_tier_item(card(
            "_r_a_", "Grand Master820", heading_text="Grand Master",
        ))
        self.assertEqual(headed["tier_name"], "Grand Master")
        self.assertEqual(headed["threshold"], 820)
        self.assertEqual(headed["status"], "no_visible_action")

    def test_unknown_identity_or_ambiguous_cta_remains_unknown_and_non_clickable(self):
        unknown = _classify_loyalty_tier_item(card("_r_x_", "Mystery820"))
        self.assertEqual(unknown["status"], "unknown")
        self.assertFalse(unknown["tier_name_known"])
        self.assertIsNone(unknown["button"])

        ambiguous = _classify_loyalty_tier_item(card(
            "_r_9_", "Master600", action_count=2, button=None,
            action_ambiguous=True, button_ready=False,
        ))
        self.assertEqual(ambiguous["status"], "unknown")
        self.assertIsNone(ambiguous["button"])

        disabled = _classify_loyalty_tier_item(card(
            "_r_9_", "Master600", action_count=1, button=object(),
            disabled_action_present=True, button_ready=False,
        ))
        self.assertEqual(disabled["status"], "locked")
        self.assertIsNone(disabled["button"])

        legacy_disabled_control = _classify_loyalty_tier_item(card(
            "_r_9_", "Master600", action_count=0, disabled_control_present=True,
        ))
        self.assertEqual(legacy_disabled_control["status"], "locked")

        button = object()
        ready = _classify_loyalty_tier_item(card(
            "_r_9_", "Master600", action_count=1, button=button, button_ready=True,
        ))
        self.assertEqual(ready["status"], "claimable")
        self.assertIs(ready["button"], button)

    def test_capture_parses_profile_and_marks_card_names_and_safe_no_action(self):
        raw = snapshot([
            card("_r_a_", "Grand Master820"),
            card("_r_3_", "Iron10Delivered"),
        ], "Grand Master820 / 1,220")
        driver = FakeDriver([raw])
        observed = capture_loyalty_snapshot(driver, observed_at="2026-12-06T18:15:00+05:30")
        self.assertEqual(observed["current_level"], "Grand Master")
        self.assertEqual(observed["lp_balance"], {
            "status": "observed", "value": 820, "next_level_threshold": 1220,
        })
        self.assertEqual(observed["tiers"][0]["status"], "no_visible_action")
        self.assertEqual(observed["tiers"][1]["status"], "delivered")
        self.assertTrue(observed["tiers"][0]["identity_unique"])
        self.assertTrue(observed["tiers"][0]["tier_name_known"])

    def test_zero_purchase_account_is_observed_with_visible_locked_tiers_and_never_clicked(self):
        # The zero-purchase screenshot directly shows these four initial
        # carousel cards locked; it does not expose the later horizontal positions.
        tier_specs = (
            ("_r_3_", "Iron", 10),
            ("_r_4_", "Bronze", 40),
            ("_r_5_", "Silver", 70),
            ("_r_6_", "Gold", 110),
        )
        raw = snapshot([
            card(key, f"{name}{threshold}", heading_text=name, disabled_control_present=True)
            for key, name, threshold in tier_specs
        ], "Iron LP 0 / 10")
        raw["ends_in_text"] = "Ends in 20d 2h"

        observed = capture_loyalty_snapshot(
            FakeDriver([raw]), observed_at="2026-12-06T20:46:00+05:30",
        )
        self.assertEqual(observed["current_level"], "Iron")
        self.assertEqual(observed["lp_balance"], {
            "status": "observed", "value": 0, "next_level_threshold": 10,
        })
        self.assertEqual(observed["ends_in_text"], "Ends in 20d 2h")
        self.assertEqual(observed["cycle_key"], "loyalty-program:2026-12-26")
        self.assertEqual(len(observed["tiers"]), 4)
        self.assertEqual(
            [tier["tier_name"] for tier in observed["tiers"]],
            [name for _key, name, _threshold in tier_specs],
        )
        self.assertTrue(all(tier["status"] == "locked" for tier in observed["tiers"]))
        self.assertTrue(all(tier["identity_unique"] for tier in observed["tiers"]))
        self.assertTrue(all(tier["tier_name_known"] for tier in observed["tiers"]))

        clicks = []
        result = claim_loyalty_rewards(
            FakeDriver([raw, raw]),
            log=lambda _message: None,
            bypass_cloudflare=lambda _driver: None,
            dismiss_popups=lambda _driver: (True, ""),
            click_native=lambda _driver, button: clicks.append(button) or True,
            on_preexisting_delivered=lambda _tier, _cycle: None,
            on_confirmed_delivery=lambda _tier, _cycle: None,
            sleep=lambda _seconds: None,
            observed_at=lambda: "2026-12-06T20:46:00+05:30",
        )
        self.assertEqual(result["status"], "checked")
        self.assertEqual(result["claimed_count"], 0)
        self.assertEqual(result["preexisting_delivered_count"], 0)
        self.assertEqual(result["unconfirmed_tiers"], [])
        self.assertEqual(clicks, [])

    def test_empty_tier_inventory_is_incomplete_even_with_zero_lp_and_cycle(self):
        raw = snapshot([], "Iron LP 0 / 10")
        raw["ends_in_text"] = "Ends in 20d 2h"
        clicks = []
        audited = []

        result = claim_loyalty_rewards(
            FakeDriver([raw]),
            log=lambda _message: None,
            bypass_cloudflare=lambda _driver: None,
            dismiss_popups=lambda _driver: (True, ""),
            click_native=lambda _driver, button: clicks.append(button) or True,
            on_preexisting_delivered=lambda tier, cycle: audited.append((tier, cycle)),
            on_confirmed_delivery=lambda _tier, _cycle: None,
            sleep=lambda _seconds: None,
            observed_at=lambda: "2026-12-06T20:46:00+05:30",
        )

        self.assertEqual(result["status"], "inspection_incomplete")
        self.assertEqual(result["reason"], "loyalty_tier_inventory_empty")
        self.assertEqual(result["claimed_count"], 0)
        self.assertEqual(result["preexisting_delivered_count"], 0)
        self.assertEqual(audited, [])
        self.assertEqual(clicks, [])


    def test_recognized_no_action_and_preexisting_delivered_cards_complete_without_clicks(self):
        raw = snapshot([
            card("_r_3_", "Iron10Delivered"),
            card("_r_4_", "Bronze40Delivered"),
            card("_r_a_", "Grand Master820"),
            card("_r_b_", "Challenger1,220"),
        ])
        driver = FakeDriver([raw, raw, raw])
        clicks = []
        preexisting = []
        result = claim_loyalty_rewards(
            driver,
            log=lambda _message: None,
            bypass_cloudflare=lambda _driver: None,
            dismiss_popups=lambda _driver: (True, ""),
            click_native=lambda _driver, button: clicks.append(button) or True,
            on_preexisting_delivered=lambda tier, cycle: preexisting.append((tier["tier_name"], cycle)),
            on_confirmed_delivery=lambda _tier, _cycle: None,
            sleep=lambda _seconds: None,
            observed_at=lambda: "2026-12-06T18:15:00+05:30",
        )
        self.assertEqual(result["status"], "checked")
        self.assertEqual(result["claimed_count"], 0)
        self.assertEqual(result["preexisting_delivered_count"], 2)
        self.assertEqual({name for name, _cycle in preexisting}, {"Iron", "Bronze"})
        self.assertEqual(clicks, [])

    def test_unknown_card_stops_inspection_without_click(self):
        raw = snapshot([card("_r_x_", "Mystery820")])
        driver = FakeDriver([raw, raw])
        clicks = []
        result = claim_loyalty_rewards(
            driver,
            log=lambda _message: None,
            bypass_cloudflare=lambda _driver: None,
            dismiss_popups=lambda _driver: (True, ""),
            click_native=lambda _driver, button: clicks.append(button) or True,
            on_preexisting_delivered=lambda _tier, _cycle: None,
            on_confirmed_delivery=lambda _tier, _cycle: None,
            sleep=lambda _seconds: None,
            observed_at=lambda: "2026-12-06T18:15:00+05:30",
        )
        self.assertEqual(result["status"], "inspection_incomplete")
        self.assertEqual(result["claimed_count"], 0)
        self.assertEqual(clicks, [])

    def test_click_is_counted_only_after_same_known_tier_becomes_delivered(self):
        button = object()
        claimable = snapshot([
            card("_r_9_", "Master600", action_count=1, button=button, ready=True),
        ])
        delivered = snapshot([card("_r_9_", "Master600Delivered")])
        driver = FakeDriver([claimable, claimable, claimable, delivered, delivered])
        clicks, confirmed = [], []
        result = claim_loyalty_rewards(
            driver,
            log=lambda _message: None,
            bypass_cloudflare=lambda _driver: None,
            dismiss_popups=lambda _driver: (True, ""),
            click_native=lambda _driver, target: clicks.append(target) or True,
            on_preexisting_delivered=lambda _tier, _cycle: None,
            on_confirmed_delivery=lambda tier, cycle: confirmed.append((tier["tier_name"], cycle)),
            sleep=lambda _seconds: None,
            observed_at=lambda: "2026-12-06T18:15:00+05:30",
            verify_polls=1,
            poll_seconds=0.01,
        )
        self.assertEqual(result["status"], "checked")
        self.assertEqual(result["claimed_count"], 1)
        self.assertEqual(clicks, [button])
        self.assertEqual(len(confirmed), 1)
        self.assertEqual(confirmed[0][0], "Master")

    def test_inspection_and_claim_confirmation_flags_are_separate(self):
        self.assertEqual(
            _loyalty_result_attention_flags({"status": "inspection_incomplete"}),
            {"claim_unconfirmed": False, "inspection_incomplete": True},
        )
        self.assertEqual(
            _loyalty_result_attention_flags({
                "status": "claim_unconfirmed", "unconfirmed_tiers": [{"tier_key": "_r_9_"}],
            }),
            {"claim_unconfirmed": True, "inspection_incomplete": False},
        )
        self.assertEqual(
            _loyalty_result_attention_flags({"status": "click_failed"}),
            {"claim_unconfirmed": True, "inspection_incomplete": False},
        )
        self.assertEqual(
            _loyalty_result_attention_flags({"status": "checked"}),
            {"claim_unconfirmed": False, "inspection_incomplete": False},
        )


    def test_inspection_incomplete_does_not_write_unconfirmed_claim_history(self):
        class ScreenshotDriver:
            def save_screenshot(self, _name):
                return True

        driver = ScreenshotDriver()
        result = {
            "status": "inspection_incomplete",
            "claimed_count": 0,
            "unconfirmed_tiers": [],
            "snapshot": None,
        }
        with patch("master_claimer.init_player_history", return_value={"TESTID": {"loyalty": {}}}), \
             patch("master_claimer.claim_loyalty_rewards", return_value=result), \
             patch("master_claimer.update_claim_history") as update_history, \
             patch("master_claimer.log"):
            outcome = claim_loyalty_program(driver, "TESTID")

        self.assertEqual(outcome, (0, False))
        update_history.assert_not_called()
        self.assertEqual(driver._loyalty_program_result["status"], "inspection_incomplete")

    def test_real_same_tier_claim_confirmation_gap_remains_in_claim_history(self):
        class ScreenshotDriver:
            def save_screenshot(self, _name):
                return True

        driver = ScreenshotDriver()
        result = {
            "status": "claim_unconfirmed",
            "claimed_count": 0,
            "unconfirmed_tiers": [{"tier_key": "_r_9_", "tier_name": "Master"}],
            "snapshot": None,
        }
        with patch("master_claimer.init_player_history", return_value={"TESTID": {"loyalty": {}}}), \
             patch("master_claimer.claim_loyalty_rewards", return_value=result), \
             patch("master_claimer.update_claim_history") as update_history, \
             patch("master_claimer.log"):
            outcome = claim_loyalty_program(driver, "TESTID")

        self.assertEqual(outcome, (0, False))
        update_history.assert_called_once_with("TESTID", "loyalty", unconfirmed=True)


    def test_dom_profile_candidate_prefers_known_tier_ancestor_over_lp_only_child(self):
        # The page may expose "LP 418 / 540" on a shorter child node while
        # "Diamond LP 418 / 540" exists on its parent. The parent must win.
        rank = ".sort((a,b) => Number(b.has_known_tier) - Number(a.has_known_tier)"
        self.assertIn("has_known_tier:knownTierPattern.test(text)", _LOYALTY_SNAPSHOT_SCRIPT)
        self.assertIn(rank, _LOYALTY_SNAPSHOT_SCRIPT)
        self.assertLess(
            _LOYALTY_SNAPSHOT_SCRIPT.index("Number(b.has_known_tier)"),
            _LOYALTY_SNAPSHOT_SCRIPT.index("a.text.length - b.text.length"),
        )


    def test_dom_snapshot_script_declares_disabled_control_evidence(self):
        self.assertIn("const disabledControlPresent = buttons.some", _LOYALTY_SNAPSHOT_SCRIPT)
        self.assertIn("disabled_control_present:disabledControlPresent", _LOYALTY_SNAPSHOT_SCRIPT)


    def test_exception_after_dispatched_click_keeps_same_tier_confirmation_pending(self):
        button = object()
        claimable = snapshot([
            card("_r_9_", "Master600", action_count=1, button=button, ready=True),
        ])
        driver = FakeDriver([claimable, claimable, claimable])
        dismiss_calls = []

        def dismiss_with_post_click_failure(_driver):
            dismiss_calls.append(True)
            if len(dismiss_calls) == 3:
                raise RuntimeError("injected_post_click_popup_failure")
            return True, ""

        clicks = []
        result = claim_loyalty_rewards(
            driver,
            log=lambda _message: None,
            bypass_cloudflare=lambda _driver: None,
            dismiss_popups=dismiss_with_post_click_failure,
            click_native=lambda _driver, target: clicks.append(target) or True,
            on_preexisting_delivered=lambda _tier, _cycle: None,
            on_confirmed_delivery=lambda _tier, _cycle: None,
            sleep=lambda _seconds: None,
            observed_at=lambda: "2026-12-06T18:15:00+05:30",
        )

        self.assertEqual(clicks, [button])
        self.assertEqual(result["status"], "claim_unconfirmed")
        self.assertEqual(result["claimed_count"], 0)
        self.assertEqual(
            result["unconfirmed_tiers"],
            [{"tier_key": "_r_9_", "tier_name": "Master", "threshold": 600}],
        )
        self.assertTrue(result["reason"].startswith("post_click_confirmation_interrupted:"))



if __name__ == "__main__":
    unittest.main()
