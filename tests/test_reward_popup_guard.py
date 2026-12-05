import unittest

from reward_popup_guard import dismiss_all_safe_popups


class Element:
    _next = 0

    def __init__(self, text="", attrs=None, click_action=None):
        Element._next += 1
        self.id = f"el-{Element._next}"
        self.text = text
        self.attrs = dict(attrs or {})
        self.click_action = click_action
        self.clicked = False
        self.displayed = True
        self.disabled = False
        self.children = []

    def is_displayed(self):
        return self.displayed

    def get_attribute(self, name):
        return self.attrs.get(name)

    def find_elements(self, by, selector):
        if by == "css selector" and selector == 'button, [role="button"]':
            return list(self.children)
        return []

    def click(self):
        self.clicked = True
        if self.click_action:
            self.click_action()


class StaleElementReferenceException(Exception):
    """Test stand-in matching Selenium's stale-element exception type name."""


class LayerDriver:
    def __init__(
        self, layers=1, closable=True, ambiguous=False, overlay_only=False,
        dialog_text=None, action_text="Buy now", extra_action=False,
        residual_success_inspections=0,
        transition_residue_inspections=0,
        close_validation_reason=None, promotional_overlay=False,
        promotion_candidate_misses=0, initial_transition_clear_after=0,
    ):
        self.initial_transition_clear_after = max(0, int(initial_transition_clear_after))
        self.layer_inspections = 0
        self.overlay_only = overlay_only or promotional_overlay
        self.promotional_overlay = promotional_overlay
        self.promotion_candidate_misses = max(0, int(promotion_candidate_misses))
        self.promotion_button = None
        self.dialogs = []
        self.purchase_buttons = []
        self.close_buttons = []
        self.continue_buttons = []
        self.close_count = 0
        self.ambiguous = ambiguous
        self.residual_success_inspections = residual_success_inspections
        self.residual_dialog = None
        self.transition_residue_inspections = transition_residue_inspections
        self.transition_residue = None
        self.close_validation_reason = close_validation_reason
        if promotional_overlay:
            self.promotion_button = Element(
                "", {"type": "button", "aria-label": "Close dialog", "class": "promotion-close"},
                click_action=lambda: setattr(self, "overlay_only", False),
            )
        for i in range(layers):
            description = dialog_text if dialog_text is not None else f"Promotional offer layer {i+1}"
            dialog = Element(
                description,
                {"role": "dialog", "aria-modal": "true", "class": "modal"},
            )
            close = None
            if closable:
                close = Element("", {
                    "type": "button", "aria-label": "Close dialog",
                    "data-testid": "close", "class": "button-close",
                }, click_action=lambda d=dialog: self._close(d))
            action = Element(
                action_text,
                {"type": "button", "data-testid": "action"},
                click_action=(lambda d=dialog: self._close(d)) if action_text.strip().lower() == "continue" else None,
            )
            dialog.children = [x for x in (close, action) if x is not None]
            if action_text.strip().lower() == "continue":
                self.continue_buttons.append(action)
            else:
                self.purchase_buttons.append(action)
            if extra_action:
                other = Element("Claim", {"type": "button", "data-testid": "claim"})
                dialog.children.append(other)
                self.purchase_buttons.append(other)
            if ambiguous and close is not None:
                second = Element("×", {
                    "type": "button", "aria-label": "Close dialog",
                    "data-testid": "close", "class": "button-close",
                }, click_action=lambda d=dialog: self._close(d))
                dialog.children.append(second)
            self.dialogs.append(dialog)
            if close is not None:
                self.close_buttons.append(close)

    def _close(self, dialog):
        self.close_count += 1
        if dialog in self.dialogs:
            self.dialogs.remove(dialog)
        dialog.displayed = False
        if (
            dialog.text.strip().lower().startswith("your rewards!")
            and self.residual_success_inspections != 0
        ):
            # Simulate the portal's non-interactive wrapper remaining briefly
            # after the actual Continue control has already been clicked.
            residue = Element(
                dialog.text,
                {"role": "dialog", "aria-modal": "true", "class": "modal residue"},
            )
            residue.children = []
            self.residual_dialog = residue
            self.dialogs.append(residue)
        if self.transition_residue_inspections != 0:
            # Simulate a short-lived modal snapshot left behind by a portal
            # transition after the explicitly validated X has been clicked.
            residue = Element(
                "Exclusive Discount Activated! transition residue",
                {"role": "dialog", "aria-modal": "true", "class": "modal transition-residue"},
            )
            residue.children = []
            self.transition_residue = residue
            self.dialogs.append(residue)

    def find_elements(self, by, selector):
        if by == "css selector" and '[role="dialog"]' in selector:
            return list(self.dialogs)
        return []

    def execute_script(self, script, *args):
        if "REWARD_PROMOTIONAL_UPSELL_CLOSE_CANDIDATE_V1" in script:
            if self.promotional_overlay and self.promotion_candidate_misses > 0:
                self.promotion_candidate_misses -= 1
                return {"ok": False, "reason": "promotion_close_not_found", "count": 0}
            if self.promotional_overlay and self.promotion_button is not None:
                return {"ok": True, "button": self.promotion_button}
            return {"ok": False, "reason": "promotion_close_not_found", "count": 0}
        if "REWARD_POPUP_LAYER_INSPECT_V1" in script:
            self.layer_inspections += 1
            if (
                self.initial_transition_clear_after
                and self.layer_inspections >= self.initial_transition_clear_after
            ):
                for dialog in self.dialogs:
                    dialog.displayed = False
                self.dialogs = []
                self.overlay_only = False
                self.initial_transition_clear_after = 0
            if self.transition_residue is not None and self.transition_residue_inspections > 0:
                self.transition_residue_inspections -= 1
                if self.transition_residue_inspections == 0:
                    if self.transition_residue in self.dialogs:
                        self.dialogs.remove(self.transition_residue)
                    self.transition_residue.displayed = False
            if self.residual_dialog is not None and self.residual_success_inspections > 0:
                self.residual_success_inspections -= 1
                if self.residual_success_inspections == 0:
                    if self.residual_dialog in self.dialogs:
                        self.dialogs.remove(self.residual_dialog)
                    self.residual_dialog.displayed = False
            return {
                "dialogCount": sum(1 for d in self.dialogs if d.is_displayed()),
                "dialogSummaries": [{"text": d.text} for d in self.dialogs if d.is_displayed()],
                "fullscreenOverlayCount": 1 if self.overlay_only else 0,
                "fullscreenOverlayClasses": ["fixed overlay"] if self.overlay_only else [],
                "fullscreenOverlayDetails": ([{
                    "tag": "div", "className": "fixed inset-0 bg-modal-overlay",
                    "position": "fixed", "zIndex": "2000", "pointerEvents": "auto",
                    "rect": {"x": 0, "y": 0, "width": 1920, "height": 993},
                }] if self.overlay_only else []),
                "url": "https://hub.vertigogames.co/progression-program",
            }
        if "REWARD_POPUP_CLOSE_CONTROL_CHECK_V2" in script:
            button, dialog = args
            if self.close_validation_reason:
                return {
                    "ok": False, "reason": self.close_validation_reason,
                    "text": button.text.strip().lower(),
                    "aria": str(button.get_attribute("aria-label") or "").lower(),
                    "title": str(button.get_attribute("title") or "").lower(),
                    "testid": str(button.get_attribute("data-testid") or "").lower(),
                    "className": str(button.get_attribute("class") or "").lower(),
                    "topmost": False, "zIndex": 900 + len(self.dialogs),
                    "stackOrder": 0, "pointerEvents": "auto",
                }
            is_top = bool(self.dialogs and dialog is self.dialogs[-1])
            button_text = button.text.strip().lower()
            is_close = button in dialog.children and (
                button.get_attribute("aria-label") == "Close dialog"
                or button_text in {"x", "×", "close", "dismiss"}
            )
            non_close = [
                child for child in dialog.children
                if child.text.strip().lower() not in {"x", "×", "close", "dismiss"}
                and child.get_attribute("aria-label") != "Close dialog"
            ]
            is_reward_continue = (
                button_text == "continue"
                and dialog.text.strip().lower().startswith("your rewards!")
                and bool(__import__("re").search(r"\bx\s*\d+\b", dialog.text.lower()))
                and len(non_close) == 1
                and non_close[0] is button
            )
            ok = bool(is_top and (is_close or is_reward_continue))
            return {
                "ok": ok,
                "zIndex": 900 + len(self.dialogs),
                "reason": "validated" if ok else "not_safe",
                "text": button_text,
                "aria": str(button.get_attribute("aria-label") or "").strip().lower(),
                "title": str(button.get_attribute("title") or "").strip().lower(),
                "testid": str(button.get_attribute("data-testid") or "").strip().lower(),
                "variant": str(button.get_attribute("data-variant") or "").strip().lower(),
                "className": str(button.get_attribute("class") or "").strip().lower(),
                "safeRewardContinue": is_reward_continue,
            }
        if script == __import__("reward_popup_guard")._ASSOCIATED_WRAPPER_CLOSE_CANDIDATES_JS:
            return []
        if script == __import__("reward_popup_guard")._SAFE_BACKDROP_CLICK_POINT_JS:
            return {"ok": False, "reason": "no_verified_blank_backdrop"}
        if "return (arguments[0].innerText" in script:
            return args[0].text
        raise AssertionError("Unexpected JavaScript execution in popup test")


class RewardPopupGuardTests(unittest.TestCase):
    def test_stale_close_target_is_relocated_once_and_revalidated_before_native_click(self):
        driver = LayerDriver(layers=1)
        old_dialog = driver.dialogs[0]
        old_close = driver.close_buttons[0]

        fresh_dialog = Element(
            old_dialog.text,
            {"role": "dialog", "aria-modal": "true", "class": "modal"},
        )
        fresh_close = Element("", {
            "type": "button", "aria-label": "Close dialog",
            "data-testid": "close", "class": "button-close",
        }, click_action=lambda: driver._close(fresh_dialog))
        fresh_action = Element("Buy now", {"type": "button", "data-testid": "action"})
        fresh_dialog.children = [fresh_close, fresh_action]

        def replace_stale_dom():
            old_dialog.displayed = False
            driver.dialogs = [fresh_dialog]
            driver.close_buttons.append(fresh_close)
            raise StaleElementReferenceException("element detached before click")

        old_close.click_action = replace_stale_dom
        log = []

        ok, reason = dismiss_all_safe_popups(
            driver, log=log.append, timeout=0.2
        )

        self.assertTrue(ok, reason)
        self.assertTrue(old_close.clicked)
        self.assertTrue(fresh_close.clicked)
        self.assertEqual(driver.close_count, 1)
        self.assertEqual(driver.dialogs, [])
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))
        self.assertTrue(any("one fresh lookup" in line for line in log))
        self.assertTrue(any("re-located" in line for line in log))

    def test_stale_close_target_uses_validated_dialog_snapshot_when_text_reread_goes_stale(self):
        driver = LayerDriver(layers=1)
        old_dialog = driver.dialogs[0]
        old_close = driver.close_buttons[0]

        fresh_dialog = Element(
            old_dialog.text,
            {"role": "dialog", "aria-modal": "true", "class": "modal"},
        )
        fresh_close = Element("", {
            "type": "button", "aria-label": "Close dialog",
            "data-testid": "close", "class": "button-close",
        }, click_action=lambda: driver._close(fresh_dialog))
        fresh_dialog.children = [fresh_close, Element("Buy now", {"type": "button"})]

        def replace_stale_dom():
            old_dialog.displayed = False
            driver.dialogs = [fresh_dialog]
            driver.close_buttons.append(fresh_close)
            raise StaleElementReferenceException("element detached before click")

        old_close.click_action = replace_stale_dom
        base_execute_script = driver.execute_script

        def execute_script(script, *args):
            import reward_popup_guard as guard
            if script == guard._CLOSE_CONTROL_CHECK_JS:
                result = base_execute_script(script, *args)
                result["dialogText"] = args[1].text[:120]
                return result
            if "return (arguments[0].innerText" in script:
                raise StaleElementReferenceException("dialog detached during text read")
            return base_execute_script(script, *args)

        driver.execute_script = execute_script
        ok, reason = dismiss_all_safe_popups(driver, log=lambda _m: None, timeout=0.2)

        self.assertTrue(ok, reason)
        self.assertTrue(old_close.clicked)
        self.assertTrue(fresh_close.clicked)
        self.assertEqual(driver.close_count, 1)
        self.assertEqual(driver.dialogs, [])
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))

    def test_unidentified_stale_close_proceeds_only_after_click_free_clear_check(self):
        import reward_popup_guard as guard

        driver = LayerDriver(layers=1)
        old_dialog = driver.dialogs[0]
        old_close = driver.close_buttons[0]
        base_execute_script = driver.execute_script

        def execute_script(script, *args):
            if script == guard._CLOSE_CONTROL_CHECK_JS:
                if args[0] is old_close:
                    return {"ok": True, "zIndex": 900, "stackOrder": 0}
                return {"ok": False, "reason": "not_explicit_close"}
            if "return (arguments[0].innerText" in script:
                return ""
            return base_execute_script(script, *args)

        def detach_then_raise_stale():
            driver.dialogs.remove(old_dialog)
            old_dialog.displayed = False
            raise StaleElementReferenceException("target detached during click")

        old_close.click_action = detach_then_raise_stale
        driver.execute_script = execute_script
        ok, reason = dismiss_all_safe_popups(driver, log=lambda _m: None, timeout=0.2)

        self.assertTrue(ok, reason)
        self.assertIn("clear_after_stale_close_without_replacement", reason)
        self.assertTrue(old_close.clicked)
        self.assertEqual(driver.close_count, 0)
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))

    def test_unidentified_stale_close_remains_fail_closed_when_blocker_persists(self):
        import reward_popup_guard as guard

        driver = LayerDriver(layers=1)
        old_close = driver.close_buttons[0]
        base_execute_script = driver.execute_script

        def execute_script(script, *args):
            if script == guard._CLOSE_CONTROL_CHECK_JS:
                if args[0] is old_close:
                    return {"ok": True, "zIndex": 900, "stackOrder": 0}
                return {"ok": False, "reason": "not_explicit_close"}
            if "return (arguments[0].innerText" in script:
                return ""
            return base_execute_script(script, *args)

        old_close.click_action = lambda: (_ for _ in ()).throw(
            StaleElementReferenceException("target detached but blocker remains")
        )
        driver.execute_script = execute_script
        ok, reason = dismiss_all_safe_popups(driver, log=lambda _m: None, timeout=0.2)

        self.assertFalse(ok)
        self.assertIn("stale_close_target_not_identifiable", reason)
        self.assertIn("dialogs=1", reason)
        self.assertIn("no retry attempted", reason)
        self.assertTrue(old_close.clicked)
        self.assertEqual(driver.close_count, 0)
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))


    def test_stale_close_target_with_changed_dialog_content_fails_closed(self):
        driver = LayerDriver(layers=1)
        old_dialog = driver.dialogs[0]
        old_close = driver.close_buttons[0]

        changed_dialog = Element(
            "A different security prompt",
            {"role": "dialog", "aria-modal": "true", "class": "modal"},
        )
        changed_close = Element("", {
            "type": "button", "aria-label": "Close dialog",
            "data-testid": "close", "class": "button-close",
        }, click_action=lambda: driver._close(changed_dialog))
        changed_dialog.children = [changed_close]

        def replace_with_different_dialog():
            old_dialog.displayed = False
            driver.dialogs = [changed_dialog]
            raise StaleElementReferenceException("original target detached")

        old_close.click_action = replace_with_different_dialog

        ok, reason = dismiss_all_safe_popups(
            driver, log=lambda _m: None, timeout=0.2
        )

        self.assertFalse(ok)
        self.assertIn("stale_close_target_changed_during_reinspection", reason)
        self.assertTrue(old_close.clicked)
        self.assertFalse(changed_close.clicked)
        self.assertEqual(driver.close_count, 0)

    def test_second_stale_close_attempt_fails_closed_without_a_third_attempt(self):
        driver = LayerDriver(layers=1)
        old_dialog = driver.dialogs[0]
        old_close = driver.close_buttons[0]

        fresh_dialog = Element(
            old_dialog.text,
            {"role": "dialog", "aria-modal": "true", "class": "modal"},
        )
        fresh_close = Element("", {
            "type": "button", "aria-label": "Close dialog",
            "data-testid": "close", "class": "button-close",
        }, click_action=lambda: (_ for _ in ()).throw(
            StaleElementReferenceException("second stale element")
        ))
        fresh_dialog.children = [fresh_close]

        def replace_then_stale_again():
            old_dialog.displayed = False
            driver.dialogs = [fresh_dialog]
            raise StaleElementReferenceException("first stale element")

        old_close.click_action = replace_then_stale_again

        ok, reason = dismiss_all_safe_popups(
            driver, log=lambda _m: None, timeout=0.2
        )

        self.assertFalse(ok)
        self.assertIn("native_close_click_failed:StaleElementReferenceException", reason)
        self.assertIn("stale_reinspection_used=True", reason)
        self.assertTrue(old_close.clicked)
        self.assertTrue(fresh_close.clicked)
        self.assertEqual(driver.close_count, 0)

    def test_dismisses_multiple_stacked_dialogs_top_first(self):
        driver = LayerDriver(layers=3)
        log = []
        ok, reason = dismiss_all_safe_popups(driver, log=log.append, timeout=0.2)
        self.assertTrue(ok, reason)
        self.assertEqual(driver.close_count, 3)
        self.assertEqual(driver.dialogs, [])
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))
        self.assertTrue(any("dismissed and verified" in line.lower() for line in log))


    def test_exact_vertigo_discount_dialog_uses_only_its_own_top_right_close(self):
        driver = LayerDriver(
            dialog_text="Exclusive Discount Activated! Purchase or Lose it! Store Bonus +5 00:14:26 1,200 Gold -30% Discount",
            action_text="Buy ₹529.00",
            closable=True,
        )
        close = driver.close_buttons[0]
        purchase = driver.purchase_buttons[0]
        base_execute = driver.execute_script
        calls = []

        def execute_script(script, *args):
            guard = __import__("reward_popup_guard")
            if script == guard._KNOWN_DISCOUNT_DIALOG_CLOSE_CHECK_JS:
                calls.append(args)
                if args[0] is close and args[1] is driver.dialogs[0]:
                    return {"ok":True,"reason":"validated_known_discount_close",
                            "aria":"close dialog","testid":"close","topmost":True,
                            "nearTopRight":True,"zIndex":2000,"stackOrder":0}
                return {"ok":False,"reason":"not_exact_known_discount_dialog"}
            return base_execute(script,*args)

        driver.execute_script = execute_script
        ok, reason = dismiss_all_safe_popups(driver, log=lambda _m:None, timeout=0.2)

        self.assertTrue(ok, reason)
        self.assertEqual(driver.close_count, 1)
        self.assertTrue(close.clicked)
        self.assertFalse(purchase.clicked)
        self.assertEqual(driver.dialogs, [])
        self.assertTrue(calls)

    def test_known_discount_dialog_with_ambiguous_extra_close_fails_closed(self):
        driver = LayerDriver(
            dialog_text="Exclusive Discount Activated! Purchase or Lose it! Store Bonus +5",
            action_text="Buy now",
            closable=True,
            ambiguous=True,
        )
        base_execute=driver.execute_script
        def execute_script(script,*args):
            guard=__import__("reward_popup_guard")
            if script == guard._KNOWN_DISCOUNT_DIALOG_CLOSE_CHECK_JS:
                return {"ok":False,"reason":"known_discount_control_counts_invalid"}
            return base_execute(script,*args)
        driver.execute_script=execute_script
        ok, reason = dismiss_all_safe_popups(driver, log=lambda _m:None, timeout=0.2)
        self.assertFalse(ok)
        self.assertIn("ambiguous_topmost_close_controls",reason)
        self.assertEqual(driver.close_count,0)
        self.assertFalse(any(button.clicked for button in driver.close_buttons))
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))

    def test_known_discount_validator_is_not_applied_to_unrelated_dialogs(self):
        driver = LayerDriver(
            dialog_text="Account security verification",
            action_text="Continue",
            closable=False,
        )
        # An unlabelled X glyph is not an explicit close control. The special
        # discount fallback must decline it for this unrelated security dialog.
        generic_x = Element("×", {"type":"button", "class":"icon-only"})
        driver.dialogs[0].children.insert(0,generic_x)
        driver.close_buttons.append(generic_x)
        original_execute=driver.execute_script
        seen=[]
        def execute_script(script,*args):
            guard=__import__("reward_popup_guard")
            if script == guard._KNOWN_DISCOUNT_DIALOG_CLOSE_CHECK_JS:
                seen.append(True)
                return {"ok":False,"reason":"not_exact_known_discount_dialog"}
            if script == guard._CLOSE_CONTROL_CHECK_JS:
                button, dialog = args
                return {
                    "ok":False,"reason":"no_explicit_close_evidence",
                    "text":button.text.strip().lower(),
                    "aria":str(button.get_attribute("aria-label") or "").strip().lower(),
                    "title":str(button.get_attribute("title") or "").strip().lower(),
                    "testid":str(button.get_attribute("data-testid") or "").strip().lower(),
                    "variant":str(button.get_attribute("data-variant") or "").strip().lower(),
                    "className":str(button.get_attribute("class") or "").strip().lower(),
                    "topmost":False,"zIndex":0,"stackOrder":0,
                    "pointerEvents":"auto","safeRewardContinue":False,
                }
            return original_execute(script,*args)
        driver.execute_script=execute_script
        ok, reason = dismiss_all_safe_popups(driver, log=lambda _m:None, timeout=0.2)
        self.assertFalse(ok)
        self.assertIn("no_unambiguous_safe_close",reason)
        self.assertEqual(len(seen),2)
        self.assertFalse(generic_x.clicked)
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))

    def test_waits_for_transient_modal_snapshot_after_safe_close(self):
        driver = LayerDriver(
            layers=1,
            closable=True,
            transition_residue_inspections=4,
        )
        log = []

        ok, reason = dismiss_all_safe_popups(
            driver, log=log.append, timeout=0.5, poll_interval=0.05
        )

        self.assertTrue(ok, reason)
        self.assertEqual(driver.close_count, 1)
        self.assertTrue(driver.close_buttons[0].clicked)
        self.assertEqual(driver.dialogs, [])
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))
        self.assertTrue(any("stale blocker cleared" in line.lower() for line in log))

    def test_persistent_modal_after_safe_close_still_fails_closed(self):
        driver = LayerDriver(
            layers=1,
            closable=True,
            transition_residue_inspections=-1,
        )

        ok, reason = dismiss_all_safe_popups(
            driver, log=lambda _m: None, timeout=0.2, poll_interval=0.05
        )

        self.assertFalse(ok)
        self.assertIn("no_unambiguous_safe_close", reason)
        self.assertEqual(driver.close_count, 1)
        self.assertTrue(driver.close_buttons[0].clicked)
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))

    def test_dismisses_exact_continue_in_reward_success_dialog(self):
        driver = LayerDriver(
            dialog_text="Your rewards! x20 Continue",
            action_text="Continue",
            closable=False,
        )
        ok, reason = dismiss_all_safe_popups(driver, log=lambda _m: None, timeout=0.2)
        self.assertTrue(ok, reason)
        self.assertEqual(len(driver.continue_buttons), 1)
        self.assertTrue(driver.continue_buttons[0].clicked)
        self.assertEqual(driver.dialogs, [])

    def test_waits_for_residual_reward_success_wrapper_without_second_click(self):
        driver = LayerDriver(
            dialog_text="Your rewards! x20 Continue",
            action_text="Continue",
            closable=False,
            residual_success_inspections=2,
        )
        log = []
        ok, reason = dismiss_all_safe_popups(
            driver, log=log.append, timeout=0.5, poll_interval=0.05
        )
        self.assertTrue(ok, reason)
        self.assertTrue(driver.continue_buttons[0].clicked)
        self.assertEqual(driver.close_count, 1)
        self.assertEqual(driver.dialogs, [])
        self.assertTrue(any("residue cleared" in line.lower() for line in log))

    def test_persistent_reward_success_residue_fails_closed(self):
        driver = LayerDriver(
            dialog_text="Your rewards! x150 Continue",
            action_text="Continue",
            closable=False,
            residual_success_inspections=-1,
        )
        ok, reason = dismiss_all_safe_popups(
            driver, log=lambda _m: None, timeout=0.2, poll_interval=0.05
        )
        self.assertFalse(ok)
        self.assertIn("reward_success_dialog_did_not_settle", reason)
        self.assertEqual(driver.close_count, 1)
        self.assertEqual(sum(button.clicked for button in driver.continue_buttons), 1)

    def test_generic_continue_button_is_not_allowed(self):
        driver = LayerDriver(
            dialog_text="Confirm your selection",
            action_text="Continue",
            closable=False,
        )
        ok, reason = dismiss_all_safe_popups(driver, log=lambda _m: None, timeout=0.2)
        self.assertFalse(ok)
        self.assertIn("no_unambiguous_safe_close", reason)
        self.assertFalse(driver.continue_buttons[0].clicked)

    def test_reward_continue_is_not_allowed_when_dialog_has_another_action(self):
        driver = LayerDriver(
            dialog_text="Your rewards! x20 Continue",
            action_text="Continue",
            closable=False,
            extra_action=True,
        )
        ok, reason = dismiss_all_safe_popups(driver, log=lambda _m: None, timeout=0.2)
        self.assertFalse(ok)
        self.assertIn("no_unambiguous_safe_close", reason)
        self.assertFalse(driver.continue_buttons[0].clicked)

    def test_transient_initial_blocker_is_reinspected_before_failing_closed(self):
        driver = LayerDriver(
            layers=1,
            closable=False,
            overlay_only=True,
            initial_transition_clear_after=2,
        )
        ok, reason = dismiss_all_safe_popups(
            driver, log=lambda _m: None, timeout=0.2
        )

        self.assertTrue(ok, reason)
        self.assertIn("clear_after_initial_popup_transition", reason)
        self.assertEqual(driver.close_count, 0)
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))
        self.assertEqual(driver.dialogs, [])
        self.assertFalse(driver.overlay_only)

    def test_persistent_initial_unknown_blocker_stays_fail_closed_after_reinspection(self):
        driver = LayerDriver(
            layers=1,
            closable=False,
            overlay_only=True,
        )
        ok, reason = dismiss_all_safe_popups(
            driver, log=lambda _m: None, timeout=0.2
        )

        self.assertFalse(ok)
        self.assertIn("blocking_dialog_has_no_unambiguous_safe_close", reason)
        self.assertIn("dialogs=1", reason)
        self.assertIn("overlays=1", reason)
        self.assertEqual(driver.close_count, 0)
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))


    def test_unknown_dialog_fails_closed_without_clicking_any_control(self):
        driver = LayerDriver(layers=1, closable=False)
        ok, reason = dismiss_all_safe_popups(driver, log=lambda _m: None, timeout=0.2)
        self.assertFalse(ok)
        self.assertIn("no_unambiguous_safe_close", reason)
        self.assertEqual(driver.close_count, 0)
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))



    def test_dismisses_stacked_dialogs_with_explicit_close_buttons_in_fixed_wrappers(self):
        driver = LayerDriver(layers=2, closable=False)
        dialogs = list(driver.dialogs)
        wrappers = {dialog: Element("fixed popup wrapper") for dialog in dialogs}
        close_buttons = {
            dialog: Element("", {
                "type": "button",
                "aria-label": "Close dialog",
                "data-testid": "close",
                "class": "button-close",
            }, click_action=lambda d=dialog: driver._close(d))
            for dialog in dialogs
        }
        base_execute = driver.execute_script

        def execute_script(script, *args):
            guard = __import__("reward_popup_guard")
            if script == guard._ASSOCIATED_WRAPPER_CLOSE_CANDIDATES_JS:
                dialog = args[0]
                return [{
                    "button": close_buttons[dialog],
                    "wrapper": wrappers[dialog],
                }]
            if script == guard._WRAPPER_CLOSE_CONTROL_CHECK_JS:
                self.assertIs(args[0], close_buttons[args[1]])
                self.assertIs(args[2], wrappers[args[1]])
                return {
                    "ok": True, "zIndex": 2100,
                    "stackOrder": driver.dialogs.index(args[1]),
                    "reason": "validated",
                }
            return base_execute(script, *args)

        driver.execute_script = execute_script
        ok, reason = dismiss_all_safe_popups(driver, log=lambda _m: None, timeout=0.2)

        self.assertTrue(ok, reason)
        self.assertEqual(driver.close_count, 2)
        self.assertTrue(all(button.clicked for button in close_buttons.values()))
        self.assertEqual(driver.dialogs, [])
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))

    def test_uses_only_a_verified_backdrop_blank_point_when_no_safe_x_exists(self):
        from unittest.mock import patch
        import reward_popup_guard as guard

        driver = LayerDriver(layers=1, closable=False)
        dialog = driver.dialogs[0]
        backdrop = Element("verified dialog overlay", {
            "data-slot": "dialog-overlay",
            "class": "dialog-backdrop",
        })
        base_execute = driver.execute_script

        def execute_script(script, *args):
            if script == guard._SAFE_BACKDROP_CLICK_POINT_JS:
                self.assertEqual(args, ())
                return {
                    "ok": True, "backdrop": backdrop, "dialog": dialog,
                    "offsetX": 20, "offsetY": 20,
                    "x": 20, "y": 20, "marker": "dialog-overlay",
                }
            return base_execute(script, *args)

        driver.execute_script = execute_script
        actions = []

        class FakeActionChains:
            def __init__(self, target_driver):
                self.target_driver = target_driver
                self.point = None

            def move_to_element_with_offset(self, element, x, y):
                actions.append(("move", element, x, y))
                self.point = (element, x, y)
                return self

            def click(self):
                actions.append(("click",))
                return self

            def perform(self):
                actions.append(("perform",))
                self.target_driver._close(dialog)

        with patch.object(guard, "ActionChains", FakeActionChains):
            ok, reason = dismiss_all_safe_popups(
                driver, log=lambda _m: None, timeout=0.2
            )

        self.assertTrue(ok, reason)
        self.assertEqual(actions[0], ("move", backdrop, 20, 20))
        self.assertEqual(actions[1], ("click",))
        self.assertEqual(driver.dialogs, [])
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))



    def test_verified_backdrop_is_tried_when_safe_x_click_does_not_close_popup(self):
        from unittest.mock import patch
        import reward_popup_guard as guard

        driver = LayerDriver(layers=1, closable=True)
        dialog = driver.dialogs[0]
        close = driver.close_buttons[0]
        # The X click dispatches but this portal implementation leaves the
        # dialog open; only the separately verified backdrop dismisses it.
        close.click_action = lambda: None
        backdrop = Element("verified dialog overlay", {
            "data-slot": "dialog-overlay",
            "class": "dialog-backdrop",
        })
        base_execute = driver.execute_script

        def execute_script(script, *args):
            if script == guard._SAFE_BACKDROP_CLICK_POINT_JS:
                return {
                    "ok": True, "backdrop": backdrop, "dialog": dialog,
                    "offsetX": 20, "offsetY": 20, "marker": "dialog-overlay",
                }
            return base_execute(script, *args)

        driver.execute_script = execute_script
        actions = []

        class FakeActionChains:
            def __init__(self, target_driver):
                self.target_driver = target_driver

            def move_to_element_with_offset(self, element, x, y):
                actions.append(("move", element, x, y))
                return self

            def click(self):
                actions.append(("click",))
                return self

            def perform(self):
                actions.append(("perform",))
                self.target_driver._close(dialog)

        with patch.object(guard, "ActionChains", FakeActionChains):
            ok, reason = dismiss_all_safe_popups(
                driver, log=lambda _m: None, timeout=0.2
            )

        self.assertTrue(ok, reason)
        self.assertTrue(close.clicked)
        self.assertEqual(driver.close_count, 1)
        self.assertEqual(actions[0], ("move", backdrop, 20, 20))
        self.assertEqual(driver.dialogs, [])



    def test_ineffective_x_without_verified_backdrop_stays_fail_closed(self):
        driver = LayerDriver(layers=1, closable=True)
        driver.close_buttons[0].click_action = lambda: None

        ok, reason = dismiss_all_safe_popups(
            driver, log=lambda _m: None, timeout=0.2
        )

        self.assertFalse(ok)
        self.assertIn("dialog_remained_after_native_close_click", reason)
        self.assertIn("backdrop_fallback=no_verified_blank_backdrop", reason)
        self.assertEqual(driver.close_count, 0)
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))

    def test_does_not_click_generic_blank_page_area_when_no_backdrop_is_proven(self):
        driver = LayerDriver(layers=1, closable=False)
        ok, reason = dismiss_all_safe_popups(
            driver, log=lambda _m: None, timeout=0.2
        )
        self.assertFalse(ok)
        self.assertIn("no_verified_blank_backdrop", reason)
        self.assertEqual(driver.close_count, 0)
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))

    def test_dismisses_exact_known_promotional_upsell_without_dialog_root(self):
        driver = LayerDriver(layers=0, promotional_overlay=True)
        log = []

        ok, reason = dismiss_all_safe_popups(
            driver, log=log.append, timeout=0.2, poll_interval=0.05
        )

        self.assertTrue(ok, reason)
        self.assertTrue(driver.promotion_button.clicked)
        self.assertFalse(driver.overlay_only)
        self.assertIn("known promotional upsell", " ".join(log).lower())

    def test_promotion_content_mounting_after_initial_overlay_gets_read_only_recheck(self):
        driver = LayerDriver(
            layers=0, promotional_overlay=True, promotion_candidate_misses=1
        )

        ok, reason = dismiss_all_safe_popups(
            driver, log=lambda _m: None, timeout=0.3, poll_interval=0.05
        )

        self.assertTrue(ok, reason)
        self.assertTrue(driver.promotion_button.clicked)
        self.assertEqual(driver.close_count, 0)
        self.assertFalse(driver.overlay_only)

    def test_overlay_transition_to_dialog_is_reinspected_through_normal_safe_close_path(self):
        class TransitionDriver(LayerDriver):
            def __init__(self, safe_close=True):
                super().__init__(
                    layers=0, promotional_overlay=True, promotion_candidate_misses=1
                )
                self._inspect_calls = 0
                self.transition_dialog = Element(
                    "Exclusive Discount Activated! Purchase offer",
                    {"role": "dialog", "aria-modal": "true", "class": "modal"},
                )
                if safe_close:
                    close = Element(
                        "",
                        {"type": "button", "aria-label": "Close dialog", "data-testid": "close"},
                        click_action=lambda: self._close(self.transition_dialog),
                    )
                    self.transition_dialog.children = [close]
                    self.transition_close = close
                else:
                    action = Element("Claim", {"type": "button", "data-testid": "claim"})
                    self.transition_dialog.children = [action]
                    self.transition_close = None
                    self.transition_action = action

            def execute_script(self, script, *args):
                if "REWARD_POPUP_LAYER_INSPECT_V1" in script:
                    self._inspect_calls += 1
                    if self._inspect_calls == 2:
                        self.overlay_only = False
                        self.dialogs.append(self.transition_dialog)
                return super().execute_script(script, *args)

        driver = TransitionDriver(safe_close=True)
        log = []
        ok, reason = dismiss_all_safe_popups(
            driver, log=log.append, timeout=0.3, poll_interval=0.05
        )
        self.assertTrue(ok, reason)
        self.assertEqual(driver.close_count, 1)
        self.assertTrue(driver.transition_close.clicked)
        self.assertFalse(driver.promotion_button.clicked)
        self.assertIn("dismissed=1", reason)
        self.assertTrue(any("re-inspecting with normal safe-close rules" in line for line in log))

    def test_overlay_transition_to_unknown_dialog_remains_fail_closed(self):
        class UnknownTransitionDriver(LayerDriver):
            def __init__(self):
                super().__init__(
                    layers=0, promotional_overlay=True, promotion_candidate_misses=1
                )
                self._inspect_calls = 0
                self.transition_dialog = Element(
                    "Exclusive Discount Activated! Purchase offer",
                    {"role": "dialog", "aria-modal": "true", "class": "modal"},
                )
                self.transition_action = Element(
                    "Claim", {"type": "button", "data-testid": "claim"}
                )
                self.transition_dialog.children = [self.transition_action]

            def execute_script(self, script, *args):
                if "REWARD_POPUP_LAYER_INSPECT_V1" in script:
                    self._inspect_calls += 1
                    if self._inspect_calls == 2:
                        self.overlay_only = False
                        self.dialogs.append(self.transition_dialog)
                return super().execute_script(script, *args)

        driver = UnknownTransitionDriver()
        ok, reason = dismiss_all_safe_popups(
            driver, log=lambda _m: None, timeout=0.3, poll_interval=0.05
        )
        self.assertFalse(ok)
        self.assertIn("no_unambiguous_safe_close", reason)
        self.assertFalse(driver.promotion_button.clicked)
        self.assertFalse(driver.transition_action.clicked)
        self.assertEqual(driver.close_count, 0)

    def test_unknown_fullscreen_overlay_does_not_use_promotion_close_handler(self):
        driver = LayerDriver(layers=0, overlay_only=True)

        ok, reason = dismiss_all_safe_popups(
            driver, log=lambda _m: None, timeout=0.2, poll_interval=0.05
        )

        self.assertFalse(ok)
        self.assertIn("promotion_close_not_found", reason)
        self.assertFalse(driver.close_count)

    def test_promotion_close_failure_keeps_fullscreen_overlay_blocked(self):
        driver = LayerDriver(layers=0, promotional_overlay=True)
        driver.promotion_button.click_action = lambda: None

        ok, reason = dismiss_all_safe_popups(
            driver, log=lambda _m: None, timeout=0.2, poll_interval=0.05
        )

        self.assertFalse(ok)
        self.assertIn("promotion_overlay_persisted_after_close", reason)
        self.assertTrue(driver.overlay_only)

    def test_fullscreen_overlay_without_dialog_fails_closed_with_blocker_geometry(self):
        driver = LayerDriver(layers=0, overlay_only=True)
        ok, reason = dismiss_all_safe_popups(driver, log=lambda _m: None, timeout=0.2)
        self.assertFalse(ok)
        self.assertIn("unknown_fullscreen_overlay", reason)
        self.assertIn("fullscreen_overlay_details=", reason)
        self.assertIn("1920", reason)

    def test_explicit_close_rejection_reason_is_logged_without_clicking(self):
        driver = LayerDriver(layers=1, closable=False)
        close = Element("", {
            "type": "button", "aria-label": "Close dialog",
            "data-testid": "close", "class": "button-close",
        })
        driver.dialogs[0].children.append(close)
        driver.close_buttons.append(close)
        base_execute = driver.execute_script
        def execute_script(script, *args):
            guard = __import__("reward_popup_guard")
            if script == guard._CLOSE_CONTROL_CHECK_JS:
                return {
                    "ok":False, "reason":"close_button_not_topmost",
                    "text":"", "aria":"close dialog", "title":"",
                    "testid":"close", "variant":"", "className":"button-close",
                    "topmost":False, "zIndex":0, "stackOrder":0,
                    "pointerEvents":"auto", "safeRewardContinue":False,
                }
            if script == guard._KNOWN_DISCOUNT_DIALOG_CLOSE_CHECK_JS:
                return {"ok":False, "reason":"not_exact_known_discount_dialog"}
            return base_execute(script, *args)
        driver.execute_script = execute_script
        ok, reason = dismiss_all_safe_popups(driver, log=lambda _m: None, timeout=0.2)
        self.assertFalse(ok)
        self.assertIn("close_rejections=", reason)
        self.assertIn("close_button_not_topmost", reason)
        self.assertEqual(driver.close_count, 0)
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))

    def test_ambiguous_close_controls_are_not_guessed(self):
        driver = LayerDriver(layers=1, ambiguous=True)
        ok, reason = dismiss_all_safe_popups(driver, log=lambda _m: None, timeout=0.2)
        self.assertFalse(ok)
        self.assertIn("ambiguous_topmost_close_controls", reason)
        self.assertEqual(driver.close_count, 0)
        self.assertFalse(any(button.clicked for button in driver.purchase_buttons))


    def test_promotion_only_guard_dismisses_verified_upsell_and_verifies_clearance(self):
        from reward_popup_guard import dismiss_known_promotional_upsell_only

        driver = LayerDriver(layers=0, promotional_overlay=True)
        ok, reason = dismiss_known_promotional_upsell_only(driver, timeout=0.2)

        self.assertTrue(ok, reason)
        self.assertEqual(reason, "known_promotion_closed_and_overlay_clear")
        self.assertTrue(driver.promotion_button.clicked)
        self.assertFalse(driver.overlay_only)
        self.assertEqual(driver.close_count, 0)

    def test_promotion_only_guard_does_not_touch_unknown_fullscreen_overlay(self):
        from reward_popup_guard import dismiss_known_promotional_upsell_only

        driver = LayerDriver(layers=0, overlay_only=True)
        ok, reason = dismiss_known_promotional_upsell_only(driver, timeout=0.2)

        self.assertFalse(ok)
        self.assertIn("promotion_close_not_found", reason)
        self.assertFalse(driver.close_count)

    def test_promotion_only_guard_does_not_dismiss_unrelated_dialog(self):
        from reward_popup_guard import dismiss_known_promotional_upsell_only

        driver = LayerDriver(
            dialog_text="Your rewards! x20 Continue",
            action_text="Continue",
            closable=False,
        )
        ok, reason = dismiss_known_promotional_upsell_only(driver, timeout=0.2)

        self.assertFalse(ok)
        self.assertTrue(reason.startswith("promotion_handler_requires_no_dialog"))
        self.assertFalse(driver.continue_buttons[0].clicked)
        self.assertEqual(driver.close_count, 0)

    def test_promotion_only_guard_reports_absent_overlay_without_clicking(self):
        from reward_popup_guard import dismiss_known_promotional_upsell_only

        driver = LayerDriver(layers=0)
        ok, reason = dismiss_known_promotional_upsell_only(driver, timeout=0.2)

        self.assertTrue(ok)
        self.assertEqual(reason, "no_fullscreen_promotion_overlay")
        self.assertEqual(driver.close_count, 0)


    def test_popup_context_includes_fullscreen_blocker_controls_and_redacts_secrets(self):
        from reward_popup_guard import _popup_context_diagnostics

        class ContextDriver:
            def execute_script(self, script):
                self.script = script
                return {
                    "url": "https://hub.vertigogames.co/progression-program",
                    "viewport": {"width": 1920, "height": 993},
                    "dialogRootCount": 0,
                    "dialogRoots": [],
                    "visibleOverlays": [],
                    "fullscreenBlockers": [{
                        "root": {
                            "tag": "div",
                            "className": "fixed inset-0 z-900 bg-sem-bg-bg-overlay/75",
                            "text": "Blocked account FC8E0BBD0BBC0587",
                            "position": "fixed",
                            "zIndex": "900",
                            "pointerEvents": "auto",
                            "rect": {"x": 0, "y": 0, "width": 1905, "height": 993},
                        },
                        "ancestors": [],
                        "directChildren": [{
                            "tag": "div", "className": "portal-layer", "text": "Loading"
                        }],
                        "descendantControls": [{
                            "tag": "button", "aria": "Close panel",
                            "text": "Close", "className": "close-button"
                        }],
                        "directChildCount": 1,
                        "descendantCount": 2,
                        "text": "Loading user@example.com token=abc123",
                    }],
                }

        driver = ContextDriver()
        result = _popup_context_diagnostics(driver)

        self.assertIn("REWARD_POPUP_CONTEXT_DIAGNOSTICS_V2", driver.script)
        self.assertIn('"fullscreenBlockers"', result)
        self.assertIn("bg-sem-bg-bg-overlay/75", result)
        self.assertIn("Close panel", result)
        self.assertIn("[id-redacted]", result)
        self.assertIn("[email-redacted]", result)
        self.assertIn("[credential-redacted]", result)
        self.assertNotIn("FC8E0BBD0BBC0587", result)
        self.assertNotIn("user@example.com", result)
        self.assertNotIn("abc123", result)

    def test_promotion_only_blocker_reason_includes_fullscreen_dom_context(self):
        from reward_popup_guard import dismiss_known_promotional_upsell_only

        class DiagnosticDriver:
            def execute_script(self, script, *args):
                if "REWARD_POPUP_LAYER_INSPECT_V1" in script:
                    return {
                        "url": "https://hub.vertigogames.co/progression-program",
                        "dialogCount": 0,
                        "fullscreenOverlayCount": 1,
                        "fullscreenOverlayDetails": [{
                            "tag": "div",
                            "className": "fixed inset-0 z-900 backdrop-blur-3xl",
                            "position": "fixed", "zIndex": "900",
                            "pointerEvents": "auto",
                            "rect": {"x": 0, "y": 0, "width": 1905, "height": 993},
                        }],
                    }
                if "REWARD_PROMOTIONAL_UPSELL_CLOSE_CANDIDATE_V1" in script:
                    return {"ok": False, "reason": "promotion_close_not_found", "count": 0}
                if "REWARD_POPUP_CONTEXT_DIAGNOSTICS_V2" in script:
                    return {
                        "url": "https://hub.vertigogames.co/progression-program",
                        "viewport": {"width": 1920, "height": 993},
                        "dialogRootCount": 0,
                        "dialogRoots": [],
                        "visibleOverlays": [],
                        "fullscreenBlockers": [{
                            "root": {
                                "tag": "div", "className": "fixed inset-0 z-900",
                                "text": "Loading", "position": "fixed",
                                "zIndex": "900", "pointerEvents": "auto",
                                "rect": {"x": 0, "y": 0, "width": 1905, "height": 993},
                            },
                            "ancestors": [], "directChildren": [],
                            "descendantControls": [], "directChildCount": 0,
                            "descendantCount": 0, "text": "Loading",
                        }],
                    }
                raise AssertionError("unexpected diagnostic script")

        ok, reason = dismiss_known_promotional_upsell_only(DiagnosticDriver())

        self.assertFalse(ok)
        self.assertIn("promotion_close_not_found", reason)
        self.assertIn("fullscreen_overlay_details=", reason)
        self.assertIn("popup_context=", reason)
        self.assertIn('"fullscreenBlockers"', reason)
        self.assertIn("backdrop-blur-3xl", reason)

if __name__ == "__main__":
    unittest.main(verbosity=2)
