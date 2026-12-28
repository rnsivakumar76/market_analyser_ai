from copy import deepcopy
from decimal import Decimal, ROUND_DOWN

from ..constants import EXEC_MAX_UNITS_PRECISION
from .practice import size_canonical_plan


def simulate_positions(bars, signals, settings, state=None):
    cash = settings['capital'] if state is None else state['cash']
    position = deepcopy(state.get('position')) if state else None
    pending = deepcopy(state.get('pending')) if state else None
    last_bar = state.get('last_bar') if state else None
    closed = state.get('closed_trades', 0) if state else 0
    trades, skipped = [], {}
    multiplier = settings['contract_multiplier']
    adjustment = settings['spread'] / 2 + settings['slippage']
    fee = settings['commission_per_unit']
    signals = {signal['checked_at']: signal for signal in signals}
    if pending:
        signals.setdefault(pending['checked_at'], pending)

    def skip(reason):
        skipped[reason] = skipped.get(reason, 0) + 1

    def exit_position(bar):
        nonlocal cash, position, closed
        sign = 1 if position['direction'] == 'long' else -1
        stop, target = position['stop'], position['target']
        hit_stop = bar['low'] <= stop if sign == 1 else bar['high'] >= stop
        hit_target = bar['high'] >= target if sign == 1 else bar['low'] <= target
        if hit_stop or hit_target:
            raw_exit = (min(stop, bar['open']) if sign == 1 else max(stop, bar['open'])) if hit_stop else target
            gross = (raw_exit - position['raw_entry']) * sign * position['units'] * multiplier
            net = gross - position['costs']
            position.update(status='closed', exit_time=bar['end'], exit=raw_exit - sign * adjustment,
                            exit_reason='stop-first ambiguous candle' if hit_stop and hit_target else 'stop' if hit_stop else 'final target',
                            ambiguous=hit_stop and hit_target, gross_pl=gross, net_pl=net, unrealized_pl=None)
            cash += net
            closed += 1
            trades.append(position)
            position = None
        else:
            position['unrealized_pl'] = (bar['close'] - position['raw_entry']) * sign * position['units'] * multiplier - position['costs']

    for bar in bars:
        if last_bar and bar['time'] <= last_bar:
            continue
        occupied = position is not None
        if position:
            exit_position(bar)
        signal = signals.pop(bar['time'], None)
        if signal and occupied:
            skip('Position already open at signal time')
        elif signal:
            plan = signal['plan']
            sign = 1 if plan['direction'] == 'long' else -1
            fill = bar['open'] + sign * adjustment
            try:
                if fill <= 0:
                    raise ValueError('Research costs produce a nonpositive entry')
                sizing = size_canonical_plan(plan['entry'], plan['stop_loss'], plan['take_profit_3'], plan['direction'],
                                             fill, multiplier, cash, settings['allocation'], settings['risk_pct'],
                                             EXEC_MAX_UNITS_PRECISION, settings['unit_step'],
                                             settings['allocation'] / (fill * multiplier))
                budget = min(cash, settings['allocation']) * settings['risk_pct'] / 100
                unit_risk = max(abs(sizing['price_bound'] - plan['stop_loss']), abs(fill - plan['stop_loss'])) * multiplier + adjustment * multiplier + 2 * fee
                units = min(sizing['units'], budget / unit_risk)
                units = float((Decimal(str(units)) / Decimal(str(settings['unit_step']))).to_integral_value(rounding=ROUND_DOWN) * Decimal(str(settings['unit_step'])))
                if units < settings['unit_step']:
                    raise ValueError('Research unit step exceeds the risk budget')
                position = dict(signal_time=signal['checked_at'], entry_time=bar['time'], direction=plan['direction'],
                                reference_entry=plan['entry'], raw_entry=bar['open'], entry=fill, units=units,
                                notional=units * fill * multiplier, risk_amount=units * unit_risk,
                                stop=plan['stop_loss'], target=plan['take_profit_3'], status='open',
                                costs=units * (2 * adjustment * multiplier + 2 * fee))
                exit_position(bar)
            except ValueError as exc:
                skip(str(exc))
        last_bar = bar['time']
    if position:
        trades.append(position)
    return dict(trades=trades, realized_pl=cash - settings['capital'],
                unrealized_pl=position.get('unrealized_pl') if position else None, skipped=skipped,
                state=dict(cash=cash, position=position,
                           pending=next((signals[time] for time in sorted(signals) if not last_bar or time > last_bar), None),
                           last_bar=last_bar, closed_trades=closed))
