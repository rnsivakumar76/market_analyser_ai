"""
Drift Detection — pure domain logic (SRS V0.2 AI-FR-11).

Compares the recent observation window of an instrument profile against
its long-run baseline and flags distribution shift or performance
deterioration. Drift triggers investigation/suspension downstream —
it never auto-adjusts parameters to recover losses.

No pandas, no I/O. Deterministic for identical profile state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from ..constants import (
    DRIFT_MIN_RECENT,
    DRIFT_REGIME_SHARE_DELTA,
    DRIFT_QUALITY_DROP,
    DRIFT_WORTHY_DROP,
)


class DriftStatus(str, Enum):
    OK = "OK"
    WARNING = "WARNING"
    DRIFT = "DRIFT"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


DRIFT_MODEL_VERSION = "drift-rules-v1"


@dataclass
class DriftAssessment:
    status: DriftStatus
    severity: str                    # "none" | "low" | "medium" | "high"
    signals: list[str] = field(default_factory=list)
    recent_samples: int = 0
    model_version: str = DRIFT_MODEL_VERSION


def assess_drift(
    regime_counts: dict,
    sample_count: int,
    quality_score_sum: float,
    quality_scored_count: int,
    trade_worthy_count: int,
    recent_observations: list,
) -> DriftAssessment:
    """
    Assess drift for one instrument profile.

    Args mirror ProfileSnapshot fields. recent_observations entries are
    [regime_key, quality_or_None, trade_worthy].

    Returns DriftAssessment — deterministic.
    """
    recent = [o for o in (recent_observations or []) if isinstance(o, (list, tuple)) and len(o) >= 3]
    n = len(recent)

    if n < DRIFT_MIN_RECENT or sample_count <= n:
        return DriftAssessment(
            status=DriftStatus.INSUFFICIENT_DATA,
            severity="none",
            signals=[f"Need >= {DRIFT_MIN_RECENT} recent samples beyond baseline to assess drift"],
            recent_samples=n,
        )

    signals: list[str] = []

    # ── Regime distribution shift ─────────────────────────────────────
    total = max(sample_count, 1)
    recent_regime_counts: dict = {}
    for o in recent:
        recent_regime_counts[o[0]] = recent_regime_counts.get(o[0], 0) + 1

    all_keys = set(regime_counts.keys()) | set(recent_regime_counts.keys())
    for k in all_keys:
        overall_share = (regime_counts.get(k, 0)) / total
        recent_share = recent_regime_counts.get(k, 0) / n
        delta = abs(recent_share - overall_share)
        if delta >= DRIFT_REGIME_SHARE_DELTA:
            direction = "increase" if recent_share > overall_share else "decrease"
            signals.append(
                f"Regime {k} {direction}d: {overall_share:.0%} → {recent_share:.0%} of observations"
            )

    # ── Quality deterioration ─────────────────────────────────────────
    recent_qualities = [float(o[1]) for o in recent if o[1] is not None]
    if len(recent_qualities) >= DRIFT_MIN_RECENT and quality_scored_count > len(recent_qualities):
        overall_avg = quality_score_sum / quality_scored_count
        recent_avg = sum(recent_qualities) / len(recent_qualities)
        if overall_avg - recent_avg >= DRIFT_QUALITY_DROP:
            signals.append(
                f"Avg trade quality declined {overall_avg - recent_avg:.1f} pts ({overall_avg:.1f} → {recent_avg:.1f})"
            )

    # ── Trade-worthy rate deterioration ───────────────────────────────
    recent_worthy = sum(1 for o in recent if o[2]) / n
    overall_worthy = trade_worthy_count / total
    if overall_worthy - recent_worthy >= DRIFT_WORTHY_DROP:
        signals.append(
            f"Trade-worthy rate declined {overall_worthy - recent_worthy:.0%} ({overall_worthy:.0%} → {recent_worthy:.0%})"
        )

    if not signals:
        return DriftAssessment(
            status=DriftStatus.OK,
            severity="none",
            signals=["No significant drift detected"],
            recent_samples=n,
        )

    # Severity: number of independent drift signals
    severity = "high" if len(signals) >= 3 else ("medium" if len(signals) == 2 else "low")
    status = DriftStatus.DRIFT if severity in ("medium", "high") else DriftStatus.WARNING
    return DriftAssessment(
        status=status,
        severity=severity,
        signals=signals,
        recent_samples=n,
    )
