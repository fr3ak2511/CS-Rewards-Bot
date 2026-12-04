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
  const numericText = (element) => {
    const text = String(element?.innerText || element?.textContent || "").trim();
    return /^\d+$/.test(text) ? text : null;
  };

  // The persistent profile header fixture supplied by the owner shows the
  // Snowflake image immediately followed by a numeric sibling span:
  // <img alt="Snowflake" class="size-6" ...><span class="pe-1.5 ...">1</span>
  // Restrict the match to the upper-right profile rail so a Market price or
  // other Snowflake icon lower in the Store cannot be mistaken for the wallet.
  const headerPairs = Array.from(
    document.querySelectorAll('img[alt="Snowflake"].size-6')
  ).map((image) => {
    const valueElement = image.nextElementSibling;
    const rect = image.getBoundingClientRect();
    const value = (
      valueElement
      && valueElement.tagName === "SPAN"
      && valueElement.classList.contains("pe-1.5")
      && visible(valueElement)
    ) ? numericText(valueElement) : null;
    const inProfileRail = (
      rect.right >= window.innerWidth * 0.65
      && rect.top >= -20
      && rect.top <= Math.min(window.innerHeight * 0.5, 450)
    );
    return { image, valueElement, value, inProfileRail };
  }).filter((candidate) => (
    visible(candidate.image)
    && candidate.value !== null
    && candidate.inProfileRail
  ));

  if (headerPairs.length === 1) {
    return {
      ok: true,
      value: headerPairs[0].value,
      candidate_count: 1,
      selector: 'img[alt="Snowflake"].size-6 + span.pe-1.5 (upper-right profile rail)',
      source_area: "persistent_profile_header",
    };
  }
  if (headerPairs.length > 1) {
    return {
      ok: false,
      reason: "snowflake_header_counter_ambiguous",
      candidate_count: headerPairs.length,
    };
  }

  // Compatibility fallback for the explicit Balance popup DOM previously
  // captured. The fallback is also read-only and must be unique.
  const popupContainers = Array.from(
    document.querySelectorAll('[class~="shadow-balance"]')
  ).filter((container) => (
    visible(container)
    && Array.from(container.querySelectorAll('img[alt="Snowflake"]')).some(visible)
  ));

  if (popupContainers.length !== 1) {
    return {
      ok: false,
      reason: popupContainers.length === 0
        ? "snowflake_profile_counter_not_found"
        : "snowflake_balance_container_ambiguous",
      candidate_count: popupContainers.length,
    };
  }

  const directSpans = Array.from(popupContainers[0].children)
    .filter((child) => child.tagName === "SPAN");
  if (directSpans.length !== 2) {
    return {
      ok: false,
      reason: "snowflake_balance_dom_shape_unexpected",
      candidate_count: 1,
    };
  }

  const popupValue = numericText(directSpans[1]);
  if (popupValue === null) {
    return {
      ok: false,
      reason: "snowflake_balance_value_not_integer",
      candidate_count: 1,
    };
  }

  return {
    ok: true,
    value: popupValue,
    candidate_count: 1,
    selector: '[class~="shadow-balance"] > span:nth-of-type(2)',
    source_area: "balance_popup",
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
        "selector": 'img[alt="Snowflake"].size-6 + span.pe-1.5 (upper-right profile rail)',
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
