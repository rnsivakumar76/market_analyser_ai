import asyncio
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError

from app import capital_broker, config_loader, execution_diagnostics as diagnostics, practice_broker


@pytest.mark.parametrize('method,path', [('POST', '/positions'), ('PUT', '/positions/deal'), ('DELETE', '/positions/deal')])
def test_capital_readiness_blocks_writes_before_transport(monkeypatch, method, path):
    calls = []
    monkeypatch.setattr(capital_broker.requests, 'request', lambda *args, **kwargs: calls.append(args))
    client = capital_broker.CapitalDemoExecutionClient('test-key', 'test-user', 'test-password', 'test-account')
    with diagnostics.read_only(), pytest.raises(ValueError, match='Read-only readiness'):
        client._send(method, path)
    assert calls == []
    assert not diagnostics.is_read_only()


@pytest.mark.parametrize('method,path', [('POST', '/orders'), ('PUT', '/trades/1/close'), ('PUT', '/trades/1/orders')])
def test_oanda_readiness_blocks_entries_closes_and_management(monkeypatch, method, path):
    calls = []
    monkeypatch.setattr(practice_broker.requests, 'request', lambda *args, **kwargs: calls.append(args))
    with diagnostics.read_only(), pytest.raises(ValueError, match='Read-only readiness'):
        practice_broker.request(method, path)
    assert calls == []


def test_only_capital_session_authentication_is_an_allowed_non_get():
    with diagnostics.read_only():
        diagnostics.require_broker_operation('POST', '/session', capital=True)
        diagnostics.require_broker_operation('GET', '/positions', capital=True)
        with pytest.raises(ValueError):
            diagnostics.require_broker_operation('POST', '/session/other', capital=True)
        with pytest.raises(ValueError):
            diagnostics.require_broker_operation('POST', '/session')


def test_readiness_cannot_initialize_missing_saved_settings(monkeypatch):
    writes = []

    def missing(**kwargs):
        raise ClientError({'Error': {'Code': 'NoSuchKey'}}, 'GetObject')

    monkeypatch.setattr(config_loader, 'S3_BUCKET', 'test-bucket')
    monkeypatch.setattr(config_loader, 'get_s3_client', lambda: SimpleNamespace(get_object=missing))
    monkeypatch.setattr(config_loader, '_save_to_storage', lambda *args: writes.append(args))
    with diagnostics.read_only(), pytest.raises(ValueError, match='never create defaults'):
        config_loader.load_config('owner')
    assert writes == []


def test_settings_save_is_blocked_in_read_only_scope():
    with diagnostics.read_only(), pytest.raises(ValueError, match='cannot change stored settings'):
        config_loader._save_to_storage({}, 'owner')


def test_readiness_budget_caps_requests_and_resets_after_failure(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(diagnostics.time, 'monotonic', lambda: clock[0])
    trace = diagnostics.DiagnosticTrace()
    with trace.scope(), diagnostics.read_only():
        clock[0] += 19
        assert 0 < diagnostics.request_timeout(15) <= 1
        clock[0] += 2
        complete, _ = trace.check('quote_lookup', lambda: pytest.fail('Expired checks must not run'))
        assert not complete
        assert trace.failure == {'stage': 'quote_lookup', 'error_code': 'READINESS_TIMEOUT'}
    assert diagnostics.request_timeout(15) == 15
    assert diagnostics.current_trace() is None
    assert not diagnostics.is_read_only()


def test_read_only_scope_cannot_leak_into_a_concurrent_worker():
    async def run():
        started, finished = asyncio.Event(), asyncio.Event()

        async def reader():
            with diagnostics.read_only():
                started.set()
                await finished.wait()
                assert diagnostics.is_read_only()

        async def worker():
            await started.wait()
            assert not diagnostics.is_read_only()
            diagnostics.require_broker_operation('POST', '/positions', capital=True)
            finished.set()

        await asyncio.gather(reader(), worker())

    asyncio.run(run())
    assert not diagnostics.is_read_only()


def test_nested_traces_restore_request_scope():
    first, second = diagnostics.DiagnosticTrace(), diagnostics.DiagnosticTrace()
    with first.scope():
        with second.scope():
            assert diagnostics.current_trace() is second
        assert diagnostics.current_trace() is first
    assert diagnostics.current_trace() is None
    assert first.diagnostic_id != second.diagnostic_id
