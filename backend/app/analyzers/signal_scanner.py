"""
Signal Scanner Analyzer — adapter for policy-based trading signal evaluation.

This is a thin adapter that:
1. Receives market data and trading policies
2. Calls domain functions for signal evaluation
3. Optionally calls AI for explanations
4. Optionally sends Telegram notifications
5. Maps results to Pydantic models
"""

import logging
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone

from ..models import (
    TradingPolicy,
    SignalScanResult,
    SignalRecommendation,
    SignalCondition,
    TradingDirection,
    EntryStrategy,
)

from domain.trading.decision_rules import (
    evaluate_trading_signal,
    SignalResult as DomainSignalResult,
    SignalCondition as DomainSignalCondition,
)

from domain.ai.explanation import (
    SignalContext,
    should_request_ai_explanation,
)

logger = logging.getLogger(__name__)


def scan_instrument(
    symbol: str,
    name: str,
    current_price: float,
    trend_signal: str,
    rsi: float,
    atr: float,
    adx: float,
    atr_percentile: float,
    atr_regime: str,
    policy: TradingPolicy,
    ai_explainer: Optional[Any] = None,
    telegram_notifier: Optional[Any] = None,
) -> SignalScanResult:
    """
    Scan a single instrument against its trading policy.

    Args:
        symbol: Instrument symbol
        name: Instrument name
        current_price: Current market price
        trend_signal: Technical trend direction
        rsi: Current RSI value
        atr: Current ATR value
        adx: Current ADX value
        atr_percentile: ATR percentile rank
        atr_regime: Volatility regime
        policy: Trading policy configuration
        ai_explainer: Optional AI explainer service
        telegram_notifier: Optional Telegram notifier service

    Returns:
        SignalScanResult with recommendation and all conditions
    """
    logger.info(f"Scanning {symbol} against policy: {policy.allowed_direction} / {policy.entry_strategy}")

    # Convert policy to dict for domain function
    policy_dict = {
        "allowed_direction": policy.allowed_direction.value,
        "entry_strategy": policy.entry_strategy.value,
        "max_rsi_entry": policy.max_rsi_entry,
        "min_rsi_entry": policy.min_rsi_entry,
        "require_atr_filter": policy.require_atr_filter,
        "require_adx_filter": policy.require_adx_filter,
        "enabled": policy.enabled,
    }

    # Call domain function
    domain_result = evaluate_trading_signal(
        symbol=symbol,
        current_price=current_price,
        trend_signal=trend_signal,
        rsi=rsi,
        atr=atr,
        adx=adx,
        atr_percentile=atr_percentile,
        atr_regime=atr_regime,
        policy=policy_dict,
    )

    # Map conditions
    conditions = [
        SignalCondition(
            name=cond.name,
            status=cond.status,
            value=cond.value,
            threshold=cond.threshold,
            description=cond.description,
        )
        for cond in domain_result.conditions
    ]

    # Map to Pydantic model (without AI explanation initially)
    result = SignalScanResult(
        symbol=symbol,
        policy=policy,
        current_price=current_price,
        timestamp=datetime.now(timezone.utc).isoformat(),
        recommendation=SignalRecommendation(domain_result.recommendation.value),
        confidence=domain_result.confidence,
        conditions=conditions,
        trend_status=domain_result.trend_status,
        rsi_value=rsi,
        atr_value=atr,
        entry_zone=domain_result.entry_zone,
        stop_loss=domain_result.stop_loss,
        take_profit=domain_result.take_profit,
        risk_reward_ratio=domain_result.risk_reward_ratio,
        reason=domain_result.reason,
        violation_reason=domain_result.violation_reason,
        ai_explanation=None,
    )

    # Request AI explanation if warranted
    ai_explanation = None
    if ai_explainer:
        from domain.ai.explanation import SignalContext as DomainSignalContext
        from domain.trading.decision_rules import SignalRecommendation as DomainSignalRecommendation

        context = DomainSignalContext(
            symbol=symbol,
            current_price=current_price,
            recommendation=DomainSignalRecommendation(domain_result.recommendation.value),
            confidence=domain_result.confidence,
            trend_status=domain_result.trend_status,
            rsi=rsi,
            atr=atr,
            adx=adx,
            atr_regime=atr_regime,
            entry_zone=domain_result.entry_zone,
            stop_loss=domain_result.stop_loss,
            take_profit=domain_result.take_profit,
            risk_reward_ratio=domain_result.risk_reward_ratio,
            policy_direction=policy.allowed_direction.value,
            policy_strategy=policy.entry_strategy.value,
            violation_reason=domain_result.violation_reason,
            conditions=[{
                "name": c.name,
                "status": c.status,
                "value": c.value,
                "threshold": c.threshold,
                "description": c.description
            } for c in domain_result.conditions],
        )

        # This is a synchronous call - in production you'd want async
        # For now, we'll skip AI if not configured or if sync is problematic
        if should_request_ai_explanation(context):
            logger.info(f"Requesting AI explanation for {symbol}")
            # Note: In async context, use await ai_explainer.explain_signal(context)
            # For now, we'll add a placeholder
            ai_explanation = {
                "summary": "AI explanation would be generated here (async call required)",
                "technical_rationale": "See raw signal data",
                "risk_assessment": "Risk level pending AI analysis",
                "confidence_factors": [],
                "caution_notes": ["Manual review recommended"],
                "trading_guidance": "Review signal conditions manually",
            }

    # Send Telegram notification if configured
    if telegram_notifier and ai_explanation:
        # In async context: await telegram_notifier.send_signal(result.model_dump(), ai_explanation)
        logger.info(f"Telegram notification would be sent for {symbol}")

    # Update result with AI explanation
    if ai_explanation:
        result.ai_explanation = ai_explanation

    return result


def scan_all_instruments(
    instruments: List[Dict[str, Any]],
    policies: List[TradingPolicy],
    ai_explainer: Optional[Any] = None,
    telegram_notifier: Optional[Any] = None,
) -> List[SignalScanResult]:
    """
    Scan all instruments against their respective policies.

    Args:
        instruments: List of instrument data dicts with market indicators
        policies: List of trading policies (matched by symbol)
        ai_explainer: Optional AI explainer service
        telegram_notifier: Optional Telegram notifier service

    Returns:
        List of SignalScanResult for all instruments
    """
    logger.info(f"Scanning {len(instruments)} instruments with {len(policies)} policies")

    # Create policy lookup by symbol
    policy_map = {p.symbol.upper(): p for p in policies}

    results = []
    for inst in instruments:
        symbol = inst.get("symbol", "").upper()
        if symbol not in policy_map:
            logger.warning(f"No policy found for {symbol}, skipping")
            continue

        policy = policy_map[symbol]
        if not policy.enabled:
            logger.info(f"Policy disabled for {symbol}, skipping")
            continue

        try:
            result = scan_instrument(
                symbol=symbol,
                name=inst.get("name", symbol),
                current_price=inst.get("current_price", 0.0),
                trend_signal=inst.get("trend_signal", "neutral"),
                rsi=inst.get("rsi", 50.0),
                atr=inst.get("atr", 0.0),
                adx=inst.get("adx", 0.0),
                atr_percentile=inst.get("atr_percentile", 50.0),
                atr_regime=inst.get("atr_regime", "NORMAL"),
                policy=policy,
                ai_explainer=ai_explainer,
                telegram_notifier=telegram_notifier,
            )
            results.append(result)
        except Exception as e:
            logger.error(f"Failed to scan {symbol}: {e}")

    logger.info(f"Scan complete: {len(results)} results")
    return results
