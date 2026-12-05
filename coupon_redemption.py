"""One-time, manually dispatched CS Hub coupon redemption."""
from __future__ import annotations
import csv
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

REDEEM_URL = "https://hub.vertigogames.co/redeem-coupon"
# A small second observation window; this is a bounded safety net, not an assumed toast lifetime.
POST_DISMISSAL_RESPONSE_SECONDS = 3.0
LEDGER_FILENAME = "coupon_redemption_ledger.json"
STATE_BRANCH = "runtime-state"
SCHEMA_VERSION = 1
# Emitted only by a live DOM check of the portal's exact success dialog on /redeem-coupon.
_REWARD_SUCCESS_DIALOG_MARKER = "portal_reward_success_dialog_v1"

# IN_PROGRESS is non-retryable: a runner can stop after the portal click.
NO_RESUBMIT_STATUSES = {
    "REDEEMED", "ALREADY_REDEEMED", "REJECTED", "VERIFY_REQUIRED", "IN_PROGRESS"
}

# In a full-roster run, proceed only after an explicit duplicate or success.
# Any other result is a stop signal: inspect it before touching another account.
_FULL_ROSTER_CONTINUE_STATUSES = frozenset({
    "ALREADY_REDEEMED", "REDEEMED",
    "SKIPPED_ALREADY_REDEEMED", "SKIPPED_REDEEMED",
})
_SUCCESS_PATTERNS = (
    r"\bsuccessfully\s+redeem(?:ed|ing)\b",
    r"\b(?:coupon|code)\s+redeemed\s+successfully\b",
    r"\b(?:coupon|code)\s+(?:has\s+been\s+)?redeemed\b",
    r"\bredemption\s+successful\b",
    r"\b(?:reward|item)\s+(?:has\s+been\s+)?(?:added|received|granted)\b",
    r"\byou\s+(?:have\s+)?received\b",
)
_ALREADY_PATTERNS = (
    r"\balready\s+(?:been\s+)?(?:redeemed|used|claimed)\b",
    r"\b(?:code|coupon)\s+(?:was\s+)?already\s+(?:used|redeemed)\b",
)
_REJECTED_PATTERNS = (
    r"\binvalid\s+(?:code|coupon)\b",
    r"\b(?:code|coupon)\s+(?:is\s+)?invalid\b",
    r"\b(?:code|coupon)\s+(?:is\s+)?expired\b",
    r"\b(?:code|coupon)\s+is\s+not\s+valid\b",
    r"\bcode\s+not\s+found\b",
    r"\bnot\s+a\s+valid\s+(?:code|coupon)\b",
    r"\bcannot\s+be\s+redeemed\b",
)

def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def normalize_coupon_code(value: str) -> str:
    code = str(value or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{4,64}", code):
        raise ValueError("Coupon code must be 4–64 characters and contain only letters, numbers, hyphens or underscores.")
    return code

def account_key(player_id: str) -> str:
    """Use the same Player ID already stored by the existing claim history."""
    return str(player_id or "").strip().upper()

def masked_identifier(value: str) -> str:
    clean = re.sub(r"\s+", "", str(value or ""))
    return f"••••{clean[-4:]}" if len(clean) >= 4 else "••••"

def classify_portal_response(response_text: str) -> str:
    """Only explicit portal language is classified; ambiguous outcomes stay unconfirmed."""
    text = " ".join(str(response_text or "").split()).casefold()
    if not text:
        return "VERIFY_REQUIRED"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _ALREADY_PATTERNS):
        return "ALREADY_REDEEMED"
    if _REWARD_SUCCESS_DIALOG_MARKER in text:
        return "REDEEMED"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _SUCCESS_PATTERNS):
        return "REDEEMED"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _REJECTED_PATTERNS):
        return "REJECTED"
    return "VERIFY_REQUIRED"

def load_configured_player_ids(players_csv: str | Path) -> list[str]:
    with Path(players_csv).open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if "player_id" not in (reader.fieldnames or []):
            raise ValueError("players.csv must contain a player_id column.")
        player_ids = [str(row.get("player_id") or "").strip() for row in reader]
    player_ids = [pid for pid in player_ids if pid]
    if not player_ids:
        raise ValueError("players.csv contains no configured Player IDs.")
    if len(player_ids) != len(set(player_ids)):
        raise ValueError("players.csv contains duplicate Player IDs; refusing execution.")
    return player_ids

def select_full_roster_order(player_ids: list[str], *, scope: str) -> list[str]:
    """Move only the known blocked account to the end of full-roster batches."""
    requested = list(player_ids)
    if str(scope or "").strip().casefold() != "full_roster":
        return requested
    deferred_player_id = "8FC80EF0CC5B9D39"
    if deferred_player_id not in requested:
        return requested
    return [player_id for player_id in requested if player_id != deferred_player_id] + [deferred_player_id]


def select_player_ids(scope: str, player_id: str, configured_ids: list[str]) -> list[str]:
    scope = str(scope or "").strip().casefold()
    if scope == "full_roster":
        if str(player_id or "").strip():
            raise ValueError("Do not supply player_id when scope is full_roster.")
        return list(configured_ids)
    if scope == "single_account":
        selected = str(player_id or "").strip()
        if not selected:
            raise ValueError("A Player ID is required for single_account scope.")
        if selected not in configured_ids:
            raise ValueError("The supplied Player ID is not present in players.csv.")
        return [selected]
    raise ValueError("Scope must be single_account or full_roster.")

def load_ledger(state_dir: str | Path) -> dict[str, Any]:
    path = Path(state_dir) / LEDGER_FILENAME
    if not path.is_file():
        raise RuntimeError(f"Persistent coupon ledger is missing: {path}")
    with path.open("r", encoding="utf-8") as handle:
        ledger = json.load(handle)
    if not isinstance(ledger, dict) or ledger.get("schema_version") != SCHEMA_VERSION:
        raise RuntimeError("Persistent coupon ledger has an unsupported schema; refusing execution.")
    if not isinstance(ledger.get("coupons"), dict):
        raise RuntimeError("Persistent coupon ledger is malformed; refusing execution.")
    return ledger

def persist_ledger(ledger: dict[str, Any], state_dir: str | Path) -> None:
    """Commit and push the ledger; this must succeed before the Redeem click."""
    root = Path(state_dir).resolve()
    path = root / LEDGER_FILENAME
    if not path.is_file():
        raise RuntimeError("Coupon state checkout is missing the tracked ledger file.")
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(ledger, handle, indent=2, sort_keys=True)
        handle.write("\n")
    temp.replace(path)

    def git(*args: str) -> str:
        result = subprocess.run(
            ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
        )
        return result.stdout.strip()

    branch = git("rev-parse", "--abbrev-ref", "HEAD")
    if branch != STATE_BRANCH:
        raise RuntimeError(f"Coupon state checkout is on {branch!r}, expected {STATE_BRANCH!r}.")
    git("config", "user.name", "github-actions[bot]")
    git("config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    git("add", "--", LEDGER_FILENAME)
    if not git("status", "--porcelain", "--", LEDGER_FILENAME):
        return
    git("commit", "-m", "bot: record coupon redemption state [skip ci]")
    # Normal fast-forward only; never force-push over another writer.
    git("push", "origin", f"HEAD:refs/heads/{STATE_BRANCH}")

def _redact_sensitive_text(value: str, coupon_code: str, player_id: str) -> str:
    text = " ".join(str(value or "").split())
    replacements = (
        (coupon_code, f"••••{coupon_code[-4:]}"),
        (player_id, "[account]"),
    )
    for secret, replacement in replacements:
        if secret:
            text = re.sub(re.escape(secret), replacement, text, flags=re.IGNORECASE)
    return text[:240]


def _get_coupon_record(ledger: dict[str, Any], coupon_key: str) -> dict[str, Any]:
    return ledger["coupons"].setdefault(coupon_key, {"accounts": {}})

def _capture_evidence_screenshot(
    driver: Any, player_id: str, evidence_dir: str | Path = "coupon_evidence",
) -> tuple[str, str]:
    """Save the post-click browser view without allowing capture failure to alter redemption state."""
    clean_id = re.sub(r"[^A-Za-z0-9]", "", str(player_id or ""))
    suffix = clean_id[-6:] if clean_id else "unknown"
    directory = Path(evidence_dir)
    screenshot_path = directory / f"account_{suffix}.png"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        saved = bool(driver.save_screenshot(str(screenshot_path)))
        if not saved or not screenshot_path.is_file() or screenshot_path.stat().st_size == 0:
            return "", "screenshot_not_saved"
        return screenshot_path.as_posix(), ""
    except Exception as exc:
        return "", f"screenshot_capture_failed:{type(exc).__name__}"


def _record_account(
    ledger: dict[str, Any], coupon_key: str, coupon_code: str, player_id: str,
    status: str, *, reason: str = "", response_text: str = "",
    evidence_screenshot: str = "", evidence_capture_error: str = "",
    popup_guard_results: dict[str, str] | None = None,
) -> None:
    coupon = _get_coupon_record(ledger, coupon_key)
    coupon.setdefault("coupon_hint", f"••••{coupon_code[-4:]}")
    coupon.setdefault("created_at_utc", _utc_now())
    accounts = coupon.setdefault("accounts", {})
    key = account_key(player_id)
    previous = accounts.get(key, {})
    item = {
        "status": status,
        "updated_at_utc": _utc_now(),
    }
    if status in {"IN_PROGRESS", "REDEEMED", "ALREADY_REDEEMED", "REJECTED", "VERIFY_REQUIRED"}:
        item["submission_started_at_utc"] = previous.get("submission_started_at_utc") or _utc_now()
    if reason:
        item["reason"] = str(reason)[:180]
    if response_text:
        item["response_excerpt"] = _redact_sensitive_text(response_text, coupon_code, player_id)
    if evidence_screenshot:
        item["evidence_screenshot"] = str(evidence_screenshot)[:240]
    if evidence_capture_error:
        item["evidence_capture_error"] = str(evidence_capture_error)[:120]
    if popup_guard_results is not None:
        item["popup_guard_results"] = {
            str(stage)[:40]: str(result)[:220]
            for stage, result in popup_guard_results.items()
        }
    accounts[key] = item

def _run_coupon_popup_guard(
    driver: Any, popup_guard_func: Callable[[Any], Any], stage: str,
) -> str:
    """Run the exact shared main-script popup guard; return a bounded diagnostic on failure."""
    if not callable(popup_guard_func):
        return f"{stage}:popup_guard_unavailable"
    try:
        popup_guard_func(driver)
        return ""
    except Exception as exc:
        detail = " ".join(str(exc).split())[:180]
        suffix = f":{detail}" if detail else ""
        return f"{stage}:{type(exc).__name__}{suffix}"[:240]


def _visible_elements(driver: Any, xpath: str) -> list[Any]:
    try:
        elements = driver.find_elements("xpath", xpath)
    except Exception:
        return []
    found = []
    for element in elements:
        try:
            if element.is_displayed() and element.is_enabled():
                found.append(element)
        except Exception:
            pass
    return found

_REWARD_SUCCESS_DIALOG_CAPTURE_JS = r"""
const rewardSuccessDialogs = (() => {
    const norm = value => String(value || '').replace(/\s+/g, ' ').trim().toLowerCase();
    const visible = element => {
        if (!element || !element.isConnected) return false;
        const rect = element.getBoundingClientRect();
        const style = window.getComputedStyle(element);
        return !!(element.getClientRects().length && rect.width > 0 && rect.height > 0
            && style.display !== 'none' && style.visibility !== 'hidden'
            && style.visibility !== 'collapse' && Number(style.opacity || '1') > 0
            && style.pointerEvents !== 'none');
    };
    const pathname = String(location.pathname || '').replace(/\/+$/, '');
    if (pathname !== '/redeem-coupon') return [];

    const isExplicitClose = button => {
        const text = norm(button.innerText || button.textContent);
        const aria = norm(button.getAttribute('aria-label'));
        const title = norm(button.getAttribute('title'));
        const testid = norm(button.getAttribute('data-testid'));
        const variant = norm(button.getAttribute('data-variant'));
        const classes = String(button.className || '').toLowerCase();
        const action = [text, aria, title, testid, variant].join(' ');
        if (/\b(buy|purchase|claim|confirm|accept|redeem|subscribe|pay|submit|yes)\b/i.test(action))
            return false;
        return testid === 'close' || variant === 'close'
            || ['close', 'close dialog', 'dismiss'].includes(aria)
            || ['close', 'dismiss'].includes(title)
            || ['x', '×', 'close', 'dismiss'].includes(text)
            || classes.includes('button-close') || classes.includes('modal-close')
            || classes.includes('dialog-close');
    };

    const roots = Array.from(document.querySelectorAll(
        '[role="dialog"],[aria-modal="true"],dialog,[class*="modal"],[class*="Modal"]'
    )).filter(visible);
    const signatures = [];
    for (const dialog of roots) {
        const rawText = String(dialog.innerText || dialog.textContent || '');
        const dialogText = norm(rawText);
        const lines = rawText.split(/\r?\n/).map(norm).filter(Boolean);
        const hasExactTitle = lines[0] === 'your rewards!'
            || Array.from(dialog.querySelectorAll('h1,h2,h3,[role="heading"]'))
                .some(heading => visible(heading)
                    && norm(heading.innerText || heading.textContent) === 'your rewards!');
        if (!hasExactTitle) continue;
        if (/\b(coupon was already used|already redeemed|invalid coupon|expired coupon|exclusive discount activated|purchase or lose it)\b/i.test(dialogText))
            continue;

        const controls = Array.from(dialog.querySelectorAll('button,[role="button"]'))
            .filter(button => visible(button) && !button.disabled
                && button.getAttribute('aria-disabled') !== 'true');
        const continueControls = controls.filter(button =>
            norm(button.innerText || button.textContent) === 'continue');
        const closeControls = controls.filter(isExplicitClose);
        const nonCloseControls = controls.filter(button => !isExplicitClose(button));
        if (continueControls.length !== 1 || nonCloseControls.length !== 1
            || nonCloseControls[0] !== continueControls[0] || closeControls.length < 1)
            continue;

        const dialogRect = dialog.getBoundingClientRect();
        const hasTopRightClose = closeControls.some(button => {
            const rect = button.getBoundingClientRect();
            const cx = rect.left + rect.width / 2;
            const cy = rect.top + rect.height / 2;
            const inTopRight = cx >= dialogRect.right - Math.max(48, Math.min(112, dialogRect.width * 0.18))
                && cx <= dialogRect.right + 12
                && cy >= dialogRect.top - 8
                && cy <= dialogRect.top + Math.max(64, Math.min(112, dialogRect.height * 0.18));
            if (!inTopRight) return false;
            const hit = document.elementFromPoint(cx, cy);
            return !!(hit && (hit === button || button.contains(hit)));
        });
        if (!hasTopRightClose) continue;
        signatures.push('portal_reward_success_dialog_v1');
    }
    return signatures;
})();
"""

def _read_portal_snapshot(driver: Any) -> dict[str, Any]:
    script = r"""/* COUPON_PORTAL_SNAPSHOT_V2 */
        const body = document.body ? (document.body.innerText || '') : '';
        const selectors = [
          '[role="alert"]', '[role="status"]', '[aria-live]:not([aria-live="off"])',
          '.toast', '.notification', '.alert', '.swal2-popup'
        ];
        const messages = [];
        for (const selector of selectors) {
          for (const node of document.querySelectorAll(selector)) {
            const style = window.getComputedStyle(node);
            const rect = node.getBoundingClientRect();
            if (style.display === 'none' || style.visibility === 'hidden' ||
                rect.width <= 0 || rect.height <= 0) continue;
            const value = (node.innerText || node.textContent || '').trim();
            if (value && !messages.includes(value)) messages.push(value);
          }
        }
    """ + _REWARD_SUCCESS_DIALOG_CAPTURE_JS + r"""
        return {body, messages, reward_success_dialogs: rewardSuccessDialogs};
    """
    try:
        snapshot = driver.execute_script(script)
    except Exception:
        return {"body": "", "messages": "", "reward_success_dialogs": []}
    if not isinstance(snapshot, dict):
        return {"body": "", "messages": "", "reward_success_dialogs": []}
    raw = snapshot.get("messages")
    messages = "\n".join(str(x) for x in raw if x) if isinstance(raw, list) else str(raw or "")
    dialogs = snapshot.get("reward_success_dialogs")
    reward_success_dialogs = [str(x) for x in dialogs if x] if isinstance(dialogs, list) else []
    return {
        "body": str(snapshot.get("body") or ""),
        "messages": messages,
        "reward_success_dialogs": reward_success_dialogs,
    }


def _response_text(before: dict[str, Any], after: dict[str, Any]) -> str:
    before_dialogs = before.get("reward_success_dialogs") or []
    after_dialogs = after.get("reward_success_dialogs") or []
    if not isinstance(before_dialogs, list):
        before_dialogs = []
    if not isinstance(after_dialogs, list):
        after_dialogs = []

    old_messages = {line.strip() for line in (before.get("messages") or "").splitlines() if line.strip()}
    new_messages = [
        line.strip() for line in (after.get("messages") or "").splitlines()
        if line.strip() and line.strip() not in old_messages
    ]
    new_message_text = "\n".join(new_messages)
    new_message_status = classify_portal_response(new_message_text) if new_message_text else "VERIFY_REQUIRED"

    # Explicit duplicate/rejection feedback must outrank a success-shaped
    # modal if both are newly observed in the same browser snapshot.
    if new_message_status in {"ALREADY_REDEEMED", "REJECTED"}:
        return new_message_text

    if after_dialogs.count(_REWARD_SUCCESS_DIALOG_MARKER) > before_dialogs.count(_REWARD_SUCCESS_DIALOG_MARKER):
        return f"Your rewards! Continue [{_REWARD_SUCCESS_DIALOG_MARKER}]"

    if new_message_status != "VERIFY_REQUIRED":
        return new_message_text

    old, new = before.get("body") or "", after.get("body") or ""
    if new and new != old:
        if old and new.startswith(old):
            delta = new[len(old):].strip()
            if delta:
                return delta
        # If the page was re-rendered/reflowed rather than appended, do not
        # re-attribute an explicit pre-click notice from the full body text.
        baseline_text = "\n".join((old, before.get("messages") or ""))
        if classify_portal_response(baseline_text) != "VERIFY_REQUIRED":
            return ""
        old_lines = {line.strip() for line in old.splitlines() if line.strip()}
        added_lines = [
            line.strip() for line in new.splitlines()
            if line.strip() and line.strip() not in old_lines
        ]
        return "\n".join(added_lines)
    if new_messages:
        return new_message_text
    return ""


def _wait_for_response(driver: Any, before: dict[str, str], seconds: float = 12.0) -> str:
    """Prefer an explicit portal outcome; ignore transient page text until timeout."""
    deadline = time.monotonic() + seconds
    latest = {"body": "", "messages": ""}
    best_candidate = ""
    while time.monotonic() < deadline:
        latest = _read_portal_snapshot(driver)
        response = _response_text(before, latest)
        if response:
            best_candidate = response
            # Generic page text such as "Your rewards! Continue" is not a
            # redemption result. Keep observing so a delayed toast can arrive.
            if classify_portal_response(response) != "VERIFY_REQUIRED":
                return response
        time.sleep(0.5)
    return best_candidate or _response_text(before, latest)


def _observe_post_dismissal_response(
    driver: Any, before: dict[str, str], current_status: str, popup_guard_error: str,
) -> tuple[str, str]:
    """Promote an ambiguous result only from explicit feedback after a successful guard."""
    if current_status != "VERIFY_REQUIRED" or popup_guard_error:
        return current_status, ""
    try:
        response = _wait_for_response(
            driver, before, seconds=POST_DISMISSAL_RESPONSE_SECONDS
        )
    except Exception:
        # A diagnostic read must never turn an uncertain submission into a retry.
        return current_status, ""
    observed_status = classify_portal_response(response)
    if observed_status in {"ALREADY_REDEEMED", "REDEEMED", "REJECTED"}:
        return observed_status, response
    return current_status, ""


def _wait_for_coupon_form(driver: Any, input_xpath: str, button_xpath: str, seconds: float = 15.0) -> tuple[list[Any], list[Any]]:
    deadline = time.monotonic() + seconds
    inputs, buttons = [], []
    while time.monotonic() < deadline:
        inputs = _visible_elements(driver, input_xpath)
        buttons = _visible_elements(driver, button_xpath)
        if inputs and buttons:
            return inputs, buttons
        time.sleep(0.5)
    return inputs, buttons

def _wait_for_click_target(driver: Any, element: Any, seconds: float = 8.0) -> dict[str, Any] | None:
    """Wait until the button's center is unobstructed; never bypass overlays."""
    deadline = time.monotonic() + max(0.0, seconds)
    last_state: dict[str, Any] | None = None
    while True:
        try:
            state = driver.execute_script(r"""
                const el = arguments[0];
                if (!el || !el.isConnected) return {ready:false, reason:'element_detached'};
                try { el.scrollIntoView({block:'center', inline:'center', behavior:'instant'}); } catch (_) {}
                const rect = el.getBoundingClientRect();
                if (rect.width <= 0 || rect.height <= 0) return {ready:false, reason:'not_visible'};
                const x = Math.min(window.innerWidth - 1, Math.max(0, rect.left + rect.width / 2));
                const y = Math.min(window.innerHeight - 1, Math.max(0, rect.top + rect.height / 2));
                const top = document.elementFromPoint(x, y);
                if (!top) return {ready:false, reason:'no_element_at_click_point'};
                const style = window.getComputedStyle(el);
                if (style.pointerEvents === 'none') return {ready:false, reason:'button_pointer_events_none'};
                if (el.disabled || el.getAttribute('aria-disabled') === 'true') {
                    return {ready:false, reason:'button_disabled'};
                }
                if (top === el || el.contains(top)) return {ready:true};
                const blockerStyle = window.getComputedStyle(top);
                const text = String(top.innerText || top.textContent || '').replace(/\s+/g, ' ').trim();
                return {
                    ready:false,
                    reason:'click_point_obscured',
                    blocker:{
                        tag:String(top.tagName || '').toLowerCase(),
                        id:String(top.id || '').slice(0,80),
                        class_name:String(typeof top.className === 'string' ? top.className : '').slice(0,120),
                        role:String(top.getAttribute('role') || '').slice(0,40),
                        aria_label:String(top.getAttribute('aria-label') || '').slice(0,100),
                        text:text.slice(0,120),
                        pointer_events:String(blockerStyle.pointerEvents || '')
                    }
                };
            """, element)
            if isinstance(state, dict):
                last_state = state
                if state.get("ready"):
                    return None
        except Exception as exc:
            last_state = {"ready": False, "reason": f"preflight_error:{type(exc).__name__}"}
        if time.monotonic() >= deadline:
            return last_state or {"ready": False, "reason": "preflight_no_result"}
        time.sleep(0.25)



def _final_click_preflight_and_snapshot(
    driver: Any, input_xpath: str, button_xpath: str, coupon_code: str,
) -> tuple[Any | None, dict[str, Any]]:
    """Reacquire and validate the exact live form immediately before the only click.

    The caller must first persist IN_PROGRESS. A failed gate is a definite
    no-click outcome and must remain distinguishable from a click exception.
    """
    try:
        inputs = _visible_elements(driver, input_xpath)
        buttons = _visible_elements(driver, button_xpath)
    except Exception as exc:
        return None, {"ready": False, "reason": f"fresh_form_lookup_failed:{type(exc).__name__}"}
    if len(inputs) != 1 or len(buttons) != 1:
        return None, {
            "ready": False,
            "reason": f"fresh_form_missing_or_ambiguous:inputs={len(inputs)}:buttons={len(buttons)}",
        }

    fresh_input, fresh_button = inputs[0], buttons[0]
    try:
        entered = str(fresh_input.get_attribute("value") or "").strip().upper()
    except Exception as exc:
        return None, {"ready": False, "reason": f"fresh_coupon_value_read_failed:{type(exc).__name__}"}
    if entered != coupon_code:
        return None, {"ready": False, "reason": "coupon_input_changed_before_click"}

    try:
        state = driver.execute_script(r"""
            /* COUPON_FINAL_CLICK_PREFLIGHT_V1 */
            const el = arguments[0];
            const fail = (reason, extra = {}) => ({ready: false, reason, ...extra});
            if (!el || !el.isConnected) return fail('element_detached');
            try {
                el.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'});
            } catch (_) {
                return fail('scroll_into_view_failed');
            }
            const style = window.getComputedStyle(el);
            const rect = el.getBoundingClientRect();
            if (!el.getClientRects().length || rect.width <= 0 || rect.height <= 0) {
                return fail('not_visible');
            }
            if (style.display === 'none' || style.visibility === 'hidden' ||
                style.visibility === 'collapse' || Number(style.opacity || '1') <= 0) {
                return fail('button_not_visibly_rendered');
            }
            if (style.pointerEvents === 'none') return fail('button_pointer_events_none');
            if (el.disabled || el.getAttribute('aria-disabled') === 'true') {
                return fail('button_disabled');
            }
            const buttonText = String(el.innerText || el.textContent || '')
                .replace(/\s+/g, ' ').trim();
            if (buttonText !== 'Redeem') return fail('button_identity_changed');
            const x = rect.left + rect.width / 2;
            const y = rect.top + rect.height / 2;
            if (x < 0 || y < 0 || x >= window.innerWidth || y >= window.innerHeight) {
                return fail('button_center_outside_viewport', {
                    center: {x, y},
                    viewport: {width: window.innerWidth, height: window.innerHeight}
                });
            }
            const top = document.elementFromPoint(x, y);
            if (!top) return fail('no_element_at_click_point');
            if (top !== el && !el.contains(top)) {
                const blockerStyle = window.getComputedStyle(top);
                const blockerText = String(top.innerText || top.textContent || '')
                    .replace(/\s+/g, ' ').trim();
                return fail('click_point_obscured', {
                    blocker: {
                        tag: String(top.tagName || '').toLowerCase(),
                        id: String(top.id || '').slice(0, 80),
                        class_name: String(typeof top.className === 'string' ? top.className : '').slice(0, 120),
                        role: String(top.getAttribute('role') || '').slice(0, 40),
                        aria_label: String(top.getAttribute('aria-label') || '').slice(0, 100),
                        text: blockerText.slice(0, 120),
                        pointer_events: String(blockerStyle.pointerEvents || '')
                    }
                });
            }
            // Capture the response baseline in this same synchronous browser task.
            const body = document.body ? (document.body.innerText || '') : '';
            const selectors = [
                '[role="alert"]', '[role="status"]', '[aria-live]:not([aria-live="off"])',
                '.toast', '.notification', '.alert', '.swal2-popup'
            ];
            const messages = [];
            for (const selector of selectors) {
                for (const node of document.querySelectorAll(selector)) {
                    const nodeStyle = window.getComputedStyle(node);
                    const nodeRect = node.getBoundingClientRect();
                    if (nodeStyle.display === 'none' || nodeStyle.visibility === 'hidden' ||
                        nodeRect.width <= 0 || nodeRect.height <= 0) continue;
                    const value = (node.innerText || node.textContent || '').trim();
                    if (value && !messages.includes(value)) messages.push(value);
                }
            }
        """ + _REWARD_SUCCESS_DIALOG_CAPTURE_JS + r"""
            return {ready: true, before: {body, messages, reward_success_dialogs: rewardSuccessDialogs}};
        """, fresh_button)
    except Exception as exc:
        return None, {"ready": False, "reason": f"final_preflight_error:{type(exc).__name__}"}

    if not isinstance(state, dict):
        return None, {"ready": False, "reason": "final_preflight_invalid_response"}
    if not state.get("ready"):
        return None, state
    before = state.get("before")
    if not isinstance(before, dict):
        return None, {"ready": False, "reason": "final_preflight_missing_snapshot"}
    messages = before.get("messages")
    if isinstance(messages, list):
        messages_text = "\n".join(str(item) for item in messages if item)
    else:
        messages_text = str(messages or "")
    reward_dialogs = before.get("reward_success_dialogs")
    reward_dialogs = [str(item) for item in reward_dialogs if item] if isinstance(reward_dialogs, list) else []
    return fresh_button, {
        "ready": True,
        "before": {
            "body": str(before.get("body") or ""),
            "messages": messages_text,
            "reward_success_dialogs": reward_dialogs,
        },
    }

def _describe_click_blocker(state: dict[str, Any]) -> str:
    reason = str(state.get("reason") or "not_clickable")
    blocker = state.get("blocker")
    if not isinstance(blocker, dict):
        return reason
    tag = str(blocker.get("tag") or "unknown")[:30]
    element_id = str(blocker.get("id") or "")[:80]
    classes = str(blocker.get("class_name") or "")[:100]
    role = str(blocker.get("role") or "")[:40]
    text = " ".join(str(blocker.get("text") or "").split())[:100]
    identity = tag
    if element_id:
        identity += f"#{element_id}"
    if classes:
        identity += "." + classes.replace(" ", ".")
    details = f"blocked by {identity}"
    if role:
        details += f" role={role}"
    if text:
        details += f" text={text!r}"
    return details[:180]


def redeem_coupon_for_player(
    player_id: str, coupon_code: str, ledger: dict[str, Any], state_dir: str | Path,
    *, driver_factory: Callable[[], Any], login_func: Callable[[Any, str], bool],
    popup_guard_func: Callable[[Any], Any],
    persist_func: Callable[[dict[str, Any], str | Path], None] = persist_ledger,
    evidence_dir: str | Path = "coupon_evidence",
) -> dict[str, str]:
    """Attempt at most one Redeem click for a player/code pair."""
    coupon_key = normalize_coupon_code(coupon_code)
    coupon = _get_coupon_record(ledger, coupon_key)
    previous = (coupon.get("accounts") or {}).get(account_key(player_id), {})
    previous_status = str(previous.get("status") or "")
    if previous_status in NO_RESUBMIT_STATUSES:
        return {
            "player": masked_identifier(player_id),
            "status": f"SKIPPED_{previous_status}",
            "detail": "A prior submission or outcome is recorded; no second click.",
        }

    driver = None
    popup_guard_results: dict[str, str] = {}
    in_progress_persisted = False
    click_attempted = False

    def stop_if_popup_blocked(stage: str) -> dict[str, str] | None:
        guard_error = _run_coupon_popup_guard(driver, popup_guard_func, stage)
        if not guard_error:
            popup_guard_results[stage] = "passed"
            return None
        popup_guard_results[stage] = f"blocked:{guard_error}"
        evidence_file, evidence_error = _capture_evidence_screenshot(driver, player_id, evidence_dir)
        _record_account(
            ledger, coupon_key, coupon_code, player_id, "NOT_ATTEMPTED",
            reason=f"popup_guard_blocked:{guard_error}",
            evidence_screenshot=evidence_file,
            evidence_capture_error=evidence_error,
            popup_guard_results=popup_guard_results,
        )
        persist_func(ledger, state_dir)
        result = {
            "player": masked_identifier(player_id),
            "status": "NOT_ATTEMPTED",
            "detail": f"No coupon submission was made; shared popup guard blocked {stage} ({guard_error}).",
            "popup_guard_results": dict(popup_guard_results),
        }
        if evidence_file:
            result["evidence_screenshot"] = evidence_file
        if evidence_error:
            result["evidence_capture_error"] = evidence_error
        return result

    try:
        driver = driver_factory()
        if not login_func(driver, player_id):
            _record_account(ledger, coupon_key, coupon_code, player_id, "NOT_ATTEMPTED", reason="login_not_confirmed")
            persist_func(ledger, state_dir)
            return {"player": masked_identifier(player_id), "status": "NOT_ATTEMPTED", "detail": "Login was not confirmed; no coupon submission was made."}

        # Main-script popup guard runs after login, before navigating away from
        # the landing page where promotional overlays can appear.
        blocked_result = stop_if_popup_blocked("after_login")
        if blocked_result:
            return blocked_result

        driver.get(REDEEM_URL)
        # A fresh page can mount its own modal/upsell independently of login.
        blocked_result = stop_if_popup_blocked("coupon_page_before_form")
        if blocked_result:
            return blocked_result
        input_xpath = (
            "//input[not(translate(@type,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz')='hidden') "
            "and contains(translate(normalize-space(@placeholder), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'enter your code')]"
        )
        button_xpath = "//button[normalize-space(.)='Redeem'] | //*[@role='button' and normalize-space(.)='Redeem']"
        inputs, buttons = _wait_for_coupon_form(driver, input_xpath, button_xpath)
        if len(inputs) != 1 or len(buttons) != 1:
            _record_account(ledger, coupon_key, coupon_code, player_id, "NOT_ATTEMPTED", reason="coupon_form_missing_or_ambiguous", popup_guard_results=popup_guard_results)
            persist_func(ledger, state_dir)
            return {"player": masked_identifier(player_id), "status": "NOT_ATTEMPTED", "detail": "Coupon form was missing or ambiguous; no Redeem click was made."}

        code_input, redeem_button = inputs[0], buttons[0]
        try:
            code_input.clear()
            code_input.send_keys(coupon_code)
            entered = str(code_input.get_attribute("value") or "").strip().upper()
            if entered != coupon_code:
                raise RuntimeError("coupon_input_value_did_not_match")
        except Exception as exc:
            _record_account(ledger, coupon_key, coupon_code, player_id, "NOT_ATTEMPTED", reason=f"coupon_input_failed:{type(exc).__name__}", popup_guard_results=popup_guard_results)
            persist_func(ledger, state_dir)
            return {"player": masked_identifier(player_id), "status": "NOT_ATTEMPTED", "detail": "Coupon could not be entered; no Redeem click was made."}

        # Confirm that the real button is visible and topmost before recording
        # IN_PROGRESS. An obstructed button is a definite no-click outcome and
        # remains safely retryable after the obstruction is resolved.
        obstruction = _wait_for_click_target(driver, redeem_button)
        if obstruction:
            blocker_detail = _describe_click_blocker(obstruction)
            reason = f"redeem_button_preflight_failed:{blocker_detail}"
            evidence_file, evidence_error = _capture_evidence_screenshot(driver, player_id, evidence_dir)
            _record_account(
                ledger, coupon_key, coupon_code, player_id, "NOT_ATTEMPTED",
                reason=reason, evidence_screenshot=evidence_file,
                evidence_capture_error=evidence_error,
                popup_guard_results=popup_guard_results,
            )
            persist_func(ledger, state_dir)
            result = {
                "player": masked_identifier(player_id),
                "status": "NOT_ATTEMPTED",
                "detail": f"No Redeem click was made; button was not safely clickable ({blocker_detail}).",
            }
            if evidence_file:
                result["evidence_screenshot"] = evidence_file
            if evidence_error:
                result["evidence_capture_error"] = evidence_error
            return result

        # Persist uncertainty before any possible submission. Nothing may click
        # until this write returns successfully.
        _record_account(ledger, coupon_key, coupon_code, player_id, "IN_PROGRESS", reason="submission_about_to_start", popup_guard_results=popup_guard_results)
        persist_func(ledger, state_dir)
        in_progress_persisted = True

        # The earlier preflight is only an inexpensive fast-fail. Git persistence
        # can take seconds and the SPA can change during that time, so reacquire
        # the live elements and revalidate immediately before the single click.
        fresh_redeem_button, final_gate = _final_click_preflight_and_snapshot(
            driver, input_xpath, button_xpath, coupon_code
        )
        if fresh_redeem_button is None and final_gate.get("reason") == "click_point_obscured":
            # A promotional dialog can mount after coupon_page_before_form
            # has already passed, including while the write-ahead ledger push
            # is in progress. On this one specific obstruction, let the
            # established shared popup guard inspect/dismiss only its existing
            # validated safe targets, then reacquire and hit-test the live form
            # once more. The guard never clicks Redeem; the second hit-test
            # remains mandatory and may still stop the account as NOT_ATTEMPTED.
            late_guard_error = _run_coupon_popup_guard(
                driver, popup_guard_func, "final_click_reinspection"
            )
            popup_guard_results["final_click_reinspection"] = (
                f"blocked:{late_guard_error}" if late_guard_error else "passed"
            )
            if not late_guard_error:
                fresh_redeem_button, refreshed_gate = _final_click_preflight_and_snapshot(
                    driver, input_xpath, button_xpath, coupon_code
                )
                final_gate = refreshed_gate

        if fresh_redeem_button is None:
            blocker_detail = _describe_click_blocker(final_gate)
            late_guard_state = popup_guard_results.get("final_click_reinspection", "")
            late_guard_marker = (
                "late_popup_guard_blocked:" if late_guard_state.startswith("blocked:") else ""
            )
            reason = f"redeem_button_final_preflight_failed:{late_guard_marker}{blocker_detail}"
            evidence_file, evidence_error = _capture_evidence_screenshot(driver, player_id, evidence_dir)
            _record_account(
                ledger, coupon_key, coupon_code, player_id, "NOT_ATTEMPTED",
                reason=reason, evidence_screenshot=evidence_file,
                evidence_capture_error=evidence_error,
                popup_guard_results=popup_guard_results,
            )
            persist_func(ledger, state_dir)
            result = {
                "player": masked_identifier(player_id),
                "status": "NOT_ATTEMPTED",
                "detail": f"No Redeem click was made; final safety gate blocked submission ({blocker_detail}).",
                "popup_guard_results": dict(popup_guard_results),
            }
            if evidence_file:
                result["evidence_screenshot"] = evidence_file
            if evidence_error:
                result["evidence_capture_error"] = evidence_error
            return result

        # The baseline is captured in the same synchronous JS task as the final
        # hit-test. No Git/network I/O or popup-dismissal action occurs after it.
        before = final_gate["before"]
        click_attempted = True
        try:
            fresh_redeem_button.click()  # Exactly once; never auto-retry.
        except Exception as exc:
            # Capture the immediate interception state before waiting for portal text.
            evidence_file, evidence_error = _capture_evidence_screenshot(driver, player_id, evidence_dir)
            response = _wait_for_response(driver, before, seconds=2.0)
            status = classify_portal_response(response)
            exception_detail = _redact_sensitive_text(str(exc), coupon_code, player_id)[:100]
            exception_reason = f"{type(exc).__name__}:{exception_detail}".strip(":")
            post_guard_error = _run_coupon_popup_guard(driver, popup_guard_func, "post_result")
            popup_guard_results["post_result"] = f"blocked:{post_guard_error}" if post_guard_error else "passed"
            post_status, post_response = _observe_post_dismissal_response(
                driver, before, status, post_guard_error
            )
            if post_response:
                status, response = post_status, post_response
            if status in {"ALREADY_REDEEMED", "REDEEMED", "REJECTED"}:
                _record_account(
                    ledger, coupon_key, coupon_code, player_id, status,
                    reason=(
                        f"portal_response_after_post_dismissal_after_click_exception:{exception_reason}"
                        if post_response else
                        f"portal_response_after_click_exception:{exception_reason}"
                    ),
                    response_text=response, evidence_screenshot=evidence_file,
                    evidence_capture_error=evidence_error,
                    popup_guard_results=popup_guard_results,
                )
                persist_func(ledger, state_dir)
                result = {
                    "player": masked_identifier(player_id), "status": status,
                    "detail": _redact_sensitive_text(response, coupon_code, player_id),
                    "popup_guard_results": dict(popup_guard_results),
                }
            else:
                _record_account(
                    ledger, coupon_key, coupon_code, player_id, "VERIFY_REQUIRED",
                    reason=f"redeem_click_outcome_uncertain:{exception_reason}",
                    response_text=response, evidence_screenshot=evidence_file,
                    evidence_capture_error=evidence_error,
                    popup_guard_results=popup_guard_results,
                )
                persist_func(ledger, state_dir)
                page_detail = _redact_sensitive_text(response, coupon_code, player_id)
                detail = f"Click outcome uncertain ({exception_reason})."
                if page_detail:
                    detail += f" Observed page text: {page_detail}"
                else:
                    detail += " Verify in the portal before any retry."
                result = {
                    "player": masked_identifier(player_id), "status": "VERIFY_REQUIRED",
                    "detail": detail, "popup_guard_results": dict(popup_guard_results),
                }
            if evidence_file:
                result["evidence_screenshot"] = evidence_file
            if evidence_error:
                result["evidence_capture_error"] = evidence_error
            return result

        response = _wait_for_response(driver, before)
        status = classify_portal_response(response)
        reason = "explicit_portal_confirmation" if status != "VERIFY_REQUIRED" else "portal_response_not_conclusive"
        evidence_file, evidence_error = _capture_evidence_screenshot(driver, player_id, evidence_dir)
        # Preserve the portal result screenshot before safely dismissing any
        # reward-success dialog or promotional layer that remains on screen.
        post_guard_error = _run_coupon_popup_guard(driver, popup_guard_func, "post_result")
        popup_guard_results["post_result"] = f"blocked:{post_guard_error}" if post_guard_error else "passed"
        post_status, post_response = _observe_post_dismissal_response(
            driver, before, status, post_guard_error
        )
        if post_response:
            status, response = post_status, post_response
            reason = "explicit_portal_confirmation_after_post_dismissal"
        _record_account(
            ledger, coupon_key, coupon_code, player_id, status,
            reason=reason, response_text=response,
            evidence_screenshot=evidence_file, evidence_capture_error=evidence_error,
            popup_guard_results=popup_guard_results,
        )
        persist_func(ledger, state_dir)
        result = {
            "player": masked_identifier(player_id), "status": status,
            "detail": _redact_sensitive_text(response, coupon_code, player_id) or "No explicit portal confirmation was detected.",
            "popup_guard_results": dict(popup_guard_results),
        }
        if evidence_file:
            result["evidence_screenshot"] = evidence_file
        if evidence_error:
            result["evidence_capture_error"] = evidence_error
        return result
    except Exception as exc:
        current = (coupon.get("accounts") or {}).get(account_key(player_id), {})
        current_status = current.get("status")
        if click_attempted:
            # Once the native click call is entered, never return to a retryable state.
            status = current_status if current_status in {"REDEEMED", "ALREADY_REDEEMED", "REJECTED"} else "VERIFY_REQUIRED"
            reason = f"execution_after_click_attempt_preserving_{status.lower()}:{type(exc).__name__}"
        else:
            # IN_PROGRESS may have been durably written, but no click was dispatched.
            # A successful NOT_ATTEMPTED write is safe; if it fails, the remote
            # ledger remains IN_PROGRESS or its prior state and execution fails closed.
            status = "NOT_ATTEMPTED"
            write_state = "after_in_progress_persisted" if in_progress_persisted else "before_in_progress_confirmed"
            reason = f"execution_failed_before_click:{write_state}:{type(exc).__name__}"
        _record_account(ledger, coupon_key, coupon_code, player_id, status, reason=reason, popup_guard_results=popup_guard_results)
        persist_func(ledger, state_dir)
        return {"player": masked_identifier(player_id), "status": status, "detail": f"{type(exc).__name__}; inspect workflow logs."}
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass

def run_sequential_redemptions(
    player_ids: list[str],
    process_account: Callable[[int, str], dict[str, str]],
    *,
    scope: str,
) -> tuple[list[dict[str, str]], dict[str, Any]]:
    """Run accounts in order and fail closed on any non-confirming full-roster result."""
    requested = list(player_ids)
    results: list[dict[str, str]] = []
    batch_control: dict[str, Any] = {
        "scope": scope,
        "state": "completed",
        "requested_accounts": len(requested),
        "processed_accounts": 0,
        "stop_after_account": "",
        "stop_status": "",
        "remaining_count": 0,
        "remaining_accounts_not_started": [],
    }

    for index, player_id in enumerate(requested, start=1):
        result = process_account(index, player_id)
        results.append(result)
        status = str(result.get("status") or "")
        if scope == "full_roster" and status not in _FULL_ROSTER_CONTINUE_STATUSES:
            remaining = requested[index:]
            batch_control.update({
                "state": "halted_early",
                "processed_accounts": len(results),
                "stop_after_account": masked_identifier(player_id),
                "stop_status": status or "UNKNOWN",
                "remaining_count": len(remaining),
                "remaining_accounts_not_started": [
                    masked_identifier(item) for item in remaining
                ],
            })
            break

    batch_control["processed_accounts"] = len(results)
    return results, batch_control


def write_run_outputs(
    results: list[dict[str, str]], coupon_code: str, report_path: str | Path,
    ledger: dict[str, Any] | None = None,
    batch_control: dict[str, Any] | None = None,
) -> None:
    summary = Path(os.getenv("GITHUB_STEP_SUMMARY", "run_summary.md"))
    counts: dict[str, int] = {}
    for result in results:
        counts[result["status"]] = counts.get(result["status"], 0) + 1

    # Report prior ledger-confirmed outcomes as well as this dispatch. This is
    # important when a later one-account pilot follows an earlier account test.
    ledger_accounts: list[dict[str, str]] = []
    coupon_record = (ledger or {}).get("coupons", {}).get(normalize_coupon_code(coupon_code), {})
    for player_id, record in (coupon_record.get("accounts") or {}).items():
        if not isinstance(record, dict):
            continue
        ledger_accounts.append({
            "player": masked_identifier(player_id),
            "status": str(record.get("status") or "UNKNOWN"),
            "detail": str(record.get("response_excerpt") or record.get("reason") or "Recorded in persistent ledger")[:240],
            "evidence_screenshot": str(record.get("evidence_screenshot") or ""),
            "popup_guard_results": record.get("popup_guard_results") or {},
            "source": "persistent_ledger",
        })
    ledger_by_player = {row["player"]: row for row in ledger_accounts}
    current_by_player = {row["player"]: row for row in results}
    for player, result in current_by_player.items():
        ledger_by_player.setdefault(player, {
            "player": player, "status": result["status"],
            "detail": str(result.get("detail") or "")[:240], "source": "current_run",
        })

    already_redeemed = [
        row for row in ledger_by_player.values()
        if row["status"] == "ALREADY_REDEEMED"
    ]
    newly_redeemed = [r for r in results if r["status"] == "REDEEMED"]
    not_confirmed = [
        row for row in ledger_by_player.values()
        if row["status"] not in {"ALREADY_REDEEMED", "REDEEMED"}
    ]

    rows = [
        "# Coupon redemption run", "",
        f"- Coupon: ••••{coupon_code[-4:]}",
        f"- Accounts in this run: {len(results)}",
        f"- Accounts in persistent ledger: {len(ledger_by_player)}",
        "- REDEEMED means explicit portal success during this run.",
        "- Already Redeemed includes prior ledger-confirmed accounts.",
        "- IN_PROGRESS and VERIFY_REQUIRED are never automatically retried.",
        "", "| Outcome in this run | Accounts |", "|---|---:|",
    ]
    for status, count in sorted(counts.items()):
        rows.append(f"| {status} | {count} |")
    rows.extend(["", "## Already Redeemed (includes prior runs)", ""])
    if already_redeemed:
        rows.extend([
            f"- {r['player']}: {r['detail']} (source: {r['source']})"
            for r in already_redeemed
        ])
    else:
        rows.append("- None recorded.")
    rows.extend(["", "## Newly Redeemed (this run only)", ""])
    if newly_redeemed:
        rows.extend([
            f"- {r['player']}: {str(r.get('detail') or 'Portal confirmed redemption').replace('|', '/')}"
            for r in newly_redeemed
        ])
    else:
        rows.append("- None confirmed in this run.")
    rows.extend(["", "## Needs Review / Not Confirmed", ""])
    if not_confirmed:
        rows.extend([
            f"- {r['player']}: {r['status']} — {r['detail']} (source: {r['source']})"
            for r in not_confirmed
        ])
    else:
        rows.append("- None recorded.")
    rows.extend(["", "## Popup Guard Results", ""])
    guard_rows = [
        r for r in ledger_by_player.values() if r.get("popup_guard_results")
    ]
    if guard_rows:
        for row in guard_rows:
            stages = ", ".join(
                f"{stage}={outcome}" for stage, outcome in sorted(row["popup_guard_results"].items())
            )
            rows.append(f"- {row['player']}: {stages}")
    else:
        rows.append("- No popup guard diagnostics recorded.")

    rows.extend(["", "## Evidence Screenshots", ""])
    evidence_rows = [
        r for r in ledger_by_player.values() if r.get("evidence_screenshot")
    ]
    if evidence_rows:
        rows.extend([f"- {r['player']}: {r['evidence_screenshot']}" for r in evidence_rows])
    else:
        rows.append("- No screenshots were captured or previously recorded.")
    rows.extend(["", "## Full Account Results (this run)", "", "| Account | Outcome | Detail | Screenshot |", "|---|---|---|---|"])
    for result in results:
        detail = str(result.get("detail") or "").replace("|", "\\|").replace("\n", " ")[:240]
        screenshot = str(result.get("evidence_screenshot") or result.get("evidence_capture_error") or "Not captured")
        rows.append(f"| {result['player']} | {result['status']} | {detail} | {screenshot} |")

    if batch_control:
        rows.extend(["", "## Batch Control", ""])
        rows.extend([
            f"- Scope: {batch_control.get('scope', 'unknown')}",
            f"- State: {batch_control.get('state', 'unknown')}",
            f"- Accounts requested: {batch_control.get('requested_accounts', 0)}",
            f"- Accounts processed: {batch_control.get('processed_accounts', len(results))}",
        ])
        if batch_control.get("state") == "halted_early":
            rows.extend([
                f"- Halted after: {batch_control.get('stop_after_account', 'unknown')} ({batch_control.get('stop_status', 'UNKNOWN')})",
                f"- Remaining accounts not started: {batch_control.get('remaining_count', 0)}",
            ])
            remaining_accounts = batch_control.get("remaining_accounts_not_started") or []
            if remaining_accounts:
                rows.append("- Not started: " + ", ".join(remaining_accounts))
            rows.append("- No later account was logged into or submitted after the stop signal.")
        else:
            rows.append("- All requested accounts were processed.")

    summary.parent.mkdir(parents=True, exist_ok=True)
    with summary.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(rows) + "\n")
    report = {
        "schema_version": SCHEMA_VERSION, "coupon_hint": f"••••{coupon_code[-4:]}",
        "generated_at_utc": _utc_now(), "counts": counts, "accounts": results,
        "already_redeemed_accounts": already_redeemed,
        "newly_redeemed_accounts": newly_redeemed,
        "not_confirmed_accounts": not_confirmed,
        "ledger_accounts": sorted(ledger_by_player.values(), key=lambda row: row["player"]),
        "batch_control": batch_control or {},
    }
    output = Path(report_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")

def main() -> int:
    confirmed = os.getenv("COUPON_CONFIRM_EXECUTION", "false").strip().casefold() == "true"
    if not confirmed:
        print("Execution not confirmed; no login or coupon action will run.")
        return 0
    code = normalize_coupon_code(os.getenv("COUPON_CODE", ""))
    scope = os.getenv("COUPON_SCOPE", "single_account")
    selected = os.getenv("COUPON_PLAYER_ID", "")
    roster = load_configured_player_ids("players.csv")
    player_ids = select_player_ids(scope, selected, roster)
    player_ids = select_full_roster_order(player_ids, scope=scope)
    state_dir = Path(os.getenv("COUPON_STATE_DIR", "coupon-state"))
    ledger = load_ledger(state_dir)

    # Reuse only the established safe login and driver helpers, never claimer main().
    from master_claimer import create_driver, login_to_hub, close_popup

    print(f"Coupon run starting: {len(player_ids)} account(s); scope={scope}; code=••••{code[-4:]}")
    def process_account(index: int, player_id: str) -> dict[str, str]:
        print(f"[{index}/{len(player_ids)}] Processing account {masked_identifier(player_id)}")
        result = redeem_coupon_for_player(
            player_id, code, ledger, state_dir,
            driver_factory=create_driver, login_func=login_to_hub,
            popup_guard_func=close_popup,
            evidence_dir="coupon_evidence",
        )
        print(f"[{index}/{len(player_ids)}] {result['player']}: {result['status']} — {result['detail']}")
        return result

    results, batch_control = run_sequential_redemptions(
        player_ids, process_account, scope=scope
    )
    write_run_outputs(
        results, code, "coupon_redemption_report.json",
        ledger=ledger, batch_control=batch_control,
    )
    if batch_control["state"] == "halted_early":
        print(
            "Full-roster batch halted safely after "
            f"{batch_control['stop_after_account']} returned {batch_control['stop_status']}; "
            f"{batch_control['remaining_count']} later account(s) were not started. "
            "Review the report and ledger before any further dispatch."
        )
    else:
        print("Coupon run finished; see workflow summary and coupon_redemption_report.json artifact.")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Coupon workflow stopped safely: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(2)
