"""
Trading Decision Rules — pure domain logic for policy-based signal evaluation.

All formulas use primitive types (no pandas, no Pydantic).
Functions evaluate market conditions against trading policies and generate recommendations.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Dict, Any
from enum import Enum


class TradingDirection(str, Enum):
    LONG = "long"
    SHORT = "short"
    BOTH = "both"
    OFF = "off"


class EntryStrategy(str, Enum):
    PULLBACK_UPTREND = "pullback_uptrend"
    SUPPORT_REBOUND = "support_rebound"
    RALLY_RESISTANCE = "rally_resistance"
    BREAKOUT = "breakout"
    MEAN_REVERSION = "mean_reversion"


class SignalRecommendation(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"
    WAIT = "WAIT"


@dataclass
class SignalCondition:
    """Individual condition contributing to the signal."""
    name: str
    status: str  # "PASS" | "FAIL" | "NEUTRAL"
    value: float
    threshold: float
    description: str


@dataclass
class SignalResult:
    """Result of evaluating an instrument against its trading policy."""
    symbol: str
    recommendation: SignalRecommendation
    confidence: float  # 0-100
    conditions: List[SignalCondition]
    trend_status: str
    entry_zone: Optional[float]
    stop_loss: Optional[float]
    take_profit: Optional[float]
    risk_reward_ratio: Optional[float]
    reason: str
    violation_reason: str


def check_direction_policy(
    allowed_direction: TradingDirection,
    signal_direction: SignalRecommendation,
) -> tuple[bool, str]:
    """
    Check if the signal direction is allowed by the trading policy.

    Args:
        allowed_direction: Policy-allowed direction
        signal_direction: Generated signal direction

    Returns:
        (is_allowed, reason)
    """
    if allowed_direction == TradingDirection.OFF:
        return False, "Trading disabled for this instrument"

    if allowed_direction == TradingDirection.BOTH:
        return True, ""

    if allowed_direction == TradingDirection.LONG and signal_direction == SignalRecommendation.SHORT:
        return False, "Policy allows only LONG positions"

    if allowed_direction == TradingDirection.SHORT and signal_direction == SignalRecommendation.LONG:
        return False, "Policy allows only SHORT positions"

    return True, ""


def check_rsi_entry(
    rsi: float,
    signal_direction: SignalRecommendation,
    max_rsi_entry: float = 70.0,
    min_rsi_entry: float = 30.0,
) -> tuple[bool, str, SignalCondition]:
    """
    Check if RSI is within acceptable range for entry.

    Args:
        rsi: Current RSI value
        signal_direction: LONG or SHORT
        max_rsi_entry: Maximum RSI for long entries
        min_rsi_entry: Minimum RSI for short entries

    Returns:
        (is_allowed, reason, condition)
    """
    if signal_direction == SignalRecommendation.LONG:
        if rsi > max_rsi_entry:
            return (
                False,
                f"RSI {rsi:.1f} exceeds maximum {max_rsi_entry} for long entry",
                SignalCondition(
                    name="RSI Entry",
                    status="FAIL",
                    value=rsi,
                    threshold=max_rsi_entry,
                    description=f"RSI too overbought for long entry ({rsi:.1f} > {max_rsi_entry})",
                ),
            )
        return (
            True,
            "",
            SignalCondition(
                name="RSI Entry",
                status="PASS",
                value=rsi,
                threshold=max_rsi_entry,
                description=f"RSI acceptable for long entry ({rsi:.1f} <= {max_rsi_entry})",
            ),
        )
    else:  # SHORT
        if rsi < min_rsi_entry:
            return (
                False,
                f"RSI {rsi:.1f} below minimum {min_rsi_entry} for short entry",
                SignalCondition(
                    name="RSI Entry",
                    status="FAIL",
                    value=rsi,
                    threshold=min_rsi_entry,
                    description=f"RSI too oversold for short entry ({rsi:.1f} < {min_rsi_entry})",
                ),
            )
        return (
            True,
            "",
            SignalCondition(
                name="RSI Entry",
                status="PASS",
                value=rsi,
                threshold=min_rsi_entry,
                description=f"RSI acceptable for short entry ({rsi:.1f} >= {min_rsi_entry})",
            ),
        )


def check_atr_regime(
    atr: float,
    atr_percentile: float,
    atr_regime: str,
    require_filter: bool = True,
) -> tuple[bool, str, SignalCondition]:
    """
    Check if ATR/volatility regime is acceptable for entry.

    Args:
        atr: Current ATR value
        atr_percentile: ATR percentile rank (0-100)
        atr_regime: Volatility regime classification
        require_filter: Whether this filter is enabled in policy

    Returns:
        (is_allowed, reason, condition)
    """
    if not require_filter:
        return (
            True,
            "",
            SignalCondition(
                name="ATR Filter",
                status="NEUTRAL",
                value=atr,
                threshold=0.0,
                description="ATR filter disabled in policy",
            ),
        )

    # Reject EXTREME volatility regime (too risky for new entries)
    if atr_regime == "EXTREME":
        return (
            False,
            f"Volatility regime EXTREME (ATR {atr:.4f}, percentile {atr_percentile:.1f})",
            SignalCondition(
                name="ATR Filter",
                status="FAIL",
                value=atr,
                threshold=0.0,
                description=f"Volatility too extreme for entry (regime: {atr_regime})",
            ),
        )

    return (
        True,
        "",
        SignalCondition(
            name="ATR Filter",
            status="PASS",
            value=atr,
            threshold=0.0,
            description=f"Volatility acceptable (regime: {atr_regime})",
        ),
    )


def check_adx_trend(
    adx: float,
    signal_direction: SignalRecommendation,
    require_filter: bool = True,
    min_adx: float = 20.0,
) -> tuple[bool, str, SignalCondition]:
    """
    Check if ADX indicates sufficient trend strength for directional trades.

    Args:
        adx: Current ADX value
        signal_direction: LONG or SHORT
        require_filter: Whether this filter is enabled in policy
        min_adx: Minimum ADX for trend-following entries

    Returns:
        (is_allowed, reason, condition)
    """
    if not require_filter:
        return (
            True,
            "",
            SignalCondition(
                name="ADX Filter",
                status="NEUTRAL",
                value=adx,
                threshold=min_adx,
                description="ADX filter disabled in policy",
            ),
        )

    if adx < min_adx:
        return (
            False,
            f"ADX {adx:.1f} below minimum {min_adx} for directional trade",
            SignalCondition(
                name="ADX Filter",
                status="FAIL",
                value=adx,
                threshold=min_adx,
                description=f"Insufficient trend strength (ADX {adx:.1f} < {min_adx})",
            ),
        )

    return (
        True,
        "",
        SignalCondition(
            name="ADX Filter",
            status="PASS",
            value=adx,
            threshold=min_adx,
            description=f"Trend strength acceptable (ADX {adx:.1f} >= {min_adx})",
        ),
    )


def calculate_entry_levels(
    current_price: float,
    atr: float,
    signal_direction: SignalRecommendation,
    sl_multiplier: float = 1.5,
    tp_multiplier: float = 3.0,
) -> tuple[float, float, float, float]:
    """
    Calculate entry zone, stop loss, and take profit levels.

    Args:
        current_price: Current market price
        atr: Current ATR
        signal_direction: LONG or SHORT
        sl_multiplier: ATR multiplier for stop loss
        tp_multiplier: ATR multiplier for take profit

    Returns:
        (entry_zone, stop_loss, take_profit, risk_reward_ratio)
    """
    if signal_direction == SignalRecommendation.LONG:
        stop_loss = current_price - (atr * sl_multiplier)
        take_profit = current_price + (atr * tp_multiplier)
        entry_zone = current_price  # Simplified: entry at current price
    else:  # SHORT
        stop_loss = current_price + (atr * sl_multiplier)
        take_profit = current_price - (atr * tp_multiplier)
        entry_zone = current_price

    risk = abs(entry_zone - stop_loss)
    reward = abs(take_profit - entry_zone)
    rr_ratio = reward / risk if risk > 0 else 0.0

    return entry_zone, stop_loss, take_profit, round(rr_ratio, 2)


def evaluate_trading_signal(
    symbol: str,
    current_price: float,
    trend_signal: str,  # "bullish" | "bearish" | "neutral"
    rsi: float,
    atr: float,
    adx: float,
    atr_percentile: float,
    atr_regime: str,
    policy: Dict[str, Any],
) -> SignalResult:
    """
    Evaluate market conditions against a trading policy and generate a recommendation.

    Args:
        symbol: Instrument symbol
        current_price: Current market price
        trend_signal: Technical trend direction
        rsi: Current RSI value
        atr: Current ATR value
        adx: Current ADX value
        atr_percentile: ATR percentile rank
        atr_regime: Volatility regime
        policy: Trading policy configuration dict

    Returns:
        SignalResult with recommendation and all conditions
    """
    conditions: List[SignalCondition] = []
    violations: List[str] = []

    # Parse policy
    allowed_direction = TradingDirection(policy.get("allowed_direction", "both"))
    entry_strategy = EntryStrategy(policy.get("entry_strategy", "pullback_uptrend"))
    max_rsi = policy.get("max_rsi_entry", 70.0)
    min_rsi = policy.get("min_rsi_entry", 30.0)
    require_atr = policy.get("require_atr_filter", True)
    require_adx = policy.get("require_adx_filter", True)
    enabled = policy.get("enabled", True)

    # 1. Check if policy is enabled
    if not enabled:
        return SignalResult(
            symbol=symbol,
            recommendation=SignalRecommendation.WAIT,
            confidence=0.0,
            conditions=[
                SignalCondition(
                    name="Policy Enabled",
                    status="FAIL",
                    value=0.0,
                    threshold=1.0,
                    description="Trading policy disabled for this instrument",
                )
            ],
            trend_status=trend_signal,
            entry_zone=None,
            stop_loss=None,
            take_profit=None,
            risk_reward_ratio=None,
            reason="Policy disabled",
            violation_reason="Trading policy is disabled for this instrument",
        )

    # 2. Determine signal direction from trend
    if trend_signal == "bullish":
        signal_direction = SignalRecommendation.LONG
    elif trend_signal == "bearish":
        signal_direction = SignalRecommendation.SHORT
    else:
        signal_direction = SignalRecommendation.WAIT

    # 3. Check direction policy
    dir_allowed, dir_reason = check_direction_policy(allowed_direction, signal_direction)
    if not dir_allowed:
        violations.append(dir_reason)
        conditions.append(
            SignalCondition(
                name="Direction Policy",
                status="FAIL",
                value=0.0,
                threshold=1.0,
                description=dir_reason,
            )
        )
    else:
        conditions.append(
            SignalCondition(
                name="Direction Policy",
                status="PASS",
                value=1.0,
                threshold=1.0,
                description=f"Signal direction {signal_direction.value} allowed by policy",
            )
        )

    # 4. Check RSI entry conditions
    if signal_direction != SignalRecommendation.WAIT:
        rsi_allowed, rsi_reason, rsi_cond = check_rsi_entry(rsi, signal_direction, max_rsi, min_rsi)
        conditions.append(rsi_cond)
        if not rsi_allowed:
            violations.append(rsi_reason)

    # 5. Check ATR regime
    atr_allowed, atr_reason, atr_cond = check_atr_regime(atr, atr_percentile, atr_regime, require_atr)
    conditions.append(atr_cond)
    if not atr_allowed:
        violations.append(atr_reason)

    # 6. Check ADX trend strength
    adx_allowed, adx_reason, adx_cond = check_adx_trend(adx, signal_direction, require_adx)
    conditions.append(adx_cond)
    if not adx_allowed:
        violations.append(adx_reason)

    # 7. Generate final recommendation
    if violations or signal_direction == SignalRecommendation.WAIT:
        recommendation = SignalRecommendation.WAIT
        confidence = 0.0
        reason = "; ".join(violations) if violations else "No clear trend signal"
        violation_reason = "; ".join(violations) if violations else ""
    else:
        recommendation = signal_direction
        # Confidence based on number of passing conditions
        passed = sum(1 for c in conditions if c.status == "PASS")
        total = len([c for c in conditions if c.status != "NEUTRAL"])
        confidence = (passed / total * 100) if total > 0 else 0.0
        reason = f"Signal {signal_direction.value} confirmed by {passed}/{total} conditions"
        violation_reason = ""

    # 8. Calculate entry levels if signal is valid
    entry_zone = None
    stop_loss = None
    take_profit = None
    rr_ratio = None

    if recommendation != SignalRecommendation.WAIT:
        entry_zone, stop_loss, take_profit, rr_ratio = calculate_entry_levels(
            current_price, atr, recommendation
        )

    return SignalResult(
        symbol=symbol,
        recommendation=recommendation,
        confidence=round(confidence, 1),
        conditions=conditions,
        trend_status=trend_signal,
        entry_zone=entry_zone,
        stop_loss=stop_loss,
        take_profit=take_profit,
        risk_reward_ratio=rr_ratio,
        reason=reason,
        violation_reason=violation_reason,
    )
