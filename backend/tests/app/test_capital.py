import copy
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from requests.structures import CaseInsensitiveDict

from app import capital, capital_broker as broker, practice_access
from app.practice_access import get_practice_owner
from test_automation import ApiClient


@pytest.fixture
def demo(monkeypatch):
    for key, value in {'CAPITAL_DEMO_ENABLED': 'true', 'CAPITAL_DEMO_API_KEY': 'test-capital-key',
                       'CAPITAL_DEMO_IDENTIFIER': 'demo@example.invalid', 'CAPITAL_DEMO_API_PASSWORD': 'test-custom-password',
                       'CAPITAL_DEMO_ACCOUNT_ID': 'demo-account', 'AUTOMATION_OWNER_ID': 'owner', 'JWT_SECRET_KEY': 'test-secret'}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(broker, '_client', None)
    monkeypatch.setattr(broker, '_discovery_client', None)
    clock = [1000.0]
    monkeypatch.setattr(broker.time, 'monotonic', lambda: clock[0])
    state = SimpleNamespace(active='demo-account', expired=False, status=200, headers=True, calls=[], clock=clock)
    state.login = {'currentAccountId': 'demo-account', 'currencyIsoCode': 'USD', 'accountType': 'CFD'}
    state.account = {'accountId': 'demo-account', 'currency': 'USD', 'status': 'ENABLED', 'accountType': 'CFD',
                     'balance': {'balance': 10000, 'deposit': 9990, 'profitLoss': 10, 'available': 9000}}
    state.markets = [{'epic': 'US500', 'instrumentName': 'S&P 500', 'instrumentType': 'INDICES', 'bid': 5000,
                      'offer': 5001, 'marketStatus': 'TRADEABLE', 'updateTimeUTC': '2026-12-01T12:00:00', 'lotSize': 1}]
    state.detail = {'instrument': {'epic': 'US500', 'name': 'S&P 500', 'type': 'INDICES', 'currency': 'USD',
                                  'lotSize': 1, 'marginFactor': 5, 'marginFactorUnit': 'PERCENTAGE', 'openingHours': {'zone': 'UTC', 'mon': ['00:00 - 22:00']}},
                    'snapshot': {'bid': 5000, 'offer': 5001, 'marketStatus': 'TRADEABLE'},
                    'dealingRules': {'minDealSize': {'unit': 'POINTS', 'value': 0.1}, 'minSizeIncrement': {'unit': 'POINTS', 'value': 0.1}}}
    state.positions = [{'position': {'dealId': 'deal-one', 'direction': 'BUY', 'currency': 'USD', 'level': 4995,
                                     'size': 1, 'upl': 5, 'stopLevel': 4990, 'profitLevel': 5030}, 'market': state.markets[0]}]
    def request(method, url, **kwargs):
        assert url.startswith(broker.DEMO_ORIGIN + '/')
        assert kwargs['allow_redirects'] is False
        state.calls.append((method, url, kwargs))
        path = url.removeprefix(broker.DEMO_ORIGIN)
        status = state.status
        if method == 'POST':
            assert path == '/session'
            data = state.login
        elif path == '/session':
            data = {'accountId': state.active}
            if state.expired:
                state.expired = False
                status = 401
        elif path == '/accounts':
            data = {'accounts': [state.account]}
        elif path == '/positions':
            data = {'positions': state.positions}
        elif path == '/markets':
            data = {'markets': state.markets}
        elif path == '/markets/US500':
            data = state.detail
        else:
            raise AssertionError(path)
        headers = CaseInsensitiveDict({'CST': 'test-cst', 'X-SECURITY-TOKEN': 'test-security'}) if state.headers else {}
        return SimpleNamespace(status_code=status, headers=headers, json=lambda: copy.deepcopy(data))
    monkeypatch.setattr(broker.requests, 'request', request)
    app = FastAPI()
    app.include_router(capital.router)
    app.dependency_overrides[get_practice_owner] = lambda: 'owner'
    state.api = ApiClient(app)
    return state


def test_disabled_and_missing_configuration_never_contacts_a_broker(demo, monkeypatch):
    monkeypatch.setenv('CAPITAL_DEMO_ENABLED', 'false')
    result = demo.api.get('/api/capital/account')
    assert result.json()['enabled'] is False
    assert not demo.calls
    monkeypatch.setenv('CAPITAL_DEMO_ENABLED', 'true')
    monkeypatch.delenv('CAPITAL_DEMO_API_KEY')
    monkeypatch.setenv('OANDA_API_TOKEN', 'never-use-oanda')
    assert demo.api.get('/api/capital/account').json()['connected'] is False
    assert not demo.calls


def test_account_is_usd_demo_read_only_and_never_exposes_session_secrets(demo):
    response = demo.api.get('/api/capital/account')
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-store'
    result = response.json()
    assert result['broker'] == 'capital'
    assert result['environment'] == 'practice'
    assert result['read_only'] is True
    assert result['execution_enabled'] is False
    assert result['balance'] == 10000
    assert result['profit_loss'] == 10
    assert result['account_id'] == 'demo-account'
    assert result['currency'] == 'USD'
    for value in ('test-capital-key', 'test-cst', 'test-security', 'test-custom-password', 'demo@example.invalid'):
        assert value not in response.text
    login = demo.calls[0]
    assert login[2]['json']['encryptedPassword'] is False
    assert all(method == 'GET' or url.endswith('/session') for method, url, _ in demo.calls)


@pytest.mark.parametrize('field,value', [('currentAccountId', 'other-account'), ('currencyIsoCode', 'SGD'), ('accountType', 'STOCK')])
def test_login_mismatch_fails_closed_without_switching_accounts(demo, field, value):
    demo.login[field] = value
    result = demo.api.get('/api/capital/account').json()
    assert result['connected'] is False
    assert len(demo.calls) == 1


def test_no_tokens_means_no_account_reads(demo):
    demo.headers = False
    assert not demo.api.get('/api/capital/account').json()['connected']
    assert len(demo.calls) == 1


@pytest.mark.parametrize('field,value', [('accountId', 'other-account'), ('currency', 'EUR'), ('accountType', 'STOCK'), ('status', 'DISABLED')])
def test_account_metadata_cannot_silently_change(demo, field, value):
    demo.account[field] = value
    assert not demo.api.get('/api/capital/account').json()['connected']
    assert not any(url.endswith('/positions') for _, url, _ in demo.calls)


def test_out_of_band_session_account_change_blocks_position_visibility(demo):
    broker.client().account()
    demo.active = 'other-account'
    demo.calls.clear()
    response = demo.api.get('/api/capital/positions')
    assert response.status_code == 503
    assert not any(url.endswith('/positions') for _, url, _ in demo.calls)
    assert broker.client()._tokens is None


def test_concurrent_reads_share_one_bound_session(demo):
    client = broker.client()
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda _: client.account(), range(3)))
    assert len([call for call in demo.calls if call[0] == 'POST']) == 1
    assert all(call[2]['headers']['CST'] == 'test-cst' for call in demo.calls if call[0] == 'GET')


def test_idle_session_is_renewed_and_401_is_retried_only_for_safe_reads(demo):
    client = broker.client()
    client.account()
    demo.clock[0] += 541
    client.account()
    assert len([call for call in demo.calls if call[0] == 'POST']) == 2
    demo.clock[0] += 16
    demo.expired = True
    client.positions()
    assert len([call for call in demo.calls if call[0] == 'POST']) == 3
    assert not any(method not in ('GET', 'POST') or (method == 'POST' and not url.endswith('/session')) for method, url, _ in demo.calls)


def test_repeated_authentication_failure_is_throttled_and_error_payload_is_not_exposed(demo):
    demo.status = 401
    first = demo.api.get('/api/capital/account')
    second = demo.api.get('/api/capital/account')
    assert not first.json()['connected']
    assert 'cooldown' in second.json()['error']
    assert len(demo.calls) == 1
    assert 'test-custom-password' not in first.text


@pytest.mark.parametrize('method,path', [('POST', '/positions'), ('PUT', '/positions/deal'), ('DELETE', '/positions/deal'),
                                         ('PUT', '/session'), ('POST', '/accounts/topUp'), ('POST', '/workingorders'),
                                         ('GET', '//evil.invalid/markets'), ('GET', '/markets/../positions')])
def test_transport_rejects_every_broker_write_and_unapproved_path(demo, method, path):
    with pytest.raises(broker.CapitalError, match='read-only'):
        broker.client()._send(method, path)
    assert not demo.calls


@pytest.mark.parametrize('epic', ['../positions', 'https://evil.invalid', 'US500?extra=1', '%2Fpositions'])
def test_market_identifiers_cannot_change_request_destination(demo, epic):
    with pytest.raises(broker.CapitalError, match='EPIC'):
        broker.client().market(epic)
    assert not demo.calls


def test_market_search_and_contract_details_use_broker_values_without_oanda_mapping(demo):
    search = demo.api.get('/api/capital/markets', params={'search': 'S&P 500'})
    assert search.status_code == 200, search.text
    assert search.json()['markets'][0]['epic'] == 'US500'
    assert [kwargs['params'] for _, url, kwargs in demo.calls if url.endswith('/markets')] == [{'searchTerm': 'S&P 500'}]
    result = demo.api.get('/api/capital/markets/US500').json()
    assert result['min_deal_size'] == {'unit': 'POINTS', 'value': 0.1}
    assert result['min_size_increment']['value'] == 0.1
    assert result['market']['bid'] == 5000
    assert result['instrument_currency'] == 'USD'
    assert result['opening_hours']['zone'] == 'UTC'
    assert result['min_stop_or_profit_distance']['value'] is None


def test_missing_profit_or_protection_is_unknown_not_zero_or_assumed_protected(demo):
    demo.positions[0]['position'].pop('upl')
    demo.positions[0]['position'].pop('stopLevel')
    result = demo.api.get('/api/capital/positions').json()
    position = result['positions'][0]
    assert position['unrealized_pl'] is None
    assert position['stop_loss'] is None
    assert position['take_profit'] == 5030
    assert result['read_only']


@pytest.mark.parametrize('status', [302, 403, 429, 500])
def test_redirects_and_broker_errors_do_not_expose_raw_responses_or_follow_redirects(demo, status):
    demo.status = status
    result = demo.api.get('/api/capital/account')
    assert not result.json()['connected']
    assert len(demo.calls) == 1
    assert 'test-custom-password' not in result.text


def test_capital_live_query_and_trade_routes_are_not_available(demo):
    assert demo.api.get('/api/capital/account?environment=live').status_code == 422
    for path in ('/api/capital/positions', '/api/capital/orders', '/api/capital/plans'):
        assert demo.api.post(path, json={}).status_code in (404, 405)
    assert not demo.calls


def test_wrong_owner_cannot_read_any_capital_account_data(demo, monkeypatch):
    demo.api.app.dependency_overrides.clear()
    async def signed_user(request):
        return 'not-owner'
    monkeypatch.setattr(practice_access, 'get_current_user', signed_user)
    for path in ('account', 'positions', 'markets?search=Gold', 'markets/US500', 'accounts/discovery'):
        assert demo.api.get('/api/capital/' + path).status_code == 403
    assert not demo.calls


def test_credentials_rotation_discards_the_cached_session(demo, monkeypatch):
    first = broker.client()
    first.account()
    monkeypatch.setenv('CAPITAL_DEMO_API_KEY', 'rotated-test-key')
    second = broker.client()
    assert second is not first
    assert second._tokens is None
    second.account()
    assert [kwargs['headers']['X-CAP-API-KEY'] for method, _, kwargs in demo.calls if method == 'POST'] == ['test-capital-key', 'rotated-test-key']


def test_transient_transport_error_is_sanitized_without_exposing_credentials(demo, monkeypatch):
    def failure(*args, **kwargs):
        raise broker.requests.Timeout('test-custom-password test-capital-key')
    monkeypatch.setattr(broker.requests, 'request', failure)
    response = demo.api.get('/api/capital/account')
    assert not response.json()['connected']
    assert 'test-custom-password' not in response.text
    assert 'test-capital-key' not in response.text


def test_malformed_positions_are_not_reported_as_zero_exposure(demo):
    demo.positions = None
    response = demo.api.get('/api/capital/positions')
    assert response.status_code == 503
    assert 'absence of positions is not confirmed' in response.json()['detail']


def test_wrong_epic_response_is_rejected(demo):
    demo.detail['instrument']['epic'] = 'OTHER'
    response = demo.api.get('/api/capital/markets/US500')
    assert response.status_code == 503
    assert 'does not match' in response.json()['detail']


def test_internal_trigger_header_cannot_bypass_capital_authentication(demo):
    demo.api.app.dependency_overrides.clear()
    assert demo.api.get('/api/capital/account', headers={'x-internal-trigger': 'scheduler'}).status_code == 403
    assert not demo.calls


def test_missing_authentication_secret_blocks_capital_without_a_broker_request(demo, monkeypatch):
    demo.api.app.dependency_overrides.clear()
    monkeypatch.delenv('JWT_SECRET_KEY')
    assert demo.api.get('/api/capital/account').status_code == 503
    assert not demo.calls


def test_discovery_shows_actual_account_identity_without_unlocking_bound_reads(demo, monkeypatch):
    monkeypatch.setenv('CAPITAL_DEMO_ACCOUNT_ID', 'DEMO-USD')
    demo.account['accountName'] = 'DEMO-USD'
    demo.account['preferred'] = True
    response = demo.api.get('/api/capital/accounts/discovery')
    assert response.status_code == 200, response.text
    result = response.json()
    assert response.headers['cache-control'] == 'no-store'
    assert result['configured_account_id'] == 'DEMO-USD'
    assert result['active_account_id'] == 'demo-account'
    assert result['accounts'] == [{'account_id': 'demo-account', 'name': 'DEMO-USD', 'currency': 'USD',
                                   'account_type': 'CFD', 'status': 'ENABLED', 'preferred': True, 'active': True}]
    assert result['execution_enabled'] is False
    assert result['read_only'] is True
    assert broker.client()._tokens is None
    assert broker.client(discovery=True)._tokens is None
    for value in ('test-capital-key', 'test-cst', 'test-security', 'test-custom-password', 'demo@example.invalid', 'balance'):
        assert value not in response.text
    assert demo.api.get('/api/capital/positions').status_code == 503
    assert not any(url.endswith(('/positions', '/markets')) for _, url, _ in demo.calls)
    assert all(method == 'GET' or (method == 'POST' and url.endswith('/session')) for method, url, _ in demo.calls)


def test_discovery_works_without_configured_account_id_but_normal_reads_still_require_it(demo, monkeypatch):
    monkeypatch.delenv('CAPITAL_DEMO_ACCOUNT_ID')
    result = demo.api.get('/api/capital/accounts/discovery')
    assert result.status_code == 200
    assert result.json()['configured_account_id'] is None
    demo.calls.clear()
    assert not demo.api.get('/api/capital/account').json()['connected']
    assert demo.api.get('/api/capital/positions').status_code == 503
    assert not demo.calls


def test_discovery_remains_disabled_without_flag_or_authentication_credentials(demo, monkeypatch):
    monkeypatch.setenv('CAPITAL_DEMO_ENABLED', 'false')
    assert demo.api.get('/api/capital/accounts/discovery').status_code == 503
    monkeypatch.setenv('CAPITAL_DEMO_ENABLED', 'true')
    monkeypatch.delenv('CAPITAL_DEMO_API_PASSWORD')
    assert demo.api.get('/api/capital/accounts/discovery').status_code == 503
    assert not demo.calls


def test_discovery_rejects_changed_active_session(demo):
    demo.active = 'changed-account'
    response = demo.api.get('/api/capital/accounts/discovery')
    assert response.status_code == 503
    assert broker.client()._tokens is None


def test_discovery_does_not_replace_a_validated_normal_session(demo):
    client = broker.client()
    client.account()
    tokens = client._tokens
    demo.clock[0] += 16
    assert demo.api.get('/api/capital/accounts/discovery').status_code == 200
    assert client._tokens == tokens
    assert client.account()['connected']
    assert len([call for call in demo.calls if call[0] == 'POST']) == 2


def test_discovery_rejects_incomplete_account_catalogue(demo):
    del demo.account['accountId']
    response = demo.api.get('/api/capital/accounts/discovery')
    assert response.status_code in (502, 503)
    assert broker.client()._tokens is None


@pytest.mark.parametrize('method,path', [('GET', '/positions'), ('GET', '/markets'), ('POST', '/positions'), ('PUT', '/session')])
def test_discovery_transport_cannot_read_positions_markets_or_switch_accounts(demo, method, path):
    with pytest.raises(broker.CapitalError, match='metadata only'):
        broker.client(discovery=True)._send(method, path)
    assert not demo.calls


def test_discovery_cooldown_and_failure_cleanup(demo):
    demo.status = 401
    first = demo.api.get('/api/capital/accounts/discovery')
    second = demo.api.get('/api/capital/accounts/discovery')
    assert first.status_code == 503
    assert second.status_code == 503
    assert 'cooldown' in second.json()['detail']
    assert len(demo.calls) == 1
    assert broker.client(discovery=True)._tokens is None


def test_discovery_does_not_enable_non_usd_account_reads(demo):
    demo.login['currencyIsoCode'] = 'EUR'
    demo.account['currency'] = 'EUR'
    response = demo.api.get('/api/capital/accounts/discovery')
    assert response.status_code == 200
    assert response.json()['accounts'][0]['currency'] == 'EUR'
    assert not demo.api.get('/api/capital/account').json()['connected']
    assert not any(url.endswith('/positions') for _, url, _ in demo.calls)


def test_discovery_requires_owner_auth_and_rejects_live_environment(demo):
    assert demo.api.get('/api/capital/accounts/discovery?environment=live').status_code == 422
    demo.api.app.dependency_overrides.clear()
    assert demo.api.get('/api/capital/accounts/discovery', headers={'x-internal-trigger': 'scheduler'}).status_code == 403
    assert not demo.calls


def test_search_requires_a_bounded_nonempty_term(demo):
    assert demo.api.get('/api/capital/markets').status_code == 422
    assert demo.api.get('/api/capital/markets?search=x').status_code == 422
    assert not demo.calls
