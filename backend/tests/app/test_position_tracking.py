import copy
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError

from app import automation_store as storage, practice_broker as broker, position_tracking as tracking, practice_execution as execution
from app.models import PracticeExecutionDecision


@pytest.fixture
def position(monkeypatch):
    monkeypatch.setenv('OANDA_TRADING_ENVIRONMENT', 'practice')
    monkeypatch.setenv('OANDA_TRADING_ACCOUNT_ID', 'account')
    monkeypatch.setenv('OANDA_TRADING_API_TOKEN', 'test-only-token')
    monkeypatch.setenv('AUTO_PRACTICE_ENABLED', 'false')
    monkeypatch.setenv('AUTOMATION_OWNER_ID', 'owner')
    decision = {'request_id': 'attempt', 'trade_id': '99', 'account_id': 'account', 'environment': 'practice',
                'symbol': 'XAU', 'evaluated_at': '2026-01-01T00:00:00Z', 'status': 'OPEN', 'approved': True,
                'order_placed': True, 'currency': 'SGD', 'intent': {'symbol': 'XAU_USD'}}
    trade = {'id': '99', 'state': 'OPEN', 'instrument': 'XAU_USD', 'price': '2001.25', 'initialUnits': '0.2',
             'currentUnits': '0.2', 'unrealizedPL': '-1.23', 'realizedPL': '0', 'financing': '-0.02',
             'stopLossOrder': {'state': 'PENDING', 'price': '1990.00'},
             'takeProfitOrder': {'state': 'PENDING', 'price': '2030.00'}}
    calls, writes = [], []
    def request(method, path, **kwargs):
        calls.append((method, path))
        assert method == 'GET'
        assert path == '/trades/99'
        return {'trade': copy.deepcopy(trade)}
    def save(user, original, snapshot, status, warning=None):
        writes.append((copy.deepcopy(snapshot), status, warning))
        return True
    monkeypatch.setattr(broker, 'request', request)
    monkeypatch.setattr(storage, 'save_trade_snapshot', save)
    return decision, trade, calls, writes


def test_read_only_refresh_persists_broker_fill_protection_and_profit_without_execution_enabled(position):
    decision, trade, calls, writes = position
    result = tracking.refresh_trade('owner', decision)
    snapshot = result['broker_trade']
    assert snapshot['price'] == '2001.25'
    assert snapshot['stop_loss'] == '1990.00'
    assert snapshot['take_profit'] == '2030.00'
    assert snapshot['unrealizedPL'] == '-1.23'
    assert snapshot['realizedPL'] == '0'
    assert snapshot['currentUnits'] == '0.2'
    assert snapshot['refreshed_at']
    assert len(writes) == 1
    assert calls == [('GET', '/trades/99')]
    assert broker.execution_config.enabled() is False


def test_missing_profit_is_not_replaced_by_an_assumed_zero(position):
    decision, trade, _, _ = position
    trade.pop('unrealizedPL')
    assert tracking.refresh_trade('owner', decision)['broker_trade']['unrealizedPL'] is None


@pytest.mark.parametrize('change', ['account', 'environment', 'instrument', 'trade_id'])
def test_unrelated_positions_are_never_adopted(position, change):
    decision, trade, calls, writes = position
    if change in ('account', 'environment'):
        decision['account_id' if change == 'account' else 'environment'] = 'other'
    elif change == 'instrument':
        trade['instrument'] = 'EUR_USD'
    else:
        trade['id'] = '100'
    with pytest.raises(ValueError):
        tracking.refresh_trade('owner', decision)
    assert not writes
    if change in ('account', 'environment'):
        assert not calls


@pytest.mark.parametrize('value', ['NaN', 'Infinity', 'not-a-number'])
def test_malformed_broker_profit_is_not_persisted_or_presented_as_current(position, value):
    decision, trade, _, writes = position
    trade['unrealizedPL'] = value
    with pytest.raises(ValueError):
        tracking.refresh_trade('owner', decision)
    assert not writes


def test_a_missing_stop_becomes_needs_review_without_submitting_an_order(position):
    decision, trade, calls, writes = position
    trade.pop('stopLossOrder')
    result = tracking.refresh_trade('owner', decision)
    assert result['status'] == 'NEEDS_REVIEW'
    assert 'protective stop' in result['status_warning']
    assert calls == [('GET', '/trades/99')]


def test_cancelled_take_profit_is_not_shown_as_active(position):
    decision, trade, _, _ = position
    trade['takeProfitOrder']['state'] = 'CANCELLED'
    result = tracking.refresh_trade('owner', decision)
    assert result['broker_trade']['take_profit'] is None
    assert result['status'] == 'NEEDS_REVIEW'


def test_regular_polling_never_clears_an_unresolved_execution(position):
    decision, trade, _, _ = position
    decision['status'] = 'NEEDS_REVIEW'
    assert tracking.refresh_trade('owner', decision)['status'] == 'NEEDS_REVIEW'
    assert tracking.refresh_trade('owner', decision, reconcile=True)['status'] == 'OPEN'


def test_closed_trade_retains_realized_result_but_has_no_active_orders(position):
    decision, trade, _, _ = position
    trade.update(state='CLOSED', currentUnits='0', unrealizedPL='0', realizedPL='2.50', closeTime='2026-01-02T00:00:00Z')
    trade['stopLossOrder']['state'] = 'CANCELLED'
    trade['takeProfitOrder']['state'] = 'FILLED'
    result = tracking.refresh_trade('owner', decision)
    assert result['status'] == 'CLOSED'
    assert result['broker_trade']['stop_loss'] is None
    assert result['broker_trade']['take_profit'] is None
    assert result['broker_trade']['realizedPL'] == '2.50'


def test_broker_failure_retains_last_known_values_and_reports_staleness(position, monkeypatch):
    decision, trade, _, writes = position
    decision['broker_trade'] = {'unrealizedPL': '1.00', 'refreshed_at': '2026-01-01T00:00:00Z'}
    monkeypatch.setattr(broker, 'trade_status', lambda _: (_ for _ in ()).throw(TimeoutError('broker timeout')))
    rows, errors = tracking.refresh_positions('owner', [decision])
    assert errors == ['attempt']
    assert rows[0]['broker_trade']['unrealizedPL'] == '1.00'
    assert 'last known, not current' in rows[0]['status_warning']
    assert not writes


def test_concurrent_write_does_not_replace_another_execution_state(position, monkeypatch):
    decision, trade, _, _ = position
    monkeypatch.setattr(storage, 'save_trade_snapshot', lambda *args: False)
    with pytest.raises(ValueError, match='concurrently'):
        tracking.refresh_trade('owner', decision)
    assert 'broker_trade' not in decision


def test_old_open_positions_remain_visible_beyond_recent_audit_limit(position, monkeypatch):
    decision, _, _, _ = position
    recent = [{**decision, 'request_id': str(i), 'status': 'BLOCKED', 'trade_id': None,
               'evaluated_at': '2026-02-01T00:00:00Z'} for i in range(101)]
    monkeypatch.setattr(storage, 'listing', lambda *args: recent + [decision])
    assert decision in execution.history('owner', limit=100, include_open=True)
    assert len(execution.history('owner', limit=100)) == 100


def test_unresolved_attempt_remains_visible_even_without_a_trade_id(position, monkeypatch):
    decision, _, _, _ = position
    unresolved = {**decision, 'status': 'SUBMITTING', 'trade_id': None}
    recent = [{**decision, 'request_id': str(i), 'status': 'BLOCKED', 'trade_id': None,
               'evaluated_at': '2026-02-01T00:00:00Z'} for i in range(101)]
    monkeypatch.setattr(storage, 'listing', lambda *args: recent + [unresolved])
    assert unresolved in execution.history('owner', limit=100, include_open=True)


def test_atomic_snapshot_update_is_conditional_and_does_not_replace_the_intent(monkeypatch):
    calls = []
    monkeypatch.setattr(storage, 'table', lambda: SimpleNamespace(update_item=lambda **kwargs: calls.append(kwargs)))
    decision = {'request_id': 'attempt', 'status': 'OPEN', 'trade_id': '99', 'broker_trade': {'refreshed_at': 'earlier'}}
    assert storage.save_trade_snapshot('owner', decision, {'refreshed_at': 'later'}, 'CLOSED')
    assert 'broker_trade.refreshed_at = :previous' in calls[0]['ConditionExpression']
    assert '#status = :expected' in calls[0]['ConditionExpression']
    assert 'intent' not in calls[0]['UpdateExpression']


def test_snapshot_conflict_is_reported_without_retrying_a_broker_mutation(monkeypatch):
    def update(**kwargs):
        raise ClientError({'Error': {'Code': 'ConditionalCheckFailedException'}}, 'UpdateItem')
    monkeypatch.setattr(storage, 'table', lambda: SimpleNamespace(update_item=update))
    assert storage.save_trade_snapshot('owner', {'request_id': 'attempt', 'status': 'OPEN', 'trade_id': '99'}, {}, 'CLOSED') is False
