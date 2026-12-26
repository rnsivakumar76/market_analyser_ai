from .practice import finite_positive
from ..constants import (VOLATILITY_ATR_SL_MULTIPLIER, VOLATILITY_ATR_TP1_MULTIPLIER,
                         VOLATILITY_ATR_TP2_MULTIPLIER, VOLATILITY_ATR_TP3_MULTIPLIER,
                         VOLATILITY_REGIME_ATR_MULTIPLIERS)


def atr_multipliers(regime, stop_multiplier, target_multiplier, adaptive=True):
    stop_multiplier, target_multiplier = map(finite_positive, (stop_multiplier, target_multiplier))
    if adaptive and stop_multiplier == VOLATILITY_ATR_SL_MULTIPLIER and target_multiplier == VOLATILITY_ATR_TP3_MULTIPLIER:
        return dict(VOLATILITY_REGIME_ATR_MULTIPLIERS.get(regime, VOLATILITY_REGIME_ATR_MULTIPLIERS['NORMAL']))
    return {'sl': stop_multiplier, 'tp1': min(VOLATILITY_ATR_TP1_MULTIPLIER, target_multiplier),
            'tp2': min(VOLATILITY_ATR_TP2_MULTIPLIER, target_multiplier), 'tp3': target_multiplier}


def atr_price_levels(anchor, atr, direction, multipliers):
    anchor, atr = map(finite_positive, (anchor, atr))
    values = {name: finite_positive(multipliers[name]) for name in ('sl', 'tp1', 'tp2', 'tp3')}
    sign = -1 if direction == 'bearish' else 1
    return {'sl': anchor - sign * atr * values['sl'],
            **{name: anchor + sign * atr * values[name] for name in ('tp1', 'tp2', 'tp3')},
            'rr': values['tp3'] / values['sl']}


def reward_risk(entry, stop, target, direction):
    entry, stop, target = map(finite_positive, (entry, stop, target))
    if direction not in ('long', 'short'):
        raise ValueError('A trade direction is required')
    sign = 1 if direction == 'long' else -1
    risk, reward = sign * (entry - stop), sign * (target - entry)
    if risk <= 0 or reward <= 0:
        raise ValueError('Stop and target must protect and reward the selected direction')
    return reward / risk
