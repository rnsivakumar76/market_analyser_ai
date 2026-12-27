from .practice import finite_positive
from ..constants import (VOLATILITY_ATR_SL_MULTIPLIER, VOLATILITY_ATR_TP1_MULTIPLIER,
                         VOLATILITY_ATR_TP2_MULTIPLIER, VOLATILITY_ATR_TP3_MULTIPLIER,
                         VOLATILITY_REGIME_ATR_MULTIPLIERS, ENTRY_ANCHOR_MAX_DEVIATION_PCT)


def bounded_entry(ideal_entry, current_price, max_dev_pct=ENTRY_ANCHOR_MAX_DEVIATION_PCT):
    if ideal_entry is None or current_price is None or current_price <= 0:
        return None
    return None if abs(ideal_entry - current_price) / current_price > max_dev_pct else ideal_entry


def structural_entry_reference(direction, current_price, support, resistance, fib_382, fib_618):
    ideal = None
    if direction == 'bearish' and resistance and fib_618:
        ideal = max(resistance, fib_618)
    elif support and fib_382:
        ideal = min(support, fib_382)
    return bounded_entry(ideal, current_price)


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


def structural_invalidation(direction, entry, stop, candidates):
    for value in candidates:
        if value is None:
            continue
        if direction == 'long' and stop <= value < entry:
            return value
        if direction == 'short' and entry < value <= stop:
            return value
    return stop


def validate_plan_levels(direction, entry, stop, targets):
    if direction == 'neutral':
        return []
    try:
        ratios = [reward_risk(entry, stop, target, direction) for target in targets]
        if ratios != sorted(ratios):
            return ['Canonical targets must progress away from entry in the selected direction']
    except (TypeError, ValueError, OverflowError):
        return ['Canonical stop and targets do not protect and reward the selected direction']
    return []


def atr_drawdown_limit(atr, price):
    from ..constants import EXIT_DRAWDOWN_ATR_MULTIPLIER
    return EXIT_DRAWDOWN_ATR_MULTIPLIER * finite_positive(atr) / finite_positive(price) * 100
