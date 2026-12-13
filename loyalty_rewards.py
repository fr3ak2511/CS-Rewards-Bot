"""Read-only Loyalty Program observation and card-bound reward claiming.

The module deliberately does not use an account-wide cooldown. Every visit reads
the live tier cards; a tier is eligible only when its own card exposes a unique,
enabled Claim/Free control. A click is confirmed only when the same tier reads
Delivered in a subsequent portal snapshot.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Callable


_LOYALTY_TIER_NAMES = (
    "Grand Master", "Challenger", "Platinum", "Diamond",
    "Silver", "Bronze", "Master", "Gold", "Iron",
)
_LOYALTY_TIER_STATUSES = {
    "delivered", "cooldown", "claimable", "locked", "unknown", "no_visible_action",
}


def _parse_loyalty_tier_text(raw_text: str, heading_text: str = "") -> tuple[str, int | None, str, bool]:
    """Parse known Loyalty tier labels and explicit evidence, including concatenated text."""
    raw = re.sub(r"\s+", " ", str(raw_text or "")).strip()
    heading = re.sub(r"\s+", " ", str(heading_text or "")).strip()
    combined = " ".join(part for part in (heading, raw) if part).strip()
    tier_name = ""
    for candidate in _LOYALTY_TIER_NAMES:
        match = re.search(rf"(?<![A-Za-z]){re.escape(candidate)}(?![A-Za-z])", combined, re.I)
        if match:
            tier_name = candidate
            break

    threshold_match = re.search(r"(\d[\d,]*)\s*LP\b", combined, re.I)
    if threshold_match:
        threshold = int(threshold_match.group(1).replace(",", ""))
    elif tier_name:
        suffix_match = re.search(
            rf"(?<![A-Za-z]){re.escape(tier_name)}(?![A-Za-z])\s*(?:LP\s*)?(\d[\d,]*)",
            raw, re.I,
        )
        if not suffix_match:
            suffix_match = re.search(
                rf"(?<![A-Za-z]){re.escape(tier_name)}(?![A-Za-z])\s*(?:LP\s*)?(\d[\d,]*)",
                combined, re.I,
            )
        threshold = int(suffix_match.group(1).replace(",", "")) if suffix_match else None
    else:
        threshold = None

    delivered = (
        bool(re.search(
            r"(?<![A-Za-z])delivered\b|already\s*claimed\b|(?<![A-Za-z])collected\b",
            combined, re.I,
        ))
        and not bool(re.search(r"\bnot\s+delivered\b|\bnot\s+claimed\b", combined, re.I))
    )
    cooldown = bool(re.search(r"next\s*in\b", combined, re.I))
    locked = bool(re.search(r"(?<![A-Za-z])locked\b", combined, re.I))
    text_status = "delivered" if delivered else "cooldown" if cooldown else "locked" if locked else "unknown"
    return tier_name, threshold, text_status, bool(tier_name)


def _classify_loyalty_tier_item(item: dict[str, Any]) -> dict[str, Any]:
    """Normalize one card while requiring a known identity and an unambiguous safe CTA."""
    raw_text = str(item.get("raw_tier_text") or item.get("card_text") or "")
    heading_text = str(item.get("heading_text") or "")
    if not raw_text:
        raw_text = str(item.get("tier_name") or "")
    parsed_name, parsed_threshold, text_status, known = _parse_loyalty_tier_text(raw_text, heading_text)
    supplied_name = str(item.get("tier_name") or "").strip()
    if not parsed_name and supplied_name:
        supplied_name, _unused, supplied_status, supplied_known = _parse_loyalty_tier_text(supplied_name)
        if supplied_known:
            parsed_name = supplied_name
            known = True
            if text_status == "unknown":
                text_status = supplied_status
    tier_name = parsed_name or supplied_name
    raw_threshold = item.get("threshold")
    threshold = (
        raw_threshold if isinstance(raw_threshold, int) and not isinstance(raw_threshold, bool)
        and raw_threshold >= 0 else parsed_threshold
    )

    raw_count = item.get("action_count")
    action_count = (
        raw_count if isinstance(raw_count, int) and not isinstance(raw_count, bool) and raw_count >= 0
        else (1 if item.get("button") is not None else None)
    )
    button = item.get("button")
    button_ready = item.get("button_ready") is True
    disabled_action = item.get("disabled_action_present") is True
    disabled_control = item.get("disabled_control_present") is True
    ambiguous = item.get("action_ambiguous") is True or (
        action_count is not None and action_count > 1
    )
    status_hint = str(item.get("status") or "").strip().casefold()
    if text_status != "unknown":
        status = text_status
    elif status_hint in _LOYALTY_TIER_STATUSES and status_hint != "unknown":
        status = status_hint
    elif disabled_action or disabled_control:
        status = "locked"
    elif ambiguous:
        status = "unknown"
    elif action_count == 1:
        if button_ready and button is not None:
            status = "claimable"
        else:
            status = "unknown"
    elif action_count == 0 and known:
        status = "no_visible_action"
    else:
        status = "unknown"

    safe_button = button if status == "claimable" and action_count == 1 and not ambiguous else None
    if safe_button is None and status == "claimable":
        status = "unknown"
    return {
        "tier_key": str(item.get("tier_key") or "").strip(),
        "tier_name": tier_name[:100],
        "tier_name_known": known,
        "threshold": threshold,
        "status": status,
        "button": safe_button,
        "button_label": str(item.get("button_label") or ""),
        "button_ready": safe_button is not None and button_ready,
        "card_text": str(item.get("card_text") or raw_text)[:900],
        "action_count": action_count,
    }


def _parse_loyalty_profile_text(value: str) -> tuple[str, int | None, int | None]:
    """Read an LP fraction only when anchored by LP or a recognized tier label."""
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    fraction = re.search(r"(\d[\d,]*)\s*/\s*(\d[\d,]*)", text)
    if not fraction:
        return "", None, None
    prefix = text[:fraction.start()].strip()
    level = ""
    for candidate in _LOYALTY_TIER_NAMES:
        if re.match(
            rf"^{re.escape(candidate)}\s*(?:[·•]\s*)?(?:LP\s*)?(?:\d[\d,]*)?\s*$",
            prefix, re.I,
        ):
            level = candidate
            break
    if not level and not re.search(r"\bLP\b", text, re.I):
        return "", None, None
    return (
        level,
        int(fraction.group(1).replace(",", "")),
        int(fraction.group(2).replace(",", "")),
    )


_LOYALTY_SNAPSHOT_SCRIPT = r"""
return (() => {
  const norm = value => String(value || '').replace(/\s+/g, ' ').trim();
  const lower = value => norm(value).toLowerCase();
  const visible = el => {
    if (!el || !el.isConnected) return false;
    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
    return !!(el.getClientRects().length && r.width > 0 && r.height > 0
      && s.display !== 'none' && s.visibility !== 'hidden'
      && Number(s.opacity || '1') > 0);
  };
  const ownText = el => Array.from(el.childNodes || [])
    .filter(node => node.nodeType === Node.TEXT_NODE)
    .map(node => norm(node.textContent)).filter(Boolean).join(' ');
  const path = String(location.pathname || '').toLowerCase();
  const title = String(document.title || '');
  const body = document.body ? String(document.body.innerText || '') : '';
  const cloudflare = /cloudflare|just a moment|checking your browser|verify you are human/i
    .test(title + ' ' + body.slice(0, 900));
  const validPage = path.includes('/loyalty-program') && !cloudflare;
  if (!validPage) {
    return {valid_page:false, url:location.href, title, reason:'loyalty_page_not_valid'};
  }

  const titleNode = Array.from(document.querySelectorAll('h1,h2,h3'))
    .filter(visible)
    .map(el => norm(el.innerText || el.textContent))
    .find(value => /loyalty program/i.test(value));
  const programTitle = titleNode || title || 'Loyalty Program';

  const countdownNodes = Array.from(document.querySelectorAll('body *'))
    .filter(el => visible(el) && el.children.length <= 1)
    .map(el => ownText(el) || norm(el.innerText || el.textContent))
    .filter(value => value.length > 4 && value.length < 90 && /\bends in\b/i.test(value));
  const endsInText = countdownNodes.sort((a,b) => a.length - b.length)[0] || '';

  const knownTierPattern = /(?:^|[^A-Za-z])(?:Grand Master|Challenger|Platinum|Diamond|Silver|Bronze|Master|Gold|Iron)(?=$|[^A-Za-z])/i;
  const profileCandidates = Array.from(document.querySelectorAll('body *'))
    .filter(el => {
      if (!visible(el)) return false;
      const r = el.getBoundingClientRect();
      const value = norm(el.innerText || el.textContent);
      return r.right >= window.innerWidth * 0.62 && r.top < Math.min(650, window.innerHeight)
        && value.length >= 3 && value.length <= 120
        && /\d[\d,]*\s*\/\s*\d[\d,]*/.test(value)
        && (/\bLP\b/i.test(value) || knownTierPattern.test(value));
    })
    .map(el => {
      const text = norm(el.innerText || el.textContent);
      return {
        text,
        has_known_tier:knownTierPattern.test(text),
        width:el.getBoundingClientRect().width,
        height:el.getBoundingClientRect().height
      };
    })
    // Prefer a node that contains both the known tier label and LP ratio over
    // a shorter LP-only descendant; otherwise the current level can be lost.
    .sort((a,b) => Number(b.has_known_tier) - Number(a.has_known_tier)
      || a.text.length - b.text.length || (a.width*a.height) - (b.width*b.height));
  const profileText = profileCandidates.length ? profileCandidates[0].text : '';

  const cards = Array.from(document.querySelectorAll('[data-slider-item-id]')).filter(visible);
  const tiers = cards.map(card => {
    const text = norm(card.innerText || card.textContent);
    const buttons = Array.from(card.querySelectorAll('button,[role="button"]')).filter(visible);
    const actions = buttons.filter(button => {
      const label = lower(button.innerText || button.textContent
        || button.getAttribute('aria-label'));
      return label === 'claim' || label === 'free';
    });
    const action = actions.length === 1 ? actions[0] : null;
    const actionLabel = action
      ? lower(action.innerText || action.textContent || action.getAttribute('aria-label')) : '';
    const disabledActionPresent = actions.some(button =>
      button.disabled || button.getAttribute('aria-disabled') === 'true');
    const disabledControlPresent = buttons.some(button =>
      button.disabled || button.getAttribute('aria-disabled') === 'true');
    const r = action ? action.getBoundingClientRect() : null;
    const top = (action && r) ? document.elementFromPoint(r.left + r.width/2, r.top + r.height/2) : null;
    const topmost = !!(action && top && (top === action || action.contains(top)));
    const available = !!(action && !action.disabled
      && action.getAttribute('aria-disabled') !== 'true' && topmost);
    const heading = card.querySelector('h1,h2,h3,h4,[data-tier-name]');
    const headingText = norm((heading && (heading.innerText || heading.textContent)) || '');
    const tierId = String(card.getAttribute('data-slider-item-id') || '').trim();
    return {
      tier_key:tierId,
      heading_text:headingText,
      raw_tier_text:text,
      action_count:actions.length,
      action_ambiguous:actions.length > 1,
      disabled_action_present:disabledActionPresent,
      disabled_control_present:disabledControlPresent,
      button:action,
      button_label:actionLabel,
      button_ready:available,
      card_text:text.slice(0,900)
    };
  });
  const profileName = '';
  return {
    valid_page:true,
    url:location.href,
    title,
    program_title:programTitle,
    ends_in_text:endsInText,
    profile_lp_text:profileText,
    current_level:profileName,
    lp_current:null,
    lp_next:null,
    tiers
  };
})();
"""


def _parse_countdown(value: str) -> tuple[int | None, str]:
    text = str(value or '').strip()
    if not text:
        return None, ''
    matches = {
        'days': re.search(r'(\d+)\s*d(?:ays?)?\b', text, re.I),
        'hours': re.search(r'(\d+)\s*h(?:ours?)?\b', text, re.I),
        'minutes': re.search(r'(\d+)\s*m(?:in(?:utes?)?)?\b', text, re.I),
        'seconds': re.search(r'(\d+)\s*s(?:ec(?:onds?)?)?\b', text, re.I),
    }
    values = {key: int(match.group(1)) if match else 0 for key, match in matches.items()}
    if not any(values.values()):
        return None, ''
    seconds = (
        values['days'] * 86400 + values['hours'] * 3600
        + values['minutes'] * 60 + values['seconds']
    )
    precision = 'minute' if matches['minutes'] else ('hour' if matches['hours'] else 'day')
    return seconds, precision


def _cycle_identity(program_title: str, countdown: str, observed_at: str) -> tuple[str, str | None]:
    try:
        observed = datetime.fromisoformat(str(observed_at))
    except (TypeError, ValueError):
        return '', None
    seconds, precision = _parse_countdown(countdown)
    if seconds is None:
        return '', None
    estimated_end = observed + timedelta(seconds=seconds)
    # The displayed countdown is rounded down. Its exact time estimate can drift
    # by an hour as the page changes from "20d 10h" to "20d 9h". Use the estimated
    # end date as a stable cycle identity; keep the actual countdown text separately.
    estimated_end_date = estimated_end.date().isoformat()
    slug = re.sub(r'[^a-z0-9]+', '-', str(program_title or 'loyalty').casefold()).strip('-') or 'loyalty'
    return f'{slug}:{estimated_end_date}', estimated_end_date


def capture_loyalty_snapshot(driver: Any, *, observed_at: str) -> dict[str, Any]:
    """Read LP balance, program countdown and visible tier states without clicking."""
    base = {
        'status': 'unavailable',
        'observed_at': str(observed_at or ''),
        'source': 'portal_loyalty_program_dom',
    }
    if not str(observed_at or '').strip():
        return {**base, 'reason':'observation_timestamp_missing'}
    try:
        raw = driver.execute_script(_LOYALTY_SNAPSHOT_SCRIPT)
    except Exception as exc:
        return {**base, 'reason':f'dom_read_failed:{type(exc).__name__}'}
    if not isinstance(raw, dict) or raw.get('valid_page') is not True:
        reason = raw.get('reason') if isinstance(raw, dict) else 'invalid_dom_snapshot'
        return {**base, 'reason':str(reason or 'loyalty_page_not_valid')[:120]}
    tiers_raw = raw.get('tiers')
    if not isinstance(tiers_raw, list):
        return {**base, 'reason':'tier_inventory_missing'}
    tiers = []
    ids: dict[str, int] = {}
    for item in tiers_raw:
        if not isinstance(item, dict):
            continue
        tier = _classify_loyalty_tier_item(item)
        tier_key = tier['tier_key']
        if tier_key:
            ids[tier_key] = ids.get(tier_key, 0) + 1
        tiers.append(tier)
    for tier in tiers:
        tier['identity_unique'] = bool(tier['tier_key'] and ids.get(tier['tier_key']) == 1)
    profile_text = str(raw.get('profile_lp_text') or '')
    parsed_level, parsed_current, parsed_next = _parse_loyalty_profile_text(profile_text)
    program_title = str(raw.get('program_title') or raw.get('title') or 'Loyalty Program').strip()
    ends_in = str(raw.get('ends_in_text') or '').strip()
    cycle_key, estimated_end = _cycle_identity(program_title, ends_in, observed_at)
    lp_current = raw.get('lp_current') if isinstance(raw.get('lp_current'), int) and not isinstance(raw.get('lp_current'), bool) and raw.get('lp_current') >= 0 else parsed_current
    lp_next = raw.get('lp_next') if isinstance(raw.get('lp_next'), int) and not isinstance(raw.get('lp_next'), bool) and raw.get('lp_next') >= 0 else parsed_next
    if lp_current is None:
        lp_status = 'unavailable'
    else:
        lp_status = 'observed'
    return {
        **base,
        'status':'observed',
        'url':str(raw.get('url') or ''),
        'program_title':program_title[:120],
        'ends_in_text':ends_in,
        'cycle_key':cycle_key,
        'estimated_end_date':estimated_end,
        'current_level':str(raw.get('current_level') or parsed_level or '').strip()[:80],
        'lp_balance':{'status':lp_status,'value':lp_current,'next_level_threshold':lp_next},
        'tiers':tiers,
    }


def claim_loyalty_rewards(
    driver: Any,
    *,
    log: Callable[[str], None],
    bypass_cloudflare: Callable,
    dismiss_popups: Callable,
    click_native: Callable,
    on_preexisting_delivered: Callable[[dict[str, Any], str], None],
    on_confirmed_delivery: Callable[[dict[str, Any], str], None],
    sleep: Callable[[float], None],
    observed_at: Callable[[], str],
    max_claims_per_visit: int = 12,
    verify_polls: int = 16,
    poll_seconds: float = 0.5,
) -> dict[str, Any]:
    """Claim only unique live Loyalty tier CTAs and verify same-tier Delivered."""
    result: dict[str, Any] = {
        'status':'not_checked',
        'claimed_count':0,
        'confirmed_tiers_this_run':[],
        'unconfirmed_tiers':[],
        'preexisting_delivered_count':0,
        'snapshot':None,
    }
    claimed = 0
    unconfirmed = []
    pending_claim = None
    try:
        driver.get('https://hub.vertigogames.co/loyalty-program')
        bypass_cloudflare(driver)
        sleep(1.5)
        popup_ok, popup_reason = dismiss_popups(driver)
        if not popup_ok:
            result.update({'status':'blocked','reason':str(popup_reason)[:160]})
            return result
        snapshot = capture_loyalty_snapshot(driver, observed_at=observed_at())
        if snapshot.get('status') != 'observed':
            result.update({'status':'unavailable','reason':snapshot.get('reason')})
            return result
        result['snapshot'] = snapshot
        cycle_key = str(snapshot.get('cycle_key') or '')
        if not snapshot.get('tiers'):
            result.update({
                'status':'inspection_incomplete',
                'reason':'loyalty_tier_inventory_empty',
            })
            return result
        if not cycle_key:
            result.update({'status':'inspection_incomplete','reason':'loyalty_program_cycle_identity_unavailable'})
            return result
        for tier in snapshot.get('tiers', []):
            if (tier.get('status') == 'delivered'
                    and tier.get('identity_unique') is True
                    and tier.get('tier_name_known') is True):
                result['preexisting_delivered_count'] += 1
                try:
                    on_preexisting_delivered(tier, cycle_key)
                except Exception as exc:
                    log(f"⚠️ Loyalty pre-existing tier audit skipped: {type(exc).__name__}")

        for _ in range(max(1, min(20, int(max_claims_per_visit)))):
            snapshot = capture_loyalty_snapshot(driver, observed_at=observed_at())
            if snapshot.get('status') != 'observed':
                result['status'] = 'unavailable'
                result['reason'] = snapshot.get('reason') or 'live_tier_snapshot_unavailable'
                break
            if not snapshot.get('tiers'):
                result['status'] = 'inspection_incomplete'
                result['reason'] = 'loyalty_tier_inventory_empty'
                break
            live_cycle_key = str(snapshot.get('cycle_key') or '')
            if not live_cycle_key or live_cycle_key != cycle_key:
                result['status'] = 'inspection_incomplete'
                result['reason'] = 'loyalty_program_cycle_changed_during_visit'
                break
            candidates = [
                tier for tier in snapshot.get('tiers', [])
                if tier.get('status') == 'claimable' and tier.get('button_ready') is True
                and tier.get('identity_unique') is True and tier.get('tier_name_known') is True
                and tier.get('button') is not None
            ]
            if not candidates:
                unknown_tiers = [
                    tier for tier in snapshot.get('tiers', [])
                    if tier.get('status') == 'unknown'
                    or not tier.get('identity_unique')
                    or not tier.get('tier_name_known')
                ]
                if unknown_tiers:
                    result['status'] = 'inspection_incomplete'
                    result['reason'] = (
                        f'{len(unknown_tiers)} Loyalty tier card(s) could not be uniquely classified'
                    )
                else:
                    result['status'] = 'claim_unconfirmed' if unconfirmed else 'checked'
                break
            target = candidates[0]
            target_key = str(target.get('tier_key') or '')
            button = target.get('button')
            if not target_key or button is None:
                result['status'] = 'inspection_incomplete'
                result['reason'] = 'claimable_loyalty_card_identity_missing'
                break
            try:
                driver.execute_script(
                    "arguments[0].scrollIntoView({block:'center',inline:'center',behavior:'instant'});",
                    button,
                )
                sleep(0.2)
            except Exception as exc:
                result['status'] = 'inspection_incomplete'
                result['reason'] = f'tier_position_failed:{type(exc).__name__}'
                break
            popup_ok, popup_reason = dismiss_popups(driver)
            if not popup_ok:
                result['status'] = 'blocked'
                result['reason'] = str(popup_reason)[:160]
                break
            refreshed = capture_loyalty_snapshot(driver, observed_at=observed_at())
            if refreshed.get('status') != 'observed' or str(refreshed.get('cycle_key') or '') != cycle_key:
                result['status'] = 'inspection_incomplete'
                result['reason'] = 'loyalty_program_cycle_changed_before_tier_click'
                break
            refreshed_matches = [
                tier for tier in refreshed.get('tiers', [])
                if str(tier.get('tier_key') or '') == target_key
            ] if refreshed.get('status') == 'observed' else []
            if len(refreshed_matches) != 1:
                result['status'] = 'inspection_incomplete'
                result['reason'] = 'loyalty_tier_identity_ambiguous_after_scroll'
                break
            refreshed_target = refreshed_matches[0]
            if refreshed_target.get('tier_name_known') is not True or refreshed_target.get('identity_unique') is not True:
                result['status'] = 'inspection_incomplete'
                result['reason'] = 'loyalty_tier_identity_not_verified_before_click'
                break
            if refreshed_target.get('status') == 'delivered':
                continue
            if refreshed_target.get('status') != 'claimable' or not refreshed_target.get('button_ready') or refreshed_target.get('button') is None:
                result['status'] = 'inspection_incomplete'
                result['reason'] = 'loyalty_tier_no_longer_claimable_before_click'
                break
            pending_claim = {
                'tier_key':target_key,
                'tier_name':target.get('tier_name'),
                'threshold':target.get('threshold'),
            }
            try:
                clicked = bool(click_native(driver, refreshed_target['button']))
            except Exception as exc:
                clicked = False
                click_error = type(exc).__name__
            else:
                click_error = 'native_click_not_dispatched'
            if not clicked:
                unconfirmed.append(pending_claim)
                pending_claim = None
                result['unconfirmed_tiers'] = list(unconfirmed)
                result['status'] = 'click_failed'
                result['reason'] = click_error
                break

            delivered = False
            for _poll in range(max(1, min(40, int(verify_polls)))):
                popup_ok, popup_reason = dismiss_popups(driver)
                if popup_ok:
                    after = capture_loyalty_snapshot(driver, observed_at=observed_at())
                    after_matches = [
                        tier for tier in after.get('tiers', [])
                        if str(tier.get('tier_key') or '') == target_key
                    ] if after.get('status') == 'observed' and str(after.get('cycle_key') or '') == cycle_key else []
                    if (
                        len(after_matches) == 1
                        and after_matches[0].get('status') == 'delivered'
                        and after_matches[0].get('identity_unique') is True
                        and after_matches[0].get('tier_name_known') is True
                        and str(after_matches[0].get('tier_name') or '').casefold()
                            == str(target.get('tier_name') or '').casefold()
                    ):
                        confirmed_tier = after_matches[0]
                        delivered = True
                        try:
                            on_confirmed_delivery(confirmed_tier, cycle_key)
                        except Exception as exc:
                            log(f"⚠️ Loyalty confirmed tier ledger write failed: {type(exc).__name__}")
                        break
                sleep(max(0.05, float(poll_seconds)))
            if not delivered:
                unconfirmed.append(pending_claim or {
                    'tier_key':target_key,
                    'tier_name':target.get('tier_name'),
                    'threshold':target.get('threshold'),
                })
                pending_claim = None
                result['unconfirmed_tiers'] = list(unconfirmed)
                result['status'] = 'claim_unconfirmed'
                result['reason'] = 'same_tier_delivered_transition_not_observed'
                break
            claimed += 1
            pending_claim = None
            result['claimed_count'] = claimed
            result['confirmed_tiers_this_run'].append({
                'cycle_key': cycle_key,
                'tier_key': target_key,
                'tier_name': str(target.get('tier_name') or target_key),
                'threshold': target.get('threshold'),
                'verification': 'delivered',
            })
            log(f"✅ Loyalty tier confirmed Delivered: {target.get('tier_name') or target_key}")
            sleep(0.25)
        else:
            result['status'] = 'claim_limit_reached'
        final_snapshot = capture_loyalty_snapshot(driver, observed_at=observed_at())
        if final_snapshot.get('status') == 'observed':
            result['snapshot'] = final_snapshot
        result['claimed_count'] = claimed
        result['unconfirmed_tiers'] = unconfirmed
        if not unconfirmed and result.get('status') not in {'blocked','unavailable','inspection_incomplete','click_failed','claim_limit_reached'}:
            result['status'] = 'checked'
        return result
    except Exception as exc:
        if pending_claim is not None:
            unconfirmed.append(pending_claim)
            result['unconfirmed_tiers'] = list(unconfirmed)
            result['status'] = 'claim_unconfirmed'
            result['reason'] = (
                'post_click_confirmation_interrupted:'
                f'{type(exc).__name__}'
            )
            log(
                "⚠️ Loyalty click was dispatched but same-tier Delivered "
                f"confirmation was interrupted: {type(exc).__name__}"
            )
        else:
            result['status'] = 'error'
            result['reason'] = f'{type(exc).__name__}: {str(exc)[:120]}'
            log(f"❌ Loyalty Program inspection failed: {type(exc).__name__}")
        result['claimed_count'] = claimed
        result['unconfirmed_tiers'] = list(unconfirmed)
        return result
