from __future__ import annotations
import base64
import json
import zlib
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from html import escape
from typing import Any
SNAPSHOT_VERSION = 1
FULL_ROSTER_RUN_LABELS = frozenset({'Primary Run', 'Manual Run', 'Afternoon Full Run #1', 'Evening Full Run #2', 'Afternoon Full Run #2', 'Promotional Check #1', 'Promotional Check #2', 'Promotional Check #3', 'Promotional Check #4'})
_NOT_COMPARABLE = {'', 'not_checked', 'unavailable', 'unknown', 'not_enrolled', 'no_visible_action'}
_ATTENTION_STATES = {'available', 'available_not_claimed', 'claimable', 'claim_unconfirmed', 'retry_queued', 'unconfirmed', 'unconfirmed_claim', 'click_failed', 'popup_blocked', 'overlay_blocked', 'blocked', 'error', 'failed', 'below_minimum', 'counter_regressed'}
_BOT_CONFIRMED_STATES = {'new_claim_confirmed', 'claimed_by_bot', 'claimed_by_bot_prior_cycle'}
_PORTAL_CLAIMED_STATES = {'already_claimed', 'portal_claimed', 'portal_delivered_actor_unverified'}

def _text(value: Any, limit: int=180) -> str:
    return ' '.join(str(value or '').split())[:limit]

def _int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if result >= 0 else None

def _state(value: Any) -> str:
    return _text(value, 48).casefold().replace(' ', '_')

def _portal_outcome(category: str, value: Any) -> str:
    state = _state(value)
    if state == 'delivered' and category in {'Loyalty', 'Progression', 'Event', 'Temporary Event'}:
        return 'portal_delivered_actor_unverified'
    return state

def _is_bot_confirmed(category: str, state: str, confirmed_this_run: bool) -> bool:
    if confirmed_this_run:
        return True
    normalized = _state(state)
    if category in {'Daily', 'Store'}:
        return normalized in {'claimed_by_bot', 'claimed_by_bot_prior_cycle', 'new_claim_confirmed'}
    if category == 'Promotion':
        return normalized == 'claimed_this_run'
    return normalized in {'bot_confirmed', 'claim_confirmed_by_bot'}

def _pid_hash(pid: Any) -> str:
    raw = str(pid or '').strip().upper()
    return sha256(raw.encode('utf-8')).hexdigest() if raw else ''

def roster_fingerprint(player_ids: Any) -> str:
    ids = sorted({str(pid or '').strip().upper() for pid in player_ids or [] if str(pid or '').strip()})
    if not ids:
        return ''
    return sha256('\n'.join(ids).encode('utf-8')).hexdigest()

def encode_reward_state_snapshot(snapshot: Any) -> str:
    if not isinstance(snapshot, dict) or snapshot.get('schema_version') != SNAPSHOT_VERSION:
        raise ValueError('a current-version reward snapshot is required')
    raw = json.dumps(snapshot, ensure_ascii=False, separators=(',', ':'), sort_keys=True).encode('utf-8')
    return base64.b64encode(zlib.compress(raw, level=9)).decode('ascii')

def decode_reward_state_snapshot(encoded: Any) -> dict[str, Any] | None:
    if not isinstance(encoded, str) or not encoded or len(encoded) > 2000000:
        return None
    try:
        compressed = base64.b64decode(encoded.encode('ascii'), validate=True)
        decompressor = zlib.decompressobj()
        raw = decompressor.decompress(compressed, 8000001)
        if len(raw) > 8000000 or decompressor.unconsumed_tail or (not decompressor.eof):
            return None
        value = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeError, zlib.error, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) and value.get('schema_version') == SNAPSHOT_VERSION else None

def _eligible_full_roster(record: Any) -> bool:
    if not isinstance(record, dict) or str(record.get('run_label') or '') not in FULL_ROSTER_RUN_LABELS:
        return False
    if record.get('daily_only_recovery') is True or record.get('progression_queue_only') is True:
        return False
    configured = _int(record.get('configured_player_count'))
    processed = _int(record.get('accounts_processed'))
    full_claim = _int(record.get('full_claim_accounts'))
    promotional_only = _int(record.get('promotional_only_accounts'))
    backup = _int(record.get('backup_reconciliation_accounts'))
    return bool(configured and configured > 0 and (processed == configured) and (full_claim == configured) and (promotional_only == 0) and (backup == 0))

def _add_reward(rewards: dict[str, dict[str, Any]], key: str, *, category: str, name: str, state: Any, cycle_scope: str, cycle_key: str, confirmed_this_run: bool=False, evidence_complete: bool=True, detail: str='') -> None:
    if not key:
        return
    normalized = _state(state)
    rewards[key] = {'category': _text(category, 48), 'name': _text(name, 120), 'state': normalized or 'unknown', 'cycle_scope': _text(cycle_scope, 32), 'cycle_key': _text(cycle_key, 80), 'confirmed_this_run': bool(confirmed_this_run), 'evidence_complete': bool(evidence_complete), 'detail': _text(detail, 160)}

def build_reward_state_snapshot(results: Any, account_activity: Any, progression_diagnostics: Any, *, reset_date: str, run_label: str, timestamp: str, preexisting_portal_claims: Any=None) -> dict[str, Any]:
    players = [row for row in results if isinstance(row, dict)] if isinstance(results, list) else []
    activities = [row for row in account_activity if isinstance(row, dict)] if isinstance(account_activity, list) else []
    if len(activities) != len(players):
        raise ValueError('account activity rows must align one-to-one with current run results')
    diagnostics = progression_diagnostics if isinstance(progression_diagnostics, dict) else {}
    diag_rows = diagnostics.get('accounts') if isinstance(diagnostics.get('accounts'), list) else []
    diag_by_suffix: dict[str, dict[str, Any]] = {}
    ambiguous_suffixes: set[str] = set()
    for row in diag_rows:
        if not isinstance(row, dict):
            continue
        suffix = _text(row.get('player_id_last4'), 4).upper()
        if not suffix:
            continue
        if suffix in diag_by_suffix:
            ambiguous_suffixes.add(suffix)
        else:
            diag_by_suffix[suffix] = row
    for suffix in ambiguous_suffixes:
        diag_by_suffix.pop(suffix, None)
    accounts: dict[str, dict[str, Any]] = {}
    raw_ids: list[str] = []
    player_suffixes: list[str] = []
    matched_diagnostic_suffixes: set[str] = set()
    for index, player in enumerate(players):
        pid = str(player.get('pid') or '').strip().upper()
        account_hash = _pid_hash(pid)
        if not account_hash:
            continue
        raw_ids.append(pid)
        activity = activities[index] if index < len(activities) else {}
        suffix = _text(player.get('player_id_last4') or pid[-4:], 4).upper()
        activity_suffix = _text(activity.get('player_id_last4'), 4).upper()
        if not suffix or activity_suffix != suffix:
            raise ValueError('account activity Player ID suffix does not match the current run result')
        player_suffixes.append(suffix)
        if suffix in diag_by_suffix:
            matched_diagnostic_suffixes.add(suffix)
        name = _text(player.get('display_name') or activity.get('display_name') or 'IGN unavailable', 80)
        rewards: dict[str, dict[str, Any]] = {}
        balances: dict[str, dict[str, Any]] = {}
        reset = str(reset_date or '')
        daily = activity.get('daily') if isinstance(activity.get('daily'), dict) else {}
        if _state(daily.get('state')) not in {'', 'not_checked', 'not_enrolled'}:
            _add_reward(rewards, f'daily:{reset}', category='Daily', name='Daily Reward', state=daily.get('state'), cycle_scope='daily', cycle_key=reset, confirmed_this_run=(_int(player.get('daily_claimed_this_run')) or _int(player.get('daily')) or 0) > 0, detail=daily.get('label'))
        store = activity.get('store') if isinstance(activity.get('store'), dict) else {}
        store_items = store.get('item_states') if isinstance(store.get('item_states'), list) else []
        for item in store_items:
            if not isinstance(item, dict) or _state(item.get('state')) in {'', 'not_checked', 'not_enrolled'}:
                continue
            item_index = _int(item.get('index'))
            if item_index is None:
                continue
            _add_reward(rewards, f'store:{reset}:{item_index}', category='Store', name=item.get('name') or f'Store reward #{item_index}', state=item.get('state'), cycle_scope='daily', cycle_key=reset, confirmed_this_run=item_index in (player.get('store_claimed_indices') or player.get('standard_store_claimed_indices') or []), detail=item.get('portal_state'))
        promos = player.get('promotions_observed') if isinstance(player.get('promotions_observed'), list) else []
        for promo in promos:
            if not isinstance(promo, dict):
                continue
            promo_key = _text(promo.get('key'), 100)
            promo_title = _text(promo.get('title') or 'Store promotion', 120)
            if not promo_key:
                continue
            _add_reward(rewards, f'promotion:{reset}:{promo_key}', category='Promotion', name=promo_title, state=_portal_outcome('Promotion', promo.get('status')), cycle_scope='daily', cycle_key=reset, confirmed_this_run=_state(promo.get('status')) == 'claimed_this_run', detail=promo.get('button_text'))
        loyalty_snapshot = player.get('loyalty_program') if isinstance(player.get('loyalty_program'), dict) else {}
        loyalty_snapshot = loyalty_snapshot.get('snapshot') if isinstance(loyalty_snapshot.get('snapshot'), dict) else {}
        loyalty_cycle = _text(loyalty_snapshot.get('cycle_key'), 80)
        profile = activity.get('loyalty_profile') if isinstance(activity.get('loyalty_profile'), dict) else {}
        if profile.get('status') == 'observed' and loyalty_cycle:
            for tier in profile.get('tiers', []) if isinstance(profile.get('tiers'), list) else []:
                if not isinstance(tier, dict):
                    continue
                tier_name = _text(tier.get('tier_name') or 'Unknown tier', 80)
                threshold = _int(tier.get('threshold'))
                key_piece = f"{tier_name.casefold()}:{(threshold if threshold is not None else 'na')}"
                tier_state = _portal_outcome('Loyalty', tier.get('status'))
                if tier_state in {'', 'not_checked', 'not_enrolled'}:
                    continue
                _add_reward(rewards, f'loyalty:{loyalty_cycle}:{key_piece}', category='Loyalty', name=tier_name, state=tier_state, cycle_scope='loyalty', cycle_key=loyalty_cycle, confirmed_this_run=False)
        diagnostic = diag_by_suffix.get(suffix, {})
        rail = diagnostic.get('normalized_progression_rail') if isinstance(diagnostic.get('normalized_progression_rail'), dict) else {}
        progression_cycle = _text((player.get('grenade_balance') or {}).get('cycle_id'), 40) or reset[:7]
        rail_complete = bool(rail.get('captured_rail_scan_completed')) and bool(rail.get('inventory_completeness_established'))
        for card in rail.get('milestone_cards', []) if isinstance(rail.get('milestone_cards'), list) else []:
            if not isinstance(card, dict):
                continue
            threshold = _int(card.get('threshold'))
            signature = _text(card.get('card_signature'), 160)
            if threshold is None or not signature:
                continue
            status = _portal_outcome('Progression', card.get('classification') or 'Unknown')
            signature_id = sha256(signature.encode('utf-8')).hexdigest()[:12]
            _add_reward(rewards, f'progression:{progression_cycle}:{threshold}', category='Progression', name=f'{threshold} milestone', state=status, cycle_scope='progression', cycle_key=progression_cycle, confirmed_this_run=False, evidence_complete=rail_complete, detail=f'{card.get("reason") or ""} · card signature {signature_id}')
        for event in player.get('event_rewards', []) if isinstance(player.get('event_rewards'), list) else []:
            if not isinstance(event, dict):
                continue
            slug = _text(event.get('slug') or event.get('program_slug'), 80)
            event_name = _text(event.get('name') or 'Event rewards', 100)
            event_cycle = _text(event.get('cycle') if event.get('cycle') is not None else '0', 40)
            if not slug:
                continue
            tiers = event.get('tiers') if isinstance(event.get('tiers'), list) else []
            for tier in tiers:
                if not isinstance(tier, dict):
                    continue
                threshold = _int(tier.get('threshold'))
                if threshold is None:
                    continue
                tier_state = _portal_outcome('Event', tier.get('status'))
                if tier_state in {'', 'not_checked', 'not_enrolled'}:
                    continue
                _add_reward(rewards, f'event:{slug}:{event_cycle}:{threshold}', category='Event', name=f'{event_name} · {threshold}', state=tier_state, cycle_scope='event', cycle_key=f'{slug}:{event_cycle}', confirmed_this_run=False)
        for temporary in activity.get('temporary_rewards', []) if isinstance(activity.get('temporary_rewards'), list) else []:
            if not isinstance(temporary, dict):
                continue
            event_id = _text(temporary.get('event_id'), 80)
            reward_id = _text(temporary.get('reward_id'), 100)
            reward_name = _text(temporary.get('reward_name') or 'Temporary event reward', 120)
            observed_state = _portal_outcome('Temporary Event', temporary.get('status'))
            if not event_id or not reward_id or observed_state in {'', 'not_checked', 'not_enrolled'}:
                continue
            _add_reward(rewards, f'temporary_event:{event_id}:{reward_id}', category='Temporary Event', name=reward_name, state=observed_state, cycle_scope='event', cycle_key=event_id, confirmed_this_run=observed_state == 'claimed_this_run', detail=temporary.get('event_period'))
        grenade = player.get('grenade_balance') if isinstance(player.get('grenade_balance'), dict) else {}
        grenade_value = _int(grenade.get('current_count'))
        if grenade_value is not None:
            balances['grenades'] = {'value': grenade_value, 'status': _state(grenade.get('status')), 'cycle_scope': 'progression', 'cycle_key': progression_cycle}
        lp_value = _int(profile.get('lp_balance'))
        if profile.get('lp_balance_status') == 'observed' and lp_value is not None and loyalty_cycle:
            balances['loyalty_points'] = {'value': lp_value, 'status': 'observed', 'cycle_scope': 'loyalty', 'cycle_key': loyalty_cycle}
        wallet = activity.get('snowflake_balance') if isinstance(activity.get('snowflake_balance'), dict) else {}
        wallet_value = _int(wallet.get('count'))
        if _state(wallet.get('state')) == 'observed' and wallet_value is not None:
            balances['snowflakes'] = {'value': wallet_value, 'status': 'observed', 'cycle_scope': 'persistent', 'cycle_key': 'wallet'}
        progression_activity = activity.get('progression') if isinstance(activity.get('progression'), dict) else {}
        attention = {'action_required': bool(activity.get('attention_required')), 'pending_reinspection': bool(activity.get('pending_reinspection')), 'manual_attention_required': bool(progression_activity.get('manual_attention_required')), 'classification': _text(activity.get('attention_classification'), 48), 'reason': _text(activity.get('next_action'), 240)}
        accounts[account_hash] = {'display_name': name, 'player_id_last4': suffix, 'rewards': rewards, 'balances': balances, 'attention': attention}
    portal_claims: dict[str, dict[str, Any]] = {}
    for event in preexisting_portal_claims if isinstance(preexisting_portal_claims, list) else []:
        if not isinstance(event, dict):
            continue
        suffix = _text(event.get('player_id_last4'), 4).upper()
        category = _text(event.get('reward_category') or 'reward', 48)
        reward_name = _text(event.get('reward_name') or 'Reward', 120)
        cycle_key = _text(event.get('cycle_key'), 80)
        item_key = sha256(f'{suffix}|{category.casefold()}|{reward_name.casefold()}|{cycle_key}'.encode('utf-8')).hexdigest()
        portal_claims[item_key] = {'player_id_last4': suffix, 'display_name': _text(event.get('display_name') or 'IGN unavailable', 80), 'category': category, 'reward_name': reward_name, 'actor': _text(event.get('actor') or 'attribution_unresolved', 48), 'cycle_key': cycle_key}
    action_required = [row for row in accounts.values() if row['attention'].get('action_required')]
    pending = [row for row in accounts.values() if row['attention'].get('pending_reinspection')]
    manual = [row for row in accounts.values() if row['attention'].get('manual_attention_required')]
    progression_unknown = sum((1 for row in accounts.values() for item in row['rewards'].values() if item.get('category') == 'Progression' and item.get('state') == 'unknown'))
    progression_scanned = len(matched_diagnostic_suffixes)
    progression_complete = int(diagnostics.get('accounts_with_completed_rail_scan', 0) or 0)
    if len(raw_ids) != len(players) or len(raw_ids) != len(set(raw_ids)) or len(accounts) != len(raw_ids) or (len(player_suffixes) != len(set(player_suffixes))):
        raise ValueError('current full-roster snapshot contains missing or duplicate account identities')
    return {'schema_version': SNAPSHOT_VERSION, 'timestamp': _text(timestamp, 60), 'run_label': _text(run_label, 80), 'reset_date': _text(reset_date, 20), 'configured_player_count': len(raw_ids), 'roster_fingerprint': roster_fingerprint(raw_ids), 'accounts': accounts, 'preexisting_portal_claims': portal_claims, 'open_summary': {'action_required_accounts': len(action_required), 'pending_reinspection_accounts': len(pending), 'manual_attention_accounts': len(manual), 'portal_claim_observations': len(portal_claims), 'portal_claim_accounts': len({item['player_id_last4'] for item in portal_claims.values()}), 'progression_diagnostic_accounts': progression_scanned, 'progression_completed_rail_scans': progression_complete, 'progression_unknown_cards': progression_unknown, 'progression_inventory_completeness_established': bool(diagnostics.get('completeness_established'))}}

def _metadata(record: dict[str, Any]) -> dict[str, Any]:
    return {'run_label': _text(record.get('run_label'), 80), 'timestamp': _text(record.get('timestamp'), 60), 'accounts_processed': _int(record.get('accounts_processed')), 'configured_player_count': _int(record.get('configured_player_count'))}

def build_reward_change_report(current_run: Any, current_snapshot: Any, previous_full_run: Any, *, allow_current: bool=True, outstanding_bot_followups: Any=None) -> dict[str, Any]:
    if not allow_current or not _eligible_full_roster(current_run):
        return {'status': 'not_applicable', 'note': 'Only eligible full-roster full_claim runs are compared.'}
    if not isinstance(current_snapshot, dict) or current_snapshot.get('schema_version') != SNAPSHOT_VERSION:
        return {'status': 'baseline_pending', 'note': 'This run did not produce a valid reward-state snapshot.'}
    previous_snapshot = previous_full_run.get('reward_state_snapshot') if isinstance(previous_full_run, dict) else None
    if not isinstance(previous_snapshot, dict) and isinstance(previous_full_run, dict):
        previous_snapshot = decode_reward_state_snapshot(previous_full_run.get('reward_state_snapshot_zlib_b64'))
    if not _eligible_full_roster(previous_full_run) or not isinstance(previous_snapshot, dict):
        return {'status': 'baseline_pending', 'current': _metadata(current_run), 'note': 'No prior full-roster reward snapshot is available. This run will establish the next reward-level baseline.'}
    if previous_snapshot.get('schema_version') != SNAPSHOT_VERSION:
        return {'status': 'baseline_pending', 'current': _metadata(current_run), 'baseline': _metadata(previous_full_run), 'note': 'The previous checkpoint predates reward-level snapshots. A new baseline is required before deltas can be trusted.'}
    if previous_snapshot.get('roster_fingerprint') != current_snapshot.get('roster_fingerprint'):
        return {'status': 'baseline_pending', 'current': _metadata(current_run), 'baseline': _metadata(previous_full_run), 'note': 'The configured account identities changed. No reward-level deltas are shown; this run establishes a new roster baseline.'}
    previous_accounts = previous_snapshot.get('accounts') if isinstance(previous_snapshot.get('accounts'), dict) else {}
    current_accounts = current_snapshot.get('accounts') if isinstance(current_snapshot.get('accounts'), dict) else {}
    changes: list[dict[str, Any]] = []
    balance_changes: list[dict[str, Any]] = []
    new_attention: list[dict[str, Any]] = []
    resolved_attention: list[dict[str, Any]] = []
    evidence_gaps: list[dict[str, Any]] = []
    unchanged_attention = 0
    daily_cycle_rolled = bool(previous_snapshot.get('reset_date') and current_snapshot.get('reset_date') and (previous_snapshot.get('reset_date') != current_snapshot.get('reset_date')))
    for account_hash, current in current_accounts.items():
        if not isinstance(current, dict):
            continue
        previous = previous_accounts.get(account_hash) if isinstance(previous_accounts.get(account_hash), dict) else {}
        label = f"{_text(current.get('display_name') or 'IGN unavailable', 80)} · …{_text(current.get('player_id_last4'), 4)}"
        prev_rewards = previous.get('rewards') if isinstance(previous.get('rewards'), dict) else {}
        curr_rewards = current.get('rewards') if isinstance(current.get('rewards'), dict) else {}
        for reward_key, item in curr_rewards.items():
            if not isinstance(item, dict):
                continue
            old = prev_rewards.get(reward_key) if isinstance(prev_rewards.get(reward_key), dict) else None
            category = _text(item.get('category') or 'Reward', 48)
            scope = _text(item.get('cycle_scope'), 32)
            cycle = _text(item.get('cycle_key'), 80)
            state = _state(item.get('state'))
            old_state = _state(old.get('state')) if old else ''
            if scope in {'daily'} and daily_cycle_rolled:
                continue
            if old and old.get('cycle_key') and cycle and (old.get('cycle_key') != cycle):
                continue
            if state in _NOT_COMPARABLE:
                if old is not None and old_state not in _NOT_COMPARABLE:
                    evidence_gaps.append({'account': label, 'category': category, 'reward': _text(item.get('name') or reward_key), 'last_known_state': old_state, 'current_observation': state or 'not observed'})
                continue
            if old is None:
                if state in _ATTENTION_STATES or item.get('confirmed_this_run') or state in _PORTAL_CLAIMED_STATES:
                    kind = 'newly_observed'
                    changes.append({'kind': kind, 'category': category, 'reward': _text(item.get('name') or reward_key), 'account': label, 'from': 'Not previously observed', 'to': state, 'confirmed_this_run': bool(item.get('confirmed_this_run')), 'detail': _text(item.get('detail'))})
                continue
            if old_state == state:
                continue
            if state in {'unknown', 'unavailable', 'not_checked'}:
                continue
            if item.get('confirmed_this_run'):
                kind = 'confirmed_this_run'
            elif state in _PORTAL_CLAIMED_STATES:
                kind = 'portal_claimed_actor_unverified'
            elif state in _ATTENTION_STATES:
                kind = 'new_or_changed_attention'
            elif old_state in _ATTENTION_STATES and _is_bot_confirmed(category, state, bool(item.get('confirmed_this_run'))):
                kind = 'resolved'
            elif state in _PORTAL_CLAIMED_STATES:
                kind = 'portal_claimed_actor_unverified'
            else:
                kind = 'status_changed'
            changes.append({'kind': kind, 'category': category, 'reward': _text(item.get('name') or reward_key), 'account': label, 'from': old_state or 'Not previously observed', 'to': state, 'confirmed_this_run': bool(item.get('confirmed_this_run')), 'detail': _text(item.get('detail'))})
        prev_balances = previous.get('balances') if isinstance(previous.get('balances'), dict) else {}
        curr_balances = current.get('balances') if isinstance(current.get('balances'), dict) else {}
        # Missing prior reward keys are evidence gaps, never implicit resolutions.
        # A card/offer disappearing from a partial scan is not proof of delivery or expiry.
        for reward_key, old_item in prev_rewards.items():
            if reward_key in curr_rewards or not isinstance(old_item, dict):
                continue
            old_state = _state(old_item.get('state'))
            if old_state in _NOT_COMPARABLE:
                continue
            category = _text(old_item.get('category') or 'Reward', 48)
            scope = _text(old_item.get('cycle_scope'), 32)
            cycle = _text(old_item.get('cycle_key'), 80)
            if scope == 'daily' and daily_cycle_rolled:
                continue
            if scope == 'daily' and cycle and cycle != str(current_snapshot.get('reset_date') or ''):
                continue
            evidence_gaps.append({
                'account': label,
                'category': category,
                'reward': _text(old_item.get('name') or reward_key),
                'last_known_state': old_state,
                'current_observation': 'reward identity not present in current snapshot',
            })
        for key, balance in curr_balances.items():
            if not isinstance(balance, dict):
                continue
            old = prev_balances.get(key) if isinstance(prev_balances.get(key), dict) else None
            value = _int(balance.get('value'))
            old_value = _int(old.get('value')) if old else None
            if value is None or old_value is None or value == old_value:
                continue
            if old and old.get('cycle_key') and balance.get('cycle_key') and (old.get('cycle_key') != balance.get('cycle_key')):
                continue
            balance_changes.append({'metric': key, 'account': label, 'previous': old_value, 'current': value, 'delta': value - old_value})
        prev_attention = previous.get('attention') if isinstance(previous.get('attention'), dict) else {}
        curr_attention = current.get('attention') if isinstance(current.get('attention'), dict) else {}
        was_open = bool(prev_attention.get('action_required') or prev_attention.get('pending_reinspection') or prev_attention.get('manual_attention_required'))
        is_open = bool(curr_attention.get('action_required') or curr_attention.get('pending_reinspection') or curr_attention.get('manual_attention_required'))
        if is_open and was_open:
            unchanged_attention += 1
        elif is_open and (not was_open):
            new_attention.append({'account': label, 'classification': _text(curr_attention.get('classification'), 48), 'manual_attention_required': bool(curr_attention.get('manual_attention_required'))})
        elif was_open and (not is_open):
            resolved_attention.append({'account': label, 'classification': _text(prev_attention.get('classification'), 48)})
    previous_claims = previous_snapshot.get('preexisting_portal_claims') if isinstance(previous_snapshot.get('preexisting_portal_claims'), dict) else {}
    current_claims = current_snapshot.get('preexisting_portal_claims') if isinstance(current_snapshot.get('preexisting_portal_claims'), dict) else {}
    new_portal_claims = []
    for key, item in current_claims.items():
        if key not in previous_claims and isinstance(item, dict):
            new_portal_claims.append({'account': f"{_text(item.get('display_name') or 'IGN unavailable', 80)} · …{_text(item.get('player_id_last4'), 4)}", 'category': _text(item.get('category') or 'Reward', 48), 'reward': _text(item.get('reward_name') or 'Reward', 120)})
    current_open = current_snapshot.get('open_summary') if isinstance(current_snapshot.get('open_summary'), dict) else {}
    previous_open = previous_snapshot.get('open_summary') if isinstance(previous_snapshot.get('open_summary'), dict) else {}
    followups = [item for item in outstanding_bot_followups or [] if isinstance(item, dict)]
    active_issues = []
    for account in current_accounts.values():
        if not isinstance(account, dict):
            continue
        attention_state = account.get('attention') if isinstance(account.get('attention'), dict) else {}
        if not any((attention_state.get(key) for key in ('action_required', 'pending_reinspection', 'manual_attention_required'))):
            continue
        active_issues.append({'account': f"{_text(account.get('display_name') or 'IGN unavailable', 80)} · …{_text(account.get('player_id_last4'), 4)}", 'classification': _text(attention_state.get('classification') or 'Needs review', 48), 'reason': _text(attention_state.get('reason'), 180), 'manual_attention_required': bool(attention_state.get('manual_attention_required')), 'pending_reinspection': bool(attention_state.get('pending_reinspection'))})
    report = {'status': 'available', 'current': _metadata(current_run), 'baseline': _metadata(previous_full_run), 'roster_match': True, 'daily_cycle_rolled': daily_cycle_rolled, 'previous_reset_date': _text(previous_snapshot.get('reset_date'), 20), 'current_reset_date': _text(current_snapshot.get('reset_date'), 20), 'changes': changes[:80], 'balance_changes': balance_changes[:80], 'new_attention': new_attention[:40], 'resolved_attention': resolved_attention[:40], 'unchanged_attention_accounts': unchanged_attention, 'new_portal_claims': new_portal_claims[:40], 'evidence_gaps': evidence_gaps[:40], 'active_issues': active_issues[:60], 'outstanding_bot_followups': [{'account': _text(item.get('player_label') or item.get('account_label') or 'Player · …' + _text(item.get('player_id_last4'), 4), 110), 'category': _text(item.get('category') or item.get('reward_category') or 'Reward', 48), 'reward': _text(item.get('title') or item.get('reward_name') or 'Follow-up', 120), 'status': _text(item.get('status') or 'open', 40), 'reason': _text(item.get('reason') or item.get('detail'), 160)} for item in followups[:40]], 'open_summary': {'action_required_accounts': int(current_open.get('action_required_accounts', 0) or 0), 'pending_reinspection_accounts': int(current_open.get('pending_reinspection_accounts', 0) or 0), 'manual_attention_accounts': int(current_open.get('manual_attention_accounts', 0) or 0), 'portal_claim_observations': int(current_open.get('portal_claim_observations', 0) or 0), 'portal_claim_accounts': int(current_open.get('portal_claim_accounts', 0) or 0), 'progression_diagnostic_accounts': int(current_open.get('progression_diagnostic_accounts', 0) or 0), 'progression_completed_rail_scans': int(current_open.get('progression_completed_rail_scans', 0) or 0), 'progression_unknown_cards': int(current_open.get('progression_unknown_cards', 0) or 0), 'progression_inventory_completeness_established': bool(current_open.get('progression_inventory_completeness_established')), 'outstanding_bot_followups': len(followups)}, 'note': 'Reward-level comparison uses the same SHA-256 roster fingerprint on both eligible full-roster runs. Unknown, unavailable, not-checked and incomplete Progression observations are not treated as claims or resolutions.'}
    if daily_cycle_rolled:
        report['cycle_rollover_note'] = f"Daily/Store reset rolled from {report['previous_reset_date']} to {report['current_reset_date']}; those individual reward states are not compared across reset cycles. Current-run confirmed claims remain in the run totals."
    return report

def render_reward_change_report(report: Any) -> str:
    if not isinstance(report, dict):
        return ''
    status = str(report.get('status') or '')
    if status == 'not_applicable':
        return ''
    if status != 'available':
        note = escape(_text(report.get('note') or 'Reward-level comparison is not available.', 400))
        return f"<section class='v2-section v2-reward-changes' style='border:1px solid #dbe4ef;border-radius:12px;padding:13px;margin:12px 0;background:#fff'><h2 style='margin:0 0 7px;font-size:14px'>Reward-level changes</h2><p style='margin:0;color:#64748b;font-size:12px;line-height:1.5'>{note}</p></section>"
    baseline = report.get('baseline') if isinstance(report.get('baseline'), dict) else {}
    baseline_label = escape(_text(baseline.get('run_label') or 'Previous full-roster run', 80))
    baseline_time = escape(_text(baseline.get('timestamp') or 'Time unavailable', 60))
    changes = report.get('changes') if isinstance(report.get('changes'), list) else []
    balances = report.get('balance_changes') if isinstance(report.get('balance_changes'), list) else []
    new_attention = report.get('new_attention') if isinstance(report.get('new_attention'), list) else []
    resolved_attention = report.get('resolved_attention') if isinstance(report.get('resolved_attention'), list) else []
    new_portal = report.get('new_portal_claims') if isinstance(report.get('new_portal_claims'), list) else []
    lines = []
    for item in changes:
        if not isinstance(item, dict):
            continue
        kind = _text(item.get('kind'), 40).replace('_', ' ').title()
        category = _text(item.get('category') or 'Reward', 48)
        reward = _text(item.get('reward') or 'Reward', 120)
        account = _text(item.get('account') or 'Account', 110)
        before = _text(item.get('from') or '—', 48).replace('_', ' ')
        after = _text(item.get('to') or '—', 48).replace('_', ' ')
        detail = _text(item.get('detail'), 100)
        suffix = f' · {detail}' if detail else ''
        lines.append((f'{kind}: {category} · {reward}', f'{account} · {before} → {after}{suffix}'))
    for item in balances:
        if not isinstance(item, dict):
            continue
        metric = _text(item.get('metric'), 40).replace('_', ' ').title()
        account = _text(item.get('account') or 'Account', 110)
        previous = _int(item.get('previous'))
        current = _int(item.get('current'))
        delta = _int(abs(int(item.get('delta', 0) or 0)))
        sign = '+' if int(item.get('delta', 0) or 0) > 0 else '-'
        lines.append((f'Balance changed: {metric}', f'{account} · {previous} → {current} ({sign}{delta})'))
    for item in new_attention:
        if isinstance(item, dict):
            lines.append(('New attention', f"{_text(item.get('account'), 110)} · {_text(item.get('classification') or 'Needs review', 48)}"))
    for item in resolved_attention:
        if isinstance(item, dict):
            lines.append(('Attention cleared', f"{_text(item.get('account'), 110)} · {_text(item.get('classification') or 'Resolved', 48)}"))
    for item in new_portal:
        if isinstance(item, dict):
            lines.append(('New portal-claimed observation · actor unverified', f"{_text(item.get('category'), 48)} · {_text(item.get('reward'), 120)} · {_text(item.get('account'), 110)}"))
    gaps = report.get('evidence_gaps') if isinstance(report.get('evidence_gaps'), list) else []
    for item in gaps:
        if isinstance(item, dict):
            lines.append(('Prior reward state not verified this run', f"{_text(item.get('category'), 48)} · {_text(item.get('reward'), 120)} · {_text(item.get('account'), 110)} · last known {_text(item.get('last_known_state'), 48)}"))
    rows = []
    for heading, detail in lines[:45]:
        rows.append(f"<div style='padding:7px 0;border-top:1px solid #e2e8f0'><strong style='font-size:11px;color:#172033'>{escape(heading)}</strong><div style='margin-top:2px;font-size:11px;color:#475569;line-height:1.4'>{escape(detail)}</div></div>")
    open_summary = report.get('open_summary') if isinstance(report.get('open_summary'), dict) else {}
    open_parts = []
    for key, label in (('action_required_accounts', 'Action Required'), ('pending_reinspection_accounts', 'Progression pending'), ('manual_attention_accounts', 'Manual holds'), ('outstanding_bot_followups', 'Bot follow-ups')):
        value = int(open_summary.get(key, 0) or 0)
        if value:
            open_parts.append(f'{value} {label}')
    if open_summary.get('portal_claim_observations'):
        open_parts.append(f"{int(open_summary.get('portal_claim_observations', 0) or 0)} portal-claimed observations across {int(open_summary.get('portal_claim_accounts', 0) or 0)} accounts remain attribution-unverified")
    if open_parts:
        open_html = "<div style='margin-top:9px;padding:8px 9px;border-radius:8px;background:#fffbeb;border:1px solid #fde68a;color:#78350f;font-size:11px;line-height:1.45'><strong>Still open (unchanged rewards are summarized, not repeated)</strong><div style='margin-top:3px'>" + escape(' · '.join(open_parts)) + '</div></div>'
    else:
        open_html = "<p style='margin:8px 0 0;color:#166534;font-size:11px'>No open account-level exceptions or bot follow-ups in the current full-roster snapshot.</p>"
    active_issues = report.get('active_issues') if isinstance(report.get('active_issues'), list) else []
    if active_issues:
        issue_rows = []
        for item in active_issues[:20]:
            if not isinstance(item, dict):
                continue
            flags = []
            if item.get('manual_attention_required'):
                flags.append('MANUAL HOLD')
            if item.get('pending_reinspection'):
                flags.append('PENDING INSPECTION')
            reason = _text(item.get('reason'), 140)
            suffix = ' · ' + ', '.join(flags) if flags else ''
            issue_rows.append(f"<div style='padding:4px 0;border-top:1px solid #fde68a'><strong>{escape(_text(item.get('account'), 110))}</strong> · {escape(_text(item.get('classification'), 48))}{escape(suffix)}" + (f"<div style='color:#78350f;font-size:10px'>{escape(reason)}</div>" if reason else '') + '</div>')
        omitted = max(0, len(active_issues) - 20)
        open_html += "<div style='margin-top:5px;padding:7px 9px;border:1px solid #fde68a;border-radius:8px;background:#fffdf6;color:#78350f;font-size:10px'><strong>Account-level exceptions still open</strong>" + ''.join(issue_rows) + (f'<div>+{omitted} additional account(s); full mapping is in Copy Report.</div>' if omitted else '') + '</div>'
    followup_items = report.get('outstanding_bot_followups') if isinstance(report.get('outstanding_bot_followups'), list) else []
    if followup_items:
        followup_rows = []
        for item in followup_items[:12]:
            if not isinstance(item, dict):
                continue
            followup_rows.append(f"<div style='padding:4px 0;border-top:1px solid #e2e8f0'><strong>{escape(_text(item.get('account'), 110))}</strong> · {escape(_text(item.get('category'), 48))} · {escape(_text(item.get('reward'), 100))}" + (f"<div style='color:#78350f;font-size:10px'>{escape(_text(item.get('reason'), 130))}</div>" if item.get('reason') else '') + '</div>')
        open_html += "<div style='margin-top:5px;padding:7px 9px;border:1px solid #fde68a;border-radius:8px;background:#fffdf6;color:#78350f;font-size:10px'><strong>Outstanding bot follow-ups</strong>" + ''.join(followup_rows) + (f'<div>+{len(followup_items) - 12} more follow-up(s); full mapping is in Copy Report.</div>' if len(followup_items) > 12 else '') + '</div>'
    rollover = escape(_text(report.get('cycle_rollover_note'), 300))
    rollover_html = f"<p style='margin:7px 0 0;color:#64748b;font-size:10px;line-height:1.4'>{rollover}</p>" if rollover else ''
    diag_note = ''
    diag_accounts = int(open_summary.get('progression_diagnostic_accounts', 0) or 0)
    diag_complete = int(open_summary.get('progression_completed_rail_scans', 0) or 0)
    diag_unknown = int(open_summary.get('progression_unknown_cards', 0) or 0)
    inventory_complete = bool(open_summary.get('progression_inventory_completeness_established'))
    if diag_accounts:
        diag_note = f'Progression diagnostic evidence: {diag_complete}/{diag_accounts} captured-rail scans complete; {diag_unknown} Unknown card classification(s). ' + ('Inventory completeness established for the inspected rail.' if inventory_complete else 'Reward inventory/delivery completeness is not established.')
        diag_note = f"<p style='margin:7px 0 0;color:#92400e;font-size:10px;line-height:1.4'>{escape(diag_note)}</p>"
    summary_line = f'{len(changes)} reward status change(s) · {len(balances)} balance change(s) · {len(new_attention)} newly opened attention item(s) · {len(resolved_attention)} attention item(s) cleared · {len(gaps)} prior reward state(s) not verified this run'
    if not lines:
        rows_html = "<p style='margin:7px 0 0;color:#166534;font-size:11px'>No reward-level, balance, or attention changes were detected since the previous eligible full-roster run.</p>"
    else:
        rows_html = ''.join(rows)
    return f"<section class='v2-section v2-reward-changes' style='border:1px solid #dbe4ef;border-radius:12px;padding:13px;margin:12px 0;background:#fff'><h2 style='margin:0 0 6px;font-size:14px'>Reward-level changes</h2><p style='margin:0;color:#64748b;font-size:10px'>Compared with {baseline_label} · {baseline_time}</p><p style='margin:7px 0 0;color:#334155;font-size:11px'><strong>{escape(summary_line)}</strong></p>{rollover_html}{rows_html}{open_html}{diag_note}<p style='margin:7px 0 0;color:#64748b;font-size:10px'>Unchanged reward history and complete account-level detail remain in the downloadable Copy Report.</p></section>"
