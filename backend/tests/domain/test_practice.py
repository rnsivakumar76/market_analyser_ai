from datetime import datetime
import pytest

from domain.trading.practice import (size_canonical_plan, conservative_loss_pct, open_risk_amount,
                                    inside_session, transaction_losses, account_risk_pct)


def sized(**overrides):
    values = dict(entry=2000, stop=1990, target=2030, direction='long', quote=2000,
                  conversion=1, equity=10000, allocation=10000, risk_pct=0.25,
                  precision=2, minimum_units=0.01, maximum_units=1000)
    values.update(overrides)
    return size_canonical_plan(**values)


def test_sizes_against_worst_permitted_fill_and_rounds_down():
    result = sized()
    assert result['price_bound'] == 2002
    assert result['units'] == 2.08
    assert result['risk_amount'] <= 25


def test_allocation_and_home_currency_conversion_reduce_units():
    result = sized(allocation=1000, conversion=1.35)
    assert result['units'] < sized()['units']
    assert result['risk_amount'] <= 2.5
    assert result['risk_amount'] == pytest.approx(result['units'] * 12 * 1.35)


@pytest.mark.parametrize('overrides', [
    {'quote': 2010}, {'conversion': 0}, {'allocation': float('nan')}, {'risk_pct': 1},
    {'stop': 2010}, {'target': 1999}, {'minimum_units': 100}, {'precision': -1},
])
def test_invalid_or_unreachable_plan_is_rejected(overrides):
    with pytest.raises(ValueError):
        sized(**overrides)


def test_short_sizing_and_risk():
    result = sized(stop=2010, target=1970, direction='short', quote=2000)
    assert result['price_bound'] == 1998
    assert result['risk_amount'] <= 25
    assert open_risk_amount(2000, 2010, -2, 1.35) == pytest.approx(27)


def test_daily_loss_does_not_use_profits_to_hide_losses_or_fees():
    losses = transaction_losses(100, -2, 1, 0.5) + transaction_losses(-10, 0, 0, 0)
    assert conservative_loss_pct(losses, -5, 1000) == pytest.approx(-1.85)
    assert account_risk_pct([10, 15], 10000) == 0.25


def test_session_end_is_exclusive():
    assert inside_session(datetime(2026, 12, 25, 8, 0), [4], '08:00', '17:00')
    assert not inside_session(datetime(2026, 12, 25, 17, 0), [4], '08:00', '17:00')
    assert not inside_session(datetime(2026, 12, 26, 10, 0), [4], '08:00', '17:00')


def test_overnight_session_belongs_to_starting_weekday():
    assert inside_session(datetime(2026, 12, 25, 23, 0), [4], '22:00', '03:00')
    assert inside_session(datetime(2026, 12, 26, 2, 0), [4], '22:00', '03:00')
    assert not inside_session(datetime(2026, 12, 26, 23, 0), [4], '22:00', '03:00')
