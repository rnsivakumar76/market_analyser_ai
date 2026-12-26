from . import automation_store as storage, practice_broker as broker, execution_config


TRACKED_STATES = ('OPEN', 'FILLED', 'NEEDS_REVIEW', 'CLOSE_WHEN_TRADEABLE')


def refresh_trade(user_id, decision, reconcile=False):
    account_id, _ = broker.configuration()
    if decision.get('account_id') != account_id or decision.get('environment', 'practice') != execution_config.environment():
        raise ValueError('Position belongs to a different broker account or environment')
    trade = broker.trade_status(decision['trade_id'])
    expected = (decision.get('intent') or {}).get('symbol')
    if str(trade.get('id')) != str(decision['trade_id']) or not expected or trade.get('instrument') != expected:
        raise ValueError('Broker position does not match the recorded execution intent')
    status = trade['state']
    warning = None
    if status in ('OPEN', 'CLOSE_WHEN_TRADEABLE') and not trade['has_protective_stop']:
        status = 'NEEDS_REVIEW'
        warning = 'Open trade has no confirmed active protective stop. Check OANDA immediately.'
    elif status in ('OPEN', 'CLOSE_WHEN_TRADEABLE') and trade.get('take_profit_state') != 'PENDING':
        status = 'NEEDS_REVIEW'
        warning = 'Open trade has no confirmed active take-profit order. Check OANDA before resuming entries.'
    elif decision['status'] == 'NEEDS_REVIEW' and not reconcile:
        status = 'NEEDS_REVIEW'
        warning = 'Broker details refreshed; explicit reconciliation is still required before further entries.'
    if not storage.save_trade_snapshot(user_id, decision, trade, status, warning):
        raise ValueError('Position status changed concurrently; refresh again before relying on this snapshot')
    decision.update(broker_trade=trade, status=status)
    if warning:
        decision['status_warning'] = warning
    else:
        decision.pop('status_warning', None)
        if reconcile and status != 'NEEDS_REVIEW':
            decision.pop('execution_blocked', None)
    return decision


def refresh_positions(user_id, decisions=None):
    decisions = storage.scoped_listing(user_id, 'ATTEMPT#') if decisions is None else decisions
    errors = []
    for decision in decisions:
        if not decision.get('trade_id') or decision.get('status') not in TRACKED_STATES:
            continue
        if decision.get('environment', 'practice') != execution_config.environment():
            continue
        try:
            refresh_trade(user_id, decision)
        except Exception as exc:
            decision['status_warning'] = 'Broker refresh failed; displayed values are last known, not current. ' + str(exc)
            errors.append(decision['request_id'])
    return decisions, errors
