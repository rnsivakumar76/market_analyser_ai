import copy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from requests.structures import CaseInsensitiveDict

from app import automation, automation_store, capital_broker as broker, capital_exec_broker as exec_broker
from app import execution_config, practice_access
from app.practice_access import get_practice_owner
from test_automation import ApiClient, RULES


@pytest.fixture
def demo(monkeypatch):
    for key, value in {'CAPITAL_DEMO_ENABLED': 'true', 'CAPITAL_DEMO_EXECUTION_ENABLED': 'true',
                       'CAPITAL_DEMO_API_KEY': 'test-capital-key', 'CAPITAL_DEMO_IDENTIFIER': 'demo@example.invalid',
                       'CAPITAL_DEMO_API_PASSWORD': 'test-custom-password', 'CAPITAL_DEMO_ACCOUNT_ID': 'demo-account',
                       'AUTOMATION_OWNER_ID': 'owner', 'JWT_SECRET_KEY': 'test-secret'}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(broker, '_client', None)
    monkeypatch.setattr(broker, '_discovery_client', None)
    monkeypatch.setattr(broker, '_execution_client', None)
    clock = [1000.0]
    monkeypatch.setattr(broker.time, 'monotonic', lambda: clock[0])
    now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
    state = SimpleNamespace(calls=[], rejected=False, missing_stop=False, status=200, epic='GOLD')
    state.login = {'currentAccountId': 'demo-account', 'currencyIsoCode': 'USD', 'accountType': 'CFD'}
    state.account = {'accountId': 'demo-account', 'currency': 'USD', 'status': 'ENABLED', 'accountType': 'CFD',
                     'balance': {'balance': 10000, 'deposit': 9990, 'profitLoss': 10, 'available': 9000}}
    state.detail = {'instrument': {'epic': 'GOLD', 'instrumentType': 'COMMODITIES', 'currency': 'USD',
                                    'lotSize': 1, 'marginFactor': 5, 'marginFactorUnit': 'PERCENTAGE'},
                    'snapshot': {'bid': 2000, 'offer': 2000.5, 'marketStatus': 'TRADEABLE',
                                 'decimalPlaces': 1, 'updateTimeUTC': now},
                    'dealingRules': {'minDealSize': {'unit': 'CONTRACTS', 'value': 0.5},
                                     'maxDealSize': {'unit': 'CONTRACTS', 'value': 1000},
                                     'minSizeIncrement': {'unit': 'CONTRACTS', 'value': 0.1},
                                     'minStopOrProfitDistance': {'unit': 'POINTS', 'value': 1}}}
    state.markets = [{'epic': 'GOLD', 'bid': 2000, 'offer': 2000.5, 'marketStatus': 'TRADEABLE',
                      'updateTimeUTC': now, 'delayTime': 0}]
    state.positions = []
    state.market_response = None
    state.summary_markets = None

    def request(method, url, **kwargs):
        assert url.startswith(broker.DEMO_ORIGIN + '/')
        assert kwargs['allow_redirects'] is False
        state.calls.append((method, url, kwargs))
        path = url.removeprefix(broker.DEMO_ORIGIN)
        if method == 'POST' and path == '/session':
            data = state.login
        elif (method, path) == ('GET', '/session'):
            data = {'accountId': 'demo-account'}
        elif (method, path) == ('GET', '/accounts'):
            data = {'accounts': [state.account]}
        elif (method, path) == ('GET', '/positions'):
            data = {'positions': state.positions}
        elif (method, path) == ('POST', '/positions'):
            body = kwargs['json']
            opened = {'position': {'dealId': 'deal-1', 'direction': body['direction'], 'size': float(body['size']),
                                   'level': 2000.4, 'profitLevel': float(body['profitLevel']),
                                   **({} if state.missing_stop else {'stopLevel': float(body['stopLevel'])})},
                      'market': {'epic': body['epic'], 'bid': 2000, 'offer': 2000.5}}
            state.positions = [*state.positions, opened]
            data = {'dealReference': 'ref-1'}
        elif path == '/confirms/ref-1':
            data = {'dealStatus': 'REJECTED' if state.rejected else 'ACCEPTED', 'dealId': 'deal-1',
                    'epic': 'GOLD', 'direction': 'BUY', 'level': 2000.4}
        elif path == '/markets':
            if kwargs['params'] == {'searchTerm': state.epic}:
                data = {'markets': state.summary_markets}
            else:
                assert kwargs['params'] == {'epics': state.epic}
                data = state.market_response if state.market_response is not None else {'markets': state.markets}
        elif path == f'/markets/{state.epic}':
            data = state.detail
        elif path == '/workingorders':
            data = {'workingOrders': []}
        elif path == '/history/transactions':
            data = {'transactions': [{'transactionType': 'DEAL', 'profitAndLoss': -5},
                                     {'transactionType': 'DEPOSIT', 'profitAndLoss': 0}]}
        elif path == '/history/activity':
            data = {'activities': []}
        else:
            raise AssertionError((method, path))
        headers = CaseInsensitiveDict({'CST': 'test-cst', 'X-SECURITY-TOKEN': 'test-security'})
        return SimpleNamespace(status_code=state.status, headers=headers, json=lambda: copy.deepcopy(data))
    monkeypatch.setattr(broker.requests, 'request', request)
    return state


def test_execution_transport_blocks_writes_without_the_exec_switch(demo, monkeypatch):
    monkeypatch.setenv('CAPITAL_DEMO_EXECUTION_ENABLED', 'false')
    client = broker.execution_client()
    with pytest.raises(broker.CapitalError, match='execution is disabled'):
        client.write('POST', '/positions', {'epic': 'GOLD'})
    with pytest.raises(broker.CapitalError):
        client.write('DELETE', '/positions/deal-1')
    assert not any(call[0] == 'POST' and not call[1].endswith('/session') for call in demo.calls)


def test_read_only_client_never_writes_even_when_execution_is_enabled(demo):
    client = broker.client()
    for method, path in (('POST', '/positions'), ('DELETE', '/positions/deal-1'), ('GET', '/confirms/ref-1')):
        with pytest.raises(broker.CapitalError):
            client._send(method, path)
    assert not any(call[0] == 'POST' and not call[1].endswith('/session') for call in demo.calls)


def test_snapshot_builds_oanda_contract_shape(demo):
    snap = exec_broker.snapshot('XAU')
    assert snap['instrument'] == 'GOLD'
    assert snap['account_id'] == 'demo-account'
    assert snap['currency'] == 'USD'
    assert snap['conversion'] == 1
    assert snap['metadata']['displayPrecision'] == 1
    assert snap['metadata']['tradeUnitsPrecision'] == 1
    assert snap['metadata']['minimumTradeSize'] == 0.5
    assert snap['quotes']['asks'][0]['price'] == '2000.5'
    assert snap['daily_losses'] == [-5, 0]
    assert snap['last_transaction_id']


def test_snapshot_uses_exact_epic_utc_quote_not_local_detail_timestamp(demo):
    demo.detail['snapshot'].pop('updateTimeUTC')
    demo.detail['snapshot']['updateTime'] = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat().removesuffix('+00:00')
    demo.detail['snapshot']['bid'] = 1900
    snap = exec_broker.snapshot('XAU')
    assert snap['quotes']['time'] == demo.markets[0]['updateTimeUTC']
    assert snap['quotes']['bids'][0]['price'] == '2000.0'
    assert not any(method != 'GET' and not url.endswith('/session') for method, url, _ in demo.calls)


@pytest.mark.parametrize('change', [
    {'updateTimeUTC': None, 'updateTime': datetime.now(timezone.utc).isoformat()},
    {'updateTimeUTC': 'invalid'},
    {'updateTimeUTC': (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()},
    {'updateTimeUTC': (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()},
    {'epic': 'SILVER'},
    {'marketStatus': 'CLOSED'},
    {'delayTime': 15},
])
def test_snapshot_rejects_unverified_execution_quote(demo, change):
    demo.markets[0].update(change)
    with pytest.raises(ValueError):
        exec_broker.snapshot('XAU')
    assert not any(method != 'GET' and not url.endswith('/session') for method, url, _ in demo.calls)


@pytest.mark.parametrize('age,accepted', [(0, True), (30, True), (30.001, False), (-0.001, False)])
def test_quote_freshness_keeps_exact_safety_boundary(monkeypatch, age, accepted):
    now = datetime(2026, 12, 26, 16, 0, tzinfo=timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr(exec_broker, 'datetime', Clock)
    quote = {'instrument': 'GOLD', 'time': (now - timedelta(seconds=age)).isoformat()}
    if accepted:
        exec_broker.require_fresh_quote(quote)
    else:
        with pytest.raises(ValueError, match='stale|future'):
            exec_broker.require_fresh_quote(quote)


def test_stale_quote_error_and_logs_explain_age_without_account_secrets(demo, caplog):
    demo.markets[0]['updateTimeUTC'] = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    with pytest.raises(ValueError, match='quote age .*maximum 30s'):
        exec_broker.snapshot('XAU')
    assert 'quote_utc=' in caplog.text and 'checked_utc=' in caplog.text and 'age_seconds=' in caplog.text
    for secret in ('demo-account', 'test-capital-key', 'test-custom-password', 'test-cst', 'test-security'):
        assert secret not in caplog.text


@pytest.mark.parametrize('rows', [[], None])
def test_snapshot_rejects_missing_execution_quote(demo, rows):
    demo.markets = rows
    with pytest.raises(ValueError):
        exec_broker.snapshot('XAU')


@pytest.mark.parametrize('symbol,epic', [('XAU', 'GOLD'), ('BTC', 'BTCUSD')])
@pytest.mark.parametrize('utc_available', [True, False])
def test_snapshot_accepts_documented_detailed_market_response(demo, symbol, epic, utc_available):
    demo.epic = epic
    demo.detail['instrument']['epic'] = epic
    detail = copy.deepcopy(demo.detail)
    detail['snapshot']['delayTime'] = 0
    if not utc_available:
        detail['snapshot'].pop('updateTimeUTC')
        detail['snapshot']['updateTime'] = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat().removesuffix('+00:00')
    demo.market_response = {'marketDetails': [detail]}
    demo.summary_markets = [{**demo.markets[0], 'epic': epic, 'bid': 2100, 'offer': 2100.5}]
    snap = exec_broker.snapshot(symbol)
    assert snap['instrument'] == epic
    assert snap['quotes']['instrument'] == epic
    assert snap['quotes']['time'] == demo.markets[0]['updateTimeUTC']
    assert snap['quotes']['bids'][0]['price'] == ('2000.0' if utc_available else '2100.0')
    queries = [kwargs['params'] for method, url, kwargs in demo.calls if url.endswith('/markets')]
    assert queries == ([{'epics': epic}] if utc_available else [{'epics': epic}, {'searchTerm': epic}])
    assert not any(method != 'GET' and not url.endswith('/session') for method, url, _ in demo.calls)


@pytest.fixture
def detailed_demo(demo):
    detail = copy.deepcopy(demo.detail)
    detail['snapshot'].pop('updateTimeUTC')
    detail['snapshot'].update(delayTime=0, updateTime='2026-12-27T09:00:00')
    demo.market_response = {'marketDetails': [detail]}
    demo.summary_markets = copy.deepcopy(demo.markets)
    return demo


@pytest.mark.parametrize('part,change', [
    ('instrument', {'epic': 'SILVER'}),
    ('instrument', {'currency': 'EUR'}),
    ('instrument', {'lotSize': 0}),
    ('snapshot', {'marketStatus': 'CLOSED'}),
    ('snapshot', {'delayTime': 15}),
    ('snapshot', {'delayTime': None}),
    ('snapshot', {'updateTimeUTC': 'invalid'}),
    ('snapshot', {'updateTimeUTC': (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()}),
    ('snapshot', {'updateTimeUTC': (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()}),
    ('snapshot', {'bid': 0}),
])
def test_invalid_detailed_quotes_never_use_a_summary_to_hide_failure(detailed_demo, part, change):
    detailed_demo.market_response['marketDetails'][0]['snapshot']['updateTimeUTC'] = detailed_demo.markets[0]['updateTimeUTC']
    detailed_demo.market_response['marketDetails'][0][part].update(change)
    with pytest.raises(ValueError):
        exec_broker.snapshot('XAU')
    assert not any((kwargs.get('params') or {}).get('searchTerm') for _, _, kwargs in detailed_demo.calls)
    assert not any(method != 'GET' and not url.endswith('/session') for method, url, _ in detailed_demo.calls)


@pytest.mark.parametrize('change', [
    {'epic': 'SILVER'}, {'updateTimeUTC': None}, {'updateTimeUTC': 'invalid'},
    {'updateTimeUTC': (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()},
    {'updateTimeUTC': (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()},
    {'marketStatus': 'CLOSED'}, {'delayTime': 15}, {'bid': 0}, {'offer': None},
])
def test_summary_lookup_requires_its_own_exact_fresh_non_delayed_quote(detailed_demo, change):
    detailed_demo.summary_markets.append({**detailed_demo.summary_markets[0], 'epic': 'SILVER'})
    detailed_demo.summary_markets[0].update(change)
    with pytest.raises(ValueError):
        exec_broker.snapshot('XAU')
    assert not any(method != 'GET' and not url.endswith('/session') for method, url, _ in detailed_demo.calls)


@pytest.mark.parametrize('rows', [None, [], [None], [{}], [{'instrument': None, 'snapshot': {}}],
                                  [{'instrument': {}, 'snapshot': None}]])
def test_invalid_detailed_response_fails_closed_without_summary_lookup(detailed_demo, rows):
    detailed_demo.market_response = {'marketDetails': rows}
    with pytest.raises(ValueError):
        exec_broker.snapshot('XAU')
    assert not any((kwargs.get('params') or {}).get('searchTerm') for _, _, kwargs in detailed_demo.calls)


def test_conflicting_flat_and_detailed_responses_fail_closed(detailed_demo):
    detailed_demo.market_response['markets'] = detailed_demo.markets
    with pytest.raises(ValueError, match='ambiguous broker response'):
        exec_broker.snapshot('XAU')


def test_duplicate_detailed_markets_fail_closed(detailed_demo):
    detailed_demo.market_response['marketDetails'] *= 2
    with pytest.raises(ValueError, match='returned 2 markets; 2 exact EPIC matches'):
        exec_broker.snapshot('XAU')


@pytest.mark.parametrize('rows', [None, [], [None], [{'epic': 'SILVER'}]])
def test_missing_or_unrelated_summary_never_uses_local_detail_time(detailed_demo, rows):
    detailed_demo.summary_markets = rows
    with pytest.raises(ValueError):
        exec_broker.snapshot('XAU')
    assert not any(method != 'GET' and not url.endswith('/session') for method, url, _ in detailed_demo.calls)


def test_summary_parser_refuses_another_detailed_response(detailed_demo):
    with pytest.raises(ValueError, match='missing market list'):
        exec_broker._execution_market(detailed_demo.market_response, 'GOLD', allow_details=False)


@pytest.mark.parametrize('match_index', range(4))
def test_btc_summary_uses_the_only_exact_match_among_four_results(detailed_demo, match_index):
    detailed_demo.epic = 'BTCUSD'
    detailed_demo.detail['instrument']['epic'] = 'BTCUSD'
    detailed_demo.market_response['marketDetails'][0]['instrument']['epic'] = 'BTCUSD'
    selected = {**detailed_demo.markets[0], 'epic': 'BTCUSD', 'bid': 49140.5, 'offer': 49141.5}
    rows = [{**selected, 'epic': epic, 'bid': 1, 'offer': 2, 'marketStatus': 'CLOSED', 'delayTime': 15,
             'updateTimeUTC': '2000-01-01T00:00:00'} for epic in ('BTCEUR', 'BCHUSD', 'ETHBTC')]
    rows.insert(match_index, selected)
    detailed_demo.summary_markets = rows
    snap = exec_broker.snapshot('BTC')
    assert snap['instrument'] == snap['quotes']['instrument'] == 'BTCUSD'
    assert snap['quotes']['bids'] == [{'price': '49140.5'}]
    assert snap['quotes']['asks'] == [{'price': '49141.5'}]
    assert snap['quotes']['time'] == selected['updateTimeUTC']
    queries = [kwargs['params'] for _, url, kwargs in detailed_demo.calls if url.endswith('/markets')]
    assert queries == [{'epics': 'BTCUSD'}, {'searchTerm': 'BTCUSD'}]
    assert not any(method != 'GET' and not url.endswith('/session') for method, url, _ in detailed_demo.calls)


@pytest.mark.parametrize('row', [None, {}, {'epic': None}, {'epic': 123}, {'epic': 'invalid epic'}])
def test_search_summary_rejects_malformed_identity_even_with_an_exact_match(detailed_demo, row):
    detailed_demo.summary_markets.append(row)
    with pytest.raises(ValueError):
        exec_broker.snapshot('XAU')


def test_search_summary_never_uses_a_similar_epic_without_an_exact_match(detailed_demo):
    quote = detailed_demo.summary_markets[0]
    detailed_demo.summary_markets = [{**quote, 'epic': epic} for epic in ('GOLDmini', 'GOLDEUR', 'gold')]
    with pytest.raises(ValueError, match='0 exact EPIC matches'):
        exec_broker.snapshot('XAU')


def test_ambiguous_summary_never_selects_one_result(detailed_demo):
    detailed_demo.summary_markets.append({**detailed_demo.summary_markets[0], 'bid': 0})
    with pytest.raises(ValueError, match='returned 2 markets; 2 exact EPIC matches'):
        exec_broker.snapshot('XAU')


@pytest.mark.parametrize('response_shape', ['flat', 'detailed', 'search_multiple', 'unsupported'])
def test_readiness_uses_real_capital_adapter_with_mock_transport_only(demo, monkeypatch, response_shape):
    from domain.constants import EXEC_LEVEL_POLICY_VERSION
    monkeypatch.setenv('DYNAMODB_TABLE', 'test-table')
    monkeypatch.setenv('AUTOMATION_RULE_ARN', 'test-rule')
    plan = {'plan_id': 'readinessplan', 'version': 1, 'state': 'DRAFT', 'symbol': 'XAU', 'broker': 'capital',
            'environment': 'practice', 'account_id': 'demo-account', 'currency': 'USD', 'allocation': 1000,
            'level_policy_version': EXEC_LEVEL_POLICY_VERSION, 'strategy_settings': copy.deepcopy(RULES)}
    monkeypatch.setattr(automation_store, 'scoped_get', lambda user, key: copy.deepcopy(plan) if user == 'owner' else None)
    monkeypatch.setattr(automation, 'strategy', lambda user: copy.deepcopy(RULES))
    writes = []
    monkeypatch.setattr(automation_store, 'put_plan', lambda *args, **kwargs: writes.append(args))
    if response_shape in ('detailed', 'search_multiple'):
        detail = copy.deepcopy(demo.detail)
        detail['snapshot'].pop('updateTimeUTC')
        detail['snapshot']['delayTime'] = 0
        demo.market_response = {'marketDetails': [detail]}
        demo.summary_markets = copy.deepcopy(demo.markets)
        if response_shape == 'search_multiple':
            demo.summary_markets = [{'epic': epic} for epic in ('SILVER', 'GOLDmini', 'GOLDEUR')] + demo.summary_markets
    elif response_shape == 'unsupported':
        demo.market_response = {'unexpected': 'must-not-appear-in-report'}
    app = FastAPI()
    app.include_router(automation.router)
    app.dependency_overrides[get_practice_owner] = lambda: 'owner'
    response = ApiClient(app).get('/api/automation/plans/readinessplan/readiness?broker=capital&environment=practice')
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['prerequisites_passed'] is (response_shape != 'unsupported')
    assert result['activation_authorized'] is False and result['order_submitted'] is False
    assert result['broker'] == 'capital' and result['environment'] == 'practice'
    if response_shape == 'unsupported':
        assert any(check['error_code'] == 'QUOTE_FORMAT_FAILED' for check in result['checks'])
    assert 'must-not-appear-in-report' not in response.text
    assert 'demo-account' not in response.text and 'test-capital-key' not in response.text
    assert writes == [] and plan['state'] == 'DRAFT' and plan['version'] == 1
    assert not any(method != 'GET' and not url.endswith('/session') for method, url, _ in demo.calls)


def test_btc_snapshot_requests_only_the_reviewed_epic(demo):
    demo.epic = 'BTCUSD'
    demo.detail['instrument']['epic'] = 'BTCUSD'
    demo.markets[0]['epic'] = 'BTCUSD'
    snap = exec_broker.snapshot('BTC')
    assert snap['instrument'] == 'BTCUSD'
    assert snap['quotes']['instrument'] == 'BTCUSD'
    request = next(kwargs for method, url, kwargs in demo.calls if url.endswith('/markets'))
    assert request['params'] == {'epics': 'BTCUSD'}
    assert 'searchTerm' not in request['params']
    assert not any(method != 'GET' and not url.endswith('/session') for method, url, _ in demo.calls)


@pytest.mark.parametrize('rows,reason', [
    (None, 'missing market list'),
    ([], 'returned 0 markets; 0 exact EPIC matches'),
    ([{'epic': 'GOLD'}, {'epic': 'SILVER'}], 'returned 2 markets; 1 exact EPIC matches'),
    ([{'epic': 'GOLD'}, {'epic': 'GOLD'}], 'returned 2 markets; 2 exact EPIC matches'),
    ([None], 'invalid market row'),
    ([{}], 'missing or invalid EPIC'),
    ([{'epic': 'SILVER'}], 'different EPIC'),
])
def test_quote_identity_errors_distinguish_response_failures_without_accepting_them(demo, rows, reason):
    demo.markets = rows
    with pytest.raises(ValueError) as rejected:
        exec_broker.snapshot('XAU')
    assert 'GOLD' in str(rejected.value)
    assert reason in str(rejected.value)
    assert not any(method != 'GET' and not url.endswith('/session') for method, url, _ in demo.calls)
    for secret in ('demo-account', 'test-capital-key', 'test-custom-password', 'test-cst', 'test-security'):
        assert secret not in str(rejected.value)


def test_btc_quote_mismatch_reports_expected_epic_without_echoing_payload(demo):
    demo.epic = 'BTCUSD'
    demo.detail['instrument']['epic'] = 'BTCUSD'
    demo.markets[0]['epic'] = 'test-custom-password'
    with pytest.raises(ValueError, match='BTCUSD.*different EPIC') as rejected:
        exec_broker.snapshot('BTC')
    assert 'test-custom-password' not in str(rejected.value)


def test_snapshot_rejects_unmapped_symbols(demo):
    with pytest.raises(ValueError, match='EPIC mapping'):
        exec_broker.snapshot('DOGE')


@pytest.mark.parametrize('field,value', [('currency', 'EUR'), ('marketStatus', 'CLOSED')])
def test_snapshot_fails_closed_on_non_usd_or_untradeable_market(demo, field, value):
    if field == 'currency':
        demo.detail['instrument']['currency'] = value
    else:
        demo.detail['snapshot']['marketStatus'] = value
    with pytest.raises(ValueError):
        exec_broker.snapshot('XAU')


def test_snapshot_blocks_positions_without_protection(demo):
    demo.positions = [{'position': {'dealId': 'd1', 'direction': 'BUY', 'size': 1, 'level': 2000},
                       'market': {'epic': 'GOLD', 'bid': 2000, 'offer': 2001}}]
    with pytest.raises(ValueError, match='protective stop'):
        exec_broker.snapshot('XAU')


def test_submit_posts_market_order_and_confirms_protection(demo):
    snap = exec_broker.snapshot('XAU')
    intent = {'direction': 'long', 'units': 2.0, 'stop_loss': 1990.0, 'take_profit': 2020.0, 'price_bound': 2001.0}
    response = exec_broker.submit(intent, snap, 'req-1')
    assert response['orderFillTransaction']['tradeOpened']['tradeID'] == 'deal-1'
    assert 'stopLossOrderTransaction' in response
    post = next(call for call in demo.calls if call[0] == 'POST' and call[1].endswith('/positions'))
    body = post[2]['json']
    assert body == {'epic': 'GOLD', 'direction': 'BUY', 'size': '2.0', 'orderType': 'MARKET',
                    'forceOpen': True, 'guaranteedStop': False, 'stopLevel': '1990.0', 'profitLevel': '2020.0'}


def test_submit_rejected_fill_never_confirms_a_trade(demo):
    demo.rejected = True
    snap = exec_broker.snapshot('XAU')
    intent = {'direction': 'long', 'units': 2.0, 'stop_loss': 1990.0, 'take_profit': 2020.0, 'price_bound': 2001.0}
    response = exec_broker.submit(intent, snap, 'req-1')
    assert 'orderCancelTransaction' in response
    assert 'orderFillTransaction' not in response


def test_submit_without_confirmed_stop_stays_ambiguous(demo):
    demo.missing_stop = True
    snap = exec_broker.snapshot('XAU')
    intent = {'direction': 'long', 'units': 2.0, 'stop_loss': 1990.0, 'take_profit': 2020.0, 'price_bound': 2001.0}
    response = exec_broker.submit(intent, snap, 'req-1')
    assert 'orderFillTransaction' in response
    assert 'stopLossOrderTransaction' not in response


def test_trade_status_maps_position_and_detects_closure(demo):
    demo.positions = [{'position': {'dealId': 'deal-1', 'direction': 'SELL', 'size': 1.5, 'level': 1990,
                                    'upl': -3, 'stopLevel': 2000, 'profitLevel': 1970},
                       'market': {'epic': 'GOLD', 'bid': 2000, 'offer': 2000.5}}]
    trade = exec_broker.trade_status('deal-1')
    assert trade['state'] == 'OPEN'
    assert trade['instrument'] == 'GOLD'
    assert trade['currentUnits'] == '-1.5'
    assert trade['has_protective_stop'] and trade['stop_loss'] == '2000'
    assert trade['take_profit_state'] == 'PENDING'


def test_unknown_trade_never_reports_closed(demo):
    with pytest.raises(ValueError):
        exec_broker.trade_status('missing-deal')


def test_management_and_reconcile_paths_are_refused(demo):
    with pytest.raises(ValueError):
        exec_broker.management_market('XAU')
    with pytest.raises(ValueError):
        exec_broker.request('GET', '/orders/@nexus-1')


def test_broker_dimension_scopes_records_switches_and_accounts(monkeypatch):
    monkeypatch.setenv('AUTO_PRACTICE_ENABLED', 'true')
    monkeypatch.setenv('CAPITAL_DEMO_EXECUTION_ENABLED', 'true')
    monkeypatch.setenv('CAPITAL_DEMO_ACCOUNT_ID', 'demo-account')
    with execution_config.use_environment('practice'):
        assert execution_config.broker() == 'oanda'
        assert execution_config.enabled()
        record = {'environment': 'practice', 'account_id': 'any'}
        assert execution_config.matches_record(record)
        with execution_config.use_broker('capital'):
            assert execution_config.enabled()
            assert execution_config.account_id() == 'demo-account'
            assert not execution_config.matches_record(record)
            assert not execution_config.management_enabled()
            assert not execution_config.campaign_enabled()
            assert execution_config.matches_record({**record, 'broker': 'capital', 'account_id': 'demo-account'})


@pytest.mark.parametrize('method,path', [('GET', '/api/automation/account?broker=capital&environment=live')])
def test_capital_cannot_select_a_live_environment(demo, method, path):
    app = FastAPI()
    app.include_router(automation.router)
    app.dependency_overrides[get_practice_owner] = lambda: 'owner'
    response = ApiClient(app).request(method, path)
    assert response.status_code == 422
