"""
Trade Quality Analyzer — thin adapter delegating to domain.ai.trade_quality.

All scoring math lives in domain/; this module maps analyzer outputs onto
the domain inputs and wraps the result in the API model.
"""

from typing import Optional

from domain.ai.trade_quality import score_trade_quality as _score, TRADE_QUALITY_MODEL_VERSION

from ..models import TradeQuality


def analyze_trade_quality(
    direction: str,
    trade_worthy: bool,
    signal_score: int,
    adx: Optional[float],
    rsi: Optional[float],
    atr_regime: str,
    atr_percentile: float,
    regime: str,
    pullback_warning: bool = False,
    is_outperforming: bool = False,
    data_sufficient: bool = True,
    model_version: str = TRADE_QUALITY_MODEL_VERSION,
    momentum_direction: str = 'neutral',
) -> TradeQuality:
    """
    Assess candidate signal quality (SRS V0.2 AI-FR-03).

    Advisory only — annotates the signal; never creates, sizes or blocks
    orders. Deterministic for identical inputs.
    """
    assessment = _score(
        direction=direction,
        trade_worthy=trade_worthy,
        signal_score=signal_score,
        adx=float(adx) if adx is not None else 0.0,
        rsi=float(rsi) if rsi is not None else 50.0,
        atr_regime=atr_regime,
        atr_percentile=atr_percentile,
        regime=regime,
        pullback_warning=pullback_warning,
        is_outperforming=is_outperforming,
        data_sufficient=data_sufficient,
        model_version=model_version,
        momentum_direction=momentum_direction,
    )
    return TradeQuality(
        quality_score=assessment.quality_score,
        win_probability=assessment.win_probability,
        expected_r=assessment.expected_r,
        confidence=assessment.confidence.value,
        factors=assessment.factors,
        model_version=assessment.model_version,
    )
