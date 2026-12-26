import pytest

from domain.trading.levels import atr_multipliers, atr_price_levels, reward_risk


@pytest.mark.parametrize('regime', ['LOW', 'NORMAL', 'ELEVATED', 'EXTREME'])
def test_saved_default_values_override_the_adaptive_regime_when_requested(regime):
    multipliers = atr_multipliers(regime, 1.5, 3, adaptive=False)
    levels = atr_price_levels(6000, 20, 'bullish', multipliers)
    assert levels == {'sl': 5970, 'tp1': 6020, 'tp2': 6040, 'tp3': 6060, 'rr': 2}
    assert reward_risk(6000, levels['sl'], levels['tp1'], 'long') == pytest.approx(2 / 3)


def test_explicit_nondefault_settings_are_respected():
    levels = atr_price_levels(6000, 20, 'bearish', atr_multipliers('LOW', 2, 5, adaptive=False))
    assert levels == {'sl': 6040, 'tp1': 5980, 'tp2': 5960, 'tp3': 5900, 'rr': 2.5}
    assert reward_risk(6000, 6040, 5980, 'short') == 0.5


def test_legacy_callers_can_still_request_adaptive_levels():
    assert atr_multipliers('EXTREME', 1.5, 3) == {'sl': 2.5, 'tp1': 1.5, 'tp2': 3, 'tp3': 5}


def test_targets_do_not_reverse_their_order_with_a_small_final_target():
    values = atr_multipliers('NORMAL', 1.5, 0.5, adaptive=False)
    assert values['tp1'] <= values['tp2'] <= values['tp3']


@pytest.mark.parametrize('values', [(0, 3), (1.5, 0), (float('nan'), 3), (1, float('inf'))])
def test_invalid_multipliers_cannot_produce_trade_levels(values):
    with pytest.raises(ValueError):
        atr_multipliers('NORMAL', *values, adaptive=False)


@pytest.mark.parametrize('stop,target,direction', [(100, 110, 'long'), (105, 110, 'long'), (95, 90, 'long'), (95, 90, 'short')])
def test_invalid_reward_risk_is_not_presented_as_a_valid_ratio(stop, target, direction):
    with pytest.raises(ValueError):
        reward_risk(100, stop, target, direction)
