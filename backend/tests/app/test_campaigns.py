import copy

import pytest

from app import campaigns, automation_store as storage, position_manager
from app.models import ManagementPolicy
from domain.constants import MANAGEMENT_POLICY_VERSION
from domain.trading.risk_gateway import ExecutionIntent


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv('POSITION_MANAGEMENT_ENABLED', 'true')
    monkeypatch.setenv('PYRAMIDING_ENABLED', 'true')
    monkeypatch.setattr(position_manager, 'unresolved', lambda owner: False)
    monkeypatch.setattr(position_manager, 'actions', lambda owner: [])
    policy = ManagementPolicy(enabled=True, break_even=True, trailing=True, partial_exits=True, pyramiding=True).model_dump()
    plan = {'plan_id': 'plan', 'account_id': 'account', 'currency': 'SGD', 'allocation': 1000, 'risk_pct': 0.25,
            'management': policy, 'management_policy_version': MANAGEMENT_POLICY_VERSION, 'management_authorized': True}
    snapshot = {'account_id': 'account', 'currency': 'SGD', 'metadata': {'tradeUnitsPrecision': 0, 'minimumTradeSize': '1', 'marginRate': '0.01'}, 'margin_available': 10000, 'conversion': 1,
                'quotes': {'bids': [{'price': '115'}], 'asks': [{'price': '116'}]}, 'open_trades': []}
    intent = ExecutionIntent('EUR_USD', 'long', 115, 105, 145, 100, 2.5, price_bound=115.1)
    rows = []
    monkeypatch.setattr(storage, 'listing', lambda owner, prefix: copy.deepcopy(rows))
    return plan, snapshot, intent, rows


def add_initial(setup):
    plan, snapshot, _, rows = setup
    rows.append({'plan_id': 'plan', 'request_id': 'a' * 32, 'trade_id': '42', 'evaluated_at': '2026-01-01',
                 'status': 'OPEN', 'order_placed': True, 'intent': {'units': 50, 'risk_amount': 1.25, 'stop_loss': 90, 'direction': 'long'}})
    snapshot['open_trades'] = [{'id': '42', 'instrument': 'EUR_USD', 'price': '100', 'currentUnits': '50', 'openTime': '2026-01-01T00:00:00Z', 'stopLossOrder': {'price': '100', 'state': 'PENDING'}}]


def test_first_stage_has_half_the_total_risk_budget(setup):
    plan, snapshot, intent, _ = setup
    result, permitted, stage, splits = campaigns.prepare('owner', plan, snapshot, intent, analysis_stamp='2026-01-01T00:01:00Z')
    assert result.risk_amount == 1.25
    assert result.units == 50
    assert permitted is None and stage == 0
    assert sum(splits) == 50


def test_second_stage_is_explicit_and_capped(setup):
    add_initial(setup)
    plan, snapshot, intent, _ = setup
    result, permitted, stage, _ = campaigns.prepare('owner', plan, snapshot, intent, analysis_stamp='2026-01-01T00:01:00Z')
    assert stage == 1 and permitted == 'EUR_USD'
    assert result.units == 30
    assert result.risk_amount <= 0.75


@pytest.mark.parametrize('failure', ['manual', 'closed', 'threshold', 'reverse', 'unprotected', 'unauthorized', 'excess_risk'])
def test_campaign_additions_fail_closed(setup, failure):
    add_initial(setup)
    plan, snapshot, intent, rows = setup
    if failure == 'manual':
        snapshot['open_trades'].append({'id': '99', 'instrument': 'EUR_USD'})
    elif failure == 'closed':
        snapshot['open_trades'] = []
    elif failure == 'threshold':
        snapshot['quotes']['bids'][0]['price'] = '105'
    elif failure == 'reverse':
        intent.direction = 'short'
    elif failure == 'unprotected':
        snapshot['open_trades'][0]['stopLossOrder'] = None
    elif failure == 'unauthorized':
        plan['management_authorized'] = False
    else:
        plan['risk_pct'] = 0.5
    with pytest.raises(ValueError):
        campaigns.prepare('owner', plan, snapshot, intent, analysis_stamp='2026-01-01T00:01:00Z')


def test_unresolved_management_blocks_campaign(setup, monkeypatch):
    monkeypatch.setattr(position_manager, 'unresolved', lambda owner: True)
    with pytest.raises(ValueError, match='Unresolved'):
        campaigns.prepare('owner', *setup[:3], analysis_stamp='2026-01-01T00:01:00Z')


def test_explicit_close_ends_additions(setup, monkeypatch):
    add_initial(setup)
    monkeypatch.setattr(position_manager, 'actions', lambda owner: [{'kind': 'CLOSE', 'request_id': 'a' * 32}])
    with pytest.raises(ValueError, match='close prevents'):
        campaigns.prepare('owner', *setup[:3], analysis_stamp='2026-01-01T00:01:00Z')


def test_reusing_analysis_from_before_a_fill_cannot_authorize_an_addition(setup):
    add_initial(setup)
    with pytest.raises(ValueError, match='new continuation analysis'):
        campaigns.prepare('owner', *setup[:3], analysis_stamp='2025-12-31T23:59:59Z')


def test_campaign_checks_free_margin_and_does_not_accept_widened_stops(setup):
    add_initial(setup)
    plan, snapshot, intent, _ = setup
    snapshot['margin_available'] = 0.01
    with pytest.raises(ValueError, match='margin'):
        campaigns.prepare('owner', plan, snapshot, intent, analysis_stamp='2026-01-01T00:01:00Z')
    snapshot['margin_available'] = 10000
    snapshot['open_trades'][0]['stopLossOrder']['price'] = '89'
    with pytest.raises(ValueError, match='widened'):
        campaigns.prepare('owner', plan, snapshot, intent, analysis_stamp='2026-01-01T00:01:00Z')
