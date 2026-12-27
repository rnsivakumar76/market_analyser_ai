"""
Trade Plan Builder — single source of truth for trade levels.
============================================================

Historically, entry/stop/target numbers were computed independently in three
places (the volatility analyzer for the level card, the signal generator for the
Strategic Action narrative, and the day-trading expert for the Battle Plan).
Those derivations could diverge — e.g. an entry of $99 displayed while price was
$71. This module reconciles everything into ONE canonical ``TradePlan`` that all
surfaces render from.

The numeric ladder (entry / stop / TP1-3) is taken from the already-reconciled
``VolatilityAnalysis`` (which is ATR + sanity-bounded structure aware). Pivots
and the opening range are layered in ONLY as structural context (invalidation
level and human-readable basis labels), never as a competing set of trade levels.
"""

from typing import Optional, Dict, Any
import logging

from ..models import TradePlan, VolatilityAnalysis, TechnicalAnalysis, ManagedStopProposal
from domain.trading.management import tightened_stop
from domain.trading.levels import structural_invalidation, validate_plan_levels, reward_risk, structural_entry_reference
from domain.trading.practice import canonical_entry_check

logger = logging.getLogger(__name__)


def reference_entry(direction, current_price, technical):
    if not technical or not technical.pivot_points or not technical.fibonacci:
        return None
    pp, fib = technical.pivot_points, technical.fibonacci
    return structural_entry_reference(direction, current_price, pp.s1, pp.r1, fib.ret_382, fib.ret_618)


def build_managed_stop(plan: TradePlan, fill_price: float, broker_stop: float, executable_mark: float,
                       atr: Optional[float] = None, candle_close: Optional[float] = None, precision: Optional[int] = None) -> Optional[ManagedStopProposal]:
    stop = tightened_stop(fill_price, plan.stop_loss, broker_stop, executable_mark, plan.direction,
                          atr=atr, candle_close=candle_close, precision=precision)
    if stop is None:
        return None
    return ManagedStopProposal(stop_loss=stop, initial_stop_loss=plan.stop_loss, previous_broker_stop=broker_stop,
                               basis='Explicitly authorized break-even / completed-candle ATR tightening; original TradePlan unchanged')


def _direction_label(signal_direction: str) -> str:
    """Map a Signal value ('bullish'/'bearish'/'neutral') to long/short/neutral."""
    if signal_direction == "bullish":
        return "long"
    if signal_direction == "bearish":
        return "short"
    return "neutral"


def build_trade_plan(
    signal_direction: str,
    current_price: float,
    volatility: VolatilityAnalysis,
    tech_indicators: Optional[TechnicalAnalysis] = None,
    is_actionable: bool = False,
    or_data: Optional[Dict[str, Any]] = None,
) -> Optional[TradePlan]:
    """Produce the canonical TradePlan from the final reconciled levels.

    Args:
        signal_direction: Final trade recommendation ('bullish'/'bearish'/'neutral').
        current_price:    Live price (used for entry-basis labelling).
        volatility:       The FINAL VolatilityAnalysis (post-recalc) — the numeric
                          source of truth for entry/stop/targets.
        tech_indicators:  Pivots/fib for structural invalidation context.
        is_actionable:    Whether the setup is tradeable now (trade_worthy).
        or_data:          Opening-range dict ({'or_high','or_low','broken'}) when available.

    Returns:
        TradePlan, or None when there is no usable volatility data.
    """
    if volatility is None or not volatility.atr or volatility.atr <= 0:
        return None
    if not current_price or current_price <= 0:
        return None

    direction = _direction_label(signal_direction)

    entry = float(volatility.entry_price if volatility.entry_price else current_price)
    sl = float(volatility.stop_loss)
    tp1 = float(volatility.take_profit_level1 if volatility.take_profit_level1 is not None else volatility.take_profit)
    tp2 = float(volatility.take_profit_level2 if volatility.take_profit_level2 is not None else volatility.take_profit)
    tp3 = float(volatility.take_profit)

    # ── Entry basis label ────────────────────────────────────────────────────
    try:
        _, entry_ready = canonical_entry_check(entry, current_price)
    except ValueError:
        return None
    if entry_ready:
        entry_basis = f"Reference entry near current price (${entry:.2f}); other mandatory gates still apply"
    elif direction == "short":
        entry_basis = f"Pending short — reference entry ${entry:.2f}; await confirmation"
    elif direction == "long":
        entry_basis = f"Pending long — reference entry ${entry:.2f}; await confirmation"
    else:
        entry_basis = f"Reference entry ${entry:.2f}"

    # ── Structural invalidation (pivots / opening range) ─────────────────────
    invalidation: Optional[float] = None
    or_high = float((or_data or {}).get("or_high") or 0.0)
    or_low = float((or_data or {}).get("or_low") or 0.0)
    pp = tech_indicators.pivot_points if (tech_indicators and tech_indicators.pivot_points) else None

    if direction == "long":
        structural = structural_invalidation(direction, entry, sl, (or_low, pp.s1 if pp else None))
        if structural > 0:
            invalidation = round(structural, 2)
            stop_basis = (f"Hard stop ${sl:.2f} (ATR-buffered); plan INVALID on a close "
                          f"below ${invalidation:.2f}.")
        else:
            stop_basis = f"Hard stop ${sl:.2f} (ATR-buffered)."
    elif direction == "short":
        structural = structural_invalidation(direction, entry, sl, (or_high, pp.r1 if pp else None))
        if structural > 0:
            invalidation = round(structural, 2)
            stop_basis = (f"Hard stop ${sl:.2f} (ATR-buffered); plan INVALID on a close "
                          f"above ${invalidation:.2f}.")
        else:
            stop_basis = f"Hard stop ${sl:.2f} (ATR-buffered)."
    else:
        stop_basis = f"Reference band edge ${sl:.2f} (no directional stop)."

    errors = validate_plan_levels(direction, entry, sl, (tp1, tp2, tp3))
    rr = reward_risk(entry, sl, tp3, direction) if direction != 'neutral' and not errors else 0.0
    is_actionable = bool(is_actionable) and not errors and entry_ready and direction != 'neutral'

    # ── Targets ladder ────────────────────────────────────────────────────────
    if direction == "neutral":
        target_basis = f"Expected range ${min(sl, tp3):.2f} – ${max(sl, tp3):.2f} (no directional targets)."
        narrative = (f"NEUTRAL — no directional edge. {target_basis} "
                     f"Use conditional triggers rather than forcing an entry.")
    else:
        target_basis = (f"Reference targets: TP1 ${tp1:.2f} → TP2 ${tp2:.2f} → TP3 ${tp3:.2f}. "
                        "Exit quantities and stop changes require a separately authorized management policy.")
        readiness = "Actionable now" if is_actionable else "Conditional — await trigger confirmation"
        narrative = (f"{direction.upper()} plan ({readiness}). {entry_basis}. "
                     f"{stop_basis} {target_basis} R:R {rr:.2f}.")

    plan = TradePlan(
        validation_errors=errors,
        entry_ready=entry_ready,
        direction=direction,
        entry=round(entry, 4),
        stop_loss=round(sl, 4),
        take_profit_1=round(tp1, 4),
        take_profit_2=round(tp2, 4),
        take_profit_3=round(tp3, 4),
        risk_reward=round(rr, 2),
        is_actionable=bool(is_actionable),
        entry_basis=entry_basis,
        stop_basis=stop_basis,
        target_basis=target_basis,
        invalidation=invalidation,
        narrative=narrative,
    )
    logger.info(
        f"[TRADE_PLAN] dir={direction} entry={plan.entry} sl={plan.stop_loss} "
        f"tp1={plan.take_profit_1} tp3={plan.take_profit_3} rr={plan.risk_reward} "
        f"actionable={plan.is_actionable}"
    )
    return plan
