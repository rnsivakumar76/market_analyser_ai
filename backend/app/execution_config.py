import os
from contextlib import contextmanager
from contextvars import ContextVar

from domain.trading.practice import live_allocation
from domain.constants import EXEC_LEVEL_POLICY_VERSION


_environment = ContextVar('trading_environment', default=None)
_broker = ContextVar('trading_broker', default=None)


def broker():
    value = _broker.get() or 'oanda'
    if value not in ('oanda', 'capital'):
        raise ValueError('Trading broker must be explicitly oanda or capital')
    return value


@contextmanager
def use_broker(value):
    if value not in ('oanda', 'capital'):
        raise ValueError('Trading broker must be explicitly oanda or capital')
    token = _broker.set(value)
    try:
        yield value
    finally:
        _broker.reset(token)


def environment():
    value = _environment.get() or os.environ.get('OANDA_TRADING_ENVIRONMENT', os.environ.get('OANDA_ENVIRONMENT', 'practice'))
    if value not in ('practice', 'live'):
        raise ValueError('Trading environment must be explicitly practice or live')
    return value


@contextmanager
def use_environment(value):
    if value not in ('practice', 'live'):
        raise ValueError('Trading environment must be explicitly practice or live')
    token = _environment.set(value)
    try:
        yield value
    finally:
        _environment.reset(token)


def account_id():
    if broker() == 'capital':
        return os.environ.get('CAPITAL_DEMO_ACCOUNT_ID', '')
    key = 'OANDA_ACCOUNT_ID' if environment() == 'live' else 'OANDA_TRADING_ACCOUNT_ID'
    return os.environ.get(key, '')


def matches_record(record):
    if record.get('broker', 'oanda') != broker():
        return False
    account = account_id()
    return record.get('environment', 'practice') == environment() and (not account or not record.get('account_id') or record['account_id'] == account)


def enabled():
    if broker() == 'capital':
        return os.environ.get('CAPITAL_DEMO_EXECUTION_ENABLED', '').lower() in ('1', 'true', 'yes')
    key = 'LIVE_TRADING_ENABLED' if environment() == 'live' else 'AUTO_PRACTICE_ENABLED'
    return os.environ.get(key, '').lower() in ('1', 'true', 'yes')


def management_enabled():
    if broker() != 'oanda':
        return False
    return _environment_switch('POSITION_MANAGEMENT_ENABLED')


def _environment_switch(name):
    key = f'{environment().upper()}_{name}'
    default = os.environ.get('OANDA_TRADING_ENVIRONMENT', os.environ.get('OANDA_ENVIRONMENT', 'practice'))
    fallback = os.environ.get(name, '') if environment() == default else ''
    return os.environ.get(key, fallback).lower() == 'true'


def campaign_enabled():
    return management_enabled() and _environment_switch('PYRAMIDING_ENABLED')


def validate_allocation(allocation, currency):
    if broker() == 'capital' or environment() != 'live':
        return allocation
    return live_allocation(allocation, currency)


def require_plan_binding(plan):
    if plan.get('broker', 'oanda') != broker():
        raise ValueError('Plan belongs to a different broker account. Create a new plan for the selected broker.')
    if plan.get('environment', 'practice') != environment():
        raise ValueError('Plan belongs to a different broker environment. Create a new plan for the current account.')
    validate_allocation(plan['allocation'], plan['currency'])


def require_level_policy(plan):
    if plan.get('level_policy_version') != EXEC_LEVEL_POLICY_VERSION:
        raise ValueError('Trade-level rules were corrected. Review the saved ATR settings and create a new plan before arming.')


def require_plan_context(plan):
    require_plan_binding(plan)
    if environment() == 'live' and plan.get('live_authorized') is not True:
        raise ValueError('This plan has not been explicitly authorised for live-money execution')
    require_level_policy(plan)
