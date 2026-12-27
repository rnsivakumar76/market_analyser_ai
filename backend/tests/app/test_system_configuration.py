import asyncio

import httpx
import pytest
from fastapi import FastAPI, Response

from app import system_configuration as status, execution_config
from app.practice_access import get_practice_owner


def get(app):
    async def send():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
            return await client.get('/api/system/configuration')
    return asyncio.run(send())


@pytest.fixture
def app(monkeypatch):
    for key in ('CAPITAL_DEMO_ENABLED','CAPITAL_DEMO_EXECUTION_ENABLED','AUTO_PRACTICE_ENABLED','LIVE_TRADING_ENABLED',
                'POSITION_MANAGEMENT_ENABLED','PYRAMIDING_ENABLED','LIVE_POSITION_MANAGEMENT_ENABLED',
                'PRACTICE_POSITION_MANAGEMENT_ENABLED','LIVE_PYRAMIDING_ENABLED','PRACTICE_PYRAMIDING_ENABLED',
                'DYNAMODB_TABLE','AUTOMATION_RULE_ARN','CAPITAL_DEMO_API_KEY','CAPITAL_DEMO_IDENTIFIER',
                'CAPITAL_DEMO_API_PASSWORD','CAPITAL_DEMO_ACCOUNT_ID','OANDA_TRADING_ACCOUNT_ID',
                'OANDA_TRADING_API_TOKEN','OANDA_ACCOUNT_ID','OANDA_API_TOKEN'):
        monkeypatch.delenv(key,raising=False)
    monkeypatch.setenv('OANDA_ENVIRONMENT','practice');monkeypatch.setenv('OANDA_TRADING_ENVIRONMENT','practice')
    application=FastAPI();application.include_router(status.router)
    application.dependency_overrides[get_practice_owner]=lambda:'owner'
    return application


def scopes(payload):
    return {(scope['broker'],scope['environment']):{entry['key']:entry for entry in scope['items']} for scope in payload['scopes']}


def test_owner_authentication_required(monkeypatch):
    monkeypatch.delenv('JWT_SECRET_KEY',raising=False)
    application=FastAPI();application.include_router(status.router)
    assert get(application).status_code in (401,403,503)


def test_explicit_scope_switches_and_capital_live_unsupported(app,monkeypatch):
    monkeypatch.setenv('AUTO_PRACTICE_ENABLED','true');monkeypatch.setenv('CAPITAL_DEMO_EXECUTION_ENABLED','yes')
    response=get(app);assert response.status_code==200,response.text
    values=scopes(response.json())
    assert values['oanda','practice']['entry_switch']['state']=='enabled'
    assert values['oanda','live']['entry_switch']['state']=='disabled'
    assert values['capital','practice']['entry_switch']['state']=='enabled'
    assert values['capital','practice']['connectivity_switch']['state']=='disabled'
    assert values['capital','practice']['credentials']['state']=='missing'
    assert 'CAPITAL_DEMO_API_PASSWORD' in values['capital','practice']['credentials']['detail']
    assert values['capital','practice']['management']['state']=='disabled'
    assert values['capital','live']['integration']['state']=='unsupported'


def test_management_uses_effective_legacy_fallback_without_cross_account_leak(app,monkeypatch):
    monkeypatch.setenv('POSITION_MANAGEMENT_ENABLED','true');monkeypatch.setenv('PYRAMIDING_ENABLED','true')
    values=scopes(get(app).json())
    assert values['oanda','practice']['management']['state']=='enabled'
    assert values['oanda','practice']['pyramiding']['state']=='enabled'
    assert values['oanda','live']['management']['state']=='disabled'
    monkeypatch.setenv('PRACTICE_POSITION_MANAGEMENT_ENABLED','false')
    values=scopes(get(app).json())
    assert values['oanda','practice']['management']['state']=='disabled'
    assert values['oanda','practice']['pyramiding']['state']=='disabled'


def test_secrets_and_identifiers_are_never_returned_and_runtime_is_unknown(app,monkeypatch):
    secrets={key:f'test-secret-{key.lower()}' for key in ('CAPITAL_DEMO_API_KEY','CAPITAL_DEMO_IDENTIFIER',
        'CAPITAL_DEMO_API_PASSWORD','CAPITAL_DEMO_ACCOUNT_ID','OANDA_TRADING_ACCOUNT_ID','OANDA_TRADING_API_TOKEN',
        'OANDA_ACCOUNT_ID','OANDA_API_TOKEN','DYNAMODB_TABLE','AUTOMATION_RULE_ARN')}
    for key,value in secrets.items():monkeypatch.setenv(key,value)
    response=get(app);assert response.status_code==200
    assert response.headers['cache-control']=='no-store'
    for value in secrets.values():assert value not in response.text
    payload=response.json();values=scopes(payload)
    assert values['capital','practice']['credentials']['state']=='configured'
    assert values['oanda','practice']['connection']['state']=='not_checked'
    shared={entry['key']:entry for entry in payload['shared']}
    assert shared['worker_reference']['state']=='configured'
    assert shared['scheduler']['state']==shared['heartbeat']['state']=='not_checked'


def test_no_broker_storage_or_settings_operations_and_context_restored(app,monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('Configuration inspection must not perform I/O')
    monkeypatch.setattr('app.capital_broker.client',forbidden)
    monkeypatch.setattr('app.capital_broker.execution_client',forbidden)
    monkeypatch.setattr('app.practice_broker.request',forbidden)
    monkeypatch.setattr('app.db._get_table',forbidden)
    monkeypatch.setattr('app.config_loader.load_config',forbidden)
    monkeypatch.setattr('app.automation_store.put_plan',forbidden)
    with execution_config.use_broker('capital'),execution_config.use_environment('practice'):
        assert get(app).status_code==200
        assert execution_config.broker()=='capital' and execution_config.environment()=='practice'
    with execution_config.use_broker('oanda'),execution_config.use_environment('live'):
        result=status.configuration(Response(), 'owner')
        assert result.read_only
        assert execution_config.broker()=='oanda' and execution_config.environment()=='live'


def test_unsupported_provider_does_not_echo_arbitrary_values(app,monkeypatch):
    monkeypatch.setenv('DATA_PROVIDER','private-misconfiguration-value')
    response=get(app)
    assert response.status_code==200
    assert 'private-misconfiguration-value' not in response.text
    provider=next(item for item in response.json()['shared'] if item['key']=='provider')
    assert provider['state']=='missing'
