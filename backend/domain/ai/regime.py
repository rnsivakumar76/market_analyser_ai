"""
Market Regime Classification — pure domain logic (SRS V0.2, AI-FR-02).

Rule-based baseline classifier. Machine-learned challengers must beat this
baseline out-of-sample before adoption (ADR-07). No pandas, no I/O.

Regimes:
  TRENDING_BULL / TRENDING_BEAR — directional trend with adequate ADX
  RANGING                      — weak trend, mean-reversion conditions
  ELEVATED_VOL                 — extreme volatility; suppress new entries
  ABNORMAL                     — abnormal volatility or unusable inputs
  UNKNOWN                      — insufficient data to classify
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from ..constants import (
    REGIME_ADX_TRENDING,
    REGIME_ADX_RANGING,
    REGIME_VOLATILITY_BLOCKING,
)


class Regime(str, Enum):
    TRENDING_BULL = "TRENDING_BULL"
    TRENDING_BEAR = "TRENDING_BEAR"
    RANGING = "RANGING"
    ELEVATED_VOL = "ELEVATED_VOL"
    ABNORMAL = "ABNORMAL"
    UNKNOWN = "UNKNOWN"


REGIME_MODEL_VERSION = "regime-rules-v1"


@dataclass
class RegimeAssessment:
    """Result of regime classification for one instrument snapshot."""
    regime: Regime
    confidence: float          # 0.0–1.0
    reasons: list[str] = field(default_factory=list)
    model_version: str = REGIME_MODEL_VERSION


def classify_regime(
    adx: Optional[float],
    direction: str,
    atr_regime: str,
    atr_percentile: float,
    plus_di: Optional[float] = None,
    minus_di: Optional[float] = None,
    data_sufficient: bool = True,
) -> RegimeAssessment:
    """
    Classify the current market regime from indicator primitives.

    Args:
        adx:               Average Directional Index (trend strength, 0–100).
        direction:         Directional bias label — "bullish" | "bearish" | "neutral".
        atr_regime:        Volatility regime label — "LOW" | "NORMAL" |
                           "ELEVATED" | "EXTREME" (from volatility analyzer).
        atr_percentile:    ATR percentile rank (0–100) over lookback.
        plus_di:           +DI value when available (optional refinement).
        minus_di:          -DI value when available.
        data_sufficient:   False when required inputs are missing/degenerate.

    Returns:
        RegimeAssessment — deterministic for identical inputs.
    """
    reasons: list[str] = []

    if not data_sufficient or adx is None:
        return RegimeAssessment(
            regime=Regime.UNKNOWN,
            confidence=0.0,
            reasons=["Insufficient indicator data for regime classification"],
        )

    # Volatility gate first: extreme volatility dominates directional labels.
    if atr_regime in REGIME_VOLATILITY_BLOCKING:
        reasons.append(f"ATR regime {atr_regime} (percentile {atr_percentile:.0f}) — abnormal volatility")
        return RegimeAssessment(regime=Regime.ABNORMAL, confidence=0.9, reasons=reasons)

    if atr_regime == "ELEVATED":
        reasons.append(f"ATR regime ELEVATED (percentile {atr_percentile:.0f})")
        return RegimeAssessment(regime=Regime.ELEVATED_VOL, confidence=0.8, reasons=reasons)

    # Directional evidence: prefer DI spread when present, else the bias label.
    di_dir: Optional[str] = None
    if plus_di is not None and minus_di is not None:
        if plus_di > minus_di:
            di_dir = "bullish"
        elif minus_di > plus_di:
            di_dir = "bearish"

    effective_dir = di_dir or direction

    if adx >= REGIME_ADX_TRENDING and effective_dir in ("bullish", "bearish"):
        regime = Regime.TRENDING_BULL if effective_dir == "bullish" else Regime.TRENDING_BEAR
        # Confidence grows with ADX and agreement between DI and bias label.
        conf = min(0.95, 0.55 + (adx - REGIME_ADX_TRENDING) / 100.0)
        if di_dir and di_dir == direction:
            conf = min(0.95, conf + 0.1)
        reasons.append(f"ADX {adx:.1f} >= {REGIME_ADX_TRENDING} with {effective_dir} direction")
        if di_dir:
            reasons.append(f"DI spread confirms {di_dir} (+DI {plus_di:.1f} / -DI {minus_di:.1f})")
        return RegimeAssessment(regime=regime, confidence=round(conf, 3), reasons=reasons)

    if adx < REGIME_ADX_RANGING or effective_dir == "neutral":
        reasons.append(
            f"ADX {adx:.1f} < {REGIME_ADX_RANGING}" if adx < REGIME_ADX_RANGING
            else "No directional bias"
        )
        conf = 0.6 + (1.0 - min(adx, REGIME_ADX_RANGING) / REGIME_ADX_RANGING) * 0.2
        return RegimeAssessment(regime=Regime.RANGING, confidence=round(min(conf, 0.85), 3), reasons=reasons)

    # Developing trend zone: directional bias exists but ADX is moderate.
    regime = Regime.TRENDING_BULL if effective_dir == "bullish" else Regime.TRENDING_BEAR
    reasons.append(f"ADX {adx:.1f} in developing range [{REGIME_ADX_RANGING}, {REGIME_ADX_TRENDING})")
    return RegimeAssessment(regime=regime, confidence=0.55, reasons=reasons)
