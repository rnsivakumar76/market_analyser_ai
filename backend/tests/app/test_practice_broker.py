import copy
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app import practice_broker as broker


@pytest.fixture
def broker_data(monkeypatch):
    monkeypatch.setenv('OANDA_TRADING_ENVIRONMENT', 'practice')
    monkeypatch.setenv('OANDA_TRADING_ACCOUNT_ID', 'practice-id')
    monkeypatch.setenv('OANDA_TRADING_API_TOKEN', 'test-token')
    data = {
        '/summary': {'account': {'id': 'practice-id', 'currency': 'SGD', 'balance': '10000', 'NAV': '10000',
                                'unrealizedPL': '0', 'marginAvailable': '9000', 'lastTransactionID': '1', 'openTradeCount': 0, 'pendingOrderCount': 0}},
        '/openTrades': {'trades': []}, '/pendingOrders': {'orders': []},
        '/instruments': {'instruments': [{'name': 'EUR_USD', 'displayPrecision': 5, 'tradeUnitsPrecision': 0,
                                         'minimumTradeSize': '1', 'maximumOrderUnits': '100000'}]},
        '/pricing': {'prices': [{'instrument': 'EUR_USD', 'status': 'tradeable', 'time': datetime.now(timezone.utc).isoformat(),
                                'bids': [{'price': '1.1'}], 'asks': [{'price': '1.1001'}]}],
                     'homeConversions': [{'currency': 'USD', 'accountLoss': '1.35'}]},
        '/transactions': {'pages': []},
    }
    monkeypatch.setattr(broker, 'request', lambda method, path, **kwargs: copy.deepcopy(data[path]))
    return data


def test_account_currency_conversion_is_required_and_used(broker_data):
    result = broker.snapshot('EURUSD')
    assert result['currency'] == 'SGD'
    assert result['conversion'] == 1.35
    assert result['instrument'] == 'EUR_USD'


@pytest.mark.parametrize('change', ['missing_conversion', 'stale_quote', 'market_closed', 'pending_entry', 'missing_stop', 'incomplete_transactions'])
def test_incomplete_broker_state_fails_closed(broker_data, change):
    data = broker_data
    if change == 'missing_conversion':
        data['/pricing']['homeConversions'] = []
    elif change == 'stale_quote':
        data['/pricing']['prices'][0]['time'] = '2000-01-01T00:00:00Z'
    elif change == 'market_closed':
        data['/pricing']['prices'][0]['status'] = 'non-tradeable'
    elif change == 'pending_entry':
        data['/pendingOrders']['orders'] = [{'type': 'LIMIT'}]
        data['/summary']['account']['pendingOrderCount'] = 1
    elif change == 'missing_stop':
        data['/openTrades']['trades'] = [{'instrument': 'EUR_USD', 'currentUnits': '100'}]
        data['/summary']['account']['openTradeCount'] = 1
    else:
        data['/transactions'] = {}
    with pytest.raises(ValueError):
        broker.snapshot('EURUSD')


def test_transaction_page_cannot_redirect_credentials_to_another_host(broker_data):
    broker_data['/transactions']['pages'] = ['https://untrusted.invalid/transactions']
    with pytest.raises(ValueError, match='Unexpected broker'):
        broker.snapshot('EURUSD')


def test_live_configuration_cannot_be_used_for_execution(monkeypatch):
    monkeypatch.setenv('OANDA_TRADING_ENVIRONMENT', 'live')
    with pytest.raises(ValueError, match='OANDA_ENVIRONMENT=live'):
        broker.configuration()


def test_submission_uses_fractional_units_and_a_bound_without_recomputing_levels(monkeypatch):
    monkeypatch.setattr(broker, 'account_status', lambda: {'last_transaction_id': '1'})
    calls = []
    monkeypatch.setattr(broker, 'request', lambda method, path, **kwargs: calls.append(kwargs['json']['order']) or {})
    intent = {'direction': 'long', 'units': 2.08, 'stop_loss': 1990.0, 'take_profit': 2030.0, 'price_bound': 2002.009}
    broker.submit(intent, {'metadata': {'displayPrecision': 2}, 'last_transaction_id': '1', 'instrument': 'XAU_USD', 'quotes': {'time': datetime.now(timezone.utc).isoformat()}}, 'test-id')
    assert calls[0]['units'] == '2.08'
    assert calls[0]['priceBound'] == '2002.00'
    assert calls[0]['stopLossOnFill']['price'] == '1990.00'
    assert calls[0]['takeProfitOnFill']['price'] == '2030.00'
    assert calls[0]['positionFill'] == 'OPEN_ONLY'
    assert calls[0]['timeInForce'] == 'FOK'


def test_unknown_submission_is_never_treated_as_a_confirmed_fill(monkeypatch):
    monkeypatch.setattr(broker, 'account_status', lambda: {'last_transaction_id': '1'})
    def timeout(*args, **kwargs):
        raise TimeoutError()
    monkeypatch.setattr(broker, 'request', timeout)
    with pytest.raises(broker.OrderOutcomeUnknown):
        broker.submit({'direction': 'long', 'units': 1, 'stop_loss': 1, 'take_profit': 3, 'price_bound': 2},
                      {'metadata': {'displayPrecision': 2}, 'last_transaction_id': '1', 'instrument': 'EUR_USD', 'quotes': {'time': datetime.now(timezone.utc).isoformat()}}, 'test-id')


def test_management_switch_cannot_be_used_to_open_orders(monkeypatch):
    monkeypatch.setenv('OANDA_TRADING_ENVIRONMENT', 'practice')
    monkeypatch.setenv('AUTO_PRACTICE_ENABLED', 'false')
    monkeypatch.setenv('POSITION_MANAGEMENT_ENABLED', 'true')
    monkeypatch.setattr(broker, 'configuration', lambda: ('account', 'unused'))
    calls = []
    monkeypatch.setattr(broker.requests, 'request', lambda *args, **kwargs: calls.append((args, kwargs)) or SimpleNamespace(status_code=200, json=lambda: {}))
    with pytest.raises(ValueError, match='not permitted'):
        broker.request('POST', '/orders', management=True, json={})
    with pytest.raises(ValueError, match='disabled'):
        broker.request('POST', '/orders', json={})
    broker.request('PUT', '/trades/42/close', management=True, json={'units': 'ALL'})
    assert len(calls) == 1
    assert 'management' not in calls[0][1]


def test_management_market_requires_completed_fresh_execution_candles(broker_data):
    from datetime import timedelta
    stamp = datetime.now(timezone.utc) - timedelta(hours=1, minutes=1)
    broker_data['/instruments/EUR_USD/candles'] = {'candles': [
        {'time': (stamp - timedelta(hours=index)).isoformat(), 'complete': True, 'mid': {'h': '1.12', 'l': '1.08', 'c': '1.1'}}
        for index in reversed(range(15))]}
    result = broker.management_market('EURUSD', 'short_term')
    assert result['atr'] > 0
    assert result['candle_close'] == 1.1
    broker_data['/instruments/EUR_USD/candles']['candles'][-1]['complete'] = False
    with pytest.raises(ValueError, match='unavailable'):
        broker.management_market('EURUSD', 'short_term')
