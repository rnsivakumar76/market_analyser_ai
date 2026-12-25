"""
Champion–Challenger evaluation — pure domain logic (SRS V0.2 AI-FR-08/09).

A challenger is an alternative strategy-parameter set evaluated in SHADOW
mode against the same market inputs as the champion. It never produces
orders — it only records whether it would have agreed with the champion.

No pandas, no I/O. Deterministic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


CHALLENGER_MODEL_VERSION = "challenger-rules-v1"

# StrategySettings fields a challenger is allowed to override.
ALLOWED_OVERRIDE_FIELDS = {
    "conviction_threshold",
    "adx_threshold",
    "atr_multiplier_tp",
    "atr_multiplier_sl",
    "aggressiveness_mode",
}


class ShadowAgreement(str, Enum):
    AGREE = "AGREE"                # same direction AND same trade_worthy
    PARTIAL = "PARTIAL"            # same direction, different trade_worthy
    DIVERGE = "DIVERGE"            # different direction
    CHALLENGER_ONLY = "CHALLENGER_ONLY"  # champion neutral, challenger directional
    CHAMPION_ONLY = "CHAMPION_ONLY"      # challenger neutral, champion directional


@dataclass
class ShadowVerdict:
    agreement: ShadowAgreement
    challenger_recommendation: str
    challenger_trade_worthy: bool
    challenger_score: Optional[int]
    notes: str = ""


def _dir(rec: Optional[str]) -> str:
    return (rec or "neutral").lower()


def evaluate_shadow(
    champion_recommendation: Optional[str],
    champion_trade_worthy: bool,
    champion_score: Optional[int],
    challenger_recommendation: Optional[str],
    challenger_trade_worthy: bool,
    challenger_score: Optional[int],
) -> ShadowVerdict:
    """Compare a champion signal against a shadow challenger signal."""
    c_dir = _dir(champion_recommendation)
    h_dir = _dir(challenger_recommendation)
    c_trade = bool(champion_trade_worthy)
    h_trade = bool(challenger_trade_worthy)

    if c_dir == h_dir:
        agreement = ShadowAgreement.AGREE if c_trade == h_trade else ShadowAgreement.PARTIAL
        notes = "Challenger agrees with champion" if agreement == ShadowAgreement.AGREE \
            else "Same direction but trade-worthiness differs"
    elif c_dir == "neutral" and h_dir != "neutral":
        agreement = ShadowAgreement.CHALLENGER_ONLY
        notes = "Challenger would trade where champion stays neutral"
    elif h_dir == "neutral" and c_dir != "neutral":
        agreement = ShadowAgreement.CHAMPION_ONLY
        notes = "Champion trades where challenger would stay neutral"
    else:
        agreement = ShadowAgreement.DIVERGE
        notes = f"Direction conflict: champion {c_dir} vs challenger {h_dir}"

    return ShadowVerdict(
        agreement=agreement,
        challenger_recommendation=h_dir,
        challenger_trade_worthy=h_trade,
        challenger_score=challenger_score,
        notes=notes,
    )


def summarize_decisions(decisions: list) -> dict:
    """
    Aggregate shadow decision rows into champion–challenger stats.

    Each decision: dict with 'agreement' (str) and optionally 'symbol'.
    Returns counts + agreement rate. Deterministic.
    """
    total = len(decisions)
    if total == 0:
        return {
            "total_decisions": 0,
            "agreement_rate": None,
            "divergence_rate": None,
            "agree_count": 0,
            "partial_count": 0,
            "diverge_count": 0,
            "challenger_only_count": 0,
            "champion_only_count": 0,
        }

    counts = {a.value: 0 for a in ShadowAgreement}
    for d in decisions:
        key = (d.get("agreement") or "").upper()
        if key in counts:
            counts[key] += 1

    agree = counts[ShadowAgreement.AGREE.value]
    diverge = counts[ShadowAgreement.DIVERGE.value]
    return {
        "total_decisions": total,
        "agreement_rate": round((agree + counts[ShadowAgreement.PARTIAL.value]) / total, 3),
        "divergence_rate": round(diverge / total, 3),
        "agree_count": agree,
        "partial_count": counts[ShadowAgreement.PARTIAL.value],
        "diverge_count": diverge,
        "challenger_only_count": counts[ShadowAgreement.CHALLENGER_ONLY.value],
        "champion_only_count": counts[ShadowAgreement.CHAMPION_ONLY.value],
    }
