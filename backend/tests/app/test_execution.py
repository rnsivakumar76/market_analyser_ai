"""Tests for app/execution.py — advisory gates + practice-only execution (P4)."""

import pytest

from app import execution
from app.models import (
    InstrumentAnalysis, TradeSignal, Signal, VolatilityAnalysis,
    StrategySelectionResult, InstrumentProfile, MarketRegime, TradeQuality,
)


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(execution, "_FALLBACK_PATH", str(cache / "execution_decisions.json"))
    # No live account → assumed state
    monkeypatch.setattr(execution, "_account_state",
                        lambda fallback=10000.0: execution.AccountState(
                            equity=fallback, state_source="assumed"))
    monkeypatch.delenv("AUTO_PRACTICE_ENABLED", raising=False)
    yield


def _analysis(**over):
    sig = TradeSignal(
        recommendation=Signal.BULLISH, score=80, trade_worthy=True, reasons=[],
        trade_quality=TradeQuality(quality_score=70, confidence="HIGH",
                                   factors=[], win_probability=0.6, expected_r=0.5))
    vol = VolatilityAnalysis(
        atr=10.0, atr_regime="normal", atr_percentile_rank=50,
        entry_price=2000.0, stop_loss=1990.0, take_profit=2030.0,
        description="", position_size=1, risk_reward_ratio=3.0)
    kw = dict(
        symbol="XAUUSD", name="Gold", current_price=2000.0,
        monthly_trend=None, weekly_pullback=None, daily_strength=None,
        market_phase=None, trade_signal=sig, volatility_risk=vol,
        strategy_selection=StrategySelectionResult(
            recommended_mode="long_term", action="TRADE",
            confidence=0.8, reasons=[], model_version="v1"),
        market_regime=MarketRegime(regime="TRENDING_BULL", confidence=0.8,
                                   label="", reasons=[], model_version="v1"),
        instrument_profile=InstrumentProfile(
            symbol="XAUUSD", sample_count=30, regime_counts={},
            trade_worthy_count=0, directional_count=0, model_version="v1",
            drift_status="OK", drift_signals=[]),
    )
    kw.update(over)
    # Fill required-but-irrelevant fields with None via model defaults where possible
    return InstrumentAnalysis.model_construct(**kw)


class TestAdvisoryGates:

    def test_trade_worthy_signal_passes_gates(self):
        reasons = execution._advisory_gate_reasons(_analysis())
        blocking = [r for r in reasons if 'CAUTION' not in r]
        assert blocking == []

    def test_not_trade_worthy_blocks(self):
        a = _analysis()
        a.trade_signal.trade_worthy = False
        reasons = execution._advisory_gate_reasons(a)
        assert any("trade-worthy" in r.lower() or "trade_worthy" in r.lower() for r in reasons)

    def test_stand_aside_blocks(self):
        a = _analysis()
        a.strategy_selection.action = "STAND_ASIDE"
        reasons = execution._advisory_gate_reasons(a)
        assert any("STAND_ASIDE" in r for r in reasons)

    def test_drift_blocks(self):
        a = _analysis()
        a.instrument_profile.drift_status = "DRIFT"
        reasons = execution._advisory_gate_reasons(a)
        assert any("drift" in r.lower() for r in reasons)

    def test_abnormal_regime_blocks(self):
        a = _analysis()
        a.market_regime.regime = "ABNORMAL"
        reasons = execution._advisory_gate_reasons(a)
        assert any("ABNORMAL" in r for r in reasons)

    def test_low_quality_blocks(self):
        a = _analysis()
        a.trade_signal.trade_quality.confidence = "LOW"
        reasons = execution._advisory_gate_reasons(a)
        assert any("quality" in r.lower() for r in reasons)


class TestEvaluateExecution:

    def test_approved_dry_run(self):
        d = execution.evaluate_execution(_analysis(), equity_fallback=10000.0)
        assert d["approved"] is True
        assert d["order_placed"] is False
        assert d["intent"]["direction"] == "long"
        # risk capped at 0.25% of 10000 = $25
        assert d["intent"]["risk_amount"] <= 25.01

    def test_rejected_when_gates_fail(self):
        a = _analysis()
        a.trade_signal.trade_worthy = False
        d = execution.evaluate_execution(a)
        assert d["approved"] is False
        assert d["order_placed"] is False


class TestExecutePracticeOrder:

    def test_never_orders_without_confirm(self):
        d = execution.execute_practice_order(_analysis(), confirm=False)
        assert d["approved"] is True
        assert d["order_placed"] is False
        assert "confirm" in d.get("execution_blocked", "")

    def test_never_orders_without_env_flag(self, monkeypatch):
        monkeypatch.setenv("OANDA_ENVIRONMENT", "practice")
        d = execution.execute_practice_order(_analysis(), confirm=True)
        assert d["approved"] is True
        assert d["order_placed"] is False
        assert "AUTO_PRACTICE_ENABLED" in d.get("execution_blocked", "")

    def test_blocked_when_not_practice_env(self, monkeypatch):
        monkeypatch.setenv("AUTO_PRACTICE_ENABLED", "1")
        monkeypatch.setenv("OANDA_ENVIRONMENT", "live")
        d = execution.execute_practice_order(_analysis(), confirm=True)
        assert d["order_placed"] is False

    def test_places_order_when_all_gates_pass(self, monkeypatch):
        monkeypatch.setenv("AUTO_PRACTICE_ENABLED", "1")
        monkeypatch.setenv("OANDA_ENVIRONMENT", "practice")
        placed = {}
        import app.oanda_executor as oe
        monkeypatch.setattr(oe, "is_practice", lambda: True)
        monkeypatch.setattr(oe, "place_market_order",
                            lambda **kw: placed.update(kw) or {"id": "T1"})
        d = execution.execute_practice_order(_analysis(), confirm=True)
        assert d["order_placed"] is True
        assert placed["direction"] == "long"
