"""
Regime Analyzer — thin adapter delegating to domain.ai.regime.

All classification math lives in domain/; this module only maps analyzer
outputs onto the domain inputs and wraps the result in the API model.
"""

from typing import Optional

from domain.ai.regime import classify_regime as _classify_regime

from ..models import MarketRegime


def analyze_market_regime(
    adx: Optional[float],
    direction: str,
    atr_regime: str,
    atr_percentile: float,
    data_sufficient: bool = True,
) -> MarketRegime:
    """
    Classify the market regime for an instrument (SRS V0.2 AI-FR-02).

    Args:
        adx:             ADX trend-strength value from StrengthAnalysis.
        direction:       Directional bias — "bullish" | "bearish" | "neutral".
        atr_regime:      Volatility regime — "LOW" | "NORMAL" | "ELEVATED" | "EXTREME".
        atr_percentile:  ATR percentile rank (0–100).
        data_sufficient: False when inputs are missing/degenerate.

    Returns:
        MarketRegime — deterministic for identical inputs.
    """
    assessment = _classify_regime(
        adx=adx,
        direction=direction,
        atr_regime=atr_regime,
        atr_percentile=atr_percentile,
        data_sufficient=data_sufficient,
    )
    return MarketRegime(
        regime=assessment.regime.value,
        confidence=assessment.confidence,
        label=assessment.regime.value.replace("_", " ").title(),
        reasons=assessment.reasons,
        model_version=assessment.model_version,
    )
