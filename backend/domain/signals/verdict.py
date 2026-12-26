"""
Trade Verdict — single, decisive instruction layer.

The composite score, MTF conflict, breakout guard and filters all produce
fragments of truth. This module collapses them into ONE unambiguous headline so
the user is never left reconciling 6 panels under pressure:

  TRADE_LONG   (green)  — execute a long now
  TRADE_SHORT  (red)    — execute a short now
  WAIT         (amber)  — bias exists but unconfirmed / conflicted; do not enter yet
  STAND_ASIDE  (slate)  — no edge; keep capital protected

Core principle: the macro trend sets the bias, but the tradeable timeframe must
confirm before a TRADE verdict. When they disagree, the verdict is WAIT — never
a directional buy/sell.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from domain.constants import SIGNAL_TACTICAL_THRESHOLD

BULLISH = "bullish"
BEARISH = "bearish"
NEUTRAL = "neutral"

TRADE_LONG = "TRADE_LONG"
TRADE_SHORT = "TRADE_SHORT"
TACTICAL_LONG = "TACTICAL_LONG"
TACTICAL_SHORT = "TACTICAL_SHORT"
WAIT = "WAIT"
STAND_ASIDE = "STAND_ASIDE"


@dataclass(frozen=True)
class VerdictResult:
    verdict: str        # TRADE_LONG | TRADE_SHORT | WAIT | STAND_ASIDE
    headline: str       # short, bold instruction
    detail: str         # one-line supporting explanation
    color: str          # green | red | amber | slate


@dataclass(frozen=True)
class FinalDecisionResult:
    """Canonical decision after the canonical plan is checked.

    `verdict` is the only user-facing decision. `entry_blockers` contains the
    reasons the selected bias is not executable; they are cautions, never a
    second direction. `plan_actionable` tells adapters whether the supplied
    canonical plan may be rendered as an active instruction.
    """
    verdict: VerdictResult
    entry_blockers: tuple[str, ...]
    executable: bool
    plan_actionable: bool


def compute_verdict(
    recommendation: str,
    trade_worthy: bool,
    score: int,
    conflict_type: str = "none",
    conflict_severity: str = "none",
    conflict_guidance: str = "",
    breakout_trap: bool = False,
    breakout_reason: str = "",
    entry_blockers: tuple[str, ...] = (),
) -> VerdictResult:
    """
    Resolve all signal fragments into a single verdict.

    Priority order (highest first):
      1. Breakout trap → WAIT (do not chase the trap), unless a real trade is confirmed.
      2. MTF / ADX conflict while not trade-worthy → WAIT with the conflict guidance.
      3. Trade-worthy + directional → TRADE_LONG / TRADE_SHORT.
      4. Strong conditional setup (score >= tactical threshold) → TACTICAL_LONG / TACTICAL_SHORT (reduced size).
      5. Directional bias but weak → WAIT (conditional, await trigger).
      6. Otherwise → STAND_ASIDE.
    """
    # 3. A fully confirmed trade overrides softer cautions.
    if entry_blockers:
        if conflict_type == 'mtf_disagreement':
            return VerdictResult(verdict=WAIT, headline='WAIT — timeframes disagree',
                detail=f"{conflict_guidance} {'; '.join(entry_blockers)}".strip(), color='amber')
        if recommendation == NEUTRAL:
            return VerdictResult(verdict=STAND_ASIDE, headline='STAND ASIDE — no clear edge',
                detail='; '.join(entry_blockers), color='slate')
        return VerdictResult(verdict=WAIT, headline='WAIT — entry conditions not met',
            detail='; '.join(entry_blockers), color='amber')
    if trade_worthy and recommendation == BULLISH:
        return VerdictResult(
            verdict=TRADE_LONG,
            headline="TRADE LONG — setup confirmed",
            detail="Trend, momentum and trigger align. Execute the long plan with disciplined risk.",
            color="green",
        )
    if trade_worthy and recommendation == BEARISH:
        return VerdictResult(
            verdict=TRADE_SHORT,
            headline="TRADE SHORT — setup confirmed",
            detail="Trend, momentum and trigger align. Execute the short plan with disciplined risk.",
            color="red",
        )

    # 1. Trap risk: explicit "do not chase" guidance.
    if breakout_trap:
        return VerdictResult(
            verdict=WAIT,
            headline="WAIT — breakout trap risk",
            detail=breakout_reason or "Counter-trend breakout detected. Do not chase; wait for trend alignment.",
            color="amber",
        )

    # 2. Multi-timeframe / ADX conflict.
    if conflict_type and conflict_type != "none" and conflict_severity in ("high", "medium"):
        return VerdictResult(
            verdict=WAIT,
            headline="WAIT — timeframes disagree",
            detail=conflict_guidance or "Long-term trend and short-term momentum conflict. Wait for confirmation.",
            color="amber",
        )

    # 4. Strong conditional setup: tactical reduced-size entry.
    # Score meets tactical threshold (50) but not full conviction (70).
    # Actionable for traders willing to take smaller positions on strong bias.
    if not trade_worthy and recommendation == BULLISH and abs(score) >= SIGNAL_TACTICAL_THRESHOLD:
        return VerdictResult(
            verdict=TACTICAL_LONG,
            headline="TACTICAL LONG — reduced size",
            detail="Strong bullish bias but missing full conviction. Consider a smaller position with tight stops.",
            color="green",
        )
    if not trade_worthy and recommendation == BEARISH and abs(score) >= SIGNAL_TACTICAL_THRESHOLD:
        return VerdictResult(
            verdict=TACTICAL_SHORT,
            headline="TACTICAL SHORT — reduced size",
            detail="Strong bearish bias but missing full conviction. Consider a smaller position with tight stops.",
            color="red",
        )

    # 5. Directional bias but weak.
    if recommendation == BULLISH:
        return VerdictResult(
            verdict=WAIT,
            headline="WAIT — bullish bias, not yet confirmed",
            detail="Bias is up but the trigger hasn't fired. Enter only on confirmation; don't chase mid-range.",
            color="amber",
        )
    if recommendation == BEARISH:
        return VerdictResult(
            verdict=WAIT,
            headline="WAIT — bearish bias, not yet confirmed",
            detail="Bias is down but the trigger hasn't fired. Enter only on breakdown/rejection confirmation.",
            color="amber",
        )

    # 6. No edge.
    return VerdictResult(
        verdict=STAND_ASIDE,
        headline="STAND ASIDE — no edge",
        detail="No directional or trigger alignment. Keep capital protected until structure confirms.",
        color="slate",
    )


def resolve_final_decision(
    recommendation: str,
    trade_worthy: bool,
    score: int,
    *,
    plan_present: bool,
    plan_direction: str = NEUTRAL,
    plan_entry_ready: bool = False,
    plan_actionable: bool = False,
    plan_errors: tuple[str, ...] = (),
    verdict_available: bool = True,
    execution_state: str = 'ready',
    existing_blockers: tuple[str, ...] = (),
    conflict_type: str = 'none',
    conflict_guidance: str = '',
) -> FinalDecisionResult:
    """Apply the final canonical-plan rules to the selected direction.

    This is the domain-owned last step: scoring can choose a bias, but the
    canonical plan, verdict contract, readiness state and execution entry zone
    determine whether that bias is executable. Counterevidence is represented
    only as blockers/cautions.
    """
    expected_direction = {BULLISH: 'long', BEARISH: 'short', NEUTRAL: 'neutral'}[recommendation]
    errors = list(plan_errors)
    if not plan_present:
        errors.insert(0, 'Canonical TradePlan is unavailable')
    elif plan_direction != expected_direction:
        errors.append('Canonical plan direction disagrees with the final signal')
    if not verdict_available:
        errors.append('Final backend verdict is unavailable')
    if plan_present and plan_direction != NEUTRAL and not plan_entry_ready:
        errors.append('Waiting for price to reach the canonical entry zone; the existing execution deviation limit still applies')
    if trade_worthy and (execution_state != 'ready' or (plan_present and plan_entry_ready and not plan_actionable)):
        errors.append('The canonical plan is not actionable under the final execution state')

    blockers = tuple(dict.fromkeys((*existing_blockers, *errors)))
    if errors:
        verdict = compute_verdict(
            recommendation, False, score,
            conflict_type=conflict_type,
            conflict_guidance=conflict_guidance,
            entry_blockers=blockers,
        )
        return FinalDecisionResult(verdict, blockers, False, False)

    verdict = compute_verdict(
        recommendation, trade_worthy, score,
        conflict_type=conflict_type,
        conflict_guidance=conflict_guidance,
        entry_blockers=existing_blockers,
    )
    executable = trade_worthy and verdict.verdict in (TRADE_LONG, TRADE_SHORT)
    return FinalDecisionResult(verdict, existing_blockers, executable, executable and plan_actionable)


def evidence_impact(direction: str, bias: str) -> str:
    if direction not in (BULLISH, BEARISH) or bias not in (BULLISH, BEARISH):
        return 'context'
    return 'supports' if direction == bias else 'opposes'


def reference_direction(price: float, reference: Optional[float]) -> str:
    if reference is None or reference <= 0 or price == reference:
        return NEUTRAL
    return BULLISH if price > reference else BEARISH


def directions_conflict(primary: str, execution: str) -> bool:
    return primary in (BULLISH, BEARISH) and execution in (BULLISH, BEARISH) and primary != execution
