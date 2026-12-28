"""
Unit tests for domain/ai/trade_quality.py — trade quality scorer (AI-FR-03).

Pure domain logic: deterministic outputs, score bounds, probability/EV
sanity, INSUFFICIENT_CONFIDENCE on bad inputs.
"""

import pytest

from domain.ai.trade_quality import score_trade_quality, ConfidenceLevel, TRADE_QUALITY_MODEL_VERSION

BASE = dict(
    direction="bullish",
    trade_worthy=True,
    signal_score=60,
    adx=35.0,
    rsi=55.0,
    atr_regime="NORMAL",
    atr_percentile=50.0,
    regime="TRENDING_BULL",
)


class TestTradeQuality:

    def test_momentum_version_counts_atr_once_and_has_no_gate_bonus(self):
        from domain.constants import INTRADAY_MOMENTUM_VERSION
        inputs={**BASE, 'regime':'ELEVATED_VOL', 'atr_regime':'ELEVATED', 'atr_percentile':75,
                'momentum_direction':'bullish', 'model_version':INTRADAY_MOMENTUM_VERSION}
        result=score_trade_quality(**inputs)
        assert result.model_version == INTRADAY_MOMENTUM_VERSION
        assert result.quality_score == 70
        assert result.quality_score == score_trade_quality(**{**inputs,'trade_worthy':False}).quality_score
        assert sum('Elevated ATR' in factor for factor in result.factors) == 1
        assert not any('Elevated volatility regime' in factor for factor in result.factors)
        assert result.win_probability is None and result.expected_r is None

    def test_momentum_abnormal_and_unknown_inputs_still_withhold(self):
        from domain.constants import INTRADAY_MOMENTUM_VERSION
        for regime in ('UNKNOWN','ABNORMAL'):
            result=score_trade_quality(**{**BASE,'regime':regime,'model_version':INTRADAY_MOMENTUM_VERSION})
            assert result.confidence == ConfidenceLevel.INSUFFICIENT
            assert result.quality_score == 0
            assert result.model_version == INTRADAY_MOMENTUM_VERSION

    def test_unsupported_quality_version_is_rejected(self):
        with pytest.raises(ValueError,match='Unsupported'):
            score_trade_quality(**BASE,model_version='future')

    def test_aligned_trend_scores_high(self):
        r = score_trade_quality(**BASE)
        assert r.quality_score > 70
        assert r.confidence == ConfidenceLevel.HIGH
        assert r.win_probability is not None and 0.35 <= r.win_probability <= 0.70
        assert r.expected_r is not None

    def test_misaligned_regime_penalised(self):
        r = score_trade_quality(**{**BASE, "regime": "TRENDING_BEAR"})
        aligned = score_trade_quality(**BASE)
        assert r.quality_score < aligned.quality_score

    def test_ranging_regime_penalises_directional(self):
        r = score_trade_quality(**{**BASE, "regime": "RANGING"})
        assert r.quality_score < score_trade_quality(**BASE).quality_score

    def test_elevated_vol_regime_penalised_and_low_confidence(self):
        r = score_trade_quality(**{**BASE, "regime": "ELEVATED_VOL"})
        assert r.confidence == ConfidenceLevel.LOW

    def test_abnormal_regime_insufficient(self):
        r = score_trade_quality(**{**BASE, "regime": "ABNORMAL"})
        assert r.confidence == ConfidenceLevel.INSUFFICIENT
        assert r.win_probability is None and r.expected_r is None

    def test_insufficient_data_withheld(self):
        r = score_trade_quality(**{**BASE, "data_sufficient": False})
        assert r.confidence == ConfidenceLevel.INSUFFICIENT
        assert r.quality_score == 0

    def test_neutral_direction_no_probability(self):
        r = score_trade_quality(**{**BASE, "direction": "neutral", "trade_worthy": False})
        assert r.win_probability is None
        assert r.expected_r is None

    def test_overbought_long_penalised(self):
        r = score_trade_quality(**{**BASE, "rsi": 80.0})
        calm = score_trade_quality(**BASE)
        assert r.quality_score < calm.quality_score

    def test_pullback_warning_penalised(self):
        r = score_trade_quality(**{**BASE, "pullback_warning": True})
        assert r.quality_score < score_trade_quality(**BASE).quality_score

    def test_outperformance_bonus(self):
        r = score_trade_quality(**{**BASE, "is_outperforming": True})
        assert r.quality_score > score_trade_quality(**BASE).quality_score

    def test_score_bounds(self):
        worst = score_trade_quality(**{**BASE, "direction": "bearish", "regime": "TRENDING_BULL",
                                        "adx": 10.0, "rsi": 80.0, "atr_regime": "EXTREME",
                                        "atr_percentile": 95.0, "pullback_warning": True})
        best = score_trade_quality(**{**BASE, "adx": 60.0, "atr_regime": "LOW",
                                       "atr_percentile": 10.0, "is_outperforming": True})
        assert 0 <= worst.quality_score <= 100
        assert 0 <= best.quality_score <= 100

    def test_deterministic(self):
        assert score_trade_quality(**BASE) == score_trade_quality(**BASE)

    def test_model_version(self):
        assert score_trade_quality(**BASE).model_version == TRADE_QUALITY_MODEL_VERSION

    def test_expected_r_formula(self):
        r = score_trade_quality(**BASE)
        p = r.win_probability
        ev = round(p * 1.5 - (1 - p) * 1.0 - 0.1, 3)
        assert r.expected_r == ev
