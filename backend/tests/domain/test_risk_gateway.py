"""Tests for domain/trading/risk_gateway.py — execution risk limits (P4)."""

from domain.trading.risk_gateway import (
    ExecutionIntent, AccountState, evaluate_intent,
)


def _intent(**over):
    base = dict(
        symbol="XAUUSD", direction="long",
        entry_price=2000.0, stop_loss=1990.0, take_profit=2030.0,
        units=10.0, risk_amount=20.0,   # 0.2% of 10k equity — inside 0.25% cap
    )
    base.update(over)
    return ExecutionIntent(**base)


def _account(**over):
    base = dict(equity=10000.0)
    base.update(over)
    return AccountState(**base)


class TestStructural:

    def test_valid_intent_approves(self):
        d = evaluate_intent(_intent(), _account())
        assert d.approved
        assert d.reasons == ["All risk checks passed"]

    def test_long_stop_above_entry_rejected(self):
        d = evaluate_intent(_intent(stop_loss=2010.0), _account())
        assert not d.approved
        assert any("stop" in r.lower() for r in d.reasons)

    def test_short_levels_valid(self):
        d = evaluate_intent(_intent(direction="short", stop_loss=2010.0, take_profit=1970.0), _account())
        assert d.approved

    def test_short_stop_below_entry_rejected(self):
        d = evaluate_intent(_intent(direction="short", stop_loss=1990.0), _account())
        assert not d.approved

    def test_zero_units_rejected(self):
        assert not evaluate_intent(_intent(units=0), _account()).approved

    def test_bad_direction_rejected(self):
        assert not evaluate_intent(_intent(direction="sideways"), _account()).approved


class TestRiskLimits:

    def test_per_trade_risk_cap(self):
        # 10000 equity, 0.25% cap → max risk $25; $100 intent must fail
        d = evaluate_intent(_intent(risk_amount=100.0), _account())
        assert not d.approved
        assert any("per-trade" in r.lower() for r in d.reasons)

    def test_within_per_trade_cap(self):
        d = evaluate_intent(_intent(risk_amount=20.0), _account())
        assert d.approved

    def test_aggregate_cap(self):
        # existing 0.8% aggregate + new 0.2% = 1.0% boundary → ok; 0.21% → fail
        acct = _account(aggregate_risk_pct=0.8)
        d_ok = evaluate_intent(_intent(risk_amount=20.0), acct)
        assert d_ok.approved
        d_bad = evaluate_intent(_intent(risk_amount=25.0), acct)
        assert not d_bad.approved
        assert any("aggregate" in r.lower() for r in d_bad.reasons)

    def test_daily_loss_lockout(self):
        acct = _account(daily_pnl_pct=-2.5)
        d = evaluate_intent(_intent(risk_amount=10.0), acct)
        assert not d.approved
        assert any("daily loss" in r.lower() for r in d.reasons)

    def test_max_open_positions(self):
        acct = _account(open_position_symbols=("AAA", "BBB", "CCC"))
        d = evaluate_intent(_intent(), acct)
        assert not d.approved
        assert any("open positions" in r.lower() for r in d.reasons)

    def test_duplicate_symbol_rejected(self):
        acct = _account(open_position_symbols=("XAUUSD",))
        d = evaluate_intent(_intent(), acct)
        assert not d.approved
        assert any("already open" in r.lower() for r in d.reasons)

    def test_custom_limits_respected(self):
        d = evaluate_intent(_intent(risk_amount=100.0), _account(),
                            max_risk_pct_trade=2.0)
        assert d.approved


class TestDeterminism:

    def test_deterministic(self):
        i, a = _intent(), _account()
        assert evaluate_intent(i, a) == evaluate_intent(i, a)
