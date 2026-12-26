import copy
from contextlib import contextmanager

import pytest

from app import position_manager as manager, automation_store as storage, practice_broker as broker
from domain.constants import MANAGEMENT_POLICY_VERSION


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv('AUTOMATION_OWNER_ID', 'owner')
    monkeypatch.setenv('OANDA_TRADING_ENVIRONMENT', 'practice')
    monkeypatch.setenv('POSITION_MANAGEMENT_ENABLED', 'true')
    request_id = 'a' * 32
    decision = {'request_id': request_id, 'trade_id': '42', 'account_id': 'account', 'environment': 'practice',
                'symbol': 'EURUSD', 'status': 'OPEN', 'mode': 'short_term',
                'intent': {'symbol': 'EUR_USD', 'direction': 'long', 'stop_loss': 90, 'units': 100},
                'management': {'enabled': True, 'break_even': True, 'trailing': True, 'partial_exits': True},
                'management_policy_version': MANAGEMENT_POLICY_VERSION, 'management_authorized': True,
                'canonical_plan': {'direction': 'long', 'entry': 100, 'stop_loss': 90, 'risk_reward': 3,
                                   'take_profit_1': 110, 'take_profit_2': 120, 'take_profit_3': 130}, 'exit_units': [50, 25, 25]}
    trade = {'id': '42', 'instrument': 'EUR_USD', 'state': 'OPEN', 'price': '100', 'currentUnits': '100',
             'initialUnits': '100', 'has_protective_stop': True, 'stop_loss': '90', 'take_profit_state': 'PENDING'}
    records = {}
    calls = []
    market = {'instrument': 'EUR_USD', 'bid': 111, 'ask': 112,
              'metadata': {'tradeUnitsPrecision': 0, 'minimumTradeSize': '1', 'displayPrecision': 2}}

    @contextmanager
    def lock(account):
        yield lambda: None

    def claim(owner, item):
        key = item['action_id']
        if key in records:
            return False
        records[key] = copy.deepcopy(item)
        return True

    def update(owner, item, expected='SUBMITTING'):
        assert records[item['action_id']]['state'] == expected
        records[item['action_id']] = copy.deepcopy(item)

    def submit(method, suffix, **kwargs):
        calls.append((method, suffix, kwargs))
        if suffix.endswith('/close'):
            units = kwargs['json']['units']
            trade['currentUnits'] = '0' if units == 'ALL' else str(float(trade['currentUnits']) - float(units))
            if trade['currentUnits'] == '0':
                trade['state'] = 'CLOSED'
            return {'orderFillTransaction': {'id': '77'}}
        trade['stop_loss'] = kwargs['json']['stopLoss']['price']
        return {'stopLossOrderTransaction': {'id': '78'}}

    monkeypatch.setattr(storage, 'account_lock', lock)
    monkeypatch.setattr(storage, 'get', lambda owner, key: copy.deepcopy(decision if key.startswith('ATTEMPT#') else records.get(key.removeprefix('ACTION#'))))
    monkeypatch.setattr(storage, 'listing', lambda owner, prefix: list(copy.deepcopy(records).values()) if prefix == 'ACTION#' else [decision])
    monkeypatch.setattr(storage, 'claim_action', claim)
    monkeypatch.setattr(storage, 'update_action', update)
    monkeypatch.setattr(broker, 'configuration', lambda: ('account', 'unused'))
    monkeypatch.setattr(broker, 'trade_status', lambda key: copy.deepcopy(trade))
    monkeypatch.setattr(broker, 'management_market', lambda *args: copy.deepcopy(market))
    monkeypatch.setattr(broker, 'request', submit)
    return decision, trade, records, calls, market


def test_close_is_idempotent_and_only_targets_recorded_trade(setup):
    decision, trade, records, calls, _ = setup
    key = 'b' * 32
    assert manager.perform('owner', decision['request_id'], key, 'CLOSE')['state'] == 'CONFIRMED'
    assert manager.perform('owner', decision['request_id'], key, 'CLOSE')['state'] == 'CONFIRMED'
    assert len(calls) == 1
    assert calls[0][1] == '/trades/42/close'
    assert trade['state'] == 'CLOSED'


def test_timeout_after_partial_close_is_never_retried_and_requires_reconciliation(setup, monkeypatch):
    decision, trade, records, calls, _ = setup
    def timeout(*args, **kwargs):
        calls.append('timeout')
        trade['currentUnits'] = '50'
        raise TimeoutError()
    monkeypatch.setattr(broker, 'request', timeout)
    key = manager.action_id(decision['request_id'], 'TP1')
    assert manager.perform('owner', decision['request_id'], key, 'TP1', units=50)['state'] == 'NEEDS_REVIEW'
    assert manager.perform('owner', decision['request_id'], key, 'TP1', units=50)['state'] == 'NEEDS_REVIEW'
    with pytest.raises(ValueError, match='unresolved'):
        manager.perform('owner', decision['request_id'], 'c' * 32, 'CLOSE')
    assert manager.reconcile_action('owner', key)['state'] == 'RECONCILED'
    assert calls == ['timeout']


def test_unproven_timeout_stays_under_review(setup, monkeypatch):
    decision, _, _, _, _ = setup
    monkeypatch.setattr(broker, 'request', lambda *args, **kwargs: (_ for _ in ()).throw(TimeoutError()))
    key = 'b' * 32
    manager.perform('owner', decision['request_id'], key, 'CLOSE')
    with pytest.raises(ValueError, match='not confirmed'):
        manager.reconcile_action('owner', key)


def test_stop_never_widens_and_checks_broker_after_update(setup):
    decision, trade, _, calls, _ = setup
    with pytest.raises(ValueError, match='tighten'):
        manager.perform('owner', decision['request_id'], 'b' * 32, 'STOP', stop=89)
    assert not calls
    result = manager.perform('owner', decision['request_id'], 'c' * 32, 'STOP', stop=100)
    assert result['state'] == 'CONFIRMED'
    assert trade['stop_loss'] == '100.0'
    assert calls[0][2]['json'] == {'stopLoss': {'price': '100.0', 'timeInForce': 'GTC'}}


@pytest.mark.parametrize('change', ['account', 'instrument', 'owner'])
def test_unrelated_account_trade_or_user_cannot_be_managed(setup, change):
    decision, trade, _, calls, _ = setup
    user = 'owner'
    if change == 'account':
        decision['account_id'] = 'other'
    elif change == 'instrument':
        trade['instrument'] = 'GBP_USD'
    else:
        user = 'other'
    with pytest.raises(ValueError):
        manager.perform(user, decision['request_id'], 'b' * 32, 'CLOSE')
    assert not calls


def test_legacy_positions_never_silently_inherit_management(setup):
    decision, _, _, calls, _ = setup
    decision.pop('management_authorized')
    manager.manage_trade('owner', decision)
    assert not calls


def test_partial_exit_occurs_once_and_protection_remains(setup):
    decision, trade, _, calls, market = setup
    manager.manage_trade('owner', decision)
    assert float(trade['currentUnits']) == 50
    assert trade['has_protective_stop']
    manager.manage_trade('owner', decision)
    assert len([call for call in calls if call[1].endswith('/close')]) == 1
    market['bid'] = 121
    manager.manage_trade('owner', decision)
    assert float(trade['currentUnits']) == 25


def test_management_continues_when_new_entries_are_disabled(setup, monkeypatch):
    monkeypatch.setenv('AUTO_PRACTICE_ENABLED', 'false')
    manager.run_cycle('owner')
    assert setup[3]


def test_disabled_management_never_sends_broker_changes(setup, monkeypatch):
    monkeypatch.setenv('POSITION_MANAGEMENT_ENABLED', 'false')
    manager.run_cycle('owner')
    assert not setup[3]


def test_fractional_partial_confirmation_uses_decimal_quantities():
    record = {'kind': 'TP1', 'payload': {'units': '0.1', 'expected_remaining': '0.2'}}
    assert manager.achieved(record, {'state': 'OPEN', 'currentUnits': '0.20000000'})
    assert not manager.achieved(record, {'state': 'OPEN', 'currentUnits': '0.20000001'})


def test_preflight_failure_is_visible_and_blocks_entries_without_a_broker_write(setup, monkeypatch):
    decision, trade, _, calls, _ = setup
    trade['has_protective_stop'] = False
    warnings = []
    monkeypatch.setattr(storage, 'save_management_warning', lambda owner, row, message: warnings.append(message))
    result = manager.run_cycle('owner')
    assert result['blocked']
    assert result['request_ids'] == [decision['request_id']]
    assert 'Management check blocked' in warnings[0]
    assert not calls


def test_partial_exit_rechecks_units_inside_the_account_lock(setup):
    decision, trade, _, calls, _ = setup
    trade['currentUnits'] = '75'
    with pytest.raises(ValueError, match='size changed'):
        manager.perform('owner', decision['request_id'], 'b' * 32, 'TP1', units=50, expected_units=100)
    assert not calls
