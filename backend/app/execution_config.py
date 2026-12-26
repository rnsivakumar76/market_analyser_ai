import os

from domain.trading.practice import live_allocation


def environment():
    value = os.environ.get('OANDA_TRADING_ENVIRONMENT', os.environ.get('OANDA_ENVIRONMENT', 'practice'))
    if value not in ('practice', 'live'):
        raise ValueError('Trading environment must be explicitly practice or live')
    return value


def enabled():
    key = 'LIVE_TRADING_ENABLED' if environment() == 'live' else 'AUTO_PRACTICE_ENABLED'
    return os.environ.get(key, '').lower() in ('1', 'true', 'yes')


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
