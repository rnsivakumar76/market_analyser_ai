"""
Unit tests for domain/ai/regime.py — market regime classifier (AI-FR-02).

Pure domain logic: deterministic outputs for identical inputs, boundary
conditions at ADX thresholds and volatility regimes.
"""

import pytest

from domain.ai.regime import classify_regime, Regime, REGIME_MODEL_VERSION


class TestRegimeClassification:

    def test_strong_uptrend_is_trending_bull(self):
        r = classify_regime(adx=42.0, direction="bullish", atr_regime="NORMAL", atr_percentile=50.0)
        assert r.regime == Regime.TRENDING_BULL
        assert r.confidence > 0.6
        assert r.model_version == REGIME_MODEL_VERSION

    def test_strong_downtrend_is_trending_bear(self):
        r = classify_regime(adx=38.0, direction="bearish", atr_regime="NORMAL", atr_percentile=55.0)
        assert r.regime == Regime.TRENDING_BEAR

    def test_low_adx_is_ranging(self):
        r = classify_regime(adx=14.0, direction="neutral", atr_regime="NORMAL", atr_percentile=45.0)
        assert r.regime == Regime.RANGING

    def test_neutral_direction_is_ranging_even_with_moderate_adx(self):
        r = classify_regime(adx=25.0, direction="neutral", atr_regime="NORMAL", atr_percentile=50.0)
        assert r.regime == Regime.RANGING

    def test_elevated_volatility_regime(self):
        r = classify_regime(adx=35.0, direction="bullish", atr_regime="ELEVATED", atr_percentile=70.0)
        assert r.regime == Regime.ELEVATED_VOL

    def test_extreme_volatility_is_abnormal(self):
        r = classify_regime(adx=10.0, direction="neutral", atr_regime="EXTREME", atr_percentile=95.0)
        assert r.regime == Regime.ABNORMAL

    def test_developing_trend_zone(self):
        # ADX between RANGING(20) and TRENDING(30) with directional bias
        r = classify_regime(adx=25.0, direction="bullish", atr_regime="NORMAL", atr_percentile=50.0)
        assert r.regime == Regime.TRENDING_BULL
        assert r.confidence < 0.6

    def test_di_spread_overrides_neutral_bias(self):
        r = classify_regime(
            adx=35.0, direction="neutral", atr_regime="NORMAL", atr_percentile=50.0,
            plus_di=30.0, minus_di=10.0,
        )
        assert r.regime == Regime.TRENDING_BULL

    def test_di_conflict_lowers_direction_trust(self):
        # DI says bearish while bias says bullish — DI wins for direction
        r = classify_regime(
            adx=40.0, direction="bullish", atr_regime="NORMAL", atr_percentile=50.0,
            plus_di=10.0, minus_di=30.0,
        )
        assert r.regime == Regime.TRENDING_BEAR

    def test_insufficient_data_returns_unknown(self):
        r = classify_regime(adx=None, direction="bullish", atr_regime="NORMAL",
                            atr_percentile=50.0, data_sufficient=False)
        assert r.regime == Regime.UNKNOWN
        assert r.confidence == 0.0

    def test_deterministic(self):
        args = dict(adx=33.0, direction="bullish", atr_regime="NORMAL", atr_percentile=60.0)
        assert classify_regime(**args) == classify_regime(**args)

    def test_confidence_bounds(self):
        for adx in (0.0, 15.0, 25.0, 35.0, 60.0, 100.0):
            r = classify_regime(adx=adx, direction="bullish", atr_regime="NORMAL", atr_percentile=50.0)
            assert 0.0 <= r.confidence <= 1.0

    def test_reasons_nonempty(self):
        r = classify_regime(adx=35.0, direction="bullish", atr_regime="NORMAL", atr_percentile=50.0)
        assert len(r.reasons) > 0
