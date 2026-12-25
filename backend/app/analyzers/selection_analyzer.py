"""
Strategy Selection Analyzer — thin adapter over domain.ai.selection.
No math here; all logic lives in the domain layer.
"""

from typing import Optional

from domain.ai.selection import select_strategy, StrategySelection


def analyze_strategy_selection(
    regime: str,
    regime_confidence: float,
    profile_preferred_regime: Optional[str] = None,
    profile_sample_count: int = 0,
    drift_status: str = "INSUFFICIENT_DATA",
) -> StrategySelection:
    return select_strategy(
        regime=regime,
        regime_confidence=regime_confidence,
        profile_preferred_regime=profile_preferred_regime,
        profile_sample_count=profile_sample_count,
        drift_status=drift_status,
    )
