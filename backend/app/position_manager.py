import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN, ROUND_UP

from domain.constants import MANAGEMENT_POLICY_VERSION, MANAGEMENT_TRAIL_START_R
from domain.trading.management import favorable_r, target_reached
from .analyzers.trade_plan_builder import build_managed_stop
from .models import TradePlan
from . import automation_store as storage, practice_broker as broker, execution_config
from .practice_execution import require_owner


UNRESOLVED = ('SUBMITTING', 'NEEDS_REVIEW')
FINAL = ('CONFIRMED', 'RECONCILED', 'REJECTED')


def enabled():
    return execution_config.management_enabled()


def identity(user_id, request_id):
    require_owner(user_id)
    request_id = uuid.UUID(request_id).hex
    decision = storage.scoped_get(user_id, f'ATTEMPT#{request_id}')
    account, _ = broker.configuration()
    if not decision or not decision.get('trade_id') or decision.get('account_id') != account or decision.get('environment') != execution_config.environment():
        raise ValueError('Only recorded positions on the configured account may be managed')
    trade = broker.trade_status(decision['trade_id'])
    if trade['id'] != decision['trade_id'] or trade['instrument'] != decision['intent']['symbol']:
        raise ValueError('Broker trade does not match recorded intent')
    return decision, trade


def actions(user_id):
    return storage.scoped_listing(user_id, 'ACTION#')


def unresolved(user_id):
    return any(item.get('state') in UNRESOLVED for item in actions(user_id))


def action_id(request_id, kind, value=''):
    return uuid.uuid5(uuid.NAMESPACE_URL, f'managed:{request_id}:{kind}:{value}').hex


def achieved(action, trade):
    payload = action['payload']
    if action['kind'] == 'STOP':
        stop = trade.get('stop_loss')
        if trade['state'] == 'CLOSED':
            return True
        if not stop or not trade.get('has_protective_stop'):
            return False
        return float(stop) >= payload['stop'] if payload['direction'] == 'long' else float(stop) <= payload['stop']
    remaining = abs(Decimal(trade['currentUnits']))
    return trade['state'] == 'CLOSED' if payload['units'] == 'ALL' else remaining <= Decimal(str(payload['expected_remaining']))


def perform(user_id, request_id, key, kind, units='ALL', stop=None, expected_units=None):
    require_owner(user_id)
    if kind not in ('CLOSE', 'TP1', 'TP2', 'STOP'):
        raise ValueError('Unknown managed-position action')
    if not enabled():
        raise ValueError('Position management is disabled on the server')
    account, _ = broker.configuration()
    with storage.account_lock(account) as verify:
        existing = storage.scoped_get(user_id, f'ACTION#{key}')
        if existing:
            if existing['request_id'] != request_id or existing['kind'] != kind or existing['account_id'] != account or existing['environment'] != execution_config.environment():
                raise ValueError('Action identifier belongs to a different request')
            return existing
        if unresolved(user_id):
            raise ValueError('Reconcile the unresolved management action before another broker change')
        decision, trade = identity(user_id, request_id)
        if trade['state'] != 'OPEN':
            raise ValueError('Trade is not open; reconcile before managing it')
        market = broker.management_market(decision['symbol'])
        if market['instrument'] != trade['instrument']:
            raise ValueError('Managed instrument mismatch')
        direction = decision['intent']['direction']
        if (float(trade['currentUnits']) > 0) != (direction == 'long'):
            raise ValueError('Managed direction mismatch')
        metadata = market['metadata']
        if expected_units is not None and abs(Decimal(trade['currentUnits'])) != Decimal(str(expected_units)):
            raise ValueError('Position size changed before the partial exit; reconcile first')
        payload = {'units': units, 'direction': direction, 'before_units': str(abs(Decimal(trade['currentUnits'])))}
        if kind == 'STOP':
            if not decision.get('management_authorized') or decision.get('management_policy_version') != MANAGEMENT_POLICY_VERSION:
                raise ValueError('This trade has not authorized automatic stop management')
            quantum = Decimal(1).scaleb(-int(metadata['displayPrecision']))
            stop = float(Decimal(str(stop)).quantize(quantum, rounding=ROUND_DOWN if direction == 'long' else ROUND_UP))
            current = trade.get('stop_loss')
            mark = market['bid'] if direction == 'long' else market['ask']
            if not current or (not float(current) < stop < mark if direction == 'long' else not mark < stop < float(current)):
                raise ValueError('A stop change must tighten protection and remain beyond the executable quote')
            payload.update(stop=stop, previous_stop=float(current), initial_stop=decision['intent']['stop_loss'])
            body = {'stopLoss': {'price': format(Decimal(str(stop)), 'f'), 'timeInForce': 'GTC'}}
            suffix = f"/trades/{trade['id']}/orders"
        else:
            if units != 'ALL':
                amount = Decimal(str(units))
                quantum = Decimal(1).scaleb(-int(metadata['tradeUnitsPrecision']))
                if amount <= 0 or amount != amount.quantize(quantum) or amount < Decimal(metadata['minimumTradeSize']) or amount >= Decimal(str(payload['before_units'])):
                    raise ValueError('Partial-close units are invalid for this broker trade')
                payload['expected_remaining'] = str(Decimal(payload['before_units']) - amount)
                if Decimal(str(payload['expected_remaining'])) < Decimal(metadata['minimumTradeSize']):
                    raise ValueError('Partial close would leave less than the minimum trade size')
            body = {'units': str(units)}
            suffix = f"/trades/{trade['id']}/close"
        record = {'action_id': key, 'request_id': request_id, 'trade_id': trade['id'], 'account_id': account,
                  'environment': execution_config.environment(), 'kind': kind, 'state': 'SUBMITTING',
                  'created_at': datetime.now(timezone.utc).isoformat(), 'payload': payload}
        if not storage.claim_action(user_id, record):
            return storage.scoped_get(user_id, f'ACTION#{key}')
        try:
            verify()
            response = broker.request('PUT', suffix, management=True, json=body)
            transaction = response.get('stopLossOrderTransaction') if kind == 'STOP' else response.get('orderFillTransaction')
            if transaction and transaction.get('id'):
                record['transaction_id'] = str(transaction['id'])
            refreshed = broker.trade_status(trade['id'])
            if not transaction or not achieved(record, refreshed):
                raise ValueError('Broker outcome requires explicit reconciliation; do not resubmit')
            record['state'] = 'CONFIRMED'
        except Exception:
            record.update(state='NEEDS_REVIEW', reason='Broker change may have occurred. Reconcile this action; never retry blindly.')
        storage.update_action(user_id, record)
        return record


def reconcile_action(user_id, key):
    require_owner(user_id)
    account, _ = broker.configuration()
    with storage.account_lock(account):
        record = storage.scoped_get(user_id, f'ACTION#{key}')
        if not record or record['account_id'] != account or record['environment'] != execution_config.environment():
            raise ValueError('Management action is not on the configured account')
        if record['state'] in FINAL:
            return record
        _, trade = identity(user_id, record['request_id'])
        if not achieved(record, trade):
            raise ValueError('Requested effect is not confirmed; leave under review and inspect OANDA. No retry is authorized.')
        previous = record['state']
        record.update(state='RECONCILED', reason='Broker confirms the requested effect or position closure; attribution to this request is not assumed.')
        storage.update_action(user_id, record, expected=previous)
        return record


def manage_trade(user_id, decision):
    policy = decision.get('management') or {}
    if not (enabled() and policy.get('enabled') and decision.get('management_authorized') and decision.get('management_policy_version') == MANAGEMENT_POLICY_VERSION):
        return
    decision, trade = identity(user_id, decision['request_id'])
    if trade['state'] != 'OPEN' or decision.get('status') == 'NEEDS_REVIEW':
        return
    if not trade.get('has_protective_stop') or not trade.get('stop_loss') or trade.get('take_profit_state') != 'PENDING':
        raise ValueError('Managed trade must retain confirmed broker-held fixed stop and take-profit protection')
    market = broker.management_market(decision['symbol'])
    direction = decision['intent']['direction']
    mark = market['bid'] if direction == 'long' else market['ask']
    initial = float(trade['price'])
    initial_stop = decision['intent']['stop_loss']
    progress = favorable_r(initial, initial_stop, mark, direction)
    done = {item['kind']: item for item in actions(user_id) if item['request_id'] == decision['request_id'] and item['state'] in FINAL and item['state'] != 'REJECTED'}
    if 'CLOSE' in done:
        return
    if policy.get('partial_exits'):
        exit_units = decision['exit_units']
        expected = abs(Decimal(trade['initialUnits'])) - sum((Decimal(str(done[key]['payload']['units'])) for key in ('TP1', 'TP2') if key in done), Decimal(0))
        if expected != abs(Decimal(trade['currentUnits'])):
            raise ValueError('Unexpected position size; manual reconciliation is required before further automated exits')
        for index, kind in enumerate(('TP1', 'TP2')):
            if kind not in done and target_reached(mark, decision['canonical_plan'][f'take_profit_{index + 1}'], direction):
                return perform(user_id, decision['request_id'], action_id(decision['request_id'], kind), kind, units=exit_units[index], expected_units=expected)
    if policy.get('break_even'):
        candle = {}
        if policy.get('trailing') and progress >= MANAGEMENT_TRAIL_START_R:
            candle = broker.management_market(decision['symbol'], decision['mode'])
        proposal = build_managed_stop(TradePlan(**decision['canonical_plan']), initial, float(trade['stop_loss']), mark,
                                      atr=candle.get('atr'), candle_close=candle.get('candle_close'), precision=market['metadata']['displayPrecision'])
        if proposal is not None:
            return perform(user_id, decision['request_id'], action_id(decision['request_id'], 'STOP', str(proposal.stop_loss)), 'STOP', stop=proposal.stop_loss)


def run_cycle(user_id):
    if not enabled() or unresolved(user_id):
        return
    blocked = []
    for decision in storage.scoped_listing(user_id, 'ATTEMPT#'):
        if decision.get('trade_id') and decision.get('status') in ('OPEN', 'FILLED') and decision.get('environment') == execution_config.environment():
            try:
                manage_trade(user_id, decision)
                if decision.get('management_warning'):
                    storage.save_management_warning(user_id, decision, None)
            except Exception:
                blocked.append(decision['request_id'])
                storage.save_management_warning(user_id, decision, 'Management check blocked. Verify broker protection, quote/candle freshness and position size. Existing broker protection was not intentionally removed.')
            if unresolved(user_id):
                break
    return {'blocked': bool(blocked), 'request_ids': blocked}
