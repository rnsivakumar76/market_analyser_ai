from datetime import datetime
from decimal import Decimal, ROUND_DOWN
from math import isfinite

from ..constants import (EXEC_MAX_ENTRY_DEVIATION_PCT, EXEC_MAX_RISK_PCT_TRADE,
                         EXEC_MAX_UNITS_PRECISION, EXEC_LIVE_ALLOCATION_MAX, EXEC_LIVE_CURRENCY)


def finite_positive(value: float) -> float:
    number = float(value)
    if not isfinite(number) or number <= 0:
        raise ValueError('A finite positive value is required')
    return number


def canonical_entry_check(entry, quote):
    entry, quote = map(finite_positive, (entry, quote))
    tolerance = entry * EXEC_MAX_ENTRY_DEVIATION_PCT / 100
    return tolerance, abs(quote - entry) <= tolerance


def entry_reference_diagnostics(entry, quote):
    entry, quote = map(finite_positive, (entry, quote))
    tolerance, ready = canonical_entry_check(entry, quote)
    return abs(entry - quote), tolerance, ready


def live_allocation(allocation, currency):
    if currency != EXEC_LIVE_CURRENCY:
        raise ValueError(f'Live execution requires a {EXEC_LIVE_CURRENCY} account; no assumed currency conversion is allowed')
    value = finite_positive(EXEC_LIVE_ALLOCATION_MAX if allocation is None else allocation)
    if value > EXEC_LIVE_ALLOCATION_MAX:
        raise ValueError(f'Live allocation cannot exceed {EXEC_LIVE_ALLOCATION_MAX:g} {EXEC_LIVE_CURRENCY}')
    return value


def effective_risk_pct(requested: float, configured: float) -> float:
    return min(finite_positive(requested), finite_positive(configured), EXEC_MAX_RISK_PCT_TRADE)


def size_canonical_plan(entry: float, stop: float, target: float, direction: str,
                        quote: float, conversion: float, equity: float,
                        allocation: float, risk_pct: float, precision: int,
                        minimum_units: float, maximum_units: float) -> dict:
    entry, stop, target, quote, conversion, equity, allocation = map(
        finite_positive, (entry, stop, target, quote, conversion, equity, allocation))
    if direction not in ('long', 'short'):
        raise ValueError('A directional canonical plan is required')
    if not 0 < risk_pct <= EXEC_MAX_RISK_PCT_TRADE:
        raise ValueError('Risk percentage exceeds the execution limit')
    if not 0 <= precision <= EXEC_MAX_UNITS_PRECISION:
        raise ValueError('Unsupported broker units precision')
    tolerance, entry_ready = canonical_entry_check(entry, quote)
    if not entry_ready:
        raise ValueError('Waiting for price to reach the canonical entry zone')
    bound = entry + tolerance if direction == 'long' else entry - tolerance
    if direction == 'long' and not stop < min(entry, quote) <= bound < target:
        raise ValueError('Long plan stop/target do not bracket the executable entry')
    if direction == 'short' and not target < bound <= max(entry, quote) < stop:
        raise ValueError('Short plan stop/target do not bracket the executable entry')
    budget = min(equity, allocation) * risk_pct / 100
    unit_risk = abs(bound - stop) * conversion
    raw_units = min(budget / unit_risk, finite_positive(maximum_units))
    units = float(Decimal(str(raw_units)).quantize(Decimal(1).scaleb(-precision), rounding=ROUND_DOWN))
    if units < finite_positive(minimum_units):
        raise ValueError('Allocation is too small for the broker minimum trade size')
    return {'units': units, 'risk_amount': units * unit_risk, 'price_bound': bound}


def account_risk_pct(amounts: list[float], equity: float) -> float:
    if any(not isfinite(float(amount)) or amount < 0 for amount in amounts):
        raise ValueError('Open risk is incomplete')
    return sum(amounts) / finite_positive(equity) * 100


def transaction_losses(pl: float, financing: float, commission: float, fee: float) -> list[float]:
    values = [float(pl), float(financing), -abs(float(commission)), -abs(float(fee))]
    if not all(isfinite(value) for value in values):
        raise ValueError('Transaction loss inputs are incomplete')
    return values


def conservative_loss_pct(realized_losses: list[float], unrealized: float, equity: float) -> float:
    equity = finite_positive(equity)
    values = [float(value) for value in realized_losses] + [float(unrealized)]
    if not all(isfinite(value) for value in values):
        raise ValueError('Daily loss inputs are incomplete')
    return sum(min(0.0, value) for value in values) / equity * 100


def open_risk_amount(mark: float, stop: float, units: float, conversion: float) -> float:
    mark, stop, conversion = map(finite_positive, (mark, stop, conversion))
    units = float(units)
    if not isfinite(units) or units == 0:
        raise ValueError('Invalid open trade size')
    return max(0.0, (mark - stop) * units) * conversion


def inside_session(local_time: datetime, weekdays: list[int], start: str, end: str) -> bool:
    start_minute = int(start[:2]) * 60 + int(start[3:])
    end_minute = int(end[:2]) * 60 + int(end[3:])
    minute = local_time.hour * 60 + local_time.minute
    if start_minute < end_minute:
        return local_time.weekday() in weekdays and start_minute <= minute < end_minute
    if start_minute > end_minute:
        session_day = local_time.weekday() if minute >= start_minute else (local_time.weekday() - 1) % 7
        return session_day in weekdays and (minute >= start_minute or minute < end_minute)
    return False
