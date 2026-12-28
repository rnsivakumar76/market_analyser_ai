import asyncio
import copy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError
from fastapi import FastAPI
import httpx

from app import automation, automation_store, practice_broker, practice_execution, main, execution_config
from app.models import AutomationPlanRequest
from app.practice_access import get_practice_owner


class ApiClient:
    def __init__(self, app):
        self.app = app

    def request(self, method, path, **kwargs):
        async def send():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://test') as client:
                return await client.request(method, path, **kwargs)
        return asyncio.run(send())

    def get(self, path, **kwargs):
        return self.request('GET', path, **kwargs)

    def post(self, path, **kwargs):
        return self.request('POST', path, **kwargs)


RULES = {'conviction_threshold': 70, 'adx_threshold': 25, 'atr_multiplier_tp': 3,
         'atr_multiplier_sl': 1.5, 'portfolio_value': 10000, 'risk_per_trade_percent': 1,
         'aggressiveness_mode': 'balanced'}


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv('OANDA_TRADING_ENVIRONMENT', 'practice')
    monkeypatch.setenv('AUTOMATION_OWNER_ID', 'owner')
    monkeypatch.setenv('AUTO_PRACTICE_ENABLED', 'true')
    monkeypatch.setenv('JWT_SECRET_KEY', 'test-only-explicit-key')
    monkeypatch.setenv('AUTOMATION_RULE_ARN', 'test-rule')
    rows = {}
    calls = []

    def put(user, plan, expected_version=None):
        key = (user, plan['plan_id'])
        existing = rows.get(key)
        if (existing and existing['version'] != expected_version) or (not existing and expected_version is not None):
            raise ClientError({'Error': {'Code': 'ConditionalCheckFailedException'}}, 'PutItem')
        saved = {**copy.deepcopy(plan), 'version': (expected_version or 0) + 1,
                 'updated_at': datetime.now(timezone.utc).isoformat()}
        rows[key] = saved
        return copy.deepcopy(saved)

    evaluations = []
    def put_evaluation(user, evaluation, account_id):
        evaluations.append({**copy.deepcopy(evaluation), 'account_id':account_id, 'owner':user})
    monkeypatch.setattr(automation_store, 'put_evaluation', put_evaluation)
    monkeypatch.setattr(automation_store, 'plan_evaluations', lambda user, plan_id, limit: [row for row in reversed(evaluations) if row['owner']==user and row['plan_id']==plan_id and execution_config.matches_record(row)][:limit])
    monkeypatch.setattr(automation_store, 'put_plan', put)
    monkeypatch.setattr(automation_store, 'get', lambda user, key: copy.deepcopy(rows.get((user, key.removeprefix('PLAN#')))))
    monkeypatch.setattr(automation_store, 'listing', lambda user, prefix: [copy.deepcopy(plan) for (owner, _), plan in rows.items() if owner == user and prefix == 'PLAN#'])
    monkeypatch.setattr(automation, 'strategy', lambda user: copy.deepcopy(RULES))
    monkeypatch.setattr(practice_broker, 'account_status', lambda: {'account_id': 'practice-id', 'currency': 'USD', 'equity': 10000, 'environment': 'practice', 'balance': 10000})
    monkeypatch.setattr(practice_broker, 'snapshot', lambda symbol: {'account_id': 'practice-id', 'currency': 'USD', 'equity': 10000})
    from app import config_loader
    monkeypatch.setattr(config_loader, 'load_config', lambda **kwargs: {})
    monkeypatch.setattr(config_loader, 'get_instruments', lambda config: [{'symbol': 'EURUSD', 'name': 'Euro'}])

    async def analyses(*args, **kwargs):
        return {'is_stale': False}

    def latest(*args):
        return SimpleNamespace(symbol='EURUSD', trade_signal=SimpleNamespace(trade_quality=SimpleNamespace(quality_score=80)), trade_plan=SimpleNamespace(direction='long'))

    def execute(*args, **kwargs):
        kwargs['before_submit']()
        calls.append(kwargs)
        return {'status': 'OPEN', 'order_placed': True, 'gateway_reasons': ['All checks passed']}

    monkeypatch.setattr(main, 'analyze_all', analyses)
    monkeypatch.setattr(main, '_latest_analysis_for', latest)
    monkeypatch.setattr(practice_execution, 'assess', lambda *args: ({'approved': True, 'gateway_reasons': []}, None))
    monkeypatch.setattr(practice_execution, 'execute', execute)
    app = FastAPI()
    app.include_router(automation.router)
    app.dependency_overrides[get_practice_owner] = lambda: 'owner'
    return ApiClient(app), rows, calls


def draft(client, **overrides):
    payload = {'name': 'Euro practice plan', 'symbol': 'EURUSD', 'allocation': 1000, 'timezone': 'UTC',
               'weekdays': list(range(7)), 'start_time': '00:00', 'end_time': '23:59'}
    payload.update(overrides)
    response = client.post('/api/automation/plans', json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def arm(client, plan):
    response = client.post(f"/api/automation/plans/{plan['plan_id']}/arm", json={'confirm_practice': True})
    assert response.status_code == 200, response.text
    return response.json()


def test_evaluation_store_is_bounded_scoped_and_readonly_guarded(monkeypatch):
    from unittest.mock import MagicMock
    from app import execution_diagnostics
    table=MagicMock()
    rows=[{'PK':'AUTOMATION#owner','SK':'EVALUATION#p#1','broker':'oanda','environment':'practice','account_id':'expected'},
          {'PK':'AUTOMATION#owner','SK':'EVALUATION#p#2','broker':'capital','environment':'practice','account_id':'expected'},
          {'PK':'AUTOMATION#owner','SK':'EVALUATION#p#3','broker':'oanda','environment':'live','account_id':'expected'},
          {'PK':'AUTOMATION#owner','SK':'EVALUATION#p#4','broker':'oanda','environment':'practice','account_id':'other'}]
    table.query.return_value={'Items':rows}
    monkeypatch.setattr(automation_store,'table',lambda:table)
    monkeypatch.setenv('OANDA_TRADING_ACCOUNT_ID','expected')
    with execution_config.use_environment('practice'),execution_config.use_broker('oanda'):
        result=automation_store.plan_evaluations('owner','p',50)
    assert len(result)==1
    assert table.query.call_args.kwargs['Limit']==50
    assert table.query.call_args.kwargs['ScanIndexForward'] is False
    assert table.query.call_args.kwargs['ExpressionAttributeValues'][':prefix']=='EVALUATION#p#'
    with execution_diagnostics.read_only(),pytest.raises(ValueError):
        automation_store.put_evaluation('owner',{},'expected')
    table.put_item.assert_not_called()


def test_momentum_execution_rejects_legacy_quality_model():
    from domain.constants import EXEC_LEVEL_POLICY_VERSION, INTRADAY_MOMENTUM_VERSION
    quality=SimpleNamespace(model_version='trade-quality-rules-v1')
    analysis=SimpleNamespace(level_policy_version=EXEC_LEVEL_POLICY_VERSION,strategy_mode=INTRADAY_MOMENTUM_VERSION,
                             last_updated=datetime.now(timezone.utc).isoformat(),trade_signal=SimpleNamespace(trade_quality=quality))
    with pytest.raises(ValueError,match='matching versioned'):
        practice_execution.require_analysis_context(analysis,None)
    quality.model_version=INTRADAY_MOMENTUM_VERSION
    practice_execution.require_analysis_context(analysis,None)


def test_momentum_draft_is_explicit_and_legacy_mode_is_unchanged(setup):
    client, rows, calls = setup
    original=draft(client,mode='intraday')
    candidate=draft(client,mode='intraday_momentum_v1')
    assert candidate['mode']=='intraday_momentum_v1'
    assert candidate['state']=='DRAFT'
    assert rows[('owner',original['plan_id'])]['mode']=='intraday'
    assert calls==[]


def test_worker_records_plan_evaluations_without_claiming_a_broker_fill(setup):
    client, rows, calls = setup
    plan=arm(client,draft(client))
    asyncio.run(automation.run_environment_cycle())
    response=client.get(f"/api/automation/plans/{plan['plan_id']}/evaluations")
    assert response.status_code==200
    records=response.json()['evaluations']
    assert any(row['stage']=='execution_assessment' for row in records)
    submission=next(row for row in records if row['stage']=='submission')
    assert submission['request_id']==calls[0]['request_id']
    assert submission['checks'][0]['status']=='unknown'
    assert 'account_id' not in submission
    assert response.json()['complete_history'] is False


def test_failed_evaluation_persistence_prevents_submission(setup,monkeypatch):
    client, rows, calls = setup
    arm(client,draft(client))
    def fail(*args):
        raise RuntimeError('storage unavailable')
    monkeypatch.setattr(automation_store,'put_evaluation',fail)
    with pytest.raises(RuntimeError,match='storage unavailable'):
        asyncio.run(automation.run_environment_cycle())
    assert calls==[]


@pytest.mark.parametrize('environment,currency', [('practice', 'USD'), ('live', 'SGD')])
def test_readiness_never_changes_authorization_or_plan_state(setup, monkeypatch, environment, currency):
    client, rows, calls = setup
    monkeypatch.setenv('OANDA_TRADING_ENVIRONMENT', environment)
    monkeypatch.setenv('LIVE_TRADING_ENABLED', 'true')
    monkeypatch.setenv('OANDA_ACCOUNT_ID', 'practice-id')
    monkeypatch.setenv('OANDA_TRADING_ACCOUNT_ID', 'practice-id')
    monkeypatch.setenv('DYNAMODB_TABLE', 'test-table')
    monkeypatch.setattr(practice_broker, 'account_status', lambda: {'account_id': 'practice-id', 'currency': currency, 'equity': 10000})
    monkeypatch.setattr(practice_broker, 'snapshot', lambda symbol: {'account_id': 'practice-id', 'currency': currency, 'equity': 10000,
        'quotes': {'time': datetime.now(timezone.utc).isoformat()}})
    plan = draft(client, environment=environment, allocation_currency=currency)
    before = copy.deepcopy(rows)
    response = client.get(f"/api/automation/plans/{plan['plan_id']}/readiness?environment={environment}")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['prerequisites_passed'] is True
    assert result['read_only'] is True
    assert result['activation_authorized'] is False
    assert result['order_submitted'] is False
    assert result['plan_version'] == plan['version']
    assert response.headers['x-diagnostic-id'] == result['diagnostic_id']
    assert response.headers['cache-control'] == 'no-store'
    assert {check['stage'] for check in result['checks'] if check['status'] == 'not_checked'} == {'authorization', 'signal_and_order'}
    assert rows == before
    assert calls == []


def test_overview_is_record_only_and_exactly_account_bound(setup, monkeypatch):
    client, rows, calls = setup
    plan = draft(client)
    monkeypatch.setenv('OANDA_TRADING_ACCOUNT_ID', 'practice-id')
    rows[('owner', 'other')] = {**plan, 'plan_id': 'other', 'account_id': 'other-account'}
    before = copy.deepcopy(rows)
    def forbidden(*args, **kwargs):
        pytest.fail('Overview must not refresh broker positions or write records')
    monkeypatch.setattr(automation.position_tracking, 'refresh_positions', forbidden)
    monkeypatch.setattr(automation_store, 'put_plan', forbidden)
    monkeypatch.setattr(practice_broker, 'account_status', forbidden)
    response = client.get('/api/automation/overview?environment=practice')
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['account_id'] == 'practice-id'
    assert [p['plan_id'] for p in result['plans']] == [plan['plan_id']]
    assert result['decisions'] == []
    assert rows == before and calls == []


@pytest.mark.parametrize('broker_name,environment', [('oanda', 'practice'), ('oanda', 'live'), ('capital', 'practice')])
def test_overview_separates_broker_and_environment_records(setup, monkeypatch, broker_name, environment):
    client, _, calls = setup
    for key in ('OANDA_TRADING_ACCOUNT_ID', 'OANDA_ACCOUNT_ID', 'CAPITAL_DEMO_ACCOUNT_ID'):
        monkeypatch.setenv(key, 'shared-id')
    row = {'account_id': 'shared-id', 'symbol': 'BTC', 'evaluated_at': '2026-12-27T00:00:00Z',
           'approved': False, 'order_placed': False, 'status': 'NEEDS_REVIEW'}
    attempts = [{**row, 'broker': b, 'environment': e} for b, e in [('oanda', 'practice'), ('oanda', 'live'), ('capital', 'practice')]]
    monkeypatch.setattr(automation_store, 'listing', lambda user, prefix: copy.deepcopy(attempts) if prefix == 'ATTEMPT#' else [])
    response = client.get(f'/api/automation/overview?broker={broker_name}&environment={environment}')
    assert response.status_code == 200, response.text
    decisions = response.json()['decisions']
    assert len(decisions) == 1
    assert (decisions[0]['broker'], decisions[0]['environment']) == (broker_name, environment)
    assert decisions[0]['status'] == 'NEEDS_REVIEW' and calls == []


def test_overview_requires_owner_and_configured_account(setup, monkeypatch):
    client, _, calls = setup
    monkeypatch.delenv('OANDA_TRADING_ACCOUNT_ID', raising=False)
    assert client.get('/api/automation/overview?environment=practice').status_code == 422
    client.app.dependency_overrides.clear()
    assert client.get('/api/automation/overview?environment=practice').status_code in (401, 403)
    assert calls == []


def test_readiness_requires_authenticated_owner(setup):
    client, _, calls = setup
    plan = draft(client)
    client.app.dependency_overrides.clear()
    response = client.get(f"/api/automation/plans/{plan['plan_id']}/readiness")
    assert response.status_code in (401, 403)
    assert len(response.json()['diagnostic_id']) == 32
    assert calls == []


@pytest.mark.parametrize('query', ['broker=capital', 'environment=live'])
def test_readiness_cannot_cross_plan_scope(setup, query):
    client, _, calls = setup
    plan = draft(client)
    response = client.get(f"/api/automation/plans/{plan['plan_id']}/readiness?{query}")
    assert response.status_code == 404
    assert calls == []


def test_request_validation_preserves_422_and_uses_a_server_generated_reference(setup):
    client, _, calls = setup
    plan = draft(client)
    supplied = 'c' * 32
    response = client.post(f"/api/automation/plans/{plan['plan_id']}/arm", json={'confirm_practice': 'not-a-boolean'},
                           headers={'X-Diagnostic-ID': supplied})
    assert response.status_code == 422
    result = response.json()
    assert result['error_code'] == 'INVALID_REQUEST' and isinstance(result['detail'], list)
    assert len(result['diagnostic_id']) == 32 and result['diagnostic_id'] != supplied
    assert result['diagnostic_id'] == response.headers['x-diagnostic-id']
    assert calls == []


def test_unexpected_readiness_failure_is_safe_and_traceable(setup, monkeypatch, caplog):
    client, _, calls = setup
    plan = draft(client)

    def broken_storage(*args):
        raise RuntimeError('private-storage-payload')

    monkeypatch.setattr(automation_store, 'scoped_get', broken_storage)
    response = client.get(f"/api/automation/plans/{plan['plan_id']}/readiness")
    assert response.status_code == 500
    result = response.json()
    assert result['stage'] == 'plan_lookup'
    assert result['diagnostic_id'] in caplog.text
    assert 'private-storage-payload' not in response.text + caplog.text
    assert calls == []


def test_readiness_reports_disabled_switch_without_changing_it(setup, monkeypatch):
    client, rows, calls = setup
    plan = draft(client)
    monkeypatch.setenv('AUTO_PRACTICE_ENABLED', 'false')
    before = copy.deepcopy(rows)
    response = client.get(f"/api/automation/plans/{plan['plan_id']}/readiness")
    assert response.status_code == 200
    result = response.json()
    assert result['prerequisites_passed'] is False
    assert any(check['error_code'] == 'EXECUTION_SWITCH_FAILED' for check in result['checks'])
    assert rows == before and calls == []
    assert not execution_config.enabled()


def test_readiness_hides_exception_payloads_and_keeps_plan_unchanged(setup, monkeypatch, caplog):
    import logging
    client, rows, calls = setup
    plan = draft(client)
    before = copy.deepcopy(rows)

    def failed_snapshot(symbol):
        raise RuntimeError('private-api-token-and-account-payload')

    monkeypatch.setattr(practice_broker, 'snapshot', failed_snapshot)
    with caplog.at_level(logging.INFO, logger='app.execution_diagnostics'):
        response = client.get(f"/api/automation/plans/{plan['plan_id']}/readiness")
    result = response.json()
    assert result['prerequisites_passed'] is False
    assert any(check['error_code'] == 'BROKER_SNAPSHOT_FAILED' for check in result['checks'])
    assert any(check['stage'] == 'snapshot_binding' and check['status'] == 'not_checked' for check in result['checks'])
    assert 'private-api-token-and-account-payload' not in response.text + caplog.text
    assert 'practice-id' not in response.text + caplog.text
    assert result['diagnostic_id'] in caplog.text
    assert rows == before and calls == []


def test_readiness_rejects_changed_plan_version(setup, monkeypatch):
    client, rows, _ = setup
    plan = draft(client)
    monkeypatch.setenv('DYNAMODB_TABLE', 'test-table')

    def changed_snapshot(symbol):
        rows[('owner', plan['plan_id'])]['version'] += 1
        return {'account_id': 'practice-id', 'currency': 'USD', 'equity': 10000,
                'quotes': {'time': datetime.now(timezone.utc).isoformat()}}

    monkeypatch.setattr(practice_broker, 'snapshot', changed_snapshot)
    response = client.get(f"/api/automation/plans/{plan['plan_id']}/readiness")
    result = response.json()
    assert result['prerequisites_passed'] is False
    assert any(check['error_code'] == 'PLAN_VERSION_FAILED' for check in result['checks'])
    assert result['plan_version'] == plan['version']


def test_activation_rejection_has_matching_stage_and_log_reference(setup, monkeypatch, caplog):
    import logging
    from app import execution_diagnostics as diagnostics
    client, rows, calls = setup
    plan = draft(client)

    def bad_quote(symbol):
        with diagnostics.stage('quote_identity'):
            raise ValueError('The returned quote does not match the reviewed instrument')

    monkeypatch.setattr(practice_broker, 'snapshot', bad_quote)
    with caplog.at_level(logging.INFO, logger='app.execution_diagnostics'):
        response = client.post(f"/api/automation/plans/{plan['plan_id']}/arm", json={'confirm_practice': True})
    assert response.status_code == 422
    result = response.json()
    assert result['stage'] == 'quote_identity'
    assert result['error_code'] == 'QUOTE_IDENTITY_FAILED'
    assert result['diagnostic_id'] == response.headers['x-diagnostic-id']
    assert result['diagnostic_id'] in caplog.text
    assert rows[('owner', plan['plan_id'])]['state'] == 'DRAFT' and calls == []


@pytest.mark.parametrize('state', ['DRAFT', 'PAUSED', 'ARCHIVED'])
def test_soft_delete_retains_unused_plan_audit_record_but_hides_it(setup, state):
    client, rows, calls = setup
    plan = draft(client)
    rows[('owner', plan['plan_id'])]['state'] = state
    response = client.post(f"/api/automation/plans/{plan['plan_id']}/delete", json={
        'confirm': True, 'account_id': plan['account_id'], 'confirm_name': plan['name'], 'version': plan['version']})
    assert response.status_code == 200, response.text
    saved = rows[('owner', plan['plan_id'])]
    assert saved['state'] == 'DELETED'
    assert saved['deleted_at']
    assert saved['live_authorized'] is False
    assert saved['management_authorized'] is False
    assert client.get('/api/automation/plans').json()['plans'] == []
    assert client.post(f"/api/automation/plans/{plan['plan_id']}/arm", json={'confirm_practice': True}).status_code == 404
    assert client.post(f"/api/automation/plans/{plan['plan_id']}/archive").status_code == 404
    asyncio.run(automation.run_cycle())
    assert calls == []


@pytest.mark.parametrize('override', [{'confirm': False}, {'account_id': 'wrong'}, {'confirm_name': 'wrong'}, {'version': 99}])
def test_delete_requires_exact_account_name_confirmation_and_current_version(setup, override):
    client, rows, calls = setup
    plan = draft(client)
    body = {'confirm': True, 'account_id': plan['account_id'], 'confirm_name': plan['name'], 'version': plan['version'], **override}
    response = client.post(f"/api/automation/plans/{plan['plan_id']}/delete", json=body)
    assert response.status_code == 409
    assert rows[('owner', plan['plan_id'])]['state'] == 'DRAFT'
    assert calls == []


@pytest.mark.parametrize('state', ['ARMED', 'ACTIVE', 'FIRING', 'COMPLETED', 'NEEDS_REVIEW'])
def test_delete_cannot_remove_executable_inflight_or_completed_plans(setup, state):
    client, rows, calls = setup
    plan = draft(client)
    rows[('owner', plan['plan_id'])]['state'] = state
    response = client.post(f"/api/automation/plans/{plan['plan_id']}/delete", json={
        'confirm': True, 'account_id': plan['account_id'], 'confirm_name': plan['name'], 'version': plan['version']})
    assert response.status_code == 409
    assert rows[('owner', plan['plan_id'])]['state'] == state
    assert calls == []


def test_delete_rejects_archived_plan_with_durable_execution_history(setup, monkeypatch):
    client, rows, calls = setup
    plan = draft(client)
    rows[('owner', plan['plan_id'])]['state'] = 'ARCHIVED'
    listing = automation_store.listing
    monkeypatch.setattr(automation_store, 'listing', lambda user, prefix: (
        [{'plan_id': plan['plan_id'], 'account_id': plan['account_id'], 'environment': 'practice'}]
        if prefix == 'ATTEMPT#' else listing(user, prefix)))
    response = client.post(f"/api/automation/plans/{plan['plan_id']}/delete", json={
        'confirm': True, 'account_id': plan['account_id'], 'confirm_name': plan['name'], 'version': plan['version']})
    assert response.status_code == 409
    assert rows[('owner', plan['plan_id'])]['state'] == 'ARCHIVED'
    assert calls == []


def test_delete_rejects_a_plan_from_another_environment_or_owner(setup):
    client, rows, calls = setup
    plan = draft(client)
    body = {'confirm': True, 'account_id': plan['account_id'], 'confirm_name': plan['name'], 'version': plan['version']}
    assert client.post(f"/api/automation/plans/{plan['plan_id']}/delete?environment=live", json=body).status_code == 404
    client.app.dependency_overrides[get_practice_owner] = lambda: 'another-owner'
    assert client.post(f"/api/automation/plans/{plan['plan_id']}/delete", json=body).status_code == 404
    assert rows[('owner', plan['plan_id'])]['state'] == 'DRAFT'
    assert calls == []


def test_delete_fails_closed_on_concurrent_plan_change(setup, monkeypatch):
    client, rows, calls = setup
    plan = draft(client)
    def conflict(*args, **kwargs):
        raise ClientError({'Error': {'Code': 'ConditionalCheckFailedException'}}, 'PutItem')
    monkeypatch.setattr(automation_store, 'put_plan', conflict)
    response = client.post(f"/api/automation/plans/{plan['plan_id']}/delete", json={
        'confirm': True, 'account_id': plan['account_id'], 'confirm_name': plan['name'], 'version': plan['version']})
    assert response.status_code == 409
    assert rows[('owner', plan['plan_id'])]['state'] == 'DRAFT'
    assert calls == []


def test_draft_is_not_armed_and_cannot_fire(setup):
    client, rows, calls = setup
    plan = draft(client)
    assert plan['state'] == 'DRAFT'
    asyncio.run(automation.run_cycle())
    assert calls == []


def test_explicit_confirmation_is_required_to_arm(setup):
    client, rows, calls = setup
    plan = draft(client)
    response = client.post(f"/api/automation/plans/{plan['plan_id']}/arm", json={'confirm_practice': False})
    assert response.status_code == 422
    assert rows[('owner', plan['plan_id'])]['state'] == 'DRAFT'


def test_armed_plan_fires_once_then_stops(setup):
    client, rows, calls = setup
    plan = arm(client, draft(client))
    asyncio.run(automation.run_cycle())
    asyncio.run(automation.run_cycle())
    assert len(calls) == 1
    assert rows[('owner', plan['plan_id'])]['state'] == 'COMPLETED'
    assert calls[0]['expected_account'] == 'practice-id'


def test_pause_prevents_execution(setup):
    client, rows, calls = setup
    plan = arm(client, draft(client))
    response = client.post(f"/api/automation/plans/{plan['plan_id']}/pause")
    assert response.status_code == 200
    asyncio.run(automation.run_cycle())
    assert calls == []


def test_expired_plan_never_executes(setup):
    client, rows, calls = setup
    plan = arm(client, draft(client))
    rows[('owner', plan['plan_id'])]['expires_at'] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    asyncio.run(automation.run_cycle())
    assert calls == []
    assert rows[('owner', plan['plan_id'])]['state'] == 'EXPIRED'


def test_changed_rules_pause_plan(setup, monkeypatch):
    client, rows, calls = setup
    plan = arm(client, draft(client))
    monkeypatch.setattr(automation, 'strategy', lambda owner: {**RULES, 'adx_threshold': 30})
    asyncio.run(automation.run_cycle())
    assert calls == []
    assert rows[('owner', plan['plan_id'])]['state'] == 'PAUSED'


def test_ineligible_setup_keeps_waiting(setup, monkeypatch):
    client, rows, calls = setup
    plan = arm(client, draft(client))
    monkeypatch.setattr(practice_execution, 'assess', lambda *args: ({'approved': False, 'gateway_reasons': ['Waiting for trigger']}, None))
    asyncio.run(automation.run_cycle())
    assert calls == []
    current = rows[('owner', plan['plan_id'])]
    assert current['state'] == 'ARMED'
    assert current['reason'] == 'Waiting for trigger'


def test_failed_atomic_claim_never_executes(setup, monkeypatch):
    client, rows, calls = setup
    arm(client, draft(client))
    def conflict(*args, **kwargs):
        raise ClientError({'Error': {'Code': 'ConditionalCheckFailedException'}}, 'PutItem')
    monkeypatch.setattr(automation_store, 'put_plan', conflict)
    asyncio.run(automation.run_cycle())
    assert calls == []


def test_unknown_submission_stops_the_plan(setup, monkeypatch):
    client, rows, calls = setup
    plan = arm(client, draft(client))
    monkeypatch.setattr(practice_execution, 'execute', lambda *args, **kwargs: {'status': 'NEEDS_REVIEW', 'order_placed': False, 'execution_blocked': 'Unknown outcome'})
    asyncio.run(automation.run_cycle())
    assert rows[('owner', plan['plan_id'])]['state'] == 'NEEDS_REVIEW'


def test_other_owner_cannot_read_a_plan(setup):
    client, rows, calls = setup
    plan = draft(client)
    client.app.dependency_overrides[get_practice_owner] = lambda: 'another-user'
    response = client.post(f"/api/automation/plans/{plan['plan_id']}/pause")
    assert response.status_code == 404


@pytest.mark.parametrize('overrides', [{'timezone': 'Invalid/Timezone'}, {'risk_pct': 1}, {'allocation': -1},
                                      {'weekdays': [7]}, {'weekdays': []}, {'start_time': '25:00'},
                                      {'start_time': '08:00', 'end_time': '08:00'}])
def test_invalid_plan_rejected(overrides):
    with pytest.raises(ValueError):
        AutomationPlanRequest(name='Test', symbol='EURUSD', **({'allocation': 1000} | overrides))


def test_header_bypass_cannot_authorize_automation(monkeypatch):
    app = FastAPI()
    app.include_router(automation.router)
    client = ApiClient(app)
    response = client.get('/api/automation/plans', headers={'x-internal-trigger': 'scheduler'})
    assert response.status_code == 403


def test_unconfigured_auth_secret_blocks_automation(monkeypatch):
    monkeypatch.delenv('JWT_SECRET_KEY', raising=False)
    app = FastAPI()
    app.include_router(automation.router)
    assert ApiClient(app).get('/api/automation/plans').status_code == 503


def test_managed_plan_requires_separate_authorization_and_server_switches(setup, monkeypatch):
    client, _, _ = setup
    policy = {'enabled': True, 'break_even': True, 'trailing': True, 'partial_exits': True, 'pyramiding': True}
    plan = draft(client, management=policy)
    path = f"/api/automation/plans/{plan['plan_id']}/arm"
    monkeypatch.setenv('POSITION_MANAGEMENT_ENABLED', 'false')
    monkeypatch.setenv('PYRAMIDING_ENABLED', 'false')
    assert client.post(path, json={'confirm_practice': True, 'confirm_management': True}).status_code == 422
    monkeypatch.setenv('POSITION_MANAGEMENT_ENABLED', 'true')
    monkeypatch.setenv('PYRAMIDING_ENABLED', 'true')
    assert client.post(path, json={'confirm_practice': True}).status_code == 422
    response = client.post(path, json={'confirm_practice': True, 'confirm_management': True})
    assert response.status_code == 200
    assert response.json()['management_authorized'] is True


def test_explicit_campaign_lifecycle_permits_three_stages_without_rearming(setup, monkeypatch):
    from app import position_manager
    client, rows, calls = setup
    monkeypatch.setenv('POSITION_MANAGEMENT_ENABLED', 'true')
    monkeypatch.setenv('PYRAMIDING_ENABLED', 'true')
    monkeypatch.setattr(position_manager, 'run_cycle', lambda owner: None)
    monkeypatch.setattr(practice_execution, 'assess', lambda *args, **kwargs: ({'approved': True, 'gateway_reasons': []}, None))
    policy = {'enabled': True, 'break_even': True, 'trailing': True, 'partial_exits': True, 'pyramiding': True}
    plan = draft(client, management=policy)
    assert client.post(f"/api/automation/plans/{plan['plan_id']}/arm", json={'confirm_practice': True, 'confirm_management': True}).status_code == 200
    def execute(*args, **kwargs):
        kwargs['before_submit']()
        stage = len(calls)
        calls.append(kwargs)
        return {'status': 'OPEN', 'order_placed': True, 'campaign_stage': stage, 'gateway_reasons': []}
    monkeypatch.setattr(practice_execution, 'execute', execute)
    for expected in ('ACTIVE', 'ACTIVE', 'COMPLETED'):
        asyncio.run(automation.run_cycle())
        assert rows[('owner', plan['plan_id'])]['state'] == expected
    asyncio.run(automation.run_cycle())
    assert len(calls) == 3
    assert len({call['request_id'] for call in calls}) == 3


def test_close_api_requires_exact_account_and_explicit_confirmation(setup, monkeypatch):
    from app import position_manager
    client, _, calls = setup
    monkeypatch.setattr(practice_broker, 'configuration', lambda: ('practice-id', 'unused'))
    monkeypatch.setattr(position_manager, 'perform', lambda *args: calls.append(args))
    path = f"/api/automation/activity/{'a' * 32}/close"
    assert client.post(path, json={'action_id': 'b' * 32, 'account_id': 'practice-id'}).status_code == 409
    assert client.post(path, json={'action_id': 'b' * 32, 'account_id': 'other', 'confirm': True}).status_code == 409
    assert not calls


def test_demo_and_live_plans_are_isolated_without_changing_global_configuration(setup, monkeypatch):
    client, rows, calls = setup
    monkeypatch.setenv('OANDA_ACCOUNT_ID', 'live-id')
    monkeypatch.setenv('OANDA_TRADING_ACCOUNT_ID', 'practice-id')
    monkeypatch.setenv('LIVE_TRADING_ENABLED', 'true')
    monkeypatch.setattr(practice_broker, 'account_status', lambda: {
        'account_id': execution_config.account_id(), 'currency': 'SGD', 'equity': 10000,
        'balance': 10000, 'environment': execution_config.environment()})
    monkeypatch.setattr(practice_broker, 'snapshot', lambda symbol: {
        'account_id': execution_config.account_id(), 'currency': 'SGD', 'equity': 10000})
    saved = {}
    for environment in ('practice', 'live'):
        response = client.post(f'/api/automation/plans?environment={environment}', json={
            'name': environment, 'symbol': 'EURUSD', 'allocation': 1000, 'allocation_currency': 'SGD',
            'environment': environment, 'weekdays': list(range(7)), 'start_time': '00:00', 'end_time': '23:59'})
        assert response.status_code == 200, response.text
        saved[environment] = response.json()
        listing = client.get(f'/api/automation/plans?environment={environment}').json()['plans']
        assert [row['plan_id'] for row in listing] == [saved[environment]['plan_id']]
    for selected, other in (('practice', 'live'), ('live', 'practice')):
        wrong = client.post(f"/api/automation/plans/{saved[other]['plan_id']}/pause?environment={selected}")
        assert wrong.status_code == 404
        assert rows[('owner', saved[other]['plan_id'])]['state'] == 'DRAFT'
    assert execution_config.environment() == 'practice'
    assert not calls


def test_worker_checks_both_environments_independently_and_restores_context(monkeypatch):
    seen = []
    async def cycle():
        seen.append(execution_config.environment())
        if execution_config.environment() == 'practice':
            raise RuntimeError('Demo unavailable')
        return {'status': 'CHECKED'}
    monkeypatch.setattr(automation, 'run_environment_cycle', cycle)
    with execution_config.use_environment('live'):
        result = asyncio.run(automation.run_cycle())
        assert execution_config.environment() == 'live'
    assert seen == ['practice', 'live', 'practice']
    assert result['environments']['practice']['status'] == 'BLOCKED'
    assert result['environments']['live']['status'] == 'CHECKED'
    assert result['environments']['capital']['status'] == 'BLOCKED'


def test_both_accounts_receive_management_checks_before_entry_analysis(setup, monkeypatch):
    seen = []
    monkeypatch.setenv('PRACTICE_POSITION_MANAGEMENT_ENABLED', 'true')
    monkeypatch.setenv('LIVE_POSITION_MANAGEMENT_ENABLED', 'true')
    monkeypatch.setattr(automation.position_manager, 'run_cycle', lambda owner: seen.append(f'manage-{execution_config.environment()}'))
    monkeypatch.setattr(automation.position_manager, 'unresolved', lambda owner: False)
    async def entry_cycle():
        seen.append(f'entry-{execution_config.environment()}')
        return {'status': 'CHECKED'}
    monkeypatch.setattr(automation, 'run_environment_cycle', entry_cycle)
    asyncio.run(automation.run_cycle())
    assert seen == ['manage-practice', 'manage-live', 'entry-practice', 'entry-live', 'entry-practice']


def test_demo_management_runs_with_entries_off_and_does_not_enable_live_management(setup, monkeypatch):
    seen = []
    monkeypatch.setenv('AUTO_PRACTICE_ENABLED', 'false')
    monkeypatch.setenv('LIVE_TRADING_ENABLED', 'false')
    monkeypatch.setenv('PRACTICE_POSITION_MANAGEMENT_ENABLED', 'true')
    monkeypatch.setenv('LIVE_POSITION_MANAGEMENT_ENABLED', 'false')
    monkeypatch.setattr(automation.position_manager, 'run_cycle', lambda owner: seen.append(execution_config.environment()))
    monkeypatch.setattr(automation.position_manager, 'unresolved', lambda owner: False)
    result = asyncio.run(automation.run_cycle())
    assert seen == ['practice']
    assert result['environments']['practice']['status'] == 'DISABLED'
    assert result['environments']['live']['status'] == 'DISABLED'


def test_worker_executes_account_bound_plans_on_both_accounts_without_rearming(setup, monkeypatch):
    client, rows, calls = setup
    monkeypatch.setenv('OANDA_ACCOUNT_ID', 'live-id')
    monkeypatch.setenv('OANDA_TRADING_ACCOUNT_ID', 'practice-id')
    monkeypatch.setenv('LIVE_TRADING_ENABLED', 'true')
    for environment, account in (('practice', 'practice-id'), ('live', 'live-id')):
        with execution_config.use_environment(environment):
            monkeypatch.setattr(practice_broker, 'account_status', lambda: {
                'account_id': execution_config.account_id(), 'currency': 'SGD', 'equity': 10000,
                'balance': 10000, 'environment': execution_config.environment()})
            monkeypatch.setattr(practice_broker, 'snapshot', lambda symbol: {
                'account_id': execution_config.account_id(), 'currency': 'SGD', 'equity': 10000})
            payload = {'name': environment, 'symbol': 'EURUSD', 'allocation': 1000, 'allocation_currency': 'SGD',
                       'environment': environment, 'weekdays': list(range(7)), 'start_time': '00:00', 'end_time': '23:59'}
            plan = client.post(f'/api/automation/plans?environment={environment}', json=payload).json()
            response = client.post(f"/api/automation/plans/{plan['plan_id']}/arm?environment={environment}", json={
                'confirm_practice': environment == 'practice', 'confirm_live': environment == 'live', 'account_id': account})
            assert response.status_code == 200, response.text
    asyncio.run(automation.run_cycle())
    asyncio.run(automation.run_cycle())
    assert [call['expected_account'] for call in calls] == ['practice-id', 'live-id']
    assert all(row['state'] == 'COMPLETED' for row in rows.values())


def test_concurrent_gui_requests_do_not_share_the_selected_environment(setup, monkeypatch):
    from app.practice_access import get_trading_user
    client, _, _ = setup
    client.app.dependency_overrides[get_trading_user] = lambda: 'owner'
    monkeypatch.setenv('OANDA_ACCOUNT_ID', 'live-id')
    monkeypatch.setenv('OANDA_TRADING_ACCOUNT_ID', 'practice-id')
    monkeypatch.setattr(practice_broker, 'account_status', lambda: {
        'account_id': execution_config.account_id(), 'currency': 'SGD', 'equity': 10000,
        'balance': 10000, 'environment': execution_config.environment()})
    async def load_both():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app), base_url='http://test') as session:
            return await asyncio.gather(*(session.get(f'/api/automation/account?environment={value}') for value in ('practice', 'live')))
    responses = asyncio.run(load_both())
    assert [(row.json()['environment'], row.json()['account_id']) for row in responses] == [('practice', 'practice-id'), ('live', 'live-id')]
    assert execution_config.environment() == 'practice'


def test_invalid_environment_query_cannot_select_a_broker(setup):
    client, _, calls = setup
    assert client.get('/api/automation/plans?environment=production').status_code == 422
    assert not calls
