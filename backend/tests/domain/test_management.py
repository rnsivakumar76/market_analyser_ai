import pytest

from domain.trading.management import split_units, favorable_r, tightened_stop, capped_intent, stage_limits
from domain.trading.risk_gateway import ExecutionIntent, AccountState, evaluate_intent
from app.models import ManagementPolicy, AutomationPlanRequest


@pytest.mark.parametrize('units,precision,minimum,expected', [(100, 0, 1, (50, 25, 25)), (0.04, 2, 0.01, (0.02, 0.01, 0.01))])
def test_partial_units_respect_precision_and_sum(units, precision, minimum, expected):
    assert split_units(units, precision, minimum) == expected


@pytest.mark.parametrize('units,precision,minimum', [(3, 0, 1), (0.03, 2, 0.01), (1.111, 2, 0.01)])
def test_partial_units_never_round_up_to_broker_minimum(units, precision, minimum):
    with pytest.raises(ValueError):
        split_units(units, precision, minimum)


@pytest.mark.parametrize('direction,stop,mark,expected', [('long', 90, 110, 100), ('short', 110, 90, 100)])
def test_break_even_at_one_r(direction, stop, mark, expected):
    assert favorable_r(100, stop, mark, direction) == 1
    assert tightened_stop(100, stop, stop, mark, direction) == expected


def test_trailing_uses_closed_candle_and_never_widens():
    assert tightened_stop(100, 90, 100, 125, 'long', 4, 120) == 114
    assert tightened_stop(100, 90, 118, 125, 'long', 4, 120) is None
    assert tightened_stop(100, 110, 100, 75, 'short', 4, 80) == 86
    assert tightened_stop(100, 90, 100, 109, 'long', 4, 110) is None


def test_campaign_caps_initial_risk_and_later_units_without_profit_recycling():
    intent = ExecutionIntent('EUR_USD', 'long', 100, 90, 130, 100, 2.5)
    first = capped_intent(intent, 1000, 0.25, 0, 0, 0, 1)
    second = capped_intent(intent, 1000, 0.25, 1, first.risk_amount, 0, 1, first.units)
    third = capped_intent(intent, 1000, 0.25, 2, first.risk_amount + second.risk_amount, 0, 1, first.units)
    assert (first.units, second.units, third.units) == (50, 30, 20)
    assert first.risk_amount + second.risk_amount + third.risk_amount <= 2.5
    with pytest.raises(ValueError):
        stage_limits(1000, 0.25, 3)


def test_explicit_campaign_exception_does_not_relax_trade_count_or_daily_loss():
    intent = ExecutionIntent('EUR_USD', 'long', 100, 90, 130, 1, 1)
    account = AccountState(1000, open_position_symbols=('EUR_USD',))
    assert not evaluate_intent(intent, account).approved
    account.authorized_addition_symbol = 'EUR_USD'
    assert evaluate_intent(intent, account).approved
    account.open_position_symbols = ('EUR_USD', 'EUR_USD', 'GBP_USD')
    assert not evaluate_intent(intent, account).approved
    account.open_position_symbols = ('EUR_USD',)
    account.daily_pnl_pct = -2
    assert not evaluate_intent(intent, account).approved


def test_management_defaults_off_and_requires_explicit_dependent_policies():
    assert not ManagementPolicy().enabled
    with pytest.raises(ValueError):
        ManagementPolicy(enabled=False, trailing=True)
    with pytest.raises(ValueError):
        ManagementPolicy(enabled=True, pyramiding=True)
    plan = AutomationPlanRequest(name='Legacy', symbol='EURUSD', allocation=1000)
    assert not plan.management.enabled


def test_campaign_risk_does_not_recycle_profit_or_ignore_currency_changes():
    from domain.trading.management import committed_campaign_risk
    leg = {'budgeted_risk': 1.25, 'entry': 100, 'stop': 90, 'units': 0.1}
    assert committed_campaign_risk([leg], 2, 'long') == 2
    leg['stop'] = 110
    assert committed_campaign_risk([leg], 2, 'long') == 1.25


def test_target_ladder_and_margin_fail_closed():
    from domain.trading.management import require_target_ladder, require_margin
    require_target_ladder(100, (110, 120, 130), 'long')
    for targets in ((110, 110, 130), (110, 105, 130), (90, 120, 130)):
        with pytest.raises(ValueError):
            require_target_ladder(100, targets, 'long')
    intent = ExecutionIntent('EUR_USD', 'long', 100, 90, 130, 100, 2.5, price_bound=101)
    with pytest.raises(ValueError, match='margin'):
        require_margin(intent, 1, 0.1, 10000, 1000)
    with pytest.raises(ValueError, match='margin'):
        require_margin(intent, 1, 0.01, 1, 1000)


def test_stop_precision_does_not_create_a_false_tightening():
    assert tightened_stop(100, 90, 114, 125, 'long', 4, 120.001, precision=2) is None
