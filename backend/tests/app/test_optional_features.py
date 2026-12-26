from types import SimpleNamespace

import pytest
from fastapi import FastAPI

from app import features, main, notifier
from test_automation import ApiClient


@pytest.fixture(autouse=True)
def disabled(monkeypatch):
    for name in ('SCANNER', 'POLICIES', 'ALERTS', 'JOURNAL'):
        monkeypatch.delenv(f'FEATURE_{name}_ENABLED', raising=False)


def client():
    app = FastAPI()
    app.add_middleware(features.OptionalFeaturesMiddleware)
    app.include_router(features.router)
    @app.api_route('/{path:path}', methods=['GET', 'POST', 'DELETE'])
    def underlying(path: str):
        return {'reached_handler': True}
    return ApiClient(app)


def test_defaults_disable_optional_modules_without_changing_execution_switch(monkeypatch):
    monkeypatch.setenv('LIVE_TRADING_ENABLED', 'true')
    response = ApiClient(main.app).get('/api/features')
    assert response.status_code == 200
    assert response.json() == {'scanner': False, 'policies': False, 'alerts': False, 'journal': False}


@pytest.mark.parametrize('method,path', [('GET', '/api/journal'), ('POST', '/api/journal'), ('DELETE', '/api/journal/old'),
    ('GET', '/api/trading-policies'), ('POST', '/api/trading-policies'), ('DELETE', '/api/trading-policies/XAU'),
    ('GET', '/api/signals'), ('GET', '/api/signals/stats'), ('POST', '/api/signals/scan'),
    ('POST', '/api/signal-scan'), ('POST', '/api/admin/migrate-journal')])
def test_disabled_optional_apis_cannot_reach_data_or_scanning_handlers(method, path):
    response = client().request(method, path)
    assert response.status_code == 503
    assert 'temporarily disabled' in response.json()['detail']
    assert 'Saved data is retained' in response.json()['detail']


@pytest.mark.parametrize('path', ['/api/automation/account', '/api/automation/activity', '/api/execution/evaluate',
                                  '/api/analyze', '/api/settings', '/api/analyst'])
def test_core_plan_analysis_and_execution_routes_are_not_suppressed(path):
    assert client().get(path).json() == {'reached_handler': True}


@pytest.mark.parametrize('name,path', [('JOURNAL', '/api/journal'), ('POLICIES', '/api/trading-policies'),
                                     ('SCANNER', '/api/signals/scan')])
def test_each_optional_module_can_be_reenabled_independently(monkeypatch, name, path):
    monkeypatch.setenv(f'FEATURE_{name}_ENABLED', 'true')
    assert client().get(path).status_code == 200


def test_policy_scanner_requires_both_scanner_and_policy_features(monkeypatch):
    monkeypatch.setenv('FEATURE_SCANNER_ENABLED', 'true')
    assert client().post('/api/signal-scan').status_code == 503
    monkeypatch.setenv('FEATURE_POLICIES_ENABLED', 'true')
    assert client().post('/api/signal-scan').status_code == 200


def test_disabled_alerts_do_not_access_analysis_or_send_any_message(monkeypatch):
    monkeypatch.setattr(notifier.requests, 'post', lambda *args, **kwargs: pytest.fail('No notification should be sent'))
    monkeypatch.setattr(notifier.smtplib, 'SMTP', lambda *args, **kwargs: pytest.fail('No email should be sent'))
    notifier.send_alerts(None, {'telegram': {'enabled': True}})
    notifier.send_expert_alert(None, {'telegram': {'enabled': True}})


def test_reenabled_alerts_still_require_configured_delivery(monkeypatch):
    monkeypatch.setenv('FEATURE_ALERTS_ENABLED', 'true')
    calls = []
    monkeypatch.setattr(notifier.requests, 'post', lambda *args, **kwargs: calls.append(kwargs))
    monkeypatch.setattr(notifier, '_build_signal_message', lambda analysis: 'test message')
    analysis = SimpleNamespace(symbol='XAU', trade_signal=SimpleNamespace(trade_worthy=True, recommendation='bullish'))
    notifier.send_alerts(analysis, {'telegram': {'enabled': True, 'bot_token': 'test-only-token', 'chat_id': 'test-chat'}})
    assert len(calls) == 1
