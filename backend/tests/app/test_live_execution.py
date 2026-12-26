import copy
import asyncio
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app import execution_config, practice_broker as broker, practice_execution as engine, automation, automation_store, position_manager
from domain.trading.practice import live_allocation
from test_execution import _analysis, _snapshot, _isolated
from test_automation import setup, draft, ApiClient
from app.practice_access import get_trading_user


DURABLE_ACCOUNT_LOCK = automation_store.account_lock


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setenv('OANDA_TRADING_ENVIRONMENT', 'live')
    monkeypatch.setenv('OANDA_ENVIRONMENT', 'live')
    monkeypatch.setenv('OANDA_ACCOUNT_ID', 'live-account')
    monkeypatch.setenv('OANDA_API_TOKEN', 'test-live-token')
    monkeypatch.delenv('LIVE_TRADING_ENABLED', raising=False)


@pytest.mark.parametrize('currency,amount', [('USD', 1000), ('SGD', 1001), ('SGD', 0), ('SGD', float('nan')), ('SGD', float('inf'))])
def test_live_allocation_fails_closed(currency, amount):
    with pytest.raises(ValueError):
        live_allocation(amount, currency)


def test_allocation_defaults_to_agreed_sgd_ceiling():
    assert live_allocation(None, 'SGD') == 1000
    assert live_allocation(500, 'SGD') == 500


def test_practice_flag_never_enables_live(live, monkeypatch):
    monkeypatch.setenv('AUTO_PRACTICE_ENABLED', 'true')
    assert execution_config.enabled() is False


def test_request_environment_is_isolated_and_restored(live):
    with execution_config.use_environment('practice'):
        assert execution_config.environment() == 'practice'
        with execution_config.use_environment('live'):
            assert execution_config.environment() == 'live'
        assert execution_config.environment() == 'practice'
    assert execution_config.environment() == 'live'


def test_demo_credentials_never_fall_back_to_live(live, monkeypatch):
    monkeypatch.delenv('OANDA_TRADING_ACCOUNT_ID', raising=False)
    monkeypatch.delenv('OANDA_TRADING_API_TOKEN', raising=False)
    with execution_config.use_environment('practice'):
        with pytest.raises(ValueError, match='practice'):
            broker.configuration()


def test_environment_specific_management_controls_do_not_enable_live(live, monkeypatch):
    monkeypatch.setenv('POSITION_MANAGEMENT_ENABLED', 'true')
    monkeypatch.setenv('PRACTICE_POSITION_MANAGEMENT_ENABLED', 'true')
    monkeypatch.setenv('LIVE_POSITION_MANAGEMENT_ENABLED', 'false')
    monkeypatch.setenv('PRACTICE_PYRAMIDING_ENABLED', 'true')
    monkeypatch.setenv('LIVE_PYRAMIDING_ENABLED', 'false')
    with execution_config.use_environment('practice'):
        assert execution_config.management_enabled()
        assert execution_config.campaign_enabled()
    assert not execution_config.management_enabled()
    assert not execution_config.campaign_enabled()


def test_account_activity_actions_and_legacy_records_cannot_cross_environments(live, monkeypatch):
    monkeypatch.setenv('OANDA_ACCOUNT_ID', 'same-id')
    monkeypatch.setenv('OANDA_TRADING_ACCOUNT_ID', 'same-id')
    rows = [
        {'environment': 'live', 'account_id': 'same-id', 'state': 'NEEDS_REVIEW'},
        {'environment': 'practice', 'account_id': 'same-id', 'state': 'CONFIRMED'},
        {'account_id': 'same-id', 'state': 'CONFIRMED'},
        {'environment': 'practice', 'account_id': 'another-account', 'state': 'NEEDS_REVIEW'},
    ]
    monkeypatch.setattr(automation_store, 'listing', lambda *args: rows)
    monkeypatch.setattr(automation_store, 'get', lambda *args: rows[0])
    with execution_config.use_environment('practice'):
        assert automation_store.scoped_listing('test-owner', 'ACTION#') == rows[1:3]
        assert not position_manager.unresolved('test-owner')
        with pytest.raises(ValueError, match='different broker account or environment'):
            automation_store.scoped_get('test-owner', 'ACTION#live-action')
    assert automation_store.scoped_listing('test-owner', 'ACTION#') == [rows[0]]
    assert position_manager.unresolved('test-owner')


def test_demo_and_live_broker_requests_use_their_own_origin_and_credentials(live, monkeypatch):
    monkeypatch.setenv('OANDA_TRADING_ACCOUNT_ID', 'practice-account')
    monkeypatch.setenv('OANDA_TRADING_API_TOKEN', 'test-practice-token')
    calls = []
    def request(method, url, **kwargs):
        calls.append((url, kwargs['headers']['Authorization']))
        return SimpleNamespace(status_code=200, json=lambda: {})
    monkeypatch.setattr(broker.requests, 'request', request)
    with execution_config.use_environment('practice'):
        broker.request('GET', '/summary')
    broker.request('GET', '/summary')
    assert calls == [
        ('https://api-fxpractice.oanda.com/v3/accounts/practice-account/summary', 'Bearer test-practice-token'),
        ('https://api-fxtrade.oanda.com/v3/accounts/live-account/summary', 'Bearer test-live-token'),
    ]


def test_identical_account_ids_use_separate_execution_locks(live, monkeypatch):
    records = {}
    def put(**kwargs):
        row = kwargs['Item']
        key = (row['PK'], row['SK'])
        assert key not in records
        records[key] = row
    def get(**kwargs):
        key = kwargs['Key']
        return {'Item': records[(key['PK'], key['SK'])]}
    def delete(**kwargs):
        key = kwargs['Key']
        del records[(key['PK'], key['SK'])]
    monkeypatch.setattr(automation_store, 'table', lambda: SimpleNamespace(put_item=put, get_item=get, delete_item=delete))
    with DURABLE_ACCOUNT_LOCK('shared-id') as verify_live:
        with execution_config.use_environment('practice'):
            with DURABLE_ACCOUNT_LOCK('shared-id') as verify_demo:
                verify_live()
                verify_demo()
                assert len(records) == 2
                assert ('PRACTICE_ACCOUNT#shared-id', 'LOCK') in records
                assert ('PRACTICE_ACCOUNT#practice#shared-id', 'LOCK') in records
    assert not records


def test_environment_specific_entry_switches_are_independent(live, monkeypatch):
    monkeypatch.setenv('AUTO_PRACTICE_ENABLED', 'true')
    monkeypatch.setenv('LIVE_TRADING_ENABLED', 'false')
    with execution_config.use_environment('practice'):
        assert execution_config.enabled()
    assert not execution_config.enabled()
    monkeypatch.setenv('AUTO_PRACTICE_ENABLED', 'false')
    monkeypatch.setenv('LIVE_TRADING_ENABLED', 'true')
    with execution_config.use_environment('practice'):
        assert not execution_config.enabled()
    assert execution_config.enabled()


def test_live_credentials_are_not_taken_from_practice_settings(live, monkeypatch):
    monkeypatch.setenv('OANDA_TRADING_ACCOUNT_ID', 'practice-account')
    monkeypatch.setenv('OANDA_TRADING_API_TOKEN', 'test-practice-token')
    assert broker.configuration() == ('live-account', 'test-live-token')


def test_read_only_live_request_uses_live_origin_without_enabling_orders(live, monkeypatch):
    calls = []
    def request(method, url, **kwargs):
        calls.append((method, url))
        return SimpleNamespace(status_code=200, json=lambda: {'account': {}})
    monkeypatch.setattr(broker.requests, 'request', request)
    assert broker.request('GET', '/summary') == {'account': {}}
    assert calls == [('GET', 'https://api-fxtrade.oanda.com/v3/accounts/live-account/summary')]
    with pytest.raises(ValueError, match='disabled'):
        broker.request('POST', '/orders', json={})
    assert len(calls) == 1


def test_legacy_plan_cannot_become_a_live_plan(live):
    with pytest.raises(ValueError, match='different broker environment'):
        execution_config.require_plan_context({'allocation': 1000, 'currency': 'SGD'})


def test_live_plan_requires_separate_authorisation(live):
    with pytest.raises(ValueError, match='explicitly authorised'):
        execution_config.require_plan_context({'environment': 'live', 'allocation': 1000, 'currency': 'SGD'})


def test_owner_check_is_not_bypassed_by_live_mode(live, monkeypatch):
    monkeypatch.setenv('AUTOMATION_OWNER_ID', 'owner')
    with pytest.raises(ValueError, match='configured account owner'):
        engine.require_owner('other-user')


@pytest.mark.usefixtures('_isolated')
def test_generic_confirmation_cannot_submit_live_money(monkeypatch):
    monkeypatch.setenv('OANDA_TRADING_ENVIRONMENT', 'live')
    monkeypatch.setenv('LIVE_TRADING_ENABLED', 'true')
    result = engine.execute(_analysis(), 'test-owner', confirm=True, request_id=uuid.uuid4().hex)
    assert result['order_placed'] is False
    assert result['status'] == 'BLOCKED'


@pytest.mark.usefixtures('_isolated')
def test_live_risk_uses_allocation_not_entire_account(monkeypatch):
    monkeypatch.setenv('OANDA_TRADING_ENVIRONMENT', 'live')
    snapshot = {**_snapshot(), 'currency': 'SGD', 'open_risk_amounts': []}
    monkeypatch.setattr(broker, 'snapshot', lambda symbol: snapshot)
    decision, _ = engine.assess(_analysis(), user_id='test-owner')
    assert decision['approved'] is True
    assert decision['allocation'] == 1000
    assert decision['equity'] == 10000
    assert decision['risk_basis'] == 1000
    assert decision['intent']['risk_amount'] <= 2.5


@pytest.mark.usefixtures('_isolated')
def test_existing_live_risk_cannot_use_the_larger_account_as_denominator(monkeypatch):
    monkeypatch.setenv('OANDA_TRADING_ENVIRONMENT', 'live')
    snapshot = {**_snapshot(), 'currency': 'SGD', 'open_risk_amounts': [10]}
    monkeypatch.setattr(broker, 'snapshot', lambda symbol: snapshot)
    decision, _ = engine.assess(_analysis(), user_id='test-owner')
    assert decision['approved'] is False


@pytest.mark.usefixtures('_isolated')
def test_authorised_live_execution_uses_the_existing_risk_path_with_a_mocked_broker(monkeypatch):
    monkeypatch.setenv('OANDA_TRADING_ENVIRONMENT', 'live')
    monkeypatch.setenv('OANDA_ENVIRONMENT', 'live')
    monkeypatch.setenv('LIVE_TRADING_ENABLED', 'true')
    snapshot = {**_snapshot(), 'environment': 'live', 'currency': 'SGD', 'open_risk_amounts': []}
    monkeypatch.setattr(broker, 'snapshot', lambda symbol: snapshot)
    calls = []
    def submit(*args):
        calls.append(args)
        return {'orderFillTransaction': {'id': '5', 'tradeOpened': {'tradeID': '6'}}, 'stopLossOrderTransaction': {'id': '7'}}
    monkeypatch.setattr(broker, 'submit', submit)
    decision = engine.execute(_analysis(), 'test-owner', confirm=True, confirm_live=True,
                              request_id=uuid.uuid4().hex, expected_account='test-account', before_submit=lambda: None)
    assert decision['status'] == 'OPEN'
    assert decision['environment'] == 'live'
    assert decision['intent']['risk_amount'] <= 2.5
    assert len(calls) == 1


def configure_live_plan(setup, monkeypatch):
    client, rows, calls = setup
    monkeypatch.setenv('OANDA_ACCOUNT_ID', 'live-account')
    monkeypatch.setenv('OANDA_TRADING_ENVIRONMENT', 'live')
    monkeypatch.setenv('LIVE_TRADING_ENABLED', 'true')
    monkeypatch.setattr(broker, 'account_status', lambda: {'account_id': 'live-account', 'currency': 'SGD', 'equity': 10000, 'environment': 'live', 'balance': 10000})
    monkeypatch.setattr(broker, 'snapshot', lambda symbol: {'account_id': 'live-account', 'currency': 'SGD', 'equity': 10000})
    plan = draft(client, environment='live', allocation_currency='SGD')
    return client, rows, calls, plan


def test_draft_live_plan_is_not_authorised(setup, monkeypatch):
    client, rows, calls, plan = configure_live_plan(setup, monkeypatch)
    assert plan['state'] == 'DRAFT'
    assert plan['live_authorized'] is False
    assert calls == []


@pytest.mark.parametrize('body', [{'confirm_practice': True}, {'confirm_live': True}, {'confirm_live': True, 'account_id': 'wrong-account'}])
def test_live_arm_rejects_practice_confirmation_or_wrong_account(setup, monkeypatch, body):
    client, rows, calls, plan = configure_live_plan(setup, monkeypatch)
    response = client.post(f"/api/automation/plans/{plan['plan_id']}/arm", json=body)
    assert response.status_code == 422
    assert rows[('owner', plan['plan_id'])]['state'] == 'DRAFT'
    assert calls == []


def test_live_authorisation_is_bound_to_account_and_revoked_on_pause(setup, monkeypatch):
    client, rows, calls, plan = configure_live_plan(setup, monkeypatch)
    response = client.post(f"/api/automation/plans/{plan['plan_id']}/arm", json={'confirm_live': True, 'account_id': 'live-account'})
    assert response.status_code == 200
    assert response.json()['live_authorized'] is True
    response = client.post(f"/api/automation/plans/{plan['plan_id']}/pause")
    assert response.json()['live_authorized'] is False
    assert calls == []


def test_wrong_owner_status_exposes_only_their_own_identity(setup, monkeypatch):
    client, rows, calls = setup
    client.app.dependency_overrides[get_trading_user] = lambda: 'not-owner'
    response = client.get('/api/automation/account')
    assert response.status_code == 200
    assert response.json()['owner_authorized'] is False
    assert response.json()['authenticated_user_id'] == 'not-owner'
    assert response.json()['account_id'] is None
    assert response.json()['execution_enabled'] is False


def test_legacy_live_draft_requires_review_before_new_level_rules_apply(setup, monkeypatch):
    client, rows, calls, plan = configure_live_plan(setup, monkeypatch)
    rows[('owner', plan['plan_id'])].pop('level_policy_version')
    response = client.post(f"/api/automation/plans/{plan['plan_id']}/arm", json={'confirm_live': True, 'account_id': 'live-account'})
    assert response.status_code == 422
    assert 'Trade-level rules were corrected' in response.json()['detail']
    assert calls == []


def test_previously_armed_live_plan_is_paused_instead_of_silently_reinterpreted(setup, monkeypatch):
    client, rows, calls, plan = configure_live_plan(setup, monkeypatch)
    response = client.post(f"/api/automation/plans/{plan['plan_id']}/arm", json={'confirm_live': True, 'account_id': 'live-account'})
    assert response.status_code == 200
    rows[('owner', plan['plan_id'])].pop('level_policy_version')
    asyncio.run(automation.run_cycle())
    assert rows[('owner', plan['plan_id'])]['state'] == 'PAUSED'
    assert rows[('owner', plan['plan_id'])]['live_authorized'] is False
    assert calls == []


def test_position_refresh_failure_stops_the_entry_cycle(setup, monkeypatch):
    client, rows, calls, plan = configure_live_plan(setup, monkeypatch)
    monkeypatch.setattr(automation.position_tracking, 'refresh_positions', lambda owner: ([], ['uncertain-attempt']))
    result = asyncio.run(automation.run_cycle())
    assert result['status'] == 'BLOCKED'
    assert calls == []


@pytest.mark.usefixtures('_isolated')
def test_live_cached_analysis_from_old_level_rules_cannot_approve(monkeypatch):
    monkeypatch.setenv('OANDA_TRADING_ENVIRONMENT', 'live')
    result, _ = engine.assess(_analysis(level_policy_version=None), user_id='test-owner')
    assert result['approved'] is False
    assert 'corrected saved ATR settings' in result['gateway_reasons'][0]
