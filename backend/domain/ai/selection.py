"""
Strategy Selection Engine — pure domain logic (SRS V0.2 AI-FR-07).

Selects the most suitable strategy MODE for an instrument from its market
regime, accumulated profile, and drift status. The output is advisory:
it recommends, the user/system decides — AI never switches modes or
touches orders autonomously.

Modes: long_term | short_term | intraday | stand_aside

No pandas, no I/O. Deterministic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from ..constants import (
    SEL_MIN_PROFILE_SAMPLES,
    SEL_DRIFT_PENALTY,
    SEL_PROFILE_AGREEMENT_BONUS,
)


SELECTION_MODEL_VERSION = "selection-rules-v1"


class SelectionAction(str, Enum):
    TRADE = "TRADE"            # regime supports the recommended mode
    CAUTION = "CAUTION"        # tradeable but with reservations
    STAND_ASIDE = "STAND_ASIDE"  # do not initiate new positions


@dataclass
class StrategySelection:
    recommended_mode: str           # long_term | short_term | intraday | stand_aside
    action: SelectionAction
    confidence: float               # 0.0–1.0
    reasons: list = field(default_factory=list)
    model_version: str = SELECTION_MODEL_VERSION


def select_strategy(
    regime: str,
    regime_confidence: float,
    profile_preferred_regime: Optional[str] = None,
    profile_sample_count: int = 0,
    drift_status: str = "INSUFFICIENT_DATA",
) -> StrategySelection:
    """
    Recommend a strategy mode for one instrument.

    Args:
        regime: MarketRegime.regime value
        regime_confidence: classifier confidence 0–1
        profile_preferred_regime: dominant regime from instrument profile
        profile_sample_count: accumulated profile samples
        drift_status: OK | WARNING | DRIFT | INSUFFICIENT_DATA
    """
    regime = (regime or "UNKNOWN").upper()
    reasons: list[str] = []

    # ── Hard gates first ──────────────────────────────────────────────
    if regime == "ABNORMAL":
        return StrategySelection(
            recommended_mode="stand_aside",
            action=SelectionAction.STAND_ASIDE,
            confidence=0.9,
            reasons=["Abnormal market conditions — no reliable regime to trade"],
        )

    if drift_status == "DRIFT":
        return StrategySelection(
            recommended_mode="stand_aside",
            action=SelectionAction.STAND_ASIDE,
            confidence=0.85,
            reasons=["Significant drift detected vs instrument baseline — stand aside pending review"],
        )

    # ── Regime → mode mapping ─────────────────────────────────────────
    mode_map = {
        "TRENDING_BULL": "long_term",
        "TRENDING_BEAR": "long_term",
        "RANGING": "short_term",
        "ELEVATED_VOL": "intraday",
        "UNKNOWN": "short_term",
    }
    base_mode = mode_map.get(regime, "short_term")
    base_reason = {
        "TRENDING_BULL": "Trending regime favours patient trend-following on higher timeframes",
        "TRENDING_BEAR": "Trending regime favours patient trend-following on higher timeframes",
        "RANGING": "Ranging regime favours shorter-horizon mean-reversion entries",
        "ELEVATED_VOL": "Elevated volatility favours fast intraday management",
        "UNKNOWN": "Regime unclear — default to shorter-horizon mode",
    }.get(regime, "")
    if base_reason:
        reasons.append(base_reason)

    # ── Confidence ────────────────────────────────────────────────────
    confidence = max(0.3, min(1.0, float(regime_confidence or 0.5)))

    # Profile agreement bonus / penalty
    if profile_sample_count >= SEL_MIN_PROFILE_SAMPLES and profile_preferred_regime:
        if profile_preferred_regime == regime:
            confidence = min(1.0, confidence + SEL_PROFILE_AGREEMENT_BONUS)
            reasons.append(f"Profile agrees: {profile_sample_count} samples favour {regime.replace('_', ' ')}")
        else:
            confidence = max(0.3, confidence - SEL_PROFILE_AGREEMENT_BONUS)
            reasons.append(f"Profile prefers {profile_preferred_regime.replace('_', ' ')} over current {regime.replace('_', ' ')}")
    elif profile_sample_count > 0:
        reasons.append(f"Limited profile history ({profile_sample_count} samples)")

    # Drift warning penalty
    action = SelectionAction.TRADE
    if drift_status == "WARNING":
        confidence = max(0.3, confidence - SEL_DRIFT_PENALTY)
        action = SelectionAction.CAUTION
        reasons.append("Minor drift warning — reduce size expectations")

    if regime == "ELEVATED_VOL":
        action = SelectionAction.CAUTION
        reasons.append("Elevated volatility — caution on new entries")

    if regime == "UNKNOWN":
        action = SelectionAction.CAUTION

    return StrategySelection(
        recommended_mode=base_mode,
        action=action,
        confidence=round(confidence, 3),
        reasons=reasons,
    )
