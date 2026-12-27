import json
import logging
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

from fastapi import HTTPException
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from domain.constants import EXEC_READINESS_TIMEOUT_SECONDS
from .models import AutomationDiagnosticError, AutomationReadinessCheck


_active = ContextVar('execution_diagnostic', default=None)
_deadline = ContextVar('readiness_deadline', default=None)
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

STAGES = {
    'plan_lookup': ('Saved plan', 'The plan must exist on the selected broker/account/environment.'),
    'storage': ('Durable storage configuration', 'Durable plan storage must be configured.'),
    'execution_switch': ('New-entry server switch', 'The matching execution switch is disabled; this check never enables it.'),
    'worker': ('Scheduled worker configuration', 'The scheduled automation worker must be deployed.'),
    'plan_state': ('Plan activation eligibility', 'Only draft or paused plans can be enabled.'),
    'plan_rules': ('Plan binding and policy', 'Review the broker/environment, allocation currency, level policy and management rules.'),
    'strategy': ('Saved Strategy compatibility', 'Saved settings must be available and match this plan; review Settings and create a new draft if changed.'),
    'broker_snapshot': ('Complete broker snapshot', 'Broker verification failed; review the failed broker stages and this diagnostic reference.'),
    'broker_account': ('Broker account verification', 'Verify connectivity and the configured active account, environment and currency; no account is switched.'),
    'pending_orders': ('Pending order verification', 'The pending-order snapshot must be complete and contain no unmanaged entry orders.'),
    'instrument_mapping': ('Reviewed instrument mapping', 'The requested symbol must have a reviewed mapping on this broker.'),
    'contract_rules': ('Broker contract rules', 'Contract size, currency, precision and minimum deal rules must be available and valid.'),
    'quote_lookup': ('Execution quote lookup', 'The broker quote request failed; check connectivity and broker availability.'),
    'quote_format': ('Quote response structure', 'Expected one supported markets or marketDetails row, not a missing, malformed or ambiguous response.'),
    'quote_identity': ('Exact quote instrument', 'The returned quote must identify the exact reviewed instrument; no substitute is selected.'),
    'quote_tradeability': ('Quote trading status', 'The quote must be tradeable and non-delayed.'),
    'quote_prices': ('Executable bid and offer', 'The broker must provide finite positive bid and offer prices.'),
    'quote_freshness': ('UTC quote freshness', 'The quote must have a valid UTC timestamp within the unchanged freshness limit; local time is never assumed UTC.'),
    'account_risk_snapshot': ('Account risk snapshot', 'Verify protective stops, currency conversions, complete transaction history and unchanged account state.'),
    'snapshot_binding': ('Current plan allocation and account', 'The verified account/currency must match this plan and equity must cover its allocation.'),
    'rearm_history': ('Previous entry history', 'A managed plan with an entry attempt cannot be enabled again; review Activity.'),
    'plan_version': ('Plan unchanged during check', 'The plan changed during verification; refresh and review it again.'),
    'plan_persistence': ('Plan state persistence', 'The saved outcome could not be confirmed. Refresh plans and Activity before retrying a change.'),
    'authorization': ('Execution authorization', 'Not checked or granted: this request never enables a plan or submits an order.'),
    'signal_and_order': ('Signal, session and order execution', 'Not checked: entry signals, sessions, final risk checks, order acceptance and fills are evaluated separately at execution time.'),
}


def current_trace():
    return _active.get()


def is_read_only():
    return _deadline.get() is not None


def require_writable():
    if is_read_only():
        raise ValueError('Read-only readiness checks cannot change stored settings or plans')


def request_timeout(default):
    deadline = _deadline.get()
    if deadline is None:
        return default
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('Read-only readiness deadline exceeded')
    return min(default, remaining)


def require_broker_operation(method, path, capital=False):
    if is_read_only() and method != 'GET' and not (capital and method == 'POST' and path == '/session'):
        raise ValueError('Read-only readiness checks cannot submit broker orders or change positions')
    request_timeout(EXEC_READINESS_TIMEOUT_SECONDS)


@contextmanager
def read_only():
    existing = _deadline.get()
    token = _deadline.set(existing if existing is not None else time.monotonic() + EXEC_READINESS_TIMEOUT_SECONDS)
    try:
        yield
    finally:
        _deadline.reset(token)


class DiagnosticTrace:
    def __init__(self, route='', method='GET'):
        self.diagnostic_id = uuid.uuid4().hex
        self.route = route
        self.method = method
        self.checks = []
        self.failure = None

    @contextmanager
    def scope(self):
        token = _active.set(self)
        try:
            yield self
        finally:
            _active.reset(token)

    @contextmanager
    def stage(self, key):
        started = time.monotonic()
        label, failure_message = STAGES[key]
        status, code, message = 'passed', None, 'Passed at the time of this check.'
        try:
            request_timeout(EXEC_READINESS_TIMEOUT_SECONDS)
            yield
            request_timeout(EXEC_READINESS_TIMEOUT_SECONDS)
        except Exception as exc:
            status = 'failed'
            code = 'READINESS_TIMEOUT' if isinstance(exc, TimeoutError) else f'{key.upper()}_FAILED'
            message = 'Readiness time budget exceeded; dependent stages were not completed.' if code == 'READINESS_TIMEOUT' else failure_message
            if self.failure is None:
                self.failure = {'stage': key, 'error_code': code}
            raise
        finally:
            check = AutomationReadinessCheck(stage=key, label=label, status=status,
                duration_ms=round((time.monotonic() - started) * 1000, 2), error_code=code, message=message)
            self.checks.append(check)
            self.log(key, status, check.duration_ms, code)

    def check(self, key, operation):
        try:
            with self.stage(key):
                return True, operation()
        except Exception:
            return False, None

    def skip(self, key, message=None):
        label, _ = STAGES[key]
        self.checks.append(AutomationReadinessCheck(stage=key, label=label, status='not_checked',
            message=message or 'Not checked because a prerequisite failed.'))

    def log(self, stage, status, duration_ms, error_code=None):
        logger.info('automation_diagnostic %s', json.dumps({'diagnostic_id': self.diagnostic_id,
            'route': self.route, 'method': self.method, 'stage': stage, 'status': status,
            'duration_ms': duration_ms, 'error_code': error_code}, sort_keys=True))


@contextmanager
def stage(key):
    trace = current_trace()
    if trace is None:
        yield
    else:
        with trace.stage(key):
            yield


def _failure_response(trace, status_code, detail, failure, headers=None):
    error = AutomationDiagnosticError(detail=detail, diagnostic_id=trace.diagnostic_id, **failure)
    return JSONResponse(status_code=status_code, content=error.model_dump(mode='json'), headers=headers)


class DiagnosticRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def traced(request):
            trace = DiagnosticTrace(self.path, request.method)
            started = time.monotonic()
            with trace.scope():
                try:
                    response = await handler(request)
                except HTTPException as exc:
                    trace.failure = trace.failure or {'stage': 'request', 'error_code': 'REQUEST_REJECTED'}
                    response = _failure_response(trace, exc.status_code, exc.detail, trace.failure, exc.headers)
                except RequestValidationError as exc:
                    original = await request_validation_exception_handler(request, exc)
                    trace.failure = {'stage': 'request', 'error_code': 'INVALID_REQUEST'}
                    response = _failure_response(trace, 422, json.loads(original.body)['detail'], trace.failure)
                except Exception:
                    trace.failure = trace.failure or {'stage': 'request', 'error_code': 'INTERNAL_ERROR'}
                    response = _failure_response(trace, 500,
                        'Automation request failed. Check the diagnostic reference before retrying; a plan-changing request may have an unknown outcome.', trace.failure)
                response.headers['X-Diagnostic-ID'] = trace.diagnostic_id
                response.headers['Cache-Control'] = 'no-store'
                trace.log('request', 'failed' if response.status_code >= 400 else 'completed',
                    round((time.monotonic() - started) * 1000, 2), (trace.failure or {}).get('error_code'))
                return response

        return traced
