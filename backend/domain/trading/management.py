from decimal import Decimal, ROUND_DOWN, ROUND_UP
from dataclasses import replace

from domain.constants import (MANAGEMENT_BREAK_EVEN_R, MANAGEMENT_TRAIL_START_R, MANAGEMENT_TRAIL_ATR,
                              MANAGEMENT_EXIT_WEIGHTS, MANAGEMENT_STAGE_WEIGHTS, MANAGEMENT_STAGE_R)
from .practice import finite_positive


def split_units(units, precision, minimum):
    units, minimum = Decimal(str(finite_positive(units))), Decimal(str(finite_positive(minimum)))
    quantum = Decimal(1).scaleb(-int(precision))
    if units != units.quantize(quantum):
        raise ValueError('Units do not match broker precision')
    first = (units * Decimal(str(MANAGEMENT_EXIT_WEIGHTS[0]))).quantize(quantum, rounding=ROUND_DOWN)
    second = (units * Decimal(str(MANAGEMENT_EXIT_WEIGHTS[1]))).quantize(quantum, rounding=ROUND_DOWN)
    result = (first, second, units - first - second)
    if any(value < minimum for value in result):
        raise ValueError('Broker minimum units cannot support 50/25/25 partial exits')
    return tuple(float(value) for value in result)


def favorable_r(entry, initial_stop, mark, direction):
    entry, initial_stop, mark = map(finite_positive, (entry, initial_stop, mark))
    if direction not in ('long', 'short') or entry == initial_stop:
        raise ValueError('Invalid initial position risk')
    sign = 1 if direction == 'long' else -1
    if sign * (entry - initial_stop) <= 0:
        raise ValueError('Initial stop is on the wrong side of entry')
    return sign * (mark - entry) / abs(entry - initial_stop)


def tightened_stop(entry, initial_stop, current_stop, mark, direction, atr=None, candle_close=None, precision=None):
    progress = favorable_r(entry, initial_stop, mark, direction)
    current_stop = finite_positive(current_stop)
    sign = 1 if direction == 'long' else -1
    candidate = current_stop
    if progress >= MANAGEMENT_BREAK_EVEN_R:
        candidate = max(candidate, entry) if sign > 0 else min(candidate, entry)
    if progress >= MANAGEMENT_TRAIL_START_R and atr is not None and candle_close is not None:
        trail = finite_positive(candle_close) - sign * MANAGEMENT_TRAIL_ATR * finite_positive(atr)
        candidate = max(candidate, trail) if sign > 0 else min(candidate, trail)
    if precision is not None:
        candidate = float(Decimal(str(candidate)).quantize(Decimal(1).scaleb(-int(precision)), rounding=ROUND_DOWN if sign > 0 else ROUND_UP))
    if candidate <= 0 or sign * (mark - candidate) <= 0 or sign * (candidate - current_stop) <= 0:
        return None
    return candidate


def require_target_ladder(entry, targets, direction):
    values = [finite_positive(entry), *map(finite_positive, targets)]
    if direction not in ('long', 'short'):
        raise ValueError('A directional canonical target ladder is required')
    sign = 1 if direction == 'long' else -1
    if any(sign * (right - left) <= 0 for left, right in zip(values, values[1:])):
        raise ValueError('Managed exits require three distinct ordered canonical targets')


def require_margin(intent, conversion, margin_rate, available, allocation, existing_units=0, existing_entry=None):
    conversion, margin_rate, available, allocation = map(finite_positive, (conversion, margin_rate, available, allocation))
    required = finite_positive(intent.units) * finite_positive(intent.price_bound) * conversion * margin_rate
    committed = existing_units * finite_positive(existing_entry or intent.price_bound) * conversion * margin_rate
    if required > available or required + committed > allocation:
        raise ValueError('Campaign margin exceeds available broker margin or the allocation ceiling')


def target_reached(mark, target, direction):
    mark, target = finite_positive(mark), finite_positive(target)
    return mark >= target if direction == 'long' else mark <= target


def committed_campaign_risk(legs, conversion, direction):
    conversion = finite_positive(conversion)
    if direction not in ('long', 'short'):
        raise ValueError('A campaign direction is required')
    sign = 1 if direction == 'long' else -1
    return sum(max(finite_positive(leg['budgeted_risk']),
                   max(0, sign * (finite_positive(leg['entry']) - finite_positive(leg['stop']))) * finite_positive(leg['units']) * conversion)
               for leg in legs)


def stage_limits(allocation, risk_pct, stage, initial_units=None):
    if not 0 <= stage < len(MANAGEMENT_STAGE_WEIGHTS):
        raise ValueError('Campaign has no remaining entry stages')
    budget = finite_positive(allocation) * finite_positive(risk_pct) / 100
    risk = budget * MANAGEMENT_STAGE_WEIGHTS[stage]
    units = None if initial_units is None else finite_positive(initial_units) * MANAGEMENT_STAGE_WEIGHTS[stage] / MANAGEMENT_STAGE_WEIGHTS[0]
    return risk, units, MANAGEMENT_STAGE_R[stage]


def capped_intent(intent, allocation, risk_pct, stage, spent_risk, precision, minimum, initial_units=None):
    budget, cap, _ = stage_limits(allocation, risk_pct, stage, initial_units)
    total_budget = allocation * risk_pct / 100
    budget = min(budget, total_budget - spent_risk)
    if budget <= 0:
        raise ValueError('Campaign planned-risk budget is exhausted')
    per_unit = finite_positive(intent.risk_amount) / finite_positive(intent.units)
    amount = min(intent.units, budget / per_unit, cap if cap is not None else intent.units)
    quantum = Decimal(1).scaleb(-int(precision))
    amount = float(Decimal(str(amount)).quantize(quantum, rounding=ROUND_DOWN))
    if amount < finite_positive(minimum):
        raise ValueError('Remaining campaign budget cannot support broker minimum units')
    return replace(intent, units=amount, risk_amount=amount * per_unit)
