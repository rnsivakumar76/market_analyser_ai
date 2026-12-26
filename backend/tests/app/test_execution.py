"""Tests for app/execution.py — advisory gates + practice-only execution (P4)."""

import pytest
import copy
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from app import practice_broker, automation_store

from app import execution
from domain.constants import EXEC_LEVEL_POLICY_VERSION
from app.models import (
    InstrumentAnalysis, TradeSignal, Signal, VolatilityAnalysis,
    StrategySelectionResult, InstrumentProfile, MarketRegime, TradeQuality,
    TradePlan, TradeVerdict, FundamentalsAnalysis, StrategySettings,
)


SETTINGS = {'conviction_threshold': 70, 'adx_threshold': 25, 'atr_multiplier_tp': 3,
            'atr_multiplier_sl': 1.5, 'portfolio_value': 10000, 'risk_per_trade_percent': 1,
            'aggressiveness_mode': 'balanced'}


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
    monkeypatch.setenv('AUTOMATION_OWNER_ID', 'test-owner')
    monkeypatch.setenv('OANDA_ENVIRONMENT', 'practice')
    monkeypatch.setenv('OANDA_ACCOUNT_ID', 'test-account')
    monkeypatch.setenv('OANDA_API_TOKEN', 'test-token')
    monkeypatch.delenv('OANDA_TRADING_ENVIRONMENT', raising=False)
    monkeypatch.setenv('OANDA_TRADING_ACCOUNT_ID', 'test-account')
    monkeypatch.setenv('OANDA_TRADING_API_TOKEN', 'test-practice-token')
    from app import config_loader, db
    monkeypatch.setattr(db, 'get_latest_analysis_results', lambda *args, **kwargs: {'psychological_guardrail': {'status': 'active'}})
    monkeypatch.setattr(config_loader, 'load_config', lambda **kwargs: {})
    monkeypatch.setattr(config_loader, 'get_strategy_config', lambda config: copy.deepcopy(SETTINGS))
    rows = {}

    def claim(user, request_id, decision):
        key = (user, f'ATTEMPT#{request_id}')
        if key in rows:
            return False
        rows[key] = copy.deepcopy(decision)
        return True

    @contextmanager
    def lock(account):
        yield lambda: None

    monkeypatch.setattr(automation_store, 'account_lock', lock)
    monkeypatch.setattr(automation_store, 'get', lambda user, key: copy.deepcopy(rows.get((user, key))))
    monkeypatch.setattr(automation_store, 'claim_attempt', claim)
    monkeypatch.setattr(automation_store, 'save_attempt', lambda user, request_id, decision: rows.update({(user, f'ATTEMPT#{request_id}'): copy.deepcopy(decision)}))
    monkeypatch.setattr(automation_store, 'listing', lambda user, prefix: [copy.deepcopy(value) for (owner, key), value in rows.items() if owner == user and key.startswith(prefix)])
    monkeypatch.setattr(practice_broker, 'snapshot', lambda symbol: _snapshot())
    monkeypatch.setattr(practice_broker, 'submit', lambda *args: {'orderFillTransaction': {'id': '5', 'tradeOpened': {'tradeID': '6'}}, 'stopLossOrderTransaction': {'id': '7'}})
    yield


def _snapshot():
    return {'account_id': 'test-account', 'currency': 'USD', 'equity': 10000.0,
            'instrument': 'XAU_USD', 'conversion': 1.0, 'unrealized_pl': 0,
            'daily_losses': [], 'open_symbols': (), 'aggregate_risk_pct': 0,
            'metadata': {'tradeUnitsPrecision': 2, 'minimumTradeSize': '0.01', 'maximumOrderUnits': '10000', 'displayPrecision': 2},
            'quotes': {'asks': [{'price': '2000'}], 'bids': [{'price': '1999.9'}]}}


def _analysis(**over):
    sig = TradeSignal(
        recommendation=Signal.BULLISH, score=80, trade_worthy=True, reasons=[], execution_state='ready',
        trade_verdict=TradeVerdict(verdict='TRADE_LONG', headline='Long', detail='', color='green'),
        trade_quality=TradeQuality(quality_score=70, confidence="HIGH",
                                   factors=[], win_probability=0.6, expected_r=0.5))
    vol = VolatilityAnalysis(
        atr=10.0, atr_regime="normal", atr_percentile_rank=50,
        entry_price=2000.0, stop_loss=1990.0, take_profit=2030.0,
        description="", position_size=1, risk_reward_ratio=3.0)
    kw = dict(
        level_policy_version=EXEC_LEVEL_POLICY_VERSION,
        symbol="XAUUSD", name="Gold", current_price=2000.0,
        monthly_trend=None, weekly_pullback=None, daily_strength=None,
        market_phase=None, trade_signal=sig, volatility_risk=vol,
        last_updated=datetime.now(timezone.utc).isoformat(),
        strategy_settings=StrategySettings(**SETTINGS),
        fundamentals=FundamentalsAnalysis(has_high_impact_events=False, events=[], description=''),
        trade_plan=TradePlan(direction='long', entry=2000, stop_loss=1990, take_profit_1=2030,
                             take_profit_2=2040, take_profit_3=2050, risk_reward=3, is_actionable=True),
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


def test_execution_reward_risk_uses_tp1_instead_of_final_target():
    from app import practice_execution
    plan = TradePlan(direction='long', entry=2000, stop_loss=1990, take_profit_1=2010,
                     take_profit_2=2020, take_profit_3=2030, risk_reward=3, is_actionable=True)
    result, _ = practice_execution.assess(_analysis(trade_plan=plan), user_id='test-owner')
    assert result['approved'] is True
    assert result['execution_reward_risk'] == 1
    assert result['canonical_plan']['risk_reward'] == 3
    assert result['intent']['take_profit'] == 2010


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
        d = execution.evaluate_execution(_analysis(), equity_fallback=10000.0, user_id='test-owner')
        assert d["approved"] is True
        assert d["order_placed"] is False
        assert d["intent"]["direction"] == "long"
        # risk capped at 0.25% of 10000 = $25
        assert d["intent"]["risk_amount"] <= 25.01

    def test_rejected_when_gates_fail(self):
        a = _analysis()
        a.trade_signal.trade_worthy = False
        d = execution.evaluate_execution(a, user_id='test-owner')
        assert d["approved"] is False
        assert d["order_placed"] is False


class TestExecutePracticeOrder:

    def test_never_orders_without_confirm(self):
        d = execution.execute_practice_order(_analysis(), confirm=False, user_id='test-owner')
        assert d["approved"] is False
        assert d["order_placed"] is False
        assert "confirm" in d.get("execution_blocked", "")

    def test_never_orders_without_env_flag(self, monkeypatch):
        monkeypatch.setenv("OANDA_ENVIRONMENT", "practice")
        d = execution.execute_practice_order(_analysis(), confirm=True, user_id='test-owner', request_id=uuid.uuid4().hex)
        assert d["approved"] is False
        assert d["order_placed"] is False
        assert "AUTO_PRACTICE_ENABLED" in d.get("execution_blocked", "")

    def test_blocked_when_not_practice_env(self, monkeypatch):
        monkeypatch.setenv("AUTO_PRACTICE_ENABLED", "1")
        monkeypatch.setenv("OANDA_ENVIRONMENT", "live")
        d = execution.execute_practice_order(_analysis(), confirm=True, user_id='test-owner', request_id=uuid.uuid4().hex)
        assert d["order_placed"] is False

    def test_places_order_when_all_gates_pass(self, monkeypatch):
        monkeypatch.setenv("AUTO_PRACTICE_ENABLED", "1")
        monkeypatch.setenv("OANDA_ENVIRONMENT", "practice")
        placed = {}
        monkeypatch.setattr(practice_broker, 'submit',
                            lambda intent, snapshot, request_id: placed.update(intent) or {
                                'orderFillTransaction': {'id': '5', 'tradeOpened': {'tradeID': '6'}},
                                'stopLossOrderTransaction': {'id': '7'}})
        d = execution.execute_practice_order(_analysis(), confirm=True, user_id='test-owner', request_id=uuid.uuid4().hex)
        assert d["order_placed"] is True
        assert placed["direction"] == "long"
        assert d['status'] == 'OPEN'
        recorded = automation_store.get('test-owner', f"ATTEMPT#{d['request_id']}")
        assert recorded['order_placed'] is True
        assert recorded['trade_id'] == '6'


class TestPracticeSafety:
    def test_no_assumed_balance_can_approve(self, monkeypatch):
        def unavailable(symbol):
            raise RuntimeError('Account unavailable')
        monkeypatch.setattr(practice_broker, 'snapshot', unavailable)
        decision = execution.evaluate_execution(_analysis(), user_id='test-owner')
        assert decision['approved'] is False
        assert decision['account_state_source'] == 'unavailable'
        assert decision['intent'] is None

    def test_uses_only_canonical_levels(self):
        analysis = _analysis()
        analysis.volatility_risk.stop_loss = 1
        analysis.volatility_risk.take_profit = 9999
        decision = execution.evaluate_execution(analysis, user_id='test-owner')
        assert decision['approved'] is True
        assert decision['intent']['stop_loss'] == analysis.trade_plan.stop_loss
        assert decision['intent']['take_profit'] == analysis.trade_plan.take_profit_1

    @pytest.mark.parametrize('mutation', ['conditional', 'wait', 'missing_plan', 'stale', 'event', 'missing_quality'])
    def test_ineligible_data_cannot_approve(self, mutation):
        analysis = _analysis()
        if mutation == 'conditional':
            analysis.trade_signal.execution_state = 'conditional'
        elif mutation == 'wait':
            analysis.trade_signal.trade_verdict.verdict = 'WAIT'
        elif mutation == 'missing_plan':
            analysis.trade_plan = None
        elif mutation == 'stale':
            analysis.last_updated = '2000-01-01T00:00:00+00:00'
        elif mutation == 'event':
            analysis.fundamentals.pre_event_caution = True
        else:
            analysis.trade_signal.trade_quality = None
        decision = execution.evaluate_execution(analysis, user_id='test-owner')
        assert decision['approved'] is False
        assert decision['order_placed'] is False

    @pytest.mark.parametrize('field,value', [('open_symbols', ('XAU_USD',)), ('aggregate_risk_pct', 1), ('daily_losses', [-300])])
    def test_actual_account_risk_blocks(self, monkeypatch, field, value):
        snapshot = _snapshot()
        snapshot[field] = value
        monkeypatch.setattr(practice_broker, 'snapshot', lambda symbol: snapshot)
        decision = execution.evaluate_execution(_analysis(), user_id='test-owner')
        assert decision['approved'] is False

    def test_same_request_cannot_submit_twice(self, monkeypatch):
        monkeypatch.setenv('AUTO_PRACTICE_ENABLED', '1')
        calls = []
        monkeypatch.setattr(practice_broker, 'submit', lambda *args: calls.append(args) or {
            'orderFillTransaction': {'id': '5', 'tradeOpened': {'tradeID': '6'}}, 'stopLossOrderTransaction': {}})
        request_id = uuid.uuid4().hex
        first = execution.execute_practice_order(_analysis(), True, user_id='test-owner', request_id=request_id)
        second = execution.execute_practice_order(_analysis(), True, user_id='test-owner', request_id=request_id)
        assert first == second
        assert len(calls) == 1

    def test_unknown_outcome_blocks_further_submissions(self, monkeypatch):
        monkeypatch.setenv('AUTO_PRACTICE_ENABLED', '1')
        calls = []
        def timeout(*args):
            calls.append(args)
            raise TimeoutError()
        monkeypatch.setattr(practice_broker, 'submit', timeout)
        first = execution.execute_practice_order(_analysis(), True, user_id='test-owner', request_id=uuid.uuid4().hex)
        assert first['status'] == 'NEEDS_REVIEW'
        with pytest.raises(ValueError, match='unresolved'):
            execution.execute_practice_order(_analysis(), True, user_id='test-owner', request_id=uuid.uuid4().hex)
        assert len(calls) == 1

    def test_wrong_owner_cannot_execute(self, monkeypatch):
        monkeypatch.setenv('AUTO_PRACTICE_ENABLED', '1')
        with pytest.raises(ValueError, match='owner'):
            execution.execute_practice_order(_analysis(), True, user_id='someone-else', request_id=uuid.uuid4().hex)

    def test_lockdown_blocks_execution(self, monkeypatch):
        from app import db
        monkeypatch.setattr(db, 'get_latest_analysis_results', lambda *args, **kwargs: {'psychological_guardrail': {'status': 'lockdown'}})
        decision = execution.evaluate_execution(_analysis(), user_id='test-owner')
        assert decision['approved'] is False
        assert 'guardrail' in decision['gateway_reasons'][0]

    def test_cached_analysis_must_match_current_strategy(self):
        analysis = _analysis()
        analysis.strategy_settings.adx_threshold = 40
        decision = execution.evaluate_execution(analysis, user_id='test-owner')
        assert decision['approved'] is False
        assert 'different or unknown Strategy' in decision['gateway_reasons'][0]

    def test_lower_strategy_risk_limit_is_respected(self, monkeypatch):
        from app import config_loader
        monkeypatch.setattr(config_loader, 'get_strategy_config', lambda config: {**SETTINGS, 'risk_per_trade_percent': 0.1})
        analysis = _analysis()
        analysis.strategy_settings.risk_per_trade_percent = 0.1
        decision = execution.evaluate_execution(analysis, user_id='test-owner')
        assert decision['approved'] is True
        assert decision['intent']['risk_amount'] <= 10

    def test_session_guard_is_rechecked_immediately_before_submission(self, monkeypatch):
        from app import practice_execution
        monkeypatch.setenv('AUTO_PRACTICE_ENABLED', 'true')
        calls = []
        monkeypatch.setattr(practice_broker, 'submit', lambda *args: calls.append(args))
        def session_ended():
            raise ValueError('Session ended')
        decision = practice_execution.execute(_analysis(), 'test-owner', True, uuid.uuid4().hex, before_submit=session_ended)
        assert decision['status'] == 'BLOCKED'
        assert calls == []

    def test_storage_failure_prevents_broker_submission(self, monkeypatch):
        monkeypatch.setenv('AUTO_PRACTICE_ENABLED', '1')
        submitted = []
        monkeypatch.setattr(practice_broker, 'submit', lambda *args: submitted.append(args))
        def unavailable(*args):
            raise RuntimeError('Storage offline')
        monkeypatch.setattr(automation_store, 'claim_attempt', unavailable)
        with pytest.raises(RuntimeError, match='Storage offline'):
            execution.execute_practice_order(_analysis(), True, user_id='test-owner', request_id=uuid.uuid4().hex)
        assert submitted == []
