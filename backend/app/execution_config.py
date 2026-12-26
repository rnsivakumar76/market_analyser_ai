import os
from contextlib import contextmanager
from contextvars import ContextVar

from domain.trading.practice import live_allocation
from domain.constants import EXEC_LEVEL_POLICY_VERSION


_environment = ContextVar('trading_environment', default=None)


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
    key = 'OANDA_ACCOUNT_ID' if environment() == 'live' else 'OANDA_TRADING_ACCOUNT_ID'
    return os.environ.get(key, '')


def matches_record(record):
    account = account_id()
    return record.get('environment', 'practice') == environment() and (not account or not record.get('account_id') or record['account_id'] == account)


def enabled():
    key = 'LIVE_TRADING_ENABLED' if environment() == 'live' else 'AUTO_PRACTICE_ENABLED'
    return os.environ.get(key, '').lower() in ('1', 'true', 'yes')


def management_enabled():
    return _environment_switch('POSITION_MANAGEMENT_ENABLED')


def _environment_switch(name):
    key = f'{environment().upper()}_{name}'
    default = os.environ.get('OANDA_TRADING_ENVIRONMENT', os.environ.get('OANDA_ENVIRONMENT', 'practice'))
    fallback = os.environ.get(name, '') if environment() == default else ''
    return os.environ.get(key, fallback).lower() == 'true'


def campaign_enabled():
    return management_enabled() and _environment_switch('PYRAMIDING_ENABLED')


def validate_allocation(allocation, currency):
    if environment() != 'live':
        return allocation
    return live_allocation(allocation, currency)


def require_plan_context(plan):
    if plan.get('environment', 'practice') != environment():
        raise ValueError('Plan belongs to a different broker environment. Create a new plan for the current account.')
    validate_allocation(plan['allocation'], plan['currency'])
    if environment() == 'live' and plan.get('live_authorized') is not True:
        raise ValueError('This plan has not been explicitly authorised for live-money execution')
    if environment() == 'live' and plan.get('level_policy_version') != EXEC_LEVEL_POLICY_VERSION:
        raise ValueError('Trade-level rules were corrected. Review the saved ATR settings and create a new plan before arming.')
