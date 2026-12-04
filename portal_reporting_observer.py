"""Read-only portal observations used exclusively by Email / Copy Report."""

from __future__ import annotations

import re
from typing import Any


_SNOWFLAKE_BALANCE_SCRIPT = r"""
(() => {
  const visible = (element) => {
    if (!element || !element.isConnected) return false;
    const style = window.getComputedStyle(element);
    const rect = element.getBoundingClientRect();
    return style.display !== "none"
      && style.visibility !== "hidden"
      && Number(rect.width) > 0
      && Number(rect.height) > 0;
  };

  // The authenticated Balance popup/header DOM fixture supplied by the owner
  // uses a container carrying the semantic "shadow-balance" class, an
  // img[alt="Snowflake"] icon, and a second direct child span containing the
  // displayed integer. Never derive this value from claim or purchase history.
  const candidates = Array.from(
    document.querySelectorAll('[class~="shadow-balance"]')
  ).filter((container) => (
    visible(container)
    && Array.from(container.querySelectorAll('img[alt="Snowflake"]')).some(visible)
  ));

  if (candidates.length !== 1) {
    return {
      ok: false,
      reason: candidates.length === 0
        ? "snowflake_balance_container_not_found"
        : "snowflake_balance_container_ambiguous",
      candidate_count: candidates.length,
    };
  }

  const container = candidates[0];
  const directSpans = Array.from(container.children)
    .filter((child) => child.tagName === "SPAN");
  if (directSpans.length !== 2) {
    return {
      ok: false,
      reason: "snowflake_balance_dom_shape_unexpected",
      candidate_count: candidates.length,
    };
  }

  const rawValue = String(
    directSpans[1].innerText || directSpans[1].textContent || ""
  ).trim();

  if (!/^\d+$/.test(rawValue)) {
    return {
      ok: false,
      reason: "snowflake_balance_value_not_integer",
      candidate_count: candidates.length,
    };
  }

  return {
    ok: true,
    value: rawValue,
    candidate_count: candidates.length,
    selector: '[class~="shadow-balance"] > span:nth-of-type(2)',
  };
})()
"""


def capture_snowflake_balance(
    driver: Any,
    *,
    observed_at: str,
) -> dict[str, Any]:
    """Read the visible Snowflake wallet count without interacting with the page.

    The DOM must contain exactly one visible semantic balance container with
    the expected icon/value structure. Any missing, ambiguous, malformed, or
    failed observation is returned as unavailable; it is never converted to
    zero and is never inferred from reward claims or purchases.
    """
    timestamp = str(observed_at or "").strip()
    base = {
        "source": "portal_dom_header",
        "observed_at": timestamp,
        "selector": '[class~="shadow-balance"] > span:nth-of-type(2)',
    }
    try:
        raw = driver.execute_script(_SNOWFLAKE_BALANCE_SCRIPT)
    except Exception as exc:
        return {
            **base,
            "status": "unavailable",
            "value": None,
            "reason": f"dom_read_failed:{type(exc).__name__}",
        }

    if not isinstance(raw, dict) or raw.get("ok") is not True:
        reason = raw.get("reason") if isinstance(raw, dict) else "invalid_dom_read_result"
        return {
            **base,
            "status": "unavailable",
            "value": None,
            "reason": str(reason or "snowflake_balance_unavailable")[:120],
        }

    value = raw.get("value")
    if isinstance(value, bool):
        parsed = None
    elif isinstance(value, int):
        parsed = value if value >= 0 else None
    elif isinstance(value, str) and re.fullmatch(r"\d+", value.strip()):
        parsed = int(value.strip())
    else:
        parsed = None

    if parsed is None or not timestamp:
        return {
            **base,
            "status": "unavailable",
            "value": None,
            "reason": "snowflake_balance_value_or_timestamp_invalid",
        }

    return {
        **base,
        "status": "observed",
        "value": parsed,
        "candidate_count": 1,
    }
