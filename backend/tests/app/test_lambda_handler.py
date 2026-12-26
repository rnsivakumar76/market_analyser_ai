import asyncio

import pytest

from app import main, automation


@pytest.fixture
def isolated_loop():
    policy = asyncio.get_event_loop_policy()
    try:
        previous = policy.get_event_loop()
    except RuntimeError:
        previous = None
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    yield loop
    try:
        current = policy.get_event_loop()
    except RuntimeError:
        current = None
    if current is not None and current is not loop and current is not previous:
        current.close()
    if not loop.is_closed():
        loop.close()
    asyncio.set_event_loop(previous)


def test_schedule_then_http_keeps_a_usable_event_loop(monkeypatch, isolated_loop):
    monkeypatch.setenv('AUTOMATION_RULE_ARN', 'test-rule')
    async def cycle():
        return {'status': 'CHECKED'}
    monkeypatch.setattr(automation, 'run_cycle', cycle)
    def http(event, context):
        loop = asyncio.get_event_loop()
        assert not loop.is_closed()
        return loop.run_until_complete(asyncio.sleep(0, result={'statusCode': 200}))
    monkeypatch.setattr(main, '_http_handler', http)
    assert main.handler({'source': 'aws.events', 'resources': ['test-rule']}, None) == {'status': 'CHECKED'}
    assert main.handler({}, None) == {'statusCode': 200}
    assert main.handler({}, None) == {'statusCode': 200}


def test_http_recovers_when_no_loop_is_registered(monkeypatch, isolated_loop):
    asyncio.set_event_loop(None)
    def http(event, context):
        assert not asyncio.get_event_loop().is_closed()
        return {'statusCode': 200}
    monkeypatch.setattr(main, '_http_handler', http)
    assert main.handler({}, None) == {'statusCode': 200}


def test_actual_mangum_health_request_after_schedule(monkeypatch, isolated_loop):
    monkeypatch.setenv('AUTOMATION_RULE_ARN', 'test-rule')
    async def cycle():
        return {'status': 'DISABLED'}
    monkeypatch.setattr(automation, 'run_cycle', cycle)
    main.handler({'source': 'aws.events', 'resources': ['test-rule']}, None)
    event = {'version': '2.0', 'routeKey': 'GET /api/health', 'rawPath': '/api/health',
             'rawQueryString': '', 'headers': {'host': 'localhost'}, 'isBase64Encoded': False,
             'requestContext': {'http': {'method': 'GET', 'path': '/api/health', 'sourceIp': '127.0.0.1'}}}
    for _ in range(2):
        response = main.handler(event, None)
        assert response['statusCode'] == 200
        assert 'healthy' in response['body']


def test_http_recovers_when_registered_loop_is_closed(monkeypatch, isolated_loop):
    isolated_loop.close()
    def http(event, context):
        assert not asyncio.get_event_loop().is_closed()
        return {'statusCode': 200}
    monkeypatch.setattr(main, '_http_handler', http)
    assert main.handler({}, None) == {'statusCode': 200}
