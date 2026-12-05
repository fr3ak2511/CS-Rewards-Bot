import unittest
import json
import os
import shutil
import subprocess

from portal_reporting_observer import (
    capture_snowflake_balance,
    capture_temporary_event_context,
    _SNOWFLAKE_BALANCE_SCRIPT,
    _EVENT_CONTEXT_SCRIPT,
)


class FakeDriver:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.scripts = []

    def execute_script(self, script):
        self.scripts.append(script)
        if self.error:
            raise self.error
        return self.result


class SnowflakePortalReportingObserverTests(unittest.TestCase):
    def test_reads_exact_visible_portal_balance_without_calculation(self):
        driver = FakeDriver({"ok": True, "value": "1", "candidate_count": 1})
        result = capture_snowflake_balance(
            driver, observed_at="2026-12-04T20:34:00+05:30"
        )

        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["value"], 1)
        self.assertEqual(result["source"], "portal_dom_header")
        self.assertEqual(result["observed_at"], "2026-12-04T20:34:00+05:30")
        self.assertEqual(len(driver.scripts), 1)

    def test_zero_is_a_valid_direct_portal_balance(self):
        driver = FakeDriver({"ok": True, "value": "0", "candidate_count": 1})
        result = capture_snowflake_balance(
            driver, observed_at="2026-12-04T20:35:00+05:30"
        )

        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["value"], 0)

    def test_ambiguous_or_missing_balance_is_unavailable_not_zero(self):
        for response in (
            {"ok": False, "reason": "snowflake_balance_container_ambiguous", "candidate_count": 2},
            {"ok": False, "reason": "snowflake_balance_container_not_found", "candidate_count": 0},
            {"ok": False, "reason": "snowflake_balance_value_not_integer", "candidate_count": 1},
        ):
            with self.subTest(response=response):
                result = capture_snowflake_balance(
                    FakeDriver(response), observed_at="2026-12-04T20:36:00+05:30"
                )
                self.assertEqual(result["status"], "unavailable")
                self.assertIsNone(result["value"])

    def test_invalid_value_or_missing_timestamp_is_unavailable(self):
        for value, observed_at in ((-1, "2026-12-04T20:37:00+05:30"), (True, "2026-12-04T20:37:00+05:30"), ("1.5", "2026-12-04T20:37:00+05:30"), ("1", "")):
            with self.subTest(value=value, observed_at=observed_at):
                result = capture_snowflake_balance(
                    FakeDriver({"ok": True, "value": value}),
                    observed_at=observed_at,
                )
                self.assertEqual(result["status"], "unavailable")
                self.assertIsNone(result["value"])

    def test_driver_exception_is_suppressed_as_unavailable(self):
        result = capture_snowflake_balance(
            FakeDriver(error=RuntimeError("browser unavailable")),
            observed_at="2026-12-04T20:38:00+05:30",
        )
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["reason"], "dom_read_failed:RuntimeError")
        self.assertIsNone(result["value"])

    def test_script_is_read_only_and_uses_the_observed_balance_container(self):
        self.assertIn('img[alt="Snowflake"].size-6', _SNOWFLAKE_BALANCE_SCRIPT)
        self.assertIn("image.nextElementSibling", _SNOWFLAKE_BALANCE_SCRIPT)
        self.assertIn('classList.contains("pe-1.5")', _SNOWFLAKE_BALANCE_SCRIPT)
        self.assertIn("rect.right >= window.innerWidth * 0.65", _SNOWFLAKE_BALANCE_SCRIPT)
        self.assertIn('[class~="shadow-balance"]', _SNOWFLAKE_BALANCE_SCRIPT)
        self.assertIn('directSpans[1]', _SNOWFLAKE_BALANCE_SCRIPT)
        for forbidden in (".click(", "location.assign", "window.location", "fetch(", "XMLHttpRequest"):
            self.assertNotIn(forbidden, _SNOWFLAKE_BALANCE_SCRIPT)


class TemporaryEventContextObserverTests(unittest.TestCase):
    def test_detects_year_bearing_temporary_event_navigation_without_hardcoded_name(self):
        driver = FakeDriver({
            "ok": True,
            "event_name": "New Year 2027",
            "event_id": "new-year-2027",
            "event_path": "/new-year-2027",
            "time_remaining": "32d 5h",
            "candidate_count": 1,
        })
        result = capture_temporary_event_context(
            driver, observed_at="2026-12-04T21:45:00+05:30"
        )

        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["event_name"], "New Year 2027")
        self.assertEqual(result["event_id"], "new-year-2027")
        self.assertEqual(result["time_remaining"], "32d 5h")
        self.assertEqual(result["source"], "portal_dom_navigation")
        self.assertEqual(len(driver.scripts), 1)

    def test_missing_or_ambiguous_event_context_is_unavailable(self):
        for response in (
            {"ok": False, "reason": "temporary_event_navigation_not_found"},
            {"ok": False, "reason": "temporary_event_navigation_ambiguous"},
        ):
            with self.subTest(response=response):
                result = capture_temporary_event_context(
                    FakeDriver(response),
                    observed_at="2026-12-04T21:46:00+05:30",
                )
                self.assertEqual(result["status"], "unavailable")
                self.assertNotIn("event_name", result)

    def test_event_context_requires_a_timestamp_and_identity(self):
        result = capture_temporary_event_context(
            FakeDriver({"ok": True, "event_name": "", "event_id": ""}),
            observed_at="2026-12-04T21:47:00+05:30",
        )
        self.assertEqual(result["status"], "unavailable")

        missing_time = capture_temporary_event_context(
            FakeDriver({"ok": True, "event_name": "New Year 2027", "event_id": "new-year-2027"}),
            observed_at="",
        )
        self.assertEqual(missing_time["status"], "unavailable")

    def test_event_context_script_is_read_only_and_uses_dynamic_navigation_signals(self):
        self.assertIn('document.querySelectorAll("a[href]")', _EVENT_CONTEXT_SCRIPT)
        self.assertIn(r"/\b20\d{2}\b/", _EVENT_CONTEXT_SCRIPT)
        self.assertIn("rect.left < window.innerWidth * 0.35", _EVENT_CONTEXT_SCRIPT)
        for forbidden in (".click(", "location.assign", "window.location", "fetch(", "XMLHttpRequest"):
            self.assertNotIn(forbidden, _EVENT_CONTEXT_SCRIPT)


    def test_reads_comma_formatted_balance(self):
        driver = FakeDriver({"ok": True, "value": "1,250", "candidate_count": 1})
        result = capture_snowflake_balance(
            driver, observed_at="2026-12-05T08:00:00+05:30"
        )
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["value"], 1250)


class BrowserScriptExecutionTests(unittest.TestCase):
    def test_scripts_return_structured_results_when_executed_like_selenium(self):
        if not shutil.which("node"):
            self.skipTest("Node.js is not installed")

        harness = r"""
const [snowflakeScript, eventScript] = JSON.parse(process.env.OBSERVER_SCRIPTS);
const visibleRect = {left: 10, right: 1350, top: 150, bottom: 180, width: 24, height: 24};
const makeVisible = (rect = visibleRect) => ({
  isConnected: true,
  getBoundingClientRect: () => rect,
});
const balanceSpan = {
  ...makeVisible(),
  tagName: "SPAN",
  classList: {contains: (name) => name === "pe-1.5"},
  innerText: "1,250",
  textContent: "1,250",
};
const snowflakeImage = {
  ...makeVisible(),
  nextElementSibling: balanceSpan,
};
const eventLink = {
  ...makeVisible({left: 12, right: 160, top: 180, bottom: 220, width: 148, height: 40}),
  innerText: "New Year 2027",
  textContent: "New Year 2027",
  href: "https://hub.vertigogames.co/new-year-2027",
  parentElement: {innerText: "New Year 2027 32d 5h"},
};
global.window = {
  innerWidth: 1365,
  innerHeight: 768,
  getComputedStyle: () => ({display: "block", visibility: "visible"}),
};
global.document = {
  location: {href: "https://hub.vertigogames.co/store"},
  querySelectorAll: (selector) => {
    if (selector === 'img[alt="Snowflake"].size-6') return [snowflakeImage];
    if (selector === '[class~="shadow-balance"]') return [];
    if (selector === "a[href]") return [eventLink];
    return [];
  },
};
const snowflake = new Function(snowflakeScript)();
const eventContext = new Function(eventScript)();
if (!snowflake || snowflake.ok !== true || snowflake.value !== "1250") {
  throw new Error("Snowflake observer did not return the expected value: " + JSON.stringify(snowflake));
}
if (!eventContext || eventContext.ok !== true || eventContext.event_name !== "New Year 2027") {
  throw new Error("Event observer did not return the expected context: " + JSON.stringify(eventContext));
}
process.stdout.write("observer scripts returned valid structured results");
"""
        payload = json.dumps([_SNOWFLAKE_BALANCE_SCRIPT, _EVENT_CONTEXT_SCRIPT])
        result = subprocess.run(
            ["node", "-e", harness],
            env={**os.environ, "OBSERVER_SCRIPTS": payload},
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr or result.stdout)
        self.assertIn("valid structured results", result.stdout)


if __name__ == "__main__":
    unittest.main()
