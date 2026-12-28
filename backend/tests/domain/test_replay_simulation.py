import pytest

from domain.trading.replay import simulate_positions


SETTINGS = dict(capital=10000, allocation=10000, risk_pct=0.25, contract_multiplier=1,
                unit_step=0.01, spread=0.1, slippage=0.02, commission_per_unit=0.01)


def signal(time='2024-01-01T12:00:00+00:00', direction='long'):
    return dict(checked_at=time, plan=dict(direction=direction, entry=100,
                stop_loss=99 if direction == 'long' else 101, take_profit_3=102 if direction == 'long' else 98))


def bar(time='2024-01-01T12:00:00+00:00', end='2024-01-01T12:05:00+00:00', **prices):
    return dict(time=time, end=end, **dict(dict(open=100, high=100.5, low=99.5, close=100), **prices))


@pytest.mark.parametrize('direction,prices', [('long', dict(high=102.5)), ('short', dict(low=97.5))])
def test_long_and_short_profit_is_after_explicit_costs_and_risk_sizing(direction, prices):
    output = simulate_positions([bar(**prices)], [signal(direction=direction)], SETTINGS)
    trade = output['trades'][0]
    assert trade['status'] == 'closed'
    assert trade['gross_pl'] == pytest.approx(2 * trade['units'])
    assert trade['costs'] == pytest.approx(0.16 * trade['units'])
    assert trade['net_pl'] == pytest.approx(trade['gross_pl'] - trade['costs'])
    assert trade['risk_amount'] <= 25
    assert trade['notional'] <= SETTINGS['allocation']
    assert trade['units'] / SETTINGS['unit_step'] == pytest.approx(round(trade['units'] / SETTINGS['unit_step']))


def test_same_bar_stop_and_target_is_marked_ambiguous_stop_first():
    output = simulate_positions([bar(high=103, low=98)], [signal()], SETTINGS)
    trade = output['trades'][0]
    assert trade['ambiguous'] is True
    assert trade['net_pl'] < 0
    assert trade['exit_reason'] == 'stop-first ambiguous candle'
    assert abs(trade['net_pl']) <= 25


def test_open_position_and_pending_signal_continue_across_chunks_without_reset_or_duplicate_costs():
    first = simulate_positions([], [signal()], SETTINGS)
    assert not first['trades']
    assert first['state']['pending'] == signal()
    second = simulate_positions([bar()], [], SETTINGS, first['state'])
    assert second['trades'][0]['status'] == 'open'
    assert second['realized_pl'] == 0
    final_bar = bar(time='2024-01-01T12:05:00+00:00', end='2024-01-01T12:10:00+00:00', high=103)
    third = simulate_positions([bar(), final_bar], [], SETTINGS, second['state'])
    whole = simulate_positions([bar(), final_bar], [signal()], SETTINGS)
    assert third['trades'] == whole['trades']
    assert third['realized_pl'] == whole['realized_pl']
    assert third['state']['closed_trades'] == 1


def test_stop_gap_uses_worse_open_and_no_overlapping_entry_after_intrabar_exit():
    first = simulate_positions([bar()], [signal()], SETTINGS)
    gap = bar(time='2024-01-02T12:00:00+00:00', end='2024-01-02T12:05:00+00:00', open=97, high=98, low=96, close=97)
    output = simulate_positions([gap], [signal(time=gap['time'])], SETTINGS, first['state'])
    assert output['trades'][0]['exit'] < 97
    assert abs(output['trades'][0]['net_pl']) > 25
    assert output['skipped']['Position already open at signal time'] == 1
    assert output['state']['position'] is None


def test_far_entry_or_unaffordable_unit_step_does_not_create_a_trade():
    for prices, configuration in [(dict(open=110, high=111, low=109, close=110), SETTINGS),
                                   ({}, {**SETTINGS, 'unit_step':1000}),
                                   ({}, {**SETTINGS, 'spread':1000})]:
        output = simulate_positions([bar(**prices)], [signal()], configuration)
        assert not output['trades']
        assert sum(output['skipped'].values()) == 1


def test_future_signal_cannot_enter_an_earlier_bar():
    output = simulate_positions([bar()], [signal(time='2024-01-01T12:05:00+00:00')], SETTINGS)
    assert not output['trades']
    assert output['state']['pending'] is not None
