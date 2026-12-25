"""
Instrument Intelligence Profile — pure domain logic (SRS V0.2 AI-FR-01).

Merges per-snapshot observations (regime + trade quality + signal outcome)
into a running profile per instrument. Deterministic, no I/O.

The profile answers: "what has this instrument been doing, and how have
our assessments performed on it?" — evidence accumulation, not prediction.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..constants import PROFILE_WINDOW_SIZE

PROFILE_MODEL_VERSION = "profile-rules-v1"

# Regimes we track explicitly; everything else folds into "OTHER".
_TRACKED_REGIMES = (
    "TRENDING_BULL", "TRENDING_BEAR", "RANGING", "ELEVATED_VOL", "ABNORMAL", "UNKNOWN",
)


@dataclass
class ProfileSnapshot:
    """One observation merged into the profile."""
    regime_counts: dict = field(default_factory=lambda: {r: 0 for r in _TRACKED_REGIMES})
    sample_count: int = 0
    trade_worthy_count: int = 0
    quality_score_sum: float = 0.0
    quality_scored_count: int = 0
    directional_count: int = 0
    first_seen: Optional[str] = None
    last_seen: Optional[str] = None
    model_version: str = PROFILE_MODEL_VERSION
    # Rolling window of recent observations: [regime_key, quality_or_None, trade_worthy]
    recent_observations: list = field(default_factory=list)

    # Derived (computed on read, not stored)
    @property
    def avg_quality_score(self) -> Optional[float]:
        if self.quality_scored_count == 0:
            return None
        return round(self.quality_score_sum / self.quality_scored_count, 1)

    @property
    def preferred_regime(self) -> Optional[str]:
        """Most frequently observed regime; None until we have samples."""
        if self.sample_count == 0:
            return None
        return max(self.regime_counts.items(), key=lambda kv: kv[1])[0]

    @property
    def trade_worthy_rate(self) -> Optional[float]:
        if self.sample_count == 0:
            return None
        return round(self.trade_worthy_count / self.sample_count, 3)


def empty_profile() -> ProfileSnapshot:
    return ProfileSnapshot()


def merge_snapshot(
    profile: ProfileSnapshot,
    regime: str,
    trade_worthy: bool,
    quality_score: Optional[int],
    directional: bool,
    timestamp: str,
) -> ProfileSnapshot:
    """
    Merge one observation into the profile. Pure function — returns a new
    ProfileSnapshot; caller persists it.

    Args:
        profile:        Existing profile (or empty_profile()).
        regime:         Regime label from domain.ai.regime.
        trade_worthy:   Whether the composite signal was trade-worthy.
        quality_score:  Trade quality 0–100, or None when not assessed.
        directional:    Whether the signal had a bullish/bearish direction.
        timestamp:      ISO-8601 UTC observation time.
    """
    counts = dict(profile.regime_counts)
    key = regime if regime in counts else "UNKNOWN"
    counts[key] = counts.get(key, 0) + 1

    recent = list(profile.recent_observations)
    recent.append([key, quality_score, bool(trade_worthy)])
    if len(recent) > PROFILE_WINDOW_SIZE:
        recent = recent[-PROFILE_WINDOW_SIZE:]

    return ProfileSnapshot(
        regime_counts=counts,
        sample_count=profile.sample_count + 1,
        trade_worthy_count=profile.trade_worthy_count + (1 if trade_worthy else 0),
        quality_score_sum=profile.quality_score_sum + (float(quality_score) if quality_score is not None else 0.0),
        quality_scored_count=profile.quality_scored_count + (1 if quality_score is not None else 0),
        directional_count=profile.directional_count + (1 if directional else 0),
        first_seen=profile.first_seen or timestamp,
        last_seen=timestamp,
        model_version=profile.model_version,
        recent_observations=recent,
    )
