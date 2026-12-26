import os

from domain.trading.practice import live_allocation
from domain.constants import EXEC_LEVEL_POLICY_VERSION


def environment():
    value = os.environ.get('OANDA_TRADING_ENVIRONMENT', os.environ.get('OANDA_ENVIRONMENT', 'practice'))
    if value not in ('practice', 'live'):
        raise ValueError('Trading environment must be explicitly practice or live')
    return value


def enabled():
    key = 'LIVE_TRADING_ENABLED' if environment() == 'live' else 'AUTO_PRACTICE_ENABLED'
    return os.environ.get(key, '').lower() in ('1', 'true', 'yes')


def management_enabled():
    return os.environ.get('POSITION_MANAGEMENT_ENABLED', '').lower() == 'true'


def campaign_enabled():
    return management_enabled() and os.environ.get('PYRAMIDING_ENABLED', '').lower() == 'true'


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
