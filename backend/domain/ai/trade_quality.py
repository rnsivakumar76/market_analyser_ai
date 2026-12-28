"""
Trade Quality Assessment — pure domain logic (SRS V0.2 AI-FR-03).

Rule-based baseline scorer. Given the features available at decision time,
it estimates trade quality as a 0–100 score mapped to a conservative
win-probability band and expected net R. ML challengers must beat this
baseline out-of-sample before adoption. No pandas, no I/O.

The assessment is advisory: it annotates a candidate, it never creates,
sizes, or blocks orders.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from ..constants import (
    REGIME_ADX_TRENDING,
    REGIME_ADX_RANGING,
    TQ_BASE_SCORE,
    TQ_REGIME_ALIGNED_BONUS,
    TQ_REGIME_MISALIGNED_PENALTY,
    TQ_REGIME_RANGING_PENALTY,
    TQ_REGIME_VOL_PENALTY,
    TQ_ADX_STRONG_BONUS,
    TQ_ADX_WEAK_PENALTY,
    TQ_RSI_EXTREME_PENALTY,
    TQ_ATR_LOW_BONUS,
    TQ_ATR_ELEVATED_PENALTY,
    TQ_ATR_EXTREME_PENALTY,
    TQ_WORTHY_BONUS,
    TQ_PULLBACK_WARNING_PENALTY,
    TQ_OUTPERFORM_BONUS,
    TQ_PROB_BASE,
    TQ_PROB_RANGE,
    TQ_AVG_WIN_R,
    TQ_COST_R,
    INTRADAY_MOMENTUM_VERSION,
)


class ConfidenceLevel(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INSUFFICIENT = "INSUFFICIENT"


TRADE_QUALITY_MODEL_VERSION = "trade-quality-rules-v1"

# Regime → implied directional bias for alignment checks.
_REGIME_DIRECTION = {
    "TRENDING_BULL": "bullish",
    "TRENDING_BEAR": "bearish",
}


@dataclass
class TradeQualityAssessment:
    """Advisory quality assessment for one candidate signal."""
    quality_score: int                 # 0–100
    win_probability: Optional[float]   # None when not directional/actionable
    expected_r: Optional[float]        # None when not directional/actionable
    confidence: ConfidenceLevel
    factors: list[str] = field(default_factory=list)
    model_version: str = TRADE_QUALITY_MODEL_VERSION


def score_trade_quality(
    direction: str,
    trade_worthy: bool,
    signal_score: int,
    adx: float,
    rsi: float,
    atr_regime: str,
    atr_percentile: float,
    regime: str,
    pullback_warning: bool = False,
    is_outperforming: bool = False,
    data_sufficient: bool = True,
    model_version: str = TRADE_QUALITY_MODEL_VERSION,
    momentum_direction: str = 'neutral',
) -> TradeQualityAssessment:
    """
    Score a candidate signal's quality from decision-time features.

    Args:
        direction:         Signal direction — "bullish" | "bearish" | "neutral".
        trade_worthy:      Whether the composite signal passed hard filters.
        signal_score:      Composite signal score (-100..+100).
        adx:               ADX trend strength (0–100).
        rsi:               RSI value (0–100).
        atr_regime:        "LOW" | "NORMAL" | "ELEVATED" | "EXTREME".
        atr_percentile:    ATR percentile rank (0–100).
        regime:            Market regime label from domain.ai.regime.
        pullback_warning:  Pullback-warning flag active.
        is_outperforming:  Instrument outperforming its benchmark.
        data_sufficient:   False when required inputs are missing.

    Returns:
        TradeQualityAssessment — deterministic for identical inputs.
    """
    if model_version not in (TRADE_QUALITY_MODEL_VERSION, INTRADAY_MOMENTUM_VERSION):
        raise ValueError('Unsupported quality model version')
    factors: list[str] = []
    if model_version == INTRADAY_MOMENTUM_VERSION and regime not in ('UNKNOWN', 'ABNORMAL'):
        from .regime import classify_regime
        regime = classify_regime(adx=adx, direction=momentum_direction, atr_regime='NORMAL',
                                 atr_percentile=atr_percentile, data_sufficient=data_sufficient).regime.value
        factors.append('Momentum v1: directional regime assessed separately; ATR volatility counted once')

    if not data_sufficient or regime in ("UNKNOWN", "ABNORMAL"):
        return TradeQualityAssessment(
            quality_score=0,
            win_probability=None,
            expected_r=None,
            confidence=ConfidenceLevel.INSUFFICIENT,
            factors=["Insufficient data or abnormal regime — confidence withheld"],
            model_version=model_version,
        )

    score = TQ_BASE_SCORE
    directional = direction in ("bullish", "bearish")

    # ── Regime alignment ──────────────────────────────────────────────
    regime_dir = _REGIME_DIRECTION.get(regime)
    if regime == "RANGING":
        if directional:
            score -= TQ_REGIME_RANGING_PENALTY
            factors.append(f"Ranging regime penalises directional entries (-{TQ_REGIME_RANGING_PENALTY})")
    elif regime == "ELEVATED_VOL":
        score -= TQ_REGIME_VOL_PENALTY
        factors.append(f"Elevated volatility regime (-{TQ_REGIME_VOL_PENALTY})")
    elif regime_dir and directional:
        if regime_dir == direction:
            score += TQ_REGIME_ALIGNED_BONUS
            factors.append(f"Regime {regime} aligned with {direction} signal (+{TQ_REGIME_ALIGNED_BONUS})")
        else:
            score -= TQ_REGIME_MISALIGNED_PENALTY
            factors.append(f"Regime {regime} opposes {direction} signal (-{TQ_REGIME_MISALIGNED_PENALTY})")

    # ── Trend strength (ADX) ──────────────────────────────────────────
    if adx >= REGIME_ADX_TRENDING:
        score += TQ_ADX_STRONG_BONUS
        factors.append(f"Strong trend (ADX {adx:.1f}) (+{TQ_ADX_STRONG_BONUS})")
    elif adx < REGIME_ADX_RANGING:
        score -= TQ_ADX_WEAK_PENALTY
        factors.append(f"Weak trend (ADX {adx:.1f}) (-{TQ_ADX_WEAK_PENALTY})")

    # ── RSI extremes vs direction ─────────────────────────────────────
    if directional:
        if direction == "bullish" and rsi >= 75:
            score -= TQ_RSI_EXTREME_PENALTY
            factors.append(f"RSI {rsi:.0f} overbought for longs (-{TQ_RSI_EXTREME_PENALTY})")
        elif direction == "bearish" and rsi <= 25:
            score -= TQ_RSI_EXTREME_PENALTY
            factors.append(f"RSI {rsi:.0f} oversold for shorts (-{TQ_RSI_EXTREME_PENALTY})")

    # ── Volatility regime ─────────────────────────────────────────────
    if atr_regime == "LOW":
        score += TQ_ATR_LOW_BONUS
        factors.append(f"Compressed volatility — tighter stops (+{TQ_ATR_LOW_BONUS})")
    elif atr_regime == "ELEVATED":
        score -= TQ_ATR_ELEVATED_PENALTY
        factors.append(f"Elevated ATR regime {atr_percentile:.0f}pct (-{TQ_ATR_ELEVATED_PENALTY})")
    elif atr_regime == "EXTREME":
        score -= TQ_ATR_EXTREME_PENALTY
        factors.append(f"Extreme ATR regime {atr_percentile:.0f}pct (-{TQ_ATR_EXTREME_PENALTY})")

    # ── Composite signal context ──────────────────────────────────────
    if trade_worthy and model_version == TRADE_QUALITY_MODEL_VERSION:
        score += TQ_WORTHY_BONUS
        factors.append(f"Composite signal trade-worthy (+{TQ_WORTHY_BONUS})")
    if pullback_warning:
        score -= TQ_PULLBACK_WARNING_PENALTY
        factors.append(f"Pullback warning active (-{TQ_PULLBACK_WARNING_PENALTY})")
    if is_outperforming:
        score += TQ_OUTPERFORM_BONUS
        factors.append(f"Outperforming benchmark (+{TQ_OUTPERFORM_BONUS})")

    quality = max(0, min(100, score))

    # ── Probability & expectancy (only for directional candidates) ───
    win_prob: Optional[float] = None
    expected_r: Optional[float] = None
    if directional and model_version == TRADE_QUALITY_MODEL_VERSION:
        win_prob = round(TQ_PROB_BASE + (quality / 100.0) * TQ_PROB_RANGE, 3)
        expected_r = round(win_prob * TQ_AVG_WIN_R - (1.0 - win_prob) * 1.0 - TQ_COST_R, 3)

    # ── Confidence ────────────────────────────────────────────────────
    if regime == "ELEVATED_VOL" or quality < 40:
        confidence = ConfidenceLevel.LOW
    elif quality >= 70:
        confidence = ConfidenceLevel.HIGH
    else:
        confidence = ConfidenceLevel.MEDIUM

    return TradeQualityAssessment(
        quality_score=quality,
        win_probability=win_prob,
        expected_r=expected_r,
        confidence=confidence,
        factors=factors,
        model_version=model_version,
    )
