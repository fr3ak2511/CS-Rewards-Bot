# master_claimer.py — CS Rewards Bot v3.3.3
import csv
import time
import os
import json
import base64
import hashlib
import html
import smtplib
import re
import subprocess
import sys
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from pathlib import Path
import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    TimeoutException, NoSuchElementException, StaleElementReferenceException
)

from event_rewards import (
    claim_configured_event_rewards,
    event_claim_count,
    event_retry_required,
    merge_claim_ledger,
)
from reward_popup_guard import (
    dismiss_all_safe_popups, dismiss_known_promotional_upsell_only,
)
from progression_claim_safety import claim_progression_rewards
from loyalty_rewards import claim_loyalty_rewards
from progression_inspection_queue import (
    eligible_progression_inspection_ids,
    get_pending_progression_inspection,
    mark_progression_inspection_attempt,
    record_progression_inspection_result,
)
from progression_dispatch_policy import is_valid_progression_queue_dispatch
from promotion_followups import (
    filter_followup_results, seed_legacy_popup_followups,
    update_promotion_followups, build_promotional_followup_section,
)
from recovery_policy import (
    full_claim_retry_ids,
    daily_only_pending_targets,
    eligible_daily_recovery_ids,
    manual_daily_recovery_targets,
)
from report_export import build_copyable_report
from reporting_email_streams import (
    build_mail1_manual_comparison_snapshot,
    dispatch_reporting_emails,
)
from account_activity_report import (
    build_account_activity_records,
    render_account_activity_section,
    render_unresolved_portal_claims_email_section,
    render_snowflake_balance_section,
    build_backup_compact_summary,
    render_backup_compact_summary,
    render_progression_inspection_diagnostic_summary,
    render_outstanding_bot_followups,
    report_visible_confirmed_claim_total,
    summarize_report_attention_count,
)
from run_reconciliation import build_run_reconciliation
from run_comparison import build_full_roster_run_comparison, render_full_roster_run_comparison
from report_activity_comparison import (
    build_report_activity_baseline,
    build_report_activity_snapshot,
    compare_report_activity_snapshots,
    render_report_activity_comparison,
)
from email_cycle_summary import update_daily_cycle_summary
from cycle_health_report import build_cycle_health_overview, render_cycle_health_overview
from progression_inspection_diagnostics import sanitize_progression_inspection_snapshot, build_progression_inspection_diagnostic_summary
from progression_monthly_verification import build_progression_monthly_verification_report
from portal_reporting_observer import capture_snowflake_balance, capture_temporary_event_context
from reporting_observation_audit import (
    build_reporting_observation_audit,
    attach_promotion_observation_gaps,
    sanitize_reporting_observation_audit,
)
from grenade_balance import (
    capture_progression_balance,
    daily_reset_date,
    evaluate_progression_balance,
    load_grenade_balance_state,
    save_grenade_balance_state,
    summarize_saved_progression_balance,
)

# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 1 — CONSTANTS & CONFIG
# ═══════════════════════════════════════════════════════════════════════════════

VERSION        = "v3.3.3"
PLAYER_ID_FILE = "players.csv"
HISTORY_FILE   = "claim_history.json"
PORTAL_CLAIM_AUDIT_FILE = "portal_claim_audit.json"
BOT_META_FILE  = "bot_meta.json"
GRENADE_BALANCE_FILE = "grenade_balance_baselines.json"
HEADLESS       = True
LOGIN_DIAGNOSTICS_DIR = "login_diagnostics"
CLAIM_TEST_ARTIFACTS_DIR = "claim_test_artifacts"
RUN_ARTIFACTS_DIR = "run_artifacts"
DAILY_CLAIM_DIAGNOSTICS_DIR = "daily_claim_diagnostics"
RECOVERY_ONLY_FAILED = os.getenv("RECOVERY_ONLY_FAILED", "").strip().lower() == "true"
PROGRESSION_QUEUE_ONLY = os.getenv("PROGRESSION_QUEUE_ONLY", "").strip().lower() == "true"
PROGRESSION_SOURCE_RUN_ID = os.getenv("PROGRESSION_SOURCE_RUN_ID", "").strip()
PROGRESSION_RECOVERY_SLOT = os.getenv("PROGRESSION_RECOVERY_SLOT", "Immediate Progression Recovery").strip()
MANUAL_PROGRESSION_RECOVERY = os.getenv("MANUAL_PROGRESSION_RECOVERY", "").strip().lower() == "true"
MANUAL_PROGRESSION_PLAYER_ID = os.getenv("MANUAL_PROGRESSION_PLAYER_ID", "").strip()
DAILY_ONLY_RECOVERY = os.getenv("DAILY_ONLY_RECOVERY", "").strip().lower() == "true"
MANUAL_DAILY_RECOVERY = os.getenv("MANUAL_DAILY_RECOVERY", "").strip().lower() == "true"
MANUAL_DAILY_RECOVERY_PLAYER_ID = os.getenv("MANUAL_DAILY_RECOVERY_PLAYER_ID", "").strip()
_LOGIN_FAILURE_DIAGNOSTIC_CAPTURED = False
_PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER = {}

DAILY_RESET_HOUR_IST   = 5
DAILY_RESET_MINUTE_IST = 30
LOYALTY_COOLDOWN_HOURS = 24  # legacy-history ambiguity only; never gates a live Loyalty page check

SMTP_SERVER   = os.getenv("SMTP_SERVER",   "smtp.gmail.com")
SMTP_PORT     = int(os.getenv("SMTP_PORT", "465"))
SMTP_USERNAME = os.getenv("SENDER_EMAIL",  os.getenv("SMTP_USERNAME", ""))
SMTP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", os.getenv("SMTP_PASSWORD", ""))
SMTP_FROM     = os.getenv("SENDER_EMAIL",  os.getenv("SMTP_FROM", ""))
SMTP_TO       = os.getenv("RECIPIENT_EMAIL", os.getenv("SMTP_TO", ""))


def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def _capture_snowflake_balance_for_reporting(driver, result):
    """Capture the authenticated portal wallet count for reporting only.

    This is one read-only DOM query after reward processing. It does not
    navigate, click, refresh, mutate browser state, or affect claim outcomes.
    A failed/ambiguous read stays unavailable and never becomes zero.
    """
    if not isinstance(result, dict):
        return
    result["snowflake_balance"] = None
    if driver is None:
        return
    observed_at = get_ist_time().isoformat()
    try:
        observation = capture_snowflake_balance(
            driver, observed_at=observed_at
        )
    except Exception as exc:
        observation = {
            "status": "unavailable",
            "value": None,
            "source": "portal_dom_header",
            "observed_at": observed_at,
            "reason": f"observer_failed:{type(exc).__name__}",
        }
    result["snowflake_balance"] = observation
    try:
        result["temporary_event_context"] = capture_temporary_event_context(
            driver, observed_at=observed_at
        )
    except Exception as exc:
        result["temporary_event_context"] = {
            "status": "unavailable",
            "source": "portal_dom_navigation",
            "observed_at": observed_at,
            "reason": f"observer_failed:{type(exc).__name__}",
        }
    if observation.get("status") == "observed":
        log(f"📊 Snowflake wallet read from portal: {observation['value']}")
    else:
        reason = str(observation.get("reason") or "balance unavailable")[:100]
        log(f"ℹ️ Snowflake wallet not readable for reporting: {reason}")


def _player_claim_total(result):
    # Count each confirmed reward category exactly once for one player.
    return (
        int(result.get("daily", 0) or 0)
        + int(result.get("store", 0) or 0)
        + int(result.get("store_temp", 0) or 0)
        + int(result.get("progression", 0) or 0)
        + int(result.get("loyalty", 0) or 0)
        + event_claim_count(result.get("event_rewards"))
    )


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 2 — TIME HELPERS & RUN CLASSIFICATION
# ═══════════════════════════════════════════════════════════════════════════════

def get_ist_time():
    return datetime.utcnow() + timedelta(hours=5, minutes=30)


def enforce_claim_reset_guard():
    """Fail closed before the 05:30 IST reset for every claim-capable entry point.

    Read-only login diagnostics and login-only tests are exempt in main(); this
    guard protects scheduled/full/manual claims, recovery passes, and one-player
    claim tests from accidental pre-reset execution.
    """
    now = get_ist_time()
    reset = now.replace(hour=DAILY_RESET_HOUR_IST, minute=DAILY_RESET_MINUTE_IST,
                        second=0, microsecond=0)
    if now < reset:
        log(f"⛔ CLAIM_GUARD_BLOCKED: claim-capable run refused before 05:30 IST (now {now:%Y-%m-%d %H:%M:%S} IST).")
        return False
    return True


def get_next_daily_reset():
    ist = get_ist_time()
    r = ist.replace(hour=DAILY_RESET_HOUR_IST, minute=DAILY_RESET_MINUTE_IST,
                    second=0, microsecond=0)
    if ist >= r:
        r += timedelta(days=1)
    return r


def get_last_daily_reset():
    ist = get_ist_time()
    r = ist.replace(hour=DAILY_RESET_HOUR_IST, minute=DAILY_RESET_MINUTE_IST,
                    second=0, microsecond=0)
    if ist < r:
        r -= timedelta(days=1)
    return r


def format_time_until(dt):
    delta = dt - get_ist_time()
    if delta.total_seconds() < 0:
        return "Available now"
    h, rem = divmod(int(delta.total_seconds()), 3600)
    m, _   = divmod(rem, 60)
    return f"{h}h {m}m" if h > 0 else f"{m}m"


def parse_timer_text(text):
    try:
        h = m = s = 0
        mh = re.search(r'(\d+)\s*h', text, re.IGNORECASE)
        mm = re.search(r'(\d+)\s*m', text, re.IGNORECASE)
        mc = re.search(r'(\d{1,2}):(\d{2}):(\d{2})', text)
        if mh: h = int(mh.group(1))
        if mm: m = int(mm.group(1))
        if mc: h, m, s = int(mc.group(1)), int(mc.group(2)), int(mc.group(3))
        if h > 0 or m > 0 or s > 0:
            return timedelta(hours=h, minutes=m, seconds=s)
    except:
        pass
    return None


# Scheduled claim windows are defined in .github/workflows/schedule.yml.
# The primary release remains date-seeded within 05:35–06:00 IST. Backup labels
# are mapped from their unique cron expressions, never from actual start time.
_RUN_SLOTS = [(5, 35), (9, 35), (13, 35), (17, 35), (21, 35)]
_PROMOTIONAL_BACKUP_CRONS = {
    "5 4 * * *": ("Promotional Check #1", 1),
    "5 8 * * *": ("Promotional Check #2", 2),
    "5 12 * * *": ("Promotional Check #3", 3),
    "5 16 * * *": ("Promotional Check #4", 4),
}


def determine_run_context():
    if RECOVERY_ONLY_FAILED:
        return "Recovery Run", -2
    if os.getenv("EXTERNAL_PRIMARY", "").strip().lower() == "true":
        return "Primary Run", 0
    if os.getenv("EXTERNAL_PROMOTIONAL_BACKUP", "").strip().lower() == "true":
        slot = os.getenv("EXTERNAL_PROMOTIONAL_SLOT", "").strip()
        if slot in {"1", "2"}:
            return ("Afternoon Full Run #1" if slot == "1" else "Evening Full Run #2"), int(slot)
        return "Unknown External Promotional Backup", -4
    event = os.getenv("GITHUB_EVENT_NAME") or "local"
    if event == "workflow_dispatch":
        return "Manual Run", -1
    if event == "repository_dispatch":
        return "Recovery Run", -2
    if event == "schedule":
        cron = os.getenv("SCHEDULE_CRON", "").strip()
        if cron in ("30 21 * * *", "0-30/5 0 * * *"):
            return "Primary Run", 0
        if cron in _PROMOTIONAL_BACKUP_CRONS:
            return _PROMOTIONAL_BACKUP_CRONS[cron]
        return "Unknown Scheduled Run", -3
    return "Manual Run", -1


def next_scheduled_runs_ist():
    return [
        ("Primary Run", "05:35–06:00 IST (randomized)"),
        ("Afternoon Full Run #1", "12:05 IST"),
        ("Evening Full Run #2", "18:05 IST"),
    ]


def should_skip_duplicate_scheduled_retry(meta, window_minutes=35):
    """Skip offset cron retries if a full run completed recently.

    GitHub scheduled events are best-effort. The primary dispatcher retains its
    randomized post-reset wait, and five-minute fallback events run during the
    05:30–06:00 IST window. Committed run state suppresses redundant fallbacks.
    Manual workflow_dispatch runs are never skipped by this guard.
    """
    if os.getenv("GITHUB_EVENT_NAME") != "schedule":
        return False
    last_run = meta.get("last_run") or {}
    raw = last_run.get("timestamp")
    if not raw:
        return False
    try:
        last = datetime.fromisoformat(raw)
        if last.tzinfo is not None:
            # All current stored timestamps are naive IST; support offsets safely too.
            from datetime import timezone
            last = last.astimezone(timezone(timedelta(hours=5, minutes=30))).replace(tzinfo=None)
        age_seconds = (get_ist_time() - last).total_seconds()
        recent = 0 <= age_seconds <= window_minutes * 60
        # A recent run suppresses a scheduled recovery only when email delivery
        # was explicitly confirmed. Otherwise the retry should re-check live state
        # and try to deliver the report again.
        return recent and last_run.get("email_sent") is True
    except Exception:
        return False


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 3 — BOT META (streak tracking)
# ═══════════════════════════════════════════════════════════════════════════════

_META_DEFAULT = {
    "streak": {
        "current": 0,
        "best": 0,
        "last_success_date": None,
        "last_checked_date": None
    },
    "last_run": None,
    "new_ids_seen": []
}


def load_bot_meta():
    if os.path.exists(BOT_META_FILE):
        try:
            with open(BOT_META_FILE, 'r') as f:
                data = json.load(f)
            # Migrate old flat schema
            if "streak" not in data:
                data["streak"] = {
                    "current": data.pop("streak_days", 0),
                    "best": 0,
                    "last_success_date": None,
                    "last_checked_date": None
                }
            if "new_ids_seen" not in data:
                data["new_ids_seen"] = data.pop("known_ids", [])
            if "last_run" not in data:
                data["last_run"] = None
            return data
        except Exception as e:
            log(f"⚠️ Could not load {BOT_META_FILE}: {e}")
    import copy
    return copy.deepcopy(_META_DEFAULT)


def save_bot_meta(meta):
    try:
        with open(BOT_META_FILE, 'w') as f:
            json.dump(meta, f, indent=2)
    except Exception as e:
        log(f"⚠️ Could not save {BOT_META_FILE}: {e}")


def is_new_id(pid, meta):
    return pid not in meta.get("new_ids_seen", [])


def mark_id_seen(pid, meta):
    if pid not in meta.get("new_ids_seen", []):
        meta.setdefault("new_ids_seen", []).append(pid)


def _current_reset_date():
    return get_last_daily_reset().strftime("%Y-%m-%d")


def has_complete_full_claim_coverage(pid, meta):
    """True only after this ID's full claim path completed cleanly after today's reset."""
    coverage = meta.get("full_claim_coverage", {})
    entry = coverage.get(pid, {}) if isinstance(coverage, dict) else {}
    return bool(
        isinstance(entry, dict)
        and entry.get("reset_date") == _current_reset_date()
        and entry.get("status") == "complete"
        and not entry.get("retry_required", False)
    )


def needs_standard_backup_audit(pid, meta):
    """True until this player's standard Daily/Store cards were audited this reset."""
    coverage = meta.get("full_claim_coverage", {})
    entry = coverage.get(pid, {}) if isinstance(coverage, dict) else {}
    return not (
        isinstance(entry, dict)
        and entry.get("standard_rewards_audited_reset") == _current_reset_date()
    )


def _result_needs_recovery(result):
    """Return whether this result has an unresolved, mode-appropriate follow-up."""
    mode = str(result.get("processing_mode") or "full_claim")
    if mode == "promotional_only":
        # Promotional-only checks are revisited by the promotional schedule.
        # Their Store popup state must not trigger a normal full-claim retry.
        return (
            str(result.get("status") or "") in ("Login Failed", "Error", "Failed")
            or bool(result.get("event_rewards_retry_required"))
        )

    status = str(result.get("status") or "")
    if status in ("Login Failed", "Error", "Failed"):
        return True
    if (result.get("retry_required") or result.get("promotion_detection_failed")
            or result.get("daily_unconfirmed") or result.get("store_unconfirmed_indices")
            or result.get("progression_unconfirmed")
            or event_retry_required(result.get("event_rewards"))):
        return True
    if status in ("Partial", "No Rewards"):
        return True
    possible = max(0, int(result.get("possible", 0) or 0))
    confirmed = (
        int(result.get("daily", 0) or 0)
        + int(result.get("store", 0) or 0)
        + int(result.get("store_temp", 0) or 0)
        + int(result.get("progression", 0) or 0)
        + int(result.get("loyalty", 0) or 0)
    )
    return possible > confirmed


def _full_claim_recovery_candidate(result):
    """Return true only for unresolved full-claim/standard-reconciliation work."""
    mode = str(result.get("processing_mode") or "full_claim")
    if mode not in ("full_claim", "backup_reconciliation"):
        return False
    if str(result.get("status") or "") in ("Login Failed", "Error", "Failed"):
        return True
    progression_retry_required = bool(
        result.get("progression_unconfirmed")
        and not result.get("progression_deferred")
        and not result.get("progression_reinspection_attempted")
    )
    if (result.get("daily_unconfirmed")
            or result.get("store_unconfirmed_indices")
            or progression_retry_required
            or result.get("event_rewards_retry_required")
            or event_retry_required(result.get("event_rewards"))):
        return True
    return False


def _record_full_claim_coverage(meta, pid, result, run_label):
    """Persist full-claim coverage; promotional-only scans must never replace it."""
    if str(result.get("processing_mode") or "full_claim") == "promotional_only":
        return False

    retry_required = _full_claim_recovery_candidate(result)
    reason = result.get("fail_reason") if retry_required else None
    if not reason and retry_required:
        reason = "One or more full-claim rewards remained unconfirmed"
    previous = meta.get("full_claim_coverage", {}).get(pid, {})
    preserve_daily_slots = (
        previous.get("reset_date") == _current_reset_date()
        and isinstance(previous.get("daily_recovery_slots_attempted"), list)
    )
    entry = {
        "reset_date": _current_reset_date(),
        "status": "pending" if retry_required else "complete",
        "last_full_attempt_at": get_ist_time().isoformat(),
        "last_run_label": run_label,
        "last_status": str(result.get("status") or "Unknown"),
        "retry_required": bool(retry_required),
        "unresolved_reason": reason,
    }
    if preserve_daily_slots:
        attempted_slots = list(dict.fromkeys(
            item for item in previous.get("daily_recovery_slots_attempted", [])
            if isinstance(item, str) and item.strip()
        ))
        entry["daily_recovery_slots_attempted"] = attempted_slots
        entry["daily_recovery_attempts"] = len(attempted_slots)
        if previous.get("daily_recovery_last_attempt_at"):
            entry["daily_recovery_last_attempt_at"] = previous["daily_recovery_last_attempt_at"]
        if previous.get("daily_recovery_last_slot"):
            entry["daily_recovery_last_slot"] = previous["daily_recovery_last_slot"]
    standard_checked = bool(result.get("standard_rewards_checked"))
    standard_unconfirmed = bool(
        result.get("daily_unconfirmed")
        or result.get("store_unconfirmed_indices")
    )
    if standard_checked and not standard_unconfirmed:
        entry["standard_rewards_audited_reset"] = _current_reset_date()
    meta.setdefault("full_claim_coverage", {})[pid] = entry
    return True


def _mark_daily_recovery_slot_attempt(meta, pid, slot_label):
    """Persist an at-most-once marker for this account and scheduled backup slot."""
    if slot_label not in {
        "Promotional Check #1", "Promotional Check #2",
        "Promotional Check #3", "Promotional Check #4",
    }:
        return False
    coverage = meta.setdefault("full_claim_coverage", {})
    entry = coverage.get(pid)
    if not isinstance(entry, dict) or entry.get("reset_date") != _current_reset_date():
        return False
    attempted = entry.get("daily_recovery_slots_attempted")
    if not isinstance(attempted, list):
        attempted = []
    attempted = list(dict.fromkeys(
        item for item in attempted if isinstance(item, str) and item.strip()
    ))
    if slot_label in attempted or len(attempted) >= 4:
        return False
    attempted.append(slot_label)
    entry["daily_recovery_slots_attempted"] = attempted
    entry["daily_recovery_attempts"] = len(attempted)
    entry["daily_recovery_last_slot"] = slot_label
    entry["daily_recovery_last_attempt_at"] = get_ist_time().isoformat()
    coverage[pid] = entry
    meta["full_claim_coverage"] = coverage
    # The workflow's always-run state-commit step persists this marker even if
    # the browser attempt subsequently fails or the portal does not confirm it.
    save_bot_meta(meta)
    return True


def _deferred_daily_recovery_result(pid, targets, reason):
    """Represent a bounded retry that was intentionally not clicked this slot."""
    result = _recovery_result_from_saved_targets(pid, targets)
    result["status"] = "Partial"
    result["recovery_deferred"] = True
    result["fail_reason"] = reason
    result["daily_only_recovery"] = True
    result["immediate_recovery"] = {
        "attempted": False,
        "status": "deferred",
        "categories": ["Daily Reward"],
        "resolved_categories": [],
        "unresolved_categories": ["Daily Reward"],
        "reason": reason,
        "click_limit_per_target": 1,
    }
    return result




def _is_excluded_report_reward(item):
    """Exclude the First/1st Purchaser Pack from user-facing reward reporting only."""
    if not isinstance(item, dict):
        return False
    label = " ".join(str(
        item.get("title") or item.get("reward_name") or item.get("name")
        or item.get("card_text") or ""
    ).split()).casefold()
    normalized = re.sub(r"[^a-z0-9]+", " ", label).strip()
    return bool(re.search(r"\b(?:first|1st) purchaser pack\b", normalized))


def _promotion_detail_worthy(promo):
    """Return True only for free, actionable Store promotion outcomes worth emailing.

    Paid/discounted cards are filtered using the live card text captured for reporting.
    This is a presentation filter only: it does not change discovery or click behaviour.
    """
    status = str(promo.get("status") or "unknown")
    if status == "popup_blocked":
        # The generic guard result has no individual offer/card details. Keep it
        # reportable so the reader can see that the Store was obstructed.
        # An identified offer must pass the normal free/actionable checks below.
        is_generic_popup_blocker = (
            str(promo.get("key") or "").strip() == "store-popup-blocked"
            and not str(promo.get("card_text") or "").strip()
            and not str(promo.get("button_text") or "").strip()
        )
        if is_generic_popup_blocker:
            return True
        # Without captured card text we cannot establish that an identified
        # blocked offer is free. Fail closed for email presentation.
        if not str(promo.get("card_text") or "").strip():
            return False
    if status not in ("claimed_this_run", "claim_unconfirmed", "click_failed", "available", "popup_blocked"):
        return False

    card_text = _normalize_promotion_text(promo.get("card_text") or "")
    button_text = _normalize_promotion_text(promo.get("button_text") or "")

    # Suppress prices and promotional sales language. The bot still scans the Store;
    # these checks decide only whether a result belongs in the email.
    paid_or_discounted_patterns = (
        # Currency symbols/codes before the amount (₹499, Rs. 499, USD 4.99).
        r"(?:₹|rs\.?|inr|usd|eur|gbp|aud|cad|\$|€|£)\s*[1-9][0-9,]*(?:\.[0-9]{1,2})?",
        # Currency codes after the amount (499 INR, 4.99 USD).
        r"\b[1-9][0-9,]*(?:\.[0-9]{1,2})?\s*(?:inr|usd|eur|gbp|aud|cad)\b",
        # Explicit percentage-off language.
        r"\b[1-9][0-9]*(?:\.[0-9]+)?\s*%\s*(?:off|discount|discounted|saving)\b",
        r"\bsave\s+[1-9][0-9]*(?:\.[0-9]+)?\s*%",
        # Commercial wording. 'Bundle' alone is deliberately not treated as paid.
        r"\b(?:discount|discounted|sale|buy\s+now|purchase|paid|price)\b",
    )
    combined_text = f"{card_text} {button_text}"
    if any(re.search(pattern, combined_text, flags=re.IGNORECASE) for pattern in paid_or_discounted_patterns):
        return False

    # The live scanner recognizes these explicit claim controls. Unknown CTA labels
    # remain out of the email rather than being presented as free/redeemable.
    allowed_actions = {"free", "claim", "claim reward", "claim now"}
    return button_text in allowed_actions


def _promotion_offer_type_key(promo):
    """Use the normalized visible title for a human-facing distinct-offer count."""
    title = str(promo.get("title") or "").strip()
    return re.sub(r"\s+", " ", title).casefold() if title else ""


def _summary_counts(results):
    """Shared report counters; routine promotional unavailability is tracked separately."""
    hard_failure_statuses = {"Login Failed", "Error", "Failed"}
    standard_unavailable = 0
    promotional_unavailable = 0
    distinct_offer_types = set()
    promotional_claims_made = 0
    actionable_promotion_results = 0
    unconfirmed = 0
    promotion_detection_failures = 0
    event_reward_claims_made = 0
    event_reward_failures = 0
    partial = 0
    actual_failures = 0
    for result in results:
        status = str(result.get("status") or "")
        is_promo_only = result.get("processing_mode") == "promotional_only"
        actual_failures += int(status in hard_failure_statuses)
        partial += int(status in ("Partial", "No Rewards") or (bool(result.get("retry_required")) and status not in hard_failure_statuses))
        for promo in (result.get("promotions_observed", []) or []):
            if _is_excluded_report_reward(promo):
                continue
            promo_status = str(promo.get("status") or "unknown")
            offer_type_key = _promotion_offer_type_key(promo)
            if offer_type_key:
                distinct_offer_types.add(offer_type_key)
            if promo_status == "unavailable":
                promotional_unavailable += 1
            elif promo_status == "claimed_this_run" and _promotion_detail_worthy(promo):
                promotional_claims_made += max(1, int(promo.get("claim_count", 0) or 0))
            elif _promotion_detail_worthy(promo):
                actionable_promotion_results += 1
            unconfirmed += int(
                promo_status in ("claim_unconfirmed", "click_failed", "available")
                or promo_status not in ("claimed_this_run", "portal_claimed", "unavailable", "claim_unconfirmed", "click_failed", "available", "popup_blocked")
            )
        unconfirmed += int(bool(result.get("daily_unconfirmed")))
        unconfirmed += len(result.get("store_unconfirmed_indices", []) or [])
        unconfirmed += int(bool(result.get("progression_unconfirmed")))
        event_results = [
            item for item in (result.get("event_rewards", []) or [])
            if not _is_excluded_report_reward(item)
        ]
        event_reward_claims_made += event_claim_count(event_results)
        event_reward_failures += sum(1 for item in event_results if item.get("retry_required"))
        unconfirmed += sum(1 for item in event_results if item.get("retry_required"))
        if not is_promo_only and status not in hard_failure_statuses:
            standard_unavailable += int(bool(result.get("daily_skipped", False)))
            store_skipped = result.get("store_skipped", [False, False, False])
            if isinstance(store_skipped, list):
                standard_unavailable += sum(1 for item in store_skipped[:3] if item)
            if result.get("has_loyalty"):
                standard_unavailable += int(bool(result.get("loyalty_skipped", False)))
        promotion_detection_failures += int(bool(result.get("promotion_detection_failed")))
    claims_made = sum(
        int(result.get("daily", 0) or 0)
        + int(result.get("store", 0) or 0)
        + int(result.get("store_temp", 0) or 0)
        + int(result.get("progression", 0) or 0)
        + int(result.get("loyalty", 0) or 0)
        + event_claim_count(result.get("event_rewards"))
        for result in results
    )
    full_claim_accounts = sum(1 for result in results if result.get("processing_mode", "full_claim") == "full_claim")
    promotional_only_accounts = sum(1 for result in results if result.get("processing_mode") == "promotional_only")
    backup_reconciliation_accounts = sum(1 for result in results if result.get("processing_mode") == "backup_reconciliation")
    return {
        "accounts_processed": len(results),
        "claims_made": claims_made,
        # Preserve the legacy total-observation counter for state/report compatibility.
        # The email uses standard_rewards_on_cooldown so promotional noise cannot dominate it.
        "unavailable_rewards": standard_unavailable + promotional_unavailable,
        "standard_rewards_on_cooldown": standard_unavailable,
        "promotional_unavailable_observations": promotional_unavailable,
        "distinct_promotional_offer_types": len(distinct_offer_types),
        "promotional_claims_made": promotional_claims_made,
        "actionable_promotion_results": actionable_promotion_results,
        "partial_results": partial,
        "actual_failures": actual_failures,
        "unconfirmed_claims": unconfirmed,
        "promotion_detection_failures": promotion_detection_failures,
        "event_reward_claims_made": event_reward_claims_made,
        "event_reward_failures": event_reward_failures,
        "promotional_only_accounts": promotional_only_accounts,
        "backup_reconciliation_accounts": backup_reconciliation_accounts,
        "full_claim_accounts": full_claim_accounts,
    }


def update_streak_day_level(meta, all_ok_today):
    """
    Increment streak when all eligible rewards are claimed for the day.
    Loyalty is excluded from the streak requirement when it is LP-locked
    (i.e. never claimed) — only daily + store must be done to count.
    """
    streak   = meta.setdefault("streak", _META_DEFAULT["streak"].copy())
    ist_date = get_ist_time().strftime("%Y-%m-%d")

    if all_ok_today:
        last_ok = streak.get("last_success_date")
        if last_ok != ist_date:
            # Only increment if this is a new success date (not already counted today)
            streak["current"] = streak.get("current", 0) + 1
            streak["best"]    = max(streak.get("best", 0), streak["current"])
            streak["last_success_date"] = ist_date
            log(f"🔥 Streak: Day {streak['current']} (Best: {streak['best']})")
        else:
            log(f"🔥 Streak already counted today: Day {streak['current']}")
    else:
        # Check if streak should be broken (missed a day)
        last_ok = streak.get("last_success_date")
        if last_ok and last_ok != ist_date:
            yesterday = (
                datetime.strptime(ist_date, "%Y-%m-%d") - timedelta(days=1)
            ).strftime("%Y-%m-%d")
            if last_ok < yesterday:
                if streak.get("current", 0) > 0:
                    log(f"💔 Streak broken at Day {streak['current']}")
                streak["current"] = 0

    streak["last_checked_date"] = ist_date
    meta["streak"] = streak


def compute_all_ok_today(players):
    """
    Returns True if daily + store have been claimed for ALL players today.
    Loyalty is NOT required — LP-locked players would permanently block the
    streak otherwise. Loyalty is a bonus metric, not a streak blocker.
    """
    h  = load_claim_history()
    lr = get_last_daily_reset()

    for pid, has_loyalty in players:
        if pid not in h:
            return False
        ph = h[pid]

        # Daily — claimed since last 05:30 IST reset
        daily = ph.get("daily", {})
        lc = daily.get("last_claim")
        observed = daily.get("portal_observed_at") if daily.get("status") == "portal_claimed" else None
        recent = any(value and datetime.fromisoformat(value) >= lr for value in (lc, observed))
        if not recent:
            return False

        # Promotional rewards are independent of the daily-reset streak requirement.
        for i in range(1, 4):
            rec = ph.get("store", {}).get(f"reward_{i}", {})
            lc = rec.get("last_claim")
            observed = rec.get("portal_observed_at") if rec.get("status") == "portal_claimed" else None
            recent = any(value and datetime.fromisoformat(value) >= lr for value in (lc, observed))
            if not recent:
                return False

    return True


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 4 — CLAIM HISTORY
# ═══════════════════════════════════════════════════════════════════════════════

def load_claim_history():
    if os.path.exists(HISTORY_FILE):
        try:
            with open(HISTORY_FILE, 'r') as f:
                return json.load(f)
        except Exception as e:
            log(f"⚠️ Error reading {HISTORY_FILE}: {e}")
    return {}


def save_claim_history(h):
    try:
        with open(HISTORY_FILE, 'w') as f:
            json.dump(h, f, indent=2)
    except Exception as e:
        log(f"⚠️ Error saving {HISTORY_FILE}: {e}")


def record_player_display_name(meta, player_id, display_name, observed_at=None):
    """Maintain current IGN and all previously authenticated names for a stable Player ID."""
    if not isinstance(meta, dict):
        return None
    player_id = str(player_id or "").strip()
    display_name = " ".join(str(display_name or "").split())
    if not player_id or not display_name:
        return None

    observed = observed_at or get_ist_time()
    if isinstance(observed, str):
        try:
            observed = datetime.fromisoformat(observed)
        except (TypeError, ValueError):
            observed = get_ist_time()
    observed_text = observed.isoformat()

    current_cache = meta.setdefault("player_display_names", {})
    if not isinstance(current_cache, dict):
        current_cache = {}
        meta["player_display_names"] = current_cache
    history_store = meta.setdefault("player_display_name_history", {})
    if not isinstance(history_store, dict):
        history_store = {}
        meta["player_display_name_history"] = history_store

    legacy_name = " ".join(str(current_cache.get(player_id) or "").split())
    player_history = history_store.setdefault(player_id, {"current_name": None, "names": []})
    if not isinstance(player_history, dict):
        player_history = {"current_name": None, "names": []}
        history_store[player_id] = player_history
    names = player_history.setdefault("names", [])
    if not isinstance(names, list):
        names = []
        player_history["names"] = names

    # Migrate the old latest-name cache without inventing a timestamp for the old IGN.
    if legacy_name and not any(
        isinstance(item, dict) and item.get("name") == legacy_name for item in names
    ):
        names.append({
            "name": legacy_name,
            "first_seen_at_ist": None,
            "last_seen_at_ist": None,
            "observation_count": 0,
            "source": "legacy_name_cache",
            "timestamp_precision": "unknown",
        })

    entry = next(
        (item for item in names if isinstance(item, dict) and item.get("name") == display_name),
        None,
    )
    if entry is None:
        entry = {
            "name": display_name,
            "first_seen_at_ist": observed_text,
            "last_seen_at_ist": observed_text,
            "observation_count": 1,
            "source": "authenticated_profile_capture",
            "timestamp_precision": "run_observation",
        }
        names.append(entry)
    else:
        if not entry.get("first_seen_at_ist") and entry.get("timestamp_precision") != "unknown":
            entry["first_seen_at_ist"] = observed_text
        entry["last_seen_at_ist"] = observed_text
        entry["observation_count"] = int(entry.get("observation_count", 0) or 0) + 1
        entry.setdefault("source", "authenticated_profile_capture")

    previous_name = str(player_history.get("current_name") or legacy_name or "").strip()
    player_history["current_name"] = display_name
    player_history["last_observed_at_ist"] = observed_text
    current_cache[player_id] = display_name
    return {
        "current_name": display_name,
        "previous_name": previous_name if previous_name and previous_name != display_name else None,
        "changed": bool(previous_name and previous_name != display_name),
        "names": names,
    }


def load_portal_claim_audit():
    """Load the durable pre-existing portal-claim audit without overwriting corruption."""
    if not os.path.exists(PORTAL_CLAIM_AUDIT_FILE):
        return {"schema_version": 1, "observations": {}}
    try:
        with open(PORTAL_CLAIM_AUDIT_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict) or not isinstance(data.get("observations"), dict):
            raise ValueError("invalid portal-claim audit structure")
        data.setdefault("schema_version", 1)
        return data
    except Exception as exc:
        log(f"⚠️ Cannot safely read {PORTAL_CLAIM_AUDIT_FILE}; audit write skipped ({type(exc).__name__})")
        return None


def save_portal_claim_audit(data):
    """Atomically persist portal-claim evidence; never replace the source on a failed write."""
    if not isinstance(data, dict) or not isinstance(data.get("observations"), dict):
        return False
    temp_path = PORTAL_CLAIM_AUDIT_FILE + ".tmp"
    try:
        with open(temp_path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(temp_path, PORTAL_CLAIM_AUDIT_FILE)
        return True
    except Exception as exc:
        try:
            if os.path.exists(temp_path):
                os.remove(temp_path)
        except Exception:
            pass
        log(f"⚠️ Could not persist {PORTAL_CLAIM_AUDIT_FILE}: {type(exc).__name__}")
        return False


def _timestamp_is_in_reset_cycle(value, reset_at):
    try:
        parsed = datetime.fromisoformat(str(value))
        if parsed.tzinfo is not None:
            parsed = parsed.replace(tzinfo=None)
        return parsed >= reset_at
    except (TypeError, ValueError, OverflowError):
        return False


def record_preexisting_portal_claim(
    driver, pid, reward_category, reward_key, reward_name, source,
    *, cycle_scope=None, cycle_key=None,
):
    """Record a pre-existing portal claim after excluding matching bot history.

    The portal itself does not expose a claimant identity. The project has only
    two possible claimers: this bot or the account's player. Assign actor=player
    only after category-specific claim history excludes a matching bot claim or
    attempt. Recent account-level legacy Loyalty claim/attempt markers without a
    tier ID remain unresolved for 24 hours; malformed history fails closed.
    """
    if not bool(getattr(driver, "_portal_claim_audit_enabled", False)):
        return None
    player_id = str(pid or "").strip()
    if not player_id:
        return None

    category = str(reward_category or "").strip().lower()
    reward_key = str(reward_key or "").strip()
    allowed_categories = {"daily", "store", "promotion", "progression", "loyalty", "event"}
    if category not in allowed_categories or not reward_key:
        return None

    reset_at = get_last_daily_reset()
    reset_date = reset_at.strftime("%Y-%m-%d")
    # Attribution is only as trustworthy as the authoritative bot ledger.
    # Do not infer a player claim if that ledger is missing, unreadable or malformed.
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as handle:
            history = json.load(handle)
        if not isinstance(history, dict):
            raise ValueError("invalid claim-history structure")
    except Exception as exc:
        log(f"⚠️ Cannot safely attribute pre-existing portal claim; claim history unavailable ({type(exc).__name__})")
        return None
    player_history = history.get(player_id, {})
    if not isinstance(player_history, dict):
        log("⚠️ Cannot safely attribute pre-existing portal claim; player claim-history entry is malformed")
        return None

    def _mapping_or_none(parent, key):
        value = parent.get(key, {})
        return value if isinstance(value, dict) else None

    def _bot_history_in_reset(record, fields):
        for field in fields:
            value = record.get(field)
            if not value:
                continue
            try:
                parsed = datetime.fromisoformat(str(value))
                if parsed.tzinfo is not None:
                    parsed = parsed.replace(tzinfo=None)
                if parsed >= reset_at:
                    return True
            except (TypeError, ValueError, OverflowError):
                # An unreadable timestamp is not evidence that the bot did not act.
                return True
        return False

    if category == "daily":
        reward_history = _mapping_or_none(player_history, "daily")
        if reward_history is None:
            return None
        if _bot_history_in_reset(reward_history, ("last_claim", "last_attempt_at")):
            return None
    elif category == "store":
        store_history = _mapping_or_none(player_history, "store")
        if store_history is None:
            return None
        reward_history = store_history.get(reward_key, {})
        if not isinstance(reward_history, dict):
            return None
        if _bot_history_in_reset(reward_history, ("last_claim", "last_attempt_at")):
            return None
    elif category == "promotion":
        promotion_history = _mapping_or_none(player_history, "promotions")
        if promotion_history is None:
            return None
        reward_history = promotion_history.get(reward_key, {})
        if not isinstance(reward_history, dict):
            return None
        if (
            reward_history.get("last_claim")
            or reward_history.get("last_unconfirmed_attempt_at")
            or reward_history.get("status") in ("claim_unconfirmed", "click_failed")
        ):
            return None
    elif category == "progression":
        if not cycle_key:
            return None
        progression_history = _mapping_or_none(player_history, "progression")
        if progression_history is None:
            return None
        confirmed_cards = progression_history.get("confirmed_cards", [])
        if not isinstance(confirmed_cards, list):
            return None
        if any(
            isinstance(item, dict)
            and str(item.get("cycle_key") or "") == str(cycle_key)
            and str(item.get("card_signature") or item.get("tier_key") or "") == reward_key
            for item in confirmed_cards
        ):
            return None
        # Legacy Progression history only has an account-level claim timestamp.
        # If that timestamp falls within the same Reward Chain month and no exact
        # card ledger exists, fail closed rather than mislabel a bot claim as manual.
        last_claim = progression_history.get("last_claim")
        try:
            legacy_cycle = datetime.fromisoformat(str(last_claim)).strftime("%Y-%m") if last_claim else ""
        except (TypeError, ValueError, OverflowError):
            return None
        if legacy_cycle and legacy_cycle == str(cycle_key)[:7]:
            if not isinstance(confirmed_cards, list) or not confirmed_cards:
                return None
    elif category == "loyalty":
        if not cycle_key:
            return None
        loyalty_history = _mapping_or_none(player_history, "loyalty")
        if loyalty_history is None:
            return None
        confirmed_tiers = loyalty_history.get("confirmed_tiers", [])
        if not isinstance(confirmed_tiers, list):
            return None
        if any(
            isinstance(item, dict)
            and str(item.get("cycle_key") or "") == str(cycle_key)
            and str(item.get("tier_key") or "") == reward_key
            for item in confirmed_tiers
        ):
            return None
        # Until exact tier history exists, a recent account-level claim or
        # unconfirmed click marker is ambiguous. Never infer a player claim from it.
        now = get_ist_time()
        for legacy_field in ("last_claim", "last_unconfirmed_at"):
            legacy_value = loyalty_history.get(legacy_field)
            try:
                if legacy_value:
                    legacy_at = datetime.fromisoformat(str(legacy_value))
                    if legacy_at.tzinfo is not None:
                        legacy_at = legacy_at.astimezone(now.tzinfo).replace(tzinfo=None)
                    if (now.replace(tzinfo=None) - legacy_at).total_seconds() < 24 * 3600:
                        return None
            except (TypeError, ValueError, OverflowError):
                return None
        if loyalty_history.get("status") in {"unconfirmed", "claim_unconfirmed", "click_failed"} \
                and not loyalty_history.get("last_unconfirmed_at"):
            return None
    elif category == "event":
        if not cycle_key:
            return None
        event_history = _mapping_or_none(player_history, "event_rewards")
        if event_history is None:
            return None
        program_id = reward_key.rsplit(":", 1)[0] if ":" in reward_key else reward_key
        threshold_text = reward_key.rsplit(":", 1)[-1] if ":" in reward_key else ""
        try:
            threshold = int(threshold_text)
        except (TypeError, ValueError):
            return None
        program_history = event_history.get(program_id, {})
        if not isinstance(program_history, dict):
            return None
        claim_ledger = program_history.get("claim_ledger", [])
        if not isinstance(claim_ledger, list):
            return None
        for item in claim_ledger:
            if not isinstance(item, dict):
                return None
            try:
                item_threshold = int(item.get("threshold", -1) or -1)
            except (TypeError, ValueError, OverflowError):
                return None
            if (
                str(item.get("cycle") or "") == str(cycle_key).split(":", 1)[-1]
                and item_threshold == threshold
                and str(item.get("verification") or "") == "delivered"
            ):
                return None

    audit = load_portal_claim_audit()
    if audit is None:
        return None
    observations = audit.setdefault("observations", {})
    if category in {"daily", "store"}:
        resolved_cycle_scope = "daily_reset"
        cycle_token = reset_date
    elif category == "promotion":
        resolved_cycle_scope = "campaign_once"
        cycle_token = "campaign"
    else:
        resolved_cycle_scope = str(cycle_scope or "program_cycle")
        cycle_token = str(cycle_key or "")
    raw_key = "|".join((player_id, category, reward_key, cycle_token))
    incident_id = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    now = get_ist_time()
    now_text = now.isoformat()
    run_id = str(os.getenv("GITHUB_RUN_ID") or "").strip()
    run_label = str(getattr(driver, "_portal_claim_run_label", "") or "")

    existing = observations.get(incident_id)
    if isinstance(existing, dict):
        # The category-specific history checks above ran successfully and found
        # no matching bot claim/attempt, so upgrade older actor-unknown records.
        existing["actor"] = "player"
        existing["attribution_basis"] = "no_matching_bot_claim_or_attempt_in_category_ledger"
        existing.setdefault("first_observed_run_label", existing.get("run_label") or run_label)
        existing["last_observed_run_label"] = run_label or existing.get("last_observed_run_label")
        existing["last_observed_at_ist"] = now_text
        existing["observation_count"] = int(existing.get("observation_count", 1) or 1) + 1
        if getattr(driver, "_portal_claim_display_name", None):
            latest_name = " ".join(str(driver._portal_claim_display_name).split())
            existing["last_observed_display_name"] = latest_name
            existing.setdefault("display_name_at_first_observation", existing.get("display_name"))
        run_ids = list(existing.get("run_ids") or [])
        if run_id and run_id not in run_ids:
            run_ids.append(run_id)
        existing["run_ids"] = run_ids
        if run_id:
            existing["last_observed_run_id"] = run_id
        if not save_portal_claim_audit(audit):
            return None
        current = list(getattr(driver, "_preexisting_portal_claims", []) or [])
        if not any(isinstance(item, dict) and item.get("incident_id") == incident_id for item in current):
            current.append(dict(existing))
            driver._preexisting_portal_claims = current
        return None

    event = {
        "incident_id": incident_id,
        "player_id": player_id,
        "display_name": " ".join(str(getattr(driver, "_portal_claim_display_name", "") or "").split()) or None,
        "display_name_at_first_observation": " ".join(str(getattr(driver, "_portal_claim_display_name", "") or "").split()) or None,
        "last_observed_display_name": " ".join(str(getattr(driver, "_portal_claim_display_name", "") or "").split()) or None,
        "reward_category": category,
        "reward_key": reward_key,
        "reward_name": str(reward_name or reward_key).strip(),
        "classification": "pre_existing_portal_claim",
        "actor": "player",
        "attribution_basis": "no_matching_bot_claim_or_attempt_in_category_ledger",
        "source": str(source or "pre_attempt_portal_state"),
        "cycle_scope": resolved_cycle_scope,
        "cycle_key": str(cycle_key or ""),
        "reset_date": reset_date,
        "first_observed_at_ist": now_text,
        "last_observed_at_ist": now_text,
        "observation_count": 1,
        "run_label": run_label,
        "first_observed_run_label": run_label,
        "last_observed_run_label": run_label,
        "last_observed_run_id": run_id or None,
        "run_ids": [run_id] if run_id else [],
    }
    observations[incident_id] = event
    if not save_portal_claim_audit(audit):
        return None

    events = list(getattr(driver, "_preexisting_portal_claims", []) or [])
    events.append(dict(event))
    driver._preexisting_portal_claims = events
    log(f"🧾 Pre-existing portal claim recorded for {player_id}: {event['reward_name']} ({cycle_token})")
    return event


def _portal_claim_reset_day_count(player_id, audit=None):
    audit = audit if isinstance(audit, dict) else load_portal_claim_audit()
    if not isinstance(audit, dict):
        return 0
    days = {
        str(item.get("reset_date") or "")
        for item in (audit.get("observations") or {}).values()
        if isinstance(item, dict)
        and str(item.get("player_id") or "") == str(player_id or "")
        and item.get("reset_date")
    }
    return len(days)


def init_player_history(pid):
    h = load_claim_history()
    if pid not in h:
        h[pid] = {
            "daily":       {"last_claim": None, "next_available": None, "status": "unknown"},
            "store": {
                f"reward_{i}": {"last_claim": None, "next_available": None, "status": "unknown"}
                for i in range(1, 5)
            },
            "progression": {"last_claim": None, "last_count": 0, "last_visit": None},
            "loyalty":     {"last_claim": None, "next_available": None, "status": "unknown"},
            "promotions":  {},
            "event_rewards": {}
        }
        save_claim_history(h)
    else:
        changed = False
        h[pid].setdefault("store", {})
        if "promotions" not in h[pid]:
            h[pid]["promotions"] = {}
            changed = True
        if "event_rewards" not in h[pid]:
            h[pid]["event_rewards"] = {}
            changed = True
        if "loyalty" not in h[pid]:
            h[pid]["loyalty"] = {"last_claim": None, "next_available": None, "status": "unknown"}
            changed = True
        if "last_visit" not in h[pid].get("progression", {}):
            h[pid].setdefault("progression", {})["last_visit"] = None
            changed = True
        for rk in ("reward_1", "reward_2", "reward_3", "reward_4"):
            if rk not in h[pid]["store"]:
                h[pid]["store"][rk] = {
                    "last_claim": None, "next_available": None, "status": "unknown"
                }
                changed = True
            elif "status" not in h[pid]["store"][rk]:
                h[pid]["store"][rk]["status"] = "unknown"
                changed = True
        if changed:
            save_claim_history(h)
    return h


def update_claim_history(pid, reward_type, claimed_count=0,
                         reward_index=None, detected_cooldown=None, attempted=False,
                         unconfirmed=False):
    h = init_player_history(pid)
    ist_now = get_ist_time()
    nr = get_next_daily_reset()

    def mark_unconfirmed(record):
        # A live Free/Claim control disproves a same-reset history entry that claimed
        # success. Preserve older historical claims, but remove today's false green.
        raw_last_claim = record.get("last_claim")
        if raw_last_claim:
            try:
                if datetime.fromisoformat(raw_last_claim) >= get_last_daily_reset():
                    record["last_claim"] = None
            except (TypeError, ValueError):
                record["last_claim"] = None
        record["next_available"] = None
        record["status"] = "unconfirmed"
        record["last_attempt_at"] = ist_now.isoformat()
        record["unconfirmed_attempts"] = int(record.get("unconfirmed_attempts", 0) or 0) + 1
        record.pop("portal_observed_at", None)

    if reward_type == "daily":
        record = h[pid]["daily"]
        if claimed_count > 0:
            record["last_claim"] = ist_now.isoformat()
            record["next_available"] = nr.isoformat()
            record["status"] = "claimed"
            record.pop("portal_observed_at", None)
            log(f"📝 Daily claim confirmed → next reset {nr.strftime('%I:%M %p IST')}")
        elif detected_cooldown is not None:
            # A live timer/Claimed state is portal evidence, not a bot click claim.
            record["next_available"] = nr.isoformat()
            record["status"] = "portal_claimed"
            record["portal_observed_at"] = ist_now.isoformat()
            log(f"📝 Daily portal state confirmed; suppressed until {nr.strftime('%I:%M %p IST')}")
        elif unconfirmed:
            mark_unconfirmed(record)
            log("⚠️ Daily claim remains unconfirmed; eligible for the next live recheck")
        elif attempted:
            lc = record.get("last_claim")
            if lc and datetime.fromisoformat(lc) >= get_last_daily_reset():
                log("📝 Daily — preserving previously confirmed claim")
            else:
                record["status"] = "unavailable"
                log("📝 Daily unavailable")

    elif reward_type == "store" and reward_index is not None:
        rk = f"reward_{reward_index}"
        record = h[pid]["store"].setdefault(
            rk, {"last_claim": None, "next_available": None, "status": "unknown"}
        )

        if reward_index == LEGACY_TEMP_STORE_REWARD_INDEX:
            # Legacy reward_4 state is retained for compatibility only.
            if claimed_count > 0:
                record["last_claim"] = ist_now.isoformat()
                record["next_available"] = None
                record["status"] = "claimed"
                log("📝 Legacy reward_4 history updated; dynamic promotions are stored independently")
            elif attempted or unconfirmed:
                log("📝 Temporary Store reward is not confirmed; it will be rechecked")
        else:
            if claimed_count > 0:
                record["last_claim"] = ist_now.isoformat()
                record["next_available"] = nr.isoformat()
                record["status"] = "claimed"
                record.pop("portal_observed_at", None)
                log(f"📝 Store {reward_index} claim confirmed → next reset {nr.strftime('%I:%M %p IST')}")
            elif detected_cooldown is not None:
                record["next_available"] = nr.isoformat()
                record["status"] = "portal_claimed"
                record["portal_observed_at"] = ist_now.isoformat()
                log(f"📝 Store {reward_index} portal state confirmed; suppressed until daily reset")
            elif unconfirmed:
                mark_unconfirmed(record)
                log(f"⚠️ Store reward_{reward_index} remains unconfirmed; eligible for the next live recheck")
            elif attempted:
                lc = record.get("last_claim")
                if lc and datetime.fromisoformat(lc) >= get_last_daily_reset():
                    log(f"📝 Store {reward_index} — preserving previously confirmed claim")
                else:
                    record["status"] = "unavailable"

    elif reward_type == "progression":
        record = h[pid]["progression"]
        record["last_visit"] = ist_now.isoformat()
        if claimed_count > 0:
            record["last_claim"] = ist_now.isoformat()
            record["last_count"] = claimed_count
            record["status"] = "claimed"
            record.pop("last_unconfirmed_at", None)
            log(f"📝 Progression claims portal-confirmed: {claimed_count}; last_visit updated")
        elif unconfirmed:
            record["status"] = "unconfirmed"
            record["last_unconfirmed_at"] = ist_now.isoformat()
            log("⚠️ Progression claim could not be confirmed; eligible for the next live recheck")
        else:
            record["status"] = "checked_no_claimable_reward"

    elif reward_type == "loyalty":
        record = h[pid].setdefault(
            "loyalty",
            {"last_claim": None, "next_available": None, "status": "unknown", "confirmed_tiers": []},
        )
        record.setdefault("confirmed_tiers", [])
        if claimed_count > 0:
            record["last_claim"] = ist_now.isoformat()
            record["last_count"] = int(claimed_count)
            record["next_available"] = None
            record["status"] = "claimed"
            record.pop("last_unconfirmed_at", None)
            log(f"📝 Loyalty same-tier Delivered confirmations: {claimed_count}")
        elif unconfirmed:
            record["status"] = "unconfirmed"
            record["last_unconfirmed_at"] = ist_now.isoformat()
            log("⚠️ Loyalty tier claim remains unconfirmed; it will be re-read live next cycle")
        elif detected_cooldown is not None:
            # Legacy compatibility only; card timers no longer gate the next visit.
            record["next_available"] = None
            record["status"] = "cooldown_detected"
            record["last_cooldown_observed_at"] = ist_now.isoformat()
        elif attempted:
            record["status"] = "checked_no_claimable_reward"
            record["last_checked_at"] = ist_now.isoformat()

    save_claim_history(h)
    return h


def get_reward_status(pid):
    h       = load_claim_history()
    ist_now = get_ist_time()
    lr      = get_last_daily_reset()
    nr      = get_next_daily_reset()

    if pid not in h:
        return {
            "daily_available": True, "daily_next": None, "daily_status": "unknown",
            "store_available": [True, True, True],
            "store_next": [None, None, None],
            "store_status": ["unknown", "unknown", "unknown"],
            "temp_store_available": True,
            "temp_store_status": "unknown",
            "loyalty_available": True, "loyalty_next": None, "loyalty_status": "unknown",
        }

    ph = h[pid]

    # Daily
    d_avail, d_next = True, None
    d_status = ph.get("daily", {}).get("status", "unknown")
    lc_d = ph.get("daily", {}).get("last_claim")
    na_d = ph.get("daily", {}).get("next_available")
    if d_status == "unconfirmed":
        d_avail, d_next = True, None
    elif lc_d and datetime.fromisoformat(lc_d) >= lr:
        d_avail, d_next, d_status = False, format_time_until(nr), "claimed"
    elif na_d:
        nt = datetime.fromisoformat(na_d)
        if ist_now < nt:
            d_avail, d_next = False, format_time_until(nt)

    # Established daily Store rewards — indices 1..3 reset at 05:30 IST.
    s_avail  = [True, True, True]
    s_next   = [None, None, None]
    s_status = ["unknown", "unknown", "unknown"]
    store_history = ph.get("store", {})
    for i in range(3):
        rk = f"reward_{i+1}"
        rd = store_history.get(rk, {})
        s_status[i] = rd.get("status", "unknown")
        lc_s = rd.get("last_claim")
        na_s = rd.get("next_available")
        if s_status[i] == "unconfirmed":
            s_avail[i], s_next[i] = True, None
        elif lc_s and datetime.fromisoformat(lc_s) >= lr:
            s_avail[i], s_next[i], s_status[i] = False, format_time_until(nr), "claimed"
        elif na_s:
            nt = datetime.fromisoformat(na_s)
            if ist_now < nt:
                s_avail[i], s_next[i] = False, format_time_until(nt)

    # Legacy reward_4 state is preserved for compatibility only. Dynamic promotions
    # are discovered from the live page and never use this record to suppress scanning.
    temp_record = store_history.get("reward_4", {})
    temp_status = temp_record.get("status", "unknown")
    temp_claimed = bool(temp_record.get("last_claim")) or temp_status in ("claimed", "portal_claimed")
    temp_available = not temp_claimed
    if temp_claimed:
        temp_status = "claimed" if temp_status != "portal_claimed" else "portal_claimed"

    # Loyalty tier eligibility must be read from the live page on each full
    # account visit. Account-level claim timestamps are history, not a safe
    # reason to suppress a newly unlocked tier.
    l_avail, l_next = True, None
    ld = ph.get("loyalty", {})
    l_status = ld.get("status", "unknown")

    return {
        "daily_available": d_avail, "daily_next": d_next, "daily_status": d_status,
        "store_available": s_avail, "store_next": s_next, "store_status": s_status,
        "temp_store_available": temp_available, "temp_store_status": temp_status,
        "loyalty_available": l_avail, "loyalty_next": l_next, "loyalty_status": l_status,
    }


def all_claimable_on_cooldown(pid, has_loyalty):
    """
    Returns True only when every claimable reward is on cooldown AND
    progression was visited within the last 4 hours.
    Loyalty uses only last_claim — never next_available alone (can be poisoned).
    """
    PROGRESSION_CHECK_WINDOW_HOURS = 4

    s = get_reward_status(pid)
    # Never smart-skip an ID whose temporary reward has not been claimed; its
    # availability can only be confirmed by checking that account's live Store card.
    if (not s["daily_available"] and not any(s["store_available"])
            and not s.get("temp_store_available", True)):
        h   = load_claim_history()
        ph  = h.get(pid, {})
        ist = get_ist_time()

        # Progression: must have been visited within 4h
        last_visit = ph.get("progression", {}).get("last_visit")
        if last_visit:
            age_h = (ist - datetime.fromisoformat(last_visit)).total_seconds() / 3600
            if age_h >= PROGRESSION_CHECK_WINDOW_HOURS:
                log(f"🔄 {pid}: progression not checked in {age_h:.1f}h — opening browser")
                return False
        else:
            return False  # never visited — must open browser

        # A Loyalty account always needs a live tier read. A qualifying purchase
        # may unlock another tier after a prior reward was claimed.
        if has_loyalty:
            return False
        return True

    return False


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 5 — CHROME DRIVER
# ═══════════════════════════════════════════════════════════════════════════════

def get_chrome_major_version():
    for binary in ["google-chrome", "google-chrome-stable", "chromium-browser", "chromium"]:
        try:
            res = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=5)
            if res.stdout.strip():
                v = int(res.stdout.strip().split()[-1].split(".")[0])
                log(f"🔍 Chrome v{v} detected via {binary}")
                return v
        except:
            continue
    log("⚠️ Chrome version detection failed — using uc auto-detect")
    return None


def create_driver():
    chrome_v = get_chrome_major_version()
    for attempt in range(3):
        try:
            opts = uc.ChromeOptions()
            if HEADLESS:
                opts.add_argument("--headless=new")
            opts.add_argument("--window-size=1920,1080")
            opts.add_argument("--no-sandbox")
            opts.add_argument("--disable-dev-shm-usage")
            opts.add_argument("--disable-blink-features=AutomationControlled")
            opts.add_argument("--disable-gpu")
            opts.add_argument("--disable-logging")
            opts.add_argument("--disable-notifications")
            opts.add_argument("--disable-popup-blocking")
            opts.add_argument("--remote-debugging-port=0")
            opts.add_experimental_option("prefs", {
                "profile.default_content_setting_values": {
                    "images": 2, "notifications": 2, "popups": 2
                }
            })
            kwargs = {"version_main": chrome_v} if chrome_v else {}
            driver = uc.Chrome(options=opts, use_subprocess=True, **kwargs)
            driver.set_page_load_timeout(30)
            driver.set_script_timeout(30)
            log(f"✅ Driver ready (Chrome v{chrome_v or 'auto'})")
            return driver
        except Exception as e:
            log(f"⚠️ Driver init attempt {attempt+1} failed: {str(e)[:100]}")
            time.sleep(2)
            if attempt == 2:
                raise


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 6 — BROWSER HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def bypass_cloudflare(driver):
    """Wait for a visible Cloudflare challenge using the shared DOM-aware detector.

    The bounded wait and existing checkbox interaction are preserved. A generic
    occurrence of the word "verifying" in bundled portal HTML is not sufficient
    to trigger a challenge wait.
    """
    try:
        if not _is_cloudflare_interstitial(
            driver,
            log_no_challenge=False,
            log_detected=False,
            inconclusive_as_detected=True,
        ):
            return

        log("🛡️ Visible Cloudflare challenge detected — waiting...")
        time.sleep(5)
        try:
            checkboxes = driver.find_elements(By.XPATH, "//input[@type='checkbox']")
            if checkboxes:
                checkboxes[0].click()
                time.sleep(3)
        except Exception as exc:
            log(f"⚠️ Cloudflare checkbox interaction unavailable ({type(exc).__name__}); continuing bounded wait")

        last_challenge_detected = True
        portal_host_reached = False
        for poll in range(1, 11):
            try:
                last_challenge_detected = _is_cloudflare_interstitial(
                    driver,
                    log_no_challenge=False,
                    log_detected=False,
                    inconclusive_as_detected=True,
                )
                current_url = str(driver.current_url or "").lower()
                portal_host_reached = "hub.vertigogames.co" in current_url
            except Exception as exc:
                log(f"⚠️ Cloudflare state poll {poll}/10 was inconclusive ({type(exc).__name__})")
                time.sleep(1)
                continue

            if not last_challenge_detected and portal_host_reached:
                log(f"✅ Cloudflare challenge cleared after {poll}/10 state checks")
                return
            time.sleep(1)

        if last_challenge_detected:
            log("⚠️ Cloudflare challenge remained visible after 10 state checks; no clearance was confirmed")
        else:
            log("⚠️ Cloudflare challenge markers cleared, but the portal host was not confirmed after 10 state checks")
    except Exception as exc:
        log(f"⚠️ Cloudflare wait diagnostics could not complete ({type(exc).__name__}); continuing without an unverified clearance claim")


def accept_cookies(driver):
    try:
        WebDriverWait(driver, 3).until(EC.element_to_be_clickable((
            By.XPATH,
            "//button[normalize-space()='Accept All' or contains(text(),'Accept') "
            "or contains(text(),'Allow') or contains(text(),'Consent')]"
        ))).click()
        time.sleep(0.3)
        log("✅ Cookies accepted")
    except:
        pass


_DISPLAY_NAME_CAPTURE_SCRIPT = r"""
/* CS_HUB_DISPLAY_NAME_CAPTURE_V2 */
const norm = value => String(value || '').replace(/\s+/g, ' ').trim();
const blocked = /^(?:critical strike(?: cs)?|online fps|official page|home|store|daily rewards|progression program|loyalty program|redeem code|content creator program|news|updates|events|achievements|about|faq|customer support|operated by aghanim|claim your daily rewards|iron|rp\s*\d+|menu)$/i;
const validName = value => {
  const text = norm(value);
  return !!(text.length >= 2 && text.length < 40 && !blocked.test(text)
    && !/^[0-9\s]+$/.test(text) && !/[\n\r/:]/.test(text) && /[\p{L}]/u.test(text));
};
const visible = el => {
  if (!el) return false;
  const r = el.getBoundingClientRect(), st = getComputedStyle(el);
  return !!(el.getClientRects().length && r.width > 0 && r.height > 0
    && st.display !== 'none' && st.visibility !== 'hidden' && Number(st.opacity || '1') > 0);
};
const directSelectors = [
  '[data-testid="username"]', '[data-testid="display-name"]',
  '[data-testid*="player-name"]', '[class*="username"]',
  '[class*="display-name"]', '[class*="player-name"]',
  '[class*="user-name"]', '[class*="nickname"]'
];
for (const selector of directSelectors) {
  for (const el of document.querySelectorAll(selector)) {
    if (!visible(el)) continue;
    const value = norm(el.innerText || el.textContent);
    if (validName(value)) return {name:value, source:'profile_name_selector', selector};
  }
}
const avatars = Array.from(document.querySelectorAll(
  'img[src*="avatar" i], img[src*="profile" i], img[alt*="avatar" i], img[alt*="profile" i]'
)).filter(visible);
const candidateSelector = 'h1,h2,h3,p,span,strong,bdi,div';
for (const avatar of avatars) {
  const ar = avatar.getBoundingClientRect();
  let root = avatar;
  for (let depth = 0; depth < 7 && root; depth++, root = root.parentElement) {
    const rr = root.getBoundingClientRect();
    if (rr.width > window.innerWidth * 0.85 || rr.height > window.innerHeight * 0.75) continue;
    const candidates = Array.from(root.querySelectorAll(candidateSelector)).filter(el => {
      if (!visible(el)) return false;
      const value = norm(el.innerText || el.textContent);
      if (!validName(value)) return false;
      const r = el.getBoundingClientRect();
      const dx = Math.abs((r.left + r.width/2) - (ar.left + ar.width/2));
      return dx <= Math.max(240, window.innerWidth * 0.18)
        && r.top >= ar.top - 24 && r.top <= ar.bottom + 190;
    }).map(el => {
      const r = el.getBoundingClientRect(), value = norm(el.innerText || el.textContent);
      const dx = Math.abs((r.left + r.width/2) - (ar.left + ar.width/2));
      const dy = Math.abs(r.top - (ar.bottom + 36));
      return {name:value, score:dx + dy * 0.8, depth};
    }).sort((a,b) => a.score - b.score || a.name.length - b.name.length);
    if (candidates.length) {
      return {name:candidates[0].name, source:'text_near_profile_avatar', depth};
    }
  }
}
// Last-resort scan is restricted to the profile area in the top-right corner.
const fallback = Array.from(document.querySelectorAll(candidateSelector)).filter(el => {
  if (!visible(el)) return false;
  const value = norm(el.innerText || el.textContent);
  if (!validName(value)) return false;
  const r = el.getBoundingClientRect();
  return r.left >= window.innerWidth * 0.66 && r.top >= 0
    && r.top <= window.innerHeight * 0.48
    && r.width <= Math.max(320, window.innerWidth * 0.28);
}).map(el => {
  const r = el.getBoundingClientRect();
  return {name:norm(el.innerText || el.textContent),
    score:Math.abs((r.left + r.width/2) - window.innerWidth * 0.84)
      + Math.abs(r.top - window.innerHeight * 0.16)};
}).sort((a,b) => a.score - b.score || a.name.length - b.name.length);
return fallback.length ? {name:fallback[0].name, source:'top_right_profile_fallback'} : null;
"""


def _normalize_display_name(value):
    """Reject blank or obvious portal labels while preserving legitimate IGN punctuation."""
    name = " ".join(str(value or "").split())
    if not (2 <= len(name) < 40) or name.isdigit():
        return None
    if any(char in name for char in ("/", ":", "\n", "\r")):
        return None
    blocked = {
        "critical strike", "critical strike cs", "online fps", "official page",
        "home", "store", "daily rewards", "progression program", "loyalty program",
        "redeem code", "content creator program", "news", "updates", "events",
        "achievements", "about", "faq", "customer support", "operated by aghanim",
        "claim your daily rewards", "iron", "menu",
    }
    folded = name.casefold()
    if folded in blocked or re.fullmatch(r"rp\s*\d+", folded):
        return None
    return name if any(char.isalpha() for char in name) else None


def capture_display_name(driver, *, attempts=5, poll_interval=0.35):
    """Poll the authenticated profile header briefly; return None if no credible IGN is visible."""
    try:
        attempts = max(1, min(8, int(attempts)))
    except (TypeError, ValueError, OverflowError):
        attempts = 5
    try:
        poll_interval = max(0.05, min(1.0, float(poll_interval)))
    except (TypeError, ValueError, OverflowError):
        poll_interval = 0.35

    last_error = None
    for attempt in range(attempts):
        try:
            result = driver.execute_script(_DISPLAY_NAME_CAPTURE_SCRIPT)
            candidate = result.get("name") if isinstance(result, dict) else result
            source = str(result.get("source") or "profile") if isinstance(result, dict) else "profile"
            display_name = _normalize_display_name(candidate)
            if display_name:
                log(f"👤 Display name captured: {display_name} (source={source})")
                return display_name
        except Exception as exc:
            last_error = type(exc).__name__
        if attempt + 1 < attempts:
            time.sleep(poll_interval)

    if last_error:
        log(f"⚠️ Display name capture unavailable after bounded polling ({last_error}); using cached name or masked ID")
    else:
        log("⚠️ Display name not yet present in the profile header after bounded polling; using cached name or masked ID")
    return None


def _find_player_id_element(driver):
    """Find the actual CS Hub player/User ID input, not unrelated text fields."""
    xpath = (
        "//input[not(translate(@type,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz')='hidden') "
        "and ("
        "contains(translate(normalize-space(@placeholder), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'user id') "
        "or contains(translate(normalize-space(@placeholder), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'player id') "
        "or translate(normalize-space(@name), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')='playerid' "
        "or translate(normalize-space(@id), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')='playerid' "
        "or contains(translate(normalize-space(@aria-label), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'user id') "
        "or contains(translate(normalize-space(@aria-label), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'player id')"
        ")]"
    )
    try:
        for element in driver.find_elements(By.XPATH, xpath):
            try:
                if element.is_displayed() and element.is_enabled():
                    return element
            except StaleElementReferenceException:
                continue
    except Exception:
        pass
    return None


def _find_exact_login_trigger(driver):
    """Find a visibly-labelled Login trigger. Never fall back to arbitrary buttons."""
    xpaths = [
        "//button[normalize-space(.)='Login' or normalize-space(.)='Log in' or normalize-space(.)='Sign in']",
        "//a[normalize-space(.)='Login' or normalize-space(.)='Log in' or normalize-space(.)='Sign in']",
        "//*[@role='button' and (normalize-space(.)='Login' or normalize-space(.)='Log in' or normalize-space(.)='Sign in')]",
    ]
    for xpath in xpaths:
        try:
            for element in driver.find_elements(By.XPATH, xpath):
                try:
                    if element.is_displayed() and element.is_enabled():
                        return element
                except StaleElementReferenceException:
                    continue
        except Exception:
            continue
    return None


def login_to_hub(driver, pid):
    """Open the real login UI, enter the supplied player ID, and verify submission."""
    log("🔐 Opening CS Hub login...")
    try:
        driver.get("https://hub.vertigogames.co/daily-rewards")
        bypass_cloudflare(driver)
        try:
            WebDriverWait(driver, 15).until(
                lambda d: d.execute_script("return document.readyState") in ("interactive", "complete")
            )
        except TimeoutException:
            log("⚠️ Page readiness wait timed out; inspecting the current page")

        accept_cookies(driver)

        # Some portal sessions show the User ID modal automatically. Check before clicking.
        id_field = _find_player_id_element(driver)
        if id_field is None:
            login_button = _find_exact_login_trigger(driver)
            if login_button is None:
                log("❌ No exact, visible Login control found; refusing to click an unrelated button")
                capture_login_diagnostics(driver, "exact_login_trigger_not_found", force=True)
                return False

            try:
                driver.execute_script(
                    "arguments[0].scrollIntoView({block:'center', inline:'nearest'});", login_button
                )
                login_button.click()
            except Exception as click_error:
                log(f"❌ Could not activate the Login control: {type(click_error).__name__}")
                capture_login_diagnostics(driver, "login_trigger_click_failed", force=True)
                return False

            try:
                id_field = WebDriverWait(driver, 12).until(
                    lambda d: _find_player_id_element(d) or False
                )
            except TimeoutException:
                log("❌ Login control was clicked, but the User ID form did not appear")
                capture_login_diagnostics(driver, "login_form_not_opened", force=True)
                return False

        try:
            id_field.clear()
            id_field.send_keys(pid)
        except Exception as input_error:
            log(f"❌ Could not enter the Player ID: {type(input_error).__name__}")
            capture_login_diagnostics(driver, "player_id_input_failed", force=True)
            return False
        log("✅ Player ID entered")  # Do not write the raw ID into logs.

        submit_xpath = (
            "//button[normalize-space(.)='Login' or normalize-space(.)='Submit' "
            "or normalize-space(.)='Continue' or normalize-space(.)='Log in']"
        )
        submitted = False
        try:
            buttons = driver.find_elements(By.XPATH, submit_xpath)
        except Exception:
            buttons = []
        for button in buttons:
            try:
                if button.is_displayed() and button.is_enabled():
                    button.click()
                    submitted = True
                    break
            except Exception:
                continue

        if not submitted:
            try:
                id_field.send_keys(Keys.RETURN)
                submitted = True
            except Exception:
                log("❌ Could not submit the Player ID form")
                capture_login_diagnostics(driver, "login_form_submit_failed", force=True)
                return False

        # Login should close the ID form and remove the signed-out Login trigger.
        # Do not infer success merely because a click or form submission was attempted.
        try:
            WebDriverWait(driver, 15).until(
                lambda d: _find_player_id_element(d) is None
                and _find_exact_login_trigger(d) is None
            )
        except TimeoutException:
            log("❌ Login state did not change after submitting the Player ID")
            capture_login_diagnostics(driver, "login_not_confirmed", force=True)
            return False

        log("✅ Login state changed; continuing to the rewards pages")
        return True

    except Exception as exc:
        log(f"❌ Login error: {type(exc).__name__}: {str(exc)[:180]}")
        capture_login_diagnostics(driver, "login_exception", force=True)
        return False

def close_popup(driver):
    """Use the shared, fail-closed popup policy on every reward page."""
    if not callable(getattr(driver, "execute_script", None)):
        raise RuntimeError("popup_guard_unavailable; refusing page interaction")
    ok, reason = dismiss_all_safe_popups(
        driver, log=log, max_popups=8, timeout=3.0, poll_interval=0.15
    )
    if not ok:
        log(f"⚠️ Reward page remains blocked by a popup; stopping this page flow: {reason}")
        raise RuntimeError(f"reward_page_popup_blocked:{str(reason)[:500]}")
    return True

def _dismiss_store_promotion_popups(driver):
    """Use the conservative shared guard before interacting with Store promotions."""
    if not callable(getattr(driver, "execute_script", None)):
        return False, "webdriver_popup_inspection_unavailable"
    return dismiss_all_safe_popups(driver, log=log, max_popups=8, timeout=2.5)
    
def physical_click(driver, el, *, allow_js_fallback=True):
    """Scroll and click; preserve the route used for optional diagnostics."""
    trace = {"method": "not_dispatched", "attempted": []}

    def store_trace():
        try:
            driver._last_physical_click_trace = dict(trace)
        except Exception:
            pass

    try:
        driver.execute_script(
            "arguments[0].scrollIntoView({behavior:'smooth',block:'center'});", el)
        time.sleep(0.5)
        trace["attempted"].append("webdriver_element_click")
        el.click()
        trace["method"] = "webdriver_element_click"
        store_trace()
        return True
    except Exception as webdriver_exc:
        trace["webdriver_error"] = type(webdriver_exc).__name__
        try:
            trace["attempted"].append("action_chains_click")
            ActionChains(driver).move_to_element(el).click().perform()
            trace["method"] = "action_chains_click"
            store_trace()
            return True
        except Exception as action_exc:
            trace["action_chains_error"] = type(action_exc).__name__
            if not allow_js_fallback:
                store_trace()
                return False
            try:
                trace["attempted"].append("javascript_click_fallback")
                driver.execute_script("arguments[0].click();", el)
                trace["method"] = "javascript_click_fallback"
                store_trace()
                return True
            except Exception as js_exc:
                trace["javascript_error"] = type(js_exc).__name__
                store_trace()
                return False



# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 7 — TIMER DETECTION (JS DOM)
# ═══════════════════════════════════════════════════════════════════════════════

def detect_daily_timer_js(driver):
    try:
        res = driver.execute_script("""
            function getNum(el){return parseInt((el.innerText||el.textContent||'').trim())||0;}
            let leafs=Array.from(document.querySelectorAll('*')).filter(e=>e.children.length===0);
            for(let el of leafs){
                let t=(el.innerText||'').trim().toLowerCase();
                if(t==='next reward in'||t==='next in'||t==='next reward'){
                    let c=el.parentElement;
                    for(let d=0;d<6&&c;d++){
                        let nums=Array.from(c.querySelectorAll('*')).filter(e=>{
                            let tx=(e.innerText||'').trim();
                            return /^\\d+$/.test(tx)&&e.children.length===0;
                        });
                        if(nums.length>=2){
                            let h=getNum(nums[0]),m=getNum(nums[1]);
                            if(h>0||m>0) return h+'h '+m+'m';
                        }
                        c=c.parentElement;
                    }
                }
            }
            return null;
        """)
        if res:
            d = parse_timer_text(res)
            if d and d.total_seconds() > 60:
                log(f"🔍 Daily timer: {res}")
                return d
    except Exception as e:
        log(f"⚠️ Daily timer JS error: {e}")
    return None


def detect_store_timers_js(driver):
    result = {}
    try:
        res = driver.execute_script("""
            var anchors={
                1:['gold (daily)','gold(daily)','5 gold','gold daily'],
                2:['cash (daily)','cash(daily)','500 cash','cash daily'],
                3:['luckyloon (daily)','luckyloon(daily)','10 luckyloon','luckyloon daily']
            };
            function findCard(kws){
                var els=Array.from(document.querySelectorAll('*'));
                var lbl=null;
                for(var i=0;i<els.length;i++){
                    var own=Array.from(els[i].childNodes)
                        .filter(n=>n.nodeType===3).map(n=>n.textContent).join('').trim().toLowerCase();
                    if(kws.some(k=>own.includes(k))&&own.length<35){lbl=els[i];break;}
                }
                if(!lbl)return 'not_found';
                var node=lbl;
                for(var d=0;d<15;d++){
                    node=node.parentElement;
                    if(!node||node===document.body)break;
                    if((node.innerText||'').toLowerCase().includes('next in')){
                        var ch=Array.from(node.querySelectorAll('*'));
                        for(var j=0;j<ch.length;j++){
                            var own2=Array.from(ch[j].childNodes)
                                .filter(n=>n.nodeType===3).map(n=>n.textContent).join('').trim();
                            if(own2.toLowerCase().includes('next in')&&own2.length<50)
                                return 'timer:'+(ch[j].innerText||ch[j].textContent||'').trim();
                        }
                        return 'timer:unknown';
                    }
                    if(d>=4){
                        var btns=node.querySelectorAll('button');
                        for(var b=0;b<btns.length;b++)
                            if((btns[b].innerText||'').trim().toLowerCase()==='free')return 'free';
                    }
                }
                return 'free';
            }
            var r={};
            for(var k in anchors)r[k]=findCard(anchors[k]);
            return r;
        """)
        if res:
            NAMES = {1:"Gold", 2:"Cash", 3:"Luckyloon"}
            for k, status in res.items():
                n = int(k)
                if status.startswith('timer:'):
                    txt = status[6:]
                    if txt != 'unknown':
                        d = parse_timer_text(txt)
                        if d and d.total_seconds() > 60:
                            result[n] = d
                            log(f"🔍 Store {NAMES[n]}: cooldown ({txt})")
                elif status == 'free':
                    log(f"🔍 Store {NAMES.get(n,n)}: Free")
    except Exception as e:
        log(f"⚠️ Store timer JS error: {e}")
    return result


def detect_loyalty_timer_js(driver):
    """
    Detects a real loyalty TIER cooldown timer.
    Searches inside [data-slider-item-id] tier cards first to avoid
    picking up Store Bonus 'Next in' timers from the page bottom.
    """
    try:
        res = driver.execute_script("""
            // First pass: tier card containers only
            var cards = Array.from(document.querySelectorAll('[data-slider-item-id]'));
            for(var i=0; i<cards.length; i++){
                var cardText = (cards[i].innerText||'').toLowerCase();
                if(cardText.includes('next in') && !cardText.includes('claim')){
                    var spans = Array.from(cards[i].querySelectorAll('*'));
                    for(var j=0; j<spans.length; j++){
                        var own = Array.from(spans[j].childNodes)
                            .filter(function(n){return n.nodeType===3;})
                            .map(function(n){return n.textContent;}).join('').trim();
                        if(own.toLowerCase().includes('next in') && own.length < 60)
                            return own;
                    }
                }
            }
            // Second pass: page-wide, skip Store Bonus context
            var els = Array.from(document.querySelectorAll('*'));
            for(var k=0; k<els.length; k++){
                var ownText = Array.from(els[k].childNodes)
                    .filter(function(n){return n.nodeType===3;})
                    .map(function(n){return n.textContent;}).join('').trim();
                if(ownText.toLowerCase().includes('next in') && ownText.length < 60){
                    var node = els[k].parentElement, isStore = false;
                    for(var d=0; d<6&&node; d++){
                        if((node.innerText||'').toLowerCase().includes('store bonus')){
                            isStore=true; break;
                        }
                        node = node.parentElement;
                    }
                    if(!isStore) return ownText;
                }
            }
            return null;
        """)
        if res:
            d = parse_timer_text(res)
            if d and d.total_seconds() > 60:
                log(f"🔍 Loyalty timer (tier): {res}")
                return d
    except Exception as e:
        log(f"⚠️ Loyalty timer JS error: {e}")
    return None


def detect_page_cooldowns(driver, pid, page_type):
    if page_type == "daily":
        d = detect_daily_timer_js(driver)
        if d and d.total_seconds() > 60:
            update_claim_history(pid, "daily", detected_cooldown=d)
    elif page_type == "store":
        tmap = detect_store_timers_js(driver)
        for card_n, d in tmap.items():
            if d is not None:
                update_claim_history(pid, "store", reward_index=card_n, detected_cooldown=d)
    elif page_type == "loyalty":
        d = detect_loyalty_timer_js(driver)
        if d and d.total_seconds() > 60:
            update_claim_history(pid, "loyalty", detected_cooldown=d)


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 8 — CLAIMING FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════

def _capture_daily_claim_diagnostic(driver, stage, attempt=None, click_trace=None):
    """Capture browser evidence in memory; files are written only for unconfirmed Daily claims."""
    metadata = {
        "stage": str(stage),
        "attempt": attempt,
        "captured_at_utc": datetime.utcnow().isoformat(timespec="milliseconds") + "Z",
        "url": "",
        "title": "",
    }
    try:
        metadata["url"] = str(getattr(driver, "current_url", "") or "")
    except Exception as exc:
        metadata["url_error"] = type(exc).__name__
    try:
        metadata["title"] = str(getattr(driver, "title", "") or "")
    except Exception as exc:
        metadata["title_error"] = type(exc).__name__
    if click_trace:
        metadata["click_trace"] = click_trace
    for attribute, key in (
        ("_last_daily_target_trace", "daily_target"),
        ("_last_daily_popup_guard", "popup_guard"),
    ):
        try:
            value = getattr(driver, attribute, None)
            if isinstance(value, dict):
                metadata[key] = value
        except Exception:
            pass

    try:
        page_snapshot = driver.execute_script(r"""
            const controls = Array.from(document.querySelectorAll('button,[role="button"]'));
            const norm = value => (value || '').replace(/\s+/g, ' ').trim();
            const visible = el => {
                if (!el) return false;
                const style = getComputedStyle(el), rect = el.getBoundingClientRect();
                return !!(el.getClientRects().length && style.display !== 'none'
                    && style.visibility !== 'hidden' && Number(style.opacity || '1') > 0
                    && rect.width > 0 && rect.height > 0);
            };
            const bodyText = norm(document.body && document.body.innerText);
            const lines = (document.body && document.body.innerText || '')
                .split(/\n+/).map(line => norm(line)).filter(Boolean);
            const dailyButtons = Array.from(document.querySelectorAll(
                'button[data-variant="component-daily-reward"],[role="button"][data-variant="component-daily-reward"]'
            ));
            const dailyClaims = dailyButtons.filter(el =>
                norm(el.innerText || el.textContent).toLowerCase() === 'claim'
            );
            const inViewport = rect => rect.bottom > 0 && rect.right > 0
                && rect.top < window.innerHeight && rect.left < window.innerWidth;
            const dialogs = Array.from(document.querySelectorAll(
                '[role="dialog"],[aria-modal="true"],[class*="modal"],[class*="Modal"]'
            )).filter(visible).slice(0, 5).map(el => ({
                text:norm(el.innerText || el.textContent).slice(0, 220),
                class_name:String(el.className || '').slice(0, 120),
                role:el.getAttribute('role'),
                aria_modal:el.getAttribute('aria-modal')
            }));
            return {
                total_button_count:controls.length,
                claim_button_count:controls.filter(el =>
                    norm(el.innerText || el.textContent).toLowerCase() === 'claim').length,
                daily_component_button_count:dailyButtons.length,
                daily_claim_candidate_count:dailyClaims.length,
                daily_claim_candidates:dailyClaims.slice(0, 8).map(el => {
                    const rect = el.getBoundingClientRect();
                    const x = Math.max(0, Math.min(window.innerWidth - 1, rect.left + rect.width/2));
                    const y = Math.max(0, Math.min(window.innerHeight - 1, rect.top + rect.height/2));
                    const top = document.elementFromPoint(x, y);
                    return {
                        text:norm(el.innerText || el.textContent),
                        enabled:!el.disabled && el.getAttribute('aria-disabled') !== 'true',
                        in_viewport:inViewport(rect),
                        unobstructed:!!(top && (top === el || el.contains(top))),
                        bounding_box:{
                            x:Math.round(rect.x), y:Math.round(rect.y),
                            width:Math.round(rect.width), height:Math.round(rect.height)
                        },
                        outer_html_excerpt:(el.outerHTML || '').slice(0, 1000)
                    };
                }),
                dialogs,
                viewport:{
                    width:window.innerWidth, height:window.innerHeight,
                    scroll_x:window.scrollX, scroll_y:window.scrollY
                },
                buttons:controls.slice(0, 50).map((el,index) => {
                    const rect = el.getBoundingClientRect(), label = norm(el.innerText || el.textContent);
                    return {
                        index, tag:el.tagName.toLowerCase(), role:el.getAttribute('role'),
                        text:label.slice(0,240), visible:visible(el), in_viewport:inViewport(rect),
                        enabled:!el.disabled && el.getAttribute('aria-disabled') !== 'true',
                        disabled_property:!!el.disabled, aria_disabled:el.getAttribute('aria-disabled'),
                        bounding_box:{
                            x:Math.round(rect.x), y:Math.round(rect.y),
                            width:Math.round(rect.width), height:Math.round(rect.height)
                        },
                        outer_html_excerpt:(el.outerHTML || '').slice(0,1200)
                    };
                }),
                visible_page_text:bodyText.slice(0,5000),
                timer_text_lines:lines.filter(line =>
                    /daily|next in|next reward|cooldown|claimed|claim/i.test(line)
                ).slice(0,40)
            };
        """)
        if isinstance(page_snapshot, dict):
            metadata.update(page_snapshot)
        else:
            metadata["dom_capture_error"] = "unexpected_snapshot_type"
    except Exception as exc:
        metadata["dom_capture_error"] = type(exc).__name__

    screenshot = None
    try:
        screenshot = driver.get_screenshot_as_png()
        if not isinstance(screenshot, (bytes, bytearray)):
            screenshot = None
            metadata["screenshot_error"] = "unexpected_screenshot_type"
    except Exception as exc:
        metadata["screenshot_error"] = type(exc).__name__
    metadata["screenshot_captured"] = screenshot is not None
    return {"metadata": metadata, "screenshot": bytes(screenshot) if screenshot is not None else None}


def _persist_daily_claim_diagnostics(pid, evidence, failure_reason):
    """Persist collected evidence only after a Daily claim remains unconfirmed."""
    if not evidence:
        return None
    try:
        os.makedirs(DAILY_CLAIM_DIAGNOSTICS_DIR, exist_ok=True)
        player_last4 = str(pid)[-4:]
        run_id = re.sub(r"[^A-Za-z0-9_-]", "", os.getenv("GITHUB_RUN_ID", "local")) or "local"
        run_attempt = re.sub(r"[^A-Za-z0-9_-]", "", os.getenv("GITHUB_RUN_ATTEMPT", "1")) or "1"
        stamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S%fZ")
        basename = f"daily-{player_last4}-{run_id}-a{run_attempt}-{stamp}"
        stages = []

        for index, item in enumerate(evidence, start=1):
            metadata = dict(item.get("metadata") or {})
            screenshot = item.get("screenshot")
            stage = re.sub(r"[^A-Za-z0-9_-]", "_", str(metadata.get("stage") or f"stage-{index}"))
            screenshot_name = None
            if isinstance(screenshot, (bytes, bytearray)):
                screenshot_name = f"{basename}-{index:02d}-{stage}.png"
                screenshot_path = os.path.join(DAILY_CLAIM_DIAGNOSTICS_DIR, screenshot_name)
                with open(screenshot_path, "wb") as image_file:
                    image_file.write(bytes(screenshot))
            metadata["screenshot_file"] = screenshot_name
            stages.append(metadata)

        payload = {
            "schema_version": 1,
            "player_id_last4": player_last4,
            "run_id": run_id,
            "run_attempt": run_attempt,
            "failure_reason": str(failure_reason)[:300],
            "captured_at_utc": datetime.utcnow().isoformat(timespec="milliseconds") + "Z",
            "stages": stages,
        }
        json_path = os.path.join(DAILY_CLAIM_DIAGNOSTICS_DIR, f"{basename}.json")
        with open(json_path, "w", encoding="utf-8") as json_file:
            json.dump(payload, json_file, indent=2, ensure_ascii=False)
        return json_path
    except Exception as exc:
        log(f"⚠️ Could not persist Daily claim diagnostics: {type(exc).__name__}: {str(exc)[:120]}")
        return None


def _daily_claim_is_already_visible_as_claimed(driver):
    """Recognize a manually-claimed Daily card even if its timer is unavailable."""
    try:
        return bool(driver.execute_script(r"""
            const norm = s => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
            const visible = el => {
                if (!el) return false;
                const st = getComputedStyle(el), r = el.getBoundingClientRect();
                return !!(el.getClientRects().length && st.display !== 'none'
                    && st.visibility !== 'hidden' && r.width > 0 && r.height > 0);
            };
            const buttons = Array.from(document.querySelectorAll('button,[role="button"]'));
            for (const button of buttons) {
                const label = norm(button.innerText || button.textContent);
                if (!visible(button) || !['claimed', 'already claimed'].includes(label)) continue;
                let node = button;
                for (let depth = 0; depth < 6 && node; depth++, node = node.parentElement) {
                    const text = norm(node.innerText || node.textContent);
                    if (text.length > 900) continue;
                    if (text.includes('daily reward') || text.includes('next reward in')) return true;
                }
            }
            return false;
        """))
    except Exception as exc:
        log(f"⚠️ Could not inspect Daily Claimed button: {type(exc).__name__}")
        return False


def _find_daily_claim_button(driver):
    """Find only an enabled Daily-reward component button, never Store Bonus controls."""
    try:
        result = driver.execute_script(r"""
            const norm = s => (s || '').replace(/\s+/g, ' ').trim();
            const visible = el => {
                if (!el) return false;
                const st = getComputedStyle(el), r = el.getBoundingClientRect();
                return !!(el.isConnected && el.getClientRects().length
                    && st.display !== 'none' && st.visibility !== 'hidden'
                    && Number(st.opacity || '1') > 0 && r.width > 0 && r.height > 0);
            };
            const text = el => norm(el && (el.innerText || el.textContent));
            const blockers = Array.from(document.querySelectorAll(
                '[role="dialog"],[aria-modal="true"],[class*="modal"],[class*="Modal"]'
            )).filter(visible);
            if (blockers.length) {
                return {status:'blocked', reason:'visible_dialog_present', blocker_count:blockers.length};
            }
            const dailyButtons = Array.from(document.querySelectorAll(
                'button[data-variant="component-daily-reward"],[role="button"][data-variant="component-daily-reward"]'
            )).filter(visible);
            const available = dailyButtons.filter(b =>
                text(b).toLowerCase() === 'claim'
                && !b.disabled && b.getAttribute('aria-disabled') !== 'true'
            );
            const cardText = button => {
                let node = button;
                for (let depth = 0; depth < 8 && node; depth++, node = node.parentElement) {
                    const value = text(node);
                    if (value && value.length <= 500
                        && (/extra reward/i.test(value) || /\bday\s+\d+\b/i.test(value))) {
                        return value.slice(0, 420);
                    }
                }
                return '';
            };
            const targetTrace = (button, extraPriority) => ({
                selector:'button[data-variant="component-daily-reward"]',
                index:dailyButtons.indexOf(button),
                card_text:cardText(button),
                button_text:text(button),
                button_html:(button.outerHTML || '').slice(0, 1200),
                available_count:available.length,
                extra_reward_priority:!!extraPriority
            });
            if (available.length > 1) {
                const extra = available.filter(b => /extra reward/i.test(cardText(b)));
                if (extra.length === 1) {
                    return {status:'available', button:extra[0], target:targetTrace(extra[0], true)};
                }
                return {status:'ambiguous', reason:'multiple_daily_claim_buttons', available_count:available.length};
            }
            if (available.length === 1) {
                const button = available[0];
                return {
                    status:'available', button,
                    target:targetTrace(button, /extra reward/i.test(cardText(button)))
                };
            }
            const allDailyClaimed = dailyButtons.length > 0 && dailyButtons.every(b =>
                ['claimed','already claimed'].includes(text(b).toLowerCase())
            );
            return {
                status:allDailyClaimed ? 'claimed' : 'not_found',
                daily_button_count:dailyButtons.length,
                claimed_button_count:dailyButtons.filter(b =>
                    ['claimed','already claimed'].includes(text(b).toLowerCase())
                ).length
            };
        """)
        if not isinstance(result, dict):
            return None, "error"
        trace = result.get("target") if isinstance(result.get("target"), dict) else result
        try:
            driver._last_daily_target_trace = dict(trace)
        except Exception:
            pass
        return result.get("button"), str(result.get("status") or "error")
    except Exception as exc:
        log(f"⚠️ Daily claim button lookup failed: {type(exc).__name__}")
        return None, "error"


def _dismiss_daily_reward_popups(driver):
    """Clear safely dismissible portal dialogs; fail closed if any blocker is ambiguous."""
    if not callable(getattr(driver, "execute_script", None)):
        # Test doubles are not live portal pages.
        return True, "non-browser test double"
    ok, reason = dismiss_all_safe_popups(
        driver, log=log, max_popups=8, timeout=3.0, poll_interval=0.15
    )
    try:
        driver._last_daily_popup_guard = {"ok":bool(ok), "reason":str(reason)[:1800]}
    except Exception:
        pass
    if not ok:
        log(f"⚠️ Daily page is blocked by a popup that could not be safely dismissed: {reason}")
    return bool(ok), str(reason)


_DAILY_TARGET_READY_SCRIPT = r"""
/* CS_HUB_DAILY_TARGET_READY_V1 */
const el = arguments[0];
if (!el || !el.isConnected) return {ready:false, reason:'target_detached'};
const r = el.getBoundingClientRect(), s = getComputedStyle(el);
const visible = !!(el.getClientRects().length && r.width > 0 && r.height > 0
  && s.display !== 'none' && s.visibility !== 'hidden'
  && Number(s.opacity || '1') > 0);
const fullyInViewport = r.top >= 0 && r.left >= 0
  && r.bottom <= window.innerHeight && r.right <= window.innerWidth;
const x = Math.max(0, Math.min(window.innerWidth - 1, r.left + r.width/2));
const y = Math.max(0, Math.min(window.innerHeight - 1, r.top + r.height/2));
const top = visible ? document.elementFromPoint(x, y) : null;
const unobstructed = !!(top && (top === el || el.contains(top)));
const dialogs = Array.from(document.querySelectorAll(
  '[role="dialog"],[aria-modal="true"],[class*="modal"],[class*="Modal"]'
)).filter(node => {
  const rr = node.getBoundingClientRect(), st = getComputedStyle(node);
  return !!(node.getClientRects().length && rr.width > 0 && rr.height > 0
    && st.display !== 'none' && st.visibility !== 'hidden'
    && Number(st.opacity || '1') > 0);
});
return {
  ready:visible && fullyInViewport && unobstructed && dialogs.length === 0
    && !el.disabled && el.getAttribute('aria-disabled') !== 'true',
  reason:!visible ? 'target_not_visible'
    : dialogs.length ? 'blocking_dialog_present'
    : !fullyInViewport ? 'target_outside_viewport'
    : !unobstructed ? 'target_obscured_at_click_point'
    : (el.disabled || el.getAttribute('aria-disabled') === 'true')
      ? 'target_disabled' : 'ready',
  rect:{x:Math.round(r.x),y:Math.round(r.y),width:Math.round(r.width),height:Math.round(r.height)},
  viewport:{width:window.innerWidth,height:window.innerHeight,scroll_x:window.scrollX,scroll_y:window.scrollY},
  hit_test:top ? {tag:top.tagName.toLowerCase(),text:(top.innerText||top.textContent||'').replace(/\s+/g,' ').trim().slice(0,100)} : null,
  blocker_count:dialogs.length
};
"""


def _prepare_daily_claim_target(driver, button, *, timeout=3.5):
    """Instant-scroll the exact Daily CTA and wait for an unobstructed viewport hit test."""
    if not callable(getattr(driver, "execute_script", None)):
        return True, {"ready":True,"reason":"non-browser test double"}
    trace = {"scroll_behavior":"auto","method":"scroll_into_view"}
    try:
        driver.execute_script(
            "arguments[0].scrollIntoView({behavior:'auto',block:'center',inline:'nearest'});",
            button,
        )
        deadline = time.monotonic() + max(0.2, min(6.0, float(timeout)))
        last = None
        while time.monotonic() < deadline:
            last = driver.execute_script(_DAILY_TARGET_READY_SCRIPT, button)
            if isinstance(last, dict):
                trace.update(last)
                try:
                    driver._last_daily_target_trace = {
                        **dict(getattr(driver, "_last_daily_target_trace", {}) or {}),
                        "viewport_check":trace
                    }
                except Exception:
                    pass
                if last.get("ready"):
                    return True, trace
                if last.get("reason") in ("blocking_dialog_present","target_detached","target_disabled"):
                    return False, trace
            time.sleep(0.12)
        if isinstance(last, dict):
            trace.update(last)
        trace.setdefault("reason","viewport_wait_timeout")
        return False, trace
    except Exception as exc:
        trace["error"] = type(exc).__name__
        trace["reason"] = "viewport_preparation_failed"
        return False, trace


def _click_daily_claim_target(driver, button):
    """Native click only. Daily claims never use ActionChains or JavaScript click fallbacks."""
    trace = {"method":"not_dispatched","attempted":[]}
    try:
        trace["attempted"].append("webdriver_element_click")
        button.click()
        trace["method"] = "webdriver_element_click"
        try:
            driver._last_physical_click_trace = dict(trace)
        except Exception:
            pass
        return True
    except Exception as exc:
        trace["webdriver_error"] = type(exc).__name__
        try:
            driver._last_physical_click_trace = dict(trace)
        except Exception:
            pass
        return False


def _daily_portal_confirms_claim(driver):
    """Confirm Daily completion from its own live CTA; unrelated blockers never count as claimed."""
    button, state = _find_daily_claim_button(driver)
    if state == "available" and button is not None:
        return False
    if state == "claimed":
        return True
    if state in ("blocked", "ambiguous"):
        return False
    try:
        timer = detect_daily_timer_js(driver)
        if timer and timer.total_seconds() > 60:
            return True
    except Exception:
        pass
    return _daily_claim_is_already_visible_as_claimed(driver)


def _wait_for_daily_claim_confirmation(driver, timeout=6.0, poll_interval=0.5):
    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        if _daily_portal_confirms_claim(driver):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(max(0.05, float(poll_interval)))


def _capture_daily_failure_stage(driver, evidence, stage, attempt, reason=None, click_trace=None):
    captured = _capture_daily_claim_diagnostic(
        driver, stage, attempt=attempt, click_trace=click_trace
    )
    if reason:
        captured.setdefault("metadata", {})["guard_reason"] = str(reason)[:1800]
    evidence.append(captured)
    return captured


def claim_daily_rewards(driver, pid, *, max_attempts=2):
    """Claim the exact Daily reward CTA only after popup and viewport safety checks."""
    log("🎁 Checking Daily Rewards against live portal state...")
    diagnostic_evidence = []
    try:
        max_attempts = max(1, min(2, int(max_attempts)))
    except (TypeError, ValueError, OverflowError):
        max_attempts = 2
    try:
        driver.get("https://hub.vertigogames.co/daily-rewards")
        bypass_cloudflare(driver)
        time.sleep(2)

        popup_ok, popup_reason = _dismiss_daily_reward_popups(driver)
        if not popup_ok:
            _capture_daily_failure_stage(
                driver, diagnostic_evidence, "initial_popup_blocked", 0, popup_reason
            )
            log("🚩 Daily claim deferred: popup could not be safely dismissed")
            update_claim_history(pid, "daily", unconfirmed=True)
            _persist_daily_claim_diagnostics(pid, diagnostic_evidence, "daily_initial_popup_blocked")
            return 0, False, True

        # Do not trust local history as proof. The live Daily page is authoritative.
        if _daily_portal_confirms_claim(driver):
            record_preexisting_portal_claim(
                driver, pid, "daily", "daily", "Daily Reward", "daily_initial_portal_state"
            )
            update_claim_history(pid, "daily", detected_cooldown=timedelta(seconds=61))
            log("⏩ Daily: portal confirms already claimed/on cooldown")
            driver.save_screenshot(f"daily_{pid}.png")
            return 0, True, False

        button, state = _find_daily_claim_button(driver)
        if state != "available" or button is None:
            _capture_daily_failure_stage(
                driver, diagnostic_evidence, "initial_state_unconfirmed", 0, state
            )
            update_claim_history(pid, "daily", unconfirmed=True)
            log(f"⚠️ Daily state could not be established (portal_state={state}); leaving it retryable")
            _persist_daily_claim_diagnostics(pid, diagnostic_evidence, f"initial_portal_state_unconfirmed:{state}")
            driver.save_screenshot(f"daily_{pid}.png")
            return 0, False, True

        for attempt in range(max_attempts):
            # Check/dismiss any overlay before resolving the actual Daily component CTA.
            popup_ok, popup_reason = _dismiss_daily_reward_popups(driver)
            if not popup_ok:
                _capture_daily_failure_stage(
                    driver, diagnostic_evidence, "popup_blocked_before_click", attempt + 1,
                    popup_reason
                )
                break

            button, state = _find_daily_claim_button(driver)
            if state == "claimed" or _daily_portal_confirms_claim(driver):
                update_claim_history(pid, "daily", detected_cooldown=timedelta(seconds=61))
                driver.save_screenshot(f"daily_{pid}.png")
                return 0, True, False
            if state != "available" or button is None:
                _capture_daily_failure_stage(
                    driver, diagnostic_evidence, "target_not_found_before_click", attempt + 1, state
                )
                break

            target_ready, target_trace = _prepare_daily_claim_target(driver, button)
            if not target_ready:
                _capture_daily_failure_stage(
                    driver, diagnostic_evidence, "target_not_ready", attempt + 1,
                    target_trace.get("reason")
                )
                log(f"🚩 Daily click deferred: target not safely interactable ({target_trace.get('reason')})")
                break

            # Scrolling may reveal a delayed popup. Clear it, then re-resolve/re-check
            # the exact Daily component CTA; never use a stale or covered element.
            popup_ok, popup_reason = _dismiss_daily_reward_popups(driver)
            if not popup_ok:
                _capture_daily_failure_stage(
                    driver, diagnostic_evidence, "popup_blocked_after_scroll", attempt + 1,
                    popup_reason
                )
                break

            button, state = _find_daily_claim_button(driver)
            if state != "available" or button is None:
                if state == "claimed" or _daily_portal_confirms_claim(driver):
                    update_claim_history(pid, "daily", detected_cooldown=timedelta(seconds=61))
                    driver.save_screenshot(f"daily_{pid}.png")
                    return 0, True, False
                _capture_daily_failure_stage(
                    driver, diagnostic_evidence, "target_changed_after_scroll", attempt + 1, state
                )
                break

            target_ready, target_trace = _prepare_daily_claim_target(driver, button)
            if not target_ready:
                _capture_daily_failure_stage(
                    driver, diagnostic_evidence, "target_not_ready_after_popup_check", attempt + 1,
                    target_trace.get("reason")
                )
                break

            pre_click_evidence = _capture_daily_claim_diagnostic(
                driver, "pre_click", attempt=attempt + 1
            )
            diagnostic_evidence.append(pre_click_evidence)
            clicked = bool(_click_daily_claim_target(driver, button))
            click_trace = dict(getattr(driver, "_last_physical_click_trace", {}) or {})
            pre_click_evidence["metadata"]["click_trace"] = click_trace
            if clicked:
                log(f"🖱️ Daily native click dispatched (attempt {attempt + 1}); awaiting portal confirmation")
            else:
                log(f"⚠️ Daily native click was not dispatched (attempt {attempt + 1}); no fallback click attempted")

            if _wait_for_daily_claim_confirmation(driver):
                if clicked:
                    update_claim_history(pid, "daily", claimed_count=1)
                    log("✅ Daily claim confirmed by portal")
                    driver.save_screenshot(f"daily_{pid}.png")
                    return 1, False, False
                update_claim_history(pid, "daily", detected_cooldown=timedelta(seconds=61))
                log("✅ Daily portal state changed to claimed; native dispatch result was ambiguous")
                driver.save_screenshot(f"daily_{pid}.png")
                return 0, True, False

            diagnostic_evidence.append(
                _capture_daily_claim_diagnostic(
                    driver, "post_click_unconfirmed", attempt=attempt + 1,
                    click_trace=click_trace,
                )
            )

            # A second attempt is permitted only after a fresh page read, a cleared
            # popup stack, exact target resolution, and another viewport verification.
            if attempt + 1 < max_attempts:
                try:
                    driver.refresh()
                    bypass_cloudflare(driver)
                    time.sleep(1.5)
                except Exception as refresh_exc:
                    log(f"⚠️ Daily refresh before retry failed: {type(refresh_exc).__name__}")
                    _capture_daily_failure_stage(
                        driver, diagnostic_evidence, "refresh_error", attempt + 1,
                        type(refresh_exc).__name__,
                        click_trace={"refresh_error": type(refresh_exc).__name__},
                    )
                    break

                popup_ok, popup_reason = _dismiss_daily_reward_popups(driver)
                if not popup_ok:
                    _capture_daily_failure_stage(
                        driver, diagnostic_evidence, "popup_blocked_after_refresh", attempt + 1,
                        popup_reason
                    )
                    break

                _capture_daily_failure_stage(driver, diagnostic_evidence, "post_refresh", attempt + 1)
                fresh_button, fresh_state = _find_daily_claim_button(driver)
                if fresh_state == "claimed" or _daily_portal_confirms_claim(driver):
                    update_claim_history(pid, "daily", detected_cooldown=timedelta(seconds=61))
                    driver.save_screenshot(f"daily_{pid}.png")
                    return 0, True, False
                if fresh_state == "available" and fresh_button is not None:
                    fresh_ready, fresh_trace = _prepare_daily_claim_target(driver, fresh_button)
                    if fresh_ready:
                        log("⚠️ Daily remains claimable after refresh and popup clearance; one retry will follow")
                        continue
                    _capture_daily_failure_stage(
                        driver, diagnostic_evidence, "retry_target_not_ready", attempt + 1,
                        fresh_trace.get("reason")
                    )
            break

        update_claim_history(pid, "daily", unconfirmed=True)
        log("⚠️ Daily claim was not confirmed by the portal; exact target remains retryable")
        diagnostic_path = _persist_daily_claim_diagnostics(
            pid, diagnostic_evidence, "daily_click_not_confirmed_after_allowed_attempts"
        )
        if diagnostic_path:
            log(f"🧪 Daily failure evidence saved: {diagnostic_path}")
        try:
            driver.save_screenshot(f"daily_{pid}.png")
        except Exception:
            pass
        return 0, False, True

    except Exception as exc:
        log(f"❌ Daily error: {type(exc).__name__}: {str(exc)[:160]}")
        try:
            update_claim_history(pid, "daily", unconfirmed=True)
        except Exception:
            pass
        diagnostic_evidence.append(
            _capture_daily_claim_diagnostic(
                driver, "exception", attempt=None,
                click_trace={"exception": type(exc).__name__},
            )
        )
        _persist_daily_claim_diagnostics(pid, diagnostic_evidence, f"exception:{type(exc).__name__}")
        return 0, False, True


STORE_DAILY_LABELS = {
    1: "Gold (Daily)",
    2: "Cash (Daily)",
    3: "Luckyloon (Daily)",
}

LEGACY_TEMP_STORE_REWARD_INDEX = 4  # Legacy state is preserved, never used to suppress live discovery.


def _find_store_daily_button(driver, reward_index):
    """Find a claim button inside one named daily Store card only.

    Returns (button, status) where status is available, claimed,
    label_not_found, button_not_found, or error. Ambiguous timers are not proof.
    The daily Store cards are
    resolved independently so a promotional card cannot be mistaken for one.
    """
    target = STORE_DAILY_LABELS[reward_index].lower()
    others = [label.lower() for idx, label in STORE_DAILY_LABELS.items() if idx != reward_index]
    try:
        result = driver.execute_script(r"""
            const target = (arguments[0] || '').toLowerCase();
            const others = arguments[1] || [];
            const norm = s => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
            const visible = el => {
                if (!el) return false;
                const st = window.getComputedStyle(el), r = el.getBoundingClientRect();
                return !!(el.getClientRects().length && st.visibility !== 'hidden'
                    && st.display !== 'none' && r.width > 0 && r.height > 0);
            };
            const leaves = Array.from(document.querySelectorAll('*')).filter(el =>
                el.children.length === 0 && norm(el.innerText || el.textContent).includes(target)
            );
            leaves.sort((a, b) => norm(a.innerText || a.textContent).length - norm(b.innerText || b.textContent).length);
            if (!leaves.length) return {status: 'label_not_found'};

            let node = leaves[0];
            for (let depth = 0; depth < 12 && node && node !== document.body; depth++, node = node.parentElement) {
                const text = norm(node.innerText || node.textContent);
                if (!text.includes(target)) continue;
                // Do not climb into a parent containing another daily reward card.
                if (others.some(label => text.includes(label))) continue;
                const buttons = Array.from(node.querySelectorAll('button, [role="button"]')).filter(visible);
                const states = buttons.map(b => ({
                    el: b,
                    text: norm(b.innerText || b.textContent || b.getAttribute('aria-label')),
                    disabled: !!b.disabled || b.getAttribute('aria-disabled') === 'true'
                }));
                // The exact card's enabled daily action takes precedence over
                // a secondary/bonus control that may already say Claimed.
                const btn = states.find(x => ['free', 'claim'].includes(x.text) && !x.disabled);
                if (btn) return {status: 'available', button: btn.el};
                if (states.some(x => ['claimed', 'already claimed'].includes(x.text)))
                    return {status: 'claimed'};
                // Generic "Next in" timers do not establish this daily reward's state.
                // Store Bonus badges can have their own timer while this card is still Free.
            }
            return {status: 'button_not_found'};
        """, target, others)
        if not result:
            return None, "error"
        return result.get("button"), result.get("status", "error")
    except Exception as exc:
        log(f"⚠️ Store card lookup failed for {STORE_DAILY_LABELS[reward_index]}: {type(exc).__name__}")
        return None, "error"


def _normalize_promotion_text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def _is_standard_daily_store_card(title, card_text=""):
    """Exclude the three known daily Store rewards from promotional discovery."""
    text = _normalize_promotion_text(f"{title} {card_text}")
    patterns = (
        r"\bgold\s*\(daily\)", r"\bcash\s*\(daily\)", r"\bluckyloon\s*\(daily\)",
        r"\bgold\s+daily\b", r"\bcash\s+daily\b", r"\bluckyloon\s+daily\b",
    )
    return any(re.search(pattern, text) for pattern in patterns)


def _promotion_campaign_key(card):
    """Use a stable portal ID/URL when available; otherwise use a normalized title.

    A live enabled claim button remains authoritative even if a previous campaign
    with the same title is present in local history.
    """
    import hashlib
    stable_id = str(card.get("campaign_id") or card.get("href") or "").strip()
    title = _normalize_promotion_text(card.get("title"))
    source = f"id:{stable_id}|title:{title}" if stable_id else f"title:{title}"
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()[:20]
    return f"promo_{digest}"


def _promotion_observation_identity(card):
    """Return a stable, report-only cross-account identity when the DOM provides one.

    The claim/history key above is intentionally unchanged. This separate identity
    prevents the reporting audit from treating a title-only fallback as proof that
    two accounts exposed the same campaign.
    """
    import hashlib

    campaign_id = str(card.get("campaign_id") or "").strip()
    href = str(card.get("href") or "").strip()
    if campaign_id:
        identity_source, stable_value = "campaign_id", campaign_id.casefold()
    elif href:
        identity_source, stable_value = "href", href
    else:
        return {"source": "title_only", "key": None}

    title = _normalize_promotion_text(card.get("title"))
    source = f"{identity_source}:{stable_value}|title:{title}"
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()[:24]
    return {"source": identity_source, "key": f"{identity_source}_{digest}"}


def discover_promotional_cards(driver):
    """Discover promotion cards from the live Store DOM without hardcoded names.

    Only visible cards with a recognizable action state are surfaced. Daily Gold,
    Cash and Luckyloon cards are excluded. A card is never clicked unless its own
    visible action is explicitly Free/Claim and enabled.
    """
    script = r"""
        const norm = s => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
        const visible = el => {
            if (!el) return false;
            const st = getComputedStyle(el), r = el.getBoundingClientRect();
            return !!(el.getClientRects().length && st.display !== 'none'
                && st.visibility !== 'hidden' && r.width > 0 && r.height > 0);
        };
        const actionState = el => {
            const t = norm(el.innerText || el.textContent || el.getAttribute('aria-label'));
            if (['free', 'claim', 'claim reward', 'claim now'].includes(t))
                return {state: (el.disabled || el.getAttribute('aria-disabled') === 'true') ? 'unavailable' : 'available', action: t};
            if (['claimed', 'already claimed'].includes(t)) return {state: 'portal_claimed', action: t};
            if (['unavailable', 'not available'].includes(t)) return {state: 'unavailable', action: t};
            return null;
        };
        const standardDaily = text => {
            const t = norm(text);
            return /\bgold\s*\(daily\)/.test(t) || /\bcash\s*\(daily\)/.test(t)
                || /\bluckyloon\s*\(daily\)/.test(t)
                || /\bgold\s+daily\b/.test(t) || /\bcash\s+daily\b/.test(t)
                || /\bluckyloon\s+daily\b/.test(t);
        };
        const actionNodes = Array.from(document.querySelectorAll('button,[role="button"],a')).filter(visible);
        const candidates = [];
        const isDailySnowflake = text => /\bdaily\s+snowflake\b/.test(norm(text));
        for (const button of actionNodes) {
            const initialState = actionState(button);
            if (!initialState) continue;
            const stateInfo = initialState;

            // Daily Snowflake is an event reward, not one of the three standard
            // Gold/Cash/Luckyloon daily Store cards. Resolve it from its own
            // visible title first so a broad Store wrapper containing standard
            // Daily labels cannot cause this valid event card to be discarded.
            let dailySnowflakeRoot = null;
            let scan = button.parentElement;
            for (let depth = 0; depth < 14 && scan && scan !== document.body; depth++, scan = scan.parentElement) {
                const scanText = (scan.innerText || scan.textContent || '').trim();
                if (!scanText || scanText.length > 1800 || !isDailySnowflake(scanText)) continue;
                const scanActions = Array.from(scan.querySelectorAll('button,[role="button"],a'))
                    .filter(visible).filter(el => !!actionState(el));
                if (scanActions.length === 1 && scanActions[0] === button) {
                    dailySnowflakeRoot = scan;
                    break;
                }
            }

            let node = button.parentElement, fallback = null, chosen = null;
            if (!dailySnowflakeRoot) {
                for (let depth = 0; depth < 14 && node && node !== document.body; depth++, node = node.parentElement) {
                    const text = (node.innerText || node.textContent || '').trim();
                    const normalized = norm(text);
                    if (text.length < 5 || text.length > 1800) continue;
                    if (standardDaily(text)) { chosen = null; fallback = null; break; }
                    const nodeActions = Array.from(node.querySelectorAll('button,[role="button"],a')).filter(visible);
                    const recognizedActions = nodeActions.filter(el => !!actionState(el));
                    if (recognizedActions.length !== 1) continue;
                    if (!fallback && normalized.length >= 12) fallback = node;
                    const cls = typeof node.className === 'string' ? node.className.toLowerCase() : '';
                    const hasHeading = !!node.querySelector('h1,h2,h3,h4,h5,h6,[class*="title"],[class*="name"]');
                    const hasImage = !!node.querySelector('img');
                    if (/(card|reward|offer|promo|product|item|campaign)/.test(cls) || (hasHeading && hasImage)) {
                        chosen = node;
                        break;
                    }
                }
            }
            const root = dailySnowflakeRoot || chosen || fallback;
            if (!root) continue;
            const rootText = (root.innerText || root.textContent || '').trim();
            if (rootText.length > 1800 || (standardDaily(rootText) && !isDailySnowflake(rootText))) continue;
            const lines = (root.innerText || '').split(/\n+/).map(x => x.trim()).filter(Boolean);
            const generic = new Set(['free','claim','claim reward','claim now','claimed','already claimed','unavailable','not available','store','rewards','reward']);
            let title = isDailySnowflake(rootText) ? 'Daily Snowflake' : '';
            const headingNodes = Array.from(root.querySelectorAll('h1,h2,h3,h4,h5,h6,[class*="title"],[class*="name"],[data-testid*="title"]'))
                .filter(visible).map(el => (el.innerText || el.textContent || '').trim())
                .filter(t => t.length >= 3 && t.length <= 120 && !generic.has(norm(t)) && !standardDaily(t));
            if (!title && headingNodes.length) {
                headingNodes.sort((a,b) => a.length - b.length);
                title = headingNodes[0];
            }
            if (!title) {
                title = lines.find(line => line.length >= 3 && line.length <= 120
                    && !generic.has(norm(line)) && !['sale','limited time','new'].includes(norm(line))
                    && !standardDaily(line)) || '';
            }
            if (!title || (standardDaily(title) && !isDailySnowflake(title))) continue;
            const idParts = [
                root.getAttribute('data-promotion-id'), root.getAttribute('data-reward-id'),
                root.getAttribute('data-campaign-id'), root.getAttribute('data-offer-id'),
                root.getAttribute('data-testid'), root.id
            ].filter(Boolean);
            const link = root.matches('a[href]') ? root.href : (root.querySelector('a[href]') || {}).href || '';
            const image = root.querySelector('img');
            const imageRef = image ? (image.currentSrc || image.src || image.alt || '') : '';
            candidates.push({
                title: title,
                state: stateInfo.state,
                button_text: stateInfo.action,
                disabled: !!button.disabled || button.getAttribute('aria-disabled') === 'true',
                campaign_id: idParts[0] || '',
                href: link,
                image_ref: imageRef,
                button: button,
                card_text: rootText.slice(0, 500)
            });
        }
        const seen = new Set();
        const deduped = candidates.filter(c => {
            const k = norm(c.title) + '|' + (c.campaign_id || c.href || c.image_ref);
            if (seen.has(k)) return false;
            seen.add(k);
            return true;
        });
        const snowflakeTitleLeaves = Array.from(document.querySelectorAll('*')).filter(el =>
            visible(el) && el.children.length === 0 && isDailySnowflake(el.innerText || el.textContent)
        ).length;
        return {
            cards: deduped,
            diagnostics: {
                visible_action_nodes: actionNodes.length,
                recognized_action_nodes: actionNodes.filter(el => !!actionState(el)).length,
                daily_snowflake_title_leaves: snowflakeTitleLeaves
            }
        };
    """
    try:
        raw_result = driver.execute_script(script) or []
        diagnostics = {}
        if isinstance(raw_result, dict):
            diagnostics = raw_result.get("diagnostics") if isinstance(raw_result.get("diagnostics"), dict) else {}
            raw = raw_result.get("cards") if isinstance(raw_result.get("cards"), list) else []
        else:
            raw = raw_result
        # Preserve only the first Store-page scanner diagnostic for this account.
        # Later snapshots are used to verify an existing claim and must not replace
        # the initial discovery-quality evidence used by the reporting audit.
        try:
            if not getattr(driver, "_promotion_scan_diagnostics_captured", False):
                driver._promotion_scan_diagnostics = {
                    "visible_action_nodes": diagnostics.get("visible_action_nodes"),
                    "recognized_action_nodes": diagnostics.get("recognized_action_nodes"),
                    "daily_snowflake_title_leaves": diagnostics.get("daily_snowflake_title_leaves"),
                }
                driver._promotion_scan_diagnostics_captured = True
        except Exception:
            pass
        if not raw and diagnostics:
            log(
                "ℹ️ Promotion DOM scan diagnostics: "
                f"visible_controls={diagnostics.get('visible_action_nodes', 'n/a')}, "
                f"recognized_action_controls={diagnostics.get('recognized_action_nodes', 'n/a')}, "
                f"Daily_Snowflake_title_nodes={diagnostics.get('daily_snowflake_title_leaves', 'n/a')}"
            )
    except Exception as exc:
        try:
            driver._promotion_discovery_failed = True
            if not getattr(driver, "_promotion_scan_diagnostics_captured", False):
                driver._promotion_scan_diagnostics = {"scan_error": type(exc).__name__}
                driver._promotion_scan_diagnostics_captured = True
        except Exception:
            pass
        log(f"⚠️ Dynamic promotion discovery failed: {type(exc).__name__}")
        return []

    found = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        card_text = str(item.get("card_text") or "")
        is_daily_snowflake = bool(re.search(r"\bdaily\s+snowflake\b", title, re.IGNORECASE))
        if not title or (_is_standard_daily_store_card(title, card_text) and not is_daily_snowflake):
            continue
        state = str(item.get("state") or "unknown")
        if state not in ("available", "portal_claimed", "unavailable"):
            continue
        card = {
            "title": title,
            "state": state,
            "button_text": str(item.get("button_text") or ""),
            "button": item.get("button"),
            "disabled": bool(item.get("disabled")),
            "campaign_id": str(item.get("campaign_id") or ""),
            "href": str(item.get("href") or ""),
            "image_ref": str(item.get("image_ref") or ""),
            "card_text": card_text,
        }
        observation_identity = _promotion_observation_identity(card)
        card["observation_identity_source"] = observation_identity["source"]
        card["observation_identity_key"] = observation_identity["key"]
        card["key"] = _promotion_campaign_key(card)
        if card["key"] in seen:
            continue
        seen.add(card["key"])
        found.append(card)
    return found


def _record_promotion_history(pid, card, status, claimed=False):
    """Record dynamic promotions independently; never overwrite legacy reward_4."""
    h = init_player_history(pid)
    history = h[pid].setdefault("promotions", {})
    key = card["key"]
    now = get_ist_time().isoformat()
    record = history.get(key, {}) if isinstance(history.get(key), dict) else {}
    previous_status = str(record.get("status") or "")
    if previous_status in ("claim_unconfirmed", "click_failed") and not record.get("last_unconfirmed_attempt_at"):
        # Preserve a trace of legacy unconfirmed bot clicks before overwriting their status.
        record["last_unconfirmed_attempt_at"] = record.get("last_seen_at") or now
    record.update({
        "title": card.get("title", "Unknown promotion"),
        "campaign_id": card.get("campaign_id") or None,
        "href": card.get("href") or None,
        "status": "claimed" if claimed else status,
        "last_seen_at": now,
    })
    if claimed:
        record["last_claim"] = now
        record.pop("last_unconfirmed_attempt_at", None)
    elif status in ("claim_unconfirmed", "click_failed"):
        record["last_unconfirmed_attempt_at"] = now
    elif status == "portal_claimed":
        record["portal_observed_at"] = now
    history[key] = record
    save_claim_history(h)


def _clear_promotion_unconfirmed_attempt(pid, card):
    """A live enabled Available card disproves an earlier pending bot click."""
    key = str((card or {}).get("key") or "").strip()
    if not key:
        return False
    history = init_player_history(pid)
    record = (history.get(pid, {}).get("promotions", {}) or {}).get(key)
    if not isinstance(record, dict):
        return False
    changed = False
    if record.pop("last_unconfirmed_attempt_at", None) is not None:
        changed = True
    if record.get("status") in ("claim_unconfirmed", "click_failed"):
        record["status"] = "available"
        changed = True
    if changed:
        record["last_available_confirmed_at"] = get_ist_time().isoformat()
        save_claim_history(history)
    return changed


def _same_promotion(candidate, expected):
    return candidate.get("key") == expected.get("key") or (
        _normalize_promotion_text(candidate.get("title")) == _normalize_promotion_text(expected.get("title"))
        and (not expected.get("campaign_id") or candidate.get("campaign_id") == expected.get("campaign_id"))
    )


def discover_and_claim_promotions(driver, pid):
    """Discover and claim eligible Store promotions using fail-closed popup handling.

    Every claim is preceded by a fresh safe-popup check. After a click, the same
    guard must clear any resulting dialog before the portal state is inspected.
    Promotion clicks never use the JavaScript fallback. An unknown popup stops
    processing immediately so no later offer is clicked through an obstruction.
    """
    popup_ok, popup_reason = _dismiss_store_promotion_popups(driver)
    if not popup_ok:
        log(f"⛔ Store promotions blocked by an unsafe popup; no promotion buttons clicked: {popup_reason}")
        return [{
            "key": "store-popup-blocked",
            "title": "Store promotion popup",
            "campaign_id": None,
            "status": "popup_blocked",
            "claim_count": 0,
            "claimable_observed": 0,
            "error": popup_reason,
        }]

    cards = discover_promotional_cards(driver)
    results = []
    for card in cards:
        if card.get("state") == "available" and not card.get("disabled"):
            _clear_promotion_unconfirmed_attempt(pid, card)
        entry = {
            "key": card["key"], "title": card["title"],
            "campaign_id": card.get("campaign_id") or None,
            "observation_identity_source": card.get("observation_identity_source"),
            "observation_identity_key": card.get("observation_identity_key"),
            "status": card["state"], "claim_count": 0,
            "claimable_observed": 1 if card["state"] == "available" and not card.get("disabled") else 0,
            "button_text": card.get("button_text", ""),
            "card_text": card.get("card_text", ""),
        }
        if card["state"] == "portal_claimed":
            entry["status"] = "portal_claimed"
            record_preexisting_portal_claim(
                driver, pid, "promotion", str(card.get("key") or ""),
                str(card.get("title") or "Store promotion"),
                "promotion_initial_portal_state",
            )
            _record_promotion_history(pid, card, "portal_claimed")
            results.append(entry)
            log(f"🎁 Promotion observed as already claimed: {card['title']}")
            continue
        if card["state"] == "unavailable" or card.get("disabled"):
            entry["status"] = "unavailable"
            _record_promotion_history(pid, card, "unavailable")
            results.append(entry)
            log(f"🎁 Promotion observed but unavailable: {card['title']}")
            continue

        confirmed = False
        click_failed = False
        popup_blocked = False
        for attempt in range(2):
            popup_ok, popup_reason = _dismiss_store_promotion_popups(driver)
            if not popup_ok:
                entry["status"] = "popup_blocked"
                entry["error"] = popup_reason
                popup_blocked = True
                log(f"⛔ Store promotion blocked before click ({card['title']}): {popup_reason}")
                break

            # Re-resolve the visible card/button immediately before clicking to avoid stale DOM references.
            current_cards = discover_promotional_cards(driver)
            current = next((x for x in current_cards if _same_promotion(x, card)), None)
            if not current:
                log(f"⚠️ Promotion disappeared before click; leaving unconfirmed: {card['title']}")
                break
            if current["state"] == "portal_claimed":
                entry["status"] = "portal_claimed"
                _record_promotion_history(pid, card, "portal_claimed")
                confirmed = True
                break
            button = current.get("button")
            if current["state"] != "available" or button is None or current.get("disabled"):
                entry["status"] = "unavailable"
                _record_promotion_history(pid, card, "unavailable")
                confirmed = True
                break
            try:
                click_ok = physical_click(driver, button, allow_js_fallback=False)
            except Exception as exc:
                log(f"⚠️ Promotion click attempt {attempt + 1} failed: {type(exc).__name__}")
                click_ok = False
            if not click_ok:
                click_failed = True
                time.sleep(1)
                continue

            log(f"🎁 Promotion claim clicked without JavaScript fallback: {card['title']} (attempt {attempt + 1})")
            time.sleep(2.5)
            popup_ok, popup_reason = _dismiss_store_promotion_popups(driver)
            if not popup_ok:
                entry["status"] = "popup_blocked"
                entry["error"] = popup_reason
                popup_blocked = True
                log(f"⛔ Store promotion result could not be safely inspected ({card['title']}): {popup_reason}")
                break

            time.sleep(1)
            after_cards = discover_promotional_cards(driver)
            after = next((x for x in after_cards if _same_promotion(x, card)), None)
            if after and after["state"] == "portal_claimed":
                entry["status"] = "claimed_this_run"
                entry["claim_count"] = 1
                _record_promotion_history(pid, card, "claimed_this_run", claimed=True)
                confirmed = True
                log(f"✅ Promotion claim confirmed by portal: {card['title']}")
                break
            if after and after["state"] == "available" and attempt == 0:
                log(f"⚠️ Promotion still appears claimable; retrying once: {card['title']}")
                continue
            log(f"⚠️ Promotion click was not confirmed by portal: {card['title']}")
            break

        if not confirmed:
            if not popup_blocked:
                entry["status"] = "claim_unconfirmed" if not click_failed else "click_failed"
            _record_promotion_history(pid, card, entry["status"])
        results.append(entry)
        if popup_blocked:
            log("⛔ Remaining Store promotions skipped because the popup guard did not establish a clear page")
            break
    return results

def _wait_for_store_daily_state(driver, reward_index, timeout=6.0, poll_interval=0.5):
    """Wait for a live Store card to become Claimed/on cooldown or remain Free."""
    deadline = time.monotonic() + max(0.0, float(timeout))
    last_state = "error"
    while True:
        _button, state = _find_store_daily_button(driver, reward_index)
        last_state = state or "error"
        if last_state in ("claimed", "cooldown"):
            return last_state
        if time.monotonic() >= deadline:
            return last_state
        time.sleep(max(0.05, float(poll_interval)))


def claim_store_rewards(driver, pid, *, reward_indices=None, max_attempts=2, scan_promotions=True):
    """Claim and verify the three daily Store cards plus dynamically discovered offers.

    Every run checks the live portal, even when local history says the card was
    claimed. Returns (confirmed_count, skip_flags, promotions, unconfirmed_indices,
    claimed_indices). A dispatched click is never counted without portal evidence.
    """
    try:
        max_attempts = max(1, min(2, int(max_attempts)))
    except (TypeError, ValueError, OverflowError):
        max_attempts = 2
    selected_indices = list(STORE_DAILY_LABELS)
    if reward_indices is not None:
        requested_indices = set()
        for raw_index in reward_indices:
            try:
                requested_indices.add(int(raw_index))
            except (TypeError, ValueError, OverflowError):
                continue
        selected_indices = [index for index in STORE_DAILY_LABELS if index in requested_indices]
    skip_flags = [False, False, False]
    claimed = 0
    unconfirmed_indices = []
    claimed_indices = []
    recovered_indices = []
    processed_indices = set()
    promotions = []
    if not selected_indices:
        return claimed, skip_flags, promotions, unconfirmed_indices, claimed_indices

    log("🏪 Reconciling live Store cards: Gold, Cash, Luckyloon and promotions")
    try:
        driver.get("https://hub.vertigogames.co/store")
        bypass_cloudflare(driver)
        time.sleep(2)
        close_popup(driver)

        for reward_index, label in STORE_DAILY_LABELS.items():
            if reward_index not in selected_indices:
                continue
            confirmed = False
            for attempt in range(max_attempts):
                if "store" not in str(getattr(driver, "current_url", "")).lower():
                    driver.get("https://hub.vertigogames.co/store")
                    bypass_cloudflare(driver)
                    time.sleep(2)
                    close_popup(driver)

                button, button_status = _find_store_daily_button(driver, reward_index)

                if button_status in ("claimed", "cooldown"):
                    record_preexisting_portal_claim(
                        driver, pid, "store", f"reward_{reward_index}", label,
                        "store_initial_portal_state",
                    )
                    update_claim_history(
                        pid, "store", reward_index=reward_index,
                        detected_cooldown=timedelta(seconds=61)
                    )
                    skip_flags[reward_index - 1] = True
                    confirmed = True
                    processed_indices.add(reward_index)
                    log(f"⏩ Store {label}: live portal confirms already claimed/on cooldown")
                    break

                if button_status != "available" or button is None:
                    log(f"⚠️ Store {label}: live card state is inconclusive (state={button_status})")
                    if attempt + 1 < max_attempts:
                        time.sleep(1)
                        continue
                    break

                clicked = bool(physical_click(driver, button))
                if clicked:
                    log(f"🖱️ Store {label}: click dispatched (attempt {attempt + 1}); verifying portal state")
                else:
                    log(f"⚠️ Store {label}: click helper returned false (attempt {attempt + 1}); checking state")
                time.sleep(1.5)
                close_popup(driver)
                portal_state = _wait_for_store_daily_state(driver, reward_index)

                if portal_state in ("claimed", "cooldown"):
                    # The current DOM can optimistically change before the server
                    # persists the claim. Require a fresh page read before recording
                    # success or starting a cooldown.
                    refreshed = False
                    try:
                        driver.refresh()
                        bypass_cloudflare(driver)
                        time.sleep(1.5)
                        close_popup(driver)
                        refreshed = True
                    except Exception as refresh_exc:
                        log(f"⚠️ Store {label} server-confirmation refresh failed: {type(refresh_exc).__name__}")
                    if not refreshed:
                        log(f"🚩 Store {label}: immediate UI state was not server-confirmed")
                        break

                    _fresh_button, fresh_state = _find_store_daily_button(driver, reward_index)
                    if fresh_state in ("claimed", "cooldown"):
                        portal_state = fresh_state
                    elif fresh_state == "available" and attempt + 1 < max_attempts:
                        log(f"⚠️ Store {label}: optimistic claim reverted to Free after server refresh; one retry will follow")
                        continue
                    else:
                        log(f"🚩 Store {label}: fresh server read did not confirm the claim (state={fresh_state})")
                        break

                if portal_state in ("claimed", "cooldown"):
                    recovered_indices.append(reward_index)
                    if clicked:
                        update_claim_history(pid, "store", claimed_count=1, reward_index=reward_index)
                        claimed += 1
                        claimed_indices.append(reward_index)
                        log(f"✅ Store {label}: claim confirmed by fresh server-backed portal read")
                    else:
                        update_claim_history(
                            pid, "store", reward_index=reward_index,
                            detected_cooldown=timedelta(seconds=61)
                        )
                        log(f"✅ Store {label}: fresh server read confirms claimed; click dispatch was ambiguous")
                    skip_flags[reward_index - 1] = not clicked
                    confirmed = True
                    processed_indices.add(reward_index)
                    break

                if portal_state == "available" and attempt + 1 < max_attempts:
                    # Force a server-backed page read before the one permitted retry.
                    refreshed = False
                    try:
                        driver.refresh()
                        bypass_cloudflare(driver)
                        time.sleep(1.5)
                        close_popup(driver)
                        refreshed = True
                    except Exception as refresh_exc:
                        log(f"⚠️ Store {label} refresh before retry failed: {type(refresh_exc).__name__}")
                    if not refreshed:
                        log(f"⚠️ Store {label}: refresh failed; not retrying against a potentially stale page")
                        break
                    fresh_button, fresh_state = _find_store_daily_button(driver, reward_index)
                    if fresh_state in ("claimed", "cooldown"):
                        recovered_indices.append(reward_index)
                        if clicked:
                            update_claim_history(pid, "store", claimed_count=1, reward_index=reward_index)
                            claimed += 1
                            claimed_indices.append(reward_index)
                            skip_flags[reward_index - 1] = False
                            log(f"✅ Store {label}: claim confirmed by fresh server-backed page read")
                        else:
                            update_claim_history(
                                pid, "store", reward_index=reward_index,
                                detected_cooldown=timedelta(seconds=61)
                            )
                            skip_flags[reward_index - 1] = True
                            log(f"✅ Store {label}: fresh server read confirms claimed; click dispatch was ambiguous")
                        confirmed = True
                        processed_indices.add(reward_index)
                        break
                    if fresh_state == "available" and fresh_button is not None:
                        log(f"⚠️ Store {label} remains Free after refresh; one fresh retry will follow")
                        continue
                    log(f"⚠️ Store {label}: refresh did not establish a safe retry state ({fresh_state})")
                    break

                log(f"⚠️ Store {label}: claim was not confirmed (final portal state={portal_state})")
                break

            if not confirmed:
                skip_flags[reward_index - 1] = False
                unconfirmed_indices.append(reward_index)
                processed_indices.add(reward_index)
                update_claim_history(pid, "store", reward_index=reward_index, unconfirmed=True)
                log(f"🚩 Store {label}: marked unconfirmed and queued for a later live recheck")

        promotions = discover_and_claim_promotions(driver, pid) if scan_promotions else []
        log(f"📊 Daily Store: {claimed}/3 confirmed claims made this pass")
        if unconfirmed_indices:
            labels = ", ".join(STORE_DAILY_LABELS[i] for i in unconfirmed_indices)
            log(f"🚩 Daily Store items requiring attention: {labels}")
        log(f"🎁 Live promotional cards detected for this ID: {len(promotions)}")
        driver.save_screenshot(f"store_{pid}.png")
    except Exception as exc:
        log(f"❌ Store error: {type(exc).__name__}: {str(exc)[:180]}")
        try:
            driver._promotion_discovery_failed = True
        except Exception:
            pass
        # A Store page/navigation failure means all cards are unverified, not claimed.
        for reward_index in selected_indices:
            if reward_index not in processed_indices:
                unconfirmed_indices.append(reward_index)
                skip_flags[reward_index - 1] = False
                try:
                    update_claim_history(pid, "store", reward_index=reward_index, unconfirmed=True)
                except Exception:
                    pass
        promotions = []

    try:
        driver._store_daily_unconfirmed = list(unconfirmed_indices)
        driver._store_daily_claimed_indices = list(claimed_indices)
        driver._store_daily_recovered_indices = list(recovered_indices)
    except Exception:
        pass
    return claimed, skip_flags, promotions, unconfirmed_indices, claimed_indices


def _record_progression_inspection_snapshot(driver, snapshot):
    """Keep a bounded, sanitized read-only snapshot trail for the run artifact."""
    try:
        player_id = str(getattr(driver, "_progression_diagnostic_player_id", "") or "").strip()
        raw = snapshot.get("inspection_diagnostics") if isinstance(snapshot, dict) else None
        sanitized = sanitize_progression_inspection_snapshot(raw)
        if not player_id or not sanitized:
            return
        entries = _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.setdefault(player_id, [])
        entries.append({
            "observed_at_ist": get_ist_time().isoformat(),
            "snapshot_index": len(entries) + 1,
            **sanitized,
        })
        try:
            snapshot_limit = int(getattr(driver, "_progression_diagnostic_snapshot_limit", 6) or 6)
        except (TypeError, ValueError):
            snapshot_limit = 6
        snapshot_limit = max(1, min(24, snapshot_limit))
        del entries[:-snapshot_limit]
    except Exception as exc:
        log(f"⚠️ Progression read-only diagnostic could not be retained: {type(exc).__name__}")


def _record_progression_inspection_defer_without_snapshot(driver, player_id, reason):
    """Record why an inspection stopped before a page snapshot was available."""
    try:
        entries = _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.setdefault(str(player_id), [])
        if len(entries) >= 6:
            return
        text = str(reason or "").casefold()
        if "popup" in text or "overlay" in text or "dialog" in text:
            category = "overlay_blocked_before_snapshot"
        elif "snapshot" in text or "page validation" in text:
            category = "page_snapshot_unavailable"
        else:
            category = "inspection_deferred_before_snapshot"
        current_url = str(getattr(driver, "current_url", "") or "")
        try:
            from urllib.parse import urlsplit
            page_path = urlsplit(current_url).path[:160]
        except Exception:
            page_path = ""
        entries.append({
            "observed_at_ist": get_ist_time().isoformat(),
            "snapshot_index": len(entries) + 1,
            "diagnostic_stage": category,
            "page_path": page_path,
            "valid_page": False,
            "completeness_verdict": "not_established",
            "delivery_verdict": "not_established",
            "note": "No full milestone inventory or delivery status can be inferred from this event.",
        })
        del entries[:-6]
    except Exception as exc:
        log(f"⚠️ Progression defer diagnostic could not be retained: {type(exc).__name__}")


def _reset_progression_diagnostic_rail_to_start(driver):
    """Reset only one uniquely identifiable horizontal reward rail before diagnostics."""
    try:
        result = driver.execute_script(r"""
            const norm = value => (value || '').replace(/\s+/g, ' ').trim();
            const visible = el => {
              if (!el) return false;
              const r = el.getBoundingClientRect(), s = getComputedStyle(el);
              return !!(el.getClientRects().length && r.width > 0 && r.height > 0
                && s.display !== 'none' && s.visibility !== 'hidden'
                && Number(s.opacity || '1') > 0);
            };
            const path = String(location.pathname || '').toLowerCase();
            if (!path.includes('/progression-program')) {
              return {reset:false, reason:'not_on_progression_program'};
            }
            const thresholds = new Set([
              3,6,12,15,18,56,59,62,65,123,126,129,141,147,
              186,189,192,195,400,600,680,750,880,950,1000
            ]);
            const statusTerms = new Set([
              'claim','claim all','delivered','already delivered','claimed',
              'already claimed','collected','redeemed','locked'
            ]);
            const hasRewardCardShape = node => {
              const text = norm(node.innerText || node.textContent || '');
              const values = (text.match(/[0-9,]+/g) || [])
                .map(value => Number(value.replaceAll(',', '')))
                .filter(Number.isFinite);
              if (!values.some(value => thresholds.has(value))) return false;
              const actionLabels = Array.from(node.querySelectorAll('button,[role="button"]'))
                .filter(visible)
                .map(button => norm(button.innerText || button.textContent
                  || button.getAttribute('aria-label')).toLowerCase());
              const lines = text.split(/\n+/).map(value => value.toLowerCase().trim());
              const hasAmount = /x\s*[\d,]+/i.test(text) && values.length >= 2;
              const hasStatus = actionLabels.some(label => statusTerms.has(label))
                || lines.some(line => statusTerms.has(line));
              return hasAmount || hasStatus;
            };
            const candidates = Array.from(document.querySelectorAll('div,section,ul'))
              .filter(visible)
              .filter(node => !node.closest(
                '[role="dialog"],[aria-modal="true"],[class*="modal"],[class*="Modal"]'
              ))
              .filter(node => node.scrollWidth > node.clientWidth + 40
                && node.clientWidth > 180 && node.clientHeight > 80)
              .map(node => ({
                node,
                cardCount: Array.from(node.children)
                  .filter(child => visible(child) && hasRewardCardShape(child)).length,
                maxScroll: Math.max(0, node.scrollWidth - node.clientWidth)
              }))
              .filter(item => item.cardCount >= 2 && item.maxScroll > 40);
            if (candidates.length !== 1) {
              return {
                reset:false,
                reason:candidates.length === 0
                  ? 'no_unique_horizontal_reward_rail'
                  : 'multiple_horizontal_reward_rails',
                candidate_count:candidates.length
              };
            }
            const rail = candidates[0].node;
            const before = Math.round(rail.scrollLeft || 0);
            rail.scrollLeft = 0;
            const after = Math.round(rail.scrollLeft || 0);
            return {
              reset:after <= 2,
              reason:after <= 2 ? 'unique_reward_rail_reset' : 'rail_did_not_reach_start',
              before_scroll_left:before,
              after_scroll_left:after,
              max_scroll_left:candidates[0].maxScroll,
              reward_card_count:candidates[0].cardCount
            };
        """);
        if isinstance(result, dict) and result.get("reset") is True:
            log(
                "🧭 Progression diagnostic rail positioned at its left edge "
                f"(unique reward rail; {result.get('reward_card_count', 0)} cards; "
                f"previous offset {result.get('before_scroll_left', 'unknown')})."
            )
            return True
        reason = result.get("reason") if isinstance(result, dict) else "no reliable reset result"
        log(f"⚠️ Progression diagnostic rail reset skipped fail-closed: {reason}.")
        return False
    except Exception as exc:
        log(f"⚠️ Progression diagnostic rail reset failed safely: {type(exc).__name__}.")
        return False


def _progression_claim_snapshot(driver):
    """Return visible Progression claim controls with card-level identity."""
    try:
        diagnostic_rail_capture = bool(getattr(driver, "_progression_diagnostic_rail_capture", False))
        if diagnostic_rail_capture and not bool(
            getattr(driver, "_progression_diagnostic_rail_reset_attempted", False)
        ):
            driver._progression_diagnostic_rail_reset_attempted = True
            _reset_progression_diagnostic_rail_to_start(driver)
        snapshot = driver.execute_script(r"""
            /* PROGRESSION_CARD_SNAPSHOT_V1 */
            const norm = value => (value || '').replace(/\s+/g, ' ').trim();
            const lower = value => norm(value).toLowerCase();
            const visible = el => {
              if (!el) return false;
              const r = el.getBoundingClientRect(), s = getComputedStyle(el);
              return !!(el.getClientRects().length && r.width > 0 && r.height > 0
                && s.display !== 'none' && s.visibility !== 'hidden'
                && Number(s.opacity || '1') > 0);
            };
            const cta = new Set(['claim', 'claim all']);
            const terminal = new Set([
              'delivered', 'already delivered', 'claimed', 'already claimed',
              'collected', 'redeemed'
            ]);
            const controls = Array.from(document.querySelectorAll('button,[role="button"]'));
            const isInDialog = el => !!el.closest(
              '[role="dialog"],[aria-modal="true"],[class*="modal"],[class*="Modal"]'
            );
            const cardInfo = button => {
              const buttonLabel = lower(button.innerText || button.textContent
                || button.getAttribute('aria-label'));
              let node = button.parentElement, best = null, bestText = '';
              for (let depth = 0; depth < 10 && node; depth++, node = node.parentElement) {
                const raw = norm(node.innerText || node.textContent || '');
                const childActions = Array.from(node.querySelectorAll('button,[role="button"]'))
                  .filter(visible)
                  .filter(b => cta.has(lower(b.innerText || b.textContent
                    || b.getAttribute('aria-label')))
                    || terminal.has(lower(b.innerText || b.textContent
                    || b.getAttribute('aria-label'))));
                if (childActions.length > 1) break;
                const rawLines = raw.split(/\n+/).map(norm).filter(Boolean);
                const hasTerminalLine = rawLines.some(line => terminal.has(line.toLowerCase()));
                if (((childActions.length === 1) || (childActions.length === 0 && hasTerminalLine))
                    && raw.length >= buttonLabel.length + 3 && raw.length <= 1800) {
                  best = node;
                  bestText = raw;
                }
              }
              best = best || button.parentElement || button;
              bestText = bestText || norm(best.innerText || best.textContent || '');
              const stableLines = bestText.split(/\n+/).map(norm).filter(line => line
                && !cta.has(line.toLowerCase()) && !terminal.has(line.toLowerCase())
                && !/^\d{1,2}:\d{2}(?::\d{2})?$/.test(line)
                && !/^next\s+(reward\s+)?in\b/i.test(line));
              const className = String(best.className || '').replace(/\s+/g, ' ').trim();
              const dataId = best.getAttribute('data-testid') || best.getAttribute('data-id') || '';
              const signature = (stableLines.join(' | ') || dataId || className || best.tagName || '')
                .slice(0, 900);
              return {card:best, card_text:bestText.slice(0, 1400), card_signature:signature};
            };
            const pointIsTopmost = button => {
              const r = button.getBoundingClientRect();
              const top = document.elementFromPoint(r.left + r.width/2, r.top + r.height/2);
              return !!(top && (top === button || button.contains(top)));
            };
            const claimable = controls.filter(button => visible(button) && !isInDialog(button)
              && cta.has(lower(button.innerText || button.textContent
                || button.getAttribute('aria-label')))
              && !button.disabled && button.getAttribute('aria-disabled') !== 'true'
              && pointIsTopmost(button));
            const deliveredControls = controls.filter(button => visible(button) && !isInDialog(button)
              && terminal.has(lower(button.innerText || button.textContent
                || button.getAttribute('aria-label'))));
            const claimableCards = claimable.map(button => {
              const info = cardInfo(button);
              return {button, button_text:lower(button.innerText || button.textContent),
                card_signature:info.card_signature, card_text:info.card_text};
            });
            const terminalTextElements = Array.from(document.querySelectorAll('span,div,p'))
              .filter(el => visible(el) && terminal.has(lower(el.innerText || el.textContent)));
            const deliveredCards = deliveredControls.map(button => {
              const info = cardInfo(button);
              return {card_signature:info.card_signature, card_text:info.card_text};
            }).concat(terminalTextElements.map(el => {
              const info = cardInfo(el);
              return {card_signature:info.card_signature, card_text:info.card_text};
            })).filter(item => item.card_signature);
            const deliveredBySignature = new Map();
            for (const item of deliveredCards) {
              if (!deliveredBySignature.has(item.card_signature)) {
                deliveredBySignature.set(item.card_signature, item);
              }
            }
            const uniqueDeliveredCards = Array.from(deliveredBySignature.values());
            const deliveredSignatures = uniqueDeliveredCards.map(item => item.card_signature);

            // Read-only inventory hints: never scroll, click, or infer completeness.
            let diagnosticContainers = [];
            let candidateContainerCount = 0;
            const diagnosticRailCapture = arguments.length > 0 && arguments[0] === true;
            if (diagnosticRailCapture) {
            const milestoneThresholds = [
              3,6,12,15,18,56,59,62,65,123,126,129,141,147,
              186,189,192,195,400,600,680,750,880,950,1000
            ];
            const statusTerms = new Set([
              'claim','claim all','delivered','already delivered','claimed',
              'already claimed','collected','redeemed','locked'
            ]);
            const textOf = node => norm(node && (node.innerText || node.textContent) || '');
            const numberTokens = value => (String(value || '').match(/[0-9,]+/g) || [])
              .map(token => Number(token.replaceAll(',', '')))
              .filter(Number.isFinite);
            const depthOf = node => {
              let depth = 0;
              for (let parent = node && node.parentElement; parent && depth < 100;
                   parent = parent.parentElement) depth++;
              return depth;
            };
            const visibleOutsideDialog = node => visible(node)
              && !node.closest('[role="dialog"],[aria-modal="true"],[class*="modal"],[class*="Modal"]');
            const hasMilestoneHint = node => {
              const tokens = numberTokens(textOf(node).slice(0, 1800));
              return milestoneThresholds.some(value => tokens.includes(value));
            };
            const hasRewardCardShape = node => {
              const text = textOf(node).slice(0, 1800);
              if (!hasMilestoneHint(node)) return false;
              const actionText = Array.from(node.querySelectorAll('button,[role="button"]'))
                .filter(visible)
                .map(item => lower(item.innerText || item.textContent
                  || item.getAttribute('aria-label') || item.getAttribute('title')));
              return (text.toLowerCase().includes('x') && numberTokens(text).length >= 2)
                || actionText.some(label => statusTerms.has(label));
            };
            const semanticRoots = Array.from(document.querySelectorAll(
              '[role="region"][aria-roledescription="carousel"],[data-slot="carousel-content"],' +
              '[data-slot="carousel"],[aria-roledescription="carousel"]'
            )).filter(visibleOutsideDialog);
            const overflowCandidates = Array.from(document.querySelectorAll('div,section,ul,ol,[role="region"]'))
              .filter(visibleOutsideDialog)
              .filter(el => el.clientWidth > 180 && el.clientHeight > 80
                && el.scrollWidth > el.clientWidth + 8);
            const allCandidates = Array.from(new Set([...semanticRoots, ...overflowCandidates]));
            candidateContainerCount = allCandidates.length;
            const candidateRecords = allCandidates.map(container => {
              const explicitSlides = Array.from(container.querySelectorAll(
                '[role="group"][aria-roledescription="slide"],[data-slot="carousel-item"],[data-embla-slide]'
              )).filter(visible).filter(hasRewardCardShape);
              const possibleParents = [container, ...Array.from(
                container.querySelectorAll('div,ul,ol,li,article')
              )];
              const repeatedGroups = possibleParents.map(parent => {
                const children = Array.from(parent.children).filter(visible);
                const rewardCards = children.filter(hasRewardCardShape);
                return {
                  parent, children, rewardCards, depth: depthOf(parent),
                  ratio: children.length ? rewardCards.length / children.length : 0
                };
              }).filter(group => group.children.length >= 2
                && group.children.length <= 80 && group.rewardCards.length >= 2
                && group.ratio >= 0.5)
                .sort((a,b) => b.rewardCards.length - a.rewardCards.length
                  || b.ratio - a.ratio || b.depth - a.depth);
              const fallbackCards = repeatedGroups.length
                ? repeatedGroups[0].rewardCards : [];
              const cardNodes = explicitSlides.length ? explicitSlides : fallbackCards;
              const cardCaptureSource = explicitSlides.length ? 'semantic_slide_nodes'
                : fallbackCards.length ? 'repeated_reward_siblings' : 'no_card_group_found';
              const style = getComputedStyle(container);
              const rect = container.getBoundingClientRect();
              const maxScroll = Math.max(0, container.scrollWidth - container.clientWidth);
              const semanticRoot = semanticRoots.includes(container);
              const directChildren = Array.from(container.children);
              return {
                container,
                cardNodes,
                score: (explicitSlides.length ? 10000 : 0)
                  + (fallbackCards.length * 100)
                  + (semanticRoot ? 5000 : 0)
                  + (maxScroll > 40 ? 100 : 0)
                  + depthOf(container),
                metadata: {
                  tag: String(container.tagName || '').toLowerCase(),
                  class_name: String(container.className || '').trim().slice(0, 160),
                  test_id: String(container.getAttribute('data-testid') || '').slice(0, 80),
                  role: String(container.getAttribute('role') || ''),
                  aria_label: String(container.getAttribute('aria-label') || ''),
                  aria_roledescription: String(container.getAttribute('aria-roledescription') || ''),
                  data_slot: String(container.getAttribute('data-slot') || ''),
                  overflow_x: String(style.overflowX || ''),
                  scroll_snap_type: String(style.scrollSnapType || ''),
                  display: String(style.display || ''),
                  flex_direction: String(style.flexDirection || ''),
                  rect: {x:Math.round(rect.x),y:Math.round(rect.y),
                    width:Math.round(rect.width),height:Math.round(rect.height)},
                  client_width: container.clientWidth,
                  scroll_width: container.scrollWidth,
                  scroll_left: Math.round(container.scrollLeft),
                  max_scroll_left: Math.round(maxScroll),
                  at_start: container.scrollLeft <= 2,
                  at_end: container.scrollLeft >= maxScroll - 2,
                  direct_child_count: container.children.length,
                  visible_child_count: directChildren.filter(visible).length,
                  depth: depthOf(container),
                  is_semantic_carousel_root: semanticRoot,
                  card_capture_source: cardCaptureSource,
                  explicit_slide_count: explicitSlides.length
                }
              };
            }).sort((a,b) => b.score - a.score).slice(0, 12);
            diagnosticContainers = candidateRecords.map((candidate, index) => {
              const capturedCards = candidate.cardNodes.slice(0, 40).map(card => {
                const cardText = textOf(card).slice(0, 480);
                const lines = cardText.split(String.fromCharCode(10)).map(norm).filter(Boolean);
                const actionNodes = Array.from(card.querySelectorAll('button,[role="button"]'))
                  .filter(visible).slice(0, 8);
                const buttonDetails = actionNodes.map(button => ({
                  tag: String(button.tagName || '').toLowerCase(),
                  label: norm(button.innerText || button.textContent
                    || button.getAttribute('aria-label') || button.getAttribute('title')
                    || button.getAttribute('data-state')).slice(0, 80),
                  role: String(button.getAttribute('role') || ''),
                  aria_label: String(button.getAttribute('aria-label') || ''),
                  title: String(button.getAttribute('title') || '').slice(0, 100),
                  data_icon: String(button.getAttribute('data-icon') || '').slice(0, 48),
                  data_lucide: String(button.getAttribute('data-lucide') || '').slice(0, 48),
                  class_name: String(button.className || '').trim().slice(0, 120),
                  data_slot: String(button.getAttribute('data-slot') || ''),
                  data_state: String(button.getAttribute('data-state') || ''),
                  data_variant: String(button.getAttribute('data-variant') || '').slice(0, 80),
                  data_claimed: String(button.getAttribute('data-claimed') || '').slice(0, 16),
                  data_unavailable: String(button.getAttribute('data-unavailable') || '').slice(0, 16),
                  disabled: !!button.disabled,
                  aria_disabled: String(button.getAttribute('aria-disabled') || '')
                }));
                const classNameText = node => {
                  if (!node) return '';
                  const classAttribute = typeof node.getAttribute === 'function'
                    ? node.getAttribute('class') : null;
                  if (typeof classAttribute === 'string' && classAttribute.trim()) {
                    return classAttribute;
                  }
                  const className = node.className;
                  if (typeof className === 'string') return className;
                  if (className && typeof className.baseVal === 'string'
                      && className.baseVal.trim()) return className.baseVal;
                  if (className && typeof className.animVal === 'string'
                      && className.animVal.trim()) return className.animVal;
                  return '';
                };
                const iconHints = Array.from(card.querySelectorAll(
                  'svg,img,[role="img"],[data-icon],[data-lucide],[aria-label],[title]'
                )).filter(visible).filter(node => {
                  const actionAncestor = node.closest('button,[role="button"]');
                  const signals = [node.getAttribute('aria-label'), node.getAttribute('title'),
                    node.getAttribute('alt'), node.getAttribute('data-icon'),
                    node.getAttribute('data-lucide'), node.getAttribute('data-state'),
                    classNameText(node)].join(' ').toLowerCase();
                  return !!actionAncestor || /lock|locked|claim|deliver|redeem|collect|check|status|icon/.test(signals);
                }).slice(0, 16).map(node => {
                  const actionAncestor = node.closest('button,[role="button"]');
                  const isSvg = String(node.tagName || '').toLowerCase() === 'svg';
                  const firstPath = isSvg ? node.querySelector('path') : null;
                  return {
                    tag: String(node.tagName || '').toLowerCase(),
                    aria_label: String(node.getAttribute('aria-label') || '').slice(0, 100),
                    title: String(node.getAttribute('title') || '').slice(0, 100),
                    alt: String(node.getAttribute('alt') || '').slice(0, 100),
                    data_icon: String(node.getAttribute('data-icon') || '').slice(0, 48),
                    data_lucide: String(node.getAttribute('data-lucide') || '').slice(0, 48),
                    data_state: String(node.getAttribute('data-state') || '').slice(0, 48),
                    role: String(node.getAttribute('role') || '').slice(0, 32),
                    class_name: classNameText(node).replace(/\s+/g, ' ').trim().slice(0, 160),
                    text: textOf(node).slice(0, 80),
                    inside_action: !!actionAncestor,
                    action_data_variant: String(actionAncestor?.getAttribute('data-variant') || '').slice(0, 80),
                    action_data_unavailable: String(actionAncestor?.getAttribute('data-unavailable') || '').slice(0, 16),
                    view_box: isSvg ? String(node.getAttribute('viewBox') || '').slice(0, 48) : '',
                    path_count: isSvg ? node.querySelectorAll('path').length : 0,
                    path_d_prefix: String(firstPath?.getAttribute('d') || '').trim().slice(0, 64)
                  };
                });
                const statusElements = Array.from(card.querySelectorAll(
                  'button,[role="button"],span,p,div,[data-state],[aria-label]'
                )).filter(visible).filter(node => {
                  const label = lower(textOf(node) || node.getAttribute('aria-label')
                    || node.getAttribute('data-state'));
                  return statusTerms.has(label);
                }).slice(0, 8).map(node => ({
                  tag: String(node.tagName || '').toLowerCase(),
                  text: textOf(node).slice(0, 80),
                  role: String(node.getAttribute('role') || ''),
                  aria_label: String(node.getAttribute('aria-label') || ''),
                  class_name: classNameText(node).trim().slice(0, 120),
                  data_state: String(node.getAttribute('data-state') || '')
                }));
                const cr = card.getBoundingClientRect();
                const cardNumberTokens = numberTokens(cardText);
                const thresholds = milestoneThresholds.filter(value => cardNumberTokens.includes(value));
                return {
                  tag: String(card.tagName || '').toLowerCase(),
                  class_name: String(card.className || '').trim().slice(0, 120),
                  test_id: String(card.getAttribute('data-testid') || '').slice(0, 80),
                  role: String(card.getAttribute('role') || ''),
                  aria_label: String(card.getAttribute('aria-label') || ''),
                  data_slot: String(card.getAttribute('data-slot') || ''),
                  data_state: String(card.getAttribute('data-state') || ''),
                  text_snippet: cardText,
                  button_labels: buttonDetails.map(item => item.label).filter(Boolean),
                  button_details: buttonDetails,
                  exact_status_text_hints: lines.filter(line => statusTerms.has(line.toLowerCase())).slice(0, 8),
                  status_elements: statusElements,
                  icon_hints: iconHints,
                  milestone_number_hints: thresholds,
                  rect: {x:Math.round(cr.x),y:Math.round(cr.y),
                    width:Math.round(cr.width),height:Math.round(cr.height)}
                };
              });
              return {
                index,
                ...candidate.metadata,
                captured_card_count: capturedCards.length,
                captured_cards: capturedCards
              };
            });
            } else {
            const scrollCandidates = Array.from(document.querySelectorAll('div,section,ul'))
              .filter(el => visible(el) && !el.closest('[role="dialog"],[aria-modal="true"]'))
              .filter(el => {
                const style = getComputedStyle(el);
                return el.clientWidth > 180 && el.clientHeight > 80
                  && (el.scrollWidth > el.clientWidth + 8 || /auto|scroll/.test(style.overflowX || ''));
              })
              .sort((a,b) => (b.clientWidth*b.clientHeight) - (a.clientWidth*a.clientHeight))
              .slice(0, 3);
            const milestoneThresholds = [
              3,6,12,15,18,56,59,62,65,123,126,129,141,147,
              186,189,192,195,400,600,680,750,880,950,1000
            ];
            const statusTerms = new Set([
              'claim','claim all','delivered','already delivered','claimed',
              'already claimed','collected','redeemed','locked'
            ]);
              diagnosticContainers = scrollCandidates.map((container, index) => {
              const r = container.getBoundingClientRect();
              const maxScroll = Math.max(0, container.scrollWidth - container.clientWidth);
              const cards = Array.from(container.children).filter(visible).slice(0, 40).map(child => {
                const cr = child.getBoundingClientRect();
                const text = norm(child.innerText || child.textContent || '').slice(0, 320);
                const lines = text.split(/\n+/).map(norm).filter(Boolean);
                const labels = Array.from(child.querySelectorAll('button,[role="button"]'))
                  .filter(visible).slice(0, 8)
                  .map(button => lower(button.innerText || button.textContent || button.getAttribute('aria-label')).slice(0, 48));
                const statusHints = lines.filter(line => statusTerms.has(line.toLowerCase())).slice(0, 8);
                const thresholdHints = milestoneThresholds.filter(value =>
                  new RegExp('(^|\\D)' + value + '(?=\\D|$)').test(text)
                );
                return {
                  tag: String(child.tagName || '').toLowerCase(),
                  class_name: String(child.className || '').replace(/\s+/g, ' ').trim().slice(0, 120),
                  test_id: String(child.getAttribute('data-testid') || '').slice(0, 80),
                  text_snippet: text,
                  button_labels: labels,
                  exact_status_text_hints: statusHints,
                  milestone_number_hints: thresholdHints,
                  rect: {x:Math.round(cr.x),y:Math.round(cr.y),width:Math.round(cr.width),height:Math.round(cr.height)}
                };
              });
              return {
                index,
                tag: String(container.tagName || '').toLowerCase(),
                class_name: String(container.className || '').replace(/\s+/g, ' ').trim().slice(0, 120),
                test_id: String(container.getAttribute('data-testid') || '').slice(0, 80),
                rect: {x:Math.round(r.x),y:Math.round(r.y),width:Math.round(r.width),height:Math.round(r.height)},
                client_width: container.clientWidth,
                scroll_width: container.scrollWidth,
                scroll_left: Math.round(container.scrollLeft),
                max_scroll_left: Math.round(maxScroll),
                at_start: container.scrollLeft <= 2,
                at_end: container.scrollLeft >= maxScroll - 2,
                direct_child_count: container.children.length,
                visible_child_count: Array.from(container.children).filter(visible).length,
                captured_cards: cards
              };
            });
              candidateContainerCount = diagnosticContainers.length;
            }
            const path = (location.pathname || '').toLowerCase();
            const title = lower(document.title || '');
            const leadText = lower((document.body && document.body.innerText || '').slice(0, 900));
            const cloudflare = /cloudflare|just a moment|checking your browser|verify you are human/.test(title + ' ' + leadText);
            const validPage = path.includes('/progression-program') && !cloudflare;
            return {
              valid_page:validPage, url:location.href, title:document.title || '',
              claimable_count:claimableCards.length,
              delivered_count:deliveredControls.length,
              button:claimableCards.length ? claimableCards[0].button : null,
              button_text:claimableCards.length ? claimableCards[0].button_text : null,
              card_signature:claimableCards.length ? claimableCards[0].card_signature : null,
              card_text:claimableCards.length ? claimableCards[0].card_text : null,
              claimable_cards:claimableCards,
              delivered_cards:uniqueDeliveredCards,
              delivered_signatures:deliveredSignatures,
              terminal_card_signatures:deliveredSignatures,
              inspection_diagnostics: {
                page_path: path,
                ready_state: String(document.readyState || ''),
                viewport: {width:window.innerWidth || 0,height:window.innerHeight || 0},
                body_text_length: (document.body && document.body.innerText || '').length,
                page_valid: validPage,
                visible_claimable_count: claimableCards.length,
                visible_delivered_control_count: deliveredControls.length,
                candidate_container_count: candidateContainerCount,
                carousel_containers: diagnosticContainers,
                completeness_verdict: 'not_established',
                delivery_verdict: 'not_established',
                diagnostic_version: diagnosticRailCapture ? 2 : 1
              }
            };
        """, diagnostic_rail_capture)
        if not isinstance(snapshot, dict):
            return None
        _record_progression_inspection_snapshot(driver, snapshot)
        return snapshot
    except Exception as exc:
        log(f"⚠️ Progression state inspection failed: {type(exc).__name__}")
        return None


def _dismiss_progression_popups(driver):
    """Clear all safely dismissible layers; unknown blockers stop the claim."""
    # Small unit-test fakes without the WebDriver browser API are not live pages.
    # A real Selenium WebDriver always exposes execute_script; never fall back to
    # the generic production close_popup() when inspection fails.
    if not callable(getattr(driver, "execute_script", None)):
        return True, "non-browser test double"
    return dismiss_all_safe_popups(driver, log=log, max_popups=8, timeout=2.5)


def _scroll_progression_carousel(driver):
    """Advance horizontal reward carousels without dispatching any claim click."""
    try:
        moved = driver.execute_script(r"""
            const visible = el => {
              const r = el.getBoundingClientRect(), s = getComputedStyle(el);
              return !!(el.getClientRects().length && r.width > 0 && r.height > 0
                && s.display !== 'none' && s.visibility !== 'hidden');
            };
            const candidates = Array.from(document.querySelectorAll('div,section,ul'))
              .filter(el => visible(el) && el.scrollWidth > el.clientWidth + 40
                && el.clientWidth > 180 && el.clientHeight > 80
                && !el.closest('[role="dialog"],[aria-modal="true"]'))
              .sort((a,b) => (b.clientWidth*b.clientHeight) - (a.clientWidth*a.clientHeight));
            if (!candidates.length) return false;
            let changed = false;
            for (const el of candidates.slice(0, 4)) {
              const before = el.scrollLeft;
              const step = Math.max(260, Math.floor(el.clientWidth * 0.72));
              el.scrollLeft = Math.min(el.scrollWidth - el.clientWidth, before + step);
              if (el.scrollLeft > before) changed = true;
            }
            return changed;
        """)
        return bool(moved)
    except Exception as exc:
        log(f"⚠️ Progression carousel scan could not advance: {type(exc).__name__}")
        return False


def claim_progression_program_rewards(
    driver, pid, *, target_card_signature=None,
    target_card_text_fragments=None, max_claims_per_visit=6,
    require_unique_claimable_card=False, defer_if_more_claimable=False
):
    """Claim card-bound Progression rewards with popup and portal verification."""
    log("🎯 Checking Progression Program...")
    try:
        driver._progression_diagnostic_player_id = str(pid)
    except Exception:
        pass
    diagnostics_before = len(_PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.get(str(pid), []))
    driver._progression_confirmed_cards_this_run = []

    def _audit_initial_progression_delivered(snapshot):
        cycle = capture_progression_balance(driver, observed_at=get_ist_time())
        cycle_key = str((cycle or {}).get("cycle_id") or "")
        driver._progression_cycle_key = cycle_key
        if not cycle_key:
            return
        for card in (snapshot.get("delivered_cards") or []):
            if not isinstance(card, dict):
                continue
            signature = str(card.get("card_signature") or "").strip()
            if not signature:
                continue
            card_text = str(card.get("card_text") or "").strip()
            reward_name = next(
                (line.strip() for line in card_text.splitlines() if line.strip()),
                "Progression reward tier",
            )
            record_preexisting_portal_claim(
                driver, pid, "progression", signature, reward_name,
                "progression_initial_portal_state",
                cycle_scope="reward_chain", cycle_key=cycle_key,
            )

    result = claim_progression_rewards(
        driver,
        pid,
        log=log,
        bypass_cloudflare=bypass_cloudflare,
        snapshot_fn=_progression_claim_snapshot,
        click_fn=lambda d, button: physical_click(d, button, allow_js_fallback=False),
        update_history=update_claim_history,
        dismiss_popups=_dismiss_progression_popups,
        scroll_carousel=_scroll_progression_carousel,
        sleep=time.sleep,
        verify_polls=16,
        poll_seconds=0.5,
        max_claims_per_visit=max_claims_per_visit,
        target_card_signature=target_card_signature,
        target_card_text_fragments=target_card_text_fragments,
        require_unique_claimable_card=require_unique_claimable_card,
        defer_if_more_claimable=defer_if_more_claimable,
        on_initial_snapshot=_audit_initial_progression_delivered,
    )
    confirmed_cards = list(getattr(driver, "_progression_confirmed_cards_this_run", []) or [])
    if confirmed_cards:
        try:
            history = load_claim_history()
            progression_history = history.setdefault(pid, {}).setdefault("progression", {})
            ledger = progression_history.setdefault("confirmed_cards", [])
            if not isinstance(ledger, list):
                ledger = []
                progression_history["confirmed_cards"] = ledger
            for item in confirmed_cards:
                signature = str(item.get("card_signature") or "")
                cycle_key = str(item.get("cycle_key") or "")
                if signature and cycle_key and not any(
                    isinstance(saved, dict)
                    and str(saved.get("cycle_key") or "") == cycle_key
                    and str(saved.get("card_signature") or "") == signature
                    for saved in ledger
                ):
                    ledger.append({
                        **item,
                        "claimed_at": get_ist_time().isoformat(),
                        "verification": "delivered",
                    })
            save_claim_history(history)
        except Exception as exc:
            log(f"⚠️ Could not save the exact Progression tier claim ledger: {type(exc).__name__}")
    diagnostics_after = len(_PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.get(str(pid), []))
    if diagnostics_after == diagnostics_before and bool(getattr(driver, "_progression_deferred", False)):
        _record_progression_inspection_defer_without_snapshot(
            driver, pid, getattr(driver, "_progression_deferred_reason", "")
        )
    return result


def _queued_progression_empty_scan_has_complete_rail_evidence(player_id, snapshots):
    """Require a stable, fully traversed captured rail before resolving an empty queued scan.

    This is deliberately narrower than portal-wide completeness: only a v2 diagnostic
    proving a stable, unique captured rail from its start to its end, with no Claimable
    or Unknown cards, can close this specific inspection obligation.
    """
    if not isinstance(snapshots, list) or not snapshots:
        return False
    if any(
        not isinstance(item, dict) or str(item.get("diagnostic_version") or "") != "2"
        for item in snapshots
    ):
        return False
    try:
        summary = build_progression_inspection_diagnostic_summary(
            {str(player_id): snapshots},
            configured_player_count=1,
        )
        accounts = summary.get("accounts") or []
        if (
            summary.get("accounts_with_completed_rail_scan") != 1
            or len(accounts) != 1
            or accounts[0].get("player_id_last4") != str(player_id)[-4:]
        ):
            return False
        rail = accounts[0].get("normalized_progression_rail") or {}
        totals = rail.get("card_status_totals") or {}
        selected = rail.get("selected_rail") or {}
        if not rail.get("captured_rail_scan_completed"):
            return False
        if int(totals.get("Claimable", -1)) != 0 or int(totals.get("Unknown", -1)) != 0:
            return False
        known_cards = int(totals.get("Delivered", 0)) + int(totals.get("Locked", 0))
        observed_milestones = rail.get("observed_milestone_thresholds") or []
        if known_cards <= 0 or known_cards != len(observed_milestones):
            return False

        selected_index = selected.get("container_index")
        selected_class = str(selected.get("container_class") or "")
        saw_start = False
        saw_end = False
        for snapshot in accounts[0].get("snapshots") or []:
            containers = snapshot.get("carousel_containers") or []
            matching = [
                item for item in containers
                if isinstance(item, dict)
                and item.get("index") == selected_index
                and str(item.get("class_name") or "") == selected_class
            ]
            if len(matching) != 1:
                return False
            container = matching[0]
            max_scroll = container.get("max_scroll_left")
            no_horizontal_overflow = isinstance(max_scroll, int) and max_scroll == 0
            saw_start = saw_start or bool(container.get("at_start")) or no_horizontal_overflow
            saw_end = saw_end or bool(container.get("at_end")) or no_horizontal_overflow
        return saw_start and saw_end
    except (TypeError, ValueError, OverflowError, KeyError, AttributeError):
        return False


def _run_queued_progression_inspection(driver, pid, stats, queue_entry=None):
    """Reinspect Progression only; exact-target entries never fall back to generic clicks."""
    queued = isinstance(queue_entry, dict) and bool(queue_entry)
    queue_entry = queue_entry if isinstance(queue_entry, dict) else {}
    if queued:
        stats["progression_reinspection_attempted"] = True
    stats["progression_checked"] = False

    if queued and bool(queue_entry.get("manual_attention_required")):
        stats["progression_reinspection_attempted"] = False
        stats["progression_deferred"] = True
        stats["progression_unconfirmed"] = bool(queue_entry.get("requires_exact_target"))
        stats["progression_unconfirmed_card_signature"] = (
            queue_entry.get("target_card_signature")
        )
        stats["progression_claim_attempted"] = False
        stats["progression_deferred_reason"] = (
            "Manual-attention hold blocks Progression inspection until an owner-authorized audited release."
        )
        log(f"⛔ {pid}: Progression manual-attention hold is active; no inspection or claim click permitted.")
        return stats

    target_signature = str(queue_entry.get("target_card_signature") or "").strip()
    raw_fragments = queue_entry.get("target_card_text_fragments")
    target_fragments = ()
    if isinstance(raw_fragments, (list, tuple)):
        target_fragments = tuple(
            str(item).strip() for item in raw_fragments if str(item).strip()
        )
    requires_exact = bool(queue_entry.get("requires_exact_target"))
    if raw_fragments is not None and not target_fragments:
        stats["progression_deferred"] = True
        stats["progression_unconfirmed"] = bool(requires_exact)
        stats["progression_deferred_reason"] = (
            "Queued Progression target selector is malformed; refusing a generic claim scan."
        )
        stats["progression_claim_attempted"] = False
        log(f"⏭️ {pid}: queued Progression selector is invalid; no claim click permitted.")
        return stats
    if requires_exact and not target_signature:
        stats["progression_deferred"] = True
        stats["progression_unconfirmed"] = True
        stats["progression_deferred_reason"] = (
            "A previously attempted Progression card has no safe saved identity; "
            "refusing a generic claim scan or any claim click."
        )
        stats["progression_claim_attempted"] = False
        log(f"⏭️ {pid}: queued Progression reinspection held; exact target identity is unavailable.")
        return stats

    capture_rail = bool(queued and not target_signature and not target_fragments)
    previous_capture = getattr(driver, "_progression_diagnostic_rail_capture", None)
    previous_limit = getattr(driver, "_progression_diagnostic_snapshot_limit", None)
    previous_reset_attempted = getattr(driver, "_progression_diagnostic_rail_reset_attempted", None)
    diagnostics_before = len(_PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.get(str(pid), []))
    if capture_rail:
        driver._progression_diagnostic_rail_capture = True
        driver._progression_diagnostic_rail_reset_attempted = False
        # A seven-position carousel sweep needs more than the default six snapshots.
        driver._progression_diagnostic_snapshot_limit = 24

    try:
        if target_signature:
            claimed = claim_progression_program_rewards(
                driver, pid,
                target_card_signature=target_signature,
                max_claims_per_visit=1,
            )
        elif target_fragments:
            claimed = claim_progression_program_rewards(
                driver, pid,
                target_card_text_fragments=target_fragments,
                max_claims_per_visit=1,
            )
        else:
            # Queue servicing is always bounded to one claim. A target-specific
            # selector is preferred when the deferred inspection has a known card.
            claimed = claim_progression_program_rewards(
                driver, pid,
                max_claims_per_visit=1,
                require_unique_claimable_card=True,
                defer_if_more_claimable=True,
            )
        stats["progression"] = int(stats.get("progression", 0) or 0) + int(claimed or 0)
        confirmed_cards = list(getattr(driver, "_progression_confirmed_cards_this_run", []) or [])
        if confirmed_cards:
            existing_cards = list(stats.get("progression_confirmed_cards", []) or [])
            existing_keys = {
                (str(item.get("cycle_key") or ""), str(item.get("card_signature") or ""))
                for item in existing_cards if isinstance(item, dict)
            }
            for card in confirmed_cards:
                if not isinstance(card, dict):
                    continue
                identity = (str(card.get("cycle_key") or ""), str(card.get("card_signature") or ""))
                if identity[0] and identity[1] and identity not in existing_keys:
                    existing_cards.append(dict(card))
                    existing_keys.add(identity)
            stats["progression_confirmed_cards"] = existing_cards
        if (
            capture_rail
            and int(claimed or 0) == 0
            and not bool(getattr(driver, "_progression_claim_attempted", False))
            and bool(getattr(driver, "_progression_deferred", False))
            and "no currently visible claimable reward" in str(
                getattr(driver, "_progression_deferred_reason", "") or ""
            ).casefold()
        ):
            recorded = _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.get(str(pid), [])
            new_snapshots = list(recorded[diagnostics_before:])
            if _queued_progression_empty_scan_has_complete_rail_evidence(pid, new_snapshots):
                driver._progression_deferred = False
                driver._progression_deferred_reason = None
                driver._progression_unconfirmed = False
                driver._progression_unconfirmed_card_signature = None
                driver._progression_checked = True
                driver._progression_inspection_complete = True
                stats["progression_inspection_resolution"] = "no_claimable_in_captured_rail"
                stats["progression_inspection_resolution_note"] = (
                    "The captured Progression rail was scanned from start to end with stable, "
                    "unique milestone identities; no Claimable or Unknown cards were observed. "
                    "This does not establish portal-wide inventory completeness."
                )
                log(
                    f"✅ {pid}: queued Progression inspection complete; the captured rail "
                    "was fully traversed and contained no Claimable or Unknown cards."
                )

        stats["progression_unconfirmed"] = bool(
            getattr(driver, "_progression_unconfirmed", False)
        )
        stats["progression_unconfirmed_card_signature"] = getattr(
            driver, "_progression_unconfirmed_card_signature", None
        )
        stats["progression_deferred"] = bool(
            getattr(driver, "_progression_deferred", False)
        )
        stats["progression_deferred_reason"] = getattr(
            driver, "_progression_deferred_reason", None
        )
        stats["progression_claim_attempted"] = bool(
            getattr(driver, "_progression_claim_attempted", False)
        )
        stats["progression_checked"] = bool(
            getattr(driver, "_progression_checked", not stats["progression_deferred"])
        )
        stats["progression_inspection_complete"] = bool(
            getattr(driver, "_progression_inspection_complete", False)
        )
        if queued:
            log(
                f"{'⏭️' if stats['progression_deferred'] else ('🚩' if stats['progression_unconfirmed'] else '✅')} "
                f"{pid}: queued Progression reinspection "
                f"{'deferred' if stats['progression_deferred'] else ('still unconfirmed' if stats['progression_unconfirmed'] else 'completed')}; "
                f"{stats['progression']} claim(s) portal-confirmed."
            )
    except Exception as exc:
        # If a click may already have been dispatched, keep only the exact target
        # supplied by the safety helper. Otherwise this remains an inspection defer.
        attempted = bool(getattr(driver, "_progression_claim_attempted", False))
        stats["progression_claim_attempted"] = attempted
        # An exact-target entry may represent a click from an earlier run.
        # A new pre-click exception does not clear that older unconfirmed claim.
        stats["progression_unconfirmed"] = bool(attempted or requires_exact)
        stats["progression_unconfirmed_card_signature"] = getattr(
            driver, "_progression_unconfirmed_card_signature", None
        ) or (target_signature or None)
        stats["progression_deferred"] = not attempted
        stats["progression_deferred_reason"] = (
            None if attempted
            else f"Queued Progression reinspection failed before a claim click ({type(exc).__name__})."
        )
        stats["progression_checked"] = False
        log(f"🚩 {pid}: queued Progression reinspection raised {type(exc).__name__}.")
    finally:
        if capture_rail:
            try:
                if previous_capture is None:
                    delattr(driver, "_progression_diagnostic_rail_capture")
                else:
                    driver._progression_diagnostic_rail_capture = previous_capture
                if previous_limit is None:
                    delattr(driver, "_progression_diagnostic_snapshot_limit")
                else:
                    driver._progression_diagnostic_snapshot_limit = previous_limit
                if previous_reset_attempted is None:
                    delattr(driver, "_progression_diagnostic_rail_reset_attempted")
                else:
                    driver._progression_diagnostic_rail_reset_attempted = previous_reset_attempted
            except Exception:
                pass
    return stats




def process_player_progression_only(pid, has_loyalty, is_new, queue_entry, run_label):
    """Run one queued Progression inspection without touching other reward categories."""
    start = get_ist_time()
    stats = {
        "pid": pid,
        "display_name": None,
        "display_name_captured_at_ist": None,
        "is_new": bool(is_new),
        "has_loyalty": bool(has_loyalty),
        "processing_mode": "progression_queue_only",
        "daily": 0,
        "store": 0,
        "store_temp": 0,
        "store_possible": 0,
        "store_temp_possible": 0,
        "store_temp_skipped": True,
        "store_temp_status": "not_checked",
        "promotions_observed": [],
        "promotion_scan_completed": False,
        "promotion_popup_blocked": False,
        "event_rewards": [],
        "event_reward_claims": 0,
        "event_rewards_retry_required": False,
        "snowflake_balance": None,
        "promotion_detection_failed": False,
        "retry_required": False,
        "progression": 0,
        "progression_checked": False,
        "progression_unconfirmed": False,
        "progression_unconfirmed_card_signature": None,
        "progression_deferred": False,
        "progression_deferred_reason": None,
        "progression_claim_attempted": False,
        "progression_reinspection_attempted": True,
        "loyalty": 0,
        "daily_skipped": True,
        "store_skipped": [True, True, True],
        "loyalty_skipped": True,
        "skipped_all": False,
        "status": "Failed",
        "fail_reason": None,
        "duration_s": 0,
        "possible": 0,
        "daily_portal_status": "not_checked",
        "store_portal_status": ["not_checked", "not_checked", "not_checked"],
        "daily_unconfirmed": False,
        "store_unconfirmed_indices": [],
        "store_claimed_indices": [],
        "grenade_balance": None,
        "snowflake_balance": None,
        "standard_rewards_checked": False,
    }

    if isinstance(queue_entry, dict) and bool(queue_entry.get("manual_attention_required")):
        reason = (
            "Manual-attention hold blocks Progression execution until an owner-authorized audited release."
        )
        stats["status"] = "Partial"
        stats["fail_reason"] = reason
        stats["progression_deferred"] = True
        stats["progression_deferred_reason"] = reason
        stats["progression_unconfirmed"] = bool(queue_entry.get("requires_exact_target"))
        stats["progression_unconfirmed_card_signature"] = queue_entry.get("target_card_signature")
        stats["progression_claim_attempted"] = False
        stats["progression_reinspection_attempted"] = False
        stats["retry_required"] = True
        log(f"⛔ {pid}: Progression manual-attention hold is active; browser startup refused.")
        return stats

    driver = None
    try:
        init_player_history(pid)
        log(f"\n🎯 {pid}" + (" 🆕 NEW ID" if is_new else "") + f"  [{run_label}] — Progression queue-only recovery")
        driver = create_driver()
        if not login_to_hub(driver, pid):
            stats["status"] = "Login Failed"
            stats["fail_reason"] = "Could not authenticate for the Progression-only recovery session"
            stats["progression_deferred"] = True
            stats["progression_unconfirmed"] = bool(
                (queue_entry or {}).get("requires_exact_target")
            )
            stats["progression_unconfirmed_card_signature"] = (
                (queue_entry or {}).get("target_card_signature")
            )
            stats["progression_deferred_reason"] = (
                "Immediate Progression recovery login failed; no Progression inspection or claim click was attempted."
            )
            stats["retry_required"] = True
            return stats

        display_name = capture_display_name(driver)
        if display_name:
            stats["display_name"] = display_name
            stats["display_name_captured_at_ist"] = get_ist_time().isoformat()
        driver._portal_claim_audit_enabled = True
        driver._portal_claim_display_name = display_name
        driver._portal_claim_run_label = run_label
        driver._preexisting_portal_claims = []

        _run_queued_progression_inspection(driver, pid, stats, queue_entry)
        _record_grenade_balance_if_available(
            driver, pid, is_new_account=is_new, stats=stats
        )
        if stats.get("progression_deferred") or stats.get("progression_unconfirmed"):
            stats["status"] = "Partial"
            stats["fail_reason"] = stats.get("progression_deferred_reason") or (
                "Progression inspection remains unresolved"
            )
            stats["retry_required"] = True
        elif stats.get("progression_checked"):
            stats["status"] = "Claims Made" if int(stats.get("progression", 0) or 0) else "Success"
        else:
            stats["status"] = "Partial"
            stats["fail_reason"] = "Progression inspection did not complete"
            stats["progression_deferred"] = True
            stats["progression_deferred_reason"] = stats["fail_reason"]
            stats["retry_required"] = True
    except Exception as exc:
        attempted = bool(getattr(driver, "_progression_claim_attempted", False)) if driver else False
        stats["progression_claim_attempted"] = attempted
        stats["progression_unconfirmed"] = bool(
            getattr(driver, "_progression_unconfirmed", False) if driver else False
        ) or attempted or bool((queue_entry or {}).get("requires_exact_target"))
        stats["progression_unconfirmed_card_signature"] = (
            getattr(driver, "_progression_unconfirmed_card_signature", None) if driver else None
        ) or stats.get("progression_unconfirmed_card_signature") or (
            (queue_entry or {}).get("target_card_signature")
        )
        stats["progression_deferred"] = not attempted
        stats["progression_deferred_reason"] = (
            None if attempted
            else f"Progression-only recovery raised {type(exc).__name__}; inspection remains queued."
        )
        stats["status"] = "Partial"
        stats["fail_reason"] = stats["progression_deferred_reason"] or (
            "Progression claim delivery remains unconfirmed"
        )
        stats["retry_required"] = True
        log(f"🚩 {pid}: Progression-only recovery raised {type(exc).__name__}.")
    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass
        stats["duration_s"] = max(0, int((get_ist_time() - start).total_seconds()))
    return stats


def _mark_queued_progression_inspection_attempt(meta, pid, run_label):
    """Reserve this run label in local bot_meta before browser processing; workflow saves runtime-state."""
    entry = mark_progression_inspection_attempt(
        meta,
        pid,
        slot_label=run_label,
        reset_date=_current_reset_date(),
        now=get_ist_time().isoformat(),
    )
    if entry:
        save_bot_meta(meta)
        log(f"🎯 Deferred Progression inspection reserved for account …{str(pid)[-4:]} in {run_label}.")
    return entry


def _record_queued_progression_inspection_result(meta, pid, result, run_label):
    action = record_progression_inspection_result(
        meta,
        pid,
        result,
        run_label=run_label,
        now=get_ist_time().isoformat(),
        source_run_id=os.getenv("GITHUB_RUN_ID"),
        reset_date=_current_reset_date(),
    )
    if action:
        save_bot_meta(meta)
        log(
            f"{'✅' if action == 'resolved' else '⏭️'} Deferred Progression queue "
            f"{action} for account …{str(pid)[-4:]}."
        )
    return action


def _preserve_queued_progression_state(meta, pid, result, reason):
    """Keep an unserviced queue item visible and prevent other recovery paths clearing it."""
    entry = get_pending_progression_inspection(meta, pid)
    if not entry:
        return result
    updated = dict(result or {})
    updated["progression_checked"] = False
    updated["progression_deferred"] = True
    updated["progression_unconfirmed"] = bool(
        updated.get("progression_unconfirmed") or entry.get("requires_exact_target")
    )
    updated["progression_unconfirmed_card_signature"] = (
        updated.get("progression_unconfirmed_card_signature")
        or entry.get("target_card_signature")
    )
    updated["progression_deferred_reason"] = str(reason or (
        "Progression inspection remains queued; this execution path did not inspect Progression."
    ))
    updated["progression_claim_attempted"] = False
    updated["progression_reinspection_attempted"] = False
    return updated


def _non_progression_recovery_candidate(result):
    """Ignore a queued Progression-only ambiguity when deciding broad recovery scope."""
    candidate = dict(result or {})
    candidate["progression_unconfirmed"] = False
    return _full_claim_recovery_candidate(candidate)


def _record_grenade_balance_for_player(driver, pid, *, is_new_account, stats):
    """Read the cumulative portal counter and update only its separate baseline file."""
    observed_at = get_ist_time()
    snapshot = capture_progression_balance(driver, observed_at=observed_at)
    if not snapshot:
        log(f"⚠️ GRENADE_BALANCE=NOT_VALIDATED for {pid}: Reward Chain counter was not readable.")
        return {
            "status": "not_validated",
            "reason": "Authenticated Progression Reward Chain counter was not readable.",
        }

    claimed_indices = set()
    for value in stats.get("store_claimed_indices", []) or []:
        try:
            claimed_indices.add(int(value))
        except (TypeError, ValueError):
            continue
    for index, skipped in enumerate(stats.get("store_skipped", []) or [], start=1):
        if skipped:
            claimed_indices.add(index)
    store_fully_checked = bool(
        stats.get("standard_rewards_checked")
        and not (stats.get("store_unconfirmed_indices") or [])
        and claimed_indices.issuperset({1, 2, 3})
    )

    try:
        state = load_grenade_balance_state(GRENADE_BALANCE_FILE)
        updated, result = evaluate_progression_balance(
            snapshot,
            state,
            pid,
            reset_date=daily_reset_date(observed_at),
            is_new_account=bool(is_new_account),
            store_rewards_fully_checked=store_fully_checked,
        )
        save_grenade_balance_state(updated, GRENADE_BALANCE_FILE)
    except Exception as exc:
        log(f"⚠️ GRENADE_BALANCE=NOT_VALIDATED for {pid}: tracker state error ({type(exc).__name__}).")
        return {
            "status": "not_validated",
            "reason": f"Separate Grenade baseline state could not be read or saved ({type(exc).__name__}).",
        }

    result["store_rewards_fully_checked"] = store_fully_checked
    status = result.get("status")
    if status in {"below_minimum", "counter_regressed"}:
        log(
            f"🚩 GRENADE_BALANCE=ATTENTION for {pid}: "
            f"observed={result.get('current_count')} minimum={result.get('expected_minimum')} "
            f"deficit={result.get('deficit', 0)} status={status}"
        )
    elif status == "pass":
        log(
            f"✅ GRENADE_BALANCE=PASS for {pid}: "
            f"observed={result.get('current_count')} minimum={result.get('expected_minimum')} "
            f"next_milestone={result.get('next_milestone')}"
        )
    elif status == "pending_baseline":
        log(f"⏳ GRENADE_BALANCE=BASELINE_PENDING for {pid}: three Store rewards are not yet fully verified.")
    return result


def _record_grenade_balance_if_available(driver, pid, *, is_new_account, stats):
    """Capture the Reward Chain counter whenever this authenticated session reached its page.

    Progression card inspection can be deferred by a popup/overlay while the
    authenticated page and read-only Reward Chain banner remain in the DOM.
    Balance capture is independent of claimability and inspection completion:
    it may record a fresh count, but it never changes queue status or dispatches
    a reward click. A slot-blocked account that never opened the Progression
    page is deliberately left unobserved.
    """
    if not isinstance(stats, dict):
        return None
    current_url = str(getattr(driver, "current_url", "") or "").lower()
    progression_page_loaded = "/progression-program" in current_url.split("?", 1)[0].split("#", 1)[0]
    if not stats.get("progression_checked") and not progression_page_loaded:
        return None
    balance = _record_grenade_balance_for_player(
        driver, pid, is_new_account=is_new_account, stats=stats
    )
    stats["grenade_balance"] = balance
    return balance


def run_event_reward_checks(driver, pid, *, only_program_ids=None, retry_thresholds_by_program=None, max_claims_per_program=None):
    """Check active temporary point programmes for the currently logged-in ID."""
    try:
        event_results = claim_configured_event_rewards(
            driver,
            pid,
            log=log,
            physical_click=physical_click,
            bypass_cloudflare=bypass_cloudflare,
            close_popup=close_popup,
            only_program_ids=only_program_ids,
            retry_thresholds_by_program=retry_thresholds_by_program,
            max_claims_per_program=max_claims_per_program,
        )
    except Exception as exc:
        error = f"{type(exc).__name__}: {str(exc)[:180]}"
        log(f"❌ Event reward configuration/check failed for {pid}: {error}")
        event_results = [{
            "program_id": "event-config",
            "name": "Event rewards configuration",
            "slug": "",
            "status": "error",
            "balance": None,
            "next_threshold": None,
            "tiers_total": 0,
            "tiers_delivered": 0,
            "claims_this_run": [],
            "tiers": [],
            "retry_required": True,
            "error": error,
            "end_at": None,
        }]

    if event_results:
        history = init_player_history(pid)
        event_history = history[pid].setdefault("event_rewards", {})
        for event in event_results:
            program_id = str(event.get("program_id") or "unknown")
            previous = event_history.get(program_id, {})
            previous = previous if isinstance(previous, dict) else {}
            cycle = int(event.get("cycle", 0) or 0)
            now_iso = get_ist_time().isoformat()
            prior_ledger = list(previous.get("claim_ledger", []) or [])
            for delivered in (event.get("preexisting_delivered") or []):
                if not isinstance(delivered, dict):
                    continue
                try:
                    threshold = int(delivered.get("threshold"))
                except (TypeError, ValueError):
                    continue
                if any(
                    isinstance(saved, dict)
                    and int(saved.get("cycle", -1) or -1) == cycle
                    and int(saved.get("threshold", -1) or -1) == threshold
                    and str(saved.get("verification") or "") == "delivered"
                    for saved in prior_ledger
                ):
                    continue
                reward_items = delivered.get("reward")
                reward_text = "; ".join(str(item) for item in reward_items if str(item)) if isinstance(reward_items, list) else str(reward_items or "")
                record_preexisting_portal_claim(
                    driver, pid, "event", f"{program_id}:{threshold}",
                    f"{event.get('name') or 'Temporary Event'} — {reward_text or f'Tier {threshold}'}",
                    "event_initial_portal_state",
                    cycle_scope=f"event:{program_id}", cycle_key=f"{program_id}:{cycle}",
                )
            claim_ledger = merge_claim_ledger(
                prior_ledger,
                event.get("claims_this_run", []),
                cycle=cycle,
                claimed_at=now_iso,
            )

            event_history[program_id] = {
                **previous,
                "name": event.get("name"),
                "slug": event.get("slug"),
                "points_label": event.get("points_label") or previous.get("points_label") or "points",
                "cycle": cycle,
                "checked_at": now_iso,
                "balance": event.get("balance"),
                "next_threshold": event.get("next_threshold"),
                "tiers_total": event.get("tiers_total", 0),
                "tiers_delivered": event.get("tiers_delivered", 0),
                "tiers": event.get("tiers", []),
                "claims_this_run": event.get("claims_this_run", []),
                "claim_ledger": claim_ledger,
                "status": event.get("status"),
                "retry_required": bool(event.get("retry_required")),
                "retry_thresholds": list(event.get("retry_thresholds") or []),
                "error": event.get("error"),
                "end_at": event.get("end_at"),
            }
        save_claim_history(history)
    return event_results


def _loyalty_result_attention_flags(result):
    """Separate an incomplete read from an actual Loyalty claim confirmation gap."""
    result = result if isinstance(result, dict) else {}
    status = str(result.get("status") or "").strip().casefold()
    claim_unconfirmed = bool(result.get("unconfirmed_tiers")) or status in {
        "click_failed", "claim_unconfirmed",
    }
    inspection_incomplete = status in {
        "blocked", "unavailable", "inspection_incomplete", "error",
        "claim_limit_reached", "not_checked",
    }
    return {
        "claim_unconfirmed": claim_unconfirmed,
        "inspection_incomplete": inspection_incomplete,
    }


def claim_loyalty_program(driver, pid):
    """Inspect all Loyalty tiers; only same-tier Delivered transitions count as claims."""
    h = init_player_history(pid)
    loyalty_history = h.setdefault(pid, {}).setdefault(
        "loyalty", {"last_claim": None, "next_available": None, "status": "unknown"}
    )
    loyalty_history.setdefault("confirmed_tiers", [])

    def on_preexisting_delivered(tier, cycle_key):
        tier_key = str(tier.get("tier_key") or "").strip()
        if not tier_key or not cycle_key:
            return
        tier_name = str(tier.get("tier_name") or "Loyalty tier").strip()
        threshold = tier.get("threshold")
        reward_label = f"{tier_name} ({threshold} LP)" if threshold is not None else tier_name
        record_preexisting_portal_claim(
            driver, pid, "loyalty", tier_key, reward_label,
            "loyalty_initial_portal_state",
            cycle_scope="loyalty_program", cycle_key=cycle_key,
        )

    def on_confirmed_delivery(tier, cycle_key):
        tier_key = str(tier.get("tier_key") or "").strip()
        if not tier_key or not cycle_key:
            raise ValueError("Loyalty tier identity or programme cycle is unavailable")
        history = load_claim_history()
        record = history.setdefault(pid, {}).setdefault("loyalty", {})
        ledger = record.setdefault("confirmed_tiers", [])
        if not isinstance(ledger, list):
            ledger = []
            record["confirmed_tiers"] = ledger
        if any(
            isinstance(item, dict)
            and str(item.get("cycle_key") or "") == cycle_key
            and str(item.get("tier_key") or "") == tier_key
            and str(item.get("verification") or "") == "delivered"
            for item in ledger
        ):
            return
        ledger.append({
            "cycle_key": cycle_key,
            "tier_key": tier_key,
            "tier_name": str(tier.get("tier_name") or "Loyalty tier"),
            "threshold": tier.get("threshold"),
            "claimed_at": get_ist_time().isoformat(),
            "verification": "delivered",
        })
        save_claim_history(history)

    def native_loyalty_click(_driver, button):
        try:
            button.click()
            return True
        except Exception as exc:
            log(f"⚠️ Loyalty native click failed: {type(exc).__name__}")
            return False

    log("🏆 Inspecting Loyalty Program tiers and claimable rewards...")
    result = claim_loyalty_rewards(
        driver,
        log=log,
        bypass_cloudflare=bypass_cloudflare,
        dismiss_popups=_dismiss_progression_popups,
        click_native=native_loyalty_click,
        on_preexisting_delivered=on_preexisting_delivered,
        on_confirmed_delivery=on_confirmed_delivery,
        sleep=time.sleep,
        observed_at=lambda: get_ist_time().isoformat(),
        max_claims_per_visit=12,
        verify_polls=16,
        poll_seconds=0.5,
    )
    driver._loyalty_program_result = result
    driver._loyalty_program_snapshot = (
        result.get("snapshot") if isinstance(result.get("snapshot"), dict) else None
    )
    claimed = int(result.get("claimed_count", 0) or 0)
    status = str(result.get("status") or "error")
    flags = _loyalty_result_attention_flags(result)
    claim_unconfirmed = flags["claim_unconfirmed"]
    inspection_incomplete = flags["inspection_incomplete"]
    if claimed:
        update_claim_history(pid, "loyalty", claimed_count=claimed)
    elif claim_unconfirmed:
        update_claim_history(pid, "loyalty", unconfirmed=True)
    elif status == "checked":
        update_claim_history(pid, "loyalty", attempted=True)
    elif not inspection_incomplete:
        update_claim_history(pid, "loyalty", attempted=True)
    else:
        # A failed/ambiguous read is not evidence that a claim was clicked.
        log("⚠️ Loyalty inspection incomplete; no claim attempt was recorded in claim history.")
    try:
        driver.save_screenshot(f"loyalty_{pid}.png")
    except Exception:
        pass
    lp_value = ((result.get("snapshot") or {}).get("lp_balance") or {}).get("value")
    log(
        f"🏆 Loyalty check: {claimed} same-tier Delivered confirmation(s) · "
        f"status={status} · LP={lp_value if lp_value is not None else 'unavailable'}"
    )
    was_clean_no_claim = status == "checked" and claimed == 0 and not claim_unconfirmed and not inspection_incomplete
    return claimed, was_clean_no_claim


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 9 — PLAYER PROCESSING
# ═══════════════════════════════════════════════════════════════════════════════

def process_player(
    pid, has_loyalty, is_new, run_label, *,
    progression_reinspection=None,
    progression_inspection_blocked=False,
):
    start = get_ist_time()
    stats = {
        "pid":             pid,
        "display_name":    None,   # captured after login; replaces raw ID in email
        "preexisting_portal_claims": [],
        "is_new":          is_new,
        "has_loyalty":     has_loyalty,
        "daily":           0,
        "store":           0,          # the 3 established daily Store cards
        "store_temp":      0,          # compatibility count: verified promotional claims this run
        "store_possible":  0,
        "store_temp_possible": 0,       # compatibility count: live claimable promotions seen
        "store_temp_skipped": True,
        "store_temp_status": "not_found",
        "promotions_observed": [],
        "promotion_scan_completed": False,
        "promotion_popup_blocked": False,
        "event_rewards": [],
        "event_reward_claims": 0,
        "event_rewards_retry_required": False,
        "processing_mode": "full_claim",
        "promotion_detection_failed": False,
        "retry_required": False,
        "progression":     0,
        "loyalty":         0,
        "loyalty_program": None,
        "loyalty_unconfirmed": False,
        "loyalty_inspection_incomplete": False,
        "daily_skipped":   False,
        "store_skipped":   [False, False, False],
        "loyalty_skipped": False,
        "skipped_all":     False,
        "status":          "Failed",
        "fail_reason":     None,
        "duration_s":      0,
        "possible":        0,
        "daily_portal_status": "unknown",
        "store_portal_status": ["unknown", "unknown", "unknown"],
        "daily_unconfirmed": False,
        "store_unconfirmed_indices": [],
        "store_claimed_indices": [],
        "progression_unconfirmed": False,
        "progression_unconfirmed_card_signature": None,
        "progression_deferred": False,
        "progression_deferred_reason": None,
        "progression_claim_attempted": False,
        "progression_reinspection_attempted": bool(progression_reinspection),
        "grenade_balance": None,
        "standard_rewards_checked": False,
        "progression_checked": True,
    }

    init_player_history(pid)

    # Do not smart-skip any ID: a future promotion may appear even when all daily
    # rewards are on cooldown. Every full-roster cycle inspects the live Store page.

    driver = None
    try:
        log(f"\n🚀 {pid}" + (" 🆕 NEW ID" if is_new else "") + f"  [{run_label}]")
        driver = create_driver()

        if not login_to_hub(driver, pid):
            stats["status"]      = "Login Failed"
            stats["fail_reason"] = "Could not authenticate"
            stats["duration_s"] = int((get_ist_time() - start).total_seconds())
            return stats

        # Capture display name right after login — used in email instead of raw player ID
        stats["display_name"] = capture_display_name(driver)
        stats["display_name_captured_at_ist"] = get_ist_time().isoformat() if stats["display_name"] else None
        driver._portal_claim_audit_enabled = True
        driver._portal_claim_display_name = stats["display_name"]
        driver._portal_claim_run_label = run_label
        driver._preexisting_portal_claims = []

        # Daily
        d, d_skip, d_unconfirmed = claim_daily_rewards(driver, pid)
        stats["daily"] = d
        stats["daily_skipped"] = d_skip
        stats["daily_unconfirmed"] = bool(d_unconfirmed)
        if not d_skip:
            stats["possible"] += 1

        # Store — each established daily reward is targeted by its visible card label.
        # Reset the live-detection flag for this account; the dynamic scanner sets it
        # when the live Store DOM could not be inspected reliably.
        driver._promotion_discovery_failed = False
        (store_count, store_skips, promotions,
         store_unconfirmed, store_claimed_indices) = claim_store_rewards(driver, pid)
        stats["store"] = store_count
        stats["store_skipped"] = store_skips
        stats["store_unconfirmed_indices"] = list(store_unconfirmed)
        stats["store_claimed_indices"] = list(store_claimed_indices)
        stats["standard_rewards_checked"] = True
        stats["promotions_observed"] = promotions
        stats["promotion_scan_completed"] = True
        stats["promotion_scan_diagnostics"] = dict(
            getattr(driver, "_promotion_scan_diagnostics", {}) or {}
        )
        stats["promotion_popup_blocked"] = any(promo.get("status") == "popup_blocked" for promo in promotions)
        stats["promotion_detection_failed"] = bool(getattr(driver, "_promotion_discovery_failed", False))
        stats["store_temp"] = sum(1 for promo in promotions if promo.get("status") == "claimed_this_run")
        stats["store_temp_skipped"] = not bool(promotions)
        stats["store_temp_possible"] = sum(int(promo.get("claimable_observed", 0) or 0) for promo in promotions)
        stats["store_temp_status"] = "not_found" if not promotions else "observed"
        stats["store_possible"] = sum(1 for sk in stats["store_skipped"] if not sk)
        stats["possible"] += stats["store_possible"] + stats["store_temp_possible"]

        if stats["store"] > 0 or stats["store_temp"] > 0:
            log("⏳ Waiting for server to process Store/promotion claims...")
            time.sleep(3)

        # Progression
        driver._progression_unconfirmed = False
        if progression_reinspection:
            _run_queued_progression_inspection(
                driver, pid, stats, progression_reinspection
            )
        elif progression_inspection_blocked:
            stats["progression_checked"] = False
            stats["progression_deferred"] = True
            stats["progression_deferred_reason"] = (
                "Queued Progression inspection was not run because this backup slot "
                "was already consumed or the per-reset attempt cap was reached. "
                "No new claim click was attempted."
            )
            stats["progression_claim_attempted"] = False
        else:
            p = claim_progression_program_rewards(driver, pid)
            stats["progression"] = p
            stats["progression_confirmed_cards"] = list(
                getattr(driver, "_progression_confirmed_cards_this_run", []) or []
            )
            stats["progression_unconfirmed"] = bool(getattr(driver, "_progression_unconfirmed", False))
            stats["progression_unconfirmed_card_signature"] = getattr(driver, "_progression_unconfirmed_card_signature", None)
            stats["progression_deferred"] = bool(getattr(driver, "_progression_deferred", False))
            stats["progression_deferred_reason"] = getattr(driver, "_progression_deferred_reason", None)
            stats["progression_claim_attempted"] = bool(getattr(driver, "_progression_claim_attempted", False))
            stats["progression_checked"] = bool(getattr(driver, "_progression_checked", not stats["progression_deferred"]))
        _record_grenade_balance_if_available(
            driver, pid, is_new_account=is_new, stats=stats
        )

        # Loyalty
        if has_loyalty:
            l, l_skip = claim_loyalty_program(driver, pid)
            stats["loyalty"] = l
            stats["loyalty_skipped"] = l_skip
            loyalty_result = getattr(driver, "_loyalty_program_result", {})
            stats["loyalty_program"] = loyalty_result if isinstance(loyalty_result, dict) else {}
            loyalty_flags = _loyalty_result_attention_flags(loyalty_result)
            stats["loyalty_unconfirmed"] = loyalty_flags["claim_unconfirmed"]
            stats["loyalty_inspection_incomplete"] = loyalty_flags["inspection_incomplete"]
            if not l_skip:
                stats["possible"] += 1
        else:
            stats["loyalty_skipped"] = True
            log("ℹ️  Loyalty not enrolled for this ID")

        # Limited-time point programmes run last, using the existing authenticated browser session.
        stats["event_rewards"] = run_event_reward_checks(driver, pid)
        stats["event_reward_claims"] = event_claim_count(stats["event_rewards"])
        stats["event_rewards_retry_required"] = event_retry_required(stats["event_rewards"])
        _capture_snowflake_balance_for_reporting(driver, stats)
        if stats["event_rewards_retry_required"]:
            stats["retry_required"] = True
            stats["fail_reason"] = "One or more limited-time event reward claims could not be confirmed"

        # Determine status
        claimed_now = (stats["daily"] + stats["store"] + stats.get("store_temp", 0)
                       + stats.get("loyalty", 0) + stats.get("event_reward_claims", 0))
        possible    = stats["possible"]
        if possible == 0:
            stats["status"] = "Success" if stats["event_reward_claims"] > 0 else "All Skipped (Cooldown)"
        elif claimed_now >= possible:
            stats["status"] = "Success"
        elif claimed_now > 0:
            stats["status"] = "Partial"
        else:
            stats["status"] = "No Rewards"

        standard_claim_unconfirmed = bool(
            stats.get("daily_unconfirmed")
            or stats.get("store_unconfirmed_indices")
            or stats.get("progression_unconfirmed")
            or stats.get("loyalty_unconfirmed")
        )
        if standard_claim_unconfirmed:
            stats["retry_required"] = True
            if stats["status"] not in ("Login Failed", "Error", "Failed"):
                stats["status"] = "Partial"
            stats["fail_reason"] = "One or more standard rewards were not confirmed by the live portal"

        if stats.get("loyalty_inspection_incomplete"):
            if stats["status"] not in ("Login Failed", "Error", "Failed"):
                stats["status"] = "Partial"
            if not stats.get("fail_reason"):
                stats["fail_reason"] = (
                    "Loyalty Program inspection incomplete; "
                    "unclassified tier cards were not clicked"
                )

        promotion_unconfirmed = any(
            promo.get("status") in ("claim_unconfirmed", "click_failed", "available")
            for promo in promotions
        )
        if (stats["promotion_detection_failed"] or promotion_unconfirmed
                or stats["event_rewards_retry_required"]):
            stats["retry_required"] = True
            if stats["status"] not in ("Login Failed", "Error", "Failed"):
                stats["status"] = "Partial"
            if not stats.get("fail_reason"):
                stats["fail_reason"] = (
                    "Dynamic promotional-card detection was inconclusive"
                    if stats["promotion_detection_failed"]
                    else ("At least one promotional claim was not confirmed by the portal"
                          if promotion_unconfirmed else "One or more event reward claims could not be confirmed")
                )

        total_inc_prog = _player_claim_total(stats)
        log(f"🎉 {pid}: {total_inc_prog} claimed "
            f"(D:{stats['daily']} S:{stats['store']} Promotions:{stats['store_temp']} "
            f"P:{stats['progression']} L:{stats['loyalty']} Event:{stats['event_reward_claims']})")

    except Exception as e:
        log(f"❌ Error: {e}")
        stats["status"]      = "Error"
        stats["fail_reason"] = str(e)[:120]
    finally:
        if driver:
            stats["preexisting_portal_claims"] = list(
                getattr(driver, "_preexisting_portal_claims", []) or []
            )
            try:
                driver.quit()
            except:
                pass

    stats["duration_s"] = int((get_ist_time() - start).total_seconds())

    snap = get_reward_status(pid)
    stats["store_next"]   = snap["store_next"]
    stats["daily_next"]   = snap["daily_next"]
    stats["loyalty_next"] = snap.get("loyalty_next")
    stats["daily_portal_status"] = snap.get("daily_status", "unknown")
    stats["store_portal_status"] = snap.get("store_status", ["unknown", "unknown", "unknown"])

    return stats



def _event_retry_targets(event_results):
    """Return exact programme/tier targets that failed portal verification this pass."""
    targets = {}
    for event in event_results or []:
        if not isinstance(event, dict) or not event.get("retry_required"):
            continue
        program_id = str(event.get("program_id") or "").strip()
        if not program_id:
            continue
        thresholds = []
        for raw in (event.get("retry_thresholds") or []):
            try:
                threshold = int(raw)
            except (TypeError, ValueError, OverflowError):
                continue
            if threshold >= 0 and threshold not in thresholds:
                thresholds.append(threshold)
        if thresholds:
            targets[program_id] = thresholds
    return targets



def _recovery_targets_from_result(result):
    """Serialize only the unresolved target identities needed by one later recovery pass."""
    result = result if isinstance(result, dict) else {}
    status = str(result.get("status") or "")
    store_indices = []
    for raw in result.get("store_unconfirmed_indices") or []:
        try:
            index = int(raw)
        except (TypeError, ValueError, OverflowError):
            continue
        if index in STORE_DAILY_LABELS and index not in store_indices:
            store_indices.append(index)

    event_results = [
        dict(item) for item in (result.get("event_rewards") or [])
        if isinstance(item, dict) and item.get("retry_required")
    ]
    event_targets = _event_retry_targets(event_results)
    store_indices.sort()
    progression_pending = bool(
        result.get("progression_unconfirmed")
        and not result.get("progression_deferred")
        and not result.get("progression_reinspection_attempted")
    )
    return {
        "login_retry": status == "Login Failed",
        "processing_error": status in ("Error", "Failed") and status != "Login Failed",
        "daily_unconfirmed": bool(result.get("daily_unconfirmed")),
        "store_unconfirmed_indices": store_indices,
        "progression_unconfirmed": progression_pending,
        "progression_card_signature": (
            str(result.get("progression_unconfirmed_card_signature") or "").strip() or None
            if progression_pending else None
        ),
        "event_retry_required": bool(
            result.get("event_rewards_retry_required") or event_results
        ),
        "event_thresholds_by_program": event_targets,
        "event_rewards": event_results,
    }



def build_outstanding_bot_followups(
    results, meta, *, reset_date=None, run_label="", report_observation_audit=None
):
    """Build report-only follow-ups from current-reset pending coverage and exact saved targets."""
    meta = meta if isinstance(meta, dict) else {}
    reset_date = str(reset_date or _current_reset_date())
    coverage = meta.get("full_claim_coverage")
    coverage = coverage if isinstance(coverage, dict) else {}
    display_names = meta.get("player_display_names")
    display_names = display_names if isinstance(display_names, dict) else {}
    current_results = {}
    current_targets = {}
    for result in results if isinstance(results, list) else []:
        if not isinstance(result, dict):
            continue
        pid = str(result.get("pid") or "").strip().upper()
        if pid and _full_claim_recovery_candidate(result):
            current_results[pid] = result
            current_targets[pid] = _recovery_targets_from_result(result)

    def prior_targets(pid):
        for key in ("last_run", "last_full_run"):
            record = meta.get(key)
            if not isinstance(record, dict):
                continue
            retry_ids = record.get("retry_player_ids")
            retry_ids = {str(value or "").strip().upper() for value in retry_ids} if isinstance(retry_ids, list) else set()
            if pid not in retry_ids:
                continue
            saved = record.get("retry_targets_by_player")
            saved = saved.get(pid) if isinstance(saved, dict) else None
            if isinstance(saved, dict) and saved:
                return dict(saved), str(record.get("run_label") or "")
        return {}, ""

    def has_exact_reward_target(targets):
        return bool(
            targets.get("daily_unconfirmed")
            or targets.get("store_unconfirmed_indices")
            or (targets.get("progression_unconfirmed") and targets.get("progression_card_signature"))
            or targets.get("event_thresholds_by_program")
        )

    entries = []
    for raw_pid, state in coverage.items():
        pid = str(raw_pid or "").strip().upper()
        if not pid or not isinstance(state, dict):
            continue
        if (
            state.get("reset_date") != reset_date
            or state.get("status") != "pending"
            or state.get("retry_required") is not True
        ):
            continue

        current = current_targets.get(pid)
        source_label = str(run_label or "")
        if isinstance(current, dict):
            targets = dict(current)
            # A login/processing failure does not supersede a previously saved
            # reward target because that account did not reach a new reward check.
            if (
                not has_exact_reward_target(targets)
                and (targets.get("login_retry") or targets.get("processing_error"))
            ):
                previous, previous_label = prior_targets(pid)
                if previous:
                    targets = dict(previous)
                    targets["login_retry"] = bool(targets.get("login_retry") or current.get("login_retry"))
                    targets["processing_error"] = bool(targets.get("processing_error") or current.get("processing_error"))
                    source_label = previous_label or source_label
        else:
            targets, source_label = prior_targets(pid)

        labels = []
        if targets.get("daily_unconfirmed"):
            labels.append("Daily Reward")
        for raw_index in targets.get("store_unconfirmed_indices") or []:
            try:
                index = int(raw_index)
            except (TypeError, ValueError, OverflowError):
                continue
            if index in STORE_DAILY_LABELS:
                labels.append(STORE_DAILY_LABELS[index])
        if targets.get("progression_unconfirmed"):
            labels.append(
                "Progression Program — saved exact card target"
                if targets.get("progression_card_signature")
                else "Progression Program — pending marker; card signature unavailable"
            )
        event_targets = targets.get("event_thresholds_by_program")
        if isinstance(event_targets, dict):
            for program_id, thresholds in sorted(event_targets.items(), key=lambda item: str(item[0]).casefold()):
                program = str(program_id or "").strip()
                if not program:
                    continue
                values = []
                for raw_threshold in thresholds if isinstance(thresholds, list) else []:
                    try:
                        threshold = int(raw_threshold)
                    except (TypeError, ValueError, OverflowError):
                        continue
                    if threshold not in values:
                        values.append(threshold)
                if values:
                    labels.append(
                        f"Event Reward · {program} · tier threshold(s) {', '.join(str(value) for value in sorted(values))}"
                    )
        if targets.get("event_retry_required") and not any(label.startswith("Event Reward") for label in labels):
            labels.append("Event Rewards — saved retry marker; exact tier identity unavailable")
        if targets.get("login_retry"):
            labels.append("Account login verification")
        if targets.get("processing_error"):
            labels.append("Account processing verification")
        labels = list(dict.fromkeys(labels))
        if not labels:
            labels.append("Exact reward target not retained — manual verification required")

        result = current_results.get(pid, {})
        display_name = str(result.get("display_name") or display_names.get(pid) or "IGN unavailable").strip()[:80]
        entries.append({
            "player_id_last4": pid[-4:],
            "display_name": display_name,
            "targets": labels,
            "source_run_label": source_label or str(state.get("last_run_label") or ""),
            "status": (
                "Saved target · portal availability not revalidated"
                if has_exact_reward_target(targets)
                else "Account-level follow-up · verify before any reward retry"
            ),
        })
    audit = report_observation_audit if isinstance(report_observation_audit, dict) else {}
    for item in audit.get("attention_items", []) if isinstance(audit.get("attention_items"), list) else []:
        if not isinstance(item, dict):
            continue
        # These are report-only evidence gaps. They never enter the saved retry
        # target map, alter full_claim_coverage, or dispatch a recovery workflow.
        entries.append({
            "player_id_last4": str(item.get("player_id_last4") or "ROSTER")[-6:],
            "display_name": str(item.get("display_name") or "Reporting observation"),
            "targets": list(item.get("targets") or ["Portal observation incomplete"]),
            "reason": str(item.get("reason") or "Evidence is incomplete; manual review required."),
            "source_run_label": str(run_label or ""),
            "status": "Report-only · no claim retry scheduled",
            "report_only": True,
        })
    return sorted(entries, key=lambda item: (str(item.get("display_name") or "").casefold(), item.get("player_id_last4") or ""))



def _recovery_result_from_saved_targets(pid, targets):
    """Reconstruct a minimal result object from persisted, exact reward targets."""
    targets = targets if isinstance(targets, dict) else {}
    event_results = [
        {**dict(item), "claims_this_run": []}
        for item in (targets.get("event_rewards") or [])
        if isinstance(item, dict)
    ]
    event_thresholds = targets.get("event_thresholds_by_program")
    if isinstance(event_thresholds, dict):
        known_programs = {
            str(item.get("program_id") or "") for item in event_results
        }
        for program_id, thresholds in event_thresholds.items():
            program_id = str(program_id or "").strip()
            if not program_id or program_id in known_programs:
                continue
            event_results.append({
                "program_id": program_id,
                "retry_required": True,
                "retry_thresholds": list(thresholds or []),
                "claims_this_run": [],
                "tiers": [],
            })

    store_indices = []
    for raw in targets.get("store_unconfirmed_indices") or []:
        try:
            index = int(raw)
        except (TypeError, ValueError, OverflowError):
            continue
        if index in STORE_DAILY_LABELS and index not in store_indices:
            store_indices.append(index)

    login_retry = bool(targets.get("login_retry"))
    processing_error = bool(targets.get("processing_error"))
    daily_pending = bool(targets.get("daily_unconfirmed"))
    progression_pending = bool(targets.get("progression_unconfirmed"))
    progression_signature = str(targets.get("progression_card_signature") or "").strip() or None
    event_pending = bool(targets.get("event_retry_required") or any(
        item.get("retry_required") for item in event_results
    ))
    return {
        "pid": pid,
        "display_name": None,
        "preexisting_portal_claims": [],
        "is_new": False,
        "has_loyalty": False,
        "processing_error": processing_error,
        "processing_mode": "full_claim",
        "status": "Login Failed" if login_retry else ("Error" if processing_error else "Partial"),
        "fail_reason": "Targeted post-run recovery from the saved failure identities",
        "daily": 0,
        "daily_skipped": False,
        "daily_unconfirmed": daily_pending,
        "store": 0,
        "store_skipped": [False, False, False],
        "store_unconfirmed_indices": store_indices,
        "store_claimed_indices": [],
        "store_possible": len(store_indices),
        "store_temp": 0,
        "store_temp_possible": 0,
        "store_temp_skipped": True,
        "store_temp_status": "not_found",
        "promotions_observed": [],
        "promotion_scan_completed": False,
        "promotion_detection_failed": False,
        "progression": 0,
        "progression_unconfirmed": progression_pending,
        "progression_unconfirmed_card_signature": progression_signature,
        "progression_deferred": False,
        "progression_deferred_reason": None,
        "progression_claim_attempted": False,
        "progression_checked": True,
        "loyalty": 0,
        "loyalty_skipped": True,
        "event_rewards": event_results,
        "event_reward_claims": event_claim_count(event_results),
        "event_rewards_retry_required": event_pending,
        "retry_required": True,
        "standard_rewards_checked": True,
        "possible": (
            int(daily_pending) + len(store_indices) + int(progression_pending)
            + sum(
                len(item.get("retry_thresholds") or [])
                for item in event_results if isinstance(item, dict)
            )
        ),
        "duration_s": 0,
        "daily_portal_status": "unknown",
        "store_portal_status": ["unknown", "unknown", "unknown"],
    }


def recover_player_from_saved_targets(
    pid, has_loyalty, is_new, run_label, targets, *,
    progression_inspection_blocked=False,
):
    """Run post-primary recovery only from the target identities saved by that run.

    Returns (result, coverage_was_rechecked). Missing/invalid target metadata is
    explicitly deferred; it never falls back to process_player() or a full claim.
    """
    if not isinstance(targets, dict):
        result = {
            "pid": pid,
            "display_name": None,
            "preexisting_portal_claims": [],
            "is_new": is_new,
            "has_loyalty": has_loyalty,
            "processing_mode": "full_claim",
            "status": "Partial",
            "fail_reason": "Post-run recovery deferred: exact failed reward targets were not saved",
            "retry_required": True,
            "recovery_deferred": True,
            "daily": 0,
            "store": 0,
            "store_temp": 0,
            "progression": 0,
            "loyalty": 0,
            "daily_unconfirmed": False,
            "store_unconfirmed_indices": [],
            "progression_unconfirmed": False,
            "event_rewards": [],
            "event_reward_claims": 0,
            "event_rewards_retry_required": False,
            "promotions_observed": [],
            "duration_s": 0,
            "immediate_recovery": {
                "attempted": False,
                "status": "deferred",
                "categories": ["Saved target metadata missing"],
                "resolved_categories": [],
                "unresolved_categories": ["Saved target metadata missing"],
                "reason": "The recovery worker refused to run the normal full-account claim path because exact failed targets were unavailable.",
                "click_limit_per_target": 1,
            },
        }
        log(f"⏭️ Post-run recovery deferred for {pid}: no saved target identities; no reward clicks attempted")
        return result, False

    target_result = _recovery_result_from_saved_targets(pid, targets)
    if progression_inspection_blocked:
        # A queue-owned Progression target is not replayed by the general
        # post-run observer. It stays visible in reporting and in the queue.
        target_result["progression_deferred"] = True
        target_result["progression_deferred_reason"] = (
            "Progression remains in the deferred-inspection queue; the general "
            "recovery observer did not retry this target."
        )
        target_result["progression_checked"] = False
        target_result["progression_claim_attempted"] = False
    has_safe_target = bool(
        target_result.get("status") == "Login Failed"
        or target_result.get("processing_error")
        or target_result.get("daily_unconfirmed")
        or target_result.get("store_unconfirmed_indices")
        or target_result.get("progression_unconfirmed")
        or target_result.get("event_rewards_retry_required")
    )
    if not has_safe_target:
        target_result["status"] = "Partial"
        target_result["recovery_deferred"] = True
        target_result["immediate_recovery"] = {
            "attempted": False,
            "status": "deferred",
            "categories": ["No actionable saved target"],
            "resolved_categories": [],
            "unresolved_categories": ["No actionable saved target"],
            "reason": "Saved recovery metadata did not contain a recognized reward target; no reward clicks attempted.",
            "click_limit_per_target": 1,
        }
        log(f"⏭️ Post-run recovery deferred for {pid}: saved target metadata contained no actionable target")
        return target_result, False

    # This invokes the same target-scoped fresh-session recovery as the immediate
    # in-run pass. Login failure is the sole permitted full-account retry because
    # the original attempt never reached a reward page.
    recovered = immediate_recover_player_claims(
        pid, has_loyalty, is_new, run_label, target_result,
        progression_inspection_blocked=progression_inspection_blocked,
    )
    return recovered, True


def _merge_immediate_event_results(original_results, recovered_results):
    """Merge targeted event results while preserving claims made earlier in this run."""
    merged = {
        str(item.get("program_id") or ""): dict(item)
        for item in (original_results or [])
        if isinstance(item, dict) and str(item.get("program_id") or "")
    }
    for recovered in recovered_results or []:
        if not isinstance(recovered, dict):
            continue
        program_id = str(recovered.get("program_id") or "")
        if not program_id:
            continue
        previous = merged.get(program_id, {})
        old_claims = list(previous.get("claims_this_run") or [])
        new_claims = list(recovered.get("claims_this_run") or [])
        seen = set()
        combined_claims = []
        for claim in old_claims + new_claims:
            if not isinstance(claim, dict):
                continue
            key = (str(claim.get("cycle", recovered.get("cycle", 0))), str(claim.get("threshold")))
            if key in seen:
                continue
            seen.add(key)
            combined_claims.append(claim)
        combined = dict(previous)
        combined.update(recovered)
        combined["claims_this_run"] = combined_claims
        merged[program_id] = combined
    return list(merged.values())


def _refresh_player_status_after_immediate_recovery(result):
    """Recalculate account status after live recovery changes its outcome."""
    if str(result.get("status") or "") in ("Login Failed", "Error", "Failed"):
        return
    event_results = result.get("event_rewards") or []
    result["event_reward_claims"] = event_claim_count(event_results)
    result["event_rewards_retry_required"] = event_retry_required(event_results)
    promotion_unconfirmed = any(
        str(promo.get("status") or "") in ("claim_unconfirmed", "click_failed", "available")
        for promo in (result.get("promotions_observed") or [])
        if isinstance(promo, dict)
    )
    standard_unconfirmed = bool(
        result.get("daily_unconfirmed")
        or result.get("store_unconfirmed_indices")
        or result.get("progression_unconfirmed")
    )
    other_attention = bool(
        result.get("promotion_detection_failed")
        or result.get("event_rewards_retry_required")
        or promotion_unconfirmed
    )
    result["retry_required"] = bool(standard_unconfirmed or other_attention)
    if standard_unconfirmed:
        result["status"] = "Partial"
        result["fail_reason"] = "One or more standard rewards remain unconfirmed after immediate recovery"
    elif other_attention:
        result["status"] = "Partial"
        if result.get("event_rewards_retry_required"):
            result["fail_reason"] = "One or more event reward claims remain unconfirmed after immediate recovery"
        elif result.get("promotion_detection_failed"):
            result["fail_reason"] = "Dynamic promotional-card detection remains inconclusive"
        else:
            result["fail_reason"] = "One or more promotional claims remain unconfirmed"
    elif (result.get("immediate_recovery") or {}).get("status") == "resolved":
        result["status"] = "Success"
        result["fail_reason"] = None
    else:
        possible = max(0, int(result.get("possible", 0) or 0))
        claimed_now = (
            int(result.get("daily", 0) or 0)
            + int(result.get("store", 0) or 0)
            + int(result.get("store_temp", 0) or 0)
            + int(result.get("loyalty", 0) or 0)
            + int(result.get("event_reward_claims", 0) or 0)
        )
        if possible == 0:
            result["status"] = "Success" if result.get("event_reward_claims", 0) else "All Skipped (Cooldown)"
        elif claimed_now >= possible:
            result["status"] = "Success"
        elif claimed_now > 0:
            result["status"] = "Partial"
        else:
            result["status"] = "No Rewards"
        result["fail_reason"] = None


def immediate_recover_player_claims(
    pid, has_loyalty, is_new, run_label, result, *,
    progression_reinspection=None,
    progression_inspection_blocked=False,
):
    """Retry only unresolved targets in one fresh, sequential browser session.

    A login failure may receive one normal account pass because the failed first
    attempt never reached reward pages. Otherwise, each identified reward target
    gets at most one additional click. Unidentified targets remain for the
    post-run recovery observer rather than clicking an unrelated reward.
    """
    result = dict(result or {})
    mode = str(result.get("processing_mode") or "full_claim")
    if mode == "promotional_only":
        return result

    login_retry = str(result.get("status") or "") == "Login Failed"
    daily_pending = bool(result.get("daily_unconfirmed"))
    store_indices = []
    for raw_index in (result.get("store_unconfirmed_indices") or []):
        try:
            index = int(raw_index)
        except (TypeError, ValueError, OverflowError):
            continue
        if index in STORE_DAILY_LABELS and index not in store_indices:
            store_indices.append(index)

    progression_pending = bool(
        result.get("progression_unconfirmed")
        and not result.get("progression_deferred")
        and not result.get("progression_reinspection_attempted")
    )
    progression_signature = (
        str(result.get("progression_unconfirmed_card_signature") or "").strip()
        if progression_pending else ""
    )
    event_targets = _event_retry_targets(result.get("event_rewards"))
    deferred_categories = []
    if str(result.get("status") or "") in ("Error", "Failed") and not login_retry:
        deferred_categories.append("General processing error (no safe reward target)")
    if progression_pending and not progression_signature:
        deferred_categories.append("Progression (failed card identity unavailable)")
    if result.get("event_rewards_retry_required") and not event_targets:
        deferred_categories.append("Event rewards (failed tier identity unavailable)")

    categories = []
    if login_retry:
        categories.append("Login / full account")
    else:
        if daily_pending:
            categories.append("Daily Reward")
        categories.extend(f"Store {STORE_DAILY_LABELS[index]}" for index in store_indices)
        if progression_pending and progression_signature:
            categories.append("Progression reward")
        categories.extend(f"Event {program_id}" for program_id in event_targets)

    if not categories and not deferred_categories:
        return result

    recovery = {
        "attempted": False,
        "status": "deferred" if deferred_categories else "not_required",
        "categories": categories + deferred_categories,
        "resolved_categories": [],
        "unresolved_categories": list(deferred_categories),
        "deferred_checks": [],
        "attempted_at": None,
        "finished_at": None,
        "recovery_seconds": 0,
        "click_limit_per_target": 1,
        "reason": None,
    }

    # The original login failure occurred before any reward page interaction.
    # A single standard retry is therefore safe and is deliberately non-recursive.
    if login_retry:
        started = get_ist_time()
        recovery["attempted"] = True
        recovery["status"] = "running"
        recovery["attempted_at"] = started.isoformat()
        log(f"🔁 Immediate recovery: one fresh login retry for {pid} after the initial authentication failure")
        try:
            retried = process_player(
                pid, has_loyalty, is_new, run_label,
                progression_reinspection=progression_reinspection,
                progression_inspection_blocked=progression_inspection_blocked,
            )
            resolved = not _full_claim_recovery_candidate(retried)
            recovery["resolved_categories"] = ["Login / full account"] if resolved else []
            if not resolved:
                recovery["unresolved_categories"].append("Login / full account")
            recovery["reason"] = "Fresh login retry completed" if resolved else "Fresh login retry still has unresolved claims"
            recovery["status"] = "resolved" if resolved and not recovery["unresolved_categories"] else "unresolved"
            recovery["finished_at"] = get_ist_time().isoformat()
            recovery["recovery_seconds"] = max(0, int((get_ist_time() - started).total_seconds()))
            recovery["recovered_claims"] = (
                int(retried.get("daily", 0) or 0) + int(retried.get("store", 0) or 0)
                + int(retried.get("store_temp", 0) or 0) + int(retried.get("progression", 0) or 0)
                + int(retried.get("loyalty", 0) or 0) + event_claim_count(retried.get("event_rewards"))
            )
            retried["immediate_recovery"] = recovery
            retried["duration_s"] = int(retried.get("duration_s", 0) or 0) + recovery["recovery_seconds"]
            log(f"{'✅' if resolved else '🚩'} Immediate login recovery for {pid}: {recovery['status']}")
            return retried
        except Exception as exc:
            recovery["unresolved_categories"].append("Login / full account")
            recovery["reason"] = f"Fresh login retry raised {type(exc).__name__}"
            recovery["status"] = "unresolved"
            recovery["finished_at"] = get_ist_time().isoformat()
            recovery["recovery_seconds"] = max(0, int((get_ist_time() - started).total_seconds()))
            result["immediate_recovery"] = recovery
            return result

    if not categories:
        recovery["reason"] = "No safe reward target could be isolated; post-run recovery remains the backstop."
        result["immediate_recovery"] = recovery
        log(f"⏭️ Immediate recovery deferred for {pid}: {recovery['reason']}")
        return result

    started = get_ist_time()
    recovery["attempted"] = True
    recovery["status"] = "running"
    recovery["attempted_at"] = started.isoformat()
    driver = None
    unresolved = []
    recovered_claims = 0
    recovered_store_claims = 0
    try:
        driver = create_driver()
        if not login_to_hub(driver, pid):
            unresolved.extend(categories)
            recovery["reason"] = "Fresh recovery session could not authenticate; no reward clicks were attempted"
            log(f"🚩 Immediate recovery login failed for {pid}; no claim controls were clicked")
        else:
            recovered_name = capture_display_name(driver)
            if recovered_name:
                result["display_name"] = recovered_name
                result["display_name_captured_at_ist"] = get_ist_time().isoformat()
            driver._portal_claim_audit_enabled = False
            driver._portal_claim_display_name = result.get("display_name")
            driver._portal_claim_run_label = run_label
            driver._preexisting_portal_claims = []

            if daily_pending:
                try:
                    daily_count, daily_skipped, daily_unconfirmed = claim_daily_rewards(
                        driver, pid, max_attempts=1
                    )
                    result["daily"] = int(result.get("daily", 0) or 0) + int(daily_count or 0)
                    recovered_claims += int(daily_count or 0)
                    result["daily_skipped"] = bool(daily_skipped)
                    result["daily_unconfirmed"] = bool(daily_unconfirmed)
                    if daily_skipped and not daily_unconfirmed and not daily_count:
                        result["possible"] = max(0, int(result.get("possible", 0) or 0) - 1)
                    if daily_unconfirmed:
                        unresolved.append("Daily Reward")
                    else:
                        recovery["resolved_categories"].append("Daily Reward")
                    log(f"{'🚩' if daily_unconfirmed else '✅'} Immediate Daily recovery for {pid}: {'still unresolved' if daily_unconfirmed else 'portal verified'}")
                except Exception as exc:
                    unresolved.append("Daily Reward")
                    log(f"🚩 Immediate Daily recovery raised {type(exc).__name__} for {pid}")

            if store_indices:
                try:
                    old_store_possible = int(result.get("store_possible", 0) or 0)
                    old_skipped = list(result.get("store_skipped") or [False, False, False])
                    old_unconfirmed = set(int(x) for x in (result.get("store_unconfirmed_indices") or []))
                    store_count, store_skips, _promotions, store_unconfirmed, store_claimed = claim_store_rewards(
                        driver, pid,
                        reward_indices=store_indices,
                        max_attempts=1,
                        scan_promotions=False,
                    )
                    recovered_store_claims = int(store_count or 0)
                    result["store"] = int(result.get("store", 0) or 0) + recovered_store_claims
                    recovered_claims += recovered_store_claims
                    for index in store_indices:
                        old_skipped[index - 1] = bool(store_skips[index - 1])
                    result["store_skipped"] = old_skipped
                    current_unconfirmed = set(int(x) for x in (store_unconfirmed or []))
                    result["store_unconfirmed_indices"] = sorted(
                        (old_unconfirmed - set(store_indices)) | current_unconfirmed
                    )
                    result["store_claimed_indices"] = sorted(set(
                        int(x) for x in (result.get("store_claimed_indices") or [])
                    ) | {int(x) for x in (store_claimed or [])})
                    resolved_cooldowns = [
                        index for index in store_indices
                        if index not in current_unconfirmed
                        and bool(store_skips[index - 1])
                        and index not in (store_claimed or [])
                    ]
                    if resolved_cooldowns:
                        result["possible"] = max(0, int(result.get("possible", 0) or 0) - len(resolved_cooldowns))
                        result["store_possible"] = max(0, old_store_possible - len(resolved_cooldowns))
                    if current_unconfirmed:
                        unresolved.extend(f"Store {STORE_DAILY_LABELS[index]}" for index in sorted(current_unconfirmed))
                    for index in store_indices:
                        if index not in current_unconfirmed:
                            recovery["resolved_categories"].append(f"Store {STORE_DAILY_LABELS[index]}")
                    log(f"{'🚩' if current_unconfirmed else '✅'} Immediate Store recovery for {pid}: {len(current_unconfirmed)} target card(s) remain unresolved")
                except Exception as exc:
                    unresolved.extend(f"Store {STORE_DAILY_LABELS[index]}" for index in store_indices)
                    log(f"🚩 Immediate Store recovery raised {type(exc).__name__} for {pid}")

            if progression_pending and progression_signature:
                try:
                    progression_count = claim_progression_program_rewards(
                        driver, pid,
                        target_card_signature=progression_signature,
                        max_claims_per_visit=1,
                    )
                    result["progression"] = int(result.get("progression", 0) or 0) + int(progression_count or 0)
                    recovered_claims += int(progression_count or 0)
                    progression_unconfirmed = bool(getattr(driver, "_progression_unconfirmed", True))
                    result["progression_unconfirmed"] = progression_unconfirmed
                    result["progression_unconfirmed_card_signature"] = getattr(
                        driver, "_progression_unconfirmed_card_signature", None
                    )
                    result["progression_deferred"] = bool(getattr(driver, "_progression_deferred", False))
                    result["progression_deferred_reason"] = getattr(driver, "_progression_deferred_reason", None)
                    result["progression_claim_attempted"] = bool(getattr(driver, "_progression_claim_attempted", False))
                    result["progression_checked"] = bool(getattr(driver, "_progression_checked", not result["progression_deferred"]))
                    if progression_unconfirmed:
                        unresolved.append("Progression reward")
                    else:
                        recovery["resolved_categories"].append("Progression reward")
                    log(f"{'🚩' if progression_unconfirmed else '✅'} Immediate Progression recovery for {pid}: {'still unresolved' if progression_unconfirmed else 'target card verified'}")
                except Exception as exc:
                    unresolved.append("Progression reward")
                    log(f"🚩 Immediate Progression recovery raised {type(exc).__name__} for {pid}")
            elif (
                recovered_store_claims > 0
                and not progression_inspection_blocked
                and not result.get("progression_deferred")
                and not result.get("progression_unconfirmed")
                and not result.get("progression_reinspection_attempted")
            ):
                # A newly confirmed Store card can unlock Progression rewards only
                # when this run has not already deferred, left uncertain, or
                # explicitly re-inspected Progression. This prevents an unrelated
                # Store recovery from bypassing the Progression queue slot cap.
                try:
                    progression_count = claim_progression_program_rewards(
                        driver, pid, max_claims_per_visit=6
                    )
                    result["progression"] = int(result.get("progression", 0) or 0) + int(progression_count or 0)
                    recovered_claims += int(progression_count or 0)
                    result["progression_unconfirmed"] = bool(getattr(driver, "_progression_unconfirmed", False))
                    result["progression_unconfirmed_card_signature"] = getattr(
                        driver, "_progression_unconfirmed_card_signature", None
                    )
                    result["progression_deferred"] = bool(getattr(driver, "_progression_deferred", False))
                    result["progression_deferred_reason"] = getattr(driver, "_progression_deferred_reason", None)
                    result["progression_claim_attempted"] = bool(getattr(driver, "_progression_claim_attempted", False))
                    result["progression_checked"] = bool(getattr(driver, "_progression_checked", not result["progression_deferred"]))
                    if result["progression_unconfirmed"]:
                        unresolved.append("Progression reward")
                    elif result["progression_deferred"]:
                        recovery["deferred_checks"].append("Progression eligibility after Store recovery")
                    else:
                        recovery["resolved_categories"].append("Progression eligibility after Store recovery")
                except Exception as exc:
                    result["progression_unconfirmed"] = True
                    unresolved.append("Progression reward")
                    log(f"🚩 Progression recheck after Store recovery raised {type(exc).__name__} for {pid}")

            if event_targets:
                try:
                    recovered_events = run_event_reward_checks(
                        driver, pid,
                        only_program_ids=set(event_targets),
                        retry_thresholds_by_program=event_targets,
                        max_claims_per_program=max(1, max(len(v) for v in event_targets.values())),
                    )
                    result["event_rewards"] = _merge_immediate_event_results(
                        result.get("event_rewards") or [], recovered_events
                    )
                    result["event_reward_claims"] = event_claim_count(result["event_rewards"])
                    result["event_rewards_retry_required"] = event_retry_required(result["event_rewards"])
                    recovered_by_id = {
                        str(item.get("program_id") or ""): item
                        for item in recovered_events if isinstance(item, dict)
                    }
                    for program_id in event_targets:
                        updated = recovered_by_id.get(program_id)
                        label = f"Event {program_id}"
                        if updated and not updated.get("retry_required"):
                            recovery["resolved_categories"].append(label)
                        else:
                            unresolved.append(label)
                    recovered_claims += event_claim_count(recovered_events)
                    log(f"✅ Immediate event recovery checked {len(recovered_events)} targeted programme(s) for {pid}")
                except Exception as exc:
                    unresolved.extend(f"Event {program_id}" for program_id in event_targets)
                    log(f"🚩 Immediate event recovery raised {type(exc).__name__} for {pid}")
    except Exception as exc:
        unresolved.extend(category for category in categories if category not in recovery["resolved_categories"])
        recovery["reason"] = f"Fresh recovery session failed ({type(exc).__name__})"
        log(f"🚩 Immediate recovery session failed for {pid}: {type(exc).__name__}")
    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass

    recovery["unresolved_categories"] = list(dict.fromkeys(
        recovery["unresolved_categories"] + unresolved
    ))
    recovery["resolved_categories"] = list(dict.fromkeys(recovery["resolved_categories"]))
    recovery["status"] = "resolved" if not recovery["unresolved_categories"] else "unresolved"
    recovery["recovery_seconds"] = max(0, int((get_ist_time() - started).total_seconds()))
    recovery["finished_at"] = get_ist_time().isoformat()
    recovery["recovered_claims"] = recovered_claims
    if not recovery["reason"]:
        recovery["reason"] = (
            "All immediate targets were portal-confirmed"
            if recovery["status"] == "resolved"
            else "One or more targets remain unresolved for post-run recovery"
        )
    result["immediate_recovery"] = recovery
    result["duration_s"] = int(result.get("duration_s", 0) or 0) + recovery["recovery_seconds"]
    _refresh_player_status_after_immediate_recovery(result)
    snap = get_reward_status(pid)
    result["daily_next"] = snap.get("daily_next")
    result["store_next"] = snap.get("store_next")
    result["daily_portal_status"] = snap.get("daily_status", "unknown")
    result["store_portal_status"] = snap.get("store_status", ["unknown", "unknown", "unknown"])
    if recovery["status"] == "resolved":
        log(f"✅ Immediate recovery complete for {pid}: {', '.join(recovery['resolved_categories'])}")
    else:
        log(f"🚩 Immediate recovery incomplete for {pid}: {', '.join(recovery['unresolved_categories'])}")
    return result


def process_player_promotions_only(pid, is_new, run_label, *, progression_reinspection=None):
    """Check Store offers/events; optionally service one separately queued Progression inspection."""
    start = get_ist_time()
    stats = {
        "pid": pid,
        "display_name": None,
        "preexisting_portal_claims": [],
        "is_new": is_new,
        "has_loyalty": False,
        "processing_mode": "promotional_only",
        "daily": 0,
        "store": 0,
        "store_temp": 0,
        "store_possible": 0,
        "store_temp_possible": 0,
        "store_temp_skipped": True,
        "store_temp_status": "not_found",
        "promotions_observed": [],
        "event_rewards": [],
        "event_reward_claims": 0,
        "event_rewards_retry_required": False,
        "snowflake_balance": None,
        "promotion_detection_failed": False,
        "promotion_scan_completed": False,
        "promotion_popup_blocked": False,
        "retry_required": False,
        "progression": 0,
        "progression_checked": False,
        "progression_unconfirmed": False,
        "progression_unconfirmed_card_signature": None,
        "progression_deferred": False,
        "progression_deferred_reason": None,
        "progression_claim_attempted": False,
        "progression_reinspection_attempted": bool(progression_reinspection),
        "loyalty": 0,
        "daily_skipped": False,
        "store_skipped": [False, False, False],
        "loyalty_skipped": False,
        "skipped_all": False,
        "status": "Error",
        "fail_reason": None,
        "duration_s": 0,
        "possible": 0,
        "daily_portal_status": "not_checked",
        "store_portal_status": ["not_checked", "not_checked", "not_checked"],
    }
    init_player_history(pid)
    driver = None
    try:
        log(f"\n🎁 Promotional-only check: {pid}" + (" 🆕 NEW ID" if is_new else "") + f"  [{run_label}]")
        driver = create_driver()
        driver._promotion_discovery_failed = False
        if not login_to_hub(driver, pid):
            stats["status"] = "Login Failed"
            stats["fail_reason"] = "Could not authenticate for the promotional check"
            stats["duration_s"] = int((get_ist_time() - start).total_seconds())
            return stats

        stats["display_name"] = capture_display_name(driver)
        stats["display_name_captured_at_ist"] = get_ist_time().isoformat() if stats["display_name"] else None
        driver._portal_claim_audit_enabled = True
        driver._portal_claim_display_name = stats["display_name"]
        driver._portal_claim_run_label = run_label
        driver._preexisting_portal_claims = []
        driver.get("https://hub.vertigogames.co/store")
        bypass_cloudflare(driver)
        time.sleep(2)
        # discover_and_claim_promotions() performs the fail-closed popup check.
        # Do not run the legacy generic close_popup() before that safety check.
        promotions = discover_and_claim_promotions(driver, pid)
        stats["promotions_observed"] = promotions
        stats["promotion_scan_completed"] = True
        stats["promotion_scan_diagnostics"] = dict(
            getattr(driver, "_promotion_scan_diagnostics", {}) or {}
        )
        stats["promotion_popup_blocked"] = any(promo.get("status") == "popup_blocked" for promo in promotions)
        if any(promo.get("status") == "claimed_this_run" for promo in promotions):
            log("⏳ Waiting for Trick & Treat points to settle before checking event tiers...")
            time.sleep(3)
        stats["event_rewards"] = run_event_reward_checks(driver, pid)
        stats["event_reward_claims"] = event_claim_count(stats["event_rewards"])
        stats["event_rewards_retry_required"] = event_retry_required(stats["event_rewards"])
        if progression_reinspection:
            _run_queued_progression_inspection(driver, pid, stats, progression_reinspection)
        _capture_snowflake_balance_for_reporting(driver, stats)
        stats["store_temp"] = sum(1 for promo in promotions if promo.get("status") == "claimed_this_run")
        stats["store_temp_possible"] = sum(int(promo.get("claimable_observed", 0) or 0) for promo in promotions)
        stats["possible"] = stats["store_temp_possible"]
        stats["store_temp_skipped"] = not bool(promotions)
        stats["store_temp_status"] = "not_found" if not promotions else "observed"
        stats["promotion_detection_failed"] = bool(getattr(driver, "_promotion_discovery_failed", False))
        popup_blocked = any(promo.get("status") == "popup_blocked" for promo in promotions)
        stats["promotion_popup_blocked"] = popup_blocked
        unconfirmed = any(
            promo.get("status") in ("claim_unconfirmed", "click_failed", "available", "popup_blocked")
            for promo in promotions
        )
        if (stats["promotion_detection_failed"] or unconfirmed
                or stats["store_temp"] < stats["possible"] or stats["event_rewards_retry_required"]):
            stats["status"] = "Partial"
            stats["retry_required"] = True
            stats["fail_reason"] = (
                "A Store promotion popup could not be safely dismissed; remaining promotions were skipped"
                if popup_blocked
                else ("Dynamic promotional-card detection was inconclusive"
                      if stats["promotion_detection_failed"]
                      else ("At least one observed promotional claim was not confirmed by the portal"
                            if unconfirmed or stats["store_temp"] < stats["possible"]
                            else "One or more limited-time event reward claims could not be confirmed"))
            )
        elif stats["store_temp"] > 0 or stats["event_reward_claims"] > 0:
            stats["status"] = "Promotional / Event Claims Made"
        else:
            # No available offer is a completed check, not a failure.
            stats["status"] = "Promotional Check Complete"
        try:
            driver.save_screenshot(f"store_{pid}.png")
        except Exception:
            pass
    except Exception as exc:
        stats["status"] = "Error"
        stats["fail_reason"] = f"{type(exc).__name__}: {str(exc)[:120]}"
        log(f"❌ Promotional-only check failed: {type(exc).__name__}: {str(exc)[:160]}")
    finally:
        if driver:
            stats["preexisting_portal_claims"] = list(
                getattr(driver, "_preexisting_portal_claims", []) or []
            )
            try:
                driver.quit()
            except Exception:
                pass
    stats["duration_s"] = int((get_ist_time() - start).total_seconds())
    return stats


def process_player_backup_reconciliation(pid, is_new, run_label, *, progression_reinspection=None, progression_inspection_blocked=False):
    """Perform the once-per-reset standard-reward audit plus promotions/events.

    Daily and all three standard Store cards are read from the live portal so stale
    history cannot hide a missed claim. Progression is reopened when a Store Bonus
    changes from available to portal-confirmed.
    """
    start = get_ist_time()
    stats = {
        "pid": pid,
        "display_name": None,
        "preexisting_portal_claims": [],
        "is_new": is_new,
        "has_loyalty": False,
        "processing_mode": "backup_reconciliation",
        "standard_rewards_checked": False,
        "progression_checked": False,
        "progression_unconfirmed": False,
        "progression_unconfirmed_card_signature": None,
        "progression_deferred": False,
        "progression_deferred_reason": None,
        "progression_claim_attempted": False,
        "progression_reinspection_attempted": bool(progression_reinspection),
        "daily": 0,
        "store": 0,
        "store_temp": 0,
        "store_possible": 0,
        "store_temp_possible": 0,
        "store_temp_skipped": True,
        "store_temp_status": "not_found",
        "promotions_observed": [],
        "event_rewards": [],
        "event_reward_claims": 0,
        "event_rewards_retry_required": False,
        "promotion_detection_failed": False,
        "promotion_scan_completed": False,
        "promotion_popup_blocked": False,
        "retry_required": False,
        "progression": 0,
        "grenade_balance": None,
        "daily_unconfirmed": False,
        "store_unconfirmed_indices": [],
        "store_claimed_indices": [],
        "loyalty": 0,
        "daily_skipped": False,
        "store_skipped": [False, False, False],
        "loyalty_skipped": True,
        "skipped_all": False,
        "status": "Error",
        "fail_reason": None,
        "duration_s": 0,
        "possible": 0,
        "daily_portal_status": "unknown",
        "store_portal_status": ["unknown", "unknown", "unknown"],
    }
    init_player_history(pid)
    driver = None
    try:
        log(f"\n🔎 Backup reconciliation: {pid}" + (" 🆕 NEW ID" if is_new else "") + f"  [{run_label}]")
        driver = create_driver()
        driver._promotion_discovery_failed = False
        driver._progression_unconfirmed = False
        if not login_to_hub(driver, pid):
            stats["status"] = "Login Failed"
            stats["fail_reason"] = "Could not authenticate for backup reconciliation"
            stats["duration_s"] = int((get_ist_time() - start).total_seconds())
            return stats

        stats["display_name"] = capture_display_name(driver)
        stats["display_name_captured_at_ist"] = get_ist_time().isoformat() if stats["display_name"] else None
        driver._portal_claim_audit_enabled = True
        driver._portal_claim_display_name = stats["display_name"]
        driver._portal_claim_run_label = run_label
        driver._preexisting_portal_claims = []

        # Recheck Daily live; local history is not allowed to suppress this portal read.
        daily_count, daily_skipped, daily_unconfirmed = claim_daily_rewards(driver, pid)
        stats["daily"] = daily_count
        stats["daily_skipped"] = daily_skipped
        stats["daily_unconfirmed"] = bool(daily_unconfirmed)

        # Recheck all three standard Store cards live, regardless of today's local history.
        store_count, store_skips, promotions, store_unconfirmed, store_claimed_indices = claim_store_rewards(driver, pid)
        stats["store"] = store_count
        stats["store_skipped"] = store_skips
        stats["store_unconfirmed_indices"] = list(store_unconfirmed)
        stats["store_claimed_indices"] = list(store_claimed_indices)
        stats["standard_rewards_checked"] = True
        stats["store_recovered_indices"] = list(getattr(driver, "_store_daily_recovered_indices", []) or [])
        stats["promotions_observed"] = promotions
        stats["promotion_scan_completed"] = True
        stats["promotion_scan_diagnostics"] = dict(
            getattr(driver, "_promotion_scan_diagnostics", {}) or {}
        )
        stats["promotion_popup_blocked"] = any(promo.get("status") == "popup_blocked" for promo in promotions)
        stats["promotion_detection_failed"] = bool(getattr(driver, "_promotion_discovery_failed", False))
        stats["store_temp"] = sum(1 for promo in promotions if promo.get("status") == "claimed_this_run")
        stats["store_temp_possible"] = sum(int(promo.get("claimable_observed", 0) or 0) for promo in promotions)
        stats["store_temp_skipped"] = not bool(promotions)
        stats["store_temp_status"] = "not_found" if not promotions else "observed"
        stats["store_possible"] = sum(1 for skipped in store_skips if not skipped)
        stats["possible"] = (0 if daily_skipped else 1) + stats["store_possible"] + stats["store_temp_possible"]

        if daily_count > 0 or store_count > 0 or stats["store_temp"] > 0:
            log("⏳ Waiting for confirmed Store bonuses/rewards to settle before downstream checks...")
            time.sleep(3)

        # A newly recovered daily Store bonus may unlock a Progression milestone.
        # A separately queued inspection is also serviced here, inside this same
        # authenticated browser session, without reopening the other claim categories.
        recovered_store_indices = list(getattr(driver, "_store_daily_recovered_indices", []) or [])
        if progression_reinspection:
            _run_queued_progression_inspection(
                driver, pid, stats, progression_reinspection
            )
        elif recovered_store_indices and not progression_inspection_blocked:
            log("🎯 Reopening Progression after a portal-confirmed Store Bonus.")
            _run_queued_progression_inspection(driver, pid, stats)
        elif progression_inspection_blocked:
            log("⏭️ Queued Progression inspection held for this backup slot; suppressing the generic Store-bonus recheck.")
        else:
            log("ℹ️ Progression not reopened: no Store Bonus recovery and no deferred inspection is queued")

        _record_grenade_balance_if_available(
            driver, pid, is_new_account=is_new, stats=stats
        )

        stats["event_rewards"] = run_event_reward_checks(driver, pid)
        stats["event_reward_claims"] = event_claim_count(stats["event_rewards"])
        stats["event_rewards_retry_required"] = event_retry_required(stats["event_rewards"])
        _capture_snowflake_balance_for_reporting(driver, stats)

        unconfirmed_promotion = any(
            promo.get("status") in ("claim_unconfirmed", "click_failed", "available")
            for promo in promotions
        )
        standard_unconfirmed = bool(
            stats["daily_unconfirmed"]
            or stats["store_unconfirmed_indices"]
            or stats["progression_unconfirmed"]
        )
        if (standard_unconfirmed or stats["promotion_detection_failed"]
                or unconfirmed_promotion or stats["event_rewards_retry_required"]):
            stats["status"] = "Partial"
            stats["retry_required"] = True
            if standard_unconfirmed:
                labels = []
                if stats["daily_unconfirmed"]:
                    labels.append("Daily reward")
                labels.extend(STORE_DAILY_LABELS[i] for i in stats["store_unconfirmed_indices"])
                if stats["progression_unconfirmed"]:
                    labels.append("Progression reward")
                stats["fail_reason"] = "Portal confirmation pending for: " + ", ".join(labels)
            elif stats["promotion_detection_failed"]:
                stats["fail_reason"] = "Dynamic promotional-card detection was inconclusive"
            elif unconfirmed_promotion:
                stats["fail_reason"] = "At least one observed promotional claim was not confirmed by the portal"
            else:
                stats["fail_reason"] = "One or more limited-time event reward claims could not be confirmed"
        elif (daily_count + store_count + stats["store_temp"] + stats["event_reward_claims"]
              + stats["progression"]) > 0:
            stats["status"] = "Claims Made"
        else:
            stats["status"] = "Backup Reconciliation Complete"

        try:
            driver.save_screenshot(f"store_{pid}.png")
        except Exception:
            pass
    except Exception as exc:
        stats["status"] = "Error"
        stats["retry_required"] = True
        stats["fail_reason"] = f"{type(exc).__name__}: {str(exc)[:120]}"
        log(f"❌ Backup reconciliation failed: {type(exc).__name__}: {str(exc)[:160]}")
    finally:
        if driver:
            stats["preexisting_portal_claims"] = list(
                getattr(driver, "_preexisting_portal_claims", []) or []
            )
            try:
                driver.quit()
            except Exception:
                pass

    stats["duration_s"] = int((get_ist_time() - start).total_seconds())
    snap = get_reward_status(pid)
    stats["daily_next"] = snap.get("daily_next")
    stats["store_next"] = snap.get("store_next")
    stats["loyalty_next"] = snap.get("loyalty_next")
    stats["daily_portal_status"] = snap.get("daily_status", "unknown")
    stats["store_portal_status"] = snap.get("store_status", ["unknown", "unknown", "unknown"])
    return stats




# SECTION 10 — EMAIL (Light Theme, Mobile-First)
# ═══════════════════════════════════════════════════════════════════════════════

_CSS = """
/* ═══ CS Hub Rewards Dashboard — Light Theme v3.0 ═══
   Mobile-first: stacked cards ≤640px, table >640px.
   !important overrides prevent Gmail dark-mode hijack.
═══════════════════════════════════════════════════ */
*{box-sizing:border-box;margin:0;padding:0;}
body{background:#f3f4f6 !important;font-family:'Segoe UI',Arial,sans-serif;
     padding:16px;color:#111827 !important;}
.wrap{max-width:980px;margin:0 auto;background:#f3f4f6 !important;}

/* ── Hero ── */
.hero{background:linear-gradient(135deg,#1e3a5f 0%,#1e40af 100%) !important;
      border-radius:14px;padding:22px 24px;margin-bottom:14px;color:#ffffff !important;}
.badge{display:inline-block;padding:4px 14px;border-radius:20px;font-size:11px;
       font-weight:700;letter-spacing:1.2px;text-transform:uppercase;margin-bottom:12px;}
.bp{background:#dcfce7 !important;color:#166534 !important;border:1px solid #86efac;}
.bb{background:#dbeafe !important;color:#1e40af !important;border:1px solid #93c5fd;}
.bm{background:#fff7ed !important;color:#c2410c !important;border:1px solid #fed7aa;}
.hero-grid{display:flex;justify-content:space-between;align-items:center;
           gap:16px;flex-wrap:wrap;}
.hero-left h1{font-size:18px;font-weight:700;color:#ffffff !important;margin-bottom:6px;}
.hero-left p{font-size:12px;color:#bfdbfe !important;}
.hero-nums{display:flex;gap:24px;flex-wrap:wrap;}
.hnum{text-align:center;}
.hv{display:block;font-size:30px;font-weight:800;line-height:1;}
.g{color:#86efac !important;}.b{color:#bfdbfe !important;}.a{color:#fde68a !important;}
.hl{font-size:10px;color:#bfdbfe !important;text-transform:uppercase;
    letter-spacing:.8px;margin-top:4px;}

/* ── KPI Row ── */
.kpi-row{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:14px;}
.kpi{background:#ffffff !important;border:1px solid #e5e7eb;border-radius:10px;
     padding:14px 16px;box-shadow:0 1px 3px rgba(0,0,0,.06);}
.kl{font-size:10px;color:#6b7280 !important;text-transform:uppercase;
    letter-spacing:.8px;margin-bottom:8px;font-weight:600;}
.kv{font-size:24px;font-weight:700;color:#111827 !important;}
.kv span{font-size:13px;color:#9ca3af !important;}
.ks{font-size:11px;color:#6b7280 !important;margin-top:4px;}
.du{color:#16a34a !important;font-weight:600;}
.dd{color:#dc2626 !important;font-weight:600;}
.de{color:#9ca3af !important;}
.pb{background:#e5e7eb !important;border-radius:3px;height:4px;margin-top:10px;}
.pf{height:4px;border-radius:3px;}
.pg{background:#22c55e !important;}.pb2{background:#3b82f6 !important;}
.pp{background:#a855f7 !important;}.pa{background:#f59e0b !important;}

/* ── Run strip ── */
.strip{background:#ffffff !important;border:1px solid #e5e7eb;border-radius:8px;
       padding:11px 16px;margin-bottom:14px;display:flex;gap:16px;
       flex-wrap:wrap;align-items:center;}
.si{font-size:12px;color:#6b7280 !important;}
.si strong{color:#111827 !important;}

/* ── Status badges & icons ── */
.sb{display:inline-block;padding:3px 9px;border-radius:10px;
    font-size:10px;font-weight:700;white-space:nowrap;}
.ss{background:#dcfce7 !important;color:#166534 !important;}
.sp{background:#fff7ed !important;color:#c2410c !important;}
.sf{background:#fee2e2 !important;color:#991b1b !important;}
.sk{background:#f3f4f6 !important;color:#6b7280 !important;}
.sn{background:#f3f4f6 !important;color:#9ca3af !important;}
.ic-ok{color:#16a34a !important;font-size:15px;}
.ic-cd{color:#d97706 !important;font-size:15px;}
.ic-fl{color:#dc2626 !important;font-size:15px;}
.ic-lk{color:#9ca3af !important;font-size:15px;}
.ic-pd{color:#2563eb !important;font-size:15px;}
.ic-na{color:#d1d5db !important;font-size:15px;}

/* ═══ DESKTOP TABLE — visible above 640px ═══ */
.tbx{background:#ffffff !important;border:1px solid #e5e7eb;border-radius:10px;
     margin-bottom:14px;overflow:visible;box-shadow:0 1px 3px rgba(0,0,0,.06);}
.tbh{background:#f9fafb !important;padding:13px 18px;border-bottom:1px solid #e5e7eb;
     font-size:13px;font-weight:600;color:#111827 !important;display:flex;
     justify-content:space-between;align-items:center;border-radius:10px 10px 0 0;}
.tbh small{font-size:11px;color:#6b7280 !important;}
.tsc{overflow-x:auto;-webkit-overflow-scrolling:touch;border-radius:0 0 10px 10px;}
table{width:100%;border-collapse:collapse;font-size:12px;
      min-width:760px;background:#ffffff !important;}
th{background:#f9fafb !important;color:#6b7280 !important;font-size:10px;
   text-transform:uppercase;letter-spacing:.8px;padding:10px;text-align:center;
   border-bottom:1px solid #e5e7eb;white-space:nowrap;font-weight:600;}
th.idh{text-align:left;padding-left:14px;min-width:185px;}
td{padding:9px 10px;text-align:center;border-bottom:1px solid #f3f4f6;
   vertical-align:middle;color:#374151 !important;}
td.idc{text-align:left;padding-left:14px;font-family:'Courier New',monospace;
       font-size:11px;color:#1d4ed8 !important;white-space:nowrap;font-weight:600;}
tr:last-child td{border-bottom:none;}
tr.rs{background:#f0fdf4 !important;}
tr.rp{background:#fff7ed !important;}
tr.rf{background:#fef2f2 !important;}
tr.rk{background:#fafafa !important;}
/* Hide mobile cards on desktop */
.mob-cards{display:none;}

/* ═══ MOBILE STACKED CARDS — active below 640px ═══
   • Desktop table hidden
   • Each player = self-contained card
   • No horizontal scroll, no swipe-action conflicts     */
@media(max-width:640px){
  body{padding:10px;}
  .hero{padding:16px 14px;}
  .hero-left h1{font-size:15px;}
  .hv{font-size:24px;}
  .kpi-row{grid-template-columns:1fr 1fr;gap:8px;}
  .kpi{padding:12px;}
  .kv{font-size:20px;}
  .strip{flex-direction:column;align-items:flex-start;gap:8px;}
  .tbx{display:none;}
  .mob-cards{display:block;margin-bottom:14px;}
  .mc-head{background:#f9fafb !important;border:1px solid #e5e7eb;
           border-radius:10px 10px 0 0;padding:12px 14px;font-size:13px;
           font-weight:600;color:#111827 !important;display:flex;
           justify-content:space-between;align-items:center;}
  .mc-head small{font-size:11px;color:#6b7280 !important;}
  .mpc{background:#ffffff !important;border:1px solid #e5e7eb;border-radius:8px;
       margin-bottom:8px;overflow:hidden;box-shadow:0 1px 2px rgba(0,0,0,.05);}
  .mpc.rs{border-left:3px solid #22c55e;}
  .mpc.rp{border-left:3px solid #f59e0b;}
  .mpc.rf{border-left:3px solid #ef4444;}
  .mpc.rk{border-left:3px solid #d1d5db;}
  .mpc-id{background:#f9fafb !important;padding:9px 14px;
          font-family:'Courier New',monospace;font-size:12px;
          color:#1d4ed8 !important;font-weight:700;display:flex;
          justify-content:space-between;align-items:center;
          border-bottom:1px solid #f3f4f6;}
  .mpc-id .mpc-st{font-family:'Segoe UI',Arial,sans-serif;}
  .mpc-row{display:flex;justify-content:space-between;align-items:center;
           padding:8px 14px;border-bottom:1px solid #f9fafb;font-size:12px;}
  .mpc-row:last-child{border-bottom:none;}
  .mpc-lbl{color:#6b7280 !important;font-size:11px;font-weight:500;}
  .mpc-val{color:#374151 !important;display:flex;gap:8px;align-items:center;}
  .nr-grid{grid-template-columns:1fr 1fr;gap:6px;}
}


/* ── Standard reward attention: readable amber with dark text ── */
.attn-box{background:#fffbeb !important;border:1px solid #f59e0b;border-left:5px solid #d97706;
          border-radius:9px;padding:12px 15px;margin:0 0 14px;}
.attn-title{font-size:13px;font-weight:800;color:#78350f !important;margin:0 0 8px;}
.attn-row{background:#fff7ed !important;border:1px solid #fed7aa;border-radius:6px;
          padding:8px 10px;margin:6px 0;color:#7c2d12 !important;font-size:12px;}
.attn-row strong{color:#7c2d12 !important;}

/* ── Detail cards ── */
.dcs{margin-bottom:14px;}
.dct{font-size:11px;font-weight:600;color:#6b7280 !important;
     text-transform:uppercase;letter-spacing:.8px;margin-bottom:10px;padding:0 4px;}
.dc{background:#ffffff !important;border:1px solid #e5e7eb;border-radius:8px;
    padding:14px 18px;margin-bottom:10px;box-shadow:0 1px 2px rgba(0,0,0,.05);}
.dcf{border-left:3px solid #ef4444;}.dcp{border-left:3px solid #f59e0b;}
.dcid{font-family:'Courier New',monospace;font-size:13px;
      color:#1d4ed8 !important;font-weight:700;margin-bottom:10px;}
.dcr{display:flex;justify-content:space-between;font-size:12px;
     padding:6px 0;border-bottom:1px solid #f3f4f6;}
.dcr:last-child{border-bottom:none;}
.dcl{color:#6b7280 !important;font-weight:500;}
.dcv{color:#374151 !important;}
.dce{color:#dc2626 !important;font-size:11px;font-style:italic;margin-bottom:8px;}

/* ── Footer ── */
.foot{background:#ffffff !important;border:1px solid #e5e7eb;border-radius:10px;
      padding:18px 20px;box-shadow:0 1px 3px rgba(0,0,0,.04);}
.ft{font-size:11px;color:#6b7280 !important;text-transform:uppercase;
    letter-spacing:.8px;margin-bottom:12px;font-weight:600;}
.nr-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-bottom:14px;}
.nr{background:#f9fafb !important;border:1px solid #e5e7eb;
    border-radius:6px;padding:8px 12px;text-align:center;}
.nrl{font-size:10px;color:#6b7280 !important;margin-bottom:4px;font-weight:500;}
.nrt{font-size:12px;font-family:'Courier New',monospace;color:#374151 !important;}
.nr.nrp .nrt{color:#16a34a !important;font-weight:700;}
.leg{display:flex;flex-wrap:wrap;gap:12px;padding-top:12px;
     border-top:1px solid #e5e7eb;margin-top:12px;}
.leg span{font-size:11px;color:#6b7280 !important;}
.ver{text-align:center;font-size:10px;color:#9ca3af !important;
     margin-top:12px;padding-top:10px;border-top:1px solid #e5e7eb;}
"""


def _badge_cls(run_label):
    if run_label == "Primary Run": return "bp"
    if run_label == "Manual Run":  return "bm"
    return "bb"


def _display_label(r):
    """
    Privacy-safe display string: display_name captured from hub,
    or masked fallback showing only last 4 chars of ID.
    Raw player IDs are NEVER rendered in the email.
    """
    dn = r.get("display_name")
    if dn:
        return dn
    pid = r.get("pid", "")
    return f"Player …{pid[-4:]}" if len(pid) >= 4 else "Player"


def _issue_identity_label(result, known_display_names=None):
    """Show an actionable issue identity: full player ID plus captured in-game name."""
    result = result if isinstance(result, dict) else {}
    player_id = str(result.get("pid") or "").strip()
    display_name = str(result.get("display_name") or "").strip()
    if not display_name and isinstance(known_display_names, dict) and player_id:
        display_name = str(known_display_names.get(player_id) or "").strip()
    display_name = display_name or "IGN unavailable"
    return f"{display_name} · Player ID {player_id}" if player_id else display_name


def build_preexisting_portal_claim_section(results, *, compact=False):
    """Report pre-existing portal claims and explicitly show conclusive Daily-check coverage."""
    results = [result for result in (results or []) if isinstance(result, dict)]
    incidents = []
    seen = set()
    for result in results:
        for event in (result.get("preexisting_portal_claims") or []):
            if not isinstance(event, dict):
                continue
            incident_id = str(event.get("incident_id") or "")
            key = incident_id or "|".join((
                str(event.get("player_id") or result.get("pid") or ""),
                str(event.get("reward_key") or ""),
                str(event.get("reset_date") or ""),
            ))
            if key in seen:
                continue
            seen.add(key)
            incidents.append((result, event))

    # Only full-claim results are in scope for a complete Daily audit. A checked
    # Store page alone is not enough: the Daily result must also be conclusive.
    daily_scope = [
        result for result in results
        if str(result.get("processing_mode") or "full_claim") == "full_claim"
    ]
    daily_incidents = [
        (result, event) for result, event in incidents
        if (
            str(event.get("reward_category") or "").strip().lower() == "daily"
            or str(event.get("reward_key") or "").strip().lower() == "daily"
        )
    ]
    daily_incident_keys = {
        str(event.get("player_id") or result.get("pid") or "").strip()
        for result, event in daily_incidents
        if str(event.get("player_id") or result.get("pid") or "").strip()
    }
    daily_scope_keys = set()
    daily_checked_keys = set()
    for index, result in enumerate(daily_scope):
        player_id = str(result.get("pid") or "").strip()
        key = player_id or f"__daily_scope_{index}"
        daily_scope_keys.add(key)
        if (
            (bool(result.get("standard_rewards_checked")) and not bool(result.get("daily_unconfirmed")))
            or (player_id and player_id in daily_incident_keys)
        ):
            daily_checked_keys.add(key)

    daily_scope_count = len(daily_scope_keys)
    daily_checked_count = len(daily_checked_keys)
    daily_unchecked_count = max(0, daily_scope_count - daily_checked_count)

    if not incidents and not daily_scope_count:
        return ""

    audit_note = ""
    if daily_scope_count:
        if daily_incidents:
            audit_note = (
                f"{len(daily_incidents)} pre-existing Daily claim(s) were observed before bot interaction "
                f"among {daily_checked_count}/{daily_scope_count} accounts with a conclusive Daily check."
            )
        elif daily_checked_count:
            audit_note = (
                "No pre-existing Daily claims were observed before bot interaction among "
                f"{daily_checked_count}/{daily_scope_count} accounts with a conclusive Daily check."
            )
        else:
            audit_note = (
                "The Daily pre-existing-claim audit was inconclusive: no account completed a conclusive "
                "Daily check, so this run cannot establish whether pre-existing Daily claims existed."
            )
        if daily_unchecked_count:
            audit_note += (
                f" {daily_unchecked_count} account(s) did not complete a conclusive Daily check; "
                "their Daily state is unknown."
            )
    elif daily_incidents:
        audit_note = (
            f"{len(daily_incidents)} pre-existing Daily claim(s) were observed, but full Daily-check "
            "coverage could not be established from this run's account results."
        )

    if incidents and compact:
        audit = load_portal_claim_audit()
        account_ids = {
            str(event.get("player_id") or result.get("pid") or "").strip()
            for result, event in incidents
        }
        repeated_accounts = {
            pid for pid in account_ids if pid and _portal_claim_reset_day_count(pid, audit) > 1
        }
        grouped = {}
        for result, event in incidents:
            pid = str(event.get("player_id") or result.get("pid") or "").strip()
            key = pid or f"unknown-{len(grouped)}"
            item = grouped.setdefault(key, {
                "name": str(
                    event.get("last_observed_display_name")
                    or event.get("display_name_at_first_observation")
                    or event.get("display_name")
                    or result.get("display_name")
                    or "IGN unavailable"
                ).strip()[:80],
                "categories": {}, "player": 0, "unresolved": 0, "count": 0,
            })
            category = str(event.get("reward_category") or "Reward").strip().title()
            item["categories"][category] = item["categories"].get(category, 0) + 1
            item["count"] += 1
            if str(event.get("actor") or "") == "player":
                item["player"] += 1
            else:
                item["unresolved"] += 1
        compact_rows = []
        for pid, item in sorted(grouped.items(), key=lambda pair: (pair[1]["name"].casefold(), pair[0][-4:])):
            suffix = pid[-4:] if not pid.startswith("unknown-") else ""
            identity = html.escape(item["name"])
            if suffix:
                identity += f" · …{html.escape(suffix)}"
            category_text = " · ".join(
                f"{html.escape(category)} × {count}"
                for category, count in sorted(item["categories"].items(), key=lambda pair: pair[0].casefold())
            )
            attribution = []
            if item["player"]:
                attribution.append(f"Player-attributed under two-actor model × {item['player']}")
            if item["unresolved"]:
                attribution.append(f"Attribution unresolved × {item['unresolved']}")
            compact_rows.append(
                "<div class='v2-item'>"
                f"<div><strong>{identity}</strong><small>{item['count']} pre-existing reward observation(s) · "
                f"{category_text} · {' · '.join(attribution)}</small></div></div>"
            )
        repeated_note = f" · {len(repeated_accounts)} repeat account(s)" if repeated_accounts else ""
        header = _email_section_header(
            "Already Claimed Before Bot Check",
            f"{len(account_ids)} account(s) · {len(incidents)} reward observation(s)" + repeated_note,
            "Historical · excluded from bot retries",
            "v2-state-neutral",
        )
        evidence_note = (
            "<p class='v2-muted-note'>These are historical portal-claimed observations before bot interaction, "
            "not outstanding bot retry targets. Player attribution is an inference under the two-actor model; "
            "the portal itself does not expose claimant identity. Full reward/tier identities and observation history remain in Copy Report.</p>"
        )
        audit_note_html = f"<p class='v2-muted-note'>{html.escape(audit_note)}</p>" if audit_note else ""
        return (
            "<section class='v2-section v2-portal-claims'>"
            + header + audit_note_html + evidence_note + "".join(compact_rows)
            + "</section>"
        )

    if incidents:
        audit = load_portal_claim_audit()
        account_ids = {str(event.get("player_id") or result.get("pid") or "") for result, event in incidents}
        repeated_accounts = {
            pid for pid in account_ids if _portal_claim_reset_day_count(pid, audit) > 1
        }
        rows = []
        for result, event in incidents:
            player_id = str(event.get("player_id") or result.get("pid") or "")
            first_name = str(
                event.get("display_name_at_first_observation")
                or event.get("display_name")
                or result.get("display_name")
                or "IGN unavailable"
            ).strip()
            current_name = str(
                event.get("last_observed_display_name")
                or result.get("display_name")
                or first_name
            ).strip()
            suffix = player_id[-4:] if player_id else ""
            identity_text = current_name or "IGN unavailable"
            identity = html.escape(identity_text[:80])
            if suffix:
                identity += f" · …{html.escape(suffix)}"
            previous_note = (
                f" · Name at first observation: {html.escape(first_name)}"
                if first_name and current_name and first_name != current_name else ""
            )
            reward = html.escape(str(event.get("reward_name") or "Reward"))
            category = html.escape(str(event.get("reward_category") or "Reward").title())
            observed = str(event.get("first_observed_at_ist") or "")
            last_observed = str(event.get("last_observed_at_ist") or observed)
            try:
                observed_text = datetime.fromisoformat(observed).strftime("%d %b %Y · %I:%M %p IST")
            except (TypeError, ValueError):
                observed_text = observed or "Time unavailable"
            try:
                last_observed_text = datetime.fromisoformat(last_observed).strftime("%d %b %Y · %I:%M %p IST")
            except (TypeError, ValueError):
                last_observed_text = last_observed or "Time unavailable"
            reset_days = _portal_claim_reset_day_count(player_id, audit)
            recurrence = (
                f"Observed on {reset_days} separate reset days"
                if reset_days > 1 else "First recorded reset-day observation"
            )
            run_ids = [str(value) for value in (event.get("run_ids") or []) if str(value).isdigit()]
            first_run_label = str(event.get("first_observed_run_label") or event.get("run_label") or "")
            last_run_label = str(event.get("last_observed_run_label") or event.get("run_label") or "")
            first_run_id = run_ids[0] if run_ids else ""
            last_run_id = str(event.get("last_observed_run_id") or (run_ids[-1] if run_ids else ""))
            run_detail = (
                f"First run: {first_run_label or 'unknown'}"
                + (f" #{first_run_id}" if first_run_id else "")
                + f" · Latest run: {last_run_label or 'unknown'}"
                + (f" #{last_run_id}" if last_run_id else "")
                + f" · {int(event.get('observation_count', 1) or 1)} observation(s)"
            )
            actor = str(event.get("actor") or "")
            attribution_label = (
                "Player-claimed before bot check"
                if actor == "player" else "Attribution unresolved"
            )
            rows.append(
                "<div class='v2-item v2-attention'>"
                f"<div><strong>{identity}</strong>"
                f"<small>{html.escape(attribution_label)} · {category} · {reward} · "
                f"First observed {html.escape(observed_text)} · Last observed {html.escape(last_observed_text)} · "
                f"{html.escape(run_detail)}{previous_note}</small></div>"
                f"<span class='v2-result'>{html.escape(recurrence)}</span></div>"
            )

        repeated_count = len(repeated_accounts)
        account_word = "account" if len(account_ids) == 1 else "accounts"
        reward_word = "reward" if len(incidents) == 1 else "rewards"
        subtitle = f"{len(account_ids)} {account_word} · {len(incidents)} {reward_word} observed before bot interaction"
        repeated_note = f" · {repeated_count} repeat account(s)" if repeated_count else ""
        header = _email_section_header(
            "Already Claimed Before Bot Check", subtitle + repeated_note,
            "Review Required", "v2-state-warning"
        )
        player_attributed = sum(
            1 for _result, event in incidents if str(event.get("actor") or "") == "player"
        )
        unresolved_attribution = len(incidents) - player_attributed
        if unresolved_attribution == 0:
            evidence_note = (
                "<p class='v2-muted-note'>These rewards were shown as claimed or delivered before the bot checked them. "
                "The category-specific bot claim/attempt ledger contains no matching system claim for these reward/cycle entries; "
                "under the project's two-actor process, they are attributed to the player. The portal itself does not expose the claimant.</p>"
            )
        else:
            evidence_note = (
                "<p class='v2-muted-note'>Player attribution is assigned only when the category-specific bot claim/attempt ledger "
                "contains no matching system claim for the reward/cycle. "
                f"{player_attributed} reward(s) are attributed to the player; "
                f"{unresolved_attribution} reward(s) retain unresolved attribution because existing evidence is incomplete or ambiguous.</p>"
            )
        rows_html = "".join(rows)
    else:
        if daily_checked_count == daily_scope_count:
            badge_text, badge_class = "No prior Daily claims observed", "v2-state-success"
        elif daily_checked_count:
            badge_text, badge_class = "Partial coverage", "v2-state-warning"
        else:
            badge_text, badge_class = "Not verified", "v2-state-neutral"
        header = _email_section_header(
            "Daily Pre-existing Claim Audit",
            f"{daily_checked_count}/{daily_scope_count} accounts with a conclusive Daily check",
            badge_text,
            badge_class,
        )
        evidence_note = ""
        rows_html = ""

    audit_note_html = (
        f"<p class='v2-muted-note'>{html.escape(audit_note)}</p>" if audit_note else ""
    )
    return (
        "<section class='v2-section v2-portal-claims'>"
        + header
        + audit_note_html
        + evidence_note
        + rows_html
        + "</section>"
    )

def _row_cls(status):
    return {"Success":"rs", "Claims Made":"rs", "Promotional Claims Made":"rs",
            "Partial":"rp", "Login Failed":"rf", "Error":"rf", "Failed":"rf"}.get(status, "rk")


def _sb_html(status):
    m = {
        "Success":               ("ss", "✅ Success"),
        "Claims Made":            ("ss", "✅ Claims Confirmed"),
        "Backup Reconciliation Complete": ("sk", "🔎 Backup Check Complete"),
        "Promotional Claims Made": ("ss", "🎁 Promotions Claimed"),
        "Promotional Check Complete": ("sk", "🔎 Promo Check Complete"),
        "Partial":               ("sp", "⚠️ Partial"),
        "All Skipped (Cooldown)":("sk", "⏩ Skipped"),
        "No Rewards":            ("sn", "⏳ No Rewards"),
        "Login Failed":          ("sf", "🔐 Login Failed"),
        "Error":                 ("sf", "❌ Error"),
        "Failed":                ("sf", "❌ Failed"),
    }
    cls, lbl = m.get(status, ("sk", status))
    return f'<span class="sb {cls}">{lbl}</span>'


def _delta_html(cur, prev, unit=""):
    if prev is None or (prev == 0 and cur == 0):
        return '<span class="de">first run</span>'
    d = cur - prev
    if d > 0: return f'<span class="du">▲{d}{unit}</span>'
    if d < 0: return f'<span class="dd">▼{abs(d)}{unit}</span>'
    return '<span class="de">✓ same</span>'


def _pbar(pct, cls):
    p = min(int(pct), 100)
    return f'<div class="pb"><div class="pf {cls}" style="width:{p}%;"></div></div>'


def _drow(lbl, val):
    return (f'<div class="dcr">'
            f'<span class="dcl">{lbl}</span>'
            f'<span class="dcv">{val}</span></div>')


def _promotion_status_label(status):
    return {
        "claimed_this_run": "✅ Claimed this run",
        "portal_claimed": "☑️ Already claimed on portal",
        "unavailable": "⏸ Present but unavailable",
        "claim_unconfirmed": "⚠️ Claim attempted; not confirmed",
        "click_failed": "⚠️ Claim click failed",
        "available": "⚠️ Claimable; not confirmed",
        "popup_blocked": "⛔ Popup safety check blocked the claim",
    }.get(str(status or "unknown"), "⚠️ Status unconfirmed")


def build_standard_attention_section(results):
    """Render standard Daily/Store/Progression claims that lack portal confirmation."""
    rows = []
    for result in results:
        player = html.escape(_issue_identity_label(result))
        if result.get("daily_unconfirmed"):
            rows.append((player, "Daily reward", "Portal did not confirm a Claimed/cooldown state"))
        for reward_index in (result.get("store_unconfirmed_indices", []) or []):
            label = STORE_DAILY_LABELS.get(int(reward_index), f"Store reward {reward_index}")
            rows.append((player, label, "Still available or portal state could not be established"))
        if result.get("progression_unconfirmed"):
            if result.get("progression_deferred"):
                reason = "A previously attempted Progression claim remains unconfirmed; this recheck was deferred and no new click was attempted"
            elif result.get("progression_claim_attempted"):
                reason = "Claim click was dispatched, but the portal did not confirm the same card as Delivered"
            else:
                reason = "Progression target remains unconfirmed; safe click dispatch could not be verified"
            rows.append((player, "Progression reward", reason))

    if not rows:
        return ""
    row_html = "".join(
        f"<div class='attn-row'><strong>{player}</strong> · {html.escape(reward)} — {html.escape(reason)}</div>"
        for player, reward, reason in rows
    )
    return (
        "<div class='attn-box'>"
        f"<div class='attn-title'>⚠️ Attention Required — {len(rows)} unconfirmed standard reward(s)</div>"
        f"{row_html}"
        "</div>"
    )


def _deferred_progression_reason_summary(raw_reason):
    """Keep user-facing reports concise; retain full popup diagnostics in run artifacts."""
    raw = str(raw_reason or "").strip()
    if not raw:
        return "Popup/overlay safety guard blocked Progression inspection"
    summary = raw.split("popup_context=", 1)[0].split(";", 1)[0].strip().rstrip(" ,")
    if summary.endswith("("):
        summary = summary[:-1].rstrip()
    if "(" in summary and not summary.endswith(")"):
        summary += ")"
    return summary[:180].rstrip()


def _attach_progression_queue_observability(results, meta):
    """Attach read-only latest PP queue outcome fields to this run's report rows."""
    source = meta.get("progression_deferred_inspections") if isinstance(meta, dict) else None
    if not isinstance(source, dict):
        return
    allowed = {"claim_unconfirmed", "login_failed", "processing_failed", "overlay_blocked", "empty_scan", "incomplete_scan", "other_pending"}
    for result in results or []:
        if not isinstance(result, dict):
            continue
        player_id = str(result.get("pid") or "").strip()
        entry = source.get(player_id)
        if not isinstance(entry, dict) or entry.get("status") not in {"deferred", "claim_unconfirmed"}:
            continue
        category = str(entry.get("last_outcome_category") or "").strip().casefold()
        result["progression_last_outcome_category"] = category if category in allowed else "unknown"
        try:
            result["progression_same_outcome_count"] = max(0, int(entry.get("same_outcome_count", 0) or 0))
        except (TypeError, ValueError, OverflowError):
            result["progression_same_outcome_count"] = 0
        result["progression_manual_attention_required"] = bool(entry.get("manual_attention_required"))
        slots = entry.get("attempted_slots")
        result["progression_inspection_slots_used"] = len({
            str(slot).strip() for slot in slots if isinstance(slot, str) and str(slot).strip()
        }) if isinstance(slots, list) else 0
        try:
            result["progression_inspection_attempts"] = max(0, int(entry.get("total_attempts", 0) or 0))
        except (TypeError, ValueError, OverflowError):
            result["progression_inspection_attempts"] = 0
        result["progression_last_attempt_slot"] = str(entry.get("last_attempt_slot") or "")
        result["progression_last_attempt_at"] = str(entry.get("last_attempt_at") or "")
        result["progression_last_reason"] = _deferred_progression_reason_summary(entry.get("last_reason"))


def build_deferred_checks_section(results):
    """Render Progression and Grenade outcomes grouped by milestone, balance and claim status."""
    records = []
    for result in results or []:
        if not isinstance(result, dict):
            continue
        mode = str(result.get("processing_mode") or "full_claim")
        if mode == "promotional_only":
            continue
        balance = result.get("grenade_balance")
        carry = result.get("grenade_balance_carry_forward")
        balance = balance if isinstance(balance, dict) else {}
        carry = carry if isinstance(carry, dict) else {}
        claims = max(
            0,
            int(result.get("progression", 0) or 0),
            int(result.get("progression_claimed_this_run", 0) or 0),
        )
        deferred = bool(result.get("progression_deferred"))
        unconfirmed = bool(result.get("progression_unconfirmed"))
        checked = result.get("progression_checked") is True
        has_balance = balance.get("current_count") is not None or carry.get("last_observed_count") is not None
        account_status = str(result.get("status") or "")
        has_claim_exception = bool(
            result.get("daily_unconfirmed")
            or result.get("store_unconfirmed_indices")
            or result.get("progression_unconfirmed")
        )
        has_processing_failure = account_status in {"Login Failed", "Error", "Failed"}
        if not (
            claims or deferred or unconfirmed or checked or has_balance
            or mode == "progression_queue_only" or has_claim_exception or has_processing_failure
        ):
            continue
        if balance.get("current_count") is not None:
            actual = balance.get("current_count")
            minimum = balance.get("expected_minimum")
            milestone = balance.get("next_milestone")
            remaining = balance.get("remaining_to_next_milestone")
            balance_status = str(balance.get("status") or "not_validated")
            freshness = "Read in this run"
            if carry.get("last_observed_count") is not None:
                prior_status = str(carry.get("status_at_observation") or "status_not_retained")
                if prior_status in {"below_minimum", "counter_regressed"}:
                    freshness += " · earlier reading had a discrepancy"
        elif carry.get("last_observed_count") is not None:
            actual = carry.get("last_observed_count")
            minimum = carry.get("expected_minimum_at_observation")
            if minimum is None:
                minimum = carry.get("expected_minimum_as_of")
            milestone = carry.get("next_milestone_at_observation")
            remaining = carry.get("remaining_to_milestone_at_observation")
            balance_status = str(carry.get("status_at_observation") or "not_validated")
            freshness = "Carried forward from an earlier reading"
            current_minimum = carry.get("expected_minimum_as_of")
            if current_minimum is not None and minimum is not None and int(current_minimum) > int(minimum):
                freshness += " · expected daily minimum has since increased"
        else:
            actual = minimum = milestone = remaining = None
            balance_status = "not_validated"
            freshness = "not captured"

        if unconfirmed:
            claim_status = "Claim confirmation unresolved"
        elif claims:
            reward_word = "reward" if claims == 1 else "rewards"
            claim_status = (
                f"{claims} {reward_word} confirmed · inspection still pending"
                if deferred else f"{claims} {reward_word} confirmed"
            )
        elif deferred:
            reason = str(result.get("progression_deferred_reason") or "").lower()
            if "no currently visible claimable reward" in reason:
                claim_status = "Pending · No claimable reward card visible"
            elif "popup/overlay" in reason or "fullscreen_overlay" in reason:
                claim_status = "Pending · Blocked by an on-screen popup or overlay"
            else:
                claim_status = "Pending inspection"
        elif checked:
            claim_status = "Outcome recorded · no reward confirmed"
        elif str(result.get("status") or "") == "Login Failed":
            claim_status = "Not checked · login failed"
        elif str(result.get("status") or "") in {"Error", "Failed"}:
            claim_status = "Not checked · processing failed"
        else:
            claim_status = "Not checked in this run"

        outcome = str(result.get("progression_last_outcome_category") or "").strip()
        if deferred or unconfirmed:
            if outcome and outcome != "unknown":
                claim_status += " · " + outcome.replace("_", " ")
            repeat_count = max(0, int(result.get("progression_same_outcome_count", 0) or 0))
            if repeat_count > 1:
                claim_status += f" · same outcome {repeat_count}x"
            if result.get("progression_manual_attention_required"):
                claim_status += " · manual attention"
            slots_used = max(0, int(result.get("progression_inspection_slots_used", 0) or 0))
            if slots_used:
                claim_status += f" · {slots_used}/4 slots used"

        group_key = (
            int(milestone) if milestone is not None else 10**9,
            int(actual) if actual is not None else 10**9,
            int(minimum) if minimum is not None else 10**9,
            int(remaining) if remaining is not None else 10**9,
            claim_status,
            balance_status,
            freshness,
        )
        pid = str(result.get("pid") or "").strip()
        suffix = pid[-4:] if pid else ""
        name = str(result.get("display_name") or "IGN unavailable").strip()
        label = f"{name} (…{suffix})" if suffix else name
        records.append((group_key, label))

    if not records:
        return ""

    grouped = {}
    for key, label in records:
        grouped.setdefault(key, []).append(label)

    claim_total = sum(
        max(
            0,
            int(result.get("progression", 0) or 0),
            int(result.get("progression_claimed_this_run", 0) or 0),
        )
        for result in results or []
        if isinstance(result, dict)
        and str(result.get("processing_mode") or "full_claim") != "promotional_only"
        and (
            result.get("progression_checked")
            or result.get("progression_deferred")
            or result.get("progression_unconfirmed")
            or result.get("progression_claim_attempted")
            or result.get("progression_reinspection_attempted")
        )
    )
    pending_total = sum(
        1 for result in results or []
        if isinstance(result, dict) and result.get("progression_deferred")
    )
    unconfirmed_total = sum(
        1 for result in results or []
        if isinstance(result, dict) and result.get("progression_unconfirmed")
    )
    checked_empty_total = sum(
        1 for result in results or []
        if isinstance(result, dict)
        and result.get("progression_checked") is True
        and not result.get("progression_deferred")
        and not result.get("progression_unconfirmed")
        and not int(result.get("progression", result.get("progression_claimed_this_run", 0)) or 0)
    )
    balance_records = []
    balance_saved_records = 0
    for result in results or []:
        if not isinstance(result, dict) or str(result.get("processing_mode") or "full_claim") == "promotional_only":
            continue
        balance = result.get("grenade_balance")
        carry = result.get("grenade_balance_carry_forward")
        if isinstance(balance, dict) and balance.get("current_count") is not None:
            balance_records.append((balance, "current"))
        elif isinstance(carry, dict) and carry.get("last_observed_count") is not None:
            balance_records.append((carry, "saved"))
            balance_saved_records += 1
    balance_passed = sum(
        1 for balance, _source in balance_records
        if str(balance.get("status") or balance.get("status_at_observation") or "") == "pass"
    )
    queue_reinspection_accounts = sum(
        1 for result in results or []
        if isinstance(result, dict) and result.get("progression_reinspection_attempted") is True
    )
    account_word = "account" if len(records) == 1 else "accounts"
    summary_parts = [f"{len(records)} {account_word} with Grenade progress data"]
    if queue_reinspection_accounts:
        summary_parts.append(f"{queue_reinspection_accounts} account(s) reinspected this run")
    reward_word = "Progression reward" if claim_total == 1 else "Progression rewards"
    open_word = "account remains open" if pending_total == 1 else "accounts remain open"
    summary_parts.append(
        f"{claim_total} {reward_word} confirmed in this run; {pending_total} {open_word}"
    )
    pending_without_click = sum(
        1 for result in results or []
        if isinstance(result, dict)
        and result.get("progression_deferred")
        and not result.get("progression_claim_attempted")
    )
    if pending_total and pending_without_click == pending_total:
        summary_parts.append("No claim button was clicked in this run for the pending inspections")
    if checked_empty_total:
        summary_parts.append(f"{checked_empty_total} checked with no claim")
    if unconfirmed_total:
        summary_parts.append(f"{unconfirmed_total} claim confirmation(s) unresolved")
    if balance_records:
        current_readings = len(balance_records) - balance_saved_records
        summary_parts.append(
            f"{len(balance_records)} account(s) checked · {current_readings} readings captured in this run"
            + (f" · {balance_saved_records} carried forward from an earlier reading" if balance_saved_records else "")
            + f" · {balance_passed} met the expected daily minimum"
        )
    else:
        summary_parts.append("Grenade balance not checked in this run")

    milestone_order = []
    for key in sorted(grouped):
        milestone = None if key[0] == 10**9 else key[0]
        if milestone not in milestone_order:
            milestone_order.append(milestone)

    rows = []
    for milestone in milestone_order:
        milestone_label = str(milestone) if milestone is not None else "Not captured"
        rows.append(
            "<tr><td colspan='3' style='padding:8px 10px;background:#f1f5f9;border-top:1px solid #dbe3ec'>"
            f"<strong>Next milestone {html.escape(milestone_label)}</strong></td></tr>"
        )
        for key in sorted(grouped):
            if (None if key[0] == 10**9 else key[0]) != milestone:
                continue
            _, actual, minimum, remaining, claim_status, balance_status, freshness = key
            actual_text = "—" if actual == 10**9 else str(actual)
            minimum_text = "—" if minimum == 10**9 else str(minimum)
            remaining_text = "—" if remaining == 10**9 else str(remaining)
            if balance_status == "pass":
                if actual != 10**9 and minimum != 10**9 and actual > minimum:
                    balance_text = "Above expected daily minimum"
                else:
                    balance_text = "Meets expected daily minimum"
            else:
                balance_text = {
                    "below_minimum": "Below expected daily minimum",
                    "counter_regressed": "Counter lower than previous reading",
                    "pending_baseline": "Pending baseline",
                    "not_validated": "Not validated",
                    "status_not_retained": "Previous validation unavailable",
                }.get(balance_status, balance_status.replace("_", " ").title())
            names = ", ".join(html.escape(label) for label in sorted(grouped[key]))
            rows.append(
                "<tr>"
                f"<td style='padding:8px 10px;border-top:1px solid #e2e8f0;vertical-align:top'><strong>{actual_text} / {minimum_text}</strong> Grenades"
                f"<br><small style='color:#64748b'>{html.escape(balance_text)} · {html.escape(freshness)}</small></td>"
                f"<td style='padding:8px 10px;border-top:1px solid #e2e8f0;vertical-align:top'>{remaining_text} to go</td>"
                f"<td style='padding:8px 10px;border-top:1px solid #e2e8f0;vertical-align:top'><strong>{html.escape(claim_status)} · {len(grouped[key])}</strong>"
                f"<br><small style='color:#475569;line-height:1.5'>{names}</small></td>"
                "</tr>"
            )

    heading = "Progression Program — Grenade progress"
    return (
        "<section class='v2-section v2-progression'>"
        f"<div class='v2-section-head v2-grenade-head'><h2>{html.escape(heading)}</h2>"
        f"<span>{len(records)} accounts</span></div>"
        f"<p class='v2-muted-note'>{html.escape(' · '.join(summary_parts))}</p>"
        "<table role='presentation' width='100%' cellpadding='0' cellspacing='0' border='0' style='width:100%;border-collapse:collapse;font-size:12px'>"
        "<tr style='background:#f8fafc'><th align='left' style='padding:7px 10px'>Grenades / expected daily minimum</th>"
        "<th align='left' style='padding:7px 10px'>To next milestone</th>"
        "<th align='left' style='padding:7px 10px'>Progression status and accounts</th></tr>"
        + "".join(rows) +
        "</table>"
        "<p class='v2-muted-note' style='margin-top:8px'>Pending means the account needs another safe inspection. An empty scan is not proof that the full reward inventory has no claimable reward.</p>"
        "</section>"
    )

def _deferred_progression_only(result):
    """True only when deferral is the sole reason a result is partial/retryable."""
    if not result.get("progression_deferred") or result.get("progression_unconfirmed"):
        return False
    if str(result.get("status") or "") in {"Login Failed", "Error", "Failed", "No Rewards"}:
        return False
    if (
        result.get("daily_unconfirmed")
        or result.get("store_unconfirmed_indices")
        or result.get("promotion_detection_failed")
    ):
        return False
    if any(
        isinstance(event, dict) and event.get("retry_required")
        for event in (result.get("event_rewards") or [])
    ):
        return False
    balance = result.get("grenade_balance")
    if isinstance(balance, dict) and str(balance.get("status") or "") in {
        "below_minimum", "counter_regressed"
    }:
        return False
    carry = result.get("grenade_balance_carry_forward")
    live = result.get("grenade_balance")
    has_fresh_live_balance = isinstance(live, dict) and live.get("current_count") is not None
    if (
        not has_fresh_live_balance
        and isinstance(carry, dict)
        and str(carry.get("status_at_observation") or "") in {"below_minimum", "counter_regressed"}
    ):
        return False
    fail_reason = str(result.get("fail_reason") or "").strip()
    deferred_reason = str(result.get("progression_deferred_reason") or "").strip()
    reason_lower = (fail_reason or deferred_reason).lower()
    if any(marker in reason_lower for marker in (" raised ", "exception", "runtime error", "could not authenticate")):
        return False
    known_nonclaim_inspection = any(marker in reason_lower for marker in (
        "no currently visible claimable reward",
        "popup/overlay safety guard",
        "unknown_fullscreen_overlay_blocks_page",
        "does not inspect progression",
        "held for this backup slot",
    ))
    return known_nonclaim_inspection and (not fail_reason or fail_reason == deferred_reason)


def _attach_grenade_balance_carry_forward(results):
    """Attach saved last-observation values for deferred IDs without changing runtime state."""
    try:
        state = load_grenade_balance_state(GRENADE_BALANCE_FILE)
        as_of = daily_reset_date(get_ist_time())
        for result in results:
            if not isinstance(result, dict) or not result.get("progression_deferred"):
                continue
            live = result.get("grenade_balance")
            if isinstance(live, dict) and live.get("current_count") is not None:
                continue
            player_id = str(result.get("pid") or "").strip()
            if not player_id:
                continue
            saved = summarize_saved_progression_balance(
                state, player_id, reset_date=as_of
            )
            if saved:
                result["grenade_balance_carry_forward"] = saved
    except Exception as exc:
        # A report fallback must never invalidate claim or email execution.
        log(f"⚠️ Grenade carry-forward report data unavailable: {type(exc).__name__}.")


def build_grenade_balance_carry_forward_section(results):
    """Group identical saved Grenade readings into compact email rows."""
    records = [
        result for result in results
        if isinstance(result.get("grenade_balance_carry_forward"), dict)
    ]
    if not records:
        return ""

    status_labels = {
        "pass": "Met the minimum at last check",
        "below_minimum": "Below minimum at last check",
        "counter_regressed": "Counter was lower than before",
        "status_not_retained": "Previous validation result not saved",
        "pending_baseline": "Tracking baseline pending",
        "not_validated": "Could not validate at last check",
    }
    grouped = {}
    for result in records:
        balance = result["grenade_balance_carry_forward"]
        status = str(balance.get("status_at_observation") or "not_validated")
        milestone = balance.get("next_milestone_at_observation")
        remaining = balance.get("remaining_to_milestone_at_observation")
        key = (
            str(balance.get("last_observed_date") or "—"),
            str(balance.get("last_observed_count") if balance.get("last_observed_count") is not None else "—"),
            str(balance.get("expected_minimum_at_observation") if balance.get("expected_minimum_at_observation") is not None else "—"),
            str(balance.get("expected_minimum_as_of") if balance.get("expected_minimum_as_of") is not None else "—"),
            str(balance.get("as_of_reset_date") or "—"),
            str(milestone if milestone is not None else "—"),
            str(remaining if remaining is not None else "—"),
            status,
        )
        grouped.setdefault(key, []).append(result)

    statuses = [
        str(result["grenade_balance_carry_forward"].get("status_at_observation") or "not_validated")
        for result in records
    ]
    passed = sum(1 for status in statuses if status == "pass")
    below_minimum = sum(1 for status in statuses if status in {"below_minimum", "counter_regressed"})
    unavailable = len(statuses) - passed - below_minimum
    status_not_retained = sum(1 for status in statuses if status == "status_not_retained")
    record_word = "account" if len(records) == 1 else "accounts"
    if status_not_retained == len(records):
        previous_word = "previous result" if len(records) == 1 else "previous results"
        return (
            "<section class='v2-section v2-grenade v2-validation-card'>"
            "<div class='v2-section-head'><h2>Grenade Balance — last saved readings</h2>"
            f"<span>{len(records)} historical {record_word} · {len(records)} {previous_word} unavailable</span></div>"
            "<p class='v2-muted-note'>Previous validation result not saved. Earlier portal readings exist, but their original validation status and milestone details were not retained. "
            "These are historical readings, not fresh balances from this run. Full account-level history is available in Copy Report.</p>"
            "</section>"
        )
    summary_parts = [f"{len(records)} historical {record_word}"]
    if passed:
        summary_parts.append(f"{passed} met the minimum at last check")
    if below_minimum:
        summary_parts.append(f"{below_minimum} need review")
    if unavailable:
        summary_parts.append(f"{unavailable} validation details not saved")

    rows = []
    for key, members in sorted(grouped.items(), key=lambda item: item[0][0], reverse=True):
        observed_date, actual, minimum_then, minimum_now, as_of_date, milestone, remaining, status = key
        milestone_text = (
            f"Next milestone {milestone} · {remaining} to go at last check"
            if milestone != "—" and remaining != "—"
            else "Next milestone was not saved"
        )
        status_text = status_labels.get(status, "Previous validation result unavailable")
        word = "account" if len(members) == 1 else "accounts"
        rows.append(
            "<div class='v2-group-row'>"
            "<div>"
            f"<strong>{len(members)} {word} · Last checked {html.escape(observed_date)}</strong>"
            f"<small>{html.escape(milestone_text)}</small>"
            "</div>"
            "<span>"
            f"{html.escape(actual)} Grenades recorded · "
            f"{html.escape(minimum_then)} expected at last check · "
            f"{html.escape(minimum_now)} expected by {html.escape(as_of_date)} · "
            f"{html.escape(status_text)}"
            "</span>"
            "</div>"
        )

    return (
        "<section class='v2-section v2-grenade v2-validation-card'>"
        "<div class='v2-section-head'><h2>Grenade Balance — last saved readings</h2>"
        f"<span>{html.escape(' · '.join(summary_parts))}</span></div>"
        "<p class='v2-muted-note'>These are previous portal readings, not fresh balances from this run. "
        "The expected minimum is recalculated for the current reset date. Older records may not contain "
        "their original validation result or next milestone; missing history is shown as unavailable, not assumed to be a pass.</p>"
        + "".join(rows)
        + "<p class='v2-muted-note' style='margin-top:8px'>Full account-level readings are available in Copy Report.</p>"
        + "</section>"
    )


def _promotion_unavailable_is_reportable_free(promo):
    """Show unavailable offers only when the captured card proves they are free."""
    if str(promo.get("status") or "") not in ("unavailable", "portal_claimed"):
        return False
    card_text = _normalize_promotion_text(promo.get("card_text") or "")
    button_text = _normalize_promotion_text(promo.get("button_text") or "")
    paid_patterns = (
        r"(?:₹|rs\.?|inr|usd|eur|gbp|aud|cad|\$|€|£)\s*[1-9][0-9,]*(?:\.[0-9]{1,2})?",
        r"\b[1-9][0-9,]*(?:\.[0-9]{1,2})?\s*(?:inr|usd|eur|gbp|aud|cad)\b",
        r"\b[1-9][0-9]*(?:\.[0-9]+)?\s*%\s*(?:off|discount|discounted|saving)\b",
        r"\bsave\s+[1-9][0-9]*(?:\.[0-9]+)?\s*%",
        r"\b(?:discount|discounted|sale|buy\s+now|purchase|paid|price)\b",
    )
    if any(re.search(pattern, f"{card_text} {button_text}", flags=re.IGNORECASE) for pattern in paid_patterns):
        return False
    return "free" in card_text or button_text in ("free", "claim", "claim reward", "claim now", "claimed")


def build_promotional_section(results, *, exclude_observations=None):
    """Render grouped, free Store offer outcomes and only the actionable details.

    exclude_observations contains (player_id, normalized_title) pairs already
    displayed in the dedicated Temporary Rewards section.
    """
    excluded = {
        (str(player_id or "").strip(), str(title or "").strip().casefold())
        for player_id, title in (exclude_observations or set())
    }
    offers = {}
    detail_rows = []
    scan_accounts = sum(1 for result in results if result.get("promotion_scan_completed"))

    for result in results:
        player = html.escape(_issue_identity_label(result))
        for promo in (result.get("promotions_observed", []) or []):
            if _is_excluded_report_reward(promo):
                continue
            promo_title_key = str(promo.get("title") or "").strip().casefold()
            if (str(result.get("pid") or "").strip(), promo_title_key) in excluded:
                continue
            status = str(promo.get("status") or "unknown")
            detail_worthy = _promotion_detail_worthy(promo)
            summary_worthy = detail_worthy or _promotion_unavailable_is_reportable_free(promo)
            if summary_worthy:
                title_raw = str(promo.get("title") or "Store promotion").strip()
                title = html.escape(title_raw)
                key = _promotion_offer_type_key(promo) or title_raw.casefold()
                item = offers.setdefault(key, {
                    "title": title, "players": set(), "unavailable": 0,
                    "already_claimed": 0, "actionable": 0, "claimed": 0,
                })
                pid = str(result.get("pid") or "").strip()
                item["players"].add(pid or player)
                if status == "unavailable":
                    item["unavailable"] += 1
                elif status == "portal_claimed":
                    item["already_claimed"] += 1
                elif status == "claimed_this_run":
                    item["claimed"] += max(1, int(promo.get("claim_count", 0) or 0))
                elif status in ("claim_unconfirmed", "click_failed", "available", "popup_blocked"):
                    item["actionable"] += 1

            # Confirmed offers are already represented by aggregate counts above.
            # Per-account rows are reserved for outcomes that need inspection.
            if detail_worthy and status != "claimed_this_run":
                title = html.escape(str(promo.get("title") or "Store promotion"))
                label = html.escape(_promotion_status_label(status))
                detail_rows.append(
                    "<div class='v2-item'>"
                    f"<div><strong>{title}</strong><small>{player}</small></div>"
                    f"<span class='v2-result'>{label}</span></div>"
                )

        if result.get("promotion_detection_failed"):
            reason = html.escape(str(result.get("fail_reason") or "Live Store scan did not complete"))
            detail_rows.append(
                "<div class='v2-item v2-attention'>"
                f"<div><strong>Promotion scan</strong><small>{player}</small></div>"
                f"<span class='v2-result'>⚠️ {reason}</span></div>"
            )

    if not scan_accounts and not offers and not detail_rows:
        return ""

    summary_rows = []
    for item in offers.values():
        people = len(item["players"])
        seen_label = f"Seen on {people} account" + ("" if people == 1 else "s")
        counts = []
        if item["unavailable"]:
            counts.append(f"{item['unavailable']} unavailable")
        if item["actionable"]:
            counts.append(f"{item['actionable']} actionable")
        if item["claimed"]:
            counts.append(f"{item['claimed']} claimed")
        if item["already_claimed"]:
            counts.append(f"{item['already_claimed']} already claimed")
        outcome = " · ".join(counts) if counts else "No claimable outcome recorded"
        summary_rows.append(
            "<div class='v2-offer-row'>"
            f"<div><strong>{item['title']}</strong><small>{seen_label}</small></div>"
            f"<span>{html.escape(outcome)}</span></div>"
        )

    if not offers and scan_accounts:
        summary_rows.append(
            "<p class='v2-muted-note'>No reportable free promotional offers were observed during these scans.</p>"
        )

    scan_word = "account scan" if scan_accounts == 1 else "account scans"
    offer_type_word = "offer type" if len(offers) == 1 else "offer types"
    return (
        "<section class='v2-section v2-promotions'>"
        "<div class='v2-section-head'><h2>Promotional Offers</h2>"
        f"<span>{scan_accounts} {scan_word} · {len(offers)} {offer_type_word}</span></div>"
        + "".join(summary_rows)
        + ("<div class='v2-promo-details'>" + "".join(detail_rows) + "</div>" if detail_rows else "")
        + "</section>"
    )



def build_event_rewards_section(results):
    """Render active limited-time event progress separately from Store Promotions."""
    rows = []
    claimed_total = 0
    retry_total = 0

    for result in results:
        player = html.escape(_issue_identity_label(result))
        for event in (result.get("event_rewards", []) or []):
            if _is_excluded_report_reward(event):
                continue
            name = html.escape(str(event.get("name") or "Limited-time event"))
            balance = event.get("balance")
            points_label = html.escape(str(event.get("points_label") or "points"))
            balance_text = f"{int(balance):,} {points_label}" if isinstance(balance, (int, float)) else "Points unavailable"
            next_threshold = event.get("next_threshold")
            next_text = f"Next tier: {int(next_threshold):,}" if isinstance(next_threshold, (int, float)) else "No next tier shown"
            delivered = int(event.get("tiers_delivered", 0) or 0)
            total = int(event.get("tiers_total", 0) or 0)
            rows.append(
                "<div class='v2-item'>"
                f"<div><strong>{name} — progress</strong><small>{player}</small></div>"
                f"<span class='v2-result'>{html.escape(balance_text)} · {html.escape(next_text)} · {delivered}/{total} delivered</span></div>"
            )
            for claim in (event.get("claims_this_run", []) or []):
                threshold = int(claim.get("threshold", 0) or 0)
                rewards = ", ".join(str(item) for item in (claim.get("reward", []) or [])) or "Reward details unavailable"
                claimed_total += 1
                rows.append(
                    "<div class='v2-item'>"
                    f"<div><strong>{name} — {threshold:,} points</strong><small>{player}</small></div>"
                    f"<span class='v2-result v2-good'>✅ Confirmed · {html.escape(rewards)}</span></div>"
                )
            if event.get("retry_required"):
                retry_total += 1
                reason = html.escape(str(event.get("error") or "Claim state could not be confirmed"))
                rows.append(
                    "<div class='v2-item v2-attention'>"
                    f"<div><strong>{name} — attention required</strong><small>{player}</small></div>"
                    f"<span class='v2-result'>⚠️ {reason}</span></div>"
                )

    if not rows:
        return ""
    return (
        "<section class='v2-section'>"
        "<div class='v2-section-head'><h2>Active Event Rewards</h2>"
        f"<span>{claimed_total} tiers claimed · {retry_total} needing attention</span></div>"
        + "".join(rows)
        + "</section>"
    )


def build_mobile_cards(results, n):
    """
    Builds the mobile stacked-card HTML block.
    Hidden on desktop via CSS .mob-cards{display:none}.
    Each player gets one card with icon rows — no horizontal scroll.
    Uses _display_label() so raw IDs are never rendered.
    """
    mob_html = ""
    for r in results:
        display_lbl = _display_label(r)   # privacy-safe
        status      = r["status"]
        rc          = _row_cls(status)
        new_mark    = " 🆕" if r.get("is_new") else ""
        if (r.get("processing_mode") == "promotional_only"
                and not r.get("standard_rewards_checked", False)):
            promotion_rows = "".join(
                f'<div class="mpc-row"><span class="mpc-lbl">🎁 {html.escape(str(promo.get("title") or "Promotion"))}</span>'
                f'<span class="mpc-val">{html.escape(_promotion_status_label(promo.get("status")))}</span></div>'
                for promo in (r.get("promotions_observed", []) or [])
                if _promotion_detail_worthy(promo)
            )
            d_s2 = r.get("duration_s", 0)
            tm2 = f"{d_s2//60}m{d_s2%60}s" if d_s2 else "—"
            mob_html += (
                f'<div class="mpc {_row_cls(status)}">'
                f'<div class="mpc-id">{display_lbl}{new_mark}<span class="mpc-st">{_sb_html(status)}</span></div>'
                f'<div class="mpc-row"><span class="mpc-lbl">Mode</span><span class="mpc-val">Promotional-only; other rewards not checked</span></div>'
                f'{promotion_rows}'
                f'<div class="mpc-row"><span class="mpc-lbl">⏱️ Time</span><span class="mpc-val" style="color:#6b7280 !important;">{tm2}</span></div>'
                f'</div>'
            )
            continue
        d_s2        = r.get("duration_s", 0)
        tm2         = f"{d_s2//60}m{d_s2%60}s" if d_s2 else "—"

        sk2 = r.get("store_skipped", [False, False, False])
        if not isinstance(sk2, list) or len(sk2) < 3:
            sk2 = [False, False, False]
        cc2 = [False, False, False]
        explicit_claimed_indices2 = r.get("store_claimed_indices")
        if isinstance(explicit_claimed_indices2, list):
            for reward_index in explicit_claimed_indices2:
                if isinstance(reward_index, int) and 1 <= reward_index <= 3:
                    cc2[reward_index - 1] = True
        else:
            free_slots2 = [i for i in range(3) if not sk2[i]]
            for j2, idx2 in enumerate(free_slots2):
                if j2 < r["store"]:
                    cc2[idx2] = True

        is_fail2 = status in ("Login Failed", "Error", "Failed")

        def _mi(val, skipped, fail):
            if skipped: return "⏰"
            if val > 0: return "✅"
            if fail:    return "❌"
            return "⏳"

        d_ic  = _mi(r["daily"], r["daily_skipped"], is_fail2)
        g_ic  = "⏰" if sk2[0] else ("✅" if cc2[0] else ("❌" if is_fail2 else "⏳"))
        c_ic  = "⏰" if sk2[1] else ("✅" if cc2[1] else ("❌" if is_fail2 else "⏳"))
        l_ic  = "⏰" if sk2[2] else ("✅" if cc2[2] else ("❌" if is_fail2 else "⏳"))
        p_ic = ("—" if (r.get("processing_mode") == "backup_reconciliation"
                         and not r.get("progression_checked"))
                else ("✅" if r["progression"] > 0 else ("❌" if is_fail2 else "⏳")))

        if not r.get("has_loyalty"):
            ly_ic = "—"
        elif r.get("loyalty_skipped"):
            ly_ic = "⏰"
        elif r.get("loyalty", 0) > 0:
            ly_ic = "✅"
        elif is_fail2:
            ly_ic = "❌"
        else:
            ly_ic = "🔒"

        promotion_rows = "".join(
            f'<div class="mpc-row">'
            f'<span class="mpc-lbl">🎁 {html.escape(str(promo.get("title") or "Promotion"))}</span>'
            f'<span class="mpc-val">{html.escape(_promotion_status_label(promo.get("status")))}</span></div>'
            for promo in (r.get("promotions_observed", []) or [])
            if _promotion_detail_worthy(promo)
        )

        mob_html += (
            f'<div class="mpc {rc}">'
            f'<div class="mpc-id">{display_lbl}{new_mark}'
            f'<span class="mpc-st">{_sb_html(status)}</span></div>'
            f'<div class="mpc-row">'
            f'<span class="mpc-lbl">🎁 Daily &nbsp;🥇 Gold &nbsp;💵 Cash &nbsp;🍀 Lucky</span>'
            f'<span class="mpc-val">{d_ic} &nbsp;{g_ic} &nbsp;{c_ic} &nbsp;{l_ic}</span></div>'
            f'{promotion_rows}'
            f'<div class="mpc-row">'
            f'<span class="mpc-lbl">🎯 Progression</span>'
            f'<span class="mpc-val">{p_ic}'
            f'{" " + str(r["progression"]) if r["progression"] > 0 else ""}'
            f'</span></div>'
            f'<div class="mpc-row">'
            f'<span class="mpc-lbl">🏆 Loyalty</span>'
            f'<span class="mpc-val">{ly_ic}</span></div>'
            f'<div class="mpc-row">'
            f'<span class="mpc-lbl">⏱️ Time</span>'
            f'<span class="mpc-val" style="color:#6b7280 !important;">{tm2}</span></div>'
            f'</div>'
        )

    return (
        f"<div class='mob-cards'>"
        f"<div class='mc-head'>"
        f"<span>👥 {n} Accounts Processed</span>"
        f"<small>🆕 = new ID this run</small></div>"
        f"{mob_html}"
        f"</div>"
    )


def build_grenade_balance_email_section(results):
    """Render compact actionable and informational balance exceptions."""
    records = []
    for result in results:
        balance = result.get("grenade_balance")
        if isinstance(balance, dict):
            records.append((result, balance, str(balance.get("status") or "not_validated")))

    if not records:
        modes = {str(result.get("processing_mode") or "full_claim") for result in results}
        if modes and modes <= {"promotional_only"}:
            note = "Not performed for this promotional-only run; core reward balances were not checked."
        elif not results:
            note = "No account balance snapshots were available in this run."
        else:
            note = "No portal balance snapshot was captured. This is not a validation pass."
        return (
            "<section class='v2-section v2-grenade v2-validation-card'>"
            "<div class='v2-section-head v2-grenade-head'><h2>Grenade Balance Check</h2>"
            "<span class='v2-state v2-state-neutral'>Not performed</span></div>"
            f"<p class='v2-muted-note'>{html.escape(note)}</p>"
            "</section>"
        )

    passed = sum(1 for _, _, status in records if status == "pass")
    below = sum(1 for _, _, status in records if status == "below_minimum")
    regressed = sum(1 for _, _, status in records if status == "counter_regressed")
    pending = sum(1 for _, _, status in records if status == "pending_baseline")
    not_validated = sum(1 for _, _, status in records if status == "not_validated")
    captured = sum(1 for _, balance, _ in records if balance.get("current_count") is not None)
    account_word = "account" if len(records) == 1 else "accounts"
    balance_word = "balance" if captured == 1 else "balances"
    summary = (
        f"{len(records)} {account_word} checked · {captured} {balance_word} captured · "
        f"{passed} passed"
    )

    exceptions = []
    for result, balance, status in records:
        observed = balance.get("current_count")
        minimum = balance.get("expected_minimum")
        milestone = balance.get("next_milestone")
        remaining = balance.get("remaining_to_next_milestone")
        observed_text = "—" if observed is None else str(int(observed))
        minimum_text = "Pending baseline" if minimum is None else str(int(minimum))
        milestone_text = (
            f" · next {int(milestone)} (in {int(remaining)} Grenades)"
            if milestone is not None and remaining is not None
            else f" · next {int(milestone)}"
            if milestone is not None
            else ""
        )

        if status == "pass" and int(balance.get("surplus", 0) or 0) <= 0:
            continue

        label = html.escape(_issue_identity_label(result))
        if status == "below_minimum":
            detail = f"{observed_text} / {minimum_text} · short {int(balance.get('deficit', 0) or 0)}{milestone_text}"
            status_text = "Below minimum"
            item_class = "v2-attention"
        elif status == "counter_regressed":
            detail = f"{observed_text} observed · expected at least {minimum_text}{milestone_text}"
            status_text = "Counter regressed"
            item_class = "v2-attention"
        elif status == "pass" and int(balance.get("surplus", 0) or 0) > 0:
            detail = f"{observed_text} / {minimum_text} · surplus {int(balance.get('surplus', 0) or 0)}{milestone_text}"
            status_text = "Above minimum"
            item_class = "v2-item"
        elif status == "pending_baseline":
            detail = f"{observed_text} observed · baseline pending"
            status_text = "Tracking pending"
            item_class = "v2-item"
        else:
            detail = str(balance.get("reason") or "Balance could not be validated")
            status_text = "Not validated"
            item_class = "v2-item"
        exceptions.append(
            "<div class='v2-item " + item_class + "'>"
            f"<div><strong>{label}</strong><small>{html.escape(status_text)}</small></div>"
            f"<span class='v2-result'>{html.escape(detail)}</span></div>"
        )

    flags = []
    if below:
        flags.append(f"{below} below minimum")
    if regressed:
        flags.append(f"{regressed} regressed")
    if pending:
        flags.append(f"{pending} tracking pending")
    if not_validated:
        flags.append(f"{not_validated} not validated")
    if flags:
        summary += " · " + " · ".join(flags)

    actionable = below or regressed
    state = "Attention Required" if actionable else (
        "Tracking Incomplete" if pending or not_validated else "Passed"
    )
    state_class = "v2-state-warning" if actionable else "v2-state-neutral" if pending or not_validated else "v2-state-success"

    return (
        "<section class='v2-section v2-grenade v2-validation-card'>"
        "<div class='v2-section-head v2-grenade-head'><h2>Grenade Balance Check</h2>"
        f"<span class='v2-state {state_class}'>{state}</span></div>"
        f"<div class='v2-grenade-summary'>{html.escape(summary)}</div>"
        + ("".join(exceptions) if exceptions else
           "<p class='v2-all-clear'>All captured Grenade balances meet their expected minimum.</p>")
        + "</section>"
    )


def _email_section_header(title, subtitle="", badge_text=None, badge_class=""):
    """Render an email-safe stacked section heading; avoid flex/grid positioning."""
    badge_html = (
        f"<span class='v2-state {html.escape(str(badge_class or 'v2-state-neutral'))}'>"
        f"{html.escape(str(badge_text))}</span>"
        if badge_text else ""
    )
    subtitle_html = (
        f"<p class='v2-section-subtitle'>{html.escape(str(subtitle))}</p>"
        if subtitle else ""
    )
    return (
        "<div class='v2-section-head'>"
        f"<h2>{html.escape(str(title))}</h2>"
        + badge_html + subtitle_html
        + "</div>"
    )


def build_immediate_recovery_email_section(results, run_label=''):
    """Summarise fresh-session, account-scoped recovery attempts."""
    records = [
        result for result in results
        if isinstance(result.get("immediate_recovery"), dict)
        and (result["immediate_recovery"].get("attempted") or result["immediate_recovery"].get("status") == "deferred")
    ]
    if not records:
        return ""
    attempted = sum(1 for item in records if item["immediate_recovery"].get("attempted"))
    resolved = sum(1 for item in records if item["immediate_recovery"].get("status") == "resolved")
    deferred = sum(1 for item in records if item["immediate_recovery"].get("status") == "deferred")
    unresolved = sum(1 for item in records if item["immediate_recovery"].get("attempted") and item["immediate_recovery"].get("status") != "resolved")
    summary = f"{attempted} attempted · {resolved} resolved · {deferred} deferred · {unresolved} still pending"
    section_title = "Post-run Recovery" if run_label == "Recovery Run" else "In-run Recovery"
    rows = []
    for result in records:
        recovery = result["immediate_recovery"]
        label = html.escape(_issue_identity_label(result))
        is_resolved = recovery.get("status") == "resolved"
        details = []
        if recovery.get("resolved_categories"):
            details.append("Recovered: " + ", ".join(str(x) for x in recovery["resolved_categories"]))
        if recovery.get("unresolved_categories"):
            details.append("Pending: " + ", ".join(str(x) for x in recovery["unresolved_categories"]))
        rows.append(
            "<div class='v2-item'>"
            f"<div><strong>{label}</strong><small class='{'v2-good' if is_resolved else 'v2-status'}'>{'Recovered' if is_resolved else 'Still pending'}</small></div>"
            f"<span class='v2-result'>{html.escape(' · '.join(details) or str(recovery.get('reason') or 'Recovery checked'))}</span>"
            "</div>"
        )
    return (
        "<section class='v2-section v2-recovery'>"
        + _email_section_header(section_title, summary)

        + "".join(rows)
        + "</section>"
    )


def build_daily_cycle_email_section(summary, results=None, player_display_names=None):
    """Show the overall reset-cycle outcome in follow-up emails, not only the subset."""
    if not isinstance(summary, dict):
        return ""
    configured = int(summary.get("configured_player_count", 0) or 0)
    complete = int(summary.get("accounts_complete", 0) or 0)
    pending = int(summary.get("accounts_pending", 0) or 0)
    if configured <= 0:
        return ""
    recovery_claims = int(summary.get("recovery_claims_added", 0) or 0)
    recovery_accounts = int(summary.get("recovery_accounts_count", 0) or 0)
    backup_claims = int(summary.get("backup_claims_added", 0) or 0)
    backup_accounts = int(summary.get("backup_accounts_count", 0) or 0)
    recovery_runs = int(summary.get("recovery_runs_count", 0) or 0)
    backup_runs = int(summary.get("backup_runs_count", 0) or 0)
    total_claims = int(summary.get("total_claims", 0) or 0)
    if pending:
        state = f"{complete} / {configured} accounts complete · {pending} pending"
    else:
        state = f"{complete} / {configured} accounts complete"
    followup_parts = []
    if recovery_runs or recovery_accounts or recovery_claims:
        run_word = "run" if recovery_runs == 1 else "runs"
        followup_parts.append(
            f"{recovery_runs} recovery {run_word} · {recovery_accounts} account(s) · {recovery_claims} claims"
        )
    if backup_runs or backup_accounts or backup_claims:
        run_word = "run" if backup_runs == 1 else "runs"
        followup_parts.append(
            f"{backup_runs} backup {run_word} · {backup_accounts} account(s) · {backup_claims} claims"
        )
    followup_claims_added = int(
        summary.get("followup_claims_added", recovery_claims + backup_claims) or 0
    )
    recovery_note = (
        "Follow-up after primary: " + "; ".join(followup_parts)
        + f"; {followup_claims_added} additional claims after primary."
        if followup_parts else
        "No additional recovery or backup claims were recorded after primary."
    )
    pending_ids = summary.get("pending_player_last4")
    pending_ids = [str(value).strip()[-4:] for value in pending_ids if str(value).strip()] if isinstance(pending_ids, list) else []
    result_by_suffix = {}
    for result in (results or []):
        pid = str(result.get("pid") or "").strip()
        if pid:
            result_by_suffix.setdefault(pid[-4:].upper(), []).append(result)
    roster_by_suffix = {}
    if pending_ids:
        try:
            with open(PLAYER_ID_FILE, "r", newline="", encoding="utf-8-sig") as handle:
                for row in csv.DictReader(handle):
                    pid = str(row.get("player_id") or "").strip()
                    if pid:
                        roster_by_suffix.setdefault(pid[-4:].upper(), []).append(pid)
        except Exception as exc:
            log(f"⚠️ Could not resolve full IDs for recovery-cycle pending list ({type(exc).__name__})")
    pending_rows = []
    for suffix in pending_ids[:12]:
        matches = result_by_suffix.get(suffix.upper(), [])
        if len(matches) == 1:
            label = _issue_identity_label(matches[0], player_display_names)
        else:
            roster_matches = roster_by_suffix.get(suffix.upper(), [])
            if len(roster_matches) == 1:
                pid = roster_matches[0]
                fake = {"pid": pid, "display_name": (player_display_names or {}).get(pid)}
                label = _issue_identity_label(fake, player_display_names)
            else:
                label = f"Player ID suffix …{suffix} (full ID not uniquely resolved)"
        pending_rows.append(f"<div class='attn-row'>{html.escape(label)}</div>")
    pending_note = (
        "<div class='v2-cycle-pending'><strong>Still pending:</strong>"
        + "".join(pending_rows) + "</div>"
        if pending_rows else ""
    )
    return (
        "<section class='v2-section v2-cycle'>"
        + _email_section_header("Today's Reward Cycle", f"{total_claims} total confirmed claims")
        + f"<strong>{html.escape(state)}</strong>"
        f"<p>{html.escape(recovery_note)}</p>{pending_note}"
        "</section>"
    )


def build_processing_overview_section(counts, results=None, run_label=""):
    """Show actual processing scope using table markup supported by email clients."""
    results = results if isinstance(results, list) else []
    rows = []

    if run_label == "Recovery Run":
        targets = []
        for result in results:
            recovery = result.get("immediate_recovery") or {}
            for target in (recovery.get("categories") or []):
                value = str(target).strip()
                if value and value not in targets:
                    targets.append(value)
        target_text = ", ".join(targets) if targets else "Saved unresolved reward target(s)"
        account_count = len(results)
        account_word = "account" if account_count == 1 else "accounts"
        rows.append((
            "Targeted Recovery",
            account_count,
            f"Replayed exact saved target(s): {target_text}. Unrelated reward categories were not checked.",
            "blue",
            "#EAF2FF",
        ))
        subtitle = f"{account_count} target {account_word} · recovery-only execution"
    else:
        modes = [
            ("Full Claim Path", int(counts.get("full_claim_accounts", 0) or 0),
             "Daily, Store and eligible Progression / Loyalty / Event checks",
             "blue", "#EAF2FF"),
            ("Backup Reconciliation", int(counts.get("backup_reconciliation_accounts", 0) or 0),
             "Targeted Daily / Store checks; Progression only when reopened",
             "purple", "#F2ECFF"),
            ("Promotional-only", int(counts.get("promotional_only_accounts", 0) or 0),
             "Store promotional scans; core rewards not checked",
             "teal", "#E8F8F5"),
            ("Progression-only", sum(1 for result in results
                                     if result.get("processing_mode") == "progression_queue_only"),
             "Queued Progression inspections only; Daily and Store not checked",
             "green", "#E8F8EF"),
        ]
        modes = [mode for mode in modes if mode[1] > 0]
        total = sum(value for _, value, _, _, _ in modes)
        active_paths = sum(1 for _, value, _, _, _ in modes if value)
        account_word = "account" if total == 1 else "accounts"
        path_word = "path" if active_paths == 1 else "paths"
        subtitle = f"{total} {account_word} · {active_paths} active {path_word}"
        rows = modes

    row_html = []
    for label, value, note, tone, background in rows:
        row_html.append(
            "<tr><td class='v2-mode-card' "
            f"bgcolor='{background}' style='background-color:{background};border:1px solid #DCE5F0;border-radius:9px;padding:10px 12px;'>"
            "<table role='presentation' width='100%' cellpadding='0' cellspacing='0' border='0'>"
            "<tr>"
            "<td valign='middle' style='padding:0 8px 0 0;'>"
            f"<strong class='v2-mode-title'>{html.escape(label)}</strong>"
            f"<small class='v2-mode-note'>{html.escape(note)}</small>"
            "</td>"
            f"<td width='58' align='right' valign='middle'><strong class='v2-mode-count'>{value}</strong></td>"
            "</tr></table></td></tr>"
        )

    return (
        "<section class='v2-section v2-processing'>"
        + _email_section_header("Processing Overview", subtitle)
        + "<table role='presentation' class='v2-mode-table' width='100%' cellpadding='0' cellspacing='0' border='0'>"
        + "".join(row_html)
        + "</table></section>"
    )



def build_run_reconciliation_email_section(results, run_label, configured_player_count):
    """Use the same read-only reconciliation logic as run_summary.json."""
    daily = sum(int(result.get("daily", 0) or 0) for result in results)
    store = sum(int(result.get("store", 0) or 0) for result in results)
    promotions = int(_summary_counts(results).get("promotional_claims_made", 0) or 0)
    progression = sum(int(result.get("progression", 0) or 0) for result in results)
    loyalty = sum(int(result.get("loyalty", 0) or 0) for result in results)
    events = sum(
        event_claim_count([
            item for item in (result.get("event_rewards", []) or [])
            if not _is_excluded_report_reward(item)
        ])
        for result in results
    )
    totals = {
        "daily_claimed_this_run": daily,
        "standard_store_claimed_this_run": store,
        "promotional_claims_this_run": promotions,
        "event_reward_claims_this_run": events,
        "progression_claimed_this_run": progression,
        "loyalty_claimed_this_run": loyalty,
        "all_claims_this_run": daily + store + promotions + progression + loyalty + events,
    }
    counters = _summary_counts(results)
    reconciliation = build_run_reconciliation(
        results,
        run_label=run_label,
        configured_player_count=configured_player_count,
        totals=totals,
        counters=counters,
    )
    checks = reconciliation.get("checks") or {}
    evaluated_checks = [value for value in checks.values() if value is not None]
    passed = sum(1 for value in evaluated_checks if value is True)
    checked = len(evaluated_checks)
    status = str(reconciliation.get("status") or "attention_required")
    matched = status == "matched"
    label = "Matched" if matched else "Attention Required"
    badge_class = "v2-state-success" if matched else "v2-state-warning"

    if run_label == "Recovery Run":
        title = "Recovery Run Consistency"
        scope = "Targeted recovery subset"
        detail = (
            f"{passed}/{checked} consistency checks passed · "
            f"{int(reconciliation.get('accounts_processed', 0) or 0)} targeted account(s) represented. "
            "Full-roster cycle completion is shown above."
        )
    else:
        title = "Run Reconciliation"
        scope = (
            "Full-roster primary run"
            if reconciliation.get("scope") == "full_roster_primary"
            else "Full-roster backup run"
            if reconciliation.get("scope") == "full_roster_backup"
            else "Partial / mixed run"
        )
        detail = (
            f"{passed}/{checked} consistency checks passed · "
            f"{int(reconciliation.get('accounts_processed', 0) or 0)} / "
            f"{int(reconciliation.get('configured_player_count', configured_player_count) or 0)} accounts represented"
        )
        if matched and reconciliation.get("scope") not in {"full_roster_primary", "full_roster_backup"}:
            detail += " · This does not certify a full-roster reward cycle"

    warnings = reconciliation.get("warnings") or []
    if warnings:
        detail += " · " + ", ".join(str(item).replace("_", " ") for item in warnings)
    return (
        "<section class='v2-section v2-reconciliation v2-validation-card'>"
        + _email_section_header(title, scope, label, badge_class)
        + f"<p class='v2-muted-note'>{html.escape(detail)}</p>"
        + "</section>"
    )



def _cycle_health_snapshot_for_report(results, configured_player_count, meta, daily_cycle_summary=None):
    """Build a read-only, full-roster status roll-up for the email and run artifact."""
    try:
        configured = max(0, int(configured_player_count or 0))
        if configured <= 0:
            return None

        roster = []
        try:
            with open(PLAYER_ID_FILE, "r", newline="", encoding="utf-8-sig") as handle:
                roster = list(dict.fromkeys(
                    str(row.get("player_id") or "").strip()
                    for row in csv.DictReader(handle)
                    if str(row.get("player_id") or "").strip()
                ))
        except Exception:
            roster = []

        if len(roster) != configured:
            result_ids = list(dict.fromkeys(
                str(result.get("pid") or "").strip()
                for result in (results or [])
                if isinstance(result, dict) and str(result.get("pid") or "").strip()
            ))
            if len(result_ids) == configured:
                roster = result_ids
            else:
                log(
                    "ℹ️ Cycle health overview omitted: configured roster could not be "
                    f"resolved uniquely ({len(roster) or len(result_ids)}/{configured})."
                )
                return None

        reporting_meta = meta if isinstance(meta, dict) else {}
        cycle = (
            daily_cycle_summary
            if isinstance(daily_cycle_summary, dict)
            else reporting_meta.get("daily_cycle_email_summary")
        )
        grenade_state = load_grenade_balance_state(GRENADE_BALANCE_FILE)
        return build_cycle_health_overview(
            results if isinstance(results, list) else [],
            configured_player_ids=roster,
            reset_date=_current_reset_date(),
            grenade_state=grenade_state,
            daily_cycle_summary=cycle if isinstance(cycle, dict) else None,
            progression_queue=reporting_meta.get("progression_deferred_inspections"),
            full_claim_coverage=reporting_meta.get("full_claim_coverage"),
        )
    except Exception as exc:
        # Reporting must never affect claims, queue state, or email delivery.
        log(f"⚠️ Cycle health overview unavailable: {type(exc).__name__}.")
        return None


def _attach_reportable_promotion_activity(results):
    """Attach only Email V2-approved promotion observations to account reporting."""
    visible_statuses = {"claimed_this_run", "claim_unconfirmed", "click_failed", "available", "popup_blocked"}
    issue_statuses = {"claim_unconfirmed", "click_failed", "available", "popup_blocked"}
    for result in results or []:
        if not isinstance(result, dict):
            continue
        observations = result.get("promotions_observed")
        observations = observations if isinstance(observations, list) else []
        reportable = [
            dict(item) for item in observations
            if isinstance(item, dict)
            and str(item.get("status") or "") in visible_statuses
            and _promotion_detail_worthy(item)
        ]
        result["reportable_promotions"] = reportable
        if result.get("promotion_scan_completed") and not result.get("promotion_scan_completed_at_ist"):
            result["promotion_scan_completed_at_ist"] = get_ist_time().isoformat()
        # Count every free offer the promotional email section includes, not
        # just newly claimed/actionable observations. Existing portal-claimed
        # and free-but-unavailable cards are real observations too.
        result["promotion_summary_observations"] = [
            dict(item) for item in observations
            if isinstance(item, dict)
            and not _is_excluded_report_reward(item)
            and (
                _promotion_detail_worthy(item)
                or _promotion_unavailable_is_reportable_free(item)
            )
        ]
        result["promotion_detail_attention"] = any(
            str(item.get("status") or "") in issue_statuses for item in reportable
        )


def build_email(results, run_label, run_index, job_start, meta, followup_summary=None, configured_player_count=None, outstanding_bot_followups=None):
    """Build the compact Email V2 report; streak remains internal in bot_meta.json."""
    ist_now = get_ist_time()
    duration_seconds = max(0, int((ist_now - job_start).total_seconds()))
    duration_text = f"{duration_seconds // 60}m {duration_seconds % 60}s"
    account_count = len(results)
    # The workflow-level mode flag is authoritative. Per-account processing_mode
    # is result metadata and must not decide whether an entire report is PP-only.
    is_progression_only_run = bool(
        PROGRESSION_QUEUE_ONLY
        and not RECOVERY_ONLY_FAILED
        and not DAILY_ONLY_RECOVERY
    )
    try:
        configured_count = max(account_count, int(configured_player_count if configured_player_count is not None else account_count))
    except (TypeError, ValueError, OverflowError):
        configured_count = account_count
    cycle_summary = meta.get("daily_cycle_email_summary") if isinstance(meta.get("daily_cycle_email_summary"), dict) else None
    display_name_map = meta.get("player_display_names", {}) if isinstance(meta.get("player_display_names"), dict) else {}
    is_full_roster_backup_run = run_label in {"Afternoon Full Run #1", "Evening Full Run #2", "Afternoon Full Run #2"}
    if outstanding_bot_followups is None:
        outstanding_bot_followups = build_outstanding_bot_followups(
            results, meta, reset_date=_current_reset_date(), run_label=run_label
        )
    _attach_reportable_promotion_activity(results)
    for result in results:
        pid = str(result.get("pid") or "").strip()
        if pid and not result.get("display_name") and display_name_map.get(pid):
            result["display_name"] = str(display_name_map[pid])
    _attach_progression_queue_observability(results, meta)
    _attach_grenade_balance_carry_forward(results)
    account_activity_records = build_account_activity_records(
        results,
        claim_history=load_claim_history(),
        reset_at=get_last_daily_reset(),
    )
    progression_only_email_scope = is_progression_only_run
    run_comparison_state = (
        meta.get("run_comparison")
        if isinstance(meta.get("run_comparison"), dict) else {}
    )
    is_change_only_full_run = bool(
        run_comparison_state.get("status") in {"available", "baseline_pending"}
        and configured_count > 0
        and len(account_activity_records) == configured_count
        and all(
            str(record.get("processing_mode") or "full_claim").casefold() == "full_claim"
            for record in account_activity_records
        )
    )
    report_activity_comparison = None
    if is_change_only_full_run:
        current_run_record = (
            meta.get("current_run_record")
            if isinstance(meta.get("current_run_record"), dict) else {}
        )
        report_activity_snapshot = build_report_activity_snapshot(
            account_activity_records,
            run_id=os.getenv("GITHUB_RUN_ID"),
            run_label=run_label,
            timestamp=current_run_record.get("timestamp") or ist_now.isoformat(),
            reset_date=_current_reset_date(),
            configured_player_count=configured_count,
        )
        report_activity_comparison = compare_report_activity_snapshots(
            report_activity_snapshot,
            meta.get("report_activity_baseline"),
        )
        # The caller commits this compact baseline only after successful email
        # delivery. A failed SMTP attempt must not advance the comparison point.
        meta["_pending_report_activity_baseline"] = build_report_activity_baseline(
            report_activity_snapshot
        )
        meta["report_activity_comparison"] = report_activity_comparison
    report_activity_comparison_html = (
        render_report_activity_comparison(report_activity_comparison)
        if is_change_only_full_run else ""
    )
    email_excluded_categories = {
        "Promotions", "Event rewards", "Snowflake Balance",
        "Loyalty Program — LP progress",
    }
    if is_full_roster_backup_run:
        email_excluded_categories.update({
            "Progression Program", "Loyalty Tier Delivery",
            "Loyalty Program — LP progress",
        })
    account_activity_html = (
        ""
        if is_change_only_full_run
        else render_account_activity_section(
            account_activity_records,
            exclude_categories=email_excluded_categories,
            include_progression_balance_summary=not is_full_roster_backup_run,
            progression_only_scope=progression_only_email_scope,
            include_progression_dashboard=not is_full_roster_backup_run,
            include_portal_claimed_summary=not is_full_roster_backup_run,
        )
    )
    portal_claimed_email_html = (
        render_unresolved_portal_claims_email_section(account_activity_records)
        if is_change_only_full_run else ""
    )
    backup_compact_summary_html = (
        ""
        if is_change_only_full_run
        else render_backup_compact_summary(build_backup_compact_summary(account_activity_records))
        if is_full_roster_backup_run else ""
    )
    progression_diagnostic_summary = (
        build_progression_inspection_diagnostic_summary(
            _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER,
            configured_player_count=configured_count,
        )
        if is_full_roster_backup_run else None
    )
    progression_diagnostic_html = (
        render_progression_inspection_diagnostic_summary(progression_diagnostic_summary)
        if progression_diagnostic_summary is not None else ""
    )
    outstanding_bot_followups_html = (
        render_outstanding_bot_followups(outstanding_bot_followups, show_empty=True)
        if is_full_roster_backup_run or is_change_only_full_run else ""
    )
    snowflake_balance_html = (
        render_snowflake_balance_section(account_activity_records)
        if not progression_only_email_scope and not is_full_roster_backup_run
        and not is_change_only_full_run else ""
    )
    temporary_promotion_observations = set()
    reportable_results = [result for result in results if isinstance(result, dict)]
    for result, activity in zip(reportable_results, account_activity_records):
        player_id = str(result.get("pid") or "").strip()
        for reward in (activity.get("temporary_rewards") or []):
            reward_name = str(reward.get("reward_name") or "").strip()
            if player_id and reward_name:
                temporary_promotion_observations.add((player_id, reward_name.casefold()))
    cycle_health_snapshot = _cycle_health_snapshot_for_report(
        results, configured_count, meta, daily_cycle_summary=cycle_summary
    )
    cycle_health_html = render_cycle_health_overview(cycle_health_snapshot)
    run_comparison_html = render_full_roster_run_comparison(meta.get("run_comparison"))
    followup_summary = followup_summary if isinstance(followup_summary, dict) else {}
    for collection_name in ("open_items", "updated_items"):
        for item in (followup_summary.get(collection_name) or []):
            if not isinstance(item, dict):
                continue
            player_id = str(item.get("player_key") or "").strip()
            if player_id:
                item["player_label"] = _issue_identity_label(
                    {"pid": player_id, "display_name": display_name_map.get(player_id)},
                    display_name_map,
                )


    is_cycle_rollup = bool(
        run_label in {
            "Recovery Run", "Immediate Progression Recovery",
            "Afternoon Full Run #1", "Evening Full Run #2", "Afternoon Full Run #2",
        }
        and cycle_summary
        and cycle_summary.get("reset_date") == _current_reset_date()
        and int(cycle_summary.get("configured_player_count", 0) or 0) == configured_count
    )
    counts = _summary_counts(results)
    hard_failures = {"Login Failed", "Error", "Failed"}

    def _is_hard_failure(result):
        return str(result.get("status") or "") in hard_failures

    # Category totals are scoped to accounts that actually checked that reward
    # type. Promo-only and backup-reconciliation runs must not imply unchecked
    # categories returned zero claims.
    standard_checked_results = [
        result for result in results
        if (bool(result.get("standard_rewards_checked"))
            or (result.get("processing_mode", "full_claim") == "full_claim"
                and not _is_hard_failure(result)))
    ]
    progression_checked_results = [
        result for result in results
        if (
            (bool(result.get("progression_checked")) and not result.get("progression_deferred"))
            or (result.get("processing_mode", "full_claim") == "full_claim"
                and not _is_hard_failure(result) and not result.get("progression_deferred"))
            # Preserve portal-confirmed claims from a one-click queued inspection
            # even when additional visible cards keep the inspection deferred.
            or (
                bool(result.get("progression_deferred"))
                and int(result.get("progression", 0) or 0) > 0
            )
        )
    ]
    full_claim_results = [
        result for result in results
        if result.get("processing_mode", "full_claim") == "full_claim"
        and not _is_hard_failure(result)
    ]
    loyalty_checked_results = [
        result for result in full_claim_results if bool(result.get("has_loyalty"))
    ]

    daily_claims = sum(int(result.get("daily", 0) or 0) for result in standard_checked_results)
    store_claims = sum(int(result.get("store", 0) or 0) for result in standard_checked_results)
    progression_claims = sum(int(result.get("progression", 0) or 0) for result in progression_checked_results)
    loyalty_claims = sum(int(result.get("loyalty", 0) or 0) for result in loyalty_checked_results)
    # The email headline follows the same visibility policy as the detail sections:
    # paid/discounted promotions remain in internal run telemetry but are not counted
    # in this user-facing report total. Standard and active-event claims remain included.
    reportable_promotion_claims = int(counts.get("promotional_claims_made", 0) or 0)
    event_claims = sum(
        event_claim_count([
            item for item in (result.get("event_rewards", []) or [])
            if not _is_excluded_report_reward(item)
        ])
        for result in results
    )
    confirmed_claims = report_visible_confirmed_claim_total(
        results,
        reportable_promotion_claims=reportable_promotion_claims,
        event_claims=event_claims,
        recovery_rollup_total=(
            cycle_summary.get("total_claims") if is_cycle_rollup else None
        ),
    )

    reportable_results = [result for result in results if isinstance(result, dict)]
    attention_accounts = summarize_report_attention_count(
        reportable_results,
        account_activity_records,
        promotional_followup_items=(followup_summary or {}).get("open_items", []),
        pending_player_last4=(
            (cycle_summary.get("pending_player_last4") or [])
            if is_cycle_rollup and cycle_summary else []
        ),
    )
    attention_account_label = "account" if attention_accounts == 1 else "accounts"
    deferred_check_count = sum(1 for result in results if result.get("progression_deferred"))
    if deferred_check_count:
        attention_note = (
            f"{deferred_check_count} Progression inspection(s) remain queued; "
            "pending checks are separate from Action Required"
        )
    else:
        attention_note = "Accounts with claim / validation exceptions"

    actual_failures = int(counts.get("actual_failures", 0) or 0)
    if account_count == 0 or (actual_failures and actual_failures == account_count):
        health_label, health_class = "Failed", "v2-failed"
    elif attention_accounts:
        health_label, health_class = "Attention Required", "v2-warn"
    else:
        health_label, health_class = "Completed", "v2-healthy"

    deferred_checks_html = build_deferred_checks_section(results)
    promotion_html = (
        ""
        if is_change_only_full_run
        else build_promotional_section(
            results, exclude_observations=temporary_promotion_observations
        )
    )
    followup_html = build_promotional_followup_section(followup_summary or {})
    event_html = "" if is_change_only_full_run else build_event_rewards_section(results)
    has_fresh_grenade_observations = any(
        isinstance(result.get("grenade_balance"), dict)
        for result in results
    )
    # The canonical account-activity block already contains the grouped
    # milestone/claim-status table for PP-only runs. Do not append a second
    # Grenade Balance Check section for those same accounts.
    grenade_html = (
        build_grenade_balance_email_section(results)
        if not is_progression_only_run and not deferred_checks_html and not is_full_roster_backup_run
        else ""
    )
    # The milestone report already groups live and saved readings; avoid repeating
    # the same accounts in a second Grenade list.
    grenade_carry_forward_html = (
        "" if is_progression_only_run or deferred_checks_html or is_full_roster_backup_run
        else build_grenade_balance_carry_forward_section(results)
    )
    reconciliation_html = build_run_reconciliation_email_section(results, run_label, configured_count)
    validation_html = grenade_html + grenade_carry_forward_html + reconciliation_html
    # A run-level reconciliation mismatch is an execution attention state even
    # when no individual account was attributed as the cause.
    if "v2-state-warning" in reconciliation_html and health_label != "Failed":
        health_label, health_class = "Attention Required", "v2-warn"
    immediate_recovery_html = build_immediate_recovery_email_section(results, run_label)
    preexisting_portal_claim_html = (
        build_preexisting_portal_claim_section(results, compact=True)
        if is_change_only_full_run
        else build_preexisting_portal_claim_section(
            results, compact=is_full_roster_backup_run
        )
    )
    daily_cycle_html = build_daily_cycle_email_section(
        cycle_summary, results, display_name_map
    ) if is_cycle_rollup else ""
    def _category_card(label, checked_results, claim_key, cycle_key, tone, empty_note="Not checked in this run", cell_width="25%"):
        if is_cycle_rollup:
            value = int((cycle_summary.get("claim_totals") or {}).get(cycle_key, 0) or 0)
            note = "confirmed in today's cycle"
        elif not checked_results:
            value, note = "—", empty_note
        else:
            value = sum(int(result.get(claim_key, 0) or 0) for result in checked_results)
            account_word = "account" if len(checked_results) == 1 else "accounts"
            partial_progression = sum(
                1 for result in checked_results
                if label == "Progression Program"
                and result.get("progression_deferred")
                and int(result.get("progression", 0) or 0) > 0
            )
            note = (
                f"{len(checked_results)} {account_word} with confirmed claims · "
                f"{partial_progression} inspection(s) still queued"
                if partial_progression else f"{len(checked_results)} {account_word} checked"
            )
        return (
            f"<td class='v2-category-cell' width='{cell_width}'><div class='v2-category v2-category-{tone}'>"
            f"<span>{label}</span><strong>{value}</strong><small>{html.escape(note)}</small></div></td>"
        )

    promotions_checked_results = [
        result for result in results
        if result.get("promotion_scan_completed") or result.get("promotions_observed")
    ]
    event_checked_results = [
        result for result in results
        if isinstance(result.get("event_rewards"), list) and result.get("event_rewards")
    ]
    progression_reinspection_results = [
        result for result in results
        if result.get("progression_reinspection_attempted") is True
    ]
    progression_activity_results = [
        result for result in results
        if result in progression_checked_results
        or result.get("progression_reinspection_attempted") is True
    ]
    if is_cycle_rollup:
        progression_category_card = _category_card(
            "Progression Program", progression_checked_results,
            "progression", "progression", "progression",
        )
    elif progression_reinspection_results and not progression_checked_results:
        pending_progression = sum(
            1 for result in results if result.get("progression_deferred")
        )
        confirmed_progression = sum(
            int(result.get("progression", 0) or 0)
            for result in progression_reinspection_results
        )
        note = (
            f"{confirmed_progression} claims confirmed · "
            f"{pending_progression} still pending"
        )
        progression_category_card = (
            "<td class='v2-category-cell' width='25%'><div class='v2-category v2-category-progression'>"
            "<span>Progression Checks</span>"
            f"<strong>{len(progression_reinspection_results)}</strong>"
            f"<small>{html.escape(note)}</small></div></td>"
        )
    elif progression_activity_results:
        pending_progression = sum(
            1 for result in results if result.get("progression_deferred")
        )
        confirmed_progression = sum(
            int(result.get("progression", 0) or 0)
            for result in progression_activity_results
        )
        inspected_word = "account" if len(progression_activity_results) == 1 else "accounts"
        note = f"{len(progression_activity_results)} {inspected_word} checked"
        if pending_progression:
            note += f" · {pending_progression} still pending"
        progression_category_card = (
            "<td class='v2-category-cell' width='25%'><div class='v2-category v2-category-progression'>"
            "<span>Progression Program</span>"
            f"<strong>{confirmed_progression}</strong>"
            f"<small>{html.escape(note)}</small></div></td>"
        )
    else:
        progression_category_card = _category_card(
            "Progression Program", progression_checked_results,
            "progression", "progression", "progression",
        )


    def _store_item_category_card(label, item_index):
        item_states = []
        for activity in account_activity_records:
            store = activity.get("store") if isinstance(activity.get("store"), dict) else {}
            items = store.get("item_states") if isinstance(store.get("item_states"), list) else []
            item = next(
                (entry for entry in items if isinstance(entry, dict)
                 and int(entry.get("index", 0) or 0) == item_index),
                None,
            )
            if item is not None:
                item_states.append(str(item.get("state") or "unknown").casefold())
        checked = [state for state in item_states if state != "not_checked"]
        if not checked:
            value, note = "—", "Not checked in this run"
        else:
            confirmed = checked.count("new_claim_confirmed")
            prior = checked.count("already_claimed")
            earlier = checked.count("claimed_by_bot_prior_cycle")
            unconfirmed = checked.count("claim_unconfirmed")
            available = checked.count("available")
            unknown = checked.count("unknown")
            value = str(confirmed)
            notes = [f"{len(checked)} account(s) checked"]
            if confirmed: notes.append(f"{confirmed} bot-confirmed this run")
            if earlier: notes.append(f"{earlier} bot-confirmed earlier this cycle")
            if prior: notes.append(f"{prior} already claimed · actor unknown")
            if unconfirmed: notes.append(f"{unconfirmed} unconfirmed")
            if available: notes.append(f"{available} available")
            if unknown: notes.append(f"{unknown} unknown")
            if len(checked) < len(item_states): notes.append(f"{len(item_states)-len(checked)} not checked")
            note = " · ".join(notes)
        return (
            "<td class='v2-category-cell' width='50%'><div class='v2-category v2-category-store'>"
            f"<span>{html.escape(label)}</span><strong>{html.escape(value)}</strong>"
            f"<small>{html.escape(note)}</small></div></td>"
        )

    category_cards = [
        _category_card("Daily Reward", standard_checked_results, "daily", "daily", "daily", cell_width="50%"),
        _store_item_category_card("Gold Daily", 1),
        _store_item_category_card("Cash Daily", 2),
        _store_item_category_card("Luckyloon Daily", 3),
    ]
    category_html = (
        "<table role='presentation' class='v2-category-table' width='100%' cellpadding='0' cellspacing='0' border='0'>"
        "<tr>" + "".join(category_cards[:2]) + "</tr>"
        "<tr>" + "".join(category_cards[2:]) + "</tr></table>"
    ) if standard_checked_results and not is_progression_only_run else ""
    generated = ist_now.strftime("%d %b %Y · %I:%M %p IST")
    safe_run_label = html.escape(str(run_label or "Reward Run"))
    claims_not_checked = not full_claim_results and not is_cycle_rollup and confirmed_claims == 0
    report_claims_value = "—" if claims_not_checked else confirmed_claims
    report_claims_note = (
        "Not checked in this run" if claims_not_checked
        else "Cumulative portal-confirmed claims in today's reset cycle"
        if is_cycle_rollup
        else "Portal-confirmed claims in this run"
    )
    additional_claim_rows = []
    for label, amount in (
        ("Loyalty", loyalty_claims),
        ("Promotions", reportable_promotion_claims),
        ("Temporary Events", event_claims),
    ):
        if amount:
            word = "claim" if amount == 1 else "claims"
            additional_claim_rows.append(
                "<div class='v2-group-row'><strong>"
                + html.escape(label)
                + f"</strong><span>{amount} confirmed {word}</span></div>"
            )
    additional_claims_html = (
        "<section class='v2-section v2-additional-claims'>"
        "<div class='v2-section-head'><h2>Other Confirmed Rewards</h2>"
        "<span>Separate from core Daily and standard Store claims</span></div>"
        + "".join(additional_claim_rows)
        + "</section>"
        if additional_claim_rows else ""
    )
    accounts_kpi_label = "Accounts complete" if is_cycle_rollup else "Accounts processed"
    accounts_kpi_value = (
        f"{int(cycle_summary.get('accounts_complete', 0) or 0)} / {configured_count}"
        if is_cycle_rollup else f"{account_count} / {configured_count}"
    )
    accounts_kpi_note = "Today's full-roster cycle" if is_cycle_rollup else "Of configured roster"

    pending_reinspection_count = sum(
        1 for row in account_activity_records
        if row.get("pending_reinspection")
    )
    pending_reinspection_attempts = sum(
        1 for result, activity in zip(reportable_results, account_activity_records)
        if activity.get("pending_reinspection")
        and result.get("progression_reinspection_attempted") is True
    )
    if is_cycle_rollup:
        recovery_accounts = int(cycle_summary.get("recovery_accounts_count", 0) or 0)
        recovery_claims_added = int(cycle_summary.get("recovery_claims_added", 0) or 0)
        backup_accounts = int(cycle_summary.get("backup_accounts_count", 0) or 0)
        backup_claims_added = int(cycle_summary.get("backup_claims_added", 0) or 0)
        followup_claims_added = int(
            cycle_summary.get("followup_claims_added", recovery_claims_added + backup_claims_added) or 0
        )
        followup_note = (
            f"{recovery_accounts} recovery account(s) · {recovery_claims_added} recovery claim(s); "
            f"{backup_accounts} backup account(s) · {backup_claims_added} backup claim(s); "
            f"{followup_claims_added} additional claims after primary"
        )
        pending_reinspection_note = (
            f"{pending_reinspection_attempts} queued reinspection attempt(s); {followup_note}"
            if pending_reinspection_count else
            f"No safe reinspection is currently pending · {followup_note}"
        )
    elif pending_reinspection_count:
        pending_reinspection_note = (
            f"{pending_reinspection_attempts} queued reinspection attempt(s); "
            "Action Required accounts are counted separately"
        )
    else:
        pending_reinspection_note = "No safe reinspection is currently pending"
    kpi_items = [
        (accounts_kpi_label, accounts_kpi_value, accounts_kpi_note, "accounts", "👥"),
        ("Confirmed claims", report_claims_value, report_claims_note, "claims", "🎁"),
        ("Pending Reinspection", pending_reinspection_count, pending_reinspection_note, "recovery", "🔄"),
        ("Need attention", attention_accounts, attention_note, "attention", "⚠️"),
    ]
    kpi_cells = "".join(
        "<td class='v2-kpi-cell' width='25%' valign='top'>"
        f"<div class='v2-kpi v2-kpi-{tone}'>"
        f"<span>{icon} {html.escape(str(label))}</span>"
        f"<strong>{html.escape(str(value))}</strong>"
        f"<small>{html.escape(str(note))}</small>"
        "</div></td>"
        for label, value, note, tone, icon in kpi_items
    )
    kpi_html = (
        "<table role='presentation' class='v2-kpi-table' width='100%' cellpadding='0' cellspacing='0' border='0'><tr>"
        + kpi_cells
        + "</tr></table>"
    )
    processing_html = build_processing_overview_section(counts, results, run_label)
    rewards_heading = "Core Daily Claims"
    rewards_subtitle = (
        "Cumulative Daily + standard Store claims in today's cycle"
        if is_cycle_rollup else
        "1 Daily + 3 standard Store rewards per eligible account · Progression tracked separately"
    )

    run_id = str(os.getenv("GITHUB_RUN_ID") or "").strip()
    repository = str(os.getenv("GITHUB_REPOSITORY") or "").strip()
    commit_sha = str(os.getenv("GITHUB_SHA") or "").strip()
    run_link_html = ""
    if run_id.isdigit() and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        run_url = f"https://github.com/{repository}/actions/runs/{run_id}"
        safe_url = html.escape(run_url, quote=True)
        run_link_html = f"<a href='{safe_url}'>View run details &amp; logs</a>"
        if run_label == "Primary Run":
            safe_artifacts_url = html.escape(f"{run_url}#artifacts", quote=True)
            run_link_html += (
                f"<div style='margin:10px 0 5px'>"
                f"<a href='{safe_artifacts_url}' "
                "style='display:inline-block;background-color:#173968;color:#ffffff;"
                "padding:9px 14px;border-radius:7px;text-decoration:none;font-weight:700'>"
                "Open Morning Copyable Report</a></div>"
                "<div style='font-size:10px;color:#64748b;line-height:1.45'>"
                "Email apps block clipboard scripts. The Copy Report is available only "
                "in Email 1 of the morning Primary Run.</div>"
            )
    run_meta = []
    if run_id.isdigit():
        run_meta.append(f"Run #{html.escape(run_id)}")
    if re.fullmatch(r"[0-9a-fA-F]{7,40}", commit_sha):
        run_meta.append(f"Commit {html.escape(commit_sha[:7])}")
    run_meta.append(f"Duration {duration_text}")
    footer_meta = " · ".join(run_meta)

    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='UTF-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1.0'>"
        "<style>"
        "*{box-sizing:border-box}"
        "body{margin:0;padding:16px;background:#f2f5fa;color:#172033;font-family:Arial,Helvetica,sans-serif}"
        ".v2-shell{width:100%;max-width:780px;margin:0 auto}"
        ".v2-hero{padding:22px 24px;border-radius:14px;background-color:#173968;color:#fff}"
        ".v2-brand{font-size:11px;letter-spacing:1.25px;text-transform:uppercase;color:#dbeafe}"
        ".v2-hero h1{font-size:24px;margin:8px 0 6px;line-height:1.2;color:#fff}"
        ".v2-meta{font-size:12px;color:#dbeafe;line-height:1.5}"
        ".v2-health{display:inline-block;margin-top:12px;padding:6px 11px;border-radius:20px;font-size:11px;font-weight:700;background-color:#fff}"
        ".v2-healthy{color:#166534;background-color:#dcfce7}"
        ".v2-warn{color:#92400e;background-color:#fef3c7}"
        ".v2-failed{color:#991b1b;background-color:#fee2e2}"
        ".v2-kpi-table,.v2-category-table{width:100%;table-layout:fixed;border-collapse:separate;border-spacing:6px 0;margin:14px 0}"
        ".v2-kpi-cell,.v2-category-cell{width:25%;vertical-align:top;padding:0 2px}"
        ".v2-kpi,.v2-category{border:1px solid #dbe4ef;border-radius:12px;padding:13px 11px;min-height:104px}"
        ".v2-kpi-accounts{background-color:#eaf2ff;border-color:#bfd5ff}"
        ".v2-kpi-claims{background-color:#f1eafe;border-color:#dac8ff}"
        ".v2-kpi-recovery{background-color:#e8f8ef;border-color:#b7e6c8}"
        ".v2-kpi-attention{background-color:#fff3e4;border-color:#f4d2a4}"
        ".v2-kpi span,.v2-category span{display:block;color:#52647d;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.35px;line-height:1.4}"
        ".v2-kpi strong{display:block;font-size:26px;margin:7px 0 3px;color:#172b4d;line-height:1.1;overflow-wrap:anywhere}"
        ".v2-kpi small,.v2-category small{font-size:11px;color:#52647d;line-height:1.4;display:block}"
        ".v2-section{background-color:#fff;border:1px solid #e1e7ef;border-radius:12px;padding:15px;margin:0 0 12px}"
        ".v2-section-head{display:block;margin:0 0 10px}"
        ".v2-section-head h2{display:block;font-size:15px;margin:0 0 4px;line-height:1.35;color:#172b4d}"
        ".v2-section-head>span{display:block;font-size:11px;color:#64748b;line-height:1.45;text-align:left;max-width:100%;white-space:normal;margin:3px 0 0}"
        ".v2-section-subtitle{display:block;font-size:11px;color:#64748b;line-height:1.45;margin:4px 0 0}"
        ".v2-mode-table{width:100%;border-collapse:separate;border-spacing:0 6px;table-layout:fixed}"
        ".v2-mode-card{border-radius:9px;padding:10px 12px;border:1px solid #dce5f0}"
        ".v2-mode-title{display:block;font-size:12px;font-weight:700;color:#253b5b;line-height:1.35}"
        ".v2-mode-note{display:block;font-size:11px;color:#61738d;line-height:1.4;margin-top:3px}"
        ".v2-mode-count{font-size:22px;color:#173968;line-height:1.1}"
        ".v2-category{padding:13px 11px;min-height:100px}"
        ".v2-category-daily{background-color:#eaf2ff;border-color:#bfd5ff}"
        ".v2-category-store{background-color:#f1eafe;border-color:#dac8ff}"
        ".v2-category-progression{background-color:#e8f8ef;border-color:#b7e6c8}"
        ".v2-category-loyalty{background-color:#fff3e4;border-color:#f4d2a4}"
        ".v2-category strong{display:block;font-size:24px;margin:7px 0 3px;color:#172b4d;line-height:1.1}"
        ".v2-item{display:table;width:100%;table-layout:fixed;border-collapse:collapse;border-top:1px solid #edf1f6;font-size:12px}"
        ".v2-item:first-of-type{border-top:0}"
        ".v2-item>div{display:table-cell;width:42%;vertical-align:top;padding:10px 10px 10px 0}"
        ".v2-item>.v2-result{display:table-cell;width:58%;vertical-align:top;padding:10px 0 10px 8px;max-width:none;text-align:right;color:#475569;font-size:11px;line-height:1.45;overflow-wrap:anywhere}"
        ".v2-item strong{display:block;overflow-wrap:anywhere;color:#253b5b}"
        ".v2-item small{display:block;color:#64748b;font-size:11px;margin-top:3px;line-height:1.4}"
        ".v2-group-row{display:table;width:100%;table-layout:fixed;border-top:1px solid #edf1f6;font-size:12px}"
        ".v2-group-row:first-of-type{border-top:0}"
        ".v2-group-row>div,.v2-group-row>span{display:table-cell;vertical-align:top;padding:9px 8px 9px 0;line-height:1.45}"
        ".v2-group-row>div{width:43%}"
        ".v2-group-row>span{width:57%;text-align:right;color:#475569;overflow-wrap:anywhere}"
        ".v2-group-row strong{display:block;color:#253b5b}"
        ".v2-group-row small{display:block;margin-top:3px;color:#64748b;font-size:11px}"
        ".v2-good{color:#166534}"
        ".v2-attention{background-color:#fffbeb;padding:10px;border:1px solid #fde68a;border-radius:8px;margin:6px 0}"
        ".v2-exceptions{background-color:#fffbeb;border-color:#fcd34d}"
        ".v2-deferred{background-color:#fffbeb;border-color:#f4d2a4}"
        ".v2-exception{background-color:#fff;border:1px solid #e5e7eb;border-left:4px solid #d97706;border-radius:8px;padding:10px;margin:7px 0}"
        ".v2-exception div{display:block;margin-bottom:4px}"
        ".v2-exception p{margin:7px 0 0;color:#64748b;font-size:12px;line-height:1.45;overflow-wrap:anywhere}"
        ".v2-status{font-size:11px;color:#92400e}"
        ".v2-all-clear{background-color:#f0fdf4;border:1px solid #bbf7d0;border-radius:9px;padding:11px;color:#166534;font-size:12px;line-height:1.45}"
        ".v2-all-clear-section{background-color:#fff}"
        ".v2-cycle p{margin:7px 0 0;color:#475569;font-size:12px;line-height:1.5}"
        ".v2-cycle small{display:block;margin-top:7px;color:#92400e;font-size:11px}"
        ".v2-state{display:inline-block;padding:4px 8px;border-radius:20px;font-size:11px;font-weight:700;line-height:1.35;white-space:normal}"
        ".v2-state-success{background-color:#dcfce7;color:#166534}"
        ".v2-state-warning{background-color:#fef3c7;color:#92400e}"
        ".v2-state-neutral{background-color:#eef2f7;color:#475569}"
        ".v2-muted-note{margin:0;color:#64748b;font-size:12px;line-height:1.5;overflow-wrap:anywhere}"
        ".v2-grenade-summary{display:block;margin:6px 0 8px;padding:9px 10px;background-color:#f0fdf4;border:1px solid #bbf7d0;border-radius:8px;color:#166534;font-size:12px;line-height:1.5;overflow-wrap:anywhere}"
        ".v2-grenade .v2-item{margin:5px 0}"
        ".v2-grenade .v2-item small{font-size:11px;color:#64748b}"
        ".v2-offer-row{display:table;width:100%;table-layout:fixed;border-collapse:collapse;border-top:1px solid #edf1f6;font-size:12px}"
        ".v2-offer-row:first-of-type{border-top:0}"
        ".v2-offer-row>div,.v2-offer-row>span{display:table-cell;width:50%;vertical-align:top;padding:9px 0}"
        ".v2-offer-row strong{display:block;color:#253b5b;overflow-wrap:anywhere}"
        ".v2-offer-row small{display:block;color:#64748b;font-size:11px;margin-top:3px;line-height:1.4}"
        ".v2-offer-row>span{text-align:right;color:#475569;line-height:1.45;overflow-wrap:anywhere}"
        ".v2-promo-details{margin-top:4px}"
        ".v2-muted-note + .v2-item{border-top:0}"
        ".attn-box{padding:10px;background-color:#fff7ed;border:1px solid #fed7aa;border-radius:9px}"
        ".attn-title{font-weight:700;color:#9a3412;font-size:12px;margin-bottom:6px}"
        ".attn-row{padding:7px 0;border-top:1px solid #fed7aa;font-size:12px;line-height:1.45;color:#7c2d12}"
        ".v2-footer{text-align:center;color:#64748b;font-size:11px;line-height:1.55;padding:14px 8px}"
        ".v2-footer a{color:#1d4ed8;text-decoration:underline}"
        "@media screen and (max-width:640px){"
        " body{padding:8px}"
        " .v2-shell{max-width:100%}"
        " .v2-hero{padding:18px 16px}"
        " .v2-hero h1{font-size:21px}"
        " .v2-kpi-cell,.v2-category-cell{display:inline-block !important;width:48% !important;vertical-align:top;padding:0 2px 6px}"
        " .v2-kpi{min-height:94px;padding:11px 9px}"
        " .v2-kpi strong{font-size:22px}"
        " .v2-category{min-height:91px;padding:11px 9px}"
        " .v2-category strong{font-size:22px}"
        " .v2-section{padding:12px}"
        " .v2-section-head h2{font-size:15px}"
        " .v2-item{display:block;width:100%}"
        " .v2-item>div,.v2-item>.v2-result{display:block;width:100%;text-align:left;padding:6px 0;max-width:none}"
        " .v2-group-row{display:block;width:100%}"
        " .v2-group-row>div,.v2-group-row>span{display:block;width:100%;text-align:left;padding:6px 0}"
        " .v2-offer-row{display:block;width:100%}"
        " .v2-offer-row>div,.v2-offer-row>span{display:block;width:100%;text-align:left;padding:6px 0}"
        " .v2-footer{font-size:11px}"
        "}"
        "</style></head><body><div class='v2-shell'>"
        "<header class='v2-hero'>"
        "<div class='v2-brand'>🎮 CS Rewards Bot · Automated Rewards Report</div>"
        "<h1>Rewards Run Report</h1>"
        f"<div class='v2-meta'>{safe_run_label} · Started {job_start.strftime('%d %b %Y, %I:%M %p IST')} · Completed {generated} · Duration {duration_text}</div>"
        + (
            "<div class='v2-meta'>Full-roster cycle · all configured accounts · Daily Reward · Gold Daily / Cash Daily / Luckyloon Daily · Progression Program · Loyalty Program (LP, visible tier states and live cycle countdown) · free Store promotions · configured Event Rewards · read-only Snowflake wallet. Paid offers, Market spend/redemptions and coupon codes are excluded.</div>"
            if run_label in {"Afternoon Full Run #1", "Evening Full Run #2", "Afternoon Full Run #2"}
            else ""
        )
        + f"<span class='v2-health {health_class}'>{health_label}</span>"
        "</header>"
        + kpi_html
        + run_comparison_html
        + (report_activity_comparison_html or "")
        + (cycle_health_html or "")
        + (account_activity_html or "")
        + (outstanding_bot_followups_html or "")
        + (backup_compact_summary_html or "")
        + (progression_diagnostic_html or "")
        + (preexisting_portal_claim_html or "")
        + (portal_claimed_email_html or "")
        + (snowflake_balance_html or "")
        + processing_html
        + (daily_cycle_html or "")
        + validation_html
        + ("" if is_progression_only_run else (promotion_html or ""))
        + (followup_html or "")
        + ("" if is_progression_only_run else (event_html or ""))
        + f"<footer class='v2-footer'>CS Rewards Bot {html.escape(str(VERSION))} · {html.escape(footer_meta)}"
        + (f"<div>{run_link_html}</div>" if run_link_html else "")
        + "</footer></div></body></html>"
    )


def _is_cloudflare_interstitial(driver, *, log_no_challenge=True, log_detected=True, inconclusive_as_detected=False):
    """Detect an actually visible Cloudflare challenge, not incidental page source.

    Normal portal pages can load Cloudflare-related scripts or contain challenge
    strings in bundled JavaScript. Searching the entire HTML source therefore
    creates false positives. This check relies on the title, visible page text,
    and visible challenge-specific UI. It does not interact with or solve a challenge.
    """
    try:
        signals = driver.execute_script(r"""
            function visible(el) {
                if (!el) return false;
                const s = window.getComputedStyle(el);
                const r = el.getBoundingClientRect();
                return !!(el.getClientRects().length && s.visibility !== 'hidden'
                    && s.display !== 'none' && r.width > 0 && r.height > 0);
            }
            const title = (document.title || '').trim();
            const bodyText = (document.body ? document.body.innerText : '')
                .replace(/\s+/g, ' ').trim().slice(0, 1400).toLowerCase();
            const challengePhrases = [
                'checking your browser',
                'verify you are human',
                'verification required',
                'performing security verification',
                'complete the security check'
            ];
            const visibleTextSignals = challengePhrases.filter(p => bodyText.includes(p));
            const selectors = [
                '#challenge-form', '#challenge-running', '#challenge-stage',
                '#cf-challenge-running', '[id^="cf-chl-"]',
                'iframe[src*="challenges.cloudflare.com"]'
            ];
            const visibleElementSignals = [];
            for (const selector of selectors) {
                try {
                    if (Array.from(document.querySelectorAll(selector)).some(visible)) {
                        visibleElementSignals.push(selector);
                    }
                } catch (_) {}
            }
            return {
                title: title,
                visibleTextSignals: visibleTextSignals,
                visibleElementSignals: visibleElementSignals
            };
        """) or {}

        title = str(signals.get('title', driver.title or '')).strip().lower()
        title_signal = 'just a moment' in title
        text_signals = signals.get('visibleTextSignals') or []
        element_signals = signals.get('visibleElementSignals') or []
        detected = bool(title_signal or text_signals or element_signals)

        if detected and log_detected:
            reasons = []
            if title_signal:
                reasons.append('challenge title')
            if text_signals:
                reasons.append('visible text: ' + ', '.join(text_signals))
            if element_signals:
                reasons.append('visible challenge UI: ' + ', '.join(element_signals))
            log('🛡️ Visible challenge indicators: ' + '; '.join(reasons))
        elif not detected and log_no_challenge:
            log(f"ℹ️ No visible Cloudflare challenge detected (title={signals.get('title', driver.title or '')!r})")
        return detected
    except Exception as exc:
        # Callers choose whether detector uncertainty should conservatively keep
        # the bounded challenge wait active. Diagnostic-only mode remains non-interactive.
        log(f"⚠️ Challenge detection was inconclusive: {type(exc).__name__}")
        return bool(inconclusive_as_detected)


def _dom_snapshot_current_context(driver):
    """Collect bounded, non-secret DOM metadata from the current document."""
    return driver.execute_script(r"""
        function visible(el) {
            const s = window.getComputedStyle(el);
            return !!(el.getClientRects().length && s.visibility !== 'hidden' && s.display !== 'none');
        }
        function txt(el) {
            return (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 120);
        }
        function safePath(raw) {
            try { const u = new URL(raw, location.href); return u.origin + u.pathname; }
            catch (_) { return ''; }
        }
        const inputs = Array.from(document.querySelectorAll('input, textarea, select')).slice(0, 80).map(el => ({
            tag: el.tagName.toLowerCase(),
            type: (el.getAttribute('type') || '').slice(0, 40),
            placeholder: (el.getAttribute('placeholder') || '').slice(0, 120),
            name: (el.getAttribute('name') || '').slice(0, 120),
            id: (el.id || '').slice(0, 120),
            aria_label: (el.getAttribute('aria-label') || '').slice(0, 120),
            autocomplete: (el.getAttribute('autocomplete') || '').slice(0, 80),
            visible: visible(el),
            disabled: !!el.disabled,
            value_present: !!(el.value)
        }));
        const buttons = Array.from(document.querySelectorAll('button, a, [role="button"]')).slice(0, 100).map(el => ({
            tag: el.tagName.toLowerCase(),
            text: txt(el),
            type: (el.getAttribute('type') || '').slice(0, 40),
            aria_label: (el.getAttribute('aria-label') || '').slice(0, 120),
            title: (el.getAttribute('title') || '').slice(0, 120),
            visible: visible(el),
            disabled: !!el.disabled
        }));
        const iframes = Array.from(document.querySelectorAll('iframe')).slice(0, 30).map(el => ({
            title: (el.getAttribute('title') || '').slice(0, 120),
            name: (el.getAttribute('name') || '').slice(0, 120),
            id: (el.id || '').slice(0, 120),
            src_path: safePath(el.src || ''),
            visible: visible(el)
        }));
        const bodyText = (document.body ? document.body.innerText : '').replace(/\s+/g, ' ').trim();
        return {
            title: document.title || '',
            url: location.origin + location.pathname,
            ready_state: document.readyState,
            body_text_excerpt: bodyText.slice(0, 1800),
            input_count: document.querySelectorAll('input, textarea, select').length,
            visible_input_count: inputs.filter(x => x.visible).length,
            buttons,
            inputs,
            iframes
        };
    """)


def capture_login_diagnostics(driver, stage, force=False):
    """Write one small screenshot + JSON snapshot; never includes raw player IDs."""
    global _LOGIN_FAILURE_DIAGNOSTIC_CAPTURED
    if _LOGIN_FAILURE_DIAGNOSTIC_CAPTURED and not force:
        return None

    try:
        os.makedirs(LOGIN_DIAGNOSTICS_DIR, exist_ok=True)
        timestamp = get_ist_time().strftime('%Y%m%dT%H%M%S')
        safe_stage = re.sub(r'[^A-Za-z0-9_-]+', '_', stage)[:48]
        base = os.path.join(LOGIN_DIAGNOSTICS_DIR, f'{timestamp}_{safe_stage}')

        try:
            driver.switch_to.default_content()
        except Exception:
            pass

        snapshot = {
            'captured_at_ist': get_ist_time().isoformat(),
            'stage': stage,
            'window_handle_count': len(getattr(driver, 'window_handles', []) or []),
            'current_window_handle_present': bool(getattr(driver, 'current_window_handle', None)),
        }
        try:
            snapshot['dom'] = _dom_snapshot_current_context(driver)
        except Exception as exc:
            snapshot['dom_error'] = f'{type(exc).__name__}: {str(exc)[:240]}'

        try:
            screenshot_path = base + '.png'
            snapshot['screenshot_saved'] = bool(driver.save_screenshot(screenshot_path))
            if not snapshot['screenshot_saved']:
                snapshot['screenshot_error'] = 'WebDriver returned false from save_screenshot'
        except Exception as exc:
            snapshot['screenshot_saved'] = False
            snapshot['screenshot_error'] = f'{type(exc).__name__}: {str(exc)[:240]}'

        json_path = base + '.json'
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(snapshot, f, indent=2, ensure_ascii=False)

        _LOGIN_FAILURE_DIAGNOSTIC_CAPTURED = True
        log(f'🧪 Login diagnostic saved: {base}.[png/json]')
        log('🧪 Diagnostic metadata excludes input values and raw player IDs.')
        return base
    except Exception as exc:
        log(f'⚠️ Could not save login diagnostic: {type(exc).__name__}: {str(exc)[:200]}')
        return None


def _find_visible_login_input(driver):
    """Return metadata for visible input controls in the current document."""
    try:
        return driver.execute_script(r"""
            const visible = el => {
                const s = getComputedStyle(el);
                return !!(el.getClientRects().length && s.visibility !== 'hidden' && s.display !== 'none');
            };
            return Array.from(document.querySelectorAll('input, textarea')).filter(visible).map(el => ({
                tag: el.tagName.toLowerCase(),
                type: (el.getAttribute('type') || '').toLowerCase(),
                placeholder: (el.getAttribute('placeholder') || '').trim(),
                name: (el.getAttribute('name') || '').trim(),
                id: (el.id || '').trim(),
                aria_label: (el.getAttribute('aria-label') || '').trim(),
                disabled: !!el.disabled
            }));
        """) or []
    except Exception:
        return []


def _login_input_is_present(input_metadata):
    for item in input_metadata:
        descriptor = ' '.join(str(item.get(k, '')) for k in ('placeholder', 'name', 'id', 'aria_label')).lower()
        if 'user id' in descriptor or 'player id' in descriptor or item.get('name', '').lower() == 'playerid':
            return True
    return False


def _wait_for_cloudflare_to_clear_naturally(driver, seconds=12):
    """Diagnostic mode waits for a challenge to resolve; it never clicks/interacts with it."""
    if not _is_cloudflare_interstitial(driver):
        return True
    log('🛡️ Challenge/interstitial detected. Waiting for it to resolve naturally; no challenge interaction will be attempted.')
    for _ in range(seconds):
        time.sleep(1)
        if not _is_cloudflare_interstitial(driver):
            log('✅ Interstitial is no longer detected.')
            return True
    log('⚠️ Interstitial is still present after the diagnostic wait.')
    return False


def run_login_diagnostic():
    """Single-player-free diagnostic: inspect login UI only; no ID submission or rewards."""
    driver = None
    try:
        log('=' * 60)
        log('CS HUB LOGIN DIAGNOSTIC — NO REWARD CLAIMS')
        log('This mode does not type a player ID, submit the login form, or claim rewards.')
        log('=' * 60)

        driver = create_driver()
        driver.get('https://hub.vertigogames.co/daily-rewards')
        try:
            WebDriverWait(driver, 15).until(
                lambda d: d.execute_script('return document.readyState') in ('interactive', 'complete')
            )
        except Exception:
            pass
        time.sleep(2)
        capture_login_diagnostics(driver, 'initial_page', force=True)

        if not _wait_for_cloudflare_to_clear_naturally(driver):
            capture_login_diagnostics(driver, 'challenge_persisted', force=True)
            log('DIAGNOSTIC_RESULT=CHALLENGE_PERSISTED')
            return 2

        accept_cookies(driver)
        time.sleep(1)
        inputs = _find_visible_login_input(driver)
        if _login_input_is_present(inputs):
            capture_login_diagnostics(driver, 'login_input_present_initially', force=True)
            log('DIAGNOSTIC_RESULT=LOGIN_INPUT_PRESENT')
            log('The User ID field is present before clicking any login control.')
            return 0

        # Only click a clearly labelled login trigger. Do not use generic .btn/.button selectors.
        clicked = False
        exact_login_xpaths = [
            "//button[normalize-space()='Login' or normalize-space()='Log in' or normalize-space()='Sign in']",
            "//a[normalize-space()='Login' or normalize-space()='Log in' or normalize-space()='Sign in']",
            "//*[@role='button' and (normalize-space()='Login' or normalize-space()='Log in' or normalize-space()='Sign in')]",
        ]
        prior_handles = set(driver.window_handles)
        for xpath in exact_login_xpaths:
            try:
                candidates = driver.find_elements(By.XPATH, xpath)
            except Exception:
                candidates = []
            for element in candidates:
                try:
                    if element.is_displayed() and element.is_enabled():
                        element.click()
                        clicked = True
                        log('🧪 Clicked an exact-label Login control to reveal the form.')
                        break
                except Exception:
                    continue
            if clicked:
                break

        if clicked:
            time.sleep(2)
            new_handles = [h for h in driver.window_handles if h not in prior_handles]
            if new_handles:
                driver.switch_to.window(new_handles[0])
                time.sleep(1)

        # Inspect top-level context and accessible iframe documents; do not type or submit.
        inputs = _find_visible_login_input(driver)
        frame_summaries = []
        try:
            driver.switch_to.default_content()
            frames = driver.find_elements(By.TAG_NAME, 'iframe')[:20]
        except Exception:
            frames = []
        for index, frame in enumerate(frames):
            frame_info = {'index': index, 'visible_inputs': []}
            try:
                driver.switch_to.default_content()
                driver.switch_to.frame(frame)
                frame_info['visible_inputs'] = _find_visible_login_input(driver)
            except Exception as exc:
                frame_info['inspection_error'] = f'{type(exc).__name__}: {str(exc)[:160]}'
            finally:
                try:
                    driver.switch_to.default_content()
                except Exception:
                    pass
            frame_summaries.append(frame_info)

        top_found = _login_input_is_present(inputs)
        frame_found = any(_login_input_is_present(x.get('visible_inputs', [])) for x in frame_summaries)
        # Force a final snapshot after the modal/control interaction, if any.
        base = capture_login_diagnostics(driver, 'after_login_ui_inspection', force=True)
        if frame_summaries and base:
            json_path = base + '.json'
            try:
                with open(json_path, 'r', encoding='utf-8') as f:
                    snapshot = json.load(f)
                snapshot['frame_input_scan'] = frame_summaries
                with open(json_path, 'w', encoding='utf-8') as f:
                    json.dump(snapshot, f, indent=2, ensure_ascii=False)
            except Exception as exc:
                log(f'⚠️ Could not append frame scan: {type(exc).__name__}: {str(exc)[:160]}')

        if top_found or frame_found:
            log('DIAGNOSTIC_RESULT=LOGIN_INPUT_PRESENT_AFTER_UI_INTERACTION')
            log(f'Visible top-level inputs: {len(inputs)}; frames inspected: {len(frame_summaries)}; matching input found in frame: {frame_found}')
            return 0

        log('DIAGNOSTIC_RESULT=LOGIN_INPUT_NOT_FOUND')
        log(f'Exact-label login trigger clicked: {clicked}; visible top-level inputs: {len(inputs)}; frames inspected: {len(frame_summaries)}')
        log('Download the login diagnostics artifact and inspect the PNG + JSON snapshots.')
        return 1
    except Exception as exc:
        log(f'❌ Diagnostic failed: {type(exc).__name__}: {str(exc)[:240]}')
        if driver:
            capture_login_diagnostics(driver, 'diagnostic_exception', force=True)
        return 1
    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass


def run_login_only_test():
    """Submit one configured player ID and verify login; never claim rewards."""
    driver = None
    try:
        players = []
        with open(PLAYER_ID_FILE, "r", newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                pid = (row.get("player_id") or "").strip()
                if pid:
                    players.append(pid)

        if not players:
            log(f"❌ LOGIN_ONLY_RESULT=FAILED — no player_id entries in {PLAYER_ID_FILE}")
            return 2

        pid = players[0]
        log("=" * 60)
        log("CS HUB LOGIN-ONLY TEST — NO REWARD CLAIMS")
        log("One configured player ID will be submitted; the ID itself will not be logged.")
        log("This mode does not call any reward-claiming functions or update claim history.")
        log("=" * 60)

        driver = create_driver()
        success = login_to_hub(driver, pid)
        if success:
            log("✅ LOGIN_ONLY_RESULT=SUCCESS")
            log("Authentication state changed as expected. No rewards were claimed.")
            return 0

        log("❌ LOGIN_ONLY_RESULT=FAILED")
        log("Login could not be confirmed. No rewards were claimed.")
        return 1
    except Exception as exc:
        log(f"❌ LOGIN_ONLY_RESULT=ERROR — {type(exc).__name__}: {str(exc)[:200]}")
        return 1
    finally:
        if driver:
            try:
                driver.quit()
            except Exception:
                pass


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 11 — ONE-PLAYER CLAIM TEST
# ═══════════════════════════════════════════════════════════════════════════════

def run_claim_test_one_player():
    """Run the normal claim flow for only the first CSV player, then stop.

    This intentionally writes real per-reward claim history so GitHub Actions can
    commit it back; otherwise a successful test claim could be repeated later.
    It does not run the all-player loop, streak update, or aggregate email.
    """
    log("=" * 68)
    log("CS HUB ONE-PLAYER CLAIM TEST — REAL CLAIMS, NO FULL ROSTER RUN")
    log("Only the first configured player ID will be processed.")
    log("Claim history will be updated for rewards actually processed.")
    log("Promotional cards are discovered live; only visible, recognized cards can be claimed.")
    log("=" * 68)

    try:
        with open(PLAYER_ID_FILE, "r", newline="", encoding="utf-8-sig") as handle:
            players = []
            for row in csv.DictReader(handle):
                pid = (row.get("player_id") or "").strip()
                if pid:
                    loyalty = (row.get("has_loyalty") or "").strip().lower() in ("true", "yes", "1")
                    players.append((pid, loyalty))
                    break
    except Exception as exc:
        log(f"❌ CLAIM_TEST_RESULT=ERROR — cannot read {PLAYER_ID_FILE}: {type(exc).__name__}")
        return 1

    if not players:
        log(f"❌ CLAIM_TEST_RESULT=ERROR — no player_id rows found in {PLAYER_ID_FILE}")
        return 1

    pid, has_loyalty = players[0]
    meta = load_bot_meta()
    is_new = is_new_id(pid, meta)
    start = get_ist_time()
    try:
        result = process_player(pid, has_loyalty, is_new, "ONE-PLAYER CLAIM TEST")
    except Exception as exc:
        log(f"❌ CLAIM_TEST_RESULT=ERROR — {type(exc).__name__}: {str(exc)[:180]}")
        return 1

    event_reward_claims = event_claim_count(result.get("event_rewards"))
    total_claimed = _player_claim_total(result)
    test_status = str(result.get("status", "Unknown"))
    end = get_ist_time()

    # Move this run's screenshots into a downloadable artifact and rename them
    # so the raw player ID is not exposed in artifact filenames. The Store shot
    # captures the live state of any promotional cards found during the test.
    os.makedirs(CLAIM_TEST_ARTIFACTS_DIR, exist_ok=True)
    screenshot_map = {
        f"daily_{pid}.png": "daily.png",
        f"store_{pid}.png": "store.png",
        f"loyalty_{pid}.png": "loyalty.png",
    }
    for source_name, target_name in screenshot_map.items():
        if os.path.isfile(source_name):
            target_path = os.path.join(CLAIM_TEST_ARTIFACTS_DIR, target_name)
            try:
                if os.path.exists(target_path):
                    os.remove(target_path)
                os.replace(source_name, target_path)
                log(f"🧪 Saved claim-test screenshot: {target_path}")
            except Exception as exc:
                log(f"⚠️ Could not move {source_name} into test artifacts: {type(exc).__name__}")

    summary = {
        "version": VERSION,
        "run_type": "one_player_claim_test",
        "started_at_ist": start.isoformat(),
        "finished_at_ist": end.isoformat(),
        "player_id_last4": pid[-4:],
        "has_loyalty": has_loyalty,
        "status": test_status,
        "daily_claimed": int(result.get("daily", 0) or 0),
        "store_daily_rewards_claimed": int(result.get("store", 0) or 0),
        "promotional_claims_this_run": int(result.get("store_temp", 0) or 0),
        "promotions_observed": result.get("promotions_observed", []),
        "promotional_claimable_cards_seen": int(result.get("store_temp_possible", 0) or 0),
        "progression_claimed": int(result.get("progression", 0) or 0),
        "loyalty_claimed": int(result.get("loyalty", 0) or 0),
        "event_reward_claims": event_reward_claims,
        "event_rewards": result.get("event_rewards", []),
        "total_claimed": total_claimed,
        "duration_seconds": int(result.get("duration_s", 0) or (end - start).total_seconds()),
        "daily_skipped": bool(result.get("daily_skipped", False)),
        "store_skipped": result.get("store_skipped", [False, False, False]),
        "store_temp_skipped": bool(result.get("store_temp_skipped", True)),
        "loyalty_skipped": bool(result.get("loyalty_skipped", False)),
        "legacy_reward_4_history_preserved": True,
        "note": "Live promotional cards are discovered independently of the three standard daily Store cards. The existing click helper is reused, and a promotion is counted as claimed only after the portal confirms it.",
    }
    summary_path = os.path.join(CLAIM_TEST_ARTIFACTS_DIR, "claim_test_summary.json")
    with open(summary_path, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, ensure_ascii=False)

    log("=" * 68)
    log(f"CLAIM_TEST_STATUS={test_status}")
    log(f"CLAIM_TEST_COUNTS=daily:{summary['daily_claimed']},store_daily:{summary['store_daily_rewards_claimed']},promotions:{summary['promotional_claims_this_run']},progression:{summary['progression_claimed']},loyalty:{summary['loyalty_claimed']},event_rewards:{summary['event_reward_claims']}")
    log(f"CLAIM_TEST_TOTAL={total_claimed}")
    log("CLAIM_TEST_RESULT=SUCCESS" if total_claimed > 0 and test_status not in ("Login Failed", "Error", "Failed") else "CLAIM_TEST_RESULT=NO_CLAIMS_OBSERVED")
    log("Claim history will be committed by the workflow if it changed.")
    log("No other player IDs were processed; no aggregate email was sent.")
    log("=" * 68)

    if test_status in ("Login Failed", "Error", "Failed"):
        return 1
    # No claimable rewards may be available for this player now. That is not a
    # script exception, but the summary marker makes it clear claims were untested.
    return 0





def _is_legacy_promotional_backup_run(run_label, *, recovery_only_failed=False):
    return str(run_label or "") in {
        "Promotional Check #1", "Promotional Check #2", "Promotional Check #3", "Promotional Check #4"
    } and not recovery_only_failed


def build_email_subject(run_label, job_start, account_count, configured_player_count, cycle_summary=None, *, daily_only_recovery=False):
    labels = {
        "Primary Run": "Primary Full Run",
        "Manual Run": "Manual Full Run",
        "Recovery Run": "Recovery",
        "Immediate Progression Recovery": "Immediate Progression Recovery",
        "Afternoon Full Run #1": "Afternoon Full Run #1",
        "Evening Full Run #2": "Evening Full Run #2",
        "Promotional Check #1": "Legacy Promotional Check #1",
        "Promotional Check #2": "Legacy Promotional Check #2",
        "Promotional Check #3": "Legacy Promotional Check #3",
        "Promotional Check #4": "Legacy Promotional Check #4",
    }
    label = labels.get(run_label, run_label)
    if daily_only_recovery:
        label = f"Daily Recovery + {label}"
    subject_date = job_start.strftime("%d %b")
    if run_label == "Recovery Run" and cycle_summary is not None:
        if cycle_summary.get("cycle_complete"):
            return f"✅ CS Hub | {subject_date} | Recovery Complete | {cycle_summary['accounts_complete']}/{configured_player_count} Accounts"
        return f"⚠️ CS Hub | {subject_date} | Recovery Update | {cycle_summary['accounts_complete']}/{configured_player_count} Accounts Complete"
    return f"🎮 CS Hub | {subject_date} | {label} | {account_count}/{configured_player_count} Accounts"


def _full_claim_efficiency_reason(results):
    """Return why the efficiency ratio is measured or unavailable."""
    full_results = [
        row for row in results
        if isinstance(row, dict)
        and row.get("processing_mode", "full_claim") == "full_claim"
    ]
    if not full_results:
        return "no_full_claim_accounts"
    possible = sum(max(0, int(row.get("possible", 0) or 0)) for row in full_results)
    unresolved = any(_result_needs_recovery(row) for row in full_results)
    if possible == 0:
        return "no_eligible_claims_unresolved" if unresolved else "no_eligible_claims"
    return "measured"


def _full_claim_efficiency(results):
    """Efficiency for full-claim accounts; a zero denominator is always N/A."""
    full_results = [
        row for row in results
        if isinstance(row, dict)
        and row.get("processing_mode", "full_claim") == "full_claim"
    ]
    if not full_results:
        return None
    possible = sum(max(0, int(row.get("possible", 0) or 0)) for row in full_results)
    if possible == 0:
        return None
    confirmed = sum(
        int(row.get("daily", 0) or 0) + int(row.get("store", 0) or 0)
        + int(row.get("store_temp", 0) or 0) + int(row.get("loyalty", 0) or 0)
        for row in full_results
    )
    return round(confirmed / possible * 100, 1)


def _loyalty_program_report_payload(raw):
    """Build a JSON-safe Loyalty snapshot and omit Selenium element references."""
    if not isinstance(raw, dict):
        return None
    snapshot = raw.get("snapshot")
    safe_snapshot = None
    if isinstance(snapshot, dict):
        lp = snapshot.get("lp_balance") if isinstance(snapshot.get("lp_balance"), dict) else {}
        tiers = []
        for tier in snapshot.get("tiers", []) if isinstance(snapshot.get("tiers"), list) else []:
            if isinstance(tier, dict):
                threshold = tier.get("threshold")
                tiers.append({
                    "tier_key": str(tier.get("tier_key") or "")[:120],
                    "identity_unique": tier.get("identity_unique") is True,
                    "tier_name": str(tier.get("tier_name") or "")[:80],
                    "threshold": threshold if isinstance(threshold, int) and not isinstance(threshold, bool) and threshold >= 0 else None,
                    "status": str(tier.get("status") or "unknown")[:32],
                })
        value, next_threshold = lp.get("value"), lp.get("next_level_threshold")
        safe_snapshot = {
            "status": str(snapshot.get("status") or "unknown")[:32],
            "observed_at": str(snapshot.get("observed_at") or "")[:50],
            "program_title": str(snapshot.get("program_title") or "")[:120],
            "ends_in_text": str(snapshot.get("ends_in_text") or "")[:80],
            "current_level": str(snapshot.get("current_level") or "")[:80],
            "cycle_key": str(snapshot.get("cycle_key") or "")[:80],
            "lp_balance": {
                "status": str(lp.get("status") or "unavailable")[:32],
                "value": value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None,
                "next_level_threshold": next_threshold if isinstance(next_threshold, int) and not isinstance(next_threshold, bool) and next_threshold >= 0 else None,
            },
            "tiers": tiers,
        }
    return {
        "status": str(raw.get("status") or "unknown")[:40],
        "reason": str(raw.get("reason") or "")[:160],
        "claimed_count": int(raw.get("claimed_count", 0) or 0),
        "confirmed_tiers_this_run": [
            {
                "cycle_key": str(item.get("cycle_key") or "")[:80],
                "tier_key": str(item.get("tier_key") or "")[:120],
                "tier_name": str(item.get("tier_name") or "")[:80],
                "threshold": item.get("threshold") if isinstance(item.get("threshold"), int) and not isinstance(item.get("threshold"), bool) and item.get("threshold") >= 0 else None,
                "verification": str(item.get("verification") or "")[:32],
            }
            for item in (raw.get("confirmed_tiers_this_run") or [])
            if isinstance(item, dict)
        ],
        "preexisting_delivered_count": int(raw.get("preexisting_delivered_count", 0) or 0),
        "snapshot": safe_snapshot,
    }


def write_run_summary(
    results, run_label, started_at, finished_at, email_sent,
    configured_player_count=None, promotional_followups=None, reporting_meta=None,
    daily_cycle_summary=None, outstanding_bot_followups=None, run_comparison=None,
    report_activity_comparison=None, report_stream_delivery=None,
    report_observation_audit=None,
):
    """Write a privacy-minimized per-player report, including only live promotions observed this run."""
    _attach_reportable_promotion_activity(results)
    _attach_progression_queue_observability(results, reporting_meta if isinstance(reporting_meta, dict) else {})
    _attach_grenade_balance_carry_forward(results)
    cycle_health_snapshot = _cycle_health_snapshot_for_report(
        results,
        len(results) if configured_player_count is None else configured_player_count,
        reporting_meta if isinstance(reporting_meta, dict) else {},
        daily_cycle_summary=daily_cycle_summary,
    )
    os.makedirs(RUN_ARTIFACTS_DIR, exist_ok=True)
    daily = sum(int(r.get("daily", 0) or 0) for r in results)
    store_daily = sum(int(r.get("store", 0) or 0) for r in results)
    promotion_claims = int(_summary_counts(results).get("promotional_claims_made", 0) or 0)
    event_reward_claims = sum(
        event_claim_count([
            item for item in (r.get("event_rewards", []) or [])
            if not _is_excluded_report_reward(item)
        ])
        for r in results
    )
    promotions_seen = {}
    for r in results:
        for promo in (r.get("promotions_observed", []) or []):
            if _is_excluded_report_reward(promo):
                continue
            key = str(promo.get("key") or promo.get("title") or "").strip()
            if not key:
                continue
            item = promotions_seen.setdefault(key, {"title": promo.get("title", "Promotion"), "observed_player_count": 0, "claimed_this_run": 0, "statuses": {}})
            item["observed_player_count"] += 1
            if promo.get("status") == "claimed_this_run":
                item["claimed_this_run"] += 1
            status = str(promo.get("status") or "unknown")
            item["statuses"][status] = int(item["statuses"].get(status, 0)) + 1
    progression = sum(int(r.get("progression", 0) or 0) for r in results)
    loyalty = sum(int(r.get("loyalty", 0) or 0) for r in results)
    retry_ids = []
    hard_failed_ids = []
    for r in results:
        status = r.get("status")
        if status in ("Login Failed", "Error", "Failed") and r.get("pid"):
            hard_failed_ids.append(str(r["pid"]))
        if r.get("pid") and _full_claim_recovery_candidate(r):
            retry_ids.append(str(r["pid"]))

    counters = _summary_counts(results)
    recovery_records = [
        r.get("immediate_recovery") for r in results
        if isinstance(r.get("immediate_recovery"), dict)
    ]
    immediate_recovery_summary = {
        "accounts_attempted": sum(1 for item in recovery_records if item.get("attempted")),
        "accounts_resolved": sum(1 for item in recovery_records if item.get("attempted") and item.get("status") == "resolved"),
        "accounts_unresolved": sum(1 for item in recovery_records if item.get("attempted") and item.get("status") != "resolved"),
        "recovered_claims": sum(int(item.get("recovered_claims", 0) or 0) for item in recovery_records),
    }
    progression_diagnostic_summary = build_progression_inspection_diagnostic_summary(
        _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER,
        configured_player_count=(len(results) if configured_player_count is None else int(configured_player_count)),
    )
    report_configured_count = (
        len(results) if configured_player_count is None else int(configured_player_count)
    )
    report_recovery_rollup_total = None
    if (
        run_label in {
            "Recovery Run", "Immediate Progression Recovery",
            "Afternoon Full Run #1", "Evening Full Run #2", "Afternoon Full Run #2",
        }
        and isinstance(daily_cycle_summary, dict)
        and daily_cycle_summary.get("reset_date") == _current_reset_date()
        and int(daily_cycle_summary.get("configured_player_count", 0) or 0)
            == report_configured_count
    ):
        report_recovery_rollup_total = int(daily_cycle_summary.get("total_claims", 0) or 0)
    summary = {
        "version": VERSION,
        "run_label": run_label,
        "progression_queue_only": bool(
            PROGRESSION_QUEUE_ONLY
            and not RECOVERY_ONLY_FAILED
            and not DAILY_ONLY_RECOVERY
        ),
        "cycle_health_overview": cycle_health_snapshot,
        "progression_inspection_diagnostics": progression_diagnostic_summary,
        "report_observation_audit": (
            report_observation_audit if isinstance(report_observation_audit, dict) else None
        ),
        "run_comparison": run_comparison if isinstance(run_comparison, dict) else None,
        "report_activity_comparison": report_activity_comparison if isinstance(report_activity_comparison, dict) else None,
        "started_at_ist": started_at.isoformat(),
        "finished_at_ist": finished_at.isoformat(),
        "configured_player_count": len(results) if configured_player_count is None else int(configured_player_count),
        "report_recovery_rollup_total": report_recovery_rollup_total,
        "report_cycle_rollup_total": report_recovery_rollup_total,
        **counters,
        "success_count": sum(1 for r in results if r.get("status") == "Success"),
        "partial_count": sum(1 for r in results if r.get("status") == "Partial"),
        "no_rewards_count": sum(1 for r in results if r.get("status") == "No Rewards"),
        "login_failed_count": sum(1 for r in results if r.get("status") == "Login Failed"),
        "error_count": sum(1 for r in results if r.get("status") in ("Error", "Failed")),
        "hard_failed_count": len(set(hard_failed_ids)),
        "retry_candidate_count": len(set(retry_ids)),
        "totals": {
            "daily_claimed_this_run": daily,
            "standard_store_claimed_this_run": store_daily,
            "promotional_claims_this_run": promotion_claims,
            "event_reward_claims_this_run": event_reward_claims,
            "progression_claimed_this_run": progression,
            "loyalty_claimed_this_run": loyalty,
            "all_claims_this_run": daily + store_daily + promotion_claims + progression + loyalty + event_reward_claims,
        },
        "promotions_observed_this_run": list(promotions_seen.values()),
        "promotional_followups": {
            "open_count": int((promotional_followups or {}).get("open_count", 0) or 0),
            "still_blocked_count": int((promotional_followups or {}).get("still_blocked_count", 0) or 0),
            "pending_recheck_count": int((promotional_followups or {}).get("pending_recheck_count", 0) or 0),
            "resolved_this_run_count": int((promotional_followups or {}).get("resolved_this_run_count", 0) or 0),
            "not_retryable_this_run_count": int((promotional_followups or {}).get("not_retryable_this_run_count", 0) or 0),
            "legacy_seeded_count": int((promotional_followups or {}).get("legacy_seeded_count", 0) or 0),
            "open_items": [{
                "player_id_last4": str(item.get("player_key", ""))[-4:],
                "title": item.get("title"), "status": item.get("status"),
                "reason": item.get("reason"), "attempts": int(item.get("attempts", 0) or 0),
                "first_seen_at": item.get("first_seen_at"), "last_checked_at": item.get("last_checked_at"),
            } for item in (promotional_followups or {}).get("open_items", [])],
            "updated_items": [{
                "player_id_last4": str(item.get("player_key", ""))[-4:],
                "title": item.get("title"), "status": item.get("status"),
                "reason": item.get("reason"), "attempts": int(item.get("attempts", 0) or 0),
                "first_seen_at": item.get("first_seen_at"), "last_checked_at": item.get("last_checked_at"),
            } for item in (promotional_followups or {}).get("updated_items", [])
                if isinstance(item, dict) and item.get("status") in {"resolved", "not_retryable"}],
        },
        "full_claim_efficiency": _full_claim_efficiency(results),
        "full_claim_efficiency_reason": _full_claim_efficiency_reason(results),
        "immediate_recovery": immediate_recovery_summary,
        "preexisting_portal_claims": [
            {
                "player_id_last4": str(event.get("player_id") or result.get("pid") or "")[-4:],
                "display_name": str(
                    event.get("last_observed_display_name")
                    or event.get("display_name")
                    or result.get("display_name")
                    or "IGN unavailable"
                ),
                "reward_category": str(event.get("reward_category") or "reward"),
                "reward_name": str(event.get("reward_name") or event.get("reward_key") or "Reward"),
                "first_observed_at_ist": event.get("first_observed_at_ist"),
                "last_observed_at_ist": event.get("last_observed_at_ist"),
                "observation_count": int(event.get("observation_count", 1) or 1),
                "first_observed_run_label": event.get("first_observed_run_label") or event.get("run_label"),
                "last_observed_run_label": event.get("last_observed_run_label") or event.get("run_label"),
                "run_ids": [str(item) for item in (event.get("run_ids") or []) if str(item).isdigit()],
                "classification": "pre_existing_portal_claim",
                "actor": str(event.get("actor") or "attribution_unresolved"),
                "attribution_basis": event.get("attribution_basis"),
                "cycle_scope": event.get("cycle_scope"),
                "cycle_key": event.get("cycle_key"),
            }
            for result in results
            for event in (result.get("preexisting_portal_claims") or [])
            if isinstance(event, dict)
        ],
        "email_sent": bool(email_sent),
        "report_stream_delivery": report_stream_delivery if isinstance(report_stream_delivery, dict) else {},
        "player_results": [
            {
                "player_id_last4": str(r.get("pid", ""))[-4:],
                "display_name": r.get("display_name"),
                "status": r.get("status"),
                "processing_mode": r.get("processing_mode", "full_claim"),
                "retry_required": bool(_result_needs_recovery(r)),
                "full_claim_recovery_candidate": bool(_full_claim_recovery_candidate(r)),
                "fail_reason": r.get("fail_reason"),
                "daily_claimed_this_run": int(r.get("daily", 0) or 0),
                "daily_portal_status": r.get("daily_portal_status", "unknown"),
                "daily_unconfirmed": bool(r.get("daily_unconfirmed", False)),
                "standard_store_claimed_this_run": int(r.get("store", 0) or 0),
                "standard_rewards_checked": bool(r.get("standard_rewards_checked", False)),
                "has_loyalty": bool(r.get("has_loyalty", False)),
                "loyalty_program": _loyalty_program_report_payload(r.get("loyalty_program")),
                "standard_store_unconfirmed_indices": list(r.get("store_unconfirmed_indices", []) or []),
                "standard_store_claimed_indices": list(r.get("store_claimed_indices", []) or []),
                "progression_unconfirmed": bool(r.get("progression_unconfirmed", False)),
                "progression_deferred": bool(r.get("progression_deferred", False)),
                "progression_deferred_reason": r.get("progression_deferred_reason"),
                "progression_claim_attempted": bool(r.get("progression_claim_attempted", False)),
                "progression_reinspection_attempted": bool(r.get("progression_reinspection_attempted", False)),
                "progression_inspection_attempts": int(r.get("progression_inspection_attempts", 0) or 0),
                "progression_last_attempt_slot": r.get("progression_last_attempt_slot"),
                "progression_last_attempt_at": r.get("progression_last_attempt_at"),
                "progression_last_reason": r.get("progression_last_reason"),
                "progression_checked": bool(r.get("progression_checked", False)),
                "progression_diagnostic_snapshot_count": len(
                    _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.get(str(r.get("pid") or ""), [])
                ),
                "progression_last_outcome_category": r.get("progression_last_outcome_category"),
                "progression_same_outcome_count": int(r.get("progression_same_outcome_count", 0) or 0),
                "progression_manual_attention_required": bool(r.get("progression_manual_attention_required", False)),
                "progression_inspection_slots_used": int(r.get("progression_inspection_slots_used", 0) or 0),
                "immediate_recovery": r.get("immediate_recovery"),
                "grenade_balance": r.get("grenade_balance"),
                "grenade_balance_carry_forward": r.get("grenade_balance_carry_forward"),
                "standard_store_portal_status": r.get("store_portal_status", ["unknown", "unknown", "unknown"]),
                "promotions_observed": [
                    item for item in (r.get("promotions_observed", []) or [])
                    if not _is_excluded_report_reward(item)
                ],
                "promotion_scan_completed": bool(r.get("promotion_scan_completed", False)),
                "promotion_scan_diagnostics": (
                    dict(r.get("promotion_scan_diagnostics") or {})
                    if isinstance(r.get("promotion_scan_diagnostics"), dict) else {}
                ),
                "report_observation_gaps": [
                    dict(item) for item in (r.get("report_observation_gaps") or [])
                    if isinstance(item, dict)
                ],
                "promotion_popup_blocked": bool(r.get("promotion_popup_blocked", False)),
                "snowflake_balance": r.get("snowflake_balance"),
                "temporary_event_context": r.get("temporary_event_context"),
                "promotion_detection_failed": bool(r.get("promotion_detection_failed", False)),
                "event_rewards": [
                    item for item in (r.get("event_rewards", []) or [])
                    if not _is_excluded_report_reward(item)
                ],
                "event_reward_claims_this_run": event_claim_count([
                    item for item in (r.get("event_rewards", []) or [])
                    if not _is_excluded_report_reward(item)
                ]),
                "progression_claimed_this_run": int(r.get("progression", 0) or 0),
                "progression_confirmed_cards": [
                    {
                        "cycle_key": str(item.get("cycle_key") or "")[:80],
                        "card_signature": str(item.get("card_signature") or "")[:180],
                        "card_text": str(item.get("card_text") or "")[:1400],
                    }
                    for item in (r.get("progression_confirmed_cards") or [])
                    if isinstance(item, dict)
                ],
                "loyalty_claimed_this_run": int(r.get("loyalty", 0) or 0),
                "duration_seconds": int(r.get("duration_s", 0) or 0),
            } for r in results
        ],
    }
    # The browser Copy Report and email consume the same normalized account-level
    # records. Keep only masked account identifiers in this canonical payload.
    summary["account_activity"] = build_account_activity_records(
        results,
        claim_history=load_claim_history(),
        reset_at=get_last_daily_reset(),
    )
    if outstanding_bot_followups is None:
        outstanding_bot_followups = build_outstanding_bot_followups(
            results, reporting_meta if isinstance(reporting_meta, dict) else {},
            reset_date=_current_reset_date(), run_label=run_label,
        )
    summary["outstanding_bot_followups"] = list(outstanding_bot_followups or [])
    summary["backup_compact_summary"] = (
        build_backup_compact_summary(summary["account_activity"])
        if run_label in {"Afternoon Full Run #1", "Evening Full Run #2", "Afternoon Full Run #2"} else None
    )
    summary["report_attention_count"] = summarize_report_attention_count(
        results,
        summary["account_activity"],
        promotional_followup_items=(promotional_followups or {}).get("open_items", []),
        pending_player_last4=(
            (daily_cycle_summary.get("pending_player_last4") or [])
            if report_recovery_rollup_total is not None and isinstance(daily_cycle_summary, dict)
            else []
        ),
    )
    summary["reconciliation"] = build_run_reconciliation(
        results,
        run_label=run_label,
        configured_player_count=summary["configured_player_count"],
        totals=summary["totals"],
        counters=counters,
    )
    if summary["reconciliation"]["status"] != "matched":
        log("⚠️ RUN_RECONCILIATION=ATTENTION_REQUIRED: "
            + ", ".join(summary["reconciliation"]["warnings"]))
    else:
        log("✅ RUN_RECONCILIATION=MATCHED")

    path = os.path.join(RUN_ARTIFACTS_DIR, "run_summary.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, ensure_ascii=False)

    # Every actual Claimer run keeps its own exhaustive Copy Report artifact.
    # Email delivery policy is separate: a suppressed/failed email must not
    # remove the audit artifact for a real run or recovery.
    copyable_path = os.path.join(RUN_ARTIFACTS_DIR, "report.html")
    try:
        with open(copyable_path, "w", encoding="utf-8") as handle:
            handle.write(build_copyable_report(summary))
        log(f"📋 Full Copy Report saved: {copyable_path}")
    except Exception as exc:
        # Report export is supplementary; never invalidate claim results or email.
        log(f"⚠️ Could not create Copy Report: {type(exc).__name__}: {str(exc)[:160]}")

    log(f"📦 Run summary saved: {path}")
    return path


# ═══════════════════════════════════════════════════════════════════════════════
# SECTION 12 — MAIN
# ═══════════════════════════════════════════════════════════════════════════════


def run_progression_diagnostic_only(*, popup_validation=False):
    """Run a no-claim, no-runtime-write Progression DOM survey for the full roster."""
    forbidden_flags = (
        "RECOVERY_ONLY_FAILED",
        "PROGRESSION_QUEUE_ONLY",
        "MANUAL_PROGRESSION_RECOVERY",
        "MANUAL_DAILY_RECOVERY",
        "DAILY_ONLY_RECOVERY",
        "CLAIM_TEST_ONLY",
        "EXTERNAL_PRIMARY",
        "EXTERNAL_PROMOTIONAL_BACKUP",
    )
    if any(os.getenv(name, "").strip().lower() == "true" for name in forbidden_flags):
        log("⛔ PROGRESSION_DIAGNOSTIC_REJECTED: a claim/recovery execution flag is also enabled.")
        return 2

    expected_arg = (
        "--progression-popup-diagnostic-only" if popup_validation
        else "--progression-diagnostic-only"
    )
    unexpected_args = [arg for arg in sys.argv[1:] if arg != expected_arg]
    if unexpected_args:
        log("⛔ PROGRESSION_DIAGNOSTIC_REJECTED: diagnostic mode cannot be combined with other command-line modes.")
        return 2

    players = []
    try:
        with open(PLAYER_ID_FILE, "r", newline="", encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle):
                player_id = str(row.get("player_id") or "").strip()
                if player_id:
                    players.append(player_id)
    except Exception as exc:
        log(f"⛔ PROGRESSION_DIAGNOSTIC_REJECTED: could not read configured roster ({type(exc).__name__}).")
        return 2

    if not players or len(players) != len(set(players)):
        log("⛔ PROGRESSION_DIAGNOSTIC_REJECTED: configured roster is empty or contains duplicate Player IDs.")
        return 2

    # The sanitizer retains up to 24 snapshots; allow the read-only survey to
    # continue until the rail stops moving or that explicit safety cap is reached.
    max_scroll_steps = 0 if popup_validation else 23
    snapshot_limit = max_scroll_steps + 1
    _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.clear()
    os.makedirs(RUN_ARTIFACTS_DIR, exist_ok=True)
    account_results = []

    log("=" * 60)
    log("PROGRESSION POPUP DIAGNOSTIC ONLY — READ-ONLY MODE" if popup_validation else "PROGRESSION DIAGNOSTIC ONLY — READ-ONLY MODE")
    log(f"Configured accounts: {len(players)} | Reward claims: DISABLED | Runtime-state writes: DISABLED")
    log("=" * 60)

    for index, player_id in enumerate(players, start=1):
        driver = None
        account = {
            "player_id_last4": player_id[-4:],
            "display_name": None,
            "grenade_balance": None,
            "account_index": index,
            "login_status": "not_attempted",
            "page_status": "not_attempted",
            "snapshot_count": 0,
            "scroll_steps": 0,
            "scroll_stop_reason": None,
            "claimable_control_counts_by_snapshot": [],
            "delivered_control_counts_by_snapshot": [],
        }
        if popup_validation:
            account.update({
                "popup_guard_status": "not_run",
                "popup_guard_reason": None,
                "known_promotional_overlay_detected": False,
                "known_promotional_overlay_dismissed": False,
                "progression_card_rail_visible_after_popup_check": False,
            })
        try:
            log(f"🔎 Progression diagnostic {index}/{len(players)} — account ending {player_id[-4:]}")
            driver = create_driver()
            if not login_to_hub(driver, player_id):
                account["login_status"] = "login_failed"
                account["page_status"] = "not_reached"
                account["scroll_stop_reason"] = "authentication_failed"
                continue

            account["login_status"] = "authenticated"
            account["display_name"] = capture_display_name(driver)
            driver._progression_diagnostic_player_id = player_id
            driver._progression_diagnostic_snapshot_limit = snapshot_limit
            driver._progression_diagnostic_rail_capture = True
            driver.get("https://hub.vertigogames.co/progression-program")
            bypass_cloudflare(driver)
            time.sleep(1.5)
            if not popup_validation:
                account["grenade_balance"] = capture_progression_balance(
                    driver, observed_at=get_ist_time()
                )

            if popup_validation:
                popup_ok, popup_reason = dismiss_known_promotional_upsell_only(
                    driver, timeout=3.0, poll_interval=0.15
                )
                account["popup_guard_status"] = "verified" if popup_ok else "blocked"
                account["popup_guard_reason"] = str(popup_reason)[:300]
                known_promotion_closed = popup_reason == "known_promotion_closed_and_overlay_clear"
                account["known_promotional_overlay_detected"] = known_promotion_closed
                account["known_promotional_overlay_dismissed"] = known_promotion_closed
                if not popup_ok:
                    account["page_status"] = "popup_guard_blocked"
                    account["scroll_stop_reason"] = f"popup_guard_blocked:{popup_reason}"
                    continue

            page_valid = False
            for scan_index in range(snapshot_limit):
                snapshot = _progression_claim_snapshot(driver)
                if not isinstance(snapshot, dict):
                    account["page_status"] = "snapshot_unavailable"
                    account["scroll_stop_reason"] = "snapshot_unavailable"
                    break

                account["snapshot_count"] += 1
                try:
                    account["claimable_control_counts_by_snapshot"].append(
                        max(0, int(snapshot.get("claimable_count", 0) or 0))
                    )
                except (TypeError, ValueError):
                    account["claimable_control_counts_by_snapshot"].append(None)
                try:
                    account["delivered_control_counts_by_snapshot"].append(
                        max(0, int(snapshot.get("delivered_count", 0) or 0))
                    )
                except (TypeError, ValueError):
                    account["delivered_control_counts_by_snapshot"].append(None)

                if not snapshot.get("valid_page"):
                    account["page_status"] = "page_invalid_or_challenged"
                    account["scroll_stop_reason"] = "expected_authenticated_progression_page_not_verified"
                    break

                page_valid = True
                if popup_validation:
                    inspection = snapshot.get("inspection_diagnostics") or {}
                    rails = inspection.get("carousel_containers") or []
                    rail_visible = any(
                        int(rail.get("visible_child_count", 0) or 0) > 0
                        and int(rail.get("captured_card_count", 0) or 0) > 0
                        for rail in rails if isinstance(rail, dict)
                    )
                    account["progression_card_rail_visible_after_popup_check"] = rail_visible
                    if not rail_visible:
                        account["page_status"] = "progression_rail_not_observed"
                        account["scroll_stop_reason"] = "progression_card_rail_not_visible_after_popup_check"
                        break
                    account["page_status"] = "authenticated_progression_page_observed"
                    account["scroll_stop_reason"] = "popup_check_and_card_rail_verified"
                    break
                account["page_status"] = "authenticated_progression_page_observed"
                moved = _scroll_progression_carousel(driver)
                if not moved:
                    account["scroll_stop_reason"] = "no_further_horizontal_movement_observed"
                    break
                account["scroll_steps"] += 1
                if scan_index == snapshot_limit - 1:
                    account["scroll_stop_reason"] = "diagnostic_scroll_safety_cap_reached"
                    break
                time.sleep(0.35)

            if page_valid and not account["scroll_stop_reason"]:
                account["scroll_stop_reason"] = "diagnostic_scan_stopped"
        except Exception as exc:
            account["page_status"] = "diagnostic_error"
            account["scroll_stop_reason"] = type(exc).__name__
            log(f"⚠️ Diagnostic failed for account ending {player_id[-4:]}: {type(exc).__name__}")
        finally:
            account["snapshot_count"] = len(
                _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.get(player_id, [])
            )
            try:
                if driver is not None:
                    driver.quit()
            except Exception:
                pass
            account_results.append(account)

    diagnostic_summary = build_progression_inspection_diagnostic_summary(
        _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER,
        configured_player_count=len(players),
    )
    successful_pages = sum(
        1 for item in account_results
        if item.get("page_status") == "authenticated_progression_page_observed"
    )
    diagnostic_summary.update({
        "run_mode": "PROGRESSION_POPUP_DIAGNOSTIC_ONLY" if popup_validation else "PROGRESSION_DIAGNOSTIC_ONLY",
        "generated_at_ist": get_ist_time().isoformat(),
        "run_scope": "all_configured_accounts",
        "configured_player_count": len(players),
        "authenticated_progression_pages_observed": successful_pages,
        "accounts_with_login_failure": sum(
            1 for item in account_results if item.get("login_status") == "login_failed"
        ),
        "accounts_with_diagnostic_error": sum(
            1 for item in account_results if item.get("page_status") == "diagnostic_error"
        ),
        "popup_guard_accounts_verified": sum(1 for item in account_results if item.get("popup_guard_status") == "verified"),
        "accounts_with_popup_guard_blocker": sum(1 for item in account_results if item.get("popup_guard_status") == "blocked"),
        "known_promotional_overlay_detected_accounts": sum(1 for item in account_results if item.get("known_promotional_overlay_detected")),
        "known_promotional_overlay_dismissed_accounts": sum(1 for item in account_results if item.get("known_promotional_overlay_dismissed")),
        "progression_card_rail_visible_after_popup_check_accounts": sum(1 for item in account_results if item.get("progression_card_rail_visible_after_popup_check")),
        "live_popup_dismissal_established": any(item.get("known_promotional_overlay_dismissed") and item.get("progression_card_rail_visible_after_popup_check") for item in account_results),
        "claim_actions_permitted": False,
        "claim_clicks_dispatched": 0,
        "claim_history_modified": False,
        "progression_queue_modified": False,
        "runtime_state_loaded": False,
        "runtime_state_persisted": False,
        "completeness_established": False,
        "delivery_status_established": False,
        "account_results": account_results,
        "interpretation": (
            "This is a read-only DOM survey. Visible card/status hints and scroll observations "
            "are diagnostic evidence only; they do not prove complete inventory coverage, "
            "milestone delivery, Locked state, or a resolved Progression inspection."
        ),
    })
    if not popup_validation:
        monthly_report = build_progression_monthly_verification_report(
            diagnostic_summary,
            roster_player_ids=players,
            report_date=get_ist_time().date(),
        )
        monthly_report_path = os.path.join(
            RUN_ARTIFACTS_DIR, "progression_monthly_verification_report.json"
        )
        with open(monthly_report_path, "w", encoding="utf-8") as handle:
            json.dump(monthly_report, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        log(f"📦 Read-only Progression monthly report saved: {monthly_report_path}")

    output_name = "progression_popup_diagnostic_summary.json" if popup_validation else "progression_diagnostic_summary.json"
    output_path = os.path.join(RUN_ARTIFACTS_DIR, output_name)
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(diagnostic_summary, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    log(f"📦 Read-only Progression diagnostic artifact saved: {output_path}")
    log(
        ("PROGRESSION_POPUP_DIAGNOSTIC_RESULT=" if popup_validation else "PROGRESSION_DIAGNOSTIC_RESULT=")
        + ("COMPLETED" if successful_pages == len(players) else "COMPLETED_WITH_ATTENTION")
    )
    log("No reward claim function, claim-history update, queue update, or runtime-state save was executed.")
    return 1 if popup_validation and successful_pages != len(players) else 0



def advance_mail1_reporting_state(reporting_meta, report_stream_delivery):
    """Advance the Manual Claims baseline only after morning Primary Mail 1 succeeds."""
    if not isinstance(reporting_meta, dict) or not isinstance(report_stream_delivery, dict):
        return False
    classification = report_stream_delivery.get("report_run_classification")
    classification = classification if isinstance(classification, dict) else {}
    if (
        report_stream_delivery.get("command_centre_sent") is True
        and classification.get("morning_primary") is True
    ):
        snapshot = report_stream_delivery.get("reporting_state")
        if isinstance(snapshot, dict):
            reporting_meta["mail1_reporting_state"] = build_mail1_manual_comparison_snapshot(snapshot)
            return True
    return False


def main():
    # These paths are read-only with respect to rewards and are deliberately exempt.
    if "--diagnose-login" in sys.argv[1:]:
        return run_login_diagnostic()
    if "--test-login-only" in sys.argv[1:]:
        return run_login_only_test()
    if "--progression-popup-diagnostic-only" in sys.argv[1:]:
        return run_progression_diagnostic_only(popup_validation=True)
    if "--progression-diagnostic-only" in sys.argv[1:]:
        return run_progression_diagnostic_only()

    # Central fail-closed guard protects every claim-capable invocation, including
    # workflow_dispatch full runs, one-player real-claim tests, scheduled jobs, and recovery.
    if not enforce_claim_reset_guard():
        return 2

    if "--test-claims-one-player" in sys.argv[1:]:
        return run_claim_test_one_player()
    _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER.clear()
    job_start = get_ist_time()
    log("=" * 60)
    log(f"CS HUB AUTO-CLAIMER {VERSION}")
    log("=" * 60)

    run_label, run_index = determine_run_context()
    if PROGRESSION_QUEUE_ONLY and not RECOVERY_ONLY_FAILED:
        run_label, run_index = PROGRESSION_RECOVERY_SLOT, 0
    if MANUAL_PROGRESSION_RECOVERY and (
        not PROGRESSION_QUEUE_ONLY
        or RECOVERY_ONLY_FAILED
        or PROGRESSION_RECOVERY_SLOT != "Manual Run"
        or not MANUAL_PROGRESSION_PLAYER_ID
        or not PROGRESSION_SOURCE_RUN_ID.isdigit()
    ):
        log("⛔ MANUAL_PROGRESSION_RECOVERY_REJECTED: incomplete or conflicting one-account recovery scope; no browser started.")
        return 2
    if MANUAL_PROGRESSION_PLAYER_ID and not MANUAL_PROGRESSION_RECOVERY:
        log("⛔ MANUAL_PROGRESSION_RECOVERY_REJECTED: Player ID supplied without explicit manual recovery mode; no browser started.")
        return 2
    if os.getenv("GITHUB_EVENT_NAME") == "schedule" and run_label == "Unknown Scheduled Run":
        log(f"⛔ UNKNOWN_SCHEDULE_BLOCKED: unrecognized SCHEDULE_CRON={os.getenv('SCHEDULE_CRON', '')!r}; refusing claim execution.")
        return 2
    if run_label == "Unknown External Promotional Backup":
        log(f"⛔ UNKNOWN_EXTERNAL_PROMOTIONAL_BACKUP_BLOCKED: invalid slot {os.getenv('EXTERNAL_PROMOTIONAL_SLOT', '')!r}; refusing claim execution.")
        return 2
    ist_now = get_ist_time()
    log(f"📋 Run Context: {run_label}  |  {ist_now.strftime('%d-%b %H:%M IST')}")

    meta = load_bot_meta()
    if not RECOVERY_ONLY_FAILED and not PROGRESSION_QUEUE_ONLY and should_skip_duplicate_scheduled_retry(meta):
        log("⏭️ SCHEDULE_RETRY_SKIPPED=recent_run_completed")
        log("An earlier scheduled claim cycle completed recently; suppressing a duplicate fallback.")
        return 0

    players = []
    try:
        with open(PLAYER_ID_FILE, 'r') as f:
            for row in csv.DictReader(f):
                pid = row.get("player_id", "").strip()
                if pid:
                    hl = row.get("has_loyalty", "").strip().lower() in ("true", "yes", "1")
                    players.append((pid, hl))
    except Exception as e:
        log(f"❌ Failed to read {PLAYER_ID_FILE}: {type(e).__name__}: {str(e)[:180]}")
        return 1

    if not players:
        log(f"❌ {PLAYER_ID_FILE} contains no non-empty player_id entries; refusing a misleading empty run.")
        return 1
    player_ids = [pid for pid, _ in players]
    configured_player_count = len(player_ids)
    if len(player_ids) != len(set(player_ids)):
        log(f"❌ {PLAYER_ID_FILE} contains duplicate player IDs; refusing to process duplicate accounts.")
        return 1
    # Preserve the authoritative full roster before any one-account or subset
    # recovery narrows the active processing list.
    configured_roster = [
        {"player_id": pid, "has_loyalty": bool(has_loyalty)}
        for pid, has_loyalty in players
    ]

    if PROGRESSION_QUEUE_ONLY and not is_valid_progression_queue_dispatch(
        event_name=os.getenv("GITHUB_EVENT_NAME", ""),
        source_run_id=PROGRESSION_SOURCE_RUN_ID,
        recovery_slot=PROGRESSION_RECOVERY_SLOT,
        manual_progression_recovery=MANUAL_PROGRESSION_RECOVERY,
        manual_progression_player_id=MANUAL_PROGRESSION_PLAYER_ID,
        daily_only_recovery=DAILY_ONLY_RECOVERY,
        manual_daily_recovery=MANUAL_DAILY_RECOVERY,
        manual_daily_player_id=MANUAL_DAILY_RECOVERY_PLAYER_ID,
    ):
        log(
            "❌ Progression queue-only recovery requires either a source-bound "
            "repository_dispatch or the validated exact-player Manual Run "
            "workflow_dispatch; Daily modes and conflicting dispatch inputs are rejected."
        )
        return 2

    manual_daily_targets = {}
    if MANUAL_DAILY_RECOVERY:
        if not DAILY_ONLY_RECOVERY or RECOVERY_ONLY_FAILED or PROGRESSION_QUEUE_ONLY:
            log("❌ Manual Daily recovery requires the dedicated Daily-only mode and cannot be combined with general recovery.")
            return 2
        if not MANUAL_DAILY_RECOVERY_PLAYER_ID:
            log("❌ Manual Daily recovery requires one exact Player ID.")
            return 2
        manual_daily_targets = manual_daily_recovery_targets(
            meta,
            player_ids,
            reset_date=_current_reset_date(),
            player_id=MANUAL_DAILY_RECOVERY_PLAYER_ID,
        )
        if len(manual_daily_targets) != 1 or MANUAL_DAILY_RECOVERY_PLAYER_ID not in manual_daily_targets:
            log("❌ Manual Daily recovery rejected: the requested Player ID is not a current-reset, pending, Daily-only recovery candidate.")
            return 2
        selected_pid = MANUAL_DAILY_RECOVERY_PLAYER_ID
        players = [(pid, loyalty) for pid, loyalty in players if pid == selected_pid]
        if len(players) != 1 or players[0][0] != selected_pid:
            log("❌ Manual Daily recovery failed exact one-account roster selection; no browser started.")
            return 2
        log(f"🎯 Manual Daily recovery validated for exactly one account: {selected_pid}.")
    elif MANUAL_DAILY_RECOVERY_PLAYER_ID:
        log("❌ A manual Daily Player ID was supplied without enabling manual Daily recovery; refusing execution.")
        return 2

    recovery_targets_by_player = {}
    retry_set = set()
    if RECOVERY_ONLY_FAILED:
        prior = meta.get("last_run") or {}
        allowed_source_labels = {
            "Primary Run", "Manual Run",
            "Afternoon Full Run #1", "Evening Full Run #2", "Afternoon Full Run #2",
            "Promotional Check #1", "Promotional Check #2", "Promotional Check #3", "Promotional Check #4",
            "Backup Run #1", "Backup Run #2", "Backup Run #3", "Backup Run #4",
        }
        if prior.get("run_label") not in allowed_source_labels:
            log("⏭️ Recovery skipped: latest saved run is not an eligible full-roster run.")
            return 0
        try:
            prior_end = datetime.fromisoformat(str(prior.get("timestamp")))
            if prior_end.tzinfo is not None:
                from datetime import timezone
                prior_end = prior_end.astimezone(timezone(timedelta(hours=5, minutes=30))).replace(tzinfo=None)
            prior_duration = max(0, int(prior.get("duration_seconds", 0) or 0))
            prior_start = prior_end - timedelta(seconds=prior_duration)
            now_ist = get_ist_time()
            reset = now_ist.replace(hour=5, minute=30, second=0, microsecond=0)
            if now_ist < reset:
                reset -= timedelta(days=1)
            age = (now_ist - prior_end).total_seconds()
            if prior_start < reset or age < 0 or age > 4 * 3600:
                log("⏭️ Recovery skipped: source cycle is stale or started before today's 05:30 IST reset.")
                return 0
        except Exception as exc:
            log(f"⏭️ Recovery skipped: could not validate the source run ({type(exc).__name__}).")
            return 0

        retry_ids = full_claim_retry_ids(prior)
        if not retry_ids and not PROGRESSION_QUEUE_ONLY:
            log("⏭️ Recovery skipped: full-claim scope, unique candidate count, or run-mode metadata failed validation.")
            return 0
        if retry_ids:
            roster_ids = set(player_ids)
            unknown = [pid for pid in retry_ids if pid not in roster_ids]
            if unknown:
                log(f"❌ Recovery aborted: {len(unknown)} retry IDs are not present in players.csv.")
                return 1
        retry_set = set(retry_ids)
        if not PROGRESSION_QUEUE_ONLY:
            players = [(pid, loyalty) for pid, loyalty in players if pid in retry_set]
        raw_targets = prior.get("retry_targets_by_player")
        recovery_targets_by_player = raw_targets if isinstance(raw_targets, dict) else {}
        log(f"🔁 Recovery mode: {len(retry_set)} unresolved ID(s) validated using saved reward targets only.")

    progression_queue_ids = set()
    if PROGRESSION_QUEUE_ONLY:
        progression_queue_ids = set(eligible_progression_inspection_ids(
            meta,
            player_ids,
            reset_date=_current_reset_date(),
            slot_label=PROGRESSION_RECOVERY_SLOT,
            source_run_id=PROGRESSION_SOURCE_RUN_ID,
        ))
        if MANUAL_PROGRESSION_RECOVERY:
            if MANUAL_PROGRESSION_PLAYER_ID not in progression_queue_ids:
                log("⛔ Manual Progression target changed or is no longer eligible after acquiring the shared claim lock; no browser started.")
                return 2
            progression_queue_ids = {MANUAL_PROGRESSION_PLAYER_ID}
        selected_ids = retry_set | progression_queue_ids
        if not selected_ids:
            log("⏭️ Combined immediate recovery skipped: no failed-ID targets or source-matched Progression queue entries remain after the concurrency lock.")
            return 0
        players = [(pid, loyalty) for pid, loyalty in players if pid in selected_ids]
        if len(players) != len(selected_ids):
            log("❌ Immediate recovery selection did not match the validated production roster; no browser started.")
            return 2
        log(
            f"🎯 Progression recovery selection: {len(retry_set)} failed-ID account(s) "
            f"plus {len(progression_queue_ids)} Progression queue account(s); duplicate accounts are processed once."
        )
        if MANUAL_PROGRESSION_RECOVERY and len(players) != 1:
            log("⛔ Manual Progression recovery did not resolve to exactly one roster account; no browser started.")
            return 2

    log(f"👥 Loaded {len(players)} players "
        f"({sum(1 for _, h in players if h)} with loyalty)")

    results = []
    is_promotional_backup = _is_legacy_promotional_backup_run(
        run_label, recovery_only_failed=RECOVERY_ONLY_FAILED
    )
    if DAILY_ONLY_RECOVERY and not is_promotional_backup and not MANUAL_DAILY_RECOVERY:
        log("⛔ Daily-only recovery is restricted to a promotional backup slot or the exact manual Daily target; refusing broader execution.")
        return 2
    daily_pending_targets = {}
    daily_recovery_eligible_ids = set()
    if DAILY_ONLY_RECOVERY and (is_promotional_backup or MANUAL_DAILY_RECOVERY):
        if MANUAL_DAILY_RECOVERY:
            # Re-read persisted state after the workflow concurrency lock was acquired.
            # Only this exact Player ID can enter the browser loop.
            daily_pending_targets = manual_daily_recovery_targets(
                meta,
                player_ids,
                reset_date=_current_reset_date(),
                player_id=MANUAL_DAILY_RECOVERY_PLAYER_ID,
            )
            if len(daily_pending_targets) != 1 or MANUAL_DAILY_RECOVERY_PLAYER_ID not in daily_pending_targets:
                log("⛔ Manual Daily recovery target changed or is no longer pending; no browser started.")
                return 2
            daily_recovery_eligible_ids = set(daily_pending_targets)
            log(f"🎯 Manual Daily-only recovery: exactly one validated target ({MANUAL_DAILY_RECOVERY_PLAYER_ID}); scheduled-slot counters will not be changed.")
        else:
            daily_pending_targets = daily_only_pending_targets(
                meta, player_ids, reset_date=_current_reset_date()
            )
            daily_recovery_eligible_ids = set(eligible_daily_recovery_ids(
                meta, player_ids, reset_date=_current_reset_date(), slot_label=run_label
            ))
            log(
                f"🎯 Daily-only backup recovery: {len(daily_pending_targets)} pending Daily account(s); "
                f"{len(daily_recovery_eligible_ids)} eligible for this slot ({run_label})."
            )

    for pid, has_loyalty in players:
        new_id = is_new_id(pid, meta)
        queued_progression = None
        progression_attempt = None
        progression_slot_blocked = False

        if RECOVERY_ONLY_FAILED:
            # Failed-ID and deferred Progression work are separate scopes. An
            # account in both sets runs the exact saved-target recovery first,
            # then one isolated Progression-only session. A PP-only account must
            # never be sent through the failed-target recovery path.
            queued_progression = get_pending_progression_inspection(meta, pid)
            if pid in retry_set:
                targets = recovery_targets_by_player.get(pid)
                r, coverage_rechecked = recover_player_from_saved_targets(
                    pid, has_loyalty, new_id, run_label, targets,
                    progression_inspection_blocked=bool(queued_progression),
                )
                if coverage_rechecked:
                    _record_full_claim_coverage(meta, pid, r, run_label)
            else:
                r = {
                    "pid": pid,
                    "display_name": None,
                    "preexisting_portal_claims": [],
                    "is_new": new_id,
                    "has_loyalty": has_loyalty,
                    "processing_mode": "progression_queue_only",
                    "daily": 0, "store": 0, "store_temp": 0, "store_possible": 0,
                    "store_temp_possible": 0, "loyalty": 0, "progression": 0,
                    "daily_skipped": True,
                    "store_skipped": [True, True, True],
                    "loyalty_skipped": True,
                    "daily_unconfirmed": False,
                    "store_unconfirmed_indices": [],
                    "daily_portal_status": "not_checked",
                    "store_portal_status": ["not_checked", "not_checked", "not_checked"],
                    "progression_checked": False,
                    "progression_unconfirmed": False,
                    "progression_unconfirmed_card_signature": None,
                    "progression_deferred": True,
                    "progression_deferred_reason": "Queued Progression inspection is pending immediate recovery.",
                    "progression_claim_attempted": False,
                    "progression_reinspection_attempted": False,
                    "event_rewards": [],
                    "event_reward_claims": 0,
                    "event_rewards_retry_required": False,
                    "standard_rewards_checked": False,
                    "duration_s": 0,
                    "possible": 0,
                    "status": "Success",
                    "fail_reason": None,
                }

            if PROGRESSION_QUEUE_ONLY and pid in progression_queue_ids:
                progression_attempt = (
                    _mark_queued_progression_inspection_attempt(
                        meta, pid, PROGRESSION_RECOVERY_SLOT
                    )
                    if queued_progression else None
                )
                progression_slot_blocked = bool(queued_progression and not progression_attempt)
                if progression_attempt:
                    pp_result = process_player_progression_only(
                        pid, has_loyalty, new_id, progression_attempt,
                        PROGRESSION_RECOVERY_SLOT,
                    )
                    previous_progression = int(r.get("progression", 0) or 0)
                    for key in (
                        "progression_checked",
                        "progression_unconfirmed",
                        "progression_unconfirmed_card_signature",
                        "progression_deferred",
                        "progression_deferred_reason",
                        "progression_claim_attempted",
                        "progression_reinspection_attempted",
                        "progression_inspection_complete",
                    ):
                        r[key] = pp_result.get(key)
                    r["progression"] = previous_progression + int(pp_result.get("progression", 0) or 0)
                    if not r.get("display_name") and pp_result.get("display_name"):
                        r["display_name"] = pp_result["display_name"]
                        r["display_name_captured_at_ist"] = pp_result.get("display_name_captured_at_ist")
                    r["duration_s"] = int(r.get("duration_s", 0) or 0) + int(pp_result.get("duration_s", 0) or 0)
                    r["progression_recovery"] = {
                        "attempted": True,
                        "status": pp_result.get("status"),
                        "reason": pp_result.get("fail_reason"),
                        "slot": PROGRESSION_RECOVERY_SLOT,
                    }
                    if pp_result.get("progression_deferred") or pp_result.get("progression_unconfirmed"):
                        if r.get("status") not in ("Login Failed", "Error", "Failed"):
                            r["status"] = "Partial"
                        if pp_result.get("fail_reason"):
                            r["fail_reason"] = pp_result["fail_reason"]
                    elif pid not in retry_set:
                        r["status"] = pp_result.get("status") or "Success"
                        r["fail_reason"] = pp_result.get("fail_reason")
                else:
                    log(f"⏭️ {pid}: Progression recovery slot was already consumed or capped; preserving the existing queue entry.")
        elif PROGRESSION_QUEUE_ONLY:
            queued_progression = get_pending_progression_inspection(meta, pid)
            progression_attempt = (
                _mark_queued_progression_inspection_attempt(
                    meta, pid, PROGRESSION_RECOVERY_SLOT
                )
                if queued_progression else None
            )
            progression_slot_blocked = bool(queued_progression and not progression_attempt)
            if progression_attempt:
                r = process_player_progression_only(
                    pid, has_loyalty, new_id, progression_attempt,
                    PROGRESSION_RECOVERY_SLOT,
                )
            else:
                r = {
                    "pid": pid,
                    "display_name": None,
                    "is_new": new_id,
                    "has_loyalty": has_loyalty,
                    "processing_mode": "progression_queue_only",
                    "daily": 0, "store": 0, "store_temp": 0, "loyalty": 0,
                    "progression": 0,
                    "progression_checked": False,
                    "progression_unconfirmed": bool(queued_progression and queued_progression.get("requires_exact_target")),
                    "progression_unconfirmed_card_signature": (
                        queued_progression.get("target_card_signature") if queued_progression else None
                    ),
                    "progression_deferred": bool(queued_progression),
                    "progression_deferred_reason": f"{PROGRESSION_RECOVERY_SLOT} slot was unavailable; no browser session or claim click was started.",
                    "progression_claim_attempted": False,
                    "progression_reinspection_attempted": False,
                    "event_rewards": [],
                    "event_reward_claims": 0,
                    "daily_skipped": True,
                    "store_skipped": [True, True, True],
                    "loyalty_skipped": True,
                    "daily_unconfirmed": False,
                    "store_unconfirmed_indices": [],
                    "daily_portal_status": "not_checked",
                    "store_portal_status": ["not_checked", "not_checked", "not_checked"],
                    "duration_s": 0,
                    "possible": 0,
                    "status": "Partial",
                    "fail_reason": "Progression queue slot was unavailable; no browser session or claim click was started.",
                    "retry_required": True,
                    "processing_mode": "progression_queue_only",
                }
        elif DAILY_ONLY_RECOVERY and pid in daily_pending_targets:
            # Do not send this account through process_player(): the scheduled
            # safety-net is restricted to the exact saved Daily target only.
            targets = daily_pending_targets[pid]
            slot_available = (
                MANUAL_DAILY_RECOVERY
                or (
                    pid in daily_recovery_eligible_ids
                    and _mark_daily_recovery_slot_attempt(meta, pid, run_label)
                )
            )
            if pid in daily_recovery_eligible_ids and slot_available:
                daily_target_only = {
                    "login_retry": False,
                    "processing_error": False,
                    "daily_unconfirmed": True,
                    "store_unconfirmed_indices": [],
                    "progression_unconfirmed": False,
                    "progression_card_signature": None,
                    "event_retry_required": False,
                    "event_thresholds_by_program": {},
                    "event_rewards": [],
                }
                recovery_origin = "manual request" if MANUAL_DAILY_RECOVERY else run_label
                log(f"🎯 {pid}: executing bounded Daily-only recovery for {recovery_origin}; other reward categories are excluded.")
                r, coverage_rechecked = recover_player_from_saved_targets(
                    pid, has_loyalty, new_id, run_label, daily_target_only
                )
                # The saved-target result constructor represents a general
                # standard-reward audit. This branch touched Daily only, so it
                # must never mark Gold/Cash/Luckyloon as audited for this reset.
                r["standard_rewards_checked"] = False
                r["daily_only_recovery"] = True
                r["daily_recovery_attempted"] = True
                if coverage_rechecked:
                    _record_full_claim_coverage(meta, pid, r, run_label)
            else:
                defer_reason = (
                    "Manual Daily recovery target was no longer eligible at execution; no reward click attempted."
                    if MANUAL_DAILY_RECOVERY
                    else "Daily-only recovery was not attempted: this backup slot was already used or the four-slot per-reset limit was reached."
                )
                r = _deferred_daily_recovery_result(
                    pid,
                    targets,
                    defer_reason,
                )
                r["daily_recovery_attempted"] = False
                log(f"⏭️ {pid}: Daily-only recovery deferred; slot already used or per-reset retry limit reached.")
        elif DAILY_ONLY_RECOVERY:
            # Other roster members in a Daily-only promotional backup remain
            # promotional-only. Do not service their Progression queue or fall
            # through to the normal full-claim path.
            r = process_player_promotions_only(pid, new_id, run_label)
        elif is_promotional_backup:
            queued_progression = get_pending_progression_inspection(meta, pid)
            progression_attempt = (
                _mark_queued_progression_inspection_attempt(meta, pid, run_label)
                if queued_progression else None
            )
            progression_slot_blocked = bool(queued_progression and not progression_attempt)

            if has_complete_full_claim_coverage(pid, meta):
                if needs_standard_backup_audit(pid, meta):
                    r = process_player_backup_reconciliation(
                        pid, new_id, run_label,
                        progression_reinspection=progression_attempt,
                        progression_inspection_blocked=progression_slot_blocked,
                    )
                    if _full_claim_recovery_candidate(r):
                        # A queued Progression attempt is capped at one attempt per slot.
                        # If it remains unconfirmed, allow immediate recovery for unrelated
                        # categories only; preserve the Progression target for the next slot.
                        if r.get("progression_reinspection_attempted"):
                            if _non_progression_recovery_candidate(r):
                                progression_state = {
                                    key: r.get(key)
                                    for key in (
                                        "progression", "progression_checked", "progression_unconfirmed",
                                        "progression_unconfirmed_card_signature", "progression_deferred",
                                        "progression_deferred_reason", "progression_claim_attempted",
                                        "progression_reinspection_attempted", "progression_inspection_complete",
                                    )
                                }
                                recovery_input = dict(r)
                                recovery_input["progression_unconfirmed"] = False
                                recovery_input["progression_unconfirmed_card_signature"] = None
                                r = immediate_recover_player_claims(
                                    pid, has_loyalty, new_id, run_label, recovery_input,
                                    progression_reinspection=None,
                                    progression_inspection_blocked=True,
                                )
                                r.update(progression_state)
                        else:
                            r = immediate_recover_player_claims(
                                pid, has_loyalty, new_id, run_label, r,
                                progression_reinspection=progression_attempt,
                                progression_inspection_blocked=progression_slot_blocked,
                            )
                    if _full_claim_recovery_candidate(r) or r.get("standard_rewards_checked"):
                        coverage_result = dict(r)
                        if r.get("progression_reinspection_attempted") or r.get("progression_deferred"):
                            coverage_result["progression_unconfirmed"] = False
                        _record_full_claim_coverage(meta, pid, coverage_result, run_label)
                else:
                    # Promotional-only checks remain promotional-only for normal accounts.
                    # Queued Progression inspections are the sole scoped exception.
                    r = process_player_promotions_only(
                        pid, new_id, run_label,
                        progression_reinspection=progression_attempt,
                    )
            else:
                # An account with pending full-claim coverage keeps the full account
                # pass, but a queued Progression item takes precedence over generic
                # Progression discovery and remains isolated from broad retries.
                if queued_progression:
                    log(f"🎯 {pid}: servicing queued Progression inspection alongside the normal full-claim backup path.")
                r = process_player(
                    pid, has_loyalty, new_id, run_label,
                    progression_reinspection=progression_attempt,
                    progression_inspection_blocked=progression_slot_blocked,
                )
                if _full_claim_recovery_candidate(r):
                    if r.get("progression_reinspection_attempted"):
                        if _non_progression_recovery_candidate(r):
                            progression_state = {
                                key: r.get(key)
                                for key in (
                                    "progression", "progression_checked", "progression_unconfirmed",
                                    "progression_unconfirmed_card_signature", "progression_deferred",
                                    "progression_deferred_reason", "progression_claim_attempted",
                                    "progression_reinspection_attempted",
                                )
                            }
                            recovery_input = dict(r)
                            recovery_input["progression_unconfirmed"] = False
                            recovery_input["progression_unconfirmed_card_signature"] = None
                            r = immediate_recover_player_claims(
                                pid, has_loyalty, new_id, run_label, recovery_input,
                                progression_reinspection=None,
                                progression_inspection_blocked=True,
                            )
                            r.update(progression_state)
                    else:
                        r = immediate_recover_player_claims(
                            pid, has_loyalty, new_id, run_label, r,
                            progression_reinspection=progression_attempt,
                            progression_inspection_blocked=progression_slot_blocked,
                        )
                coverage_result = dict(r)
                if r.get("progression_reinspection_attempted") or r.get("progression_deferred"):
                    coverage_result["progression_unconfirmed"] = False
                _record_full_claim_coverage(meta, pid, coverage_result, run_label)

        else:
            queued_progression = get_pending_progression_inspection(meta, pid)
            progression_attempt = (
                _mark_queued_progression_inspection_attempt(meta, pid, run_label)
                if queued_progression else None
            )
            progression_slot_blocked = bool(queued_progression and not progression_attempt)
            r = process_player(
                pid, has_loyalty, new_id, run_label,
                progression_reinspection=progression_attempt,
                progression_inspection_blocked=progression_slot_blocked,
            )
            if _full_claim_recovery_candidate(r):
                if r.get("progression_reinspection_attempted"):
                    if _non_progression_recovery_candidate(r):
                        progression_state = {
                            key: r.get(key)
                            for key in (
                                "progression", "progression_checked", "progression_unconfirmed",
                                "progression_unconfirmed_card_signature", "progression_deferred",
                                "progression_deferred_reason", "progression_claim_attempted",
                                "progression_reinspection_attempted",
                            )
                        }
                        recovery_input = dict(r)
                        recovery_input["progression_unconfirmed"] = False
                        recovery_input["progression_unconfirmed_card_signature"] = None
                        r = immediate_recover_player_claims(
                            pid, has_loyalty, new_id, run_label, recovery_input,
                            progression_reinspection=None,
                            progression_inspection_blocked=True,
                        )
                        r.update(progression_state)
                else:
                    r = immediate_recover_player_claims(
                        pid, has_loyalty, new_id, run_label, r,
                        progression_reinspection=progression_attempt,
                        progression_inspection_blocked=progression_slot_blocked,
                    )
            coverage_result = dict(r)
            if r.get("progression_reinspection_attempted") or r.get("progression_deferred"):
                coverage_result["progression_unconfirmed"] = False
            _record_full_claim_coverage(meta, pid, coverage_result, run_label)

        if progression_slot_blocked and queued_progression:
            # Preserve exact-target claim ambiguity when a slot/cap prevents a
            # second inspection. This applies to Primary/Manual as well as promo
            # backups, and must not downgrade a claim_unconfirmed queue entry.
            r["progression_checked"] = False
            r["progression_deferred"] = True
            r["progression_unconfirmed"] = bool(queued_progression.get("requires_exact_target"))
            r["progression_unconfirmed_card_signature"] = (
                queued_progression.get("target_card_signature")
            )
            r["progression_deferred_reason"] = (
                "Deferred Progression inspection remains queued; this run label "
                "was already attempted or the per-reset attempt cap was reached. "
                "No new claim click was attempted."
            )
            r["progression_claim_attempted"] = False
            r["progression_reinspection_attempted"] = False

        # Daily-only recovery and post-run recovery are deliberately not queue
        # servicing modes. Keep any outstanding inspection visible and pending.
        pending_progression = get_pending_progression_inspection(meta, pid)
        if (
            pending_progression
            and not r.get("progression_reinspection_attempted")
            and not r.get("progression_deferred")
        ):
            r = _preserve_queued_progression_state(
                meta, pid, r,
                "Queued Progression inspection was not performed by this run mode; "
                "it remains pending for an eligible full/backup run.",
            )
        _record_queued_progression_inspection_result(meta, pid, r, run_label)
        if not PROGRESSION_QUEUE_ONLY or RECOVERY_ONLY_FAILED:
            mark_id_seen(pid, meta)
        results.append(r)
        time.sleep(0.5)

    # Metrics
    job_end = get_ist_time()
    if PROGRESSION_QUEUE_ONLY:
        legacy_followup_seed = {"unmatched_suffixes": [], "seeded_count": 0}
        followup_summary = update_promotion_followups(meta, [], run_label, now=job_end)
        followup_summary["legacy_seeded_count"] = 0
    else:
        legacy_followup_seed = seed_legacy_popup_followups(meta, results, now=job_end)
        if legacy_followup_seed.get("unmatched_suffixes"):
            log("⚠️ Legacy promotion follow-up bootstrap deferred; suffixes not matched uniquely: " + ", ".join(legacy_followup_seed["unmatched_suffixes"]))
        followup_results = filter_followup_results(results, meta, _promotion_detail_worthy)
        followup_summary = update_promotion_followups(meta, followup_results, run_label, now=job_end)
        followup_summary["legacy_seeded_count"] = legacy_followup_seed["seeded_count"]
    for player_result in results:
        player_id = str(player_result.get("pid") or "").strip()
        player_name = str(player_result.get("display_name") or "").strip()
        if player_id and player_name:
            record_player_display_name(
                meta,
                player_id,
                player_name,
                observed_at=player_result.get("display_name_captured_at_ist") or job_end,
            )
    dur_s   = int((job_end - job_start).total_seconds())
    td       = sum(r["daily"] for r in results)
    ts_daily = sum(r["store"] for r in results)
    ts_temp  = sum(r.get("store_temp", 0) for r in results)
    ts       = ts_daily + ts_temp
    tp       = sum(r["progression"] for r in results)
    tl       = sum(r.get("loyalty", 0) for r in results)
    event_reward_claims = sum(event_claim_count(r.get("event_rewards")) for r in results)
    tall     = td + ts + tp + tl + event_reward_claims
    eff = _full_claim_efficiency(results)
    efficiency_reason = _full_claim_efficiency_reason(results)
    eff_log = (
        f"{eff:.1f}%" if eff is not None
        else "N/A (no eligible claims; unresolved follow-up)"
        if efficiency_reason == "no_eligible_claims_unresolved"
        else "N/A (no eligible claims)"
        if efficiency_reason == "no_eligible_claims"
        else ("N/A (Progression-only)" if PROGRESSION_QUEUE_ONLY else "N/A (promotional-only)")
    )

    timed   = [(r["pid"], r.get("duration_s", 0)) for r in results if not r.get("skipped_all")]
    avg_t   = round(sum(t for _, t in timed) / len(timed), 1) if timed else 0
    slowest = max(timed, key=lambda x: x[1]) if timed else None

    log(f"\n{'='*60}")
    log(f"Run complete: {tall} claimed | {eff_log} efficiency | {dur_s}s total")
    run_counts = _summary_counts(results)
    log(f"  Daily:{td}  Store Daily:{ts_daily}  Promotions:{ts_temp}  Prog:{tp}  Loyalty:{tl}  Event Rewards:{event_reward_claims}")
    log(f"  Accounts:{len(results)} ({run_counts['full_claim_accounts']} full / {run_counts.get('backup_reconciliation_accounts', 0)} backup-reconciliation / {run_counts['promotional_only_accounts']} promo-only) | Standard cooldowns:{run_counts['standard_rewards_on_cooldown']} | Distinct promo types:{run_counts['distinct_promotional_offer_types']} | Promo claims:{run_counts['promotional_claims_made']} | Partial:{run_counts['partial_results']} | Failures:{run_counts['actual_failures']} | Unconfirmed claims:{run_counts['unconfirmed_claims']} | Promo scan failures:{run_counts['promotion_detection_failures']}")
    log(f"{'='*60}")

    # Subset recovery attempts must not recalculate the roster-wide daily streak.
    if not RECOVERY_ONLY_FAILED and not DAILY_ONLY_RECOVERY and not PROGRESSION_QUEUE_ONLY:
        all_ok = compute_all_ok_today(players)
        if all_ok:
            log("✅ All daily+store claimed today — streak eligible")
        update_streak_day_level(meta, all_ok)
    else:
        log("ℹ️ Recovery subset: daily streak left unchanged.")

    prev_run = meta.get("last_run")
    hard_failed_ids = [r.get("pid") for r in results
                       if r.get("status") in ("Login Failed", "Error", "Failed") and r.get("pid")]
    retryable_ids = [
        result["pid"] for result in results
        if result.get("pid") and _full_claim_recovery_candidate(result)
    ]
    retry_targets_by_player = {
        result["pid"]: _recovery_targets_from_result(result)
        for result in results
        if result.get("pid") and _full_claim_recovery_candidate(result)
    }
    counts = _summary_counts(results)

    run_record = {
        "run_id":               str(os.getenv("GITHUB_RUN_ID") or ""),
        "run_attempt":          str(os.getenv("GITHUB_RUN_ATTEMPT") or "1"),
        "timestamp":           job_end.isoformat(),
        "run_label":           run_label,
        "daily_only_recovery": DAILY_ONLY_RECOVERY,
        "daily_recovery_mode": (
            "manual" if MANUAL_DAILY_RECOVERY
            else ("scheduled_backup" if DAILY_ONLY_RECOVERY else None)
        ),
        "daily_recovery_slot": run_label if DAILY_ONLY_RECOVERY and not MANUAL_DAILY_RECOVERY else None,
        "manual_daily_recovery_player_id": MANUAL_DAILY_RECOVERY_PLAYER_ID if MANUAL_DAILY_RECOVERY else None,
        "failed_player_ids":   hard_failed_ids,
        "failed_player_count": len(hard_failed_ids),
        "retry_candidate_scope": "full_claim_only",
        "retry_player_ids":    list(dict.fromkeys(retryable_ids)),
        "retry_player_count":  len(set(retryable_ids)),
        "retry_targets_by_player": retry_targets_by_player,
        "total_claimed":       tall,
        "efficiency":          eff,
        "efficiency_scope":     "full_claim_accounts_only" if eff is not None else ("not_applicable_progression_only" if PROGRESSION_QUEUE_ONLY else "not_applicable_promotional_only"),
        "duration_seconds":    dur_s,
        "per_type":            {"daily": td, "store": ts, "store_daily": ts_daily,
                                 "store_temp": run_counts.get("promotional_claims_made", 0),
                                 "promotions": run_counts.get("promotional_claims_made", 0),
                                 "progression": tp, "loyalty": tl,
                                 "event_rewards": event_reward_claims},
        "slowest_player":      slowest[0] if slowest else None,
        "avg_time_per_player": avg_t,
        "accounts_processed": counts["accounts_processed"],
        "claims_made": counts["claims_made"],
        "unavailable_rewards": counts["unavailable_rewards"],
        "standard_rewards_on_cooldown": counts["standard_rewards_on_cooldown"],
        "promotional_unavailable_observations": counts["promotional_unavailable_observations"],
        "distinct_promotional_offer_types": counts["distinct_promotional_offer_types"],
        "promotional_claims_made": counts["promotional_claims_made"],
        "actionable_promotion_results": counts["actionable_promotion_results"],
        "partial_results": counts["partial_results"],
        "actual_failures": counts["actual_failures"],
        "unconfirmed_claims": counts["unconfirmed_claims"],
        "immediate_recovery_accounts_attempted": sum(1 for result in results if (result.get("immediate_recovery") or {}).get("attempted")),
        "immediate_recovery_accounts_resolved": sum(1 for result in results if (result.get("immediate_recovery") or {}).get("attempted") and (result.get("immediate_recovery") or {}).get("status") == "resolved"),
        "immediate_recovery_accounts_unresolved": sum(1 for result in results if (result.get("immediate_recovery") or {}).get("attempted") and (result.get("immediate_recovery") or {}).get("status") != "resolved"),
        "promotion_detection_failures": counts["promotion_detection_failures"],
        "promotion_followups_open": followup_summary["open_count"],
        "promotion_followups_still_blocked": followup_summary["still_blocked_count"],
        "promotion_followups_pending_recheck": followup_summary["pending_recheck_count"],
        "promotion_followups_legacy_seeded": legacy_followup_seed["seeded_count"],
        "promotional_only_accounts": counts["promotional_only_accounts"],
        "backup_reconciliation_accounts": counts.get("backup_reconciliation_accounts", 0),
        "full_claim_accounts": counts["full_claim_accounts"],
        "configured_player_count": configured_player_count,
        "progression_queue_only": PROGRESSION_QUEUE_ONLY,
    }
    if PROGRESSION_QUEUE_ONLY:
        meta["last_progression_recovery"] = run_record
        if RECOVERY_ONLY_FAILED:
            # A combined failed-ID + Progression pass retains established Recovery Run semantics.
            meta["last_run"] = run_record
    else:
        meta["last_run"] = run_record

    # Compare only the current full-roster full_claim pass with the prior saved
    # checkpoint. This is report-only and does not add or mutate persisted state.
    run_comparison = build_full_roster_run_comparison(
        run_record,
        meta.get("last_full_run"),
        allow_current=(
            not RECOVERY_ONLY_FAILED
            and not DAILY_ONLY_RECOVERY
            and not PROGRESSION_QUEUE_ONLY
        ),
    )

    cycle_claim_totals = {
        "daily": td,
        "store": ts_daily,
        "promotions": counts.get("promotional_claims_made", 0),
        "progression": tp,
        "loyalty": tl,
        "events": event_reward_claims,
    }
    cycle_summary = None
    if not PROGRESSION_QUEUE_ONLY or run_label == "Immediate Progression Recovery":
        cycle_summary = update_daily_cycle_summary(
            meta,
            reset_date=_current_reset_date(),
            run_label=run_label,
            configured_player_ids=player_ids,
            claim_totals=cycle_claim_totals,
            processed_player_ids=[str(result.get("pid") or "") for result in results],
            run_key=f"{os.getenv('GITHUB_RUN_ID', 'local')}:{os.getenv('GITHUB_RUN_ATTEMPT', '1')}",
            run_timestamp=job_end.isoformat(),
            is_full_roster_run=(
                not RECOVERY_ONLY_FAILED
                and len(results) == configured_player_count
                and counts.get("full_claim_accounts", 0) == configured_player_count
            ),
        )
    meta_for_email = dict(meta)
    meta_for_email["last_run"] = prev_run   # email delta uses previous run
    meta_for_email["current_run_record"] = run_record
    meta_for_email["run_comparison"] = run_comparison
    if cycle_summary is not None:
        meta_for_email["daily_cycle_email_summary"] = cycle_summary
    # Build a separate, read-only observation audit. It may add email warnings,
    # but it does not alter claims, retry targets, claim history, or queue state.
    progression_diagnostic_summary_for_audit = build_progression_inspection_diagnostic_summary(
        _PROGRESSION_INSPECTION_DIAGNOSTICS_BY_PLAYER,
        configured_player_count=configured_player_count,
    )
    cycle_health_for_audit = _cycle_health_snapshot_for_report(
        results,
        configured_player_count,
        meta_for_email,
        daily_cycle_summary=cycle_summary,
    )
    report_observation_audit = build_reporting_observation_audit(
        results,
        configured_player_count=configured_player_count,
        configured_player_ids=player_ids,
        progression_diagnostic_summary=progression_diagnostic_summary_for_audit,
        cycle_health_overview=cycle_health_for_audit,
    )
    attach_promotion_observation_gaps(results, report_observation_audit)
    outstanding_bot_followups = build_outstanding_bot_followups(
        results, meta_for_email, reset_date=_current_reset_date(), run_label=run_label,
        report_observation_audit=report_observation_audit,
    )

    save_bot_meta(meta)

    # Reuse the exact report-only enrichment that the previous Email V2 / Copy
    # Report path required. These are read-only projections; they do not change
    # claim outcomes, retry eligibility, Progression queue status or browser state.
    _attach_reportable_promotion_activity(results)
    display_name_map = meta_for_email.get("player_display_names", {})
    for result in results:
        pid = str(result.get("pid") or "").strip()
        if pid and not result.get("display_name") and isinstance(display_name_map, dict) and display_name_map.get(pid):
            result["display_name"] = str(display_name_map[pid])
    _attach_progression_queue_observability(results, meta_for_email)
    _attach_grenade_balance_carry_forward(results)

    # The reporting engine merges these current observations with the full roster
    # and the persisted canonical state. A subset recovery updates only its checked
    # accounts/categories and carries forward every other last-known observation.
    account_activity_records = build_account_activity_records(
        results,
        claim_history=load_claim_history(),
        reset_at=get_last_daily_reset(),
    )
    report_counts = _summary_counts(results)
    report_counts["attention_count"] = summarize_report_attention_count(
        results, account_activity_records
    )
    report_counts["duration_seconds"] = dur_s
    if isinstance(cycle_summary, dict) and cycle_summary.get("reset_date") == _current_reset_date():
        report_counts["cycle_total_claims"] = cycle_summary.get("total_claims")

    report_totals = {
        "daily_claimed_this_run": td,
        "standard_store_claimed_this_run": ts_daily,
        "promotional_claims_this_run": int(report_counts.get("promotional_claims_made", 0) or 0),
        "event_reward_claims_this_run": int(report_counts.get("event_reward_claims_made", 0) or 0),
        "progression_claimed_this_run": tp,
        "loyalty_claimed_this_run": tl,
        "all_claims_this_run": (
            td + ts_daily + (int(report_counts.get("promotional_claims_made", 0) or 0))
            + (int(report_counts.get("event_reward_claims_made", 0) or 0)) + tp + tl
        ),
    }
    # Email 1 dashboard uses the exact reconciled category totals, including
    # temporary Store promotions and configured event rewards.
    report_counts["category_totals"] = dict(report_totals)
    reconciliation = build_run_reconciliation(
        results,
        run_label=run_label,
        configured_player_count=configured_player_count,
        totals=report_totals,
        counters=report_counts,
    )
    report_counts["reconciliation_status"] = reconciliation.get("status", "not_available")

    # Preserve PR #140's existing reward-level comparison baseline. It is distinct
    # from the new stream delivery cursors and is eligible only for a comparable
    # full-roster/full-claim run. Advance it only after Command Centre SMTP success.
    report_activity_comparison = None
    pending_report_activity_baseline = None
    run_comparison_state = (
        run_comparison if isinstance(run_comparison, dict) else {}
    )
    is_change_only_full_run = bool(
        run_comparison_state.get("status") in {"available", "baseline_pending"}
        and configured_player_count > 0
        and len(account_activity_records) == configured_player_count
        and all(
            str(record.get("processing_mode") or "full_claim").casefold() == "full_claim"
            for record in account_activity_records
        )
    )
    if is_change_only_full_run:
        current_run_record = run_record if isinstance(run_record, dict) else {}
        report_activity_snapshot = build_report_activity_snapshot(
            account_activity_records,
            run_id=str(os.getenv("GITHUB_RUN_ID") or ""),
            run_label=run_label,
            timestamp=current_run_record.get("timestamp") or job_end.isoformat(),
            reset_date=_current_reset_date(),
            configured_player_count=configured_player_count,
        )
        report_activity_comparison = compare_report_activity_snapshots(
            report_activity_snapshot,
            meta.get("report_activity_baseline"),
        )
        pending_report_activity_baseline = build_report_activity_baseline(
            report_activity_snapshot
        )
    report_activity_comparison_html = (
        render_report_activity_comparison(report_activity_comparison)
        if isinstance(report_activity_comparison, dict) else ""
    )

    report_stream_delivery = dispatch_reporting_emails(
        run_label=run_label,
        run_id=str(os.getenv("GITHUB_RUN_ID") or ""),
        started_at=job_start.isoformat(),
        finished_at=job_end.isoformat(),
        results=results,
        counts=report_counts,
        roster=configured_roster,
        activity_records=account_activity_records,
        previous_reporting_state=meta.get("reporting_state"),
        # Bootstrap from the existing observation snapshot after rollout, then
        # keep this independent cursor pinned to the last successful Mail 1.
        mail1_previous_reporting_state=(
            meta.get("mail1_reporting_state") or meta.get("reporting_state")
        ),
        portal_claim_audit=load_portal_claim_audit(),
        outstanding_bot_followups=outstanding_bot_followups,
        meta=meta_for_email,
        send_email=send_email,
        recovery_mode=bool(
            RECOVERY_ONLY_FAILED or PROGRESSION_QUEUE_ONLY or DAILY_ONLY_RECOVERY
            or MANUAL_DAILY_RECOVERY or MANUAL_PROGRESSION_RECOVERY
        ),
        manual_daily_recovery=MANUAL_DAILY_RECOVERY,
        manual_progression_recovery=MANUAL_PROGRESSION_RECOVERY,
        manual_reporting_opt_in=(
            os.getenv("REPORTING_EMAIL_OPT_IN", "").strip().lower() == "true"
        ),
        claim_test_only=("--test-claims-one-player" in sys.argv[1:]),
        diagnostic_only=any(
            flag in sys.argv[1:] for flag in (
                "--diagnose-login",
                "--test-login-only",
                "--progression-diagnostic-only",
                "--progression-popup-diagnostic-only",
            )
        ),
        run_attempt=str(os.getenv("GITHUB_RUN_ATTEMPT") or "1"),
        source_run_id=(
            PROGRESSION_SOURCE_RUN_ID
            or str(
                (prev_run if isinstance(prev_run, dict) else {}).get("run_id") or ""
            )
        ),
        report_activity_comparison_html=report_activity_comparison_html,
    )
    email_sent = bool(report_stream_delivery.get("command_centre_sent"))
    advance_mail1_reporting_state(meta, report_stream_delivery)
    if email_sent and isinstance(pending_report_activity_baseline, dict):
        meta["report_activity_baseline"] = pending_report_activity_baseline
    if report_stream_delivery.get("reporting_allowed"):
        meta["reporting_state"] = report_stream_delivery.get("reporting_state", {})
    meta["report_stream_delivery"] = {
        "run_id": str(os.getenv("GITHUB_RUN_ID") or ""),
        "run_label": run_label,
        "command_centre_sent": email_sent,
        "secondary": report_stream_delivery.get("secondary", {}),
        "failed_streams": report_stream_delivery.get("failed_streams", []),
        "reported_at": job_end.isoformat(),
    }
    n_players = len(results)
    if PROGRESSION_QUEUE_ONLY:
        meta["last_progression_recovery"]["email_sent"] = bool(email_sent)
        meta["last_progression_recovery"]["player_count"] = n_players
        if RECOVERY_ONLY_FAILED:
            meta["last_run"]["email_sent"] = bool(email_sent)
            meta["last_run"]["player_count"] = n_players
    else:
        meta["last_run"]["email_sent"] = bool(email_sent)
        meta["last_run"]["player_count"] = n_players
    # Keep the latest full-roster coverage separately so a subset recovery run
    # cannot erase the record that today's post-reset full cycle already ran.
    if (not RECOVERY_ONLY_FAILED
            and not PROGRESSION_QUEUE_ONLY
            and len(results) == configured_player_count
            and all(result.get("processing_mode", "full_claim") == "full_claim" for result in results)
            and run_label in {"Primary Run", "Manual Run", "Afternoon Full Run #1", "Evening Full Run #2", "Afternoon Full Run #2", "Promotional Check #1", "Promotional Check #2", "Promotional Check #3", "Promotional Check #4"}):
        # Only genuine full-roster full-claim cycles may replace this checkpoint.
        # Mixed promotional backups and subset recovery never erase it.
        meta["last_full_run"] = dict(meta["last_run"])
    save_bot_meta(meta)
    write_run_summary(
        results, run_label, job_start, job_end, email_sent,
        configured_player_count=configured_player_count,
        promotional_followups=followup_summary,
        reporting_meta=meta,
        daily_cycle_summary=cycle_summary,
        outstanding_bot_followups=outstanding_bot_followups,
        run_comparison=run_comparison,
        report_activity_comparison=report_activity_comparison,
        report_stream_delivery=meta["report_stream_delivery"],
        report_observation_audit=sanitize_reporting_observation_audit(report_observation_audit),
    )
    if report_stream_delivery.get("failed_streams"):
        log("⚠️ REPORT_STREAM_DELIVERY_PENDING=" + ",".join(report_stream_delivery["failed_streams"]))
    log("COMMAND_CENTRE_EMAIL=SUCCESS" if email_sent else "COMMAND_CENTRE_EMAIL=FAILED")
    log("EMAIL_STREAM_DISPATCH=COMPLETE" if report_stream_delivery.get("reporting_allowed") else "EMAIL_STREAM_DISPATCH=SUPPRESSED_BY_ALLOWLIST")

    # Email delivery failures are report-state failures, not claim failures. The
    # stream cursors are deliberately left unchanged so the next authorized run
    # can resend the outstanding changes without provoking a reward recovery run.
    return 0

    # ── Legacy email helpers follow at module scope ─────────────────────────────
# These two functions must live at MODULE level (no indent), not inside main().
# The original IndentationError was caused by _resolve_email_config being
# nested inside main() with its docstring at the same indent as the def line.


def render_mobile_report_png(html_path: str, output_path: str, *, driver_factory=None) -> bool:
    """Render the complete email at a 430px phone viewport into one tall PNG.

    The screenshot is generated from the exact responsive email HTML. Chrome is
    already part of the claimer runtime; no external renderer or network asset is
    required. Failures are non-fatal so they cannot suppress the normal email.
    """
    driver = None
    try:
        driver = (driver_factory or create_driver)()
        driver.execute_cdp_cmd("Emulation.setDeviceMetricsOverride", {
            "width": 430, "height": 900, "deviceScaleFactor": 2, "mobile": True,
        })
        driver.execute_cdp_cmd("Page.enable", {})
        driver.get(Path(html_path).resolve().as_uri())
        driver.execute_script(
            "const style = document.createElement('style');"
            "style.textContent = 'html,body{width:430px!important;max-width:430px!important;overflow-x:hidden!important}' +"
            "'.v2-shell{width:100%!important;max-width:100%!important}' +"
            "'img{max-width:100%!important;height:auto!important} table{max-width:100%!important}';"
            "document.head.appendChild(style); return document.readyState;"
        )
        time.sleep(0.25)

        dimensions = driver.execute_script(
            "return {width: Math.max(document.documentElement.clientWidth, document.body.clientWidth),"
            "height: Math.max(document.documentElement.scrollHeight, document.body.scrollHeight)};"
        ) or {}
        page_height = int(dimensions.get("height") or 0)
        if page_height < 200:
            raise RuntimeError("Mobile report page has no usable content.")
        if page_height > 15000:
            raise RuntimeError(f"Mobile report is too tall for a single image ({page_height}px).")

        def capture(scale: int):
            driver.execute_cdp_cmd("Emulation.setDeviceMetricsOverride", {
                "width": 430, "height": 900, "deviceScaleFactor": scale, "mobile": True,
            })
            time.sleep(0.1)
            current = driver.execute_script(
                "return Math.max(document.documentElement.scrollHeight, document.body.scrollHeight);"
            )
            height = max(page_height, int(current or 0))
            if height > 15000:
                raise RuntimeError(f"Mobile report is too tall for a single image ({height}px).")
            result = driver.execute_cdp_cmd("Page.captureScreenshot", {
                "format": "png", "fromSurface": True, "captureBeyondViewport": True,
                "clip": {"x": 0, "y": 0, "width": 430, "height": height, "scale": 1},
            })
            return base64.b64decode(result.get("data") or "", validate=True)

        try:
            image_bytes = capture(2)
        except Exception as exc:
            log(f"⚠️ High-resolution mobile capture failed; retrying at standard resolution ({type(exc).__name__}).")
            image_bytes = capture(1)
        if len(image_bytes) > 12 * 1024 * 1024:
            log("⚠️ Mobile report PNG is large; retrying at standard phone resolution.")
            image_bytes = capture(1)
        if not image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError("Chrome did not return a valid PNG image.")
        if len(image_bytes) > 12 * 1024 * 1024:
            raise RuntimeError("Mobile report PNG exceeds the email attachment size limit.")

        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        with open(output_path, "wb") as handle:
            handle.write(image_bytes)
        log(f"📱 Mobile report image generated: 430px phone layout · {len(image_bytes):,} bytes")
        return True
    except Exception as exc:
        try:
            if os.path.exists(output_path):
                os.remove(output_path)
        except OSError:
            pass
        log(f"⚠️ Mobile report image unavailable; standard HTML email will still be sent ({type(exc).__name__}: {str(exc)[:140]})")
        return False
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass


def _build_report_email_message(html_body: str, report_image_path: str | None = None):
    """Build one responsive HTML email body plus an optional downloadable PNG."""
    message = MIMEMultipart("mixed")
    alternative = MIMEMultipart("alternative")
    image_available = bool(report_image_path and os.path.isfile(report_image_path))
    plain_text = "CS Hub automated rewards report. The responsive HTML report is in this message body."
    if image_available:
        plain_text += " A phone-friendly PNG copy is attached as a downloadable file."
    alternative.attach(MIMEText(plain_text, "plain", "utf-8"))
    alternative.attach(MIMEText(html_body, "html", "utf-8"))
    message.attach(alternative)

    if image_available:
        with open(report_image_path, "rb") as handle:
            image_part = MIMEImage(handle.read(), _subtype="png")
        image_part.add_header(
            "Content-Disposition", "attachment", filename="CS-Hub-Mobile-Report.png"
        )
        message.attach(image_part)
    return message

def _resolve_email_config():
    """
    Resolve email credentials from either the new SMTP_* env vars
    or the legacy EMAIL_SENDER / EMAIL_PASSWORD / EMAIL_RECEIVER names.
    Returns (server, port, sender, password, receiver).
    """
    server = os.getenv("SMTP_SERVER", "smtp.gmail.com")

    try:
        port = int(os.getenv("SMTP_PORT", "465"))
    except ValueError:
        port = 465

    sender = (
        os.getenv("EMAIL_SENDER")
        or os.getenv("SENDER_EMAIL")
        or os.getenv("SMTP_USERNAME")
        or os.getenv("SMTP_FROM")
        or ""
    ).strip()

    password = (
        os.getenv("EMAIL_PASSWORD")
        or os.getenv("GMAIL_APP_PASSWORD")
        or os.getenv("SMTP_PASSWORD")
        or ""
    ).strip()

    receiver = (
        os.getenv("EMAIL_RECEIVER")
        or os.getenv("RECIPIENT_EMAIL")
        or os.getenv("SMTP_TO")
        or ""
    ).strip()

    return server, port, sender, password, receiver


def send_email(
    html_body, subject, *,
    artifact_name="email_1_command_centre",
    attach_mobile_image=True,
    message_id=None,
    report_event_id=None,
    report_stream=None,
    report_campaign_id=None,
):
    """Send one named report stream and retain a separate HTML artifact per email."""
    os.makedirs(RUN_ARTIFACTS_DIR, exist_ok=True)
    safe_artifact_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(artifact_name or "email"))
    debug_path = os.path.join(RUN_ARTIFACTS_DIR, safe_artifact_name + ".html")
    try:
        with open(debug_path, "w", encoding="utf-8") as handle:
            handle.write(html_body)
        # Preserve the historical primary-email debug path for local tooling and
        # tests; each actual stream also has its own non-overwriting artifact.
        if safe_artifact_name == "email_1_command_centre":
            with open("debug_email.html", "w", encoding="utf-8") as legacy_handle:
                legacy_handle.write(html_body)
    except Exception as exc:
        log(f"⚠️ Could not save email HTML artifact: {type(exc).__name__}")

    if not (SMTP_SERVER and SMTP_USERNAME and SMTP_PASSWORD and SMTP_FROM and SMTP_TO):
        log("❌ Email configuration is incomplete; check SENDER_EMAIL, GMAIL_APP_PASSWORD, RECIPIENT_EMAIL secrets.")
        return False

    report_image_path = os.path.join(RUN_ARTIFACTS_DIR, safe_artifact_name + "_mobile.png")
    image_ready = False
    if attach_mobile_image:
        try:
            if os.path.exists(report_image_path):
                os.remove(report_image_path)
        except OSError as exc:
            log(f"⚠️ Could not prepare mobile report output path ({type(exc).__name__}).")
        image_ready = render_mobile_report_png(debug_path, report_image_path)
    if image_ready:
        # Keep the original HTML body as the only email body. The PNG is a
        # regular attachment; it is never injected inline or duplicated as a
        # data URI in the debug HTML artifact.
        log("📎 Phone-friendly full report image attached as CS-Hub-Mobile-Report.png.")
    else:
        log("ℹ️ Sending the existing HTML report without a PNG attachment; HTML body is unchanged.")

    msg = _build_report_email_message(html_body, report_image_path if image_ready else None)
    msg["Subject"] = subject
    msg["From"] = SMTP_FROM
    msg["To"] = SMTP_TO
    if message_id:
        msg["Message-ID"] = str(message_id)
    if report_event_id:
        msg["X-CS-Rewards-Report-Event-ID"] = str(report_event_id)
    if report_stream:
        msg["X-CS-Rewards-Report-Stream"] = str(report_stream)
    if report_campaign_id:
        msg["X-CS-Rewards-Report-Campaign"] = str(report_campaign_id)[:180]

    for attempt in range(1, 4):
        try:
            with smtplib.SMTP_SSL(SMTP_SERVER, SMTP_PORT, timeout=30) as server:
                server.login(SMTP_USERNAME, SMTP_PASSWORD)
                server.sendmail(SMTP_FROM, [SMTP_TO], msg.as_string())
            log(f"📧 Email sent successfully (attempt {attempt}/3)")
            return True
        except smtplib.SMTPAuthenticationError as exc:
            log(f"❌ Email authentication failed (attempt {attempt}/3): SMTP {exc.smtp_code}")
        except Exception as exc:
            log(f"⚠️ Email delivery failed (attempt {attempt}/3): {type(exc).__name__}: {str(exc)[:160]}")
        if attempt < 3:
            time.sleep(4 * attempt)

    return False


if __name__ == "__main__":
    raise SystemExit(main() or 0)
