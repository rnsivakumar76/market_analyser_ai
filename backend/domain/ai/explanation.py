"""
AI Explanation — pure domain logic for building prompts and parsing responses.

This module handles:
- Building structured prompts for LLM-based signal explanations
- Parsing AI responses into structured explanations
- No external API calls (handled by adapter layer)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Any, Optional
from enum import Enum


class SignalRecommendation(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"
    WAIT = "WAIT"


@dataclass
class SignalContext:
    """Market context for AI explanation."""
    symbol: str
    current_price: float
    recommendation: SignalRecommendation
    confidence: float
    trend_status: str
    rsi: float
    atr: float
    adx: float
    atr_regime: str
    entry_zone: Optional[float]
    stop_loss: Optional[float]
    take_profit: Optional[float]
    risk_reward_ratio: Optional[float]
    policy_direction: str
    policy_strategy: str
    violation_reason: str
    conditions: list[Dict[str, Any]]


@dataclass
class AIExplanation:
    """Structured AI explanation of a trading signal."""
    summary: str
    technical_rationale: str
    risk_assessment: str
    confidence_factors: list[str]
    caution_notes: list[str]
    trading_guidance: str


def build_explanation_prompt(context: SignalContext) -> str:
    """
    Build a structured prompt for the AI to explain a trading signal.

    The prompt is designed to:
    - Provide all relevant market data
    - Explain the trading policy constraints
    - Request a structured, risk-aware explanation
    - Avoid financial guarantees

    Args:
        context: SignalContext with all market and policy information

    Returns:
        Structured prompt string for LLM
    """
    policy_desc = {
        "long": "Long positions only (no shorts)",
        "short": "Short positions only (no longs)",
        "both": "Both long and short allowed",
        "off": "Trading disabled"
    }.get(context.policy_direction, context.policy_direction)

    strategy_desc = {
        "pullback_uptrend": "Buy pullbacks in established uptrend",
        "support_rebound": "Buy confirmed support rebounds",
        "rally_resistance": "Sell rallies into resistance",
        "breakout": "Trade breakouts with momentum",
        "mean_reversion": "Trade ranges/fades"
    }.get(context.policy_strategy, context.policy_strategy)

    prompt = f"""You are a trading decision assistant. Explain the following trading signal in a clear, risk-aware manner.

INSTRUMENT: {context.symbol}
CURRENT PRICE: ${context.current_price:.2f}

TRADING POLICY:
- Allowed Direction: {policy_desc}
- Entry Strategy: {strategy_desc}

SIGNAL DETAILS:
- Recommendation: {context.recommendation.value}
- Confidence: {context.confidence:.0f}%
- Trend Status: {context.trend_status}
- RSI: {context.rsi:.1f}
- ATR: {context.atr:.4f}
- ADX: {context.adx:.1f}
- Volatility Regime: {context.atr_regime}

TRADE LEVELS (if applicable):
- Entry Zone: ${context.entry_zone:.2f if context.entry_zone else 'N/A'}
- Stop Loss: ${context.stop_loss:.2f if context.stop_loss else 'N/A'}
- Take Profit: ${context.take_profit:.2f if context.take_profit else 'N/A'}
- Risk:Reward: {context.risk_reward_ratio:.2f if context.risk_reward_ratio else 'N/A'}

POLICY CONDITIONS:
"""

    for cond in context.conditions:
        prompt += f"- {cond.get('name', 'Unknown')}: {cond.get('status', 'NEUTRAL')} - {cond.get('description', '')}\n"

    if context.violation_reason:
        prompt += f"\nPOLICY VIOLATION: {context.violation_reason}\n"

    prompt += """
INSTRUCTIONS:
1. Provide a concise summary (1-2 sentences) of the signal and what it means
2. Explain the technical rationale behind the recommendation
3. Assess the risk level (LOW/MEDIUM/HIGH) and explain why
4. List 2-3 key factors supporting your confidence assessment
5. Provide 1-2 caution notes or risks to be aware of
6. Give clear trading guidance (what action to take, what to watch for)

IMPORTANT CONSTRAINTS:
- Do NOT make financial guarantees or promise specific outcomes
- Emphasize that WAIT is a valid and often correct decision
- If the recommendation is WAIT due to policy violation, explain WHY the policy exists
- Keep explanations concise and actionable
- Never override the trading policy - it is authoritative

Format your response as a structured JSON with these fields:
{
  "summary": "1-2 sentence summary",
  "technical_rationale": "technical explanation",
  "risk_assessment": "risk level and explanation",
  "confidence_factors": ["factor1", "factor2", "factor3"],
  "caution_notes": ["risk1", "risk2"],
  "trading_guidance": "specific action to take"
}
"""

    return prompt


def parse_ai_explanation(response_text: str) -> AIExplanation:
    """
    Parse AI response into structured AIExplanation.

    Args:
        response_text: Raw response from LLM (should be JSON)

    Returns:
        AIExplanation with parsed fields
    """
    import json
    import re

    # Try to extract JSON from response (handles markdown code blocks)
    json_match = re.search(r'\{[\s\S]*\}', response_text)
    if json_match:
        response_text = json_match.group(0)

    try:
        data = json.loads(response_text)
        return AIExplanation(
            summary=data.get("summary", "No summary provided"),
            technical_rationale=data.get("technical_rationale", "No technical rationale provided"),
            risk_assessment=data.get("risk_assessment", "Risk assessment not provided"),
            confidence_factors=data.get("confidence_factors", []),
            caution_notes=data.get("caution_notes", []),
            trading_guidance=data.get("trading_guidance", "No guidance provided"),
        )
    except json.JSONDecodeError as e:
        # Fallback: if JSON parsing fails, create a basic explanation from raw text
        return AIExplanation(
            summary="Unable to parse structured response",
            technical_rationale=response_text[:500] if len(response_text) > 500 else response_text,
            risk_assessment="Risk assessment unavailable",
            confidence_factors=["Parse error in AI response"],
            caution_notes=["Manual review recommended"],
            trading_guidance="Review raw AI response manually",
        )


def should_request_ai_explanation(context: SignalContext) -> bool:
    """
    Determine if AI explanation is warranted for this signal.

    AI is invoked only when:
    - Signal changed (not a repeat)
    - Signal is actionable (LONG or SHORT, not WAIT)
    - Or WAIT is due to a policy violation (educational value)

    This reduces AI costs by avoiding unnecessary calls.

    Args:
        context: SignalContext with current signal

    Returns:
        True if AI explanation should be requested
    """
    # Always explain actionable signals
    if context.recommendation in (SignalRecommendation.LONG, SignalRecommendation.SHORT):
        return True

    # Explain WAIT if there's a policy violation (educational)
    if context.recommendation == SignalRecommendation.WAIT and context.violation_reason:
        return True

    # Skip WAIT without violation (no new information)
    return False
